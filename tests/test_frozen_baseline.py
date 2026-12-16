"""Frozen V1.1.0 PRODUCT-CORE baseline regression tests (2026-12-15, 7ab9e61).

These fixtures preserve the original snapshot constants (145 card faces,
134 cached gate images, 182 Gold sets, 3,716 Fair sets, 889,881 slots) as an
immutable regression baseline. Current live artifacts are checked separately
by the dynamic tests and must only grow from this baseline.
"""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures/frozen-baseline-2026-12-15"


def load(name):
    return json.loads((FIX / name).read_text())


class FrozenBaselineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = load("frozen-summary.json")
        cls.product = load("core-packs.json")
        cls.snap = load("official-pack-snapshots.json")
        cls.be = load("pack-breakeven.json")
        cls.images = load("product-card-images.json")
        cls.coverage = load("coverage-matrix.json")

    def test_fixture_integrity(self):
        for name, digest in self.summary["files_sha256"].items():
            self.assertEqual(hashlib.sha256((FIX / name).read_bytes()).hexdigest(), digest, name)
        self.assertEqual(self.summary["git_commit"], "7ab9e617030a067f6973d26e9a80c29fa8c2b6ab")

    def test_frozen_snapshot_constants_are_preserved(self):
        self.assertEqual(self.summary["total_fair_sets"], 3716)
        self.assertEqual(self.summary["total_fair_slots"], 889881)
        self.assertEqual(self.summary["core_sets"], {"Bronze": 1504, "Silver": 1663, "Gold": 182, "Lucky": 171, "Storm": 102})
        self.assertEqual(self.summary["core_slots"], {"Bronze": 383961, "Silver": 342759, "Gold": 38128, "Lucky": 55709, "Storm": 39970})
        prov = self.product["image_provenance"]
        self.assertEqual((prov["unique_targets"], prov["existing_reused"], prov["new_targets"]), (145, 134, 11))
        self.assertEqual((prov["existing_catalogue_matched"], prov["existing_provisional"]), (14, 120))
        self.assertEqual(self.images["existing_reused_count"], 134)
        self.assertEqual(self.images["new_target_count"], 11)
        self.assertEqual(self.images["unique_target_identities"], 145)
        self.assertEqual(self.images["downloaded_ok"], 145)
        self.assertEqual(self.images["download_failed"], 0)
        gold = next(p for p in self.be["core_packs"] if p["key"] == "gold")
        self.assertEqual((gold["draw_scenarios"]["100"]["simulation"]["sets_total"], gold["draw_scenarios"]["100"]["simulation"]["sets_eligible"], gold["draw_scenarios"]["100"]["simulation"]["sets_excluded"]), (182, 182, 0))
        bronze = next(p for p in self.be["core_packs"] if p["key"] == "bronze")
        silver = next(p for p in self.be["core_packs"] if p["key"] == "silver")
        self.assertEqual(bronze["draw_scenarios"]["100"]["simulation"]["sets_excluded"], 261)
        self.assertEqual(silver["draw_scenarios"]["100"]["simulation"]["sets_excluded"], 373)
        self.assertEqual({p["binance_name"]: p["official_snapshot"]["snapshot_date"] for p in self.snap["core_packs"]}, {n: "2026-12-15" for n in ("Bronze", "Silver", "Gold", "Lucky", "Storm")})
        self.assertEqual(set(self.summary["rankings_top5"]), {"bronze", "silver", "gold", "lucky", "storm"})
        self.assertTrue(all(len(v) == 5 for k in self.summary["rankings_top5"].values() for v in k.values()))
        self.assertEqual(self.summary["rankings_denominators"]["gold"]["historical_completed_sets"], 182)
        self.assertEqual(sum(p["fair"]["discovered_sold_sets"] for p in self.coverage["packs"] if p["fair"]["discovered_sold_sets"] > 0), 3716)

    def test_current_artifacts_never_regress_below_frozen_baseline(self):
        current = json.loads((ROOT / "reports/multi-pack/official-pack-snapshots.json").read_text())
        cur = {p["binance_name"]: p["historical_fair_statistics"] for p in current["core_packs"]}
        for name, sets in self.summary["core_sets"].items():
            self.assertGreaterEqual(cur[name]["sets"], sets, name)
        for name, slots in self.summary["core_slots"].items():
            self.assertGreaterEqual(cur[name]["slots"], slots, name)
        cur_cov = json.loads((ROOT / "reports/multi-pack/coverage-matrix.json").read_text())
        self.assertGreaterEqual(sum(p["fair"]["discovered_sold_sets"] for p in cur_cov["packs"]), self.summary["total_fair_sets"])
        self.assertGreaterEqual(sum(p["fair"]["acquired_slots"] for p in cur_cov["packs"]), self.summary["total_fair_slots"])
        cur_product = json.loads((ROOT / "web/core-packs.json").read_text())
        self.assertGreaterEqual(cur_product["image_provenance"]["unique_targets"], 145)


if __name__ == "__main__":
    unittest.main()
