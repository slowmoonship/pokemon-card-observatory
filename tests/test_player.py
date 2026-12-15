"""Regression checks against the actual public build and frozen three-Set sample."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prepare import ROOT, prepare


class PlayerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.site = Path(directory.name)
        prepare(ROOT/"config/seed.json", cls.site)
        cls.data = json.loads((cls.site/"binance-statistics.json").read_text())
        cls.windows = cls.data['windows']

    def test_population_and_book(self):
        combined = self.windows['all']
        sets = [self.windows[str(s)] for s in (156,157,158)]
        self.assertEqual(combined['draws'], 978)
        self.assertEqual(combined['book']['probabilities'].keys(), {'1'})
        for w in self.windows.values():
            values = w['values']
            self.assertEqual(sum(w['tiers'].values()), w['draws'])
            self.assertEqual(sum(b['count'] for b in values['histogram']), w['draws'])
            self.assertEqual(values['count'], w['draws'])
            self.assertAlmostEqual(w['book']['ratio'], values['mean']/w['book']['costCents'])
            self.assertAlmostEqual(sum(s['share'] for s in w['species']), 1)
            for s in w['species']:
                self.assertAlmostEqual(s['appearance'], s['count']/w['draws'])
                self.assertLessEqual(s['dispatch'],s['requested'])
            for n, exp in w['experiments'].items():
                self.assertAlmostEqual(exp['mean'], int(n)*values['mean'])
                self.assertEqual(sum(b['count'] for b in exp['histogram']), exp['trials'])
                self.assertEqual(exp['thresholdShare'], w['book']['probabilities'][n])
                self.assertLessEqual(exp['mc95'][0],exp['thresholdShare'])
                self.assertGreaterEqual(exp['mc95'][1],exp['thresholdShare'])
        for w in sets:
            self.assertEqual(set(w['experiments']), {'10','100'})
        self.assertAlmostEqual(combined['book']['probabilities']['1'],
            sum(w['draws']*w['book']['probabilities']['1'] for w in sets)/978)

    def test_gallery(self):
        ranks = []
        for w in self.windows.values():
            for field in ('value','count'):
                for direction in (1,-1):
                    ranks.extend(sorted(w['cards'],key=lambda c:(c[field]*direction,c['key']))[:10])
        self.assertEqual(len(ranks),160)
        self.assertEqual(len({c['face']['src'] for c in ranks}),70)
        cards = self.windows['all']['cards']
        self.assertEqual(len({c['printing'] for c in cards}),223)
        self.assertEqual({c['printing'] for c in cards if 'face' not in c},{'ja:s8a-p:14'})
        for c in cards:
            if 'face' in c:
                self.assertTrue(c['face']['artist'])
                self.assertTrue((self.site/c['face']['src']).is_file())
        for s in self.windows['all']['species']:
            dex = str(s['id'])
            fallback = 'assets/slowbro-mark.webp' if dex=='80' else f'assets/species/{dex}.webp'
            self.assertTrue((self.site/self.data['portraits'].get(dex,fallback)).exists())

    def test_isolation(self):
        def inspect(row):
            self.assertFalse(set(row) & set('token_id asset_id checkout_id wallet order tx owners raw token certificate buyer'.split()))
            return row
        json.loads((self.site/'binance-statistics.json').read_text(), object_hook=inspect)
        for name in ('player.json','binance-research.json','draws.json','requests.jsonl','orders.json'):
            self.assertFalse((self.site/name).exists())
        self.assertFalse(list(self.site.rglob('*.sqlite')))
