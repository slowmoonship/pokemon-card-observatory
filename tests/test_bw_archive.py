from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import bw_archive as bw


def payment():
    buyer = '0x' + '1' * 64
    data = [int(bw.USDT, 16), 96, 256 * 10**18, 2, 0, 1]
    checkout = dict(address=bw.PROXY, topics=[bw.CHECKOUT, buyer, bw.PACK, '0x0'],
                    data='0x' + ''.join(f'{v:064x}' for v in data),
                    logIndex=2, transactionHash='tx')
    debit = dict(address=bw.USDT, topics=[bw.TRANSFER, buyer, bw.PROXY],
                 data=hex(data[2]), logIndex=1, transactionHash='tx')
    tx = {'hash': 'tx', 'from': '0x34', 'status': 1, 'gasUsed': '0x10', 'effectiveGasPrice': '0x2'}
    row = dict(header=dict(hash='aa', number=1, timestamp=0), transactions=[tx], logs=[debit, checkout])
    return dict(lo=1, hi=1, rows=[row])


class ArchiveTest(unittest.TestCase):
    def test_payment_and_batch_gas(self):
        row, _ = bw.summarize('1970-01-01', payment(), set(), {})
        self.assertEqual([row[k] for k in ('draws', 'transactions', 'batchTransactions', 'gasWei')],
                         [2, 1, 1, '32'])
        self.assertEqual(row['gasPayer'], {'different': 1})
        self.assertEqual(int(row['usdtWei']), 256*10**18)
        self.assertIsNone(row['platformFee'])

    def test_reject_mismatches(self):
        for change in ('duplicate log', 'duplicate transaction', 'missing transfer', 'UTC', 'layout'):
            page = payment()
            row = page['rows'][0]
            if change == 'duplicate log':
                row['logs'] *= 2
            elif change == 'duplicate transaction':
                row['transactions'] *= 2
            elif change == 'missing transfer':
                row['logs'].pop(0)
            elif change == 'UTC':
                row['header']['timestamp'] = 86400
            else:
                row['logs'][1]['data'] += '0'
            with self.subTest(change), self.assertRaises(ValueError):
                bw.summarize('1970-01-01', page, set(), {})
        with self.assertRaisesRegex(ValueError, 'duplicate payment'):
            bw.summarize('1970-01-01', payment(), {'tx'}, {})
        with self.assertRaisesRegex(ValueError, 'duplicate draw'):
            bw.summarize('1970-01-01', payment(), set(), {0: None})

    def test_interruption_resume_and_fork(self):
        first = payment()['rows']
        second = [dict(header=dict(number=2, hash='bb', timestamp=1))]
        with TemporaryDirectory() as folder, patch.object(bw, 'query') as q:
            root = Path(folder)
            q.side_effect = [first, TimeoutError(), second]
            with self.assertRaises(TimeoutError):
                bw.collect(root, 1, 2, 'bb')
            page = bw.collect(root, 1, 2, 'bb')
            self.assertEqual(page['rows'], first+second)
            self.assertEqual(page, bw.collect(root, 1, 2, 'bb'))
            self.assertEqual(q.call_count, 3)
            q.side_effect = [first, second]
            with self.assertRaisesRegex(ValueError, 'chain changed'):
                bw.collect(root, 1, 2, 'cc')
            self.assertEqual(q.call_args_list[-2].args, (1, 2))

    def test_supply_and_atomic_result(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            day = '1970-01-01'
            d = bw.date.fromisoformat(day)
            bw.put(root / (day + '.json.gz'), payment())
            qa = root / (day + '.qa.json')
            bw.put(qa, dict(anchor='aa', supply=[30, 30]))
            bw.archive(root, d, d)
            original = (root / 'summary.json').read_bytes()
            bw.archive(root, d, d)
            self.assertFalse(bw.read(root / 'diff.json')['addedOrChanged'])
            bw.put(qa, dict(anchor='aa', supply=[30, 31]))
            with self.assertRaisesRegex(ValueError, 'supply'):
                bw.archive(root, d, d)
            self.assertEqual(original, (root / 'summary.json').read_bytes())
