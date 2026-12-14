#!/usr/bin/env python3
"""Automated historical-backfill runner around scripts/bw_update.py.

Executes bounded batches, measures progress from the private coverage
checkpoint (never from parsed stdout), classifies failures from the
checkpoint error files, and stops on stalls, repeated errors, exhausted
cumulative budget, wall-clock limits, or Ctrl-C. --integrate-after-error
runs a cache-only integration batch only when the failure class allows it:
never after quota, overload, access, transport, or lock failures, because
those mean the data source told us to stop.
"""
import argparse
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

NO_INTEGRATE = {"quota", "overload", "access", "transport", "locked", "budget"}
MODES = ("historical-backfill",)


def read_paid(root):
    checkpoint = root / "coverage.json"
    return json.loads(checkpoint.read_text())["paid"] if checkpoint.exists() else None


def read_missing_shards(root):
    checkpoint = root / "coverage.json"
    return json.loads(checkpoint.read_text())["missingShards"] if checkpoint.exists() else None


def classify_error(root, stderr, since=0):
    """Classify the failure from fresh checkpoint error files, then stderr.

    Error files written before this batch started are stale and ignored."""
    candidates = [p for p in root.glob("error-*.json") if p.stat().st_mtime >= since]
    if candidates:
        newest = max(candidates, key=lambda p: p.stat().st_mtime)
        try:
            category = json.loads(newest.read_text()).get("category")
        except (OSError, json.JSONDecodeError):
            category = None
        if category:
            return category
    text = stderr.lower()
    if "header not found" in text:
        return "history"
    if "blockingioerror" in text:
        return "locked"
    if "budget exhausted" in text:
        return "budget"
    return "local"


def parse_metrics(stdout):
    """Collect JSON metric lines printed by bw_backfill/bw_update."""
    metrics = {}
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                metrics.update(json.loads(line))
            except json.JSONDecodeError:
                continue
    return metrics


def run_batch(resume, cwd, logs, repair, receipts, budget):
    """Run one batch. Returns (returncode, stdout, stderr, interrupted)."""
    cmd = ["bash", str(resume), "historical-backfill",
           "--logs", str(logs), "--repair", str(repair),
           "--receipts", str(receipts), "--budget", str(budget)]
    proc = subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    interrupted = False
    try:
        out, err = proc.communicate()
    except KeyboardInterrupt:
        interrupted = True
        proc.send_signal(signal.SIGINT)
        try:
            out, err = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
    return proc.returncode, out, err, interrupted


