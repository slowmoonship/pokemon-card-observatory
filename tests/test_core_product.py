"""Product-core projection, build and regression checks for V1.1.0."""
import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from prepare import prepare

WEB = ROOT / "web"
REPORTS = ROOT / "reports/multi-pack"


def load(path):
    return json.loads(Path(path).read_text())


class CoreProductTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.product = load(WEB / "core-packs.json")
        cls.species = load(WEB / "core-species.json")
        cls.glob = load(WEB / "core-global.json")
        cls.manifest = load(REPORTS / "product-card-images.json")
        cls.rankings = load(REPORTS / "pack-card-rankings.json")
        cls.be = load(REPORTS / "pack-breakeven.json")
        cls.snap = load(REPORTS / "official-pack-snapshots.json")
        cls.cmp = load(REPORTS / "pack-comparison.json")
        cls.old_manifest = load(REPORTS / "card-image-manifest.json")
        cls.packs = {p["key"]: p for p in cls.product["packs"]}
        cls.be_by_key = {p["key"]: p for p in cls.be["core_packs"]}
        cls.man_packs = {p["key"]: p for p in cls.rankings["packs"]}

    def test_core_five_packs_order_images_and_exclusions(self):
        ordered = sorted(self.product["packs"], key=lambda p: p["price_usdt"])
        self.assertEqual([(p["key"], p["binance_name"], p["price_usdt"]) for p in ordered], [
            ("bronze", "Bronze", 28.0), ("silver", "Silver", 48.0), ("gold", "Gold", 88.0),
            ("lucky", "Lucky", 128.0), ("storm", "Storm", 184.0),
        ])
        for pack in self.product["packs"]:
            asset = pack["pack_image"]["asset"]
            self.assertTrue(asset.startswith("assets/packs/"))
            self.assertTrue((WEB / asset).is_file())
            if pack["key"] == "lucky":
                self.assertEqual(pack["pack_image"]["source_type"], "local_generic_pack_icon_official_public_image_not_available")
            else:
                self.assertEqual(pack["pack_image"]["source_type"], "official_public_gacha_pack_asset_animated_webp")
                self.assertTrue(pack["pack_image"]["source_url"].startswith("https://"))
        raw = (WEB / "core-packs.json").read_text()
        for excluded in ("One Piece", "Navigator", "Captain", "ODYSSEY 68", "Reward Pack", "PANDORA 248"):
            self.assertNotIn(excluded, raw)
        prov = self.product["image_provenance"]
        self.assertEqual(prov["unique_targets"], len(self.manifest["items"]))
        self.assertEqual(prov["existing_catalogue_matched"] + prov["existing_provisional"], prov["existing_reused"])
        self.assertEqual(prov["new_targets"], sum(1 for x in self.manifest["items"] if x.get("new_in_product_core_binance_rankings")))
        self.assertEqual(prov["unique_targets"], prov["existing_reused"] + prov["new_targets"])
        self.assertEqual(prov["all_targets_cached_in_repo_web_assets"], prov["unique_targets"])

    def test_binance_rankings_independently_sorted_and_denominated(self):
        for key, pack in self.packs.items():
            denominators = pack["rankings"]["denominators"]
            b = pack["rankings"]["binance"]["top10"]
            h = pack["rankings"]["historical"]["top10"]
            self.assertEqual(len(b), 10)
            self.assertEqual(len(h), 10)
            self.assertEqual([c["rank"] for c in b], list(range(1, 11)))
            self.assertEqual([c["rank"] for c in h], list(range(1, 11)))
            b_counts = [c["binance_observed_count"] for c in b]
            h_counts = [c["historical_count"] for c in h]
            self.assertEqual(b_counts, sorted(b_counts, reverse=True), key)
            self.assertEqual(h_counts, sorted(h_counts, reverse=True), key)
            for c in b:
                self.assertAlmostEqual(c["binance_observed_share"], c["binance_observed_count"] / denominators["binance_observed_slots"], places=6)
                self.assertAlmostEqual(c["historical_share"], c["historical_count"] / denominators["historical_slots"], places=6)
                self.assertTrue(c["image"].startswith("assets/cards/") and (WEB / c["image"]).is_file())
                self.assertTrue(c["name"])
                if not c["names"]["zh"]:
                    self.assertTrue(c["name_en"])
                self.assertTrue(c["grade"])
            for c in h:
                self.assertAlmostEqual(c["historical_share"], c["historical_count"] / denominators["historical_slots"], places=6)
                self.assertAlmostEqual(c["binance_observed_share"], c["binance_observed_count"] / denominators["binance_observed_slots"], places=6)
                self.assertTrue(c["image"].startswith("assets/cards/") and (WEB / c["image"]).is_file())
                self.assertTrue(c["names"]["zh"] and c["names"]["en"] and c["names"]["original"])
            # Missing Chinese name uses accurate English name and is not removed from ranking.
            if key == "bronze":
                # Missing Chinese name uses accurate English name and is not removed from ranking.
                mg = next((c for c in b if c["name_en"] == "Mega Gengar ex"), None)
                if mg is not None:
                    self.assertIsNone(mg["names"]["zh"])
                    self.assertEqual(mg["name"], "Mega Gengar ex")
                self.assertNotEqual([c["key"] for c in b[:5]], [c["key"] for c in h[:5]])
                self.assertEqual([c["key"] for c in h[:5]], [c["graded_card_key"] for c in self.man_packs["bronze"]["common_top5"]])
            # High/low ranked by median reference value of same graded identity.
            high = [c["reference_value_median_usd"] for c in pack["rankings"]["high_value"]["top10"]]
            low = [c["reference_value_median_usd"] for c in pack["rankings"]["low_value"]["top10"]]
            self.assertEqual(high, sorted(high, reverse=True))
            self.assertEqual(low, sorted(low))
            for c in pack["rankings"]["high_value"]["top10"] + pack["rankings"]["low_value"]["top10"]:
                self.assertTrue((WEB / c["image"]).is_file())

    def test_product_image_manifest_reuses_cache_and_adds_only_targets(self):
        old_by_key = {x["graded_card_key"]: x for x in self.old_manifest["items"]}
        new_by_key = {x["graded_card_key"]: x for x in self.manifest["items"]}
        self.assertEqual(self.manifest["existing_reused_count"], sum(1 for x in self.manifest["items"] if not x.get("new_in_product_core_binance_rankings")))
        self.assertEqual(self.manifest["new_target_count"], sum(1 for x in self.manifest["items"] if x.get("new_in_product_core_binance_rankings")))
        self.assertEqual(self.manifest["unique_target_identities"], len(new_by_key))
        self.assertEqual(len(new_by_key), len(self.manifest["items"]))
        for key, old in old_by_key.items():
            self.assertIn(key, new_by_key)
            item = new_by_key[key]
            self.assertTrue(item["source"]["source_url"].startswith("https://8nothtoc5ds7a0x3.public.blob.vercel-storage.com/graded-cards-renders/"))
            self.assertEqual(item["cached_file"], f"assets/cards/{key}.jpg")
        new_items = [x for x in self.manifest["items"] if x.get("new_in_product_core_binance_rankings")]
        self.assertGreaterEqual(len(new_items), 11)
        for item in self.manifest["items"]:
            asset = WEB / item["cached_file"]
            self.assertTrue(asset.is_file())
            self.assertEqual(hashlib.sha256(asset.read_bytes()).hexdigest(), item["cached_sha256"])
            self.assertTrue(item["source"]["source_url"].startswith("https://8nothtoc5ds7a0x3.public.blob.vercel-storage.com/graded-cards-renders/"))
            self.assertTrue(item["identity_checks"]["grade_identity_matches_ranking"])
            self.assertNotIn("/home/", item["cached_file"])
        self.assertIn("update_stats", self.manifest)

    def test_first_hour_unified_across_all_five_core_packs(self):
        for key, pack in self.packs.items():
            src = self.be_by_key[key]["draw_scenarios"]["1"]["buyback_scenarios"]["first_hour"]
            fh = pack["first_hour"]
            self.assertIsInstance(fh, dict, key)
            self.assertEqual(fh["data_status"], "modeled_retrospective_current_rule_not_actual_cash", key)
            self.assertEqual(pack["reference_panel"]["status"], "verified_historical_reference_value", key)
            for field in ("break_even_probability", "loss_probability", "median_payout_usd", "mean_profit_usd", "median_profit_usd", "mean_return_pct"):
                self.assertAlmostEqual(fh[field], src[field], places=4, msg=f"{key} {field}")
            self.assertAlmostEqual(fh["break_even_probability"] + fh["loss_probability"], 1.0, places=5)
            # No secondary bonus multiplier applied on top of Fair valueInUsd (especially for Lucky).
            self.assertAlmostEqual(fh["mean_payout_usd"], pack["historical"]["mean_usd"] * 0.9, places=3, msg=key)
        rows = {r["key"]: r for r in self.product["comparison"]}
        for key, row in rows.items():
            self.assertNotIn("first_hour_rank", row)
            self.assertTrue(row["in_buyback_ranking"], key)
            self.assertIsNone(row["buyback_unknown_reason"], key)
            src_fh = self.be_by_key[key]["draw_scenarios"]["1"]["buyback_scenarios"]["first_hour"]
            self.assertAlmostEqual(row["first_hour_mean_return_pct"], src_fh["mean_return_pct"], places=6)
            self.assertIsNotNone(row["first_hour_mean_return_pct"])
            self.assertAlmostEqual(row["first_hour_mean_profit_usd"], src_fh["mean_profit_usd"], places=4)
            self.assertAlmostEqual(row["first_hour_break_even_probability"], src_fh["break_even_probability"], places=6)
            self.assertAlmostEqual(row["first_hour_median_buyback_usd"], src_fh["median_payout_usd"], places=4)
            self.assertIsNotNone(row["median_reference_value_usd"])
            self.assertAlmostEqual(row["median_reference_value_usd"], next(p for p in self.cmp["core_packs"] if p["key"] == key)["historical_median_reference_value_usd"], places=2)

    def test_draw_scenarios_1_10_100_and_gold_182(self):
        for key, pack in self.packs.items():
            self.assertEqual(set(pack["draw_scenarios"]), {"1", "10", "100"})
            for n in ("1", "10", "100"):
                sc = pack["draw_scenarios"][n]
                src = self.be_by_key[key]["draw_scenarios"][n]
                self.assertAlmostEqual(sc["principal_usd"], src["principal_usd"], places=2)
                self.assertAlmostEqual(sc["reference_value"]["break_even_probability"], src["reference_value_break_even"]["break_even_probability"], places=5)
                self.assertEqual(sc["simulation"]["sets_eligible"], src["simulation"]["sets_eligible"])
                self.assertEqual(sc["simulation"]["sets_excluded"], src["simulation"]["sets_excluded"])
                if n == "100":
                    self.assertTrue(sc["is_research_scenario"])
                    self.assertTrue(sc["research_note"])
                else:
                    self.assertFalse(sc["is_research_scenario"])
                for window in ("first_hour", "hours_1_24", "hours_24_72"):
                    b = sc["buyback"][window]
                    expected = src["buyback_scenarios"][window]
                    self.assertEqual(b["data_status"], "modeled_retrospective_current_rule_not_actual_cash", f"{key} {n} {window}")
                    for field in ("break_even_probability", "mean_profit_usd", "median_profit_usd"):
                        self.assertAlmostEqual(b[field], expected[field], places=4)
            s100 = pack["draw_scenarios"]["100"]["simulation"]
            src100 = self.be_by_key[key]["draw_scenarios"]["100"]["simulation"]
            self.assertEqual(s100["sets_total"], src100["sets_total"])
            self.assertEqual(s100["sets_eligible"], src100["sets_eligible"])
            self.assertEqual(s100["sets_excluded"], src100["sets_excluded"])
            self.assertGreaterEqual(s100["sets_total"], 102 if key == "storm" else 150)

    def test_secondary_stats_scopes_and_doc_fixes(self):
        for pack in self.product["packs"]:
            hist = pack["historical"]
            self.assertEqual(sum(hist["histogram"]["counts"]), hist["slots"])
            self.assertEqual(len(hist["histogram"]["edges_usd"]), len(hist["histogram"]["counts"]) + 1)
            self.assertTrue(hist["quantiles"])
            self.assertIsNotNone(pack["pdi"]["observed_pdi"])
            self.assertEqual(pack["official_snapshot"]["observed_on"], self.snap["snapshot_date"])
            self.assertEqual(pack["official_snapshot"]["observed_at"], self.snap.get("snapshot_observed_at"))
            self.assertEqual(pack["tiers"]["official_observed_on"], self.snap["snapshot_date"])
            dates = self.product["dates"]
            for key_name in ("chain_event_covered_through_block", "chain_event_covered_through_day",
                             "completed_sets_archived_at", "official_config_observed_on",
                             "official_config_observed_at", "aggregate_generated_at", "site_published_at"):
                self.assertIn(key_name, dates)
            self.assertEqual(dates["valuation_date"], "unknown")
            self.assertIsNone(dates["site_published_at"])
            self.assertIn("bbbv_matching_limitation", self.product["methodology"])
            self.assertTrue("不是" in self.product["methodology"]["buyback_model"] or "not" in self.product["methodology"]["buyback_model"].lower())
        self.assertIn("pull-history", self.product["methodology"]["bbbv_matching_limitation"])
        self.assertIn("checkoutId", self.product["methodology"]["bbbv_matching_limitation"])
        doc = (ROOT / "docs/gate-data-v1.1.md").read_text()
        self.assertNotIn("Gold、Storm、Lucky 全部 Set 参与（102/102", doc)
        self.assertIn("BBBV 样本匹配口径限制", doc)
        audit = load(REPORTS / "valuation-field-audit.json")
        self.assertIn("public_draw_history_match_limitation", audit["evidence"])
        for row in audit["evidence"]["public_draw_history_samples"]:
            self.assertIn("limitation", row)
        # Derived dates must line up with their source metadata rather than "today".
        dates = self.product["dates"]
        self.assertEqual(dates["official_config_observed_on"], self.snap["snapshot_date"])
        self.assertEqual(dates["official_config_observed_at"], self.snap.get("snapshot_observed_at"))
        self.assertEqual(dates["fair_snapshot_collected_on"], max(p["historical_fair_statistics"]["data_dates"]["fair_snapshot_collected_on"] for p in self.snap["core_packs"]))
        self.assertEqual(dates["completed_sets_latest_draw_day"], max(p["historical_fair_statistics"]["data_dates"]["pool_draw_last_day"] for p in self.snap["core_packs"]))
        self.assertEqual(dates["aggregate_generated_at"], self.product["generated_at"])
        # No Ubuntu absolute paths in browser-facing assets/data.
        for file in ("core-packs.json", "core-species.json", "core-global.json", "core.js", "core.css", "index.html"):
            self.assertNotIn("/home/", (WEB / file).read_text(), file)

    def test_species_projection_filter_frequency_and_cards(self):
        self.assertEqual(len(self.species["packs"]), 5)
        self.assertGreaterEqual(len(self.species["species"]), 700)
        self.assertEqual(set(self.species["frequency"]), {"all", "bronze", "silver", "gold", "lucky", "storm"})
        for key in ("all", "bronze", "silver", "gold", "lucky", "storm"):
            values = self.species["frequency"][key]
            self.assertGreater(len(values), 100)
            self.assertAlmostEqual(sum(v["sh"] or 0 for v in values.values()), 1.0, places=5)
        for row in self.species["species"]:
            self.assertTrue(row["en"] and row["zh"])
            if row["portrait"]:
                self.assertTrue(row["portrait"].startswith("assets/dex/"))
                self.assertTrue((WEB / row["portrait"]).is_file())
        # Pikachu has specific cards with reference values in each pack and all-packs view.
        for key in ("all", "bronze", "silver", "gold", "lucky", "storm"):
            cards = self.species["cards"][key]["25"]
            self.assertGreater(len(cards), 0)
            self.assertTrue(all(c["n"] and c["v"] > 0 for c in cards))

    def test_global_projection_event_amounts_daily_and_scope(self):
        self.assertEqual(len(self.glob["packs"]), 5)
        self.assertEqual(set(p["key"] for p in self.glob["packs"]), set(self.packs))
        total = sum(p["binance_draws"] for p in self.glob["packs"])
        self.assertEqual(total, self.glob["totals"]["binance_draws"])
        self.assertAlmostEqual(sum(p["share_of_core_binance_draws"] for p in self.glob["packs"]), 1.0, places=4)
        self.assertEqual(sum(d["total"] for d in self.glob["daily"]), total)
        self.assertEqual(self.glob["daily"][-1]["date"], self.glob["dates"]["chain_event_covered_through_day"])
        self.assertEqual(self.glob["observed_on"], self.glob["dates"]["chain_event_covered_through_day"])
        self.assertEqual(self.glob["scope"]["log_scan_hi_block"], self.glob["dates"]["chain_event_covered_through_block"])
        self.assertEqual(self.product["dates"]["chain_event_covered_through_block"], self.glob["dates"]["chain_event_covered_through_block"])
        self.assertEqual(self.species["dates"], self.product["dates"])
        self.assertEqual(self.glob["dates"], self.product["dates"])
        self.assertEqual(len({self.product["data_version"], self.species["data_version"], self.glob["data_version"]}), 1)
        self.assertEqual(self.glob["scope"]["channel_label"], "Binance Wallet")
        self.assertEqual(self.glob["scope"]["event"], "CheckoutSuccess")
        self.assertIn("不是逐笔", self.glob["scope"]["data_basis"])
        self.assertTrue(any("USDT Transfer" in n and "不等同" in n for n in self.glob["notes"]))
        for p in self.glob["packs"]:
            self.assertGreater(p["checkout_success_events"], 0)
            self.assertGreater(p["event_recorded_usdt"], 0)
            self.assertEqual(p["first_block"] <= p["last_block"], True)
        # wallet_pnl_overview pure-aggregate validation
        import core_state
        ov_problems = []
        core_state.validate_wallet_pnl_overview(self.glob.get("wallet_pnl_overview"), ov_problems)
        self.assertEqual(ov_problems, [])
        for scope in ("all", "binance"):
            v = self.glob["wallet_pnl_overview"]["views"][scope]
            part = v["participation"]
            self.assertEqual(part["archived_wallets"] + part["unarchived_only_wallets"], part["total_wallets"])
            for mode in ("book_fair", "buyback_90pct"):
                blk = v[mode]
                self.assertEqual(blk["win_wallets"] + blk["loss_wallets"] + blk["even_wallets"], part["archived_wallets"])
                self.assertEqual(sum(b["wallets"] for b in v[f"buckets_{mode}"]), part["archived_wallets"])
            self.assertEqual(sum(t["wallets"] for t in v["draw_tiers"]["main"]), part["archived_wallets"])
            self.assertEqual(sum(t["draws"] for t in v["draw_tiers"]["main"]), part["archived_draws"])

    def test_prepare_copies_product_and_preserves_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            prepare(ROOT / "config/seed.json", site)
            for name in ("core.js", "core.css", "core-packs.json", "core-species.json", "core-global.json", "core-wallets.json"):
                self.assertTrue((site / name).is_file(), name)
            self.assertTrue((site / "archive.html").is_file())
            self.assertTrue((site / "app.js").is_file())
            self.assertTrue((site / "assets/cards").is_dir())
            self.assertTrue((site / "assets/packs").is_dir())
            html = (site / "index.html").read_text()
            self.assertIn("./core.js", html)
            self.assertNotIn("binance.js", html)
            for path in [site / "index.html", site / "core.js", site / "core.css", site / "core-packs.json", site / "core-species.json", site / "core-global.json", site / "core-wallets.json"]:
                self.assertNotIn("/home/", path.read_text())
            wallets = load(site / "core-wallets.json")
            packs = load(site / "core-packs.json")
            import core_state
            self.assertEqual(core_state.validate_wallets_document(wallets, packs), [])
            self.assertEqual(wallets["data_version"], packs["data_version"])
            self.assertEqual(wallets["dates"], packs["dates"])
            self.assertIn("钱包分析", (site / "index.html").read_text())
            html = (site / "core.js").read_text()
            self.assertIn("core-wallets.json", html)
            self.assertIn("renderWallets", html)
            self.assertEqual(len(packs["packs"]), 5)
            for pack in packs["packs"]:
                self.assertTrue((site / pack["pack_image"]["asset"]).is_file())
                for card in pack["rankings"]["binance"]["top10"]:
                    self.assertTrue((site / card["image"]).is_file())


if __name__ == "__main__":
    unittest.main()
