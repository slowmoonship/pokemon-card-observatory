import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
import bw_audit as audit
from bw_update import snapshot
from bw_archive import read, put


class Recovery(unittest.TestCase):
    def test_pending_cannot_change_snapshot_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            snap = root/'snapshots'/snapshot(root, {'history': {'total': {}}})
            manifest = dict(snapshot=snap.name, verified={}, history=[], daily=[], sources={})
            before = audit.replay(snap, manifest)
            data = ''.join(f'{v:064x}' for v in [int(audit.USDT,16),96,audit.UNIT,1,7])
            event = dict(transactionHash='candidate', blockHash='block', removed=False,
                         address=audit.PROXY, topics=[audit.CHECKOUT,'payer',audit.PACK], data='0x'+data)
            put(root/'logs-more.gz',[event,event])
            self.assertEqual(audit.pending(root,{}), dict(candidateIds=[7],
                             missingReceipts=['candidate'], anomalies=[], repeatedIds=1))
            self.assertEqual(before, audit.replay(snap, manifest))
            put(root/'candidate.gz',{})
            self.assertEqual(before, audit.replay(snap, manifest))
            self.assertEqual(audit.pending(root,{})['missingReceipts'],[])

    def test_entry_lock_and_usage(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = SCRIPTS/'bw_run.sh'
            def invoke(*args):
                return subprocess.run([entry,*args],env=dict(os.environ,EVIDENCE_ROOT=folder),
                                      capture_output=True,timeout=8)
            self.assertEqual(invoke('history-repair','--logs').returncode,2)
            for mode, directory in [('history-repair','round5'),('daily-update','round5/daily')]:
                root = Path(folder)/directory
                root.mkdir(parents=True,exist_ok=True)
                with (root/'update.lock').open('a') as lock:
                    fcntl.flock(lock,fcntl.LOCK_EX)
                    result = invoke(mode,'--budget','0')
                    self.assertEqual(result.returncode,3)
                    self.assertIn(b'ALERT',result.stderr)
                    self.assertIn(b'exit=3',result.stdout)

    def test_d8_interrupt_update(self):
        # Only the data adapters are synthetic. run(), flock, put and snapshot are real.
        worker = """
import bw_update as u, sys, time
root = u.Path(sys.argv[1])
checkpoint = root/'checkpoint.gz'
def fill(*args):
    data = u.read(checkpoint) if checkpoint.exists() else {}
    for key in ('1','2'):
        if key in data:
            continue
        data[key] = 1
        u.put(checkpoint,data)
        if key == '1':
            time.sleep(20)
u.fill = fill
u.reconcile = u.flows = lambda *a: None
u.attach = lambda *a: {'history':{'total':{'missing':0,'draws':sum(u.read(checkpoint).values())}}}
u.run(root,root,root,0,0,0,False,budget=0)
"""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = snapshot(root, {'previous':True})
            pointer = root/'snapshots/current.json'
            cmd = [sys.executable,'-B','-c',worker,folder]
            proc = subprocess.Popen(cmd,cwd=SCRIPTS)
            try:
                limit = time.monotonic()+8
                while not (root/'checkpoint.gz').exists() and time.monotonic()<limit:
                    time.sleep(.02)
                self.assertEqual(read(root/'checkpoint.gz'),{'1':1})
                with (root/'update.lock').open() as lock:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                proc.terminate()
                self.assertLess(proc.wait(timeout=3),0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3)
            self.assertEqual(read(pointer)['name'],old)
            for _ in range(2):
                subprocess.run(cmd,cwd=SCRIPTS,timeout=6,check=True,capture_output=True)
            self.assertEqual(read(root/'checkpoint.gz'),{'1':1,'2':1})
            self.assertEqual(read(pointer)['previous'],old)
            self.assertEqual(read(root/'snapshots'/old),{'previous':True})
            self.assertEqual(read(root/'snapshots'/read(pointer)['name'])['history']['total']['draws'],2)
