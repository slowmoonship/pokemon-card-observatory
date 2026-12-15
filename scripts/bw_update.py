"""One manual private refresh. No upload, schedule or production publication."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import resource
import time

from bw_archive import put, read, require
from bw_backfill import main as fill
from bw_flows import main as flows
from bw_private import attach, update_assets
from bw_projection import ROOT
from bw_reconcile import reconcile


def audit_candidate(old, root, name=None):
    from bw_audit import inventory, pending, replay
    from bw_report import report
    require((root/'candidate.json').stat().st_size, 'missing candidate')
    result = report(ROOT/'web/binance-statistics.json', root, name)
    print(json.dumps(result))
    snap = root/'snapshots'/result['snapshot']['name']
    manifest = snap.with_suffix('.json.manifest.gz')
    if not manifest.exists():
        put(manifest, inventory(root, old, snap.name))
    data = read(manifest)
    print(json.dumps(replay(snap, data)))
    queue = pending(root, data['verified'])
    put(root/'pending-audit.json', queue)
    print({k:len(v) if isinstance(v,list) else v for k,v in queue.items()})


def snapshot(root, data, validate=None):
    raw=json.dumps(data,sort_keys=True,separators=(',',':')).encode()
    name=hashlib.sha256(raw).hexdigest()+'.json'
    directory=root/'snapshots'
    directory.mkdir(exist_ok=True)
    target=directory/name
    if not target.exists():
        temp=target.with_suffix('.partial')
        with temp.open('wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(target)
    require(target.read_bytes()==raw,'snapshot checksum failure')
    if validate:
        validate(name)
    pointer=directory/'current.json'
    current=read(pointer) if pointer.exists() else {}
    if current.get('name')!=name:
        put(pointer,dict(name=name,previous=current.get('name')))
    return name


@contextmanager
def daily_reader(root):
    directory = root/'daily'
    directory.mkdir(exist_ok=True)
    with (directory/'update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        yield


def run(old,root,catalogue,logs,receipts,repair,check,mode="historical-backfill",budget=250):
    started=time.monotonic()
    require(not root.resolve().is_relative_to(ROOT),'private root')
    from bw_meter import meter
    directory=root/'daily' if mode=='daily-refresh' else root
    directory.mkdir(exist_ok=True,parents=True)
    with (directory/'update.lock').open('a') as lock, meter(directory,budget):
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        if mode=='daily-refresh':
            from bw_daily import refresh
            refresh(old,directory)
            if (directory/'complete.json').exists():
                from bw_rollforward import advance, classify
                latest=read(directory/'complete.json')['days'][-1]
                target=directory/'rollforward.json'
                if not target.exists() or read(target)['ownership']['height']!=latest['lastBlock']:
                    try:
                        advance(old,directory)
                    except Exception as exc:
                        print('ALERT asset checkpoint incomplete', type(exc).__name__)
                        raise SystemExit(4) from exc
                assets = read(target)['ownership']
                if assets['height'] != latest['lastBlock'] or assets['supply'] != latest['closeSupply']:
                    raise SystemExit(4)
                classify(old,directory)
            return
        if mode=='audit':
            with daily_reader(root):
                return audit_candidate(old,root)
        if mode=='stage':
            from bw_stage import stage
            with daily_reader(root):
                return stage(old,root)
        fill(root,old/'bw/daily-counter.json',logs,receipts,repair,check)
        reconcile(old,root,catalogue)
        flows(old,root)
        data=attach(old/'cards',old/'assets',old/'fx.json',root/'assets.json',root/'history.json')
        with daily_reader(root):
            daily = root/'daily'
            if (daily/'complete.json').exists():
                last = read(daily/'complete.json')['days'][-1]
                assets = read(daily/'rollforward.json')['ownership']
                require(assets['height'] == last['lastBlock'] and
                        assets['supply'] == last['closeSupply'], 'daily assets incomplete')
                update_assets(data,old,daily)
            validate = None
            if mode == 'release-candidate':
                from bw_stage import stage
                stage(old,root)
                def validate(name):
                    audit_candidate(old,root,name)
            name=snapshot(root,data,validate)
        usage=resource.getrusage(resource.RUSAGE_SELF)
        print(json.dumps(dict(snapshot=name,seconds=time.monotonic()-started,
                              user=usage.ru_utime,system=usage.ru_stime,peakKiB=usage.ru_maxrss,
                              gaps=data['history']['total']['missing'])))


if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('old','root','catalogue'):
        p.add_argument(k,type=Path)
    for k in ('logs','receipts','repair'):
        p.add_argument('--'+k,type=int,default=0)
    p.add_argument('--check',action='store_true')
    p.add_argument('--mode',choices=('daily-refresh','historical-backfill','stage','audit','release-candidate'),default='historical-backfill')
    p.add_argument('--budget',type=int,default=250)
    args=p.parse_args()
    try:
        run(**vars(args))
    except BlockingIOError:
        import sys
        print(f'ALERT {args.mode} lock conflict: another update holds the lock. '
              'Do not retry concurrently.',file=sys.stderr)
        sys.exit(3)
    except Exception as exc:
        import sys
        print(f'ALERT {args.mode} failed ({type(exc).__name__}). Check private checkpoints before retry.',file=sys.stderr)
        from requests.exceptions import Timeout
        if isinstance(exc, (Timeout, TimeoutError)):
            sys.exit(124)
        raise
