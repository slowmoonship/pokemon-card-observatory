import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter

SCRIPTS = Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
from bw_audit import evidence_counts
from bw_update import snapshot
from bw_archive import read


class Gate(unittest.TestCase):
    def test_partition(self):
        totals = Counter(draws=8, missing=1, delta=9)
        self.assertEqual(evidence_counts(dict(receipt=3, embedded=5), totals),
                         dict(receipt=3, embedded=5, auxiliary=0, pending=0, unexplained=1))
        with self.assertRaises(ValueError):
            evidence_counts(dict(receipt=3, embedded=4, pending=1), totals)

    def test_reconciliation_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = snapshot(root, {'old':True})
            with self.assertRaises(ValueError):
                snapshot(root, {}, lambda _:int('invalid'))
            self.assertEqual(read(root/'snapshots/current.json')['name'], old)

    def test_supervisor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'daily').mkdir()
            def invoke(code, sig=None, limit=5):
                wrapper = """import sys
from bw_supervise import supervise, Path
sys.exit(supervise("daily-update",Path(sys.argv[1]),[sys.executable,"-c",sys.argv[2]],float(sys.argv[3])))"""
                proc = subprocess.Popen([sys.executable,'-c',wrapper,tmp,code,str(limit)],
                                        cwd=SCRIPTS, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if sig:
                    for _ in range(300):
                        if (root/'ready').exists():
                            break
                        time.sleep(.01)
                    proc.send_signal(sig)
                    (root/'ready').unlink()
                out, err = proc.communicate(timeout=8)
                return proc.returncode, out.decode().strip()
            checkpoint = f"open('{root}/daily/complete.json','w').write('day')"
            slow = f"import time;open('{root}/ready','w').close();time.sleep(10)"
            for code, sig, limit, rc, state in [
                (checkpoint,None,5,0,'complete'), ('pass',None,5,0,'no-new-days'),
                ('raise ValueError()',None,5,1,'retryable'),
                ('import time;time.sleep(4)',None,.2,124,'timeout'),
                (slow,signal.SIGINT,5,130,'interrupted'),(slow,signal.SIGTERM,5,143,'terminated'),
                ('raise SystemExit(4)',None,5,4,'partial'), ('raise SystemExit(8)',None,5,8,'unknown')]:
                self.assertEqual(invoke(code,sig,limit),(rc,f'daily-update exit={rc} state={state}'))
            self.assertEqual(invoke(slow,signal.SIGKILL)[0],-9)
            self.assertTrue(list(root.glob('*.running')))
            self.assertEqual(invoke('pass')[0],0)
            self.assertIn('recovery-required', next(root.glob('*.log')).read_text())
            self.assertFalse(list(root.glob('*.running')))

    def test_paid_checkpoint_without_assets_is_partial(self):
        from unittest.mock import patch
        from bw_update import run
        from bw_archive import put
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = dict(lastBlock=13, closeSupply=22)
            def capture(old, daily):
                put(daily/'complete.json', dict(days=[day]))
            with patch('bw_daily.refresh', capture), patch('bw_rollforward.advance', side_effect=TimeoutError):
                with self.assertRaises(SystemExit) as result:
                    run(root,root,root,0,0,0,False,mode='daily-refresh',budget=0)
            self.assertEqual(result.exception.code, 4)
            self.assertEqual(read(root/'daily/complete.json')['days'], [day])
            self.assertFalse((root/'snapshots/current.json').exists())

    def test_empty_book_has_no_probability(self):
        from binance_analysis import book_risk
        self.assertIsNone(book_risk([], 0))
