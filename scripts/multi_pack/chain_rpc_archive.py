#!/usr/bin/env python3
"""Resumable incremental all-pack CheckoutSuccess archive via BSC eth_getLogs.

Resumes from the verified covered_to block checkpoint, not from genesis.
50k-block chunks, raw response cache, SQLite draw-level table namespaced by
pack_id, local lock, retry/backoff, request budget and time limit are retained.
The checkpoint only advances after both SQLite rows and the raw chunk are
durably committed, so an interrupted run resumes without duplicate records.
"""
import argparse, fcntl, gzip, json, os, random, sqlite3, sys, time
from datetime import datetime, timezone
from pathlib import Path
import requests

PROXY = "0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f"
CHECKOUT = "0xd316cbf877f67321c8b602d7d52e44a8db95db232743952de19656b67ccbb419"
RPC = "https://bsc-mainnet.nodereal.io/v1/64a9df0874fb4a93b9d0a3849de012d3"
RPC_FALLBACK = "https://bsc.api.pocket.network"
START = 109761507
CHUNK = 50000
DEPTH = 64

def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")

def rpc(method, args, timeout=40, endpoints=None):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": args}
    urls = endpoints or (RPC, RPC_FALLBACK)
    last = None
    for attempt in range(4):
        for url in urls:
            try:
                r = requests.post(url, json=payload, timeout=timeout)
                j = r.json()
                if "result" in j: return j["result"]
                last = str(j.get("error"))[:160]
            except Exception as e:
                last = f"{type(e).__name__}"
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"rpc {method} failed: {last}")

def init_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=90)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("""CREATE TABLE IF NOT EXISTS checkout (
      pack_id TEXT NOT NULL, draw_id TEXT NOT NULL, tx_hash TEXT NOT NULL, log_index INTEGER NOT NULL,
      block_number INTEGER NOT NULL, block_hash TEXT NOT NULL, tx_from TEXT,
      buyer TEXT NOT NULL, channel TEXT NOT NULL, token TEXT,
      cost_wei TEXT NOT NULL, count INTEGER NOT NULL, unit_wei TEXT NOT NULL, ids_json TEXT NOT NULL,
      PRIMARY KEY (pack_id, draw_id))""")
    db.execute("CREATE INDEX IF NOT EXISTS co_block ON checkout(block_number)")
    db.execute("CREATE INDEX IF NOT EXISTS co_tx ON checkout(tx_hash, log_index)")
    db.execute("CREATE INDEX IF NOT EXISTS co_channel ON checkout(channel)")
    db.execute("CREATE INDEX IF NOT EXISTS co_pack ON checkout(pack_id, block_number)")
    db.execute("""CREATE TABLE IF NOT EXISTS checkout_raw (
      tx_hash TEXT NOT NULL, log_index INTEGER NOT NULL, pack_id TEXT NOT NULL, channel TEXT NOT NULL,
      block_number INTEGER NOT NULL, buyer TEXT NOT NULL, token TEXT, cost_wei TEXT, count INTEGER,
      ids_json TEXT, PRIMARY KEY (tx_hash, log_index))""")
    db.execute("CREATE INDEX IF NOT EXISTS cr_block ON checkout_raw(block_number)")
    db.execute("""CREATE TABLE IF NOT EXISTS decode_error (
      block_number INTEGER, tx_hash TEXT, log_index INTEGER, error TEXT,
      PRIMARY KEY (tx_hash, log_index))""")
    db.commit()
    return db

