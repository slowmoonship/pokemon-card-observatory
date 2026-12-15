"""One bounded foreground operation. Only check uses boot deduplication."""
import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from bw_archive import read, put
from bw_public import ROOT, REF, bundle, check, from_git, verify

REMOTE = 'git@github.com:slowmoonship/pokemon-card-observatory.git'
E = Path(os.environ.get('EVIDENCE_ROOT', ROOT.parent/'binance-v1-evidence')).resolve()
DB = Path(os.environ.get('CATALOGUE_DB', ROOT.parents[1]/
    'pokemon-card-observatory/data/processed/renaiss-r3/catalogue.sqlite'))
R = E/'round5'
OPS = E/'ops'
SKIP = 20


def push(data, expected, remote=REMOTE):
    manifest, (stats, _) = verify(data)
    with tempfile.TemporaryDirectory() as tmp:
        def git(*args, raw=None):
            return subprocess.check_output(['git', *args], cwd=tmp, input=raw,
                env=dict(os.environ, GIT_TERMINAL_PROMPT='0'), timeout=60).decode().strip()
        git('init','-q')
        def fetch():
            git('fetch','-q','--no-tags','--depth=1',remote,REF)
            sha = git('rev-parse','FETCH_HEAD')
            return sha, verify(from_git(sha,tmp))
        parents = []
        if git('ls-remote','--heads',remote,REF):
            head, (old, (prev, _)) = fetch()
            if old['version']==manifest['version']:
                return head
            check(head==expected and old['through']<manifest['through'] and
                  stats['days'][:len(prev['days'])]==prev['days'], 'remote conflict')
            parents = ['-p',head]
        else:
            check(not expected, 'remote branch disappeared')
        for name, raw in data.items():
            obj = git('hash-object','-w','--stdin',raw=raw)
            git('update-index','--add','--cacheinfo','100644,'+obj+','+name)
        sha = git('commit-tree',git('write-tree'),*parents,'-m','Public Binance '+manifest['through'])
        git('push',remote,sha+':'+REF)
        head, (actual, _) = fetch()
        check(head==sha and actual==manifest, 'remote verification failed')
        return sha


def cutoff():
    return read(R/'daily/complete.json')['days'][-1]['date']


def worker(command):
    log_path = R/f'automation-{command}.log'
    offset = log_path.stat().st_size if log_path.exists() else 0
    rc = subprocess.call([ROOT/'scripts/bw_run.sh',command,'--budget','250'],
                         env=dict(os.environ,BW_TIMEOUT_SECONDS='900'))
    if rc:
        with log_path.open('rb') as stream:
            stream.seek(offset)
            log = stream.read().decode(errors='replace')
        reason = next((s for s in ('HTTP 429','HTTP 529','request budget exhausted',
                       'checksum failure','timeout') if s in log), 'exit '+str(rc))
        raise RuntimeError(command+' '+reason)


def projection():
    from bw_player import project
    from bw_report import verified_snapshot
    from bw_stage import generate
    worker('audit')
    name, snap = verified_snapshot(R)
    day = read(R/'daily/complete.json')['days'][-1]
    check(all(w['ownerBlock']==day['lastBlock'] for w in snap['windows'].values()),
          'custody boundary mismatch')
    stats = generate(E/'round3',R)
    check(stats==read(R/'candidate.json'), 'projection differs from audited candidate')
    data = bundle(stats, project(E,DB))
    m, _ = verify(data)
    check(m['through']==cutoff() and name==read(R/'snapshots/current.json')['name'],
          'snapshot moved')
    return name, data


