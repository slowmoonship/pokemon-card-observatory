#!/usr/bin/env python3
"""Query nextCheckoutIdPerPack(packId) at a fixed BSC block for all packs in registry."""
import argparse, json, sqlite3, time
from pathlib import Path
import requests
RPC='https://bsc-mainnet.nodereal.io/v1/64a9df0874fb4a93b9d0a3849de012d3'
PROXY='0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f'
SEL='0x06c9b819'
def rpc(method, params):
    for i in range(5):
        try:
            r=requests.post(RPC,json={'jsonrpc':'2.0','id':1,'method':method,'params':params},timeout=30).json()
            if 'result' in r: return r['result']
            last=str(r.get('error'))[:120]
        except Exception as e: last=type(e).__name__
        time.sleep(1+i)
    raise RuntimeError(last)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--root',default='/home/alex/slowmoonship/TCGCard/multi-pack-evidence'); args=ap.parse_args()
    root=Path(args.root)
    db=sqlite3.connect(root/'db/checkout.sqlite',timeout=120)
    db.execute('CREATE TABLE IF NOT EXISTS pack_counters(pack_id TEXT PRIMARY KEY, next_checkout_id INTEGER, block INTEGER, block_hash TEXT, queried_at TEXT)')
    curated=json.loads((root/'raw/pack-registry-curated.json').read_text())['packs']
    fair=json.loads((root/'raw/fair/packs.json').read_text())['packs']
    ids=sorted(set([p['pack_id'].lower() for p in curated]+[p['onChainPackId'].lower() for p in fair]+[r[0] for r in db.execute('SELECT DISTINCT pack_id FROM checkout_raw')]))
    head_hex=rpc('eth_blockNumber',[]); head=int(head_hex,16)
    blk=rpc('eth_getBlockByNumber',[hex(head),False]); bh=blk['hash']
    out=[]
    for pid in ids:
        try:
            raw=rpc('eth_call',[{'to':PROXY,'data':SEL+pid[2:]},hex(head)])
            n=int(raw,16) if raw and raw!='0x' else None
        except Exception as e:
            n=None
        db.execute('INSERT OR REPLACE INTO pack_counters VALUES (?,?,?,?,?)',(pid,n,head,bh,time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())))
        out.append((pid,n))
    db.commit(); db.close()
    print('block',head,'packs',len(out)); print(out[:10])
if __name__=='__main__': main()
