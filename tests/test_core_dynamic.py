"""Dynamic data, formula, image-update and publication-safety tests."""
import copy
import datetime as dt
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/multi_pack"))
import build_product_data as bpd
import core_state
import wallet_holdings as wh

WEB = ROOT / "web"
REPORTS = ROOT / "reports/multi-pack"
FROZEN = ROOT / "tests/fixtures/frozen-baseline-2026-12-15"


def load(path):
    return json.loads(Path(path).read_text())


class DynamicArtifactTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.product = load(WEB / "core-packs.json")
        cls.species = load(WEB / "core-species.json")
        cls.glob = load(WEB / "core-global.json")
        cls.snap = load(REPORTS / "official-pack-snapshots.json")
        cls.rk = load(REPORTS / "pack-card-rankings.json")
        cls.be = load(REPORTS / "pack-breakeven.json")
        cls.frozen = load(FROZEN / "frozen-summary.json")

    def test_new_sets_increase_stats_and_update_denominators_and_sorting(self):
        cur_sets = {p["binance_name"]: p["historical_fair_statistics"]["sets"] for p in self.snap["core_packs"]}
        cur_slots = {p["binance_name"]: p["historical_fair_statistics"]["slots"] for p in self.snap["core_packs"]}
        for name in cur_sets:
            self.assertGreaterEqual(cur_sets[name], self.frozen["core_sets"][name], name)
            self.assertGreaterEqual(cur_slots[name], self.frozen["core_slots"][name], name)
        self.assertGreater(sum(cur_sets.values()), sum(self.frozen["core_sets"].values()))
        rk_by = {p["binance_name"]: p for p in self.rk["packs"]}
        snap_by = {p["binance_name"]: p for p in self.snap["core_packs"]}
        product_by = {p["binance_name"]: p for p in self.product["packs"]}
        for name in cur_sets:
            hist = snap_by[name]["historical_fair_statistics"]
            rk = rk_by[name]
            self.assertEqual(rk["denominators"]["historical_slots"], hist["slots"])
            self.assertEqual(rk["denominators"]["historical_completed_sets"], hist["sets"])
            self.assertLessEqual(rk["denominators"]["binance_observed_slots"], hist["slots"])
            for list_key, count_key, share_key, denom_key in [
                ("common_top10", "historical_count", "historical_share", "historical_slots"),
                ("high_value_top10", "reference_value_median_usd", None, None),
                ("low_value_top10", "reference_value_median_usd", None, None),
            ]:
                rows = rk.get(list_key) or []
                self.assertEqual(len(rows), 10, (name, list_key))
                values = [r[count_key] for r in rows]
                if list_key == "common_top10":
                    self.assertEqual(values, sorted(values, reverse=True), (name, list_key))
                elif list_key == "high_value_top10":
                    self.assertEqual(values, sorted(values, reverse=True))
                else:
                    self.assertEqual(values, sorted(values))
            for card in rk["common_top10"]:
                self.assertAlmostEqual(card["historical_share"], card["historical_count"] / hist["slots"], places=6)
            prod = product_by[name]
            self.assertEqual(prod["rankings"]["denominators"]["historical_slots"], hist["slots"])
            self.assertEqual(prod["rankings"]["denominators"]["historical_completed_sets"], hist["sets"])
            b_counts = [c["binance_observed_count"] for c in prod["rankings"]["binance"]["top10"]]
            self.assertEqual(b_counts, sorted(b_counts, reverse=True))

    def test_wallets_payload_included_in_content_data_version(self):
        wallets = load(WEB / "core-wallets.json")
        self.assertEqual(core_state.validate_wallets_document(wallets, self.product), [])
        v1 = bpd.content_data_version(self.product, self.species, self.glob, wallets)
        modified = copy.deepcopy(wallets)
        modified["views"]["all"]["boards"]["holding_count"][0]["holdings_count"] += 1
        v2 = bpd.content_data_version(self.product, self.species, self.glob, modified)
        self.assertNotEqual(v1, v2)
        # Volatile metadata inside the wallets payload is still ignored.
        same = copy.deepcopy(wallets)
        same["generated_at"] = "2000-01-01T00:00:00+00:00"
        same["data_version"] = "v1.1.0-ignored"
        self.assertEqual(v1, bpd.content_data_version(self.product, self.species, self.glob, same))

    def test_repeated_ingest_and_projection_have_no_duplicate_records(self):
        items = self.product["packs"]
        self.assertEqual(len({p["key"] for p in items}), 5)
        manifest = load(REPORTS / "product-card-images.json")
        keys = [x["graded_card_key"] for x in manifest["items"]]
        self.assertEqual(len(keys), len(set(keys)))
        daily = [d["date"] for d in self.glob["daily"]]
        self.assertEqual(daily, sorted(set(daily)))
        species_dex = [s["dex"] for s in self.species["species"]]
        self.assertEqual(len(species_dex), len(set(species_dex)))
        for p in self.rk["packs"]:
            for grp in ("common_top10", "high_value_top10", "low_value_top10"):
                gks = [c["graded_card_key"] for c in p[grp]]
                self.assertEqual(len(gks), len(set(gks)))
            complete = [c["graded_card_key"] for c in p["common_complete_candidate_ranking"]]
            self.assertEqual(len(complete), len(set(complete)))
        # Same data content yields the same deterministic data_version (volatile timestamps excluded).
        v1 = bpd.content_data_version({**self.product, "generated_at": "2000-01-01T00:00:00+00:00"}, self.species, self.glob)
        v2 = bpd.content_data_version(self.product, self.species, self.glob)
        self.assertEqual(v1, v2)
        self.assertTrue(self.product["data_version"].startswith("v1.1.0-"))

    def test_unknown_metrics_are_not_filled_with_zero(self):
        # Lucky live official snapshot fields remain builder-gated (None, never filled with 0),
        # while Lucky buyback scenarios are now modeled uniformly with the other four core packs.
        lucky = next(p for p in self.product["packs"] if p["key"] == "lucky")
        self.assertIsNone(lucky["official_snapshot"]["expected_value_metadata_usd"])
        self.assertIsNone(lucky["official_snapshot"]["active_set_expected_value_usd"])
        self.assertIsNone(lucky["official_snapshot"]["current_live_pool_max_bbbv_usd"])
        self.assertIsInstance(lucky["first_hour"], dict)
        self.assertEqual(lucky["first_hour"]["data_status"], "modeled_retrospective_current_rule_not_actual_cash")
        row = next(r for r in self.product["comparison"] if r["key"] == "lucky")
        self.assertTrue(row["in_buyback_ranking"])
        self.assertIsNone(row["buyback_unknown_reason"])
        self.assertIsNotNone(row["first_hour_break_even_probability"])
        self.assertIsNotNone(row["first_hour_median_buyback_usd"])
        self.assertIsNotNone(row["first_hour_mean_profit_usd"])
        self.assertIsNotNone(row["first_hour_mean_return_pct"])
        for n in ("1", "10", "100"):
            for window in ("first_hour", "hours_1_24", "hours_24_72"):
                b = lucky["draw_scenarios"][n]["buyback"][window]
                self.assertEqual(b["data_status"], "modeled_retrospective_current_rule_not_actual_cash")
                self.assertIn("break_even_probability", b)
                self.assertIn("mean_profit_usd", b)
        src_lucky = next(p for p in self.be["core_packs"] if p["key"] == "lucky")
        for n in ("1", "10", "100"):
            for window in ("first_hour", "hours_1_24", "hours_24_72"):
                self.assertEqual(src_lucky["draw_scenarios"][n]["buyback_scenarios"][window]["data_status"], "modeled_retrospective_current_rule_not_actual_cash")

    def test_dates_are_derived_and_distinct(self):
        dates = self.product["dates"]
        self.assertEqual(self.species["dates"], dates)
        self.assertEqual(self.glob["dates"], dates)
        self.assertEqual(self.product["generated_at"], dates["aggregate_generated_at"])
        self.assertEqual(dates["official_config_observed_on"], self.snap["snapshot_date"])
        self.assertEqual(dates["official_config_observed_at"], self.snap.get("snapshot_observed_at"))
        self.assertEqual(dates["chain_event_covered_through_block"], self.glob["scope"]["log_scan_hi_block"])
        self.assertEqual(dates["completed_sets_latest_draw_day"], max(p["historical_fair_statistics"]["data_dates"]["pool_draw_last_day"] for p in self.snap["core_packs"]))
        self.assertEqual(dates["fair_snapshot_collected_on"], max(p["historical_fair_statistics"]["data_dates"]["fair_snapshot_collected_on"] for p in self.snap["core_packs"]))
        self.assertEqual(dates["completed_sets_archived_on"], dates["completed_sets_archived_at"][:10])
        self.assertEqual(
            dates["data_observed_on"],
            max(
                dates["chain_event_covered_through_day"],
                dates["completed_sets_latest_draw_day"],
                dates["official_config_observed_on"],
            ),
        )
        self.assertEqual(dates["valuation_date"], "unknown")
        self.assertIsNone(dates["site_published_at"])
        self.assertTrue(dates["completed_sets_archived_at"])
        # Key timestamps remain distinct even when all four calendar days legitimately converge on the same UTC date.
        self.assertNotEqual(dates["official_config_observed_at"], dates["aggregate_generated_at"])
        self.assertNotEqual(dates["completed_sets_archived_at"], dates["aggregate_generated_at"])
        agg_day = dt.datetime.fromisoformat(dates["aggregate_generated_at"]).astimezone(dt.timezone.utc).date()
        today_utc = dt.datetime.now(dt.timezone.utc).date()
        for key in (
            "chain_event_covered_through_day",
            "completed_sets_latest_draw_day",
            "fair_snapshot_collected_on",
            "official_config_observed_on",
        ):
            raw = dates.get(key)
            self.assertIsInstance(raw, str, key)
            self.assertRegex(raw, r"^\d{4}-\d{2}-\d{2}$", key)
            parsed = dt.date.fromisoformat(raw)
            self.assertLessEqual(parsed, agg_day, key)
            self.assertLessEqual(parsed, today_utc, key)

    def test_derive_dates_maps_distinct_sources_without_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            evidence = Path(td)
            (evidence / "raw/chain").mkdir(parents=True)
            (evidence / "raw/chain/rpc-state.json").write_text(json.dumps({"covered_to": 250}))
            for name, ts in (("pack_a", "2026-12-14T11:22:33+00:00"), ("pack_b", "2026-12-13T05:00:00+00:00")):
                d = evidence / "raw/fair/lists" / name
                d.mkdir(parents=True)
                (d / "meta.json").write_text(json.dumps({"fetched_at": ts}))
            obs = sqlite3.connect(":memory:")
            obs.execute("CREATE TABLE sets(collected_at TEXT, chain_last_day TEXT)")
            obs.execute("INSERT INTO sets VALUES (?, ?)", ("2026-12-12T08:00:00+00:00", "2026-12-11"))
            obs.execute("INSERT INTO sets VALUES (?, ?)", ("2026-12-13T09:30:00+00:00", "2026-12-12"))
            ch = sqlite3.connect(":memory:")
            ch.row_factory = sqlite3.Row
            ch.execute("CREATE TABLE day_boundaries(day TEXT, first_block INTEGER)")
            ch.executemany(
                "INSERT INTO day_boundaries VALUES (?, ?)",
                [("2026-12-15", 100), ("2026-12-16", 200), ("2026-12-17", 300)],
            )
            snapshots = {
                "snapshot_date": "2026-12-17",
                "snapshot_observed_at": "2026-12-17T04:05:06+00:00",
            }
            try:
                derived = bpd.derive_dates(evidence, obs, ch, snapshots)
            finally:
                obs.close()
                ch.close()
            self.assertEqual(derived["chain_event_covered_through_block"], 250)
            self.assertEqual(derived["chain_event_covered_through_day"], "2026-12-16")
            self.assertEqual(derived["completed_sets_latest_draw_day"], "2026-12-12")
            self.assertEqual(derived["completed_sets_archived_at"], "2026-12-13T09:30:00+00:00")
            self.assertEqual(derived["completed_sets_archived_on"], "2026-12-13")
            self.assertEqual(derived["fair_snapshot_collected_on"], "2026-12-14")
            self.assertEqual(derived["official_config_observed_on"], "2026-12-17")
            self.assertEqual(derived["official_config_observed_at"], "2026-12-17T04:05:06+00:00")
            self.assertEqual(derived["data_observed_on"], "2026-12-17")
            self.assertEqual(derived["valuation_date"], "unknown")
            self.assertIsNone(derived["site_published_at"])
            self.assertEqual(
                len({
                    derived["chain_event_covered_through_day"],
                    derived["completed_sets_latest_draw_day"],
                    derived["fair_snapshot_collected_on"],
                    derived["official_config_observed_on"],
                }),
                4,
            )
            self.assertNotEqual(derived["official_config_observed_at"], derived["aggregate_generated_at"])
            self.assertNotEqual(derived["completed_sets_archived_at"], derived["aggregate_generated_at"])

    def test_daily_trend_marks_ongoing_utc_day_as_incomplete(self):
        days = self.glob["daily"]
        self.assertTrue(days)
        covered_day = self.glob["dates"]["chain_event_covered_through_day"]
        for i, row in enumerate(days):
            self.assertIsInstance(row["incomplete"], bool)
            self.assertIsInstance(row["complete"], bool)
            self.assertNotEqual(row["incomplete"], row["complete"])
            if i < len(days) - 1:
                self.assertFalse(row["incomplete"], row["date"])
                self.assertTrue(row["complete"], row["date"])
        last = days[-1]
        if last["date"] == covered_day:
            self.assertTrue(last["incomplete"])
            self.assertFalse(last["complete"])
        else:
            self.assertTrue(last["complete"])
        self.assertTrue(any("不完整当日" in n for n in self.glob["notes"]))
        frontend = (ROOT / "web/core.js").read_text()
        self.assertIn("incomplete-day", frontend)
        self.assertIn("不完整当日", frontend)
        self.assertIn("Incomplete UTC day", frontend)
        self.assertIn("incompleteScope", frontend)

    def test_mean_return_uses_raw_precision_not_rounded_display_amounts(self):
        for row in self.product["comparison"]:
            src = next(p for p in self.be["core_packs"] if p["key"] == row["key"])["draw_scenarios"]["1"]["buyback_scenarios"]["first_hour"]
            self.assertEqual(row["first_hour_mean_return_pct"], src["mean_return_pct"])
            # Exact raw ratio from the integer-derived summary, not reconstructed from rounded USD display.
            raw_ratio = (src["mean_payout_usd"] - src["principal_usd"]) / src["principal_usd"] * 100
            self.assertAlmostEqual(row["first_hour_mean_return_pct"], raw_ratio, places=3)
            self.assertEqual(round(row["first_hour_mean_return_pct"], 6), src["mean_return_pct"])
        frontend = (ROOT / "web/core.js").read_text()
        self.assertNotIn("first_hour_rank", frontend)
        self.assertNotIn("rank-badge", frontend)

    def test_lucky_unified_buyback_and_no_double_count_redline(self):
        import gate_data as gd
        # 1. Exact formula & unrounded mean_return_pct check on synthetic Lucky slots (cost=128 USDT)
        # Choose values where rounded mean_profit/128 differs from exact unrounded mean_profit/128.
        # 3 slots: 10000 ($100), 15000 ($150), 18500 ($185) -> mean = 14500 cents ($145.00)
        # 90% payouts (1e-4 USD): 900000, 1350000, 1665000 -> mean_u = 1305000 ($130.50), principal = 1280000
        # Use 3 slots: 10001, 14000, 15000 -> mean_cents = 13000.333333...
        # 90%: mean_u = 1170030.0, profit = -109970 -> mean_return_pct = -109970 / 1280000 * 100 = -8.59140625 -> -8.591406
        hist_90 = {10001 * 90: 1, 14000 * 90: 1, 15000 * 90: 1}
        s90 = gd.weighted_summary(hist_90, 128 * 10000, 10000.0)
        exact_ret_90 = round((s90["_mean_u"] - 128 * 10000) / (128 * 10000) * 100, 6)
        self.assertEqual(exact_ret_90, round((1170030.0 - 1280000) / 1280000 * 100, 6))
        self.assertEqual(s90["break_even_probability"], round(1 / 3, 6))
        # Verify 85% and 50% exact integer math on the same Lucky slots (no secondary bonus!)
        for rate, exp_wins in ((85, 0), (50, 0)):
            h_r = {10001 * rate: 1, 14000 * rate: 1, 15000 * rate: 1}
            sr = gd.weighted_summary(h_r, 128 * 10000, 10000.0)
            self.assertEqual(sr["break_even_probability"], round(exp_wins / 3, 6))
            self.assertAlmostEqual(sr["mean_payout_usd"], (10001 + 14000 + 15000) / 3 / 100.0 * rate / 100.0, places=4)
        # 2. Live Lucky artifact check: unified first_hour, 85%, 50%, no double-counted bonus
        lucky = next(p for p in self.product["packs"] if p["key"] == "lucky")
        fh = lucky["first_hour"]
        self.assertIsInstance(fh, dict)
        self.assertEqual(fh["principal_usd"], 128.0)
        self.assertAlmostEqual(fh["mean_payout_usd"], lucky["historical"]["mean_usd"] * 0.9, places=3)
        self.assertAlmostEqual(fh["median_payout_usd"], lucky["historical"]["median_usd"] * 0.9, places=3)
        # Unrounded mean_return_pct check: exact ratio matches pack-breakeven and is within 1e-3 of display mean_profit/128
        src_lucky_fh = next(p for p in self.be["core_packs"] if p["key"] == "lucky")["draw_scenarios"]["1"]["buyback_scenarios"]["first_hour"]
        self.assertEqual(fh["mean_return_pct"], src_lucky_fh["mean_return_pct"])
        self.assertAlmostEqual(fh["mean_return_pct"], fh["mean_profit_usd"] / 128.0 * 100.0, places=2)
        # 3. Frontend copy check: unified Lucky buyback note & no stale pre-bonus strings
        frontend = (ROOT / "web/core.js").read_text()
        self.assertIn("2,414", frontend)
        self.assertIn("renderWalletPnlOverview", frontend)
        for stale in ("抽前基础值 − 包价", "Pre-bonus ref. − price", "暂不展示回购金额和回购概率", "含 Lucky（抽前基础值）"):
            self.assertNotIn(stale, frontend)

    def test_wallet_pnl_overview_conservation_boundaries_and_data_version(self):
        # Synthetic SQLite fixture exercising exact $0, sub-cent buyback +$0.004, exact -$100,
        # >$1000, <-$1000, unarchived-only wallet, dual scopes (all/binance), and all 4+1 draw tiers.
        pids = ["0x" + f"{i:064x}" for i in range(1, 6)]
        cfg = {"core_packs": [
            {"key": k, "binance_name": k.title(), "binance_name_zh": k, "pack_id": pids[i], "price_usdt": 100.0}
            for i, k in enumerate(("bronze", "silver", "gold", "lucky", "storm"))
        ]}
        obs = sqlite3.connect(":memory:")
        obs.row_factory = sqlite3.Row
        obs.execute("CREATE TABLE slots(pack_id TEXT, checkout_id INTEGER, value_minor INTEGER)")
        # cid 1: $100.00 -> book=$0, bb90=-$10
        # cid 2: $111.12 -> book=+$11.12, bb90=+$0.008 (sub-cent positive!)
        # cid 3: $2500.00 -> book=+$2400, bb90=+$2150 (>$1000)
        # cid 4: $0.00 -> book=-$100, bb90=-$100 (exact -$100 boundary!)
        # cid 5: $10.00 -> per-draw loss -$90 (book) / -$91 (bb90)
        obs.executemany("INSERT INTO slots VALUES (?,?,?)", [
            (pids[0], 1, 10000),
            (pids[0], 2, 11112),
            (pids[3], 3, 250000),
            (pids[0], 4, 0),
            (pids[0], 5, 1000),
        ])
        ch = sqlite3.connect(":memory:")
        ch.row_factory = sqlite3.Row
        ch.execute("CREATE TABLE checkout_raw(pack_id TEXT, channel TEXT, buyer TEXT, count INTEGER, cost_wei TEXT, ids_json TEXT)")
        bw = bpd.BINANCE_CHANNEL
        other = "0x" + "8" * 64
        u = 10 ** 18
        # W1 (binance, 1 draw, exact $0 book / -$10 bb90)
        # W2 (binance, 1 draw, +$11.12 book / +$0.008 bb90 sub-cent win!)
        # W3 (binance, 2 draws, Lucky cid3 + cid4 -> spend $200, fair $2500 -> +$2300 book, +$2050 bb90)
        # W4 (binance, 1 draw, exact -$100 book & -$100 bb90)
        # W5 (binance, 10 draws of cid5 -> spend $1000, fair $100 -> -$900 book, -$910 bb90)
        # W6 (other channel only, 1000 draws of cid5 -> spend $100,000, fair $10,000 -> <-$1000, 100+ & 1000+ tier)
        # W7 (binance, 1 unarchived draw cid=999 -> unarchived_only_wallets=1)
        rows = [
            (pids[0], bw, "0x" + "1" * 40, 1, str(100 * u), json.dumps([1])),
            (pids[0], bw, "0x" + "2" * 40, 1, str(100 * u), json.dumps([2])),
            (pids[3], bw, "0x" + "3" * 40, 1, str(100 * u), json.dumps([3])),
            (pids[0], bw, "0x" + "3" * 40, 1, str(100 * u), json.dumps([4])),
            (pids[0], bw, "0x" + "4" * 40, 1, str(100 * u), json.dumps([4])),
            (pids[0], bw, "0x" + "5" * 40, 10, str(1000 * u), json.dumps([5] * 10)),
            (pids[0], other, "0x" + "6" * 40, 1000, str(100000 * u), json.dumps([5] * 1000)),
            (pids[0], bw, "0x" + "7" * 40, 1, str(100 * u), json.dumps([999])),
        ]
        ch.executemany("INSERT INTO checkout_raw VALUES (?,?,?,?,?,?)", rows)
        try:
            ov = bpd.build_wallet_pnl_overview(obs, ch, cfg)
        finally:
            obs.close()
            ch.close()
        problems = []
        core_state.validate_wallet_pnl_overview(ov, problems)
        self.assertEqual(problems, [])
        all_v = ov["views"]["all"]
        bw_v = ov["views"]["binance"]
        self.assertEqual((all_v["participation"]["total_wallets"], all_v["participation"]["archived_wallets"], all_v["participation"]["unarchived_only_wallets"]), (7, 6, 1))
        self.assertEqual((bw_v["participation"]["total_wallets"], bw_v["participation"]["archived_wallets"], bw_v["participation"]["unarchived_only_wallets"]), (6, 5, 1))
        # Exact $0 wallet counted in book_fair.even_wallets; sub-cent +$0.008 counted in buyback_90pct.win_wallets!
        self.assertEqual((bw_v["book_fair"]["win_wallets"], bw_v["book_fair"]["loss_wallets"], bw_v["book_fair"]["even_wallets"]), (2, 2, 1))
        self.assertEqual((bw_v["buyback_90pct"]["win_wallets"], bw_v["buyback_90pct"]["loss_wallets"], bw_v["buyback_90pct"]["even_wallets"]), (2, 3, 0))
        # Exact -$100 wallet placed in neg_0_100 ([-100, 0)), keeping bucket sum == archived_wallets.
        bw_bf_buckets = {b["key"]: b["wallets"] for b in bw_v["buckets_book_fair"]}
        self.assertEqual(bw_bf_buckets["zero"], 1)
        self.assertEqual(bw_bf_buckets["neg_0_100"], 1)
        self.assertEqual(bw_bf_buckets["neg_100_1000"], 1)
        self.assertEqual(bw_bf_buckets["gt_1000"], 1)
        self.assertEqual(bw_bf_buckets["pos_0_100"], 1)
        # 1000+ sub-tier populated in all_v, zero in bw_v.
        self.assertEqual(all_v["draw_tiers"]["sub"][0]["wallets"], 1)
        self.assertEqual(all_v["draw_tiers"]["sub"][0]["draws"], 1000)
        self.assertEqual(bw_v["draw_tiers"]["sub"][0]["wallets"], 0)
        self.assertIsNone(bw_v["draw_tiers"]["sub"][0]["buyback_90pct"]["median_pnl_usd"])
        # content_data_version() must change when wallet_pnl_overview changes.
        wallets = load(WEB / "core-wallets.json")
        v1 = bpd.content_data_version(self.product, self.species, self.glob, wallets)
        mod_glob = copy.deepcopy(self.glob)
        mod_glob["wallet_pnl_overview"]["views"]["all"]["participation"]["total_wallets"] += 1
        v2 = bpd.content_data_version(self.product, self.species, mod_glob, wallets)
        self.assertNotEqual(v1, v2)


