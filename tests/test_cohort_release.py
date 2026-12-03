"""The V0.4.1 public package stays a bounded chain projection."""
from pathlib import Path
import csv
import hashlib
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prepare import prepare


ROOT = Path(__file__).resolve().parents[1]
COHORT = ROOT / "web" / "cohort"
FORBIDDEN = {"memo", "player", "hint_price", "wallet", "insured", "valuation", "anchors", "selection"}


class CohortReleaseTests(unittest.TestCase):
    def test_package_is_complete_and_limited(self):
        overview = json.loads((COHORT / "overview.json").read_text(encoding="utf8"))
        nfts = json.loads((COHORT / "nfts.json").read_text(encoding="utf8"))
        self.assertEqual(overview["schema_version"], "0.4.1")
        self.assertEqual(overview["tracked_nfts"], 50)
        self.assertEqual(len(nfts["nfts"]), 50)
        self.assertEqual(sum(item["pilot_prefix"] for item in nfts["nfts"]), 10)
        self.assertGreater(overview["linked_payments"], overview["matched_buybacks"])
        self.assertEqual(overview["hold_seconds"]["condition"], "matched_buyback_only")
        self.assertIn("不是全市场统计", overview["statements"]["coverage_zh"])
        self.assertEqual(overview["overlap_with_v04_pilot"]["queue_prefix_mints"], 10)
        for path in COHORT.rglob("*.csv"):
            with path.open(newline="", encoding="utf8") as handle:
                header = next(csv.reader(handle))
            self.assertFalse(FORBIDDEN & set(header), path.name)

    def test_checksums_match_the_frozen_files(self):
        lines = (COHORT / "v041" / "SHA256SUMS").read_text(encoding="utf8").splitlines()
        self.assertGreaterEqual(len(lines), 20)
        for line in lines:
            digest, relative = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((COHORT / relative).read_bytes()).hexdigest(), digest)

    def test_prepare_ships_the_cohort_without_private_files(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "site"
            prepare(ROOT / "config/seed.json", destination)
            shipped = json.loads((destination / "cohort/overview.json").read_text(encoding="utf8"))
            self.assertEqual(shipped["tracked_nfts"], 50)
            self.assertTrue((destination / "cohort.js").is_file())
            self.assertFalse(list(destination.rglob("*private*")))
            self.assertFalse(list(destination.rglob("*.duckdb")))
            window = json.loads((destination / "activity/overview.json").read_text(encoding="utf8"))
            self.assertEqual(window["schema_version"], "0.5.0")
            self.assertEqual(window["closed_cycles"], 59)
            self.assertEqual(window["payments"], 168)
            self.assertTrue(window["complete"])
            nfts = (destination / "activity/nfts.json").read_text(encoding="utf8")
            self.assertNotIn('"player"', nfts)
            self.assertNotIn('"memo"', nfts)


if __name__ == "__main__":
    unittest.main()