def last_batch_number(log_file):
    """Resume batch numbering from an existing log (idempotent re-runs)."""
    highest = 0
    if log_file.exists():
        for line in log_file.read_text().splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            batch = entry.get("batch")
            if isinstance(batch, int):
                highest = max(highest, batch)
    return highest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-batches", type=int, default=10)
    parser.add_argument("--min-progress", type=int, default=1,
                        help="minimum newly verified draws per batch to count as progress")
    parser.add_argument("--max-consecutive-no-progress", type=int, default=3)
    parser.add_argument("--max-errors", type=int, default=3,
                        help="stop after N consecutive failed batches")
    parser.add_argument("--logs", type=int, default=80)
    parser.add_argument("--repair", type=int, default=50)
    parser.add_argument("--receipts", type=int, default=400)
    parser.add_argument("--budget", type=int, default=550,
                        help="per-batch RPC subcall budget enforced by bw_meter")
    parser.add_argument("--max-total-budget", type=int, default=0,
                        help="cumulative planned subcalls across all batches; 0 = unlimited")
    parser.add_argument("--max-minutes", type=float, default=0,
                        help="wall-clock limit for the whole run; 0 = unlimited")
    parser.add_argument("--integrate-after-error", action="store_true",
                        help="after a safe failure class, integrate already cached shards")
    parser.add_argument("--resume", type=Path,
                        help="resume.sh path (default: sibling evidence checkout)")
    parser.add_argument("--private-root", type=Path,
                        help="private research root holding coverage.json")
    parser.add_argument("--log-file", type=Path)
    args = parser.parse_args()

    base = Path(__file__).resolve().parent.parent
    resume = args.resume or base.parent / "binance-v1-evidence" / "round5" / "resume.sh"
    private_root = args.private_root or base.parent / "binance-v1-evidence" / "round5"
    log_file = args.log_file or private_root / "batch_backfill.jsonl"
    if not resume.exists():
        print(f"ALERT resume.sh not found at {resume}", file=sys.stderr)
        return 1
    if min(args.logs, args.repair, args.receipts, args.budget) < 0:
        print("ALERT negative budget", file=sys.stderr)
        return 1

    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    batch_no = last_batch_number(log_file)
    print(f"Batch backfill run {run_id}", flush=True)
    print(f"resume={resume}", flush=True)
    print(f"per-batch: logs={args.logs} repair={args.repair} receipts={args.receipts} budget={args.budget}", flush=True)
    print(f"log={log_file} (continuing at batch {batch_no + 1})", flush=True)

    def log(entry):
        entry.update(run=run_id, timestamp=time.time())
        with open(log_file, "a") as handle:
            handle.write(json.dumps(entry) + "\n")

    total_added = 0
    planned_subcalls = 0
    consecutive_no_progress = 0
    consecutive_errors = 0
    succeeded = 0
    failed = 0
    stopped = None
    error_stop = False
    started = time.monotonic()

    for _ in range(args.max_batches):
        batch_no += 1
        if args.max_total_budget and planned_subcalls + args.budget > args.max_total_budget:
            stopped = "cumulative budget reached"
            break
        if args.max_minutes and time.monotonic() - started > args.max_minutes * 60:
            stopped = "wall-clock limit reached"
            break
        cycle_added = 0
        batch_start = time.time()
        before = read_paid(private_root)
        returncode, out, err, interrupted = run_batch(
            resume, base, args.logs, args.repair, args.receipts, args.budget)
        planned_subcalls += args.budget
        after = read_paid(private_root)
        added = (after - before) if before is not None and after is not None else 0
        cycle_added += added
        metrics = parse_metrics(out)
        entry = dict(batch=batch_no, returncode=returncode, added=added,
                     paid=after, missingShards=read_missing_shards(private_root),
                     snapshot=metrics.get("snapshot"), gaps=metrics.get("gaps"),
                     elapsed=round(metrics.get("seconds", 0), 3))
        if interrupted:
            log(dict(entry, error="interrupted"))
            print(f"[batch {batch_no}] interrupted by Ctrl-C; checkpoint preserved", flush=True)
            return 130
        if returncode == 0:
            succeeded += 1
            consecutive_errors = 0
            total_added += added
            log(dict(entry, error=None))
            print(f"[batch {batch_no}] ok +{added} draws (run total {total_added}, "
                  f"paid {after}, missing shards {entry['missingShards']})", flush=True)
        else:
            # Failure path: classify, then decide whether integration is safe.
            failed += 1
            consecutive_errors += 1
            category = classify_error(private_root, err, since=batch_start)
            log(dict(entry, error=category, stderr=err.strip()[-300:]))
            print(f"[batch {batch_no}] FAILED ({category}); see stderr in log", flush=True)
            if args.integrate_after_error and category not in NO_INTEGRATE:
                print(f"[batch {batch_no}] integrating cached shards (logs=0 repair=0)", flush=True)
                istart = time.time()
                before = read_paid(private_root)
                # Pin() and audit overhead ride on the same meter: receipts + headroom.
                ibudget = args.receipts + 64
                rc, iout, ierr, interrupted = run_batch(
                    resume, base, 0, 0, args.receipts, ibudget)
                planned_subcalls += ibudget
                after = read_paid(private_root)
                added = (after - before) if before is not None and after is not None else 0
                cycle_added += added
                log(dict(batch=batch_no, returncode=rc, added=added, paid=after,
                         error=None if rc == 0 else classify_error(private_root, ierr, since=istart),
                         stderr=ierr.strip()[-300:] if rc else None,
                         integration=True))
                if interrupted:
                    print("interrupted during integration; checkpoint preserved", flush=True)
                    return 130
                if rc == 0:
                    succeeded += 1
                    consecutive_errors = 0
                    total_added += added
                    print(f"[batch {batch_no}] integration ok +{added} draws "
                          f"(run total {total_added})", flush=True)
                else:
                    print(f"[batch {batch_no}] integration FAILED; stopping", flush=True)
                    stopped = "integration after error failed"
                    error_stop = True
                    break
            elif args.integrate_after_error:
                print(f"[batch {batch_no}] integration suppressed after {category} failure",
                      flush=True)
            if consecutive_errors >= args.max_errors:
                stopped = f"{consecutive_errors} consecutive errors"
                error_stop = True
                break
        if cycle_added >= args.min_progress:
            consecutive_no_progress = 0
        else:
            consecutive_no_progress += 1
            if consecutive_no_progress >= args.max_consecutive_no_progress:
                stopped = (f"{consecutive_no_progress} consecutive batches "
                           f"below {args.min_progress} new draws")
                break

    print()
    print(f"run {run_id} summary: ok={succeeded} failed={failed} added={total_added} "
          f"plannedSubcalls={planned_subcalls}", flush=True)
    if stopped:
        print(f"stopped: {stopped}", flush=True)
    if error_stop or (failed and not succeeded):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