class ImageUpdateSafetyTest(unittest.TestCase):
    @staticmethod
    def _jpeg():
        # Minimal bytes; thumbnail conversion is patched in the test so Pillow is not required in CI.
        return b"\xff\xd8\xff\xe0" + b"fake-jpeg-payload" + b"\xff\xd9"

    @staticmethod
    def _fake_thumbnail(raw, destination, max_width=320, max_height=480):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
        return bpd.sha256_bytes(raw), (24, 24)

    def _make_fixture(self, root):
        repo = root / "repo"
        evidence = root / "evidence"
        (repo / "config").mkdir(parents=True)
        (repo / "reports/multi-pack").mkdir(parents=True)
        (repo / "web/assets/cards").mkdir(parents=True)
        (repo / "web/assets/packs").mkdir(parents=True)
        (evidence / "db").mkdir(parents=True)
        (evidence / "reports/gate-data").mkdir(parents=True)
        cfg = load(ROOT / "config/gate-data.json")
        pack_id = "0x" + "1" * 64
        cfg["core_packs"] = [{"key": "bronze", "binance_name": "Bronze", "binance_name_zh": "青铜包", "pack_id": pack_id, "price_usdt": 28.0}]
        (repo / "config/gate-data.json").write_text(json.dumps(cfg, ensure_ascii=False))
        db = sqlite3.connect(evidence / "db/observatory.sqlite")
        db.execute("""CREATE TABLE slots (pack_id TEXT, set_id INTEGER, slot_index INTEGER, token_id TEXT, printing_key TEXT,
            card_name TEXT, name TEXT, set_name TEXT, display_name TEXT, issuer TEXT, grade REAL, grade_label TEXT,
            year INTEGER, language TEXT, series_name TEXT, series_key TEXT, card_number TEXT, tier TEXT,
            value_minor INTEGER, image_url TEXT, matched_catalogue INTEGER, parse_status TEXT)""")
        cards = []
        for i in range(11):
            token_id = str(1000 + i)
            full_title = f"PSA 10 GEM MT 2024 Series {i} #{i} Card {i}"
            gk = bpd.graded_key(f"pk{i}", "PSA", 10.0, "GEM MT", 2024, "en", f"Series {i}", f"s{i}", f"#{i}", f"Card {i}", full_title)
            db.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (pack_id, 1, i, token_id, f"pk{i}", f"Card {i}", full_title, f"Set {i}", f"#{i} Card {i}",
                        "PSA", 10.0, "GEM MT", 2024, "en", f"Series {i}", f"s{i}", f"#{i}", "A", 1000 + i,
                        f"{bpd.ALLOWED_IMAGE_PREFIX}card{i}.jpg", 0, "ok"))
            cards.append({
                "graded_card_key": gk, "key": gk,
                "names": {"zh": None, "en": f"Card {i}", "original": f"Card {i}"},
                "issuer": "PSA", "grade": 10.0, "grade_label": "GEM MT", "year": 2024, "language": "en",
                "series_name": f"Series {i}", "series_key": f"s{i}", "card_number": f"#{i}",
                "card_name": f"Card {i}", "historical_count": 100 - i, "binance_observed_count": 100 - i,
                "reference_value_median_usd": 100.0 + i, "reference_value_mean_usd": 100.0 + i,
                "reference_value_min_usd": 50.0, "reference_value_max_usd": 200.0,
                "reference_value_distinct_tokens": 1,
            })
        db.commit(); db.close()
        self.cards = cards
        self.pack_id = pack_id
        ranking = {"packs": [{"key": "bronze", "binance_name": "Bronze",
                              "common_complete_candidate_ranking": cards[:10],
                              "high_value_top10": cards[:10], "low_value_top10": cards[:10]}]}
        (repo / "reports/multi-pack/pack-card-rankings.json").write_text(json.dumps(ranking, ensure_ascii=False, indent=1))
        (repo / "reports/multi-pack/product-card-images.json").write_text(json.dumps({"items": []}, ensure_ascii=False))
        return repo, evidence

    def test_new_ranking_image_failure_preserves_previous_release_and_success_is_verified(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, evidence = self._make_fixture(root)
            cfg = load(repo / "config/gate-data.json")
            manifest_path = repo / "reports/multi-pack/product-card-images.json"
            rankings_path = repo / "reports/multi-pack/pack-card-rankings.json"
            before_manifest = manifest_path.read_bytes()
            before_rankings = rankings_path.read_bytes()
            with mock.patch.object(bpd, "fetch_bytes", side_effect=RuntimeError("simulated image download failure")):
                with self.assertRaises(bpd.ImageUpdateError):
                    bpd.build_rankings_and_images(repo, evidence, cfg)
            # Nothing was replaced and no wrong card image was written.
            self.assertEqual(manifest_path.read_bytes(), before_manifest)
            self.assertEqual(rankings_path.read_bytes(), before_rankings)
            self.assertEqual(list((repo / "web/assets/cards").iterdir()), [])
            # Successful download records identity, hash and ranking appearances.
            calls = []
            def fake_fetch(url, attempts=4, timeout=60):
                calls.append(url)
                return self._jpeg(), "image/jpeg"
            with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                rankings, manifest = bpd.build_rankings_and_images(repo, evidence, cfg)
            self.assertEqual(len(calls), 10)
            self.assertEqual(len(manifest), 10)
            for gk, item in manifest.items():
                img = repo / "web" / item["cached_file"]
                self.assertTrue(img.is_file())
                self.assertEqual(bpd.sha256_file(img), item["cached_sha256"])
                self.assertTrue(item["appearances"])
                self.assertTrue(item["identity_checks"]["grade_identity_matches_ranking"])
            # Repeating with the same ranking reuses all valid hashes without network requests.
            calls.clear()
            with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                _, manifest2 = bpd.build_rankings_and_images(repo, evidence, cfg)
            self.assertEqual(calls, [])
            manifest_out2 = load(manifest_path)
            self.assertEqual(manifest_out2["update_stats"]["downloaded_new"], 0)
            self.assertEqual(manifest_out2["update_stats"]["redownloaded_source_changed"], 0)
            self.assertEqual(len(manifest2), 10)
            # Ranking change: card 10 enters top10, card 9 leaves; only new target is downloaded.
            changed = [c for c in self.cards if c["graded_card_key"] != self.cards[9]["graded_card_key"]] + [self.cards[9]]
            changed = [dict(c, binance_observed_count=(200 if c is self.cards[10] else c["binance_observed_count"])) for c in changed]
            ranking = {"packs": [{"key": "bronze", "binance_name": "Bronze",
                                  "common_complete_candidate_ranking": changed[:10],
                                  "high_value_top10": changed[:10], "low_value_top10": changed[:10]}]}
            rankings_path.write_text(json.dumps(ranking, ensure_ascii=False, indent=1))
            calls.clear()
            with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                _, manifest3 = bpd.build_rankings_and_images(repo, evidence, cfg)
            self.assertEqual(len(calls), 1)
            new_key = self.cards[10]["graded_card_key"]
            self.assertIn(new_key, manifest3)
            self.assertTrue(manifest3[new_key]["appearances"])
            self.assertTrue((repo / "web" / manifest3[new_key]["cached_file"]).is_file())
            # The old cached card remains in the cache manifest; ranking entries are not deleted.
            self.assertIn(self.cards[9]["graded_card_key"], manifest3)
            self.assertTrue(rankings["packs"][0]["binance_common_top10"])

    def _make_multi_pack_fixture(self, root, pack_order=("bronze", "silver", "gold"), shared_cards=False, extra_new_packs=(), target_count=10):
        repo = root / "repo"
        evidence = root / "evidence"
        (repo / "config").mkdir(parents=True)
        (repo / "reports/multi-pack").mkdir(parents=True)
        (repo / "web/assets/cards").mkdir(parents=True)
        (repo / "web/assets/packs").mkdir(parents=True)
        (evidence / "db").mkdir(parents=True)
        (evidence / "reports/gate-data").mkdir(parents=True)
        cfg = load(ROOT / "config/gate-data.json")
        pack_ids = {
            "bronze": "0x" + "1" * 64,
            "silver": "0x" + "2" * 64,
            "gold": "0x" + "3" * 64,
        }
        cfg["core_packs"] = [
            {"key": pk, "binance_name": pk.title(), "binance_name_zh": pk, "pack_id": pack_ids[pk], "price_usdt": 28.0}
            for pk in pack_order
        ]
        (repo / "config/gate-data.json").write_text(json.dumps(cfg, ensure_ascii=False))
        db = sqlite3.connect(evidence / "db/observatory.sqlite")
        db.execute("""CREATE TABLE slots (pack_id TEXT, set_id INTEGER, slot_index INTEGER, token_id TEXT, printing_key TEXT,
            card_name TEXT, name TEXT, set_name TEXT, display_name TEXT, issuer TEXT, grade REAL, grade_label TEXT,
            year INTEGER, language TEXT, series_name TEXT, series_key TEXT, card_number TEXT, tier TEXT,
            value_minor INTEGER, image_url TEXT, matched_catalogue INTEGER, parse_status TEXT)""")

        def make_card(prefix, idx, shared_tag=None):
            tag = shared_tag if shared_tag is not None else f"{prefix}_{idx}"
            full_title = f"PSA 10 GEM MT 2024 Series {tag} #{idx} Card {tag}"
            gk = bpd.graded_key(f"pk_{tag}", "PSA", 10.0, "GEM MT", 2024, "en", f"Series {tag}", f"s_{tag}", f"#{idx}", f"Card {tag}", full_title)
            return gk, full_title, {
                "graded_card_key": gk, "key": gk,
                "names": {"zh": None, "en": f"Card {tag}", "original": f"Card {tag}"},
                "issuer": "PSA", "grade": 10.0, "grade_label": "GEM MT", "year": 2024, "language": "en",
                "series_name": f"Series {tag}", "series_key": f"s_{tag}", "card_number": f"#{idx}",
                "card_name": f"Card {tag}", "historical_count": 100 - idx, "binance_observed_count": 100 - idx,
                "reference_value_median_usd": 100.0 + idx, "reference_value_mean_usd": 100.0 + idx,
                "reference_value_min_usd": 50.0, "reference_value_max_usd": 200.0,
                "reference_value_distinct_tokens": 1,
            }, tag

        packs_ranking = []
        cards_by_pack = {}
        token_seq = 1000
        for pk in pack_order:
            pack_cards = []
            for idx in range(target_count):
                shared_tag = f"shared_{idx}" if (shared_cards and idx < 2) else None
                gk, full_title, card, tag = make_card(pk, idx, shared_tag=shared_tag)
                token_seq += 1
                db.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (pack_ids[pk], 1, idx, str(token_seq), f"pk_{tag}", f"Card {tag}", full_title, f"Set {tag}", f"#{idx} Card {tag}",
                            "PSA", 10.0, "GEM MT", 2024, "en", f"Series {tag}", f"s_{tag}", f"#{idx}", "A", 1000 + idx,
                            f"{bpd.ALLOWED_IMAGE_PREFIX}{tag}.jpg", 0, "ok"))
                pack_cards.append(card)
            cards_by_pack[pk] = pack_cards
            packs_ranking.append({
                "key": pk, "binance_name": pk.title(),
                "common_complete_candidate_ranking": pack_cards,
                "high_value_top10": pack_cards[:min(10, len(pack_cards))],
                "low_value_top10": pack_cards[:min(10, len(pack_cards))],
            })
        # Add extra candidate cards for packs that will later introduce new targets.
        extra_cards = {}
        for pk in extra_new_packs:
            gk, full_title, card, tag = make_card(pk, 99, shared_tag=("shared_new" if shared_cards and pk in ("bronze", "silver") else None))
            token_seq += 1
            db.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (pack_ids[pk], 2, 99, str(token_seq), f"pk_{tag}", f"Card {tag}", full_title, f"Set {tag}", f"#99 Card {tag}",
                        "PSA", 10.0, "GEM MT", 2024, "en", f"Series {tag}", f"s_{tag}", "#99", "A", 500,
                        f"{bpd.ALLOWED_IMAGE_PREFIX}{tag}.jpg", 0, "ok"))
            extra_cards[pk] = card
        db.commit(); db.close()
        (repo / "reports/multi-pack/pack-card-rankings.json").write_text(json.dumps({"packs": packs_ranking}, ensure_ascii=False, indent=1))
        (repo / "reports/multi-pack/product-card-images.json").write_text(json.dumps({"items": []}, ensure_ascii=False))
        return repo, evidence, cfg, cards_by_pack, extra_cards, pack_ids

    def test_multi_pack_new_cards_cross_pack_order_corruption_and_identity_guards(self):
        # Covers single-pack new card, multi-pack new cards, cross-pack shared cards,
        # pack iteration order variations, cache corruption & recovery, download failure,
        # identity mismatch, zero-download cache reuse, and variable target counts.
        for order in [("bronze", "silver", "gold"), ("gold", "silver", "bronze"), ("silver", "gold", "bronze")]:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                repo, evidence, cfg, cards_by_pack, extra_cards, pack_ids = self._make_multi_pack_fixture(
                    root, pack_order=order, shared_cards=True, extra_new_packs=("bronze", "silver", "gold"), target_count=5
                )
                calls = []
                def fake_fetch(url, attempts=4, timeout=60):
                    calls.append(url)
                    return self._jpeg() + url.encode(), "image/jpeg"

                # 1) Initial multi-pack build with shared cards across packs (globally deduplicated).
                with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                    _, manifest = bpd.build_rankings_and_images(repo, evidence, cfg)
                # 3 packs * 5 cards = 15, with 2 cards shared across all 3 packs => 2 + 3*3 = 11 unique cards.
                self.assertEqual(len(manifest), 11)
                self.assertEqual(len(calls), 11)

                # 2) Zero-download reuse on unchanged rankings.
                calls.clear()
                with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                    _, manifest_reuse = bpd.build_rankings_and_images(repo, evidence, cfg)
                self.assertEqual(calls, [])
                self.assertEqual(len(manifest_reuse), 11)
                mo = load(repo / "reports/multi-pack/product-card-images.json")
                self.assertEqual(mo["update_stats"]["reused_valid_cached"], 11)
                self.assertEqual(mo["update_stats"]["downloaded_new"], 0)

                # 3) Single pack gets a brand-new card (reproduces exact 2026-12-17 bronze bug across all pack orders).
                rk_path = repo / "reports/multi-pack/pack-card-rankings.json"
                rk = load(rk_path)
                for p in rk["packs"]:
                    if p["key"] == "gold":
                        c_new = dict(extra_cards["gold"], binance_observed_count=999, historical_count=999)
                        p["common_complete_candidate_ranking"] = [c_new] + p["common_complete_candidate_ranking"]
                        p["low_value_top10"] = p["low_value_top10"][:-1] + [c_new]
                rk_path.write_text(json.dumps(rk, ensure_ascii=False, indent=1))
                calls.clear()
                with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                    _, manifest_single = bpd.build_rankings_and_images(repo, evidence, cfg)
                self.assertEqual(len(calls), 1)
                self.assertIn(extra_cards["gold"]["graded_card_key"], manifest_single)
                self.assertEqual(len(manifest_single), 12)

                # 4) Multiple packs add the SAME new card (cross-pack deduplication) AND target count changes.
                rk = load(rk_path)
                for p in rk["packs"]:
                    if p["key"] in ("bronze", "silver"):
                        c_shared_new = dict(extra_cards[p["key"]], binance_observed_count=999, historical_count=999)
                        p["common_complete_candidate_ranking"] = [c_shared_new] + p["common_complete_candidate_ranking"]
                        p["high_value_top10"] = p["high_value_top10"] + [c_shared_new]
                rk_path.write_text(json.dumps(rk, ensure_ascii=False, indent=1))
                calls.clear()
                with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                    _, manifest_cross = bpd.build_rankings_and_images(repo, evidence, cfg)
                self.assertEqual(len(calls), 1, f"cross-pack new card must download exactly once (order={order})")
                shared_new_gk = extra_cards["bronze"]["graded_card_key"]
                self.assertEqual(shared_new_gk, extra_cards["silver"]["graded_card_key"])
                self.assertEqual(len(manifest_cross), 13)
                app_packs = {a["pack_key"] for a in manifest_cross[shared_new_gk]["appearances"]}
                self.assertEqual(app_packs, {"bronze", "silver"})

                # 5) Corrupt both a single-pack cached image and a cross-pack cached image -> recover each once.
                corrupt_single_gk = extra_cards["gold"]["graded_card_key"]
                corrupt_shared_gk = shared_new_gk
                (repo / "web/assets/cards" / f"{corrupt_single_gk}.jpg").write_bytes(b"corrupted-bytes")
                (repo / "web/assets/cards" / f"{corrupt_shared_gk}.jpg").unlink()
                calls.clear()
                with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                    _, manifest_rec = bpd.build_rankings_and_images(repo, evidence, cfg)
                self.assertEqual(len(calls), 2)
                self.assertEqual(bpd.sha256_file(repo / "web/assets/cards" / f"{corrupt_single_gk}.jpg"), manifest_rec[corrupt_single_gk]["cached_sha256"])
                self.assertEqual(bpd.sha256_file(repo / "web/assets/cards" / f"{corrupt_shared_gk}.jpg"), manifest_rec[corrupt_shared_gk]["cached_sha256"])

                # 6) Identity mismatch must abort without overwriting manifest or assets.
                (repo / "web/assets/cards" / f"{corrupt_single_gk}.jpg").write_bytes(b"corrupted-again")
                before_manifest = (repo / "reports/multi-pack/product-card-images.json").read_bytes()
                rk_bad = load(rk_path)
                for p in rk_bad["packs"]:
                    if p["key"] == "gold":
                        for c in p["common_complete_candidate_ranking"]:
                            if c["graded_card_key"] == corrupt_single_gk:
                                c["grade"] = 9.0  # mismatch vs DB grade 10.0
                rk_path.write_text(json.dumps(rk_bad, ensure_ascii=False, indent=1))
                with mock.patch.object(bpd, "fetch_bytes", side_effect=fake_fetch), mock.patch.object(bpd, "thumbnail_from_bytes", side_effect=self._fake_thumbnail):
                    with self.assertRaises(bpd.ImageUpdateError):
                        bpd.build_rankings_and_images(repo, evidence, cfg)
                self.assertEqual((repo / "reports/multi-pack/product-card-images.json").read_bytes(), before_manifest)


