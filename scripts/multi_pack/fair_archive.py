#!/usr/bin/env python3
"""Resumable archive of Renaiss Fair public verifiable-pack API.

Saves raw list pages and raw per-set responses (gzip). No authentication,
bounded concurrency, retry with server backoff, local lock, resumable.
"""
import argparse, gzip, fcntl, json, os, random, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.renaiss.xyz/v1/fair"

def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")

def put_bytes(path: Path, raw: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_bytes(raw)
    tmp.replace(path)

def put_json(path: Path, obj):
    put_bytes(path, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode())

def get_json(url, stats, max_retries=6):
    last = None
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "pokemon-card-observatory-research/1.1", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = r.read()
                stats["ok"] += 1
                stats["bytes"] += len(raw)
                return json.loads(raw), raw, r.status
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            stats["http_" + str(e.code)] = stats.get("http_" + str(e.code), 0) + 1
            if e.code in (400, 401, 403, 404):
                raise
            retry_after = e.headers.get("Retry-After") if e.headers else None
            wait = min(60, float(retry_after) if retry_after and retry_after.isdigit() else (2 ** attempt) * 1.5)
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            stats["err"] = stats.get("err", 0) + 1
            wait = min(60, (2 ** attempt) * 1.5)
        time.sleep(wait + random.random() * 0.7)
    raise RuntimeError(f"GET failed {url}: {last}")

def fetch_packs(root: Path, stats):
    path = root / "raw/fair/packs.json"
    data, raw, _ = get_json(API + "/packs", stats)
    put_bytes(path, raw)
    return data["packs"]

def fetch_lists(root: Path, packs, stats, max_packs=None):
    out = {}
    for p in packs:
        pid = p["onChainPackId"]
        pdir = root / "raw/fair/lists" / pid
        meta_path = pdir / "meta.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            # refresh if active set present? lists only immutable sold; refresh cheaply each run
        first_path = pdir / "page-0.json"
        if not first_path.exists():
            data, raw, _ = get_json(f"{API}/packs/{pid}/sets?limit=10&offset=0", stats)
            put_bytes(first_path, raw)
        first = json.loads(first_path.read_text())
        total = first["pagination"]["total"]
        active = [s for s in first["sets"] if s.get("status") == "active"]
        pages = [first]
        for off in range(10, total, 10):
            pth = pdir / f"page-{off}.json"
            if pth.exists():
                data = json.loads(pth.read_text())
            else:
                data, raw, _ = get_json(f"{API}/packs/{pid}/sets?limit=10&offset={off}", stats)
                put_bytes(pth, raw)
            pages.append(data)
        sold = []
        seen = set()
        for pg in pages:
            for s in pg["sets"]:
                if s.get("status") == "sold" and s["setId"] not in seen:
                    seen.add(s["setId"]); sold.append(s)
        meta = {"pack": p, "total": total, "active": active, "sold_count": len(sold), "fetched_at": now(),
                "sold": sorted([{"setId": s["setId"], "cardCount": s.get("cardCount"), "genesis": s.get("genesis")} for s in sold], key=lambda x: x["setId"])}
        put_json(meta_path, meta)
        out[pid] = meta
        print(f"[list] {p['name']}: total={total} sold={len(sold)} active={[a['setId'] for a in active]}", flush=True)
    return out

def fetch_details(root: Path, packs, lists, stats, workers, time_limit, request_budget):
    start = time.time()
    jobs = []
    for p in packs:
        pid = p["onChainPackId"]
        sdir = root / "raw/fair/sets" / pid
        for s in lists[pid]["sold"]:
            sid = s["setId"]
            fp = sdir / f"{sid}.json.gz"
            if fp.exists() and fp.stat().st_size > 20:
                continue
            jobs.append((pid, sid, fp, p["name"]))
    # newest first for each pack (desirable if interrupted), but interleave packs: sort by set id descending already meta sorted asc -> reverse
    jobs.sort(key=lambda j: -j[1])
    print(f"[detail] pending={len(jobs)} workers={workers}", flush=True)
    done = 0; errors = []
    def work(job):
        pid, sid, fp, name = job
        url = f"{API}/packs/{pid}/sets/{sid}"
        data, raw, status = get_json(url, stats)
        put_bytes(fp, gzip.compress(raw, compresslevel=6))
        return job, len(raw)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {}
        it = iter(jobs)
        # bounded submission
        def submit_next():
            try:
                j = next(it)
            except StopIteration:
                return False
            futs[ex.submit(work, j)] = j
            return True
        for _ in range(workers * 2):
            if not submit_next(): break
        while futs:
            if time.time() - start > time_limit or stats["ok"] >= request_budget:
                print(f"[detail] time/budget stop: done={done} elapsed={time.time()-start:.0f}s", flush=True)
                for f in futs:
                    f.cancel()
                break
            finished, _ = wait(list(futs.keys()), timeout=1, return_when=FIRST_COMPLETED)
            for fut in finished:
                job = futs.pop(fut)
                try:
                    _, n = fut.result()
                    done += 1
                    stats["detail_done"] = done
                    stats["detail_bytes"] += n
                    if done % 25 == 0:
                        print(f"[detail] done={done}/{len(jobs)} elapsed={time.time()-start:.0f}s {job[3]} set={job[1]}", flush=True)
                except Exception as e:
                    errors.append({"pack": job[0], "setId": job[1], "error": str(e), "at": now()})
                    print(f"[detail][error] {job[3]} set={job[1]}: {e}", flush=True)
                submit_next()
            time.sleep(0.01)
    (root / "raw/fair/detail-errors.json").write_text(json.dumps(errors, indent=1))
    return done, errors

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/home/alex/slowmoonship/TCGCard/multi-pack-evidence")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--time-limit", type=int, default=1800)
    ap.add_argument("--request-budget", type=int, default=10000)
    ap.add_argument("--list-only", action="store_true")
    ap.add_argument("--packs", default="")
    args = ap.parse_args()
    root = Path(args.root)
    lock = open(root / "fair_archive.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another fair_archive is running; exiting"); return 2
    stats = {"ok": 0, "bytes": 0, "detail_bytes": 0}
    packs = fetch_packs(root, stats)
    if args.packs:
        wanted = set(x.strip() for x in args.packs.split(",") if x.strip())
        packs = [p for p in packs if p["name"] in wanted or p["onChainPackId"] in wanted]
    lists = fetch_lists(root, packs, stats)
    done, errors = (0, [])
    if not args.list_only:
        done, errors = fetch_details(root, packs, lists, stats, args.workers, args.time_limit, args.request_budget)
    print("[summary]", json.dumps({"time": now(), "packs": len(packs), "sold_sets": sum(lists[p["onChainPackId"]]["sold_count"] for p in packs), "detail_done": done, "errors": len(errors), "stats": stats}), flush=True)

if __name__ == "__main__":
    main()
