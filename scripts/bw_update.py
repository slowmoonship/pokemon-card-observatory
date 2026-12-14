"""One manual private refresh. No upload, schedule or production publication."""
import argparse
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


def snapshot(root, data):
    raw=json.dumps(data,sort_keys=True,separators=(',',':')).encode()
    name=hashlib.sha256(raw).hexdigest()+'.json'
    directory=root/'snapshots'
    directory.mkdir(exist_ok=True)
    target=directory/name
    if not target.exists():
        temp=target.with_suffix('.partial')
        temp.write_bytes(raw)
        temp.replace(target)
    require(target.read_bytes()==raw,'snapshot checksum failure')
    pointer=directory/'current.json'
    current=read(pointer) if pointer.exists() else {}
    if current.get('name')!=name:
        put(pointer,dict(name=name,previous=current.get('name')))
    return name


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
                from bw_rollforward import advance
                latest=read(directory/'complete.json')['days'][-1]
                target=directory/'rollforward.json'
                if not target.exists() or read(target)['ownership']['height']!=latest['lastBlock']:
                    advance(old,directory)
            return
        if mode=='stage':
            from bw_stage import stage
            return stage(old,root)
        fill(root,old/'bw/daily-counter.json',logs,receipts,repair,check)
        reconcile(old,root,catalogue)
        flows(old,root)
        data=attach(old/'cards',old/'assets',old/'fx.json',root/'assets.json',root/'history.json')
        if (root/'daily/rollforward.json').exists():
            update_assets(data,old,root/'daily')
        name=snapshot(root,data)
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
    p.add_argument('--mode',choices=('daily-refresh','historical-backfill','stage'),default='historical-backfill')
    p.add_argument('--budget',type=int,default=250)
    args=p.parse_args()
    try:
        run(**vars(args))
    except Exception as exc:
        import sys
        print(f'ALERT {args.mode} failed ({type(exc).__name__}). Check private checkpoints before retry.',file=sys.stderr)
        raise
