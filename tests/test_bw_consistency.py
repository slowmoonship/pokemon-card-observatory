"""Mandatory data-consistency gates for Binance report figures."""
import hashlib
import json
from pathlib import Path
import sys
import unittest
import unittest.mock
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bw_report
from bw_archive import put

UNIT = 128 * 10**18


def history_day(date, delta, missing, draws=0, tx=0, batch=0, gas=100):
    day = dict(date=date, delta=delta, missing=missing)
    if draws:
        day.update(draws=draws, transactions=tx, checkouts=tx, batchTransactions=batch,
                   usdtWei=draws * UNIT, gasWei=gas)
    return day


def public_row(date, missing, draws=0, tx=0, batch=0, gas="100"):
    row = dict(date=date, missing=missing)
    if draws:
        row.update(draws=draws, transactions=tx, batches=batch,
                   gasWei=gas, debitUSDT=draws * 128)
    return row


class Fixture:
    """One consistent private root + public projection covering three scopes."""

    def __init__(self, root):
        self.root = Path(root)
        days = [history_day("2026-11-24", 5, 0, draws=5, tx=5),
                history_day("2026-11-25", 10, 10),
                history_day("2026-11-26", 20, 4, draws=16, tx=10, batch=2, gas=200)]
        history = dict(days=days, total=dict(
            draws=21, transactions=15, checkouts=15, batchTransactions=2,
            missing=14, delta=35, usdtWei=str(21 * UNIT), gasWei="300"))
        put(self.root / "history.json", history)
        (self.root / "daily").mkdir()
        daily = dict(days=[dict(date="2026-11-27", draws=3, transactions=2, checkouts=2,
                                batchTransactions=1, usdtWei=str(3 * UNIT), gasWei="50",
                                firstBlock=100, lastBlock=200, openSupply=10, closeSupply=13)],
                     anchor="0x0")
        put(self.root / "daily/complete.json", daily)
        self.merged = dict(draws=24, transactions=17, checkouts=17, batchTransactions=3,
                           missing=14, delta=38, usdtWei=str(24 * UNIT), gasWei="350")
        put(self.root / "coverage.json", dict(paid=16, missingShards=7, pendingReceipts=0))
        self.write_snapshot(self.merged)
        candidate = dict(history=dict(
            preAnnouncement=public_row("2026-11-24", 0, draws=5, tx=5),
            operations=[public_row("2026-11-25", 10),
                        public_row("2026-11-26", 4, draws=16, tx=10, batch=2, gas="200"),
                        public_row("2026-11-27", 0, draws=3, tx=2, batch=1, gas="50")]))
        put(self.root / "candidate.json", candidate)
        self.public = dict(
            history=dict(preAnnouncement=public_row("2026-11-24", 0, draws=5, tx=5),
                         operations=[public_row("2026-11-25", 10),
                                     public_row("2026-11-26", 4, draws=16, tx=10, batch=2, gas="200")]),
            counters=[dict(date="2026-11-24", delta=5), dict(date="2026-11-25", delta=10),
                      dict(date="2026-11-26", delta=20)])
        put(self.root / "public.json", self.public)

    def write_snapshot(self, total):
        raw = json.dumps(dict(history=dict(total=total))).encode()
        name = hashlib.sha256(raw).hexdigest() + ".json"
        (self.root / "snapshots").mkdir(exist_ok=True)
        (self.root / "snapshots" / name).write_bytes(raw)
        put(self.root / "snapshots/current.json", dict(name=name))
        return name


