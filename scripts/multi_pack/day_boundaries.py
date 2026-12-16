#!/usr/bin/env python3
"""Resolve UTC midnight BSC block boundaries and cache block timestamps."""
import argparse, json, sqlite3, time, random
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import requests

RPCS = ['https://bsc-dataseed.bnbchain.org', 'https://bsc-mainnet.nodereal.io/v1/64a9df0874fb4a93b9d0a3849de012d3', 'https://bsc.api.pocket.network']
import threading
_rr = 0
_lock = threading.Lock()
START = 109761507
_rpc_requests = [0]

def ts_of(block):
    payload = {"jsonrpc":"2.0","id":1,"method":"eth_getBlockByNumber","params":[hex(block), False]}
    last=None
    for i in range(6):
        url = RPCS[i % len(RPCS)]
        try:
            _rpc_requests[0] += 1
            r = requests.post(url, json=payload, timeout=6); j=r.json()
            if 'result' in j and j['result']:
                return int(j['result']['timestamp'],16)
            last=str(j.get('error'))[:100]
        except Exception as e: last=type(e).__name__
        time.sleep(0.1 * i)
    raise RuntimeError(f'block {block}: {last}')

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root', default='/home/alex/slowmoonship/TCGCard/multi-pack-evidence')
    ap.add_argument('--start-day', default='2026-07-13')
    ap.add_argument('--end-day', default=None)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--metrics-out', default='')
    args=ap.parse_args()
    _t0 = time.time()
    root=Path(args.root)
    db=sqlite3.connect(root/'db/checkout.sqlite', timeout=120)
    db.execute('CREATE TABLE IF NOT EXISTS day_boundaries(day TEXT PRIMARY KEY, first_block INTEGER, first_ts INTEGER, prev_block INTEGER, prev_ts INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS block_time_cache(block INTEGER PRIMARY KEY, ts INTEGER)')
    cache=dict(db.execute('SELECT block, ts FROM block_time_cache'))
    def get_ts(b):
        if b in cache: return cache[b]
        t=ts_of(b); cache[b]=t; return t
    payload={"jsonrpc":"2.0","id":1,"method":"eth_getBlockByNumber","params":["latest", False]}
    _rpc_requests[0] += 1
    head=int(requests.post(RPCS[0],json=payload,timeout=10).json()['result']['number'],16)
    head_ts=ts_of(head); anchor_ts=1783951984; anchor_block=START; rate=(head-anchor_block)/(head_ts-anchor_ts)
    d=date.fromisoformat(args.start_day); end=date.fromisoformat(args.end_day) if args.end_day else datetime.now(timezone.utc).date()
    days=[]; days.append(d)
    while d<end:
        d+=timedelta(days=1); days.append(d)
    existing={r[0]:r for r in db.execute('SELECT day,first_block,first_ts,prev_block,prev_ts FROM day_boundaries')}
    todo=[d for d in days if d.isoformat() not in existing]
    def work(d):
        midnight=int(datetime(d.year,d.month,d.day,tzinfo=timezone.utc).timestamp())
        guess=int(anchor_block + (midnight-anchor_ts)*rate)
        lo=max(START, guess-60000); hi=min(head, guess+60000)
        # widen if guess missed
        while get_ts(lo)>=midnight: lo=max(START, lo-100000)
        while get_ts(hi)<midnight: hi=min(head, hi+100000)
        while lo<hi:
            mid=(lo+hi)//2
            if get_ts(mid)<midnight: lo=mid+1
            else: hi=mid
        fb=lo
        return d.isoformat(), fb, get_ts(fb), fb-1, get_ts(fb-1)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs=[ex.submit(work,d) for d in todo]
        for i,f in enumerate(as_completed(futs)):
            try:
                row=f.result(); db.execute('INSERT OR REPLACE INTO day_boundaries VALUES (?,?,?,?,?)', row)
                db.execute('INSERT OR REPLACE INTO block_time_cache VALUES (?,?)', (row[1], row[2]))
                db.execute('INSERT OR REPLACE INTO block_time_cache VALUES (?,?)', (row[3], row[4]))
                db.commit()
                print(f'[day] {row[0]} first_block={row[1]} ts={datetime.fromtimestamp(row[2],timezone.utc).isoformat()}', flush=True)
            except Exception as e:
                print('[day][error]',e, flush=True)
    # save cache
    db.executemany('INSERT OR REPLACE INTO block_time_cache VALUES (?,?)', list(cache.items()))
    db.commit(); db.close()
    if args.metrics_out:
        from pathlib import Path as _P
        _P(args.metrics_out).write_text(json.dumps({'elapsed_seconds': round(time.time()-_t0, 3), 'requests': _rpc_requests[0], 'new_days': [d.isoformat() for d in todo]}, indent=1))

if __name__=='__main__': main()