def decode(log):
    t = [x.lower() for x in log.get("topics", [])]
    if log.get("address", "").lower() != PROXY or len(t) != 4 or t[0] != CHECKOUT:
        return None
    raw = log.get("data", "0x")[2:]
    if len(raw) % 64 or len(raw) < 256:
        raise ValueError("bad data length")
    vals = [int(raw[i:i+64], 16) for i in range(0, len(raw), 64)]
    token, offset, cost, count = vals[:4]
    ids = vals[4:]
    if offset != 96 or len(ids) != count or count <= 0 or cost <= 0 or cost % count:
        raise ValueError(f"invalid checkout layout offset={offset} len_ids={len(ids)} count={count} cost={cost}")
    return dict(buyer="0x"+t[1][-40:], pack_id=t[2], channel=t[3],
                token="0x"+format(token, "040x"), cost_wei=str(cost), count=count,
                unit_wei=str(cost // count), ids=ids)

def to_int(x):
    return int(x, 16) if isinstance(x, str) else int(x)

def infer_covered_to(root: Path, st: dict) -> int:
    if "covered_to" in st and st["covered_to"] is not None:
        return int(st["covered_to"])
    # Legacy state stored only chunk starts in done and a head block. The final
    # chunk in that archive was fetched up to an older hi, which is encoded in
    # the raw cache filename (<start>-<end>.json.gz); derive covered_to from it
    # instead of assuming head-DEPTH, so no tail blocks are silently skipped.
    done = set(int(x) for x in st.get("done", []))
    ends = []
    rawdir = root / "raw/chain/rpc"
    if rawdir.is_dir():
        for fp in rawdir.glob("*.json.gz"):
            name = fp.name[:-8] if fp.name.endswith(".json.gz") else fp.stem
            try:
                a, b = name.split("-", 1)
                a = int(a); b = int(b)
            except Exception:
                continue
            if a in done:
                ends.append(b)
    if ends:
        return max(ends)
    if st.get("head"):
        return int(st["head"]) - DEPTH
    return START - 1

def process_chunk(root, start, hi, stats, endpoints, request_budget):
    end = min(start + CHUNK - 1, hi)
    raw_path = root / f"raw/chain/rpc/{start}-{end}.json.gz"
    if raw_path.exists():
        logs = json.loads(gzip.decompress(raw_path.read_bytes()))
        stats["cache"] = stats.get("cache", 0) + 1
    else:
        if stats.get("requests", 0) >= request_budget:
            raise RuntimeError("request budget exhausted")
        payload = {"jsonrpc":"2.0","id":1,"method":"eth_getLogs","params":[{
            "address": PROXY, "topics": [CHECKOUT],
            "fromBlock": hex(start), "toBlock": hex(end)}]}
        last = None
        logs = None
        for attempt in range(8):
            for url in endpoints:
                if stats.get("requests", 0) >= request_budget:
                    raise RuntimeError("request budget exhausted")
                stats["requests"] = stats.get("requests", 0) + 1
                try:
                    r = requests.post(url, json=payload, timeout=90)
                    if r.status_code == 200:
                        j = r.json()
                        if "result" in j and isinstance(j["result"], list):
                            logs = j["result"]; break
                        last = str(j.get("error"))[:150]
                    else:
                        last = f"HTTP {r.status_code}"
                        stats["http_"+str(r.status_code)] = stats.get("http_"+str(r.status_code), 0) + 1
                except Exception as e:
                    last = type(e).__name__
                    stats["exc"] = stats.get("exc", 0) + 1
                if logs is not None:
                    break
            if logs is not None:
                break
            time.sleep(min(40, (1.7 ** attempt) + random.random()*2))
        if logs is None:
            raise RuntimeError(f"chunk {start}-{end} failed: {last}")
        # persist condensed raw logs (only address/topics/data/tx/log/block/hash)
        raw_save = [{"address": l.get("address"), "topics": l.get("topics"), "data": l.get("data"),
                     "transactionHash": l.get("transactionHash"), "logIndex": l.get("logIndex"),
                     "blockNumber": l.get("blockNumber"), "blockHash": l.get("blockHash"),
                     "removed": l.get("removed", False)} for l in logs]
        tmp = raw_path.with_suffix(".partial")
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(gzip.compress(json.dumps(raw_save, separators=(",", ":")).encode(), compresslevel=6))
        tmp.replace(raw_path)
    stats["logs"] = stats.get("logs", 0) + len(logs)
    out = []; errs = []
    for l in logs:
        if l.get("removed"): continue
        t = [x.lower() for x in l.get("topics", [])]
        if l.get("address", "").lower() != PROXY or not t or t[0] != CHECKOUT: continue
        tx = l["transactionHash"].lower(); li = to_int(l["logIndex"]); bn = to_int(l["blockNumber"]); bh = l.get("blockHash","").lower()
        try:
            ev = decode(l)
            if not ev: continue
        except Exception as e:
            errs.append((bn, tx, li, str(e))); continue
        out.append((tx, li, bn, bh, ev))
    return dict(start=start, end=end, logs=len(logs), events=out, decode_errors=errs)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/home/alex/slowmoonship/TCGCard/multi-pack-evidence")
    ap.add_argument("--start", type=int, default=START)
    ap.add_argument("--hi", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3, help="retained for compatibility; chunks commit in order")
    ap.add_argument("--time-limit", type=int, default=1800)
    ap.add_argument("--max-chunks", type=int, default=1000)
    ap.add_argument("--request-budget", type=int, default=200)
    ap.add_argument("--oldest-first", action="store_true")
    ap.add_argument("--rpc-url", default=os.environ.get("CORE_RPC_URL", RPC))
    ap.add_argument("--fallback-url", default=os.environ.get("CORE_RPC_FALLBACK_URL", RPC_FALLBACK))
    ap.add_argument("--metrics-out", default="")
    args = ap.parse_args()
    root = Path(args.root)
    (root / "raw/chain/rpc").mkdir(parents=True, exist_ok=True)
    lock = open(root / "chain_rpc.lock", "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another chain_rpc_archive is running"); return 2
    state_path = root / "raw/chain/rpc-state.json"
    st = json.loads(state_path.read_text()) if state_path.exists() else {"done": [], "draws": 0, "logs": 0, "errors": 0}
    endpoints = (args.rpc_url, args.fallback_url) if args.fallback_url else (args.rpc_url,)
    t0 = time.time()
    stats = {}
    try:
        head = int(rpc("eth_blockNumber", [], endpoints=endpoints), 16)
        hi = args.hi or (head - DEPTH)
        covered_to = infer_covered_to(root, st)
        # Never regress an already verified checkpoint.
        if hi < covered_to:
            hi = covered_to
        starts = list(range(covered_to + 1, hi + 1, CHUNK))
        db = init_db(root / "db/checkout.sqlite")
        print(f"[rpc-chain] head={head} hi={hi} covered_to={covered_to} todo={len(starts)} draws={st.get('draws')}", flush=True)
        next_covered = covered_to
        draws_added_total = 0
        chunks_done = 0
        failed = None
        for idx, start in enumerate(starts):
            if chunks_done >= args.max_chunks:
                print("[rpc-chain] chunk limit reached", flush=True); break
            if time.time() - t0 > args.time_limit:
                print("[rpc-chain] time limit reached", flush=True); break
            try:
                r = process_chunk(root, start, hi, stats, endpoints, args.request_budget)
            except Exception as e:
                failed = str(e)
                print(f"[rpc-chain][error] chunk={start}: {e}", flush=True)
                break
            added = 0
            for bn, tx, li, err in r["decode_errors"]:
                db.execute("INSERT OR IGNORE INTO decode_error VALUES (?,?,?,?)", (bn, tx, li, err))
            for tx, li, bn, bh, ev in r["events"]:
                ids = ev["ids"]; ids_json = json.dumps(ids)
                db.execute("INSERT OR IGNORE INTO checkout_raw VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (tx, li, ev["pack_id"], ev["channel"], bn, ev["buyer"], ev["token"], ev["cost_wei"], ev["count"], ids_json))
                rows = [(ev["pack_id"], str(d), tx, li, bn, bh, None, ev["buyer"], ev["channel"], ev["token"],
                         ev["cost_wei"], ev["count"], ev["unit_wei"], ids_json) for d in ids]
                cur = db.executemany("""INSERT OR IGNORE INTO checkout
                  (pack_id, draw_id, tx_hash, log_index, block_number, block_hash, tx_from,
                   buyer, channel, token, cost_wei, count, unit_wei, ids_json)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
                added += max(cur.rowcount, 0)
            db.commit()
            errs = len(r["decode_errors"])
            st["draws"] = st.get("draws", 0) + added
            st["logs"] = st.get("logs", 0) + r["logs"]
            st["errors"] = st.get("errors", 0) + errs
            next_covered = r["end"]
            st["covered_to"] = next_covered
            st.setdefault("done_ranges", []).append(f"{r['start']}-{r['end']}")
            st["done"] = sorted(set(st.get("done", []) + [r["start"]]))
            st["updated"] = now(); st["head"] = head
            tmp = state_path.with_suffix(".partial"); tmp.write_text(json.dumps(st)); tmp.replace(state_path)
            chunks_done += 1
            draws_added_total += added
            print(f"[rpc-chain] {r['start']}-{r['end']} logs={r['logs']} draws_added={added} errs={errs} covered_to={next_covered} total_draws={st['draws']} req={stats.get('requests',0)} cache={stats.get('cache',0)} elapsed={time.time()-t0:.0f}s", flush=True)
        db.commit()
        if chunks_done == 0 and failed is None and not starts:
            # No new blocks: still record observed head without moving data coverage.
            st["head"] = head; st["updated"] = now()
            tmp = state_path.with_suffix(".partial"); tmp.write_text(json.dumps(st)); tmp.replace(state_path)
        elif failed is None:
            st["head"] = head; st["updated"] = now()
            tmp = state_path.with_suffix(".partial"); tmp.write_text(json.dumps(st)); tmp.replace(state_path)
        print(f"[rpc-chain] summary covered_to={st.get('covered_to')} chunks={chunks_done} draws_added={draws_added_total} draws={st.get('draws')} logs={st.get('logs')} errors={st.get('errors')} failed_chunk={failed} elapsed={time.time()-t0:.0f}s", flush=True)
        summary = {
            "time": now(), "elapsed_seconds": round(time.time() - t0, 3),
            "head": head, "hi": hi, "previous_covered_to": covered_to,
            "covered_to": st.get("covered_to"), "chunks_done": chunks_done,
            "draws_added": draws_added_total, "draws_total": st.get("draws"),
            "logs_total": st.get("logs"), "errors": st.get("errors"),
            "stats": stats, "failed": failed,
        }
        if args.metrics_out:
            Path(args.metrics_out).write_text(json.dumps(summary, indent=1))
        return 1 if failed else 0
    except Exception as exc:
        print(f"[rpc-chain][error] {type(exc).__name__}: {exc}", flush=True)
        summary = {"time": now(), "elapsed_seconds": round(time.time() - t0, 3), "stats": stats, "failed": f"{type(exc).__name__}: {exc}"}
        if args.metrics_out:
            Path(args.metrics_out).write_text(json.dumps(summary, indent=1))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
