from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from ledger import ROOT, SourceUnavailable, load, pair, update, validate
from prepare import prepare


class PublicEvidence(unittest.TestCase):
    def setUp(self):
        self.config = load(ROOT / "config/cohort.json")
        self.seed = load(ROOT / "config/seed.json")

    def test_archive_has_five_verified_rounds(self):
        state = validate(self.seed, self.config)
        self.assertEqual(len(state["cycles"]), 5)
        self.assertEqual(sum(c["payment"]["atoms"] for c in state["cycles"]), 200_000_000)
        self.assertEqual(sum(c["buyback"]["atoms"] for c in state["cycles"]), 238_000_000)
        self.assertEqual(sum(c["payment"]["funding"] == "routed" for c in state["cycles"]), 1)

    def test_wallets_and_extra_fields_cannot_enter_state(self):
        state = deepcopy(self.seed)
        state["cycles"][0]["award"]["wallet"] = "not an approved field"
        with self.assertRaises(ValueError):
            validate(state, self.config)

    def test_repair_rejects_duplicate_transaction(self):
        state = deepcopy(self.seed)
        state["cycles"].append(state["cycles"][0])
        with self.assertRaises(ValueError):
            validate(state, self.config)

    def test_checkpoint_persists_and_missing_checkpoint_raises(self):
        time = int(datetime.now(timezone.utc).timestamp())
        sig = self.seed["cycles"][0]["award"]["signature"]

        class Index:
            requests = 1
            def history(self, mint, before=None):
                return [{"signature": sig, "blockTime": time-10, "err": None, "memo": None}]

        state = update(Index(), self.seed, time)
        self.assertEqual(state["checkpoint"], sig)
        self.assertEqual(state["cycles"], self.seed["cycles"])
        self.assertEqual(update(Index(), state, time+1)["checkpoint"], sig)
        with self.assertRaises(SourceUnavailable):
            update(Index(), {**state, "checkpoint": self.seed["cycles"][0]["payment"]["signature"]}, time)

    def test_different_owner_fails_pairing(self):
        events = [{"memo":"a","role":role,"player":player,"inventory":"i","atoms":n,
                   "slot":index+1,"timestamp":index+1,"signature":str(index),"funding":"direct"}
                  for index,(role,player,n) in enumerate([("open","a",1),("send","a",None),("buyback","b",1)])]
        self.assertFalse(pair(events)[0])

    def test_publish_only_reviewed_contract_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "site"
            prepare(ROOT / "config/seed.json", destination)
            overview = load(destination / "data/overview.json")
            self.assertIsNone(overview["data"]["market_total_24h"])
            self.assertIsNone(overview["data"]["matched_24h"])
            self.assertEqual(overview["data"]["cycles"], 5)
            self.assertFalse(list(destination.rglob("*.ipynb")))
            lifecycle = load(destination / "data/card_lifecycle_metrics.json")
            self.assertEqual(len(lifecycle["data"]["archive_awards"]), 5)
            statuses = load(destination / "data/data_status.json")
            self.assertEqual(statuses["data"]["freshness"], "sample_only")
            self.assertIsNone(statuses["data"]["recent_publish_success_time"])


if __name__ == "__main__":
    unittest.main()
