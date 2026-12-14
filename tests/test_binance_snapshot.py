"""Audit the reviewed projection without loading any provider data."""
import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit


class BinanceSnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        web = Path(__file__).resolve().parents[1] / "web"
        cls.data = json.loads((web / "binance-statistics.json").read_text())
        pools = json.loads((web / "collection-catalogue.json").read_text())["pools"]
        cls.totals = {str(pool["id"]): pool["slots"] for pool in pools}
        cls.totals["all"] = sum(cls.totals.values())

    def test_utc_coverage_batches_and_gas(self):
        days = self.data["days"]
        self.assertEqual([d["date"] for d in days], [f"2026-12-{i:02}" for i in range(3, 13)])
        for before, after in zip(days, days[1:]):
            self.assertEqual(before["lastBlock"] + 1, after["firstBlock"])
            self.assertEqual(before["closeSupply"], after["openSupply"])
        for d in days:
            self.assertEqual(sum(d["batches"].values()), d["transactions"])
            self.assertEqual(sum(int(n) * k for n, k in d["batches"].items()), d["draws"])
            self.assertEqual(d["unitUSDT"], 128)
            self.assertGreater(int(d["gasWei"]), 0)
        self.assertEqual(sum(d["transactions"] for d in days), 4676)
        self.assertEqual(sum(d["draws"] for d in days), 6556)
        self.assertEqual(sum(int(d["gasWei"]) for d in days), 56918736380076210)

    def test_supply_and_sample_have_separate_denominators(self):
        for d in self.data["days"]:
            self.assertEqual(d["closeSupply"] - d["openSupply"], d["mint"] - d["burn"])
            self.assertNotIn("redemptions", d)
        snapshot = self.data["ownership"]
        self.assertLessEqual(snapshot["sampleInventory"],snapshot["sample"])
        self.assertEqual(snapshot["height"],self.data["days"][-1]["lastBlock"])
        self.assertEqual(snapshot["supply"],self.data["days"][-1]["closeSupply"])
        self.assertLess(snapshot["sample"], self.totals["all"])
        self.assertLess(snapshot["sampleInventory"], snapshot["inventory"])
        self.assertLess(snapshot["inventory"], snapshot["supply"])

    def test_public_species_and_rounded_bands(self):
        self.assertEqual(set(self.data), {"days", "windows", "ownership", "counters", "sharedBuybacks", "redemption", "history", "lifecycle"})
        self.assertEqual(self.data["windows"].keys(), self.totals.keys())
        for key, w in self.data["windows"].items():
            self.assertEqual(w["identified"] + w["unknown"], self.totals[key])
            self.assertLessEqual(abs(sum(w["relativeValuePercent"]) - 100), 2)
            self.assertNotIn("values", w)
            ranked = sorted(w["species"], key=lambda r: -r["share"])
            self.assertAlmostEqual(sum(r["share"] for r in ranked[:10]), w["top10Share"], delta=0.000006)
            for r in ranked:
                self.assertGreater(r["share"], 0)
                self.assertLessEqual(r["assets"], r["count"])
                self.assertAlmostEqual(r["appearance"], r["count"] / self.totals[key], delta=1e-7)
                self.assertEqual(set(r), set("id names count assets versions share appearance".split()))

    def test_edition_ranks_only_publish_reviewed_fields_and_text_links(self):
        for key in self.totals:
            rows = self.data["windows"][key]["cards"]
            if key != "all":
                self.assertEqual(rows, [])
                continue
            self.assertEqual(len(rows), 20)
            counts = [row["count"] for row in rows]
            self.assertEqual(counts[:10], sorted(counts[:10], reverse=True))
            self.assertEqual(counts[10:], sorted(counts[10:]))
            self.assertGreaterEqual(min(counts[:10]), max(counts[10:]))
            for r in rows:
                self.assertEqual(set(r), set("name names series number language year grade species count rarity source key share".split()))
                self.assertAlmostEqual(r["share"], r["count"] / self.totals[key], delta=1e-7)
                source = urlsplit(r["source"])
                self.assertEqual(source.scheme, "https")
                self.assertEqual(source.hostname, {"ja": "www.pokemon-card.com", "en": "www.tcgdex.net"}[r["language"]])
                self.assertTrue(source.path.startswith(("/database/", "/card-search/details.php/card/")))
