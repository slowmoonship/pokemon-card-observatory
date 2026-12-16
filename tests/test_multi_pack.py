"""Offline checks for the multi-pack V1.1.0 research candidate artifacts."""
import json, math, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts' / 'multi_pack'))
import keccak

class MultiPackArtifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads((ROOT / 'config/multi-pack.json').read_text())
        cls.reg = json.loads((ROOT / 'reports/multi-pack/pack-registry.json').read_text())
        cls.cov = json.loads((ROOT / 'reports/multi-pack/coverage-matrix.json').read_text())
        cls.cmp = json.loads((ROOT / 'reports/multi-pack/pack-comparison.json').read_text())

    def test_keccak_vectors(self):
        self.assertEqual(keccak.keccak256_hex(b''), '0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470')
        self.assertEqual(keccak.keccak256_hex(b'abc'), '0x4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45')

    def test_registry_identities_unique_and_namespaced(self):
        packs = self.reg['packs']
        ids = [p['pack_id'] for p in packs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(packs), 32)
        self.assertEqual(self.cfg['proxy_contract'], '0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f')
        self.assertEqual(self.cfg['binance_wallet_channel_tag'], '0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501')
        self.assertTrue(all(len(i) == 66 and i.startswith('0x') for i in ids))

    def test_channel_scope_is_not_price_inferred(self):
        packs = {p['name']: p for p in self.reg['packs']}
        # Lucky is Binance-confirmed and nearly exclusive; PANDORA 48 is shared with other tags.
        self.assertTrue(packs['BW x Renaiss 128']['binance_confirmed'])
        self.assertTrue(packs['PANDORA 48']['shared_machine'])
        self.assertFalse(packs['PANDORA 48']['binance_exclusive'])
        self.assertEqual(packs['BW x Renaiss 128']['binance_channel_tag'] if 'binance_channel_tag' in packs['BW x Renaiss 128'] else self.reg['binance_channel_tag'], self.cfg['binance_wallet_channel_tag'])
        confirmed = [p for p in packs.values() if p['binance_confirmed']]
        self.assertGreaterEqual(len(confirmed), 8)

    def test_fair_archive_completeness_counts(self):
        packs = self.cov['packs']
        fair = [p for p in packs if p['fair']['discovered_sold_sets'] > 0]
        self.assertEqual(len(fair), 10)
        # New completed sets may only add cumulative data; never regress below frozen baseline.
        self.assertGreaterEqual(sum(p['fair']['discovered_sold_sets'] for p in fair), 3716)
        self.assertGreaterEqual(sum(p['fair']['acquired_slots'] for p in fair), 889881)
        self.assertEqual(sum(p['fair']['discovered_sold_sets'] for p in fair), sum(p['fair']['complete_composition_sets'] for p in fair))
        self.assertEqual(sum(p['fair']['acquired_slots'] for p in fair), sum(p['fair']['known_slots'] for p in fair))
        self.assertTrue(all(p['fair']['root_verified_sets'] == p['fair']['complete_composition_sets'] for p in fair))
        self.assertTrue(all(p['fair']['witness_slots'] == p['fair']['acquired_slots'] for p in fair))
        self.assertTrue(all(p['value']['missing_value_slots'] == 0 for p in fair))
        self.assertTrue(all(p['fair']['missing_sold_set_ids'] == 0 for p in fair))

    def test_active_sets_are_not_counted_as_historical_composition(self):
        active = sum(p['fair']['active_sealed_sets'] for p in self.cov['packs'])
        self.assertEqual(active, 9)
        fair = [p for p in self.cov['packs'] if p['fair']['discovered_sold_sets'] > 0]
        self.assertTrue(all(p['fair']['complete_composition_sets'] == p['fair']['discovered_sold_sets'] for p in fair))

    def test_pokemon_vs_non_pokemon_comparison_scope(self):
        rows = self.cmp['comparison_pokemon']
        names = {r['name'] for r in rows}
        self.assertEqual(names, {'PANDORA 28', 'PANDORA 48', 'PANDORA 88 Plus', 'PANDORA 88', 'BW x Renaiss 128', 'Pandora Pro 184', 'PANDORA 248'})
        for r in rows:
            self.assertTrue(r['reliable_for_comparison'])
            self.assertGreater(r['price_usdt'], 0)
            self.assertGreater(r['sample_slots'], 0)
            for key in ('single_draw_breakeven', 'ten_draw_breakeven', 'hundred_draw_breakeven'):
                self.assertGreaterEqual(r[key], 0.0)
                self.assertLessEqual(r[key], 1.0)
        np_names = {p['name'] for p in self.cmp['non_pokemon_packs']}
        self.assertEqual(np_names, {'ODYSSEY 68', 'Odyssey Pro 244', 'Reward Pack'})

    def test_lucky_reattribution_keeps_old_scope_separate(self):
        la = self.cmp['lucky_channel_audit']['chain_observed_at_cutoff']
        self.assertEqual(la['draws'], 55852)
        self.assertEqual(la['binance_draws'] + la['non_binance_draws'], la['draws'])
        self.assertLess(la['binance_draws'], la['draws'])
        self.assertAlmostEqual(la['binance_share_percent'], la['binance_draws'] / la['draws'] * 100, places=6)

    def test_no_private_wallet_or_receipt_dump_in_public_candidates(self):
        for rel in ('reports/multi-pack/pack-registry.json', 'reports/multi-pack/coverage-matrix.json', 'reports/multi-pack/pack-comparison.json'):
            text = (ROOT / rel).read_text()
            self.assertNotIn('buyer_address', text)
            self.assertNotIn('raw_logs', text)
            self.assertNotIn('/home/', text)
            self.assertNotIn('64a9df0874fb4a93b9d0a3849de012d3', text)
            self.assertNotIn('private', text.lower()) if 'private_test' not in text else None

if __name__ == '__main__':
    unittest.main()
