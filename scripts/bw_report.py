"""Generate reconciliation-checked report figures from one verified snapshot version.

Every published number must come from this program, never from hand-written
arithmetic. Reads the private research root and the reviewed public
projection, verifies that historical backfill and daily-refresh scopes merge
without overlap or omission, and refuses (non-zero exit) to emit figures when
any core reconciliation fails.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

if __package__:
    from .bw_archive import read, require
    from .bw_projection import ROOT
else:
    from bw_archive import read, require
    from bw_projection import ROOT

UNIT = 128 * 10**18
SUM_FIELDS = ("draws", "transactions", "checkouts", "batchTransactions", "missing", "delta")


def day_amounts(day):
    """Normalize one history or daily-refresh day to comparable counters."""
    row = {k: int(day.get(k) or 0) for k in SUM_FIELDS}
    row["usdtWei"] = int(day.get("usdtWei") or 0)
    row["gasWei"] = int(day.get("gasWei") or 0)
    return row


def check_day(day, row):
    """Per-day invariants shared by historical and daily-refresh scopes."""
    require(row["draws"] + row["missing"] == row["delta"], f"{day['date']}: coverage mismatch")
    if row["draws"]:
        require(row["usdtWei"] == row["draws"] * UNIT, f"{day['date']}: debit != draws*128")
        require(row["checkouts"] == row["transactions"], f"{day['date']}: checkout mismatch")
        require(0 < row["transactions"] <= row["draws"], f"{day['date']}: transaction mismatch")
        require(0 <= row["batchTransactions"] <= row["transactions"], f"{day['date']}: batch mismatch")
    else:
        require(row["usdtWei"] == 0 and row["transactions"] == 0, f"{day['date']}: unverified day has payments")


def total(rows):
    out = {k: sum(r[k] for r in rows) for k in (*SUM_FIELDS, "usdtWei", "gasWei")}
    return out


def verified_snapshot(root, name=None):
    """Return the content-addressed private snapshot after hash verification."""
    pointer = root / "snapshots/current.json"
    if name is None:
        require(pointer.exists(), "no snapshot pointer")
        name = read(pointer)["name"]
    raw = (root / "snapshots" / name).read_bytes()
    require(hashlib.sha256(raw).hexdigest() + ".json" == name, "snapshot checksum failure")
    return name, json.loads(raw)


def merge_scopes(root):
    """Merge historical-backfill and daily-refresh scopes with continuity checks."""
    history = read(root / "history.json")
    days = list(history["days"])
    rows = [day_amounts(d) for d in days]
    for d, r in zip(days, rows):
        check_day(d, r)
    # Historical scope totals must equal the sum of their own days.
    raw_total = {k: int(history["total"][k]) for k in (*SUM_FIELDS, "usdtWei", "gasWei")}
    require(total(rows) == raw_total, "history total != sum of history days")
    scopes = dict(historyThrough=days[-1]["date"], dailyDays=[])
    daily = root / "daily/complete.json"
    if daily.exists():
        extension = read(daily)["days"]
        require(extension, "empty daily scope")
        merged = []
        for d in extension:
            row = day_amounts(dict(d, missing=0, delta=d["draws"]))
            check_day(d, row)
            merged.append(row)
        scopes["dailyDays"] = [d["date"] for d in extension]
        from datetime import date, timedelta
        require(date.fromisoformat(days[-1]["date"]) + timedelta(days=1)
                == date.fromisoformat(extension[0]["date"]), "scope seam gap or overlap")
        for before, after in zip(extension, extension[1:]):
            require(before["lastBlock"] + 1 == after["firstBlock"], "daily block chain broken")
            require(before["closeSupply"] == after["openSupply"], "daily supply chain broken")
        days += [dict(d, missing=0, delta=d["draws"]) for d in extension]
        rows += merged
    return days, rows, raw_total, scopes


def public_figures(source):
    """Sum the reviewed public projection history into comparable counters."""
    history = source["history"]
    rows = [history["preAnnouncement"], *history["operations"]]
    out = dict(draws=0, transactions=0, batchTransactions=0, missing=0, debitUSDT=0, gasWei=0)
    for r in rows:
        out["draws"] += r.get("draws", 0)
        out["transactions"] += r.get("transactions", 0)
        out["batchTransactions"] += r.get("batches", 0)
        out["missing"] += r["missing"]
        out["debitUSDT"] += r.get("debitUSDT", 0)
        out["gasWei"] += int(r.get("gasWei", 0))
    out["through"] = rows[-1]["date"]
    return out, rows


def report(public_path, root, name=None):
    checks = []

    def passed(name):
        checks.append(name)

    # 1. Snapshot identity: content hash, single version for every figure.
    name, snap = verified_snapshot(root, name)
    passed("snapshot-content-addressed")

    # 2. Scope merge: sums, per-day 128 USDT, seam and block continuity.
    days, rows, raw_total, scopes = merge_scopes(root)
    passed("history-scope-sums")
    passed("per-day-debit-equals-128-times-draws")
    passed("no-scope-overlap-or-gap")

    # 3. Merged totals must equal the verified snapshot totals.
    merged = total(rows)
    snap_total = {k: int(snap["history"]["total"][k]) for k in (*SUM_FIELDS, "usdtWei", "gasWei")}
    require(merged == snap_total, "snapshot total != history + daily merge")
    passed("snapshot-equals-merged-scopes")

    # 4. Staged public candidate, when present, must use the same figures.
    staged = root / "candidate.json"
    if staged.exists():
        candidate_history = read(staged)["history"]
        candidate_rows = [candidate_history["preAnnouncement"], *candidate_history["operations"]]
        require(len(candidate_rows) == len(days), "candidate scope differs from snapshot")
        for row, day in zip(candidate_rows, days):
            require(row["date"] == day["date"] and row["missing"] == day["missing"]
                    and row.get("draws", 0) == (day.get("draws") or 0)
                    and row.get("transactions", 0) == (day.get("transactions") or 0)
                    and row.get("batches", 0) == (day.get("batchTransactions") or 0)
                    and int(row.get("gasWei", 0)) == int(day.get("gasWei") or 0)
                    and row.get("debitUSDT", 0) == (day.get("draws") or 0) * 128,
                    f"candidate row {row['date']} differs from verified scope")
        passed("candidate-matches-snapshot")

    # 5. Public projection and verified scope share one counter range: every
    # public date exists, per-day coverage is identical, and backfill only
    # moves serials from missing to verified, never backwards.
    source = read(public_path)
    baseline, public_rows = public_figures(source)
    by_date = {d["date"]: d for d in days}
    for row in public_rows:
        day = by_date.get(row["date"])
        require(day is not None, f"public day {row['date']} missing from verified scope")
        current_draws = day.get("draws") or 0
        require(row.get("draws", 0) + row["missing"] == current_draws + day["missing"],
                f"public day {row['date']} counter range differs from verified scope")
        require(row.get("draws", 0) <= current_draws and row["missing"] >= day["missing"],
                f"public day {row['date']} regresses in verified scope")
        require(row.get("debitUSDT", 0) == row.get("draws", 0) * 128,
                f"public day {row['date']} debit mismatch")
    passed("public-and-private-share-counter-range")

    # 6. Pre-announcement payments stay separate from the operations window.
    require(days[0]["date"] == "2026-11-24" and (days[0].get("draws") or 0) == 5
            and (days[0].get("transactions") or 0) == 5, "pre-announcement mismatch")
    passed("pre-announcement-separated")

    # 7. Serial coverage: verified + missing equals the machine counter range.
    require(merged["draws"] + merged["missing"] == merged["delta"], "coverage arithmetic")
    counters = source["counters"]
    require([c["date"] for c in counters] == [d["date"] for d in days[:len(counters)]]
            and sum(c["delta"] for c in counters) == sum((d.get("delta") or 0) for d in days[:len(counters)]),
            "public counters mismatch")
    passed("counter-coverage")

    # 8. Deltas are computed snapshot-minus-baseline, never hand-written.
    current = dict(draws=merged["draws"], transactions=merged["transactions"],
                   batchTransactions=merged["batchTransactions"], missing=merged["missing"],
                   debitUSDT=merged["usdtWei"] // 10**18, gasWei=str(merged["gasWei"]),
                   through=days[-1]["date"])
    delta = dict(draws=current["draws"] - baseline["draws"],
                 transactions=current["transactions"] - baseline["transactions"],
                 batchTransactions=current["batchTransactions"] - baseline["batchTransactions"],
                 missing=current["missing"] - baseline["missing"],
                 debitUSDT=current["debitUSDT"] - baseline["debitUSDT"],
                 gasWei=str(merged["gasWei"] - baseline["gasWei"]))
    require(delta["debitUSDT"] == delta["draws"] * 128, "delta debit != delta draws*128")
    passed("delta-is-snapshot-minus-baseline")

    ratio = merged["draws"] / merged["delta"] if merged["delta"] else 0
    return dict(snapshot=dict(name=name, sha256=name[:-5]),
                scopes=scopes,
                preAnnouncement=public_rows[0],
                baseline=baseline, current=current, delta=delta,
                coverage=dict(delta=merged["delta"], missing=merged["missing"],
                              verified=merged["draws"], ratio=round(ratio, 6)),
                checks=checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="private research root (contains history.json)")
    parser.add_argument("--public", type=Path, default=ROOT / "web/binance-statistics.json",
                        help="reviewed public projection used as the baseline")
    parser.add_argument("--out", type=Path, help="write the JSON figures here")
    args = parser.parse_args()
    try:
        result = report(args.public, args.root)
    except Exception as exc:
        print(f"ALERT reconciliation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    raw = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        require(not args.out.resolve().is_relative_to(ROOT), "report output stays outside the checkout")
        args.out.write_text(raw)
    print(raw, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