class WalletAnalyticsBuildTest(unittest.TestCase):
    PACKS = [
        ("bronze", "Bronze", "青铜包"),
        ("silver", "Silver", "白银包"),
        ("gold", "Gold", "黄金包"),
        ("lucky", "Lucky", "幸运包"),
        ("storm", "Storm", "风暴包"),
    ]

    def make_fixture(self, root):
        repo = root / "repo"
        evidence = root / "evidence"
        (repo / "config").mkdir(parents=True)
        (repo / "web").mkdir(parents=True)
        (evidence / "db").mkdir(parents=True)
        holdings = evidence / "wallet-holdings"
        holdings.mkdir()
        pids = ["0x" + str(i) * 64 for i in range(1, 6)]
        pids = ["0x" + f"{i:064x}" for i in range(1, 6)]
        cfg = {"core_packs": [
            {"key": key, "binance_name": en, "binance_name_zh": zh,
             "pack_id": pids[i], "price_usdt": 28.0 + i * 10}
            for i, (key, en, zh) in enumerate(self.PACKS)
        ]}
        (repo / "config/gate-data.json").write_text(json.dumps(cfg, ensure_ascii=False))
        obs = sqlite3.connect(evidence / "db/observatory.sqlite")
        obs.execute("CREATE TABLE sets(pack_id TEXT,set_id INTEGER,collected_at TEXT,genesis_block INTEGER)")
        obs.execute("""CREATE TABLE slots(pack_id TEXT,set_id INTEGER,slot_index INTEGER,token_id TEXT,
            value_minor INTEGER,checkout_id INTEGER,card_name TEXT,name TEXT,issuer TEXT,grade REAL,
            grade_label TEXT)""")
        for i, pid in enumerate(pids):
            obs.execute("INSERT INTO sets VALUES (?,?,?,?)", (pid, 1, "2026-12-15T00:00:00+00:00", 100 + i))
        obs.execute("INSERT INTO sets VALUES (?,?,?,?)", (pids[0], 2, "2026-12-17T00:00:00+00:00", 200))
        for token in range(1, 13):
            pidx = (token - 1) % 5
            obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (pids[pidx], 1, token - 1, str(token), token * 1000, token,
                         f"Card {token}", f"PSA 10 Gem Mint Card {token}", "PSA", 10.0, "Gem Mint"))
        # Bronze-pack checkout ids 2..5 also resolve to tokens 2..5 (so 6-card events map fully).
        for token in range(2, 6):
            obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (pids[0], 1, token - 1, str(token), token * 1000, token,
                         f"Card {token}", f"PSA 10 Gem Mint Card {token}", "PSA", 10.0, "Gem Mint"))
        # Latest archived slot for token 6 is set 2 with a newer archive time.
        obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (pids[0], 2, 0, "6", 6500, 106, "Card 6", "PSA 10 Gem Mint Card 6", "PSA", 10.0, "Gem Mint"))
        obs.commit(); obs.close()
        ch = sqlite3.connect(evidence / "db/checkout.sqlite")
        ch.execute("CREATE TABLE checkout_raw(pack_id TEXT, channel TEXT, buyer TEXT, count INTEGER, cost_wei TEXT, ids_json TEXT)")
        binance = bpd.BINANCE_CHANNEL
        other = "0x" + "9" * 64
        usdt = 10 ** 18
        events = [
            # D: 6 archived draws for $60 total, reference value $215 -> +$155.
            (pids[0], binance, "0x" + "d4" * 20, 6, str(60 * usdt), [1, 2, 3, 4, 5, 6]),
            # B: 6 archived draws for $600 -> -$385 (all channels only).
            (pids[0], other, "0x" + "b2" * 20, 6, str(600 * usdt), [1, 2, 3, 4, 5, 6]),
            # G: 1 Lucky + 4 bronze draws -> eligible with_lucky only (5 draws), not ex_lucky (4).
            (pids[3], binance, "0x" + "17" * 20, 1, str(100 * usdt), [4]),
            (pids[0], binance, "0x" + "17" * 20, 4, str(400 * usdt), [1, 1, 1, 1]),
            # H: only 4 draws -> fails the >=5 draw guard.
            (pids[0], binance, "0x" + "28" * 20, 4, str(40 * usdt), [1, 1, 1, 1]),
            # C, F, J: one Binance draw each (has Binance history; below 5-draw P&L guard).
            (pids[0], binance, "0x" + "c3" * 20, 1, str(10 * usdt), [1]),
            (pids[0], binance, "0x" + "f6" * 20, 1, str(10 * usdt), [1]),
            (pids[0], binance, "0x" + "4a" * 20, 1, str(10 * usdt), [1]),
        ]
        for pid, channel, buyer, count, cost, ids in events:
            ch.execute("INSERT INTO checkout_raw VALUES (?,?,?,?,?,?)",
                       (pid, channel, buyer, count, cost, json.dumps(ids)))
        ch.commit(); ch.close()
        inv = "0x" + "99" * 20
        owners = {
            "1": inv, "2": wh.BURN_ADDRESSES[0],
            "3": "0x" + "a1" * 20, "4": "0x" + "b2" * 20, "5": "0x" + "c3" * 20,
            "6": "0x" + "d4" * 20, "7": "0x" + "e5" * 20, "8": "0x" + "f6" * 20,
            "9": "0x" + "17" * 20, "10": "0x" + "28" * 20, "11": "0x" + "39" * 20,
            "12": "0x" + "4a" * 20,
        }
        exclusions = wh.system_exclusions(inv, [])
        stats, _active = wh.snapshot_stats({"owners": owners}, exclusions)
        checks = {"0x" + "c3" * 20: {"code_size": 100, "is_contract": True, "checked_block": 999}}
        generated = "2026-12-18T02:00:00+00:00"
        snapshot = {
            "schema_version": "1.0", "mode": "full", "generated_at": generated,
            "elapsed_seconds": 1.0, "requests": 1,
            "block": {"number": 999, "hash": "0x" + "a" * 64},
            "latest_inventory_contract": inv, "exclusions": exclusions,
            "total_tokens": len(owners), "owners": owners, "contract_checks": checks, "stats": stats,
        }
        checkpoint = {
            "schema_version": "1.0", "mode": "full", "block_number": 999,
            "block_hash": "0x" + "a" * 64, "last_full_reconcile_at": generated,
            "updated_at": generated, "latest_inventory_contract": inv, "contract_checks_count": 1,
        }
        wh.write_snapshot_atomic(holdings, snapshot, checkpoint)
        dates = {
            "chain_event_covered_through_block": 999,
            "chain_event_covered_through_day": "2026-12-17",
            "completed_sets_archived_at": "2026-12-17T00:00:00+00:00",
            "official_config_observed_on": "2026-12-17",
            "aggregate_generated_at": generated,
            "valuation_date": "unknown",
            "data_observed_on": "2026-12-17",
        }
        return repo, evidence, cfg, dates, holdings

    def test_build_wallets_dual_scope_lucky_guard_latest_value_bilingual_reasons(self):
        with tempfile.TemporaryDirectory() as td:
            repo, evidence, cfg, dates, holdings = self.make_fixture(Path(td))
            wallets = bpd.build_wallets(repo, evidence, cfg, dates, holdings)
            packs_doc = {"version": "1.1.0-product-core", "data_version": "v1.1.0-test", "dates": dates}
            wallets["data_version"] = "v1.1.0-test"
            self.assertEqual(core_state.validate_wallets_document(wallets, packs_doc), [])
            all_boards = wallets["views"]["all"]["boards"]
            bin_boards = wallets["views"]["binance"]["boards"]
            self.assertEqual(len(all_boards["holding_count"]), 10)
            self.assertEqual(len(bin_boards["holding_count"]), 6)
            # Binance holding board only includes addresses with Binance draw history.
            self.assertEqual({e["address"] for e in bin_boards["holding_count"]},
                             {"0x" + x * 20 for x in ("c3", "d4", "f6", "17", "28", "4a")})
            # Latest archived Fair value (set 2 for token 6 -> $65) is used for holding value.
            d_entry = next(e for e in all_boards["holding_value"] if e["address"] == "0x" + "d4" * 20)
            self.assertEqual(d_entry["holdings_value_usd"], 65.0)
            self.assertEqual(all_boards["holding_value"][0]["address"], "0x" + "4a" * 20)
            self.assertEqual(all_boards["holding_value"][0]["holdings_value_usd"], 120.0)
            c_entry = next(e for e in all_boards["holding_count"] if e["address"] == "0x" + "c3" * 20)
            self.assertTrue(c_entry["is_contract"])
            self.assertEqual(c_entry["short"], "0x" + "c3" * 2 + "…" + "c3" * 2)
            self.assertEqual(c_entry["bscscan_url"], "https://bscscan.com/address/" + c_entry["address"])
            # Profit/loss: event-level single-draw cost, draw-time slots.value_minor (set 1 token 6 = $60, NOT set 2 $65),
            # >=5 guard, Lucky switch.
            self.assertEqual([e["address"] for e in all_boards["profit"]["with_lucky"]],
                             ["0x" + x * 20 for x in ("d4", "b2", "17")])
            profit = all_boards["profit"]["with_lucky"][0]
            self.assertEqual((profit["draws"], profit["spend_usd"], profit["ref_value_usd"], profit["profit_usd"]),
                             (6, 60.0, 210.0, 150.0))
            self.assertEqual(profit["profit_ex_top_card_usd"], 90.0)
            self.assertEqual([e["address"] for e in all_boards["profit"]["ex_lucky"]],
                             ["0x" + x * 20 for x in ("d4", "b2")])
            self.assertEqual([e["address"] for e in all_boards["loss"]["with_lucky"]],
                             ["0x" + x * 20 for x in ("17", "b2", "d4")])
            self.assertEqual([e["address"] for e in all_boards["loss"]["ex_lucky"]],
                             ["0x" + x * 20 for x in ("b2", "d4")])
            self.assertEqual([e["address"] for e in bin_boards["loss"]["with_lucky"]],
                             ["0x" + x * 20 for x in ("17", "d4")])
            self.assertEqual([e["address"] for e in bin_boards["loss"]["ex_lucky"]],
                             ["0x" + "d4" * 20])
            self.assertEqual([e["address"] for e in bin_boards["profit"]["with_lucky"]],
                             ["0x" + x * 20 for x in ("d4", "17")])
            g = all_boards["loss"]["with_lucky"][0]
            self.assertEqual((g["draws"], g["spend_usd"], g["ref_value_usd"], g["profit_usd"], g["lucky_draws"]),
                             (5, 500.0, 80.0, -420.0, 1))
            self.assertNotIn("0x" + "28" * 20, [e["address"] for e in all_boards["profit"]["with_lucky"]])
            # Bilingual template reasons include concrete numbers/card/pack/Lucky hint & neutral contract copy.
            for entry in [profit, g, c_entry]:
                self.assertEqual(set(entry["reasons"]), {"zh", "en"})
                for lang in ("zh", "en"):
                    block = entry["reasons"][lang]
                    self.assertTrue(block["tag"].strip())
                    self.assertTrue(2 <= len(block["lines"]) <= 3)
                    self.assertTrue(all(line.strip() for line in block["lines"]))
            self.assertTrue(any("Lucky" in line and "set-formation bonus" in line for line in g["reasons"]["en"]["lines"]))
            self.assertTrue(any("Lucky" in line and "已含建池加成" in line for line in g["reasons"]["zh"]["lines"]))
            # Zero stale pre-bonus wording in core-wallets output.
            dumped_check = json.dumps(wallets, ensure_ascii=False)
            for stale in ("抽前基础值", "不含抽后加成", "valued at pre-bonus base value"):
                self.assertNotIn(stale, dumped_check)
            # When lucky_draws == 0, no redundant "Lucky 0" / "0 Lucky" hint appears.
            self.assertFalse(any("Lucky 0" in line for line in profit["reasons"]["zh"]["lines"]))
            self.assertFalse(any("0 Lucky" in line for line in profit["reasons"]["en"]["lines"]))
            self.assertTrue(any("$60.00" in line for line in profit["reasons"]["en"]["lines"]))
            self.assertEqual("检测为链上智能钱包 / 合约地址。", c_entry["reasons"]["zh"]["lines"][-1])
            self.assertEqual("Detected as an on-chain smart wallet / contract address.", c_entry["reasons"]["en"]["lines"][-1])
            # Zero internal engineering/review phrases anywhere in wallets output.
            dumped = json.dumps(wallets, ensure_ascii=False)
            for forbidden in ("暂未剔除", "待人工", "留待人工审阅", "pending manual review"):
                self.assertNotIn(forbidden, dumped)
            # Fail-closed: corrupt snapshot blocks build and leaves previous artifact untouched.
            artifact = repo / "web/core-wallets.json"
            artifact.write_text("previous-valid-artifact")
            snap = holdings / "snapshot.json"
            snap.write_bytes(snap.read_bytes() + b" ")
            with self.assertRaises(ValueError):
                bpd.build_wallets(repo, evidence, cfg, dates, holdings)
            self.assertEqual(artifact.read_text(), "previous-valid-artifact")

    def test_same_token_reentry_valuation_separation_and_thousands_formatting(self):
        """When the same tokenId changes valuation across Sets:
        - profit/loss uses each draw's own draw-time slots.value_minor
        - holding_value uses the token's latest archived value_minor
        - draw counts >= 1,000 format with thousands separators and omit Lucky 0 noise."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            evidence = root / "evidence"
            (repo / "config").mkdir(parents=True)
            (repo / "web").mkdir(parents=True)
            (evidence / "db").mkdir(parents=True)
            holdings = evidence / "wallet-holdings"
            holdings.mkdir()
            pids = ["0x" + f"{i:064x}" for i in range(1, 6)]
            cfg = {"core_packs": [
                {"key": key, "binance_name": en, "binance_name_zh": zh,
                 "pack_id": pids[i], "price_usdt": 100.0}
                for i, (key, en, zh) in enumerate(self.PACKS)
            ]}
            (repo / "config/gate-data.json").write_text(json.dumps(cfg, ensure_ascii=False))
            obs = sqlite3.connect(evidence / "db/observatory.sqlite")
            obs.execute("CREATE TABLE sets(pack_id TEXT,set_id INTEGER,collected_at TEXT,genesis_block INTEGER)")
            obs.execute("""CREATE TABLE slots(pack_id TEXT,set_id INTEGER,slot_index INTEGER,token_id TEXT,
                value_minor INTEGER,checkout_id INTEGER,card_name TEXT,name TEXT,issuer TEXT,grade REAL,
                grade_label TEXT)""")
            # Set 1 (earlier): token 777 valued at $100 (checkout_id=1001); token 888 at $10 (checkout_id=1002..2000)
            obs.execute("INSERT INTO sets VALUES (?,?,?,?)", (pids[0], 1, "2026-12-10T00:00:00+00:00", 100))
            obs.execute("INSERT INTO sets VALUES (?,?,?,?)", (pids[0], 2, "2026-12-17T00:00:00+00:00", 200))
            obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (pids[0], 1, 0, "777", 10000, 1001, "Charizard", "PSA 10 Charizard", "PSA", 10.0, "GEM MT"))
            for cid in range(1002, 2001):
                obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (pids[0], 1, cid - 1001, "888", 1000, cid, "Pikachu", "PSA 10 Pikachu", "PSA", 10.0, "GEM MT"))
            # Set 2 (later): SAME token 777 re-entered at $250 (checkout_id=3001) + filler draws
            obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (pids[0], 2, 0, "777", 25000, 3001, "Charizard", "PSA 10 Charizard", "PSA", 10.0, "GEM MT"))
            for cid in range(3002, 3006):
                obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (pids[0], 2, cid - 3001, "889", 2000, cid, "Eevee", "PSA 10 Eevee", "PSA", 10.0, "GEM MT"))
            obs.commit(); obs.close()

            ch = sqlite3.connect(evidence / "db/checkout.sqlite")
            ch.execute("CREATE TABLE checkout_raw(pack_id TEXT, channel TEXT, buyer TEXT, count INTEGER, cost_wei TEXT, ids_json TEXT)")
            usdt = 10 ** 18
            wallet_a = "0x" + "aa" * 20
            wallet_b = "0x" + "bb" * 20
            # Wallet A: 1,000 draws in Set 1 (checkout_id 1001..2000) costing $5 each ($5,000 total)
            # Draw-time value = $100 + 999*$10 = $10,090 -> P&L = +$5,090 (NOT $10,240 from Set 2's $250!)
            ch.execute("INSERT INTO checkout_raw VALUES (?,?,?,?,?,?)",
                       (pids[0], bpd.BINANCE_CHANNEL, wallet_a, 1000, str(5000 * usdt), json.dumps(list(range(1001, 2001)))))
            # Wallet B: 5 draws in Set 2 (checkout_id 3001..3005) costing $10 each ($50 total)
            # Draw-time value = $250 + 4*$20 = $330 -> P&L = +$280
            ch.execute("INSERT INTO checkout_raw VALUES (?,?,?,?,?,?)",
                       (pids[0], bpd.BINANCE_CHANNEL, wallet_b, 5, str(50 * usdt), json.dumps([3001, 3002, 3003, 3004, 3005])))
            ch.commit(); ch.close()

            inv = "0x" + "99" * 20
            # Wallet A holds token 777 -> holding_value MUST use Set 2's latest archived value ($250), not Set 1 ($100)!
            owners = {"777": wallet_a, "888": inv, "889": wallet_b}
            exclusions = wh.system_exclusions(inv, [])
            stats, _ = wh.snapshot_stats({"owners": owners}, exclusions)
            generated = "2026-12-18T02:00:00+00:00"
            snapshot = {
                "schema_version": "1.0", "mode": "full", "generated_at": generated,
                "elapsed_seconds": 1.0, "requests": 1,
                "block": {"number": 999, "hash": "0x" + "a" * 64},
                "latest_inventory_contract": inv, "exclusions": exclusions,
                "total_tokens": len(owners), "owners": owners, "contract_checks": {}, "stats": stats,
            }
            checkpoint = {
                "schema_version": "1.0", "mode": "full", "block_number": 999,
                "block_hash": "0x" + "a" * 64, "last_full_reconcile_at": generated,
                "updated_at": generated, "latest_inventory_contract": inv, "contract_checks_count": 0,
            }
            wh.write_snapshot_atomic(holdings, snapshot, checkpoint)
            dates = {
                "chain_event_covered_through_block": 999,
                "chain_event_covered_through_day": "2026-12-17",
                "completed_sets_archived_at": "2026-12-17T00:00:00+00:00",
                "official_config_observed_on": "2026-12-17",
                "aggregate_generated_at": generated,
                "valuation_date": "unknown",
                "data_observed_on": "2026-12-17",
            }
            wallets = bpd.build_wallets(repo, evidence, cfg, dates, holdings)
            boards = wallets["views"]["all"]["boards"]
            # Holding value of Wallet A uses latest archived slot (Set 2 = $250.00).
            hold_a = next(e for e in boards["holding_value"] if e["address"] == wallet_a)
            self.assertEqual(hold_a["holdings_value_usd"], 250.0)
            # Draw P&L of Wallet A uses Set 1 draw-time value ($100 + 999*$10 = $10,090; profit = +$5,090).
            prof_a = next(e for e in boards["profit"]["with_lucky"] if e["address"] == wallet_a)
            self.assertEqual(prof_a["draws"], 1000)
            self.assertEqual(prof_a["ref_value_usd"], 10090.0)
            self.assertEqual(prof_a["profit_usd"], 5090.0)
            self.assertEqual(prof_a["top_card"]["value_usd"], 100.0)
            # Draw P&L of Wallet B uses Set 2 draw-time value ($250 + 4*$20 = $330; profit = +$280).
            prof_b = next(e for e in boards["profit"]["with_lucky"] if e["address"] == wallet_b)
            self.assertEqual(prof_b["ref_value_usd"], 330.0)
            self.assertEqual(prof_b["profit_usd"], 280.0)
            self.assertEqual(prof_b["top_card"]["value_usd"], 250.0)
            # Thousands separator formatting in bilingual copy & no "Lucky 0".
            self.assertIn("1,000 抽", prof_a["reasons"]["zh"]["lines"][0])
            self.assertIn("1,000 archived draws", prof_a["reasons"]["en"]["lines"][0])
            self.assertNotIn("Lucky 0", prof_a["reasons"]["zh"]["lines"][0])
            self.assertNotIn("0 Lucky", prof_a["reasons"]["en"]["lines"][0])


class OfficialRuleGuardTest(unittest.TestCase):
    def test_buyback_rule_change_is_detected_before_publication(self):
        import refresh_official
        good = {"onChainPackId": "0x" + "a" * 64, "buybackConfig": refresh_official.EXPECTED_BUYBACK, "instantBuybackPercentage": 90}
        self.assertEqual(refresh_official.rule_anomalies("bronze", good, "0x" + "a" * 64), [])
        changed = {**good, "buybackConfig": [{"buybackPercentage": 80, "buybackExpiredInSeconds": 3600}]}
        anomalies = refresh_official.rule_anomalies("bronze", changed, "0x" + "a" * 64)
        self.assertTrue(any(a["type"] == "buyback_rule_changed" for a in anomalies))
        changed2 = {**good, "onChainPackId": "0x" + "b" * 64}
        self.assertTrue(any(a["type"] == "pack_id_changed" for a in refresh_official.rule_anomalies("bronze", changed2, "0x" + "a" * 64)))


if __name__ == "__main__":
    unittest.main()
