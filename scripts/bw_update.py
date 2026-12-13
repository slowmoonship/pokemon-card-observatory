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
from bw_private import attach
from bw_projection import candidate, ROOT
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


def run(old,root,catalogue,logs,receipts,repair,check):
    started=time.monotonic()
    require(not root.resolve().is_relative_to(ROOT),'private root')
    with (root/'update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        fill(root,old/'bw/daily-counter.json',logs,receipts,repair,check)
        reconcile(old,root,catalogue)
        flows(old,root)
        reviewed=read(ROOT/'web/binance-statistics.json')
        projection=candidate(reviewed,read(old/'bw/summary.json')['days'])
        require(projection==reviewed,'review required before updating public candidate')
        data=attach(old/'cards',old/'assets',old/'fx.json',root/'assets.json',root/'history.json')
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
    run(**vars(p.parse_args()))
