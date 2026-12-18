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
            self.state.unlink(missing_ok=True)
            ops.worker.reset_mock()
            ops.worker.side_effect=RuntimeError(reason)
            for i in range(5):
                ops.execute('check',reason,self.now+86400*(i+1))
            self.assertEqual(ops.worker.call_count,n)
        ops.push.assert_not_called()

    def test_retry_cooldown_uses_injected_now(self):
        # Verify retry cooldown & failure timestamps use injected `now` rather than real wall clock,
        # across both historical (2020) and far-future (2035) simulated timestamps.
        for label, simulated_now, reason, expected_wait in [
            ('past-http', 1577836800, 'HTTP 529', 3600),     # 2020-01-01 UTC
            ('future-http', 2051222400, 'HTTP 429', 3600),   # 2035-01-01 UTC
            ('past-other', 1577836800, 'offline', 600),      # 2020-01-01 UTC
            ('future-other', 2051222400, 'offline', 600),    # 2035-01-01 UTC
        ]:
            self.state.unlink(missing_ok=True)
            ops.worker.reset_mock()
            ops.worker.side_effect = RuntimeError(reason)
            self.checkpoint('2019-12-30' if 'past' in label else '2034-12-30')
            self.assertEqual(ops.execute('check', label, simulated_now), 1)
            st = read(self.state)
            self.assertEqual(st['retry'], simulated_now + expected_wait)
            self.assertEqual(st['lastFailure']['at'], simulated_now)
            # Before cooldown expires -> skipped
            self.assertEqual(ops.execute('check', label, simulated_now + expected_wait - 1), 20)
            self.assertEqual(ops.worker.call_count, 1)
            # At/after cooldown expiry -> retried
            self.assertEqual(ops.execute('check', label, simulated_now + expected_wait), 1)
            self.assertEqual(ops.worker.call_count, 2)

    def test_retry_after_survives_reboot(self):
        (self.root/'daily/retry-until').write_text(str(self.now+60))
        self.assertEqual(ops.execute('check','new',self.now),20)
        ops.worker.assert_not_called()

    def test_old_upload_does_not_clear_new_day_failure(self):
        ops.worker.side_effect=RuntimeError('HTTP 529')
        self.assertEqual(ops.execute('check','b',self.now),1)
        before=read(self.state)
        self.assertEqual(ops.execute('publish-data','b',self.now),0)
        after=read(self.state)
        self.assertEqual(after['uploadedThrough'],'2026-12-13')
        for k in ('reason','failedDay','retry','status'):
            self.assertEqual(before[k],after[k])

    def test_code_boundary_and_cache(self):
        import bw_rollforward as roll
        daily=self.root/'daily'
        (self.root/'assets').mkdir()
        put(self.root/'assets/balance.json',dict(owner='stock'))
        put(daily/'complete.json',dict(days=[dict(lastBlock=99)],anchor='block'))
        put(daily/'owners.json',dict(number='0x63',hash='block',
            owners={'1':'stock','2':'coded','3':'empty'}))
        with patch.object(roll.chain,'rpc',side_effect=[dict(hash='block'),'0xaa','0x',
                                                       dict(hash='wrong')]):
            with self.assertRaises(ValueError):
                roll.classify(self.root,daily)
        self.assertFalse((daily/'roles.json').exists())
        with patch.object(roll.chain,'rpc',side_effect=[dict(hash='block'),'0xaa','0x',
                                                       dict(hash='block')]) as rpc:
            roll.classify(self.root,daily)
            roll.classify(self.root,daily)
            self.assertEqual(rpc.call_count,4)
        self.assertEqual(read(daily/'roles.json'),dict(height=99,unknownTop10=2,codedTop10=1))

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
