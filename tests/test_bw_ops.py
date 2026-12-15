import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import bw_operate as ops
import bw_public as public
from bw_archive import put, read
from bw_report import verified_snapshot


def extension():
    stats, player = public.baseline()
    prev = stats['days'][-1]
    day = '2026-12-14'
    d = dict(prev,date=day,firstBlock=prev['lastBlock']+1,lastBlock=prev['lastBlock']+10,
             openSupply=prev['closeSupply'],closeSupply=prev['closeSupply'],mint=0,burn=0,
             requests=0,dispatch=0)
    stats['days'].append(d)
    stats['counters'].append(dict(date=day,delta=d['draws']))
    history = stats['history']['operations']
    history.append(dict(history[-1],date=day))
    stats['ownership'].update(height=d['lastBlock'],time=day+'T23:59:59+00:00')
    for w in player['windows'].values():
        w['asOf']=day
    return stats,player


class Ops(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/'daily').mkdir()
        self.state = self.root/'state.json'
        self.now = 1797292800  # 2026-12-15 UTC
        self.checkpoint('2026-12-13')
        for name,value in [('OPS',self.root),('R',self.root),('worker',None),
                           ('projection',None),('push',None)]:
            mock = patch.object(ops,name,value) if value else patch.object(ops,name)
            self.addCleanup(mock.stop)
            mock.start()
        ops.projection.return_value = ('verified.json',public.bundle(*public.baseline()))
        ops.push.return_value = 'a'*40

    def checkpoint(self,day):
        put(self.root/'daily/complete.json',dict(days=[dict(date=day)]))

    def test_boot_restart_and_no_new_day(self):
        self.now -= 86400
        self.assertEqual(ops.execute('check','boot1',self.now),0)
        ops.worker.reset_mock()
        ops.push.reset_mock()
        self.assertEqual(ops.execute('check','boot1',self.now+600),20)
        self.assertEqual(ops.execute('check','boot2',self.now+1200),0)
        ops.worker.assert_not_called()
        ops.push.assert_not_called()
        self.assertEqual(read(self.state)['status'],'no-new-days')

    def test_backlog_one_budget(self):
        self.checkpoint('2026-12-10')
        ops.worker.side_effect=lambda cmd:self.checkpoint('2026-12-14')
        ops.projection.return_value=('new',public.bundle(*extension()))
        self.assertEqual(ops.execute('check','boot',self.now),0)
        self.assertEqual([x.args[0] for x in ops.worker.call_args_list],['daily-update','release-candidate'])

    def test_failure_limits(self):
        for reason,n in [('HTTP 529',3),('HTTP 429',3),('offline',3),('request budget exhausted',1)]:
            ops.worker.reset_mock()
            ops.worker.side_effect=RuntimeError(reason)
            for i in range(5):
                ops.execute('check',reason,self.now+86400*(i+1))
            self.assertEqual(ops.worker.call_count,n)
        ops.push.assert_not_called()

    def test_retry_after_survives_reboot(self):
        (self.root/'daily/retry-until').write_text(str(self.now+60))
        self.assertEqual(ops.execute('check','new',self.now),20)
        ops.worker.assert_not_called()

    def test_interrupted_and_stale_lock_state(self):
        put(self.state,dict(boot='b',status='running',attempts=1,done=False,retry=self.now+10))
        self.assertEqual(ops.execute('check','b',self.now),20)
        self.assertEqual(read(self.state)['status'],'interrupted')
        ops.worker.assert_not_called()

    def test_upload_recovery(self):
        ops.push.side_effect=[OSError(),'b'*40]
        self.assertEqual(ops.execute('publish-data','b',self.now),1)
        self.assertTrue((self.root/'pending.json').exists())
        self.assertNotIn('uploaded',read(self.state))
        self.assertEqual(ops.execute('publish-data','b',self.now),0)
        self.assertEqual(ops.projection.call_count,1)
        self.assertFalse((self.root/'pending.json').exists())

    def test_corruption_and_private_fields(self):
        (self.root/'snapshots').mkdir()
        (self.root/'snapshots/bad.json').write_text('{}')
        with self.assertRaises(ValueError):
            verified_snapshot(self.root,'bad.json')
        for k,v in [('wallet','secret'),('gasWei',None),('debitUSDT',1)]:
            s,p=extension()
            s['days'][-1][k]=v
            with self.assertRaises((ValueError,TypeError)):
                public.bundle(s,p)
        s,p=extension()
        p['windows']['all']['cards'][0]['source']='https://example.com'
        with self.assertRaises(ValueError):
            public.bundle(s,p)
        data=public.bundle(*public.baseline())
        data['player.json']+=b' '
        with self.assertRaises(ValueError):
            public.verify(data)

    def test_branch_roundtrip_conflict_and_recovery(self):
        remote=str(self.root/'remote.git')
        subprocess.run(['git','init','-q','--bare',remote],check=True)
        with patch.dict(os.environ, GIT_AUTHOR_NAME='test',GIT_AUTHOR_EMAIL='test@example.org',
                        GIT_COMMITTER_NAME='test',GIT_COMMITTER_EMAIL='test@example.org'):
            first=public.bundle(*public.baseline())
            a=ops_class_push(first,None,remote)
            self.assertEqual(a,ops_class_push(public.bundle(*public.baseline()),a,remote))
            second=public.bundle(*extension())
            with self.assertRaises(ValueError):
                ops_class_push(second,'c'*40,remote)
            b=ops_class_push(second,a,remote)
            self.assertNotEqual(a,b)
            self.assertEqual(public.verify(public.from_git(a,remote))[0]['through'],'2026-12-13')
            with self.assertRaises(ValueError):
                ops_class_push(first,b,remote)


ops_class_push=ops.push
