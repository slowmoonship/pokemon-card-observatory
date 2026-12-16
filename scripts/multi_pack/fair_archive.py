#!/usr/bin/env python3
"""Resumable incremental archive of Renaiss Fair public verifiable-pack API.

Saves raw list pages and raw per-set responses (gzip). Existing archived set
details are never re-downloaded. Each run refreshes only the head list page
(and additional pages when more than one page of new sets appeared), merges
new sold sets into the pack checkpoint and downloads only missing set details.

Bounded concurrency, retry with server backoff, local lock, time limit and
request budget are preserved for unattended operation.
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
                stats["ok"] = stats.get("ok", 0) + 1
                stats["bytes"] = stats.get("bytes", 0) + len(raw)
                stats["network_requests"] = stats.get("network_requests", 0) + 1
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

def _sold_record(s):
    return {
        "setId": s["setId"],
        "cardCount": s.get("cardCount"),
        "genesis": s.get("genesis"),
    }

def fetch_packs(root: Path, stats, api_base=API):
    path = root / "raw/fair/packs.json"
    data, raw, _ = get_json(api_base + "/packs", stats)
    put_bytes(path, raw)
    return data["packs"]

def _fetch_page(api_base, pid, offset, stats):
    data, raw, _ = get_json(f"{api_base}/packs/{pid}/sets?limit=10&offset={offset}", stats)
    return data, raw

def fetch_lists(root: Path, packs, stats, max_packs=None, api_base=API, request_budget=10000):
    """Refresh each pack head page and merge newly observed sold sets.

    The API lists sets newest first. Previously archived sold-set details and
    the union of sold IDs in meta.json are preserved; only newly observed sold
    sets are appended. Refreshed list pages are kept separately under
    raw/fair/lists/<pack>/latest-*.json so the original archive pages remain
    untouched for audit.
    """
    out = {}
    for p in packs:
        if max_packs is not None and len(out) >= max_packs:
            break
        pid = p["onChainPackId"]
        pdir = root / "raw/fair/lists" / pid
        meta_path = pdir / "meta.json"
        old_meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        old_sold = {int(s["setId"]): s for s in old_meta.get("sold", [])}
        old_max = max(old_sold) if old_sold else None
        budget_hit = stats.get("network_requests", 0) >= request_budget
        if budget_hit:
            if old_meta:
                out[pid] = old_meta
                continue
            raise RuntimeError("request budget exhausted before first list page")

        # The first page is always refreshed: it is the discovery point for new sets.
        first, raw0 = _fetch_page(api_base, pid, 0, stats)
        put_bytes(pdir / "latest-0.json", raw0)
        if not (pdir / "page-0.json").exists():
            put_bytes(pdir / "page-0.json", raw0)
        total = int(first["pagination"]["total"])
        pages = [first]
        active = [s for s in first["sets"] if s.get("status") == "active"]
        new_sold = {}
        seen_ids = set()
        # Scan further pages only when the first page did not already reach an
        # old archived set (more than 10 new sets since the last run).
        offset = 0
        while True:
            page = pages[-1]
            reached_old = False
            for s in page["sets"]:
                sid = int(s["setId"])
                seen_ids.add(sid)
                if s.get("status") == "sold":
                    if old_max is not None and sid <= old_max:
                        reached_old = True
                    if sid not in old_sold:
                        new_sold[sid] = _sold_record(s)
                elif old_max is not None and sid <= old_max:
                    reached_old = True
            offset += 10
            if reached_old or offset >= total or offset >= 100:
                break
            if stats.get("network_requests", 0) >= request_budget:
                stats["lists_budget_stopped"] = stats.get("lists_budget_stopped", 0) + 1
                break
            nxt, rawn = _fetch_page(api_base, pid, offset, stats)
            put_bytes(pdir / f"latest-{offset}.json", rawn)
            pages.append(nxt)

        sold_union = dict(old_sold)
        sold_union.update(new_sold)
        # Retain the previous active list's IDs if they are not sold yet and the
        # fresh head page did not include them (e.g. API pagination edge cases).
        sold = [_sold_record({"setId": sid, **{k: v for k, v in rec.items() if k != "setId"}})
                if "cardCount" in rec or "genesis" in rec else {"setId": sid, "cardCount": rec.get("cardCount"), "genesis": rec.get("genesis")}
                for sid, rec in sold_union.items()]
        sold.sort(key=lambda x: x["setId"])
        meta = {
            "pack": p,
            "total": total,
            "active": active,
            "sold_count": len(sold),
            "fetched_at": now(),
            "sold": sold,
        }
        old_sold_count = len(old_sold)
        meta["refresh"] = {
            "previous_sold_count": old_sold_count,
            "new_sold_count": len(new_sold),
            "new_set_ids": sorted(new_sold),
            "pages_scanned": len(pages),
        }
        put_json(meta_path, meta)
        out[pid] = meta
        print(f"[list] {p['name']}: total={total} sold={len(sold)} (+{len(new_sold)}) active={[a['setId'] for a in active]}", flush=True)
    return out

def fetch_details(root: Path, packs, lists, stats, workers, time_limit, request_budget, api_base=API):
    start = time.time()
    jobs = []
    for p in packs:
        pid = p["onChainPackId"]
        sdir = root / "raw/fair/sets" / pid
        meta = lists.get(pid)
        if not meta:
            continue
        for s in meta.get("sold", []):
            sid = s["setId"]
            fp = sdir / f"{sid}.json.gz"
            if fp.exists() and fp.stat().st_size > 20:
                continue
            jobs.append((pid, sid, fp, p["name"]))
    # newest first for each pack so newly completed sets are available first.
    jobs.sort(key=lambda j: (-int(j[1]), j[0]))
    print(f"[detail] pending={len(jobs)} workers={workers}", flush=True)
    done = 0; errors = []
    def work(job):
        pid, sid, fp, name = job
        url = f"{api_base}/packs/{pid}/sets/{sid}"
        data, raw, status = get_json(url, stats)
        put_bytes(fp, gzip.compress(raw, compresslevel=6))
        return job, len(raw)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {}
        it = iter(jobs)
        def submit_next():
            try:
                j = next(it)
            except StopIteration:
                return False
            futs[ex.submit(work, j)] = j
            return True
        submitted = 0
        for _ in range(workers * 2):
            if not submit_next(): break
            submitted += 1
        while futs:
            if time.time() - start > time_limit or stats.get("network_requests", 0) >= request_budget:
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
                    stats["detail_bytes"] = stats.get("detail_bytes", 0) + n
                    if done % 25 == 0:
                        print(f"[detail] done={done}/{len(jobs)} elapsed={time.time()-start:.0f}s {job[3]} set={job[1]}", flush=True)
                except Exception as e:
                    errors.append({"pack": job[0], "setId": job[1], "error": str(e), "at": now()})
                    print(f"[detail][error] {job[3]} set={job[1]}: {e}", flush=True)
                if stats.get("network_requests", 0) < request_budget:
                    submit_next()
            time.sleep(0.01)
    if errors:
        # Preserve prior error log alongside new run; latest failures at end.
        err_path = root / "raw/fair/detail-errors.json"
        prior = []
        if err_path.exists():
            try:
                prior = json.loads(err_path.read_text())
            except Exception:
                prior = []
        err_path.write_text(json.dumps(prior + errors, indent=1))
    return done, errors

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/home/alex/slowmoonship/TCGCard/multi-pack-evidence")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--time-limit", type=int, default=1800)
    ap.add_argument("--request-budget", type=int, default=10000)
    ap.add_argument("--list-only", action="store_true")
    ap.add_argument("--packs", default="")
    ap.add_argument("--api-base", default=os.environ.get("FAIR_API_BASE", API))
    ap.add_argument("--metrics-out", default="")
    args = ap.parse_args()
    root = Path(args.root)
    lock = open(root / "fair_archive.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another fair_archive is running; exiting"); return 2
    t0 = time.time()
    stats = {"ok": 0, "bytes": 0, "detail_bytes": 0, "network_requests": 0}
    try:
        packs = fetch_packs(root, stats, args.api_base)
        if args.packs:
            wanted = set(x.strip() for x in args.packs.split(",") if x.strip())
            packs = [p for p in packs if p["name"] in wanted or p["onChainPackId"] in wanted]
        lists = fetch_lists(root, packs, stats, api_base=args.api_base, request_budget=args.request_budget)
        done, errors = (0, [])
        if not args.list_only:
            done, errors = fetch_details(root, packs, lists, stats, args.workers, args.time_limit, args.request_budget, args.api_base)
    except Exception as exc:
        print(f"[fair_archive][error] {type(exc).__name__}: {exc}", flush=True)
        stats["error"] = str(exc)
        if args.metrics_out:
            put_json(Path(args.metrics_out), {"elapsed_seconds": round(time.time() - t0, 3), "stats": stats, "failed": True})
        return 1
    summary = {
        "time": now(),
        "elapsed_seconds": round(time.time() - t0, 3),
        "packs": len(packs),
        "sold_sets": sum(lists[p["onChainPackId"]]["sold_count"] for p in packs),
        "new_sold_sets": sum((lists[p["onChainPackId"]].get("refresh") or {}).get("new_sold_count", 0) for p in packs),
        "detail_done": done,
        "errors": len(errors),
        "stats": stats,
    }
    print("[summary]", json.dumps(summary), flush=True)
    if args.metrics_out:
        put_json(Path(args.metrics_out), summary)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
