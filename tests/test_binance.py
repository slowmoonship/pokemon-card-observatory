import json
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from binance_analysis import experiment, imbalance, describe, species_distribution
from prepare import ROOT, prepare


class BinanceMetricsTest(unittest.TestCase):
    def test_pdi_boundaries_and_zero_species(self):
        self.assertIsNone(imbalance([], 3))
        self.assertIsNone(imbalance([Fraction(1)], 1))
        self.assertEqual(imbalance([Fraction(1, 2)] * 2, 2), 0)
        self.assertEqual(imbalance([Fraction(1)], 100), 100)
        self.assertEqual(imbalance([Fraction(1, 2)] * 2, 3), 50)

    def test_split_multi_species_exclude_unknown_and_deduplicate_asset(self):
        rows = [
            {"set_id": 156, "asset_id": "a", "printing_id": "example", "group": 0, "reference_usd_cents": 100},
            {"set_id": 157, "asset_id": "a", "printing_id": "example", "group": 0, "reference_usd_cents": 300},
            {"set_id": 157, "asset_id": "b", "printing_id": None, "group": None, "reference_usd_cents": 50},
        ]
        mapping = {(156, "a"): {1, 4}, (157, "a"): {1, 4}, (157, "b"): set()}
        report = species_distribution(rows, mapping, {1: ["A", "A"], 4: ["B", "B"], 9: ["C", "C"]})
        self.assertEqual((report["identified"], report["unknown"]), (2, 1))
        self.assertEqual((report["observedPdi"], report["fixedPdi"]), (0, 50))
        self.assertEqual(sum(row["share"] for row in report["species"]), 1)
        for row in report["species"]:
            self.assertEqual((row["count"], row["assets"], row["versions"]), (2, 1, 1))
            self.assertEqual(row["appearance"], 2 / 3)

    def test_finite_population_moments_and_bins(self):
        self.assertIsNone(experiment([100, 200], 1, 3, 12))
        full = experiment([100, 200, 300], 1, 3, 12, trials=50)
        self.assertEqual((full["mean"], full["sd"], full["upperHit"]), (600, 0, 1))
        self.assertEqual(set(full["quantiles"].values()), {600})
        sample = experiment([100, 200, 300], 1, 2, 12, trials=1000)
        self.assertAlmostEqual(sample["upperHit"], 2 / 3)
        self.assertAlmostEqual(sample["sd"] ** 2, 20000 / 3)
        counts = describe([100, 5000, 100000])
        self.assertEqual(counts["quantiles"][50], 5000)
        self.assertEqual(sum(row["count"] for row in counts["histogram"]), 3)

    def test_conditional_book_loss_and_monte_carlo_error(self):
        from binance_analysis import book_risk
        risk = book_risk([50, 80, 100, 110], 100)
        self.assertEqual((risk["meanShortfall"], risk["thresholdShare"]), (35, 0.5))
        self.assertAlmostEqual(risk["mc95"][0], 0.150039, places=5)
        self.assertIsNone(book_risk([100], 100)["meanShortfall"])
        self.assertGreater(book_risk([50]*100, 100)["mc95"][1], 0)

    def test_public_builder_keeps_research_out_and_archive_in(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            prepare(ROOT / "config/seed.json", path)
            self.assertTrue((path / "archive.html").is_file())
            self.assertNotIn("data-research", (path / "index.html").read_text())
            self.assertFalse((path / "binance-research.json").exists())
            self.assertFalse(any(path.rglob("*.sqlite")))
            self.assertEqual(set(json.loads((path / "collection-catalogue.json").read_text())),
                             {"species", "cards", "pools"})


if __name__ == "__main__":
    unittest.main()