def execute(command, boot, now):
    state = OPS/'state.json'
    pending = OPS/'pending.json'
    s = read(state) if state.exists() else {}
    target = str(datetime.fromtimestamp(now,timezone.utc).date()-timedelta(days=1))
    if command in ('status','dry-run'):
        print(json.dumps(dict(state=s, checkpoint=cutoff(), target=target,
                              pending=pending.exists(), budget=250),indent=2))
        return 0
    if command=='audit':
        print(verify(projection()[1])[0])
        return 0
    def save(**fields):
        s.update(fields)
        put(state,s)
    def upload():
        job = read(pending)
        data = {k:v.encode() for k,v in job['files'].items()}
        m,_ = verify(data)
        check(m['version']==s.get('version'), 'pending digest mismatch')
        sha = push(data,job['parent'])
        save(uploaded=m['version'],remote=sha,uploadedThrough=m['through'])
        pending.unlink()
    if s.get('boot')!=boot:
        save(boot=boot,attempts=0,done=False)
    if s.get('status')=='running':
        # We hold the exclusive lock, so the previous owner was interrupted.
        save(status='interrupted',reason='unfinished operation')
    save(checked=now)
    cooldown = R/'daily/retry-until'
    until = float(cooldown.read_text()) if cooldown.exists() else 0
    if command=='check' and (s['done'] or s['attempts']>=3 or now<s.get('retry',0)):
        print('skip',s.get('status'),s.get('reason'))
        return SKIP
    if command!='publish-data' and now<until:
        save(retry=until,status='cooldown')
        print('Retry-After',until)
        return SKIP
    previous = s.copy()
    attempts = s['attempts']+1 if command=='check' else s['attempts']
    save(attempts=attempts,status='running',reason=None,done=False,retry=now+600)
    try:
        retry_upload = pending.exists()
        changed = retry_upload
        if retry_upload:
            upload()
        # A single metered process covers all missing days and custody recovery.
        if command!='publish-data' and (cutoff()<target or cutoff()!=s.get('through')):
            worker('daily-update')
            worker('release-candidate')
        if ((command=='publish-data' and not retry_upload) or s.get('through')!=cutoff()
                or not s.get('version') or s.get('uploaded')!=s.get('version')):
            changed = True
            name,data = projection()
            m,_ = verify(data)
            save(snapshot=name,through=m['through'],version=m['version'],success=time.time())
            put(pending,dict(parent=s.get('remote'),files={k:v.decode() for k,v in data.items()}))
        if pending.exists():
            upload()
        check(s['uploaded']==s['version'], 'unpublished snapshot')
        outcome = 'no-new-days' if not changed else 'verified'
        if command=='publish-data' and s['through']<target and previous.get('status')=='failed':
            # Rechecking yesterday's upload cannot clear today's collection failure.
            save(**{k:previous.get(k) for k in ('status','reason','retry','failedDay')})
        else:
            save(done=s['through']>=target,status=outcome,retry=0,failedDay=None)
        print(outcome,s['through'],s['remote'])
        return 0
    except Exception as exc:
        reason = str(exc) if isinstance(exc,(ValueError,RuntimeError)) else type(exc).__name__
        permanent = isinstance(exc,ValueError) or 'checksum' in reason or 'budget' in reason
        wait = 3600 if 'HTTP' in reason else 600
        save(status='upload-failed' if pending.exists() else 'failed',reason=reason,
             lastFailure=dict(at=time.time(),reason=reason),
             failedDay=str(datetime.fromisoformat(cutoff()).date()+timedelta(days=1))
             if cutoff()<target else cutoff(),retry=max(time.time()+wait, float(cooldown.read_text()) if cooldown.exists() else 0),
             attempts=3 if permanent else s['attempts'])
        print(s['status'],reason)
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['status','check','run','dry-run','audit','publish-data'])
    command = parser.parse_args().command
    check(not E.is_relative_to(ROOT),'private root required')
    OPS.mkdir(exist_ok=True,parents=True)
    with (OPS/'lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print('locked')
            return 3
        return execute(command,Path('/proc/sys/kernel/random/boot_id').read_text().strip(),time.time())


if __name__=='__main__':
    raise SystemExit(main())
