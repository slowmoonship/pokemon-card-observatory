"""Offline acceptance checks for V1.1.0 GATE-DATA core public artifacts."""
import json, math, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'reports/multi-pack'
SENSITIVE = {'buyer', 'tx_from', 'tx_hash', 'wallet', 'wallet_address', 'raw_logs', 'receipts'}
CORE = {'Bronze', 'Silver', 'Gold', 'Lucky', 'Storm'}

def load(name):
    return json.loads((OUT / name).read_text())

def find_sensitive(obj, path='$'):
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in SENSITIVE:
                hits.append(path + '.' + k)
            hits.extend(find_sensitive(v, path + '.' + k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(find_sensitive(v, f'{path}[{i}]'))
    return hits

class GateDataArtifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = load('official-pack-snapshots.json')
        cls.reg = load('pack-registry.json')
        cls.audit = load('valuation-field-audit.json')
        cls.rules = load('buyback-rules.json')
        cls.bev = load('buyback-evidence.json')
        cls.cmp = load('pack-comparison.json')
        cls.be = load('pack-breakeven.json')
        cls.rk = load('pack-card-rankings.json')
        cls.cov = load('coverage-matrix.json')
        cls.man = load('card-image-manifest.json')
        cls.cfg = json.loads((ROOT / 'config/gate-data.json').read_text())
        cls.public_files = ['pack-registry.json', 'official-pack-snapshots.json', 'valuation-field-audit.json', 'buyback-rules.json', 'buyback-evidence.json', 'pack-comparison.json', 'pack-breakeven.json', 'pack-card-rankings.json', 'card-image-manifest.json', 'coverage-matrix.json']

    # ---------- WP01 / WP02 ----------
    def test_core_five_mapping_and_exclusions(self):
        rows = {p['binance_name']: p for p in self.snap['core_packs']}
        self.assertEqual(set(rows), CORE)
        self.assertEqual(rows['Bronze']['pack_id'], '0xcf11308cc7c642554a781b039a63a542c2f20b36f904b5b6981d48a2f76a5f90')
        self.assertEqual(rows['Silver']['pack_id'], '0x4de1e3c158c8630faa2db4e6c5250933188c4990ba30640a44a41eb6732d257d')
        self.assertEqual(rows['Gold']['machine_name'], 'PANDORA 88 Plus')
        self.assertEqual(rows['Gold']['pack_id'], '0x6c2cb6f547d4470786186cac4808dd04ef30f1eb71a94347129d20f5770fb403')
        self.assertEqual(rows['Lucky']['pack_id'], '0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611')
        self.assertEqual(rows['Storm']['pack_id'], '0x08279a1a8f3e2c9e913f736d19af3c373360e1dd53fbb07f303dd4433dba56e2')
        self.assertEqual([rows[n]['user_observation']['price_usdt'] for n in ('Bronze', 'Silver', 'Gold', 'Storm')], [28.0, 48.0, 88.0, 184.0])
        self.assertIsNone(rows['Lucky']['user_observation'])
        excluded_ids = {p['pack_id'] for p in self.reg['excluded_reference_packs']}
        self.assertIn('0xfe35d4de033fa6ffd14fb4e6a74ffef5ea2fc3ae6666a78d33c4bfb860e056fe', excluded_ids)  # legacy PANDORA 88
        self.assertIn('0x347ba3e1d2875a0e9e09a378369f6105a6a5f3d2a5c0a51b6837da4beb52dd7d', excluded_ids)  # PANDORA 248
        self.assertIn('PANDORA 88', {(p.get('machine_name') or p.get('name')) for p in self.reg['packs'] if not p['core_product']})

    def test_user_observations_match_official_snapshot_fields_without_claiming_identity(self):
        rows = {p['binance_name']: p for p in self.snap['core_packs']}
        cfg = {p['binance_name']: p for p in self.cfg['core_packs']}
        for name in ('Bronze', 'Silver', 'Gold', 'Storm'):
            row = rows[name]
            checks = {c['metric']: c for c in row['snapshot_comparison']}
            self.assertTrue(checks['price_usdt']['match'], name)
            self.assertTrue(checks['expected_value_usd']['match_stored_metadata'], name)
            self.assertTrue(checks['community_buyback_pct']['match'], name)
            self.assertEqual(row['official_snapshot']['current_live_pool_max_bbbv_usd'], cfg[name]['official_snapshot']['current_live_pool_max_bbbv_usd'])
            self.assertEqual(row['official_snapshot']['active_set_expected_value_usd'], cfg[name]['official_snapshot']['active_set_expected_value_usd'])
            if not checks['max_value_usd']['match']:
                self.assertGreater(row['official_snapshot']['snapshot_date'], row['user_observation']['observed_on'])
        self.assertEqual(rows['Bronze']['user_observation']['max_value_usd'], 280.0)
        self.assertGreater(rows['Bronze']['official_snapshot']['current_live_pool_max_bbbv_usd'], 0)
        self.assertGreater(rows['Gold']['official_snapshot']['active_set_expected_value_usd'], 0)
        self.assertAlmostEqual(rows['Storm']['official_snapshot']['current_live_pool_max_bbbv_usd'], 6300.0)

    def test_historical_scope_and_separate_dates(self):
        rows = {p['binance_name']: p for p in self.snap['core_packs']}
        baseline = {'Bronze': (1504, 383961), 'Silver': (1663, 342759), 'Gold': (182, 38128), 'Lucky': (171, 55709), 'Storm': (102, 39970)}
        for name, (base_sets, base_slots) in baseline.items():
            hist = rows[name]['historical_fair_statistics']
            self.assertGreaterEqual(hist['sets'], base_sets, name)
            self.assertGreaterEqual(hist['slots'], base_slots, name)
            self.assertEqual(hist['with_value'], hist['slots'])
            self.assertEqual(hist['missing_value'], 0)
            self.assertEqual(hist['data_dates']['valuation_date'], 'unknown')
            self.assertEqual(hist['data_dates']['public_product_config_snapshot_on'], self.snap['snapshot_date'])
            self.assertNotEqual(hist['data_dates']['pool_draw_first_day'], hist['data_dates']['fair_snapshot_collected_on'])
        self.assertGreater(sum(rows[n]['historical_fair_statistics']['slots'] for n in baseline), 860527)
        for name in ('Bronze', 'Silver', 'Gold'):
            self.assertGreaterEqual(rows[name]['historical_fair_statistics']['max_usd'], rows[name]['official_snapshot']['current_live_pool_max_bbbv_usd'])
        self.assertLessEqual(rows['Storm']['historical_fair_statistics']['max_usd'], rows['Storm']['official_snapshot']['current_live_pool_max_bbbv_usd'] + 0.0001)

    # ---------- WP03 / WP04 ----------
    def test_buyback_rules_and_lucky_statement(self):
        self.assertEqual([r['buyback_pct'] for r in self.rules['rates'][:3]], [90, 85, 50])
        self.assertEqual([r['seconds'] for r in self.rules['rates'][:3]], [3600, 86400, 259200])
        self.assertIn('no gas', self.rules['gas'].lower())
        self.assertEqual(self.rules['currency'], 'USDT')
        self.assertIn('draw resolves', self.rules['timing']['start'])
        self.assertTrue(self.rules['timing']['window_uses_pack_config_at_draw_time'])
        self.assertIn('retrospective', self.rules['current_rule_scope'])
        self.assertTrue(self.rules['pack_applicability']['same_rules_for_five_core_packs'])
        lm = self.rules['lucky_special_mechanics']
        self.assertEqual(lm['status'], 'verified_onchain_baked_into_fair_value')
        self.assertEqual(lm['quantified_rule_status'], 'verified_onchain_unified_buyback_model_applicable')
        ov = lm['onchain_verification']
        self.assertEqual(ov['lucky_closed_loop_samples'], 2414)
        self.assertEqual(ov['other_core_closed_loop_samples'], 14357)
        self.assertEqual(ov['exceptions'], 0)
        self.assertEqual(ov['observed_rates'], [0.9, 0.85])

    def test_valuation_field_relations_are_not_collapsed(self):
        defs = self.audit['field_definitions']
        for k in ('fair_reference_value', 'base_buyback_value', 'boosted_buyback_value', 'buyback_rate', 'quoted_buyback_amount', 'actual_net_received'):
            self.assertIn(k, defs)
        merkle = self.audit['evidence']['merkle_roots']
        self.assertGreaterEqual(merkle['sets_total'], 3716)
        self.assertEqual(merkle['local_vs_api_match'], merkle['sets_total'])
        self.assertEqual(merkle['direct_onchain_match'], merkle['sets_total'])
        self.assertEqual(merkle['onchain_mismatch_or_unavailable'], 0)
        onchain_bb = self.audit['evidence']['onchain_buyback_verification']
        self.assertEqual(onchain_bb['lucky_closed_loop_samples'], 2414)
        self.assertEqual(onchain_bb['other_core_closed_loop_samples'], 14357)
        self.assertEqual(onchain_bb['exceptions'], 0)
        self.assertEqual(onchain_bb['observed_ratios'], [0.9, 0.85])
        concl = {c['pack']: c for c in self.audit['pack_conclusions']}
        for name in ('Bronze', 'Silver', 'Gold', 'Storm'):
            self.assertEqual(concl[name]['base_buyback_value']['status'], 'verified_equal_for_set_time_bbbv')
            self.assertEqual(concl[name]['boosted_buyback_value']['status'], 'not_applicable')
            self.assertEqual(concl[name]['quoted_buyback_amount']['status'], 'modeled')
            self.assertEqual(concl[name]['actual_net_received']['status'], 'unknown')
        self.assertEqual(concl['Lucky']['base_buyback_value']['status'], 'verified_equal_for_set_time_bbbv')
        self.assertEqual(concl['Lucky']['boosted_buyback_value']['status'], 'baked_into_fair_value_no_post_draw_multiplier')
        self.assertEqual(concl['Lucky']['quoted_buyback_amount']['status'], 'modeled')
        self.assertEqual(concl['Lucky']['actual_net_received']['status'], 'unknown')
        samples = {x['pack']: x for x in self.audit['evidence']['public_draw_history_samples']}
        baseline_exact = {'Bronze': 100, 'Silver': 100, 'Gold': 96, 'Storm': 99}
        for pack, minimum in baseline_exact.items():
            self.assertGreaterEqual(samples[pack]['exact_valueInUsd_equals_draw_bbbv'], minimum, pack)
            self.assertLessEqual(samples[pack]['exact_valueInUsd_equals_draw_bbbv'], samples[pack]['present_in_completed_fair_sets'])
            self.assertLessEqual(samples[pack]['present_in_completed_fair_sets'], samples[pack]['sample_size'])
        pay = self.audit['evidence']['payment_receipt_sample']
        self.assertEqual((pay['sample_size'], pay['receipt_status_ok'], pay['usdt_transfer_reconciled']), (25, 25, 25))

    # ---------- WP06 / WP10 ----------
    def test_real_buyback_gap_is_not_fabricated(self):
        self.assertEqual(self.bev['data_status'], 'verified_onchain_buyback_rule_closed_loop_sample_scenario_not_all_players')
        self.assertTrue(self.bev['separate_from_simulation'])
        samples = self.bev['actual_buyback_samples']
        self.assertEqual(samples['linked_complete_records'], 16771)
        self.assertEqual(samples['lucky_closed_loop_records'], 2414)
        self.assertEqual(samples['other_core_closed_loop_records'], 14357)
        self.assertEqual(samples['exceptions'], 0)
        self.assertEqual(samples['status'], 'verified_onchain_rule_closed_loop')
        old = self.bev['old_buyback_events']
        self.assertEqual(old['buyback_success_txs'], 595)
        self.assertEqual(old['unique_identifiers'], 604)
        self.assertAlmostEqual(old['total_usdt'], 32550.129, places=3)
        inter = self.bev['new_witness_intersection']
        self.assertEqual(inter['witnesses_checked'], sum(p['fair']['acquired_slots'] for p in self.cov['packs']))
        self.assertTrue(all(v == 0 for v in inter['intersection_counts'].values()))
        self.assertIn('selection', self.bev['selection_bias_warning'].lower())
        self.assertIn('not-bought-back', inter['conclusion'])

    def test_merkle_payment_channel_and_privacy_in_public_aggregates(self):
        self.assertGreaterEqual(self.cov['merkle_root_summary']['sets_total'], 3716)
        self.assertEqual(self.cov['merkle_root_summary']['direct_onchain_match'], self.cov['merkle_root_summary']['sets_total'])
        self.assertEqual(self.cov['merkle_root_summary']['direct_onchain_mismatch_or_unavailable'], 0)
        self.assertTrue(self.cov['payment_evidence_summary']['level_2_usdt_transfer_reconciliation'].startswith('not performed for full history'))
        self.assertEqual(self.cov['date_conventions']['valuation_date'].split(';')[0], 'unknown')
        core_cov = {p['binance_display_name']: p for p in self.cov['packs'] if p.get('core_product')}
        self.assertEqual(set(core_cov), CORE)
        for p in core_cov.values():
            self.assertEqual(p['merkle_root_evidence']['status'], 'verified_all_three_levels')
            self.assertEqual(p['merkle_root_evidence']['direct_onchain_match'], p['merkle_root_evidence']['sets_api_served'])
            self.assertEqual(p['gate_data_data_status']['actual_buyback'], 'unknown')
        for f in self.public_files:
            hits = find_sensitive(load(f))
            self.assertEqual(hits, [], f + ' leaks sensitive fields: ' + str(hits[:3]))
        reg_text = (OUT / 'pack-registry.json').read_text()
        self.assertEqual(find_sensitive(load('pack-registry.json')), [])
        self.assertNotIn('buyer_address', reg_text.lower())

    # ---------- WP07 ----------
    def test_reference_break_even_matches_prior_audited_values(self):
        known_baseline = {'bronze': (0.3115, 0.380665, 0.663497), 'silver': (0.505664, 0.445987, 0.734901), 'gold': (0.445237, 0.334908, 0.634222), 'lucky': (0.363891, 0.371908, 0.606370), 'storm': (0.194021, 0.311518, 0.516532)}
        rows = {p['key']: p for p in self.be['core_packs']}
        for key, baseline_probs in known_baseline.items():
            for n, old_prob in zip(('1', '10', '100'), baseline_probs):
                ref = rows[key]['draw_scenarios'][n]['reference_value_break_even']
                prob = ref['break_even_probability']
                self.assertGreaterEqual(prob, 0.0)
                self.assertLessEqual(prob, 1.0)
                summary = ref.get('summary') or {}
                self.assertAlmostEqual(prob, summary.get('break_even_probability'), places=6, msg=f'{key} {n}')
                self.assertAlmostEqual(prob, old_prob, delta=0.05)
        baseline = json.loads((ROOT / 'tests/fixtures/frozen-baseline-2026-12-15/pack-breakeven.json').read_text())
        old_rows = {p['key']: p for p in baseline['core_packs']}
        for key, row in old_rows.items():
            for n, old_prob in zip(('1', '10', '100'), known_baseline[key]):
                self.assertAlmostEqual(row['draw_scenarios'][n]['reference_value_break_even']['break_even_probability'], old_prob, places=5)

    def test_buyback_scenarios_unified_across_all_five_core_packs(self):
        rows = {p['key']: p for p in self.be['core_packs']}
        snap_by_key = {p['key']: p for p in self.snap['core_packs']}
        required = {'mean_payout_usd', 'median_payout_usd', 'mean_recovery_ratio', 'median_recovery_ratio', 'break_even_probability', 'mean_profit_usd', 'median_profit_usd', 'average_loss_given_loss_usd', 'min_payout_usd', 'max_payout_usd', 'mean_return_pct', 'payout_distribution', 'profit_distribution'}
        for key in ('bronze', 'silver', 'gold', 'lucky', 'storm'):
            self.assertEqual(rows[key]['data_status'], 'modeled_retrospective_current_rule', key)
            for n in ('1', '10', '100'):
                sc = rows[key]['draw_scenarios'][n]
                self.assertEqual(sc['reference_value_break_even']['status'], 'verified_historical_reference_value', f'{key} {n}')
                self.assertNotIn('conditional_sensitivity', sc)
                for w, rate in (('first_hour', 90), ('hours_1_24', 85), ('hours_24_72', 50)):
                    b = sc['buyback_scenarios'][w]
                    self.assertEqual(b['data_status'], 'modeled_retrospective_current_rule_not_actual_cash', f'{key} {n} {w}')
                    self.assertEqual(b['buyback_pct'], rate)
                    self.assertTrue(required.issubset(b), f'{key} {n} {w}')
                    self.assertGreaterEqual(b['break_even_probability'], 0.0)
                    self.assertLessEqual(b['break_even_probability'], 1.0)
                    self.assertAlmostEqual(b['principal_usd'], rows[key]['price_usdt'] * int(n) * 1.0, places=2)
                    self.assertGreaterEqual(b['mean_payout_usd'], b['min_payout_usd'])
                    self.assertLessEqual(b['mean_payout_usd'], b['max_payout_usd'])
                    self.assertAlmostEqual(b['mean_profit_usd'], b['mean_payout_usd'] - b['principal_usd'], places=2)
                    if b['loss_probability'] == 1.0 and b['break_even_probability'] == 0:
                        self.assertAlmostEqual(b['average_loss_given_loss_usd'], b['principal_usd'] - b['mean_payout_usd'], places=2)
            self.assertEqual(rows[key]['draw_scenarios']['1']['simulation']['method'], 'exact_enumeration')
            self.assertEqual(rows[key]['draw_scenarios']['10']['simulation']['method'], 'without_replacement_monte_carlo_inside_each_set')
        # 100-draw exclusion is explicit and consistent with set sizes.
        for key, row in rows.items():
            sim = row['draw_scenarios']['100']['simulation']
            self.assertEqual(sim['sets_eligible'] + sim['sets_excluded'], sim['sets_total'])
            self.assertEqual(len(sim['excluded_set_ids']), sim['sets_excluded'])
        self.assertGreater(rows['bronze']['draw_scenarios']['100']['simulation']['sets_excluded'], 0)
        self.assertGreater(rows['silver']['draw_scenarios']['100']['simulation']['sets_excluded'], 0)
        self.assertEqual(rows['gold']['draw_scenarios']['100']['simulation']['sets_excluded'], 0)
        self.assertEqual(rows['storm']['draw_scenarios']['100']['simulation']['sets_excluded'], 0)
        # Lucky anti-double-counting check: 90%/85%/50% payouts apply directly to Fair valueInUsd.
        lucky_hist = snap_by_key['lucky']['historical_fair_statistics']
        for w, rate in (('first_hour', 90), ('hours_1_24', 85), ('hours_24_72', 50)):
            b1 = rows['lucky']['draw_scenarios']['1']['buyback_scenarios'][w]
            self.assertAlmostEqual(b1['mean_payout_usd'], lucky_hist['mean_usd'] * rate / 100.0, places=3)
            self.assertAlmostEqual(b1['median_payout_usd'], lucky_hist['median_usd'] * rate / 100.0, places=3)
            self.assertAlmostEqual(b1['mean_return_pct'], (b1['mean_payout_usd'] - 128.0) / 128.0 * 100.0, places=3)

    # ---------- WP08 / WP09 ----------
    def test_rankings_denominators_and_top_cards(self):
        rows = {p['binance_name']: p for p in self.rk['packs']}
        self.assertEqual(set(rows), CORE)
        expected_top = {'Bronze': 'Clawitzer', 'Silver': "Team Rocket's Houndoom", 'Gold': 'Zacian', 'Lucky': 'Nymble', 'Storm': "Cynthia's Spiritomb"}
        for name, en in expected_top.items():
            self.assertEqual(rows[name]['common_top5'][0]['names']['en'], en)
        snap_by_name = {p['binance_name']: p for p in self.snap['core_packs']}
        for name, pk in rows.items():
            d = pk['denominators']
            hist = snap_by_name[name]['historical_fair_statistics']
            self.assertEqual(d['historical_completed_sets'], hist['sets'])
            self.assertEqual(d['historical_slots'], hist['slots'])
            self.assertGreater(d['binance_observed_slots'], 0)
            self.assertLessEqual(d['binance_observed_slots'], d['historical_slots'])
            self.assertEqual(len(pk['common_top5']), 5)
            self.assertEqual(len(pk['common_top10']), 10)
            self.assertGreater(len(pk['common_complete_candidate_ranking']), 100)
            self.assertEqual(pk['common_top5'][0]['historical_count'], pk['common_complete_candidate_ranking'][0]['historical_count'])
            for x in pk['common_top5']:
                self.assertAlmostEqual(x['historical_share'], x['historical_count'] / d['historical_slots'], places=6)
                self.assertAlmostEqual(x['binance_observed_share'], x['binance_observed_count'] / d['binance_observed_slots'], places=6)
                self.assertTrue(x['names']['zh'] and x['names']['en'] and x['names']['original'])
                self.assertEqual(x['verified_buyback_amount_usd'], None)
                self.assertEqual(x['verified_buyback_status'], 'unknown_no_actual_quote_or_payout_linked')
                self.assertEqual(x['modeled_first_hour_90pct_buyback']['status'], 'modeled_not_actual_quote')
            highs = [x['reference_value_median_usd'] for x in pk['high_value_top10']]
            lows = [x['reference_value_median_usd'] for x in pk['low_value_top10']]
            self.assertEqual(highs, sorted(highs, reverse=True))
            self.assertEqual(lows, sorted(lows))
            self.assertEqual(len(pk['most_common_pokemon_top10']), 10)
            self.assertLessEqual(sum(s['historical_share'] for s in pk['most_common_pokemon_top10']), 1.0001)

    def test_image_manifest_has_deduped_real_targets(self):
        expected_keys = {
            x['graded_card_key']
            for pk in self.rk['packs']
            for lk in ('common_top10', 'high_value_top10', 'low_value_top10')
            for x in pk[lk]
        }
        keys = [x['graded_card_key'] for x in self.man['items']]
        self.assertGreater(len(keys), 0)
        self.assertEqual(len(keys), len(expected_keys))
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), expected_keys)
        self.assertEqual(self.man['unique_target_identities'], len(self.man['items']))
        self.assertEqual(self.man['downloaded_ok'], len(self.man['items']))
        self.assertEqual(self.man['download_failed'], 0)
        self.assertEqual(self.man['catalogue_matched_targets'] + self.man['unmatched_catalogue_provisional_targets'], len(self.man['items']))
        for x in self.man['items']:
            self.assertTrue(x['source']['source_url'].startswith('https://8nothtoc5ds7a0x3.public.blob.vercel-storage.com/graded-cards-renders/'))
            self.assertEqual(x['source_type'], 'fair_api_graded_slab_render_same_slot_identity')
            self.assertTrue(x['source']['source_slot_title'])
            self.assertTrue(x['cached_file'].startswith('card-images/'))
            self.assertEqual(x['identity_checks']['grade_identity_matches_ranking'], True)
            self.assertEqual(x['identity_checks']['card_name_en'], x['names']['en'])
            self.assertIn(x['download_status'], ('downloaded_real_source_thumbnail', 'downloaded_thumbnail_cached'))
        for pk in self.rk['packs']:
            for lk in ('common_top5', 'high_value_top5', 'low_value_top5'):
                for x in pk[lk]:
                    self.assertIn('card_image', x)
                    self.assertEqual(x['card_image']['download_status'], 'downloaded_thumbnail_cached')

    def test_all_ten_public_json_exist_and_no_private_keys(self):
        for f in self.public_files:
            self.assertTrue((OUT / f).exists(), f)
            self.assertEqual(find_sensitive(load(f)), [], f)
            self.assertIsInstance(json.loads((OUT / f).read_text()), dict)

if __name__ == '__main__':
    unittest.main()
