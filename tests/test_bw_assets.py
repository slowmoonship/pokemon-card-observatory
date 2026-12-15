import gzip
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import bw_assets as b


def topic(n):
    return '0x'+b.word(n)


def log(contract, topics, index, data='0x'):
    return dict(transactionHash='tx',logIndex=index,address=contract,topics=topics,data=data)


class AssetTest(unittest.TestCase):
    def test_supply_replay_duplicate_burn_remint_and_snapshot_height(self):
        def transfer(src,dst,n):
            return log(b.NFT,[b.TRANSFER,topic(src),topic(dst),topic(55)],n)
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'2026-12-12.json.gz'
            def index(logs, height=10):
                rows=[dict(header=dict(number=10, hash='hash'),logs=logs)]
                with gzip.open(path,'wt') as f:
                    json.dump(dict(lo=10,hi=10,rows=rows),f)
                closing=dict(number=hex(height),hash='hash',totalSupply=1,owners={'55':'0x'+f'{2:040x}'})
                return b.replay([path],Path(tmp),0,Path(tmp)/'index.json',closing)
            logs=[transfer(0,1,0),transfer(1,0,1),transfer(0,2,2)]
            row=index(logs)[0]
            self.assertEqual((row['mint'],row['burn'],row['remint'],row['supply']),(2,1,1,1))
            self.assertNotIn('dispatch',row)
            with self.assertRaises(ValueError):
                index(logs+logs)
            with self.assertRaises(ValueError):
                index(logs,11)
            with self.assertRaises(ValueError):
                index([transfer(0,1,0),transfer(2,0,1),transfer(0,2,2)])

    def test_redemption_requires_receipt_token_and_order(self):
        burn=log(b.NFT,[b.TRANSFER,topic(int(b.VAULT,16)),topic(0),topic(8)],1)
        event=log(b.VAULT,[b.DISPATCH,topic(9),topic(8),topic(1)],'0x2',
                  topic(0)+b.word(64)+b.word(65)+'ab'*65+'00'*31)
        receipt=dict(status='0x1',transactionHash='tx',blockHash='hash',
                     logs=[dict(burn,logIndex='0x1')])
        self.assertIsNone(b.dispatch(receipt,burn,'hash'))
        receipt['logs'].append(event)
        self.assertEqual(b.dispatch(receipt,burn,'hash'),topic(9))
        event['topics'][2]=topic(7)
        self.assertIsNone(b.dispatch(receipt,burn,'hash'))

    def test_batch_buyback_usdt_recipient_amount_and_duplicate(self):
        data='0x'+''.join(b.word(v) for v in [int(b.USDT,16),100,96,2,9,11])
        payout=log(b.MACHINE,[b.PAYOUT,topic(3)],2,data)
        debit=log(b.USDT,[b.TRANSFER,topic(int(b.MACHINE,16)),topic(3)],1,topic(100))
        rows=[dict(transactions=[dict(hash='tx',status=1)],logs=[payout,debit])]
        self.assertEqual(b.buybacks(rows)['tx']['keys'],['9','11'])
        with self.assertRaises(ValueError):
            b.buybacks(rows*2)
        debit['data']=topic(99)
        with self.assertRaises(ValueError):
            b.buybacks(rows)
        debit['data']=topic(100)
        debit['topics'][2]=topic(4)
        with self.assertRaises(ValueError):
            b.buybacks(rows)

    def test_snapshot_page_and_role_evidence(self):
        raw='0x'+''.join(b.word(n) for n in [32,1,32,1,64,32,42])
        self.assertEqual(b.decode(raw,1),[42])
        with self.assertRaises(ValueError):
            b.decode(raw,2)
        with self.assertRaises(ValueError):
            b.check_page({'1':b.VAULT},{'1':b.NFT},1)
        with self.assertRaises(ValueError):
            b.registry({b.VAULT:dict(role='inventory')})
        snap=dict(number='0x1',hash='hash',owners={'3':b.NFT,'9':b.VAULT},totalSupply=2)
        roles={'height':'0x1','hash':'hash','0x5bf8633a':dict(result=topic(int(b.NFT,16))),
               '0x15d52a5c':dict(result=topic(int(b.VAULT,16)))}
        balance=dict(owner=b.VAULT,balance=1,height='0x1')
        self.assertEqual(b.inventory(snap,roles,balance,['9'])['sampleInventory'],1)
        balance['height']='0x2'
        with self.assertRaises(ValueError):
            b.inventory(snap,roles,balance,['9'])

    def test_redemption_fee_return_and_amount_rejection(self):
        user='0x'+f'{1:040x}'
        base=dict(token='9',hash='hash',kind='transfer',log=1,block=10)
        index=dict(days=[dict(date='2026-12-12',lastBlock=10)],events=[
            dict(base,tx='x',sender=user,recipient=b.VAULT),
            dict(base,tx='y',sender=b.VAULT,recipient=user)])
        vault=topic(int(b.VAULT,16))
        logs=[log(b.NFT,[b.TRANSFER,topic(1),vault,topic(9)],'0x1'),
              log(b.VAULT,[b.REQUEST,topic(8),topic(9),topic(1)],'0x2'),
              log(b.COLLECTOR,[b.FEE],'0x3',topic(1)),
              log(b.USDT,[b.TRANSFER,topic(1),topic(int(b.MACHINE,16))],'0x4',topic(1))]
        cancel=[log(b.NFT,[b.TRANSFER,vault,topic(1),topic(9)],'0x1'),
                log(b.VAULT,[b.CANCEL,topic(8),topic(9),topic(1)],'0x2')]
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            def run():
                for tx,rows in [('x',logs),('y',cancel)]:
                    receipt=dict(transactionHash=tx,status='0x1',blockHash='hash',
                                 logs=[dict(row,transactionHash=tx) for row in rows])
                    b.save(folder/(tx+'.json'),receipt)
                return b.vault_activity(index,folder,b.MACHINE)
            result=run()
            self.assertEqual((result['matchedCancel'],result['pendingInWindow'],result['feeWei']),(1,0,'1'))
            logs[-1]['data']=topic(2)
            with self.assertRaises(ValueError):
                run()
