import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import bw_backfill as fill
import bw_flows as flow
from test_bw_archive import payment


class Backfill(unittest.TestCase):
    def setUp(self):
        self.edges = [dict(before='1970-01-01', block=0, next=0), dict(block=501, next=4)]
        self.row = payment()['rows'][0]

    def test_gap_is_not_revenue(self):
        days, paid = fill.audit({'tx': self.row}, self.edges)
        self.assertEqual(days[0]['gaps'], [[2, 3]])
        self.assertEqual(days[0]['gasWei'], 32)
        self.assertEqual(len(paid), 2)

    def test_counter_boundary(self):
        self.edges[1]['next'] = 1
        with self.assertRaisesRegex(ValueError, 'counter mismatch'):
            fill.audit({'tx': self.row}, self.edges)

    def test_resume_at_missing_shard(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            tasks=list(fill.index(root,self.edges))
            self.assertEqual(len(tasks),2)
            fill.bw.put(root/tasks[0][0],[])
            self.assertEqual(list(fill.index(root,self.edges)),tasks[1:])
            self.assertEqual(tasks[-1][2][0]['toBlock'],hex(501))

    def test_receipt_fork(self):
        r=dict(transactionHash='tx',blockHash='new')
        with self.assertRaisesRegex(ValueError,'fork'):
            fill.receipt_row(r,dict(r,blockHash='old'))

    def test_stock_is_not_return(self):
        self.assertEqual(flow.paths([], 'stock', {}), (0, []))
        es=[dict(sender='stock',recipient='a',hash='1'),
            dict(sender='a',recipient='stock',hash='2')]
        self.assertEqual(flow.paths(es,'stock',{'1':5,'2':7}), (1,[2]))
        self.assertEqual(flow.paths(es,'stock',{'1':5,'2':7},5), (0,[]))
        es[1]['sender']='b'
        with self.assertRaisesRegex(ValueError,'discontinuity'):
            flow.paths(es,'stock',{'1':5,'2':7})

    def test_snapshot_rollback_and_corruption(self):
        from bw_update import snapshot
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            first=snapshot(root,{'verified':1})
            second=snapshot(root,{'verified':2})
            self.assertEqual(snapshot(root,{'verified':2}),second)
            pointer=root/'snapshots/current.json'
            self.assertEqual(fill.bw.read(pointer)['previous'], first)
            (root/'snapshots'/first).write_text('bad')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                snapshot(root,{'verified':1})
            self.assertEqual(fill.bw.read(pointer)['name'],second)

    def test_missing_suffix_subdivided(self):
        with TemporaryDirectory() as tmp:
            tasks=list(fill.repairs(Path(tmp),{'tx':self.row},self.edges))
            self.assertEqual(len(tasks),5)
            self.assertEqual(tasks[-1][2][0]['toBlock'],hex(501))

    def test_bulk_payout_links_are_required(self):
        payout=dict(keys=['11','12'],recipient='0x5',amountWei='100')
        words=[96,448,512,5,160,int(flow.USDT,16),100,256,2,123,124,2,11,12]
        tx=dict(to=flow.MACHINE,input='0x2780e92d'+''.join(f'{v:064x}' for v in words))
        self.assertEqual(flow.payout_input(tx,payout),[123,124])
        with self.assertRaisesRegex(ValueError,'input mismatch'):
            flow.payout_input(tx,dict(payout,amountWei='99'))

    def test_distinguish_source_errors(self):
        for status,reason,kind in [(200,'maximum block range 500','span'),
                                   (200,'header not found','history'),
                                   (429,'','quota'),(529,'','overload'),(401,'','access')]:
            self.assertEqual(fill.classify(status,reason),kind)