class Consistency(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.fixture = Fixture(self.tmp.name)
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_candidate_gas_and_batch_drift(self):
        for key in ('gasWei','batches'):
            candidate = bw_report.read(self.root/'candidate.json')
            day = candidate['history']['operations'][-1]
            original = day[key]
            day[key] = 999
            put(self.root/'candidate.json', candidate)
            with self.assertRaisesRegex(ValueError, 'candidate row'):
                self.figures()
            day[key] = original
            put(self.root/'candidate.json', candidate)

    def figures(self):
        return bw_report.report(self.root / "public.json", self.root)

    def test_totals_equal_sum_of_days(self):
        result = self.figures()
        self.assertEqual(result["current"]["draws"], 24)
        self.assertEqual(result["current"]["transactions"], 17)
        self.assertEqual(result["current"]["debitUSDT"], 24 * 128)
        self.assertEqual(result["current"]["batchTransactions"], 3)

    def test_delta_is_new_snapshot_minus_old(self):
        result = self.figures()
        self.assertEqual(result["baseline"]["draws"], 21)
        self.assertEqual(result["delta"], dict(draws=3, transactions=2, batchTransactions=1,
                                               missing=0, debitUSDT=384, gasWei="50"))

    def test_debit_equals_128_per_draw(self):
        result = self.figures()
        self.assertEqual(result["current"]["debitUSDT"], result["current"]["draws"] * 128)
        self.assertEqual(result["delta"]["debitUSDT"], result["delta"]["draws"] * 128)

    def test_pre_announcement_separated(self):
        result = self.figures()
        self.assertEqual(result["preAnnouncement"]["date"], "2026-11-24")
        self.assertEqual(result["preAnnouncement"]["transactions"], 5)
        self.assertEqual(result["scopes"]["dailyDays"], ["2026-11-27"])

    def test_coverage_ratio_reconciles(self):
        result = self.figures()
        coverage = result["coverage"]
        self.assertEqual(coverage["verified"] + coverage["missing"], coverage["delta"])
        self.assertAlmostEqual(coverage["ratio"], 24 / 38, places=5)

    def test_mixed_scope_snapshot_rejected(self):
        # A snapshot whose totals exclude the daily scope must not pass.
        history_only = dict(self.fixture.merged, draws=21, transactions=15, checkouts=15,
                            batchTransactions=2, delta=35, usdtWei=str(21 * UNIT), gasWei="300")
        self.fixture.write_snapshot(history_only)
        with self.assertRaisesRegex(ValueError, "snapshot total"):
            self.figures()

    def test_scope_overlap_rejected(self):
        days = [dict(d, missing=0, delta=d["draws"])
                for d in bw_report.read(self.root / "daily/complete.json")["days"]]
        days[0]["date"] = "2026-11-26"
        put(self.root / "daily/complete.json", dict(days=days, anchor="0x0"))
        with self.assertRaisesRegex(ValueError, "scope seam"):
            self.figures()

    def test_snapshot_checksum_enforced(self):
        name = bw_report.read(self.root / "snapshots/current.json")["name"]
        (self.root / "snapshots" / name).write_bytes(b"corrupted")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.figures()

    def test_public_regression_rejected(self):
        self.fixture.public["history"]["operations"][1]["draws"] = 15
        put(self.root / "public.json", self.fixture.public)
        with self.assertRaisesRegex(ValueError, "public day 2026-11-26"):
            self.figures()
        self.fixture.public["history"]["operations"][1].update(draws=17, missing=3,
                                                               debitUSDT=17 * 128)
        put(self.root / "public.json", self.fixture.public)
        with self.assertRaisesRegex(ValueError, "regresses"):
            self.figures()

    def test_candidate_scope_rejected(self):
        candidate = bw_report.read(self.root / "candidate.json")
        candidate["history"]["operations"][-1]["debitUSDT"] = 999
        put(self.root / "candidate.json", candidate)
        with self.assertRaisesRegex(ValueError, "candidate row 2026-11-27"):
            self.figures()

    def test_main_exit_codes(self):
        out = self.root / "figures.json"
        argv = ["bw_report.py", str(self.root), "--public", str(self.root / "public.json"),
                "--out", str(out)]
        with unittest.mock.patch.object(sys, "argv", argv):
            self.assertEqual(bw_report.main(), 0)
        result = json.loads(out.read_text())
        self.assertIn("delta-is-snapshot-minus-baseline", result["checks"])
        self.fixture.write_snapshot(dict(self.fixture.merged, draws=1))
        with unittest.mock.patch.object(sys, "argv", argv):
            self.assertEqual(bw_report.main(), 1)

    def test_reviewed_public_file_invariants(self):
        public = json.loads((Path(__file__).resolve().parents[1]
                             / "web/binance-statistics.json").read_text())
        history = public["history"]
        rows = [history["preAnnouncement"], *history["operations"]]
        for row in rows:
            if row.get("draws"):
                self.assertEqual(row["debitUSDT"], row["draws"] * 128)
                self.assertLessEqual(row["batches"], row["transactions"])
        self.assertEqual(history["preAnnouncement"]["date"], "2026-11-24")
        self.assertEqual([c["date"] for c in public["counters"]], [r["date"] for r in rows])
        for counter, row in zip(public["counters"], rows):
            self.assertEqual(counter["delta"], row.get("draws", 0) + row["missing"])


if __name__ == "__main__":
    unittest.main()
