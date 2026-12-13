from copy import deepcopy
import json
from pathlib import Path
import unittest

from scripts.bw_counters import compare
from scripts.bw_fx import convert
from scripts.bw_projection import project, FIELDS


class Projection(unittest.TestCase):
    def test_first_id_and_reset(self):
        edges = [dict(before="2026-11-24",block=1,next=0),dict(before="2026-11-25",block=2,next=6)]
        self.assertEqual(compare(edges,[])[0]["delta"], 5)
        with self.assertRaises(ValueError):
            compare(edges+edges,[])
        with self.assertRaises(ValueError):
            compare(edges,[dict(date="2026-11-24",draws=6)])

    def test_currency_and_missing_day(self):
        rows = [dict(date="1970-01-01",draws=3,gasWei="3000000000000000"),
                dict(date="1970-01-02",draws=0,gasWei="0")]
        one,two = convert(rows,[[0,100,500,200,400,1]])
        self.assertEqual(one["gasUSD"],"1.200")
        self.assertEqual(one["gasBNBPerDraw"],"0.001")
        self.assertIsNone(two["gasUSD"])
        self.assertIsNone(two["gasBNBPerDraw"])

    def test_checked_public_projection(self):
        data = json.loads((Path(__file__).resolve().parents[1]/"web/binance-statistics.json").read_text())
        rows = data["days"]
        for d in rows:
            self.assertEqual(set(d),set(FIELDS)|{"requests","dispatch"})
            self.assertEqual(d["debitUSDT"],d["draws"]*128)
        raw = [dict(d,unitPrices={str(128*10**18):d["draws"]},usdtWei=str(d["draws"]*128*10**18),
                    privateField="never publish",unmatchedCheckouts=0,unmatchedTransfers=0) for d in rows]
        self.assertNotIn("privateField",str(project(raw)))
        for key,val in [("unmatchedTransfers",1),("usdtWei","0"),("closeSupply",0),("buyers","wallet")]:
            bad = deepcopy(raw)
            bad[0][key] = val
            with self.assertRaises(ValueError):
                project(bad)
        self.assertEqual(sum(x["delta"] for x in data["counters"]),55383)
        self.assertEqual(sum(x["requests"] for x in rows),142)
        self.assertEqual(sum(x["dispatch"] for x in rows),92)
        v = data["redemption"]
        self.assertEqual(v["requests"],v["matchedDispatch"]+v["matchedCancel"]+v["pendingInWindow"])
        self.assertTrue(all(set(x)=={"date","delta"} for x in data["counters"]))
        self.assertEqual(set(data["ownership"]),set("height time supply inventory sample holders sampleInventory vaultAssets sharedHolders sampleVault".split()))
        self.assertEqual(set(v),set("matchedCancel matchedDispatch pendingInWindow requestTransactions requests feeWei singleWeiFees".split()))
        self.assertEqual(set(data["sharedBuybacks"]),set("firstBlock lastBlock transactions milliUSDT multi".split()))
