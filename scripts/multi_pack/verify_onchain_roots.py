#!/usr/bin/env python3
"""Incrementally verify newly archived Fair set roots against on-chain merkleRoots.

Only sets missing from reports/onchain_roots.json are queried at one pinned
block. Existing verified entries are preserved. The roots file is written
atomically only when every archived set has a three-way match (local
recomputation == Fair served root == direct on-chain view).
"""
import argparse, json, sqlite3, time
from datetime import datetime, timezone
from pathlib import Path
import requests

PROXY = "0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f"
SELECTOR = "0xa9131d17"
DEFAULT_RPCS = [
    "https://bsc-dataseed.bnbchain.org",
    "https://bsc-mainnet.nodereal.io/v1/64a9df0874fb4a93b9d0a3849de012d3",
    "https://bsc.api.pocket.network",
]

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def rpc_call(urls, method, params, attempts=4, timeout=25):
    last = None
    for attempt in range(attempts):
        for url in urls:
            try:
                r = requests.post(url, json={"jsonrpc":"2.0","id":1,"method":method,"params":params}, timeout=timeout)
                if r.status_code == 200:
                    j = r.json()
                    if "result" in j and j["result"] is not None:
                        return j["result"]
                    last = str(j.get("error"))[:160]
                else:
                    last = f"HTTP {r.status_code}"
            except Exception as e:
                last = type(e).__name__
        time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"rpc {method} failed: {last}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/home/alex/slowmoonship/TCGCard/multi-pack-evidence")
    ap.add_argument("--block", type=int, default=0, help="0 = latest head; use a pinned historical block when set")
    ap.add_argument("--rpc-url", action="append", default=[])
    ap.add_argument("--metrics-out", default="")
    args = ap.parse_args()
    root = Path(args.root)
    roots_path = root / "reports/onchain_roots.json"
    roots = json.loads(roots_path.read_text()) if roots_path.exists() else {
        "component": "direct on-chain merkleRoots(packId,setId) view at pinned block vs Fair API served root and local recomputation",
        "rpc_endpoints": DEFAULT_RPCS, "contract": PROXY, "function": "merkleRoots(bytes32,uint256)",
        "selector": SELECTOR, "sets": {},
    }
    urls = args.rpc_url or roots.get("rpc_endpoints") or DEFAULT_RPCS
    t0 = time.time(); rpc_requests = [0]
    def call(method, params):
        rpc_requests[0] += 1
        return rpc_call(urls, method, params)
    try:
        head = int(call("eth_blockNumber", []), 16)
        block = args.block or (head - 8)
        blk = call("eth_getBlockByNumber", [hex(block), False])
        block_hash = blk["hash"]
        obs = sqlite3.connect(f"file:{root}/db/observatory.sqlite?mode=ro", uri=True)
        obs.row_factory = sqlite3.Row
        rows = list(obs.execute("SELECT pack_id,set_id,merkle_root_served,merkle_root_recomputed,root_match FROM sets ORDER BY pack_id,set_id"))
        existing = roots.get("sets", {})
        entries = dict(existing)
        errors = []
        new_count = 0
        for r in rows:
            key = f"{r['pack_id']}:{r['set_id']}"
            served = (r["merkle_root_served"] or "").lower() or None
            recomputed = (r["merkle_root_recomputed"] or "").lower() or None
            old = existing.get(key)
            if old and old.get("onchain_match") and old.get("onchain_root") and old.get("served_root") == served and old.get("recomputed_root") == recomputed:
                continue
            new_count += 1
            if not served or not recomputed:
                entries[key] = {"onchain_root": None, "served_root": served, "recomputed_root": recomputed, "onchain_match": False, "error": "missing served or recomputed root"}
                errors.append(key)
                continue
            data = SELECTOR + r["pack_id"][2:].rjust(64, "0") + format(int(r["set_id"]), "064x")
            try:
                res = call("eth_call", [{"to": PROXY, "data": data}, hex(block)])
                onchain = (res or "").lower() or None
            except Exception as e:
                entries[key] = {"onchain_root": None, "served_root": served, "recomputed_root": recomputed, "onchain_match": False, "error": str(e)}
                errors.append(key)
                continue
            match = bool(onchain and onchain == served == recomputed)
            entries[key] = {"onchain_root": onchain, "served_root": served, "recomputed_root": recomputed, "onchain_match": match}
            if not match:
                errors.append(key)
        # Counts are computed from the archived DB (old + new).
        local_match = sum(1 for r in rows if r["merkle_root_served"] and r["merkle_root_recomputed"] and r["merkle_root_served"].lower() == r["merkle_root_recomputed"].lower())
        onchain_match = sum(1 for k, v in entries.items() if v.get("onchain_match"))
        mismatch = [k for k, v in entries.items() if not v.get("onchain_match")]
        result = dict(roots)
        result.update({
            "generated_at": now_iso(),
            "rpc_endpoints": urls,
            "block_number": block,
            "block_hash": block_hash,
            "sets_total": len(rows),
            "local_vs_api_match": local_match,
            "onchain_root_match": onchain_match,
            "onchain_root_mismatch_or_unavailable": len(rows) - onchain_match,
            "mismatch_samples": mismatch[:20],
            "sets": entries,
        })
        summary = {
            "time": now_iso(), "elapsed_seconds": round(time.time() - t0, 3),
            "new_checks": new_count, "rpc_requests": rpc_requests[0],
            "block_number": block, "block_hash": block_hash,
            "sets_total": len(rows), "onchain_root_match": onchain_match,
            "errors": errors[:20], "error_count": len(errors),
        }
        if errors or onchain_match != len(rows):
            print(json.dumps({"failed": True, **summary}, indent=1))
            if args.metrics_out:
                Path(args.metrics_out).write_text(json.dumps({"failed": True, **summary}, indent=1))
            return 1
        tmp = roots_path.with_suffix(".partial")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        tmp.replace(roots_path)
        print(json.dumps({"failed": False, **summary}, indent=1))
        if args.metrics_out:
            Path(args.metrics_out).write_text(json.dumps({"failed": False, **summary}, indent=1))
        return 0
    except Exception as exc:
        summary = {"time": now_iso(), "elapsed_seconds": round(time.time() - t0, 3), "failed": True, "error": f"{type(exc).__name__}: {exc}", "rpc_requests": rpc_requests[0]}
        print(json.dumps(summary, indent=1))
        if args.metrics_out:
            Path(args.metrics_out).write_text(json.dumps(summary, indent=1))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
