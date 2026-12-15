import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from prepare import ROOT, load, validate_collection


class CollectionReleaseTest(unittest.TestCase):
    def setUp(self):
        self.catalogue = load(ROOT / 'web/collection-catalogue.json')

    def test_reviewed_catalogue(self):
        validate_collection(self.catalogue)

    def test_rejects_unreviewed_fields_and_sources(self):
        for field in ('certificate', 'reference_usd_cents', 'population', 'roster'):
            with self.subTest(field=field):
                payload = copy.deepcopy(self.catalogue)
                payload['cards'][0][field] = 'private'
                with self.assertRaises(ValueError):
                    validate_collection(payload)
        self.catalogue['cards'][0]['sources'][0][2] = 'https://www.psacard.com/cert/123456789'
        with self.assertRaises(ValueError):
            validate_collection(self.catalogue)

    def test_rejects_precise_tier_probabilities(self):
        self.catalogue['pools'][0]['upperTierPercent'][0] = 23.44
        with self.assertRaises(ValueError):
            validate_collection(self.catalogue)
