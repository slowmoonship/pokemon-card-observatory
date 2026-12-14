import json
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import date, timedelta

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import bw_daily as daily
from bw_projection import payment_history
from bw_archive import read, put
from bw_backfill import repairs


class Refresh(unittest.TestCase):
    def test_isolate_launch_and_unknown(self):
        rows=[dict(date='2026-11-24',delta=5,transactions=5,draws=5,missing=0,
                   batchTransactions=0,gasWei=1,usdtWei=640*10**18,checkouts=5,secret='private'),
              dict(date='2026-11-25',delta=12,missing=12)]
        counters=[dict(date=d['date'],delta=d['delta']) for d in rows]
        result=payment_history(rows,counters)
        self.assertEqual(result['preAnnouncement']['debitUSDT'],640)
        self.assertNotIn('secret',str(result))
        self.assertNotIn('draws',result['operations'][0])
        rows[0]['transactions']=4
        with self.assertRaises(ValueError):
            payment_history(rows,counters)

    def test_partial_counter(self):
        data=read(Path(__file__).resolve().parents[1]/'web/binance-statistics.json')
        history=data['history']
        rows=[history['preAnnouncement']]+history['operations']
        self.assertEqual([x['date'] for x in rows],[x['date'] for x in data['counters']])
        for d,c in zip(rows,data['counters']):
            self.assertEqual(d.get('draws',0)+d['missing'],c['delta'])
            self.assertFalse(set(d)-set('date draws missing transactions batches gasWei debitUSDT'.split()))
        self.assertEqual(history['preAnnouncement']['transactions'],5)
        self.assertTrue(all(d['missing']==0 for d in rows[-len(data['days']):]))

    def test_false_empty_repair(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            put(root/'logs-1.gz',[])
            edges=[dict(next=1,block=0),dict(next=4,block=500)]
            self.assertEqual(len(list(repairs(root,{},edges))),4)

    def test_daily_stops_before_unreconciled_day(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'bw').mkdir()
            today=daily.datetime.now(daily.timezone.utc).date()
            yesterday=today-timedelta(days=1)
            put(root/'bw/summary.json',dict(anchor='a',days=[
                dict(date=str(yesterday-timedelta(days=1)),lastId=1,lastBlock=100,closeSupply=4)]))
            edges=[dict(before=str(yesterday),block=100,next=2,hash='a'),
                   dict(before=str(today),block=101,next=3,hash='b')]
            h=dict(number=101,hash='b',timestamp=daily.chain.timestamp(str(yesterday)))
            with patch.object(daily,'boundaries',return_value=edges), patch.object(
                    daily.chain,'collect',return_value=dict(lo=101,hi=101,rows=[dict(header=h)])):
                with self.assertRaisesRegex(ValueError,'payment coverage'):
                    daily.refresh(root,root/'daily')
                self.assertFalse((root/'daily/complete.json').exists())
                edges[1]['next']=2
                with patch.object(daily.chain,'verify',return_value=dict(supply=[4,4])), patch.object(
                        daily.chain,'block',return_value=h):
                    daily.refresh(root,root/'daily')
                    daily.refresh(root,root/'daily')
                self.assertEqual(len(read(root/'daily/complete.json')['days']),1)

    def test_budget_and_retry_after(self):
        import bw_meter
        from unittest.mock import Mock
        session=Mock()
        response=session.post.return_value
        response.content=b'[]'
        response.status_code=429
        response.ok=False
        response.headers={'Retry-After':'12'}
        with TemporaryDirectory() as tmp, patch.dict(sys.modules,requests=session), patch.object(
                bw_meter.time,'sleep') as sleep, bw_meter.meter(Path(tmp),2):
            payload=[dict(method='eth_getLogs')]*2
            bw_meter.post('rpc',json=payload)
            sleep.assert_called_once_with(12)
            with self.assertRaisesRegex(RuntimeError,'budget'):
                bw_meter.post('rpc',json=payload)
            self.assertEqual(session.post.call_count,1)
            record=json.loads((Path(tmp)/'requests.jsonl').read_text())
            self.assertEqual((record['status'],record['calls'],record['ok']),(429,2,0))

    def test_proven_false_empty(self):
        from bw_backfill import diagnostics
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            put(root/'logs-1.gz',[])
            put(root/'logs-gap-1-125.gz',[dict(blockNumber='0x2',transactionHash='tx')])
            report=diagnostics(root,[dict(block=0),dict(block=501)],[dict(missing=2)])[0]
            self.assertEqual((report['unqueried'],report['falseEmpty'],report['missing']),(1,1,2))

    def test_burn_is_not_an_unknown_holder(self):
        data=read(Path(__file__).resolve().parents[1]/'web/binance-statistics.json')
        o=data['ownership']
        life=data['lifecycle']
        self.assertEqual(life,dict(burned=1,dispatch=1,requests=5,returns=0,exits=14))
        self.assertEqual(o['sample']-o['sampleInventory']-o['sampleVault']-life['burned'],9)
        self.assertEqual(o['height'],139198140)
        self.assertEqual(o['supply'],32105)
