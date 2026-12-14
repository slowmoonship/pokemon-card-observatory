"""Manual private backfill between frozen per-pack UTC counter observations."""
import argparse
if __package__:
    from .bw_meter import post
else:
    from bw_meter import post
import os
import time
from collections import Counter
from pathlib import Path

if __package__:
    from . import bw_archive as bw
else:
    import bw_archive as bw


def classify(status, message):
    text=message.lower()
    if status in (401,403) or "token" in text:
        return "access"
    if status==429 or "rate limit" in text or "quota" in text:
        return "quota"
    if status==529:
        return "overload"
    if "block range" in text:
        return "span"
    if "header not found" in text or "historical" in text:
        return "history"
    return "transport" if status>=500 else "rpc"


def batches(root, url, calls, size, budget, interval):
    import requests
    with requests.Session() as session:
        for offset in range(0, min(budget, len(calls)), size):
            group = calls[offset:min(offset+size, budget)]
            time.sleep(interval)
            payload = [dict(jsonrpc='2.0', id=i, method=m, params=p)
                       for i, (_, m, p) in enumerate(group)]
            try:
                response = post(url, session=session, json=payload, timeout=60)
            except requests.RequestException:
                bw.put(root/('error-'+group[0][1]+'.json'),
                       dict(source=url,category='transport',observed=time.time(),
                            queue=[item[0] for item in group]))
                raise
            print(url, offset, len(group), response.status_code, len(response.content),
                  response.headers.get('Retry-After'), flush=True)
            if not response.ok:
                bw.put(root/('error-'+group[0][1]+'.json'),
                       dict(source=url,category=classify(response.status_code,response.text),
                            status=response.status_code,retryAfter=response.headers.get('Retry-After'),
                            observed=time.time(),queue=[item[0] for item in group]))
                response.raise_for_status()
            replies = response.json()
            if len(group)==1 and isinstance(replies,dict):
                replies=[replies]
            bw.require(isinstance(replies, list) and sorted(x['id'] for x in replies)
                       == list(range(len(group))), 'batch incomplete')
            for reply in replies:
                path, method, args = group[reply['id']]
                result = reply.get('result')
                if result is None:
                    msg=str(reply.get('error'))[:200]
                    bw.put(root/('error-'+method+'.json'),dict(source=url,category=classify(200,msg),
                          observed=time.time(),queue=[path],message=msg))
                    raise RuntimeError(msg)
                if method == 'eth_getLogs':
                    q = args[0]
                    bw.require(isinstance(result,list) and all(
                        int(q['fromBlock'],16) <= int(l['blockNumber'],16) <= int(q['toBlock'],16)
                        and bw.decode(l) and not l['removed'] for l in result), 'log range')
                else:
                    bw.require(result['transactionHash'] == args[0], 'wrong receipt')
                bw.put(root/path, result)


def index(root, edges):
    # Prioritize dense days, reserving every fifth request for the oldest gaps.
    pairs = list(zip(edges,edges[1:]))
    pairs.sort(key=lambda pair: pair[0]['before'])
    dense = max(pairs, key=lambda pair: pair[1]['next']-pair[0]['next'])
    fast = list(shards(root,*dense))
    rest = [item for pair in pairs if pair != dense for item in shards(root,*pair)]
    while fast and rest:
        yield from fast[:4]
        del fast[:4]
        yield rest.pop(0)
    yield from fast
    yield from rest


def shards(root,a,z):
    start=a['block']+1
    while (root/f'{start}.gz').exists():
        last=bw.read(root/f'{start}.gz')[-1]['header']['number']
        bw.require(start<=last<=z['block'],'bad stream boundary')
        start=last+1
    # Keep the original 500-block grid for already indexed shards.
    start=a['block']+1+((start-a['block']-1)//500)*500
    for start in range(start,z['block']+1,500):
        name = f'logs-{start}.gz'
        if not (root/name).exists():
            yield name,'eth_getLogs',[dict(address=bw.PROXY, topics=[bw.CHECKOUT,None,bw.PACK],
                fromBlock=hex(start),toBlock=hex(min(start+499,z['block'])))]


def receipt_row(receipt, log):
    tx = receipt['transactionHash']
    bw.require(log['transactionHash']==tx and receipt['blockHash']==log['blockHash']
               and receipt['blockNumber']==log['blockNumber'] and not log['removed'], 'fork')
    bw.require(all(l['transactionHash']==tx and l['blockHash']==log['blockHash']
                   and not l['removed'] for l in receipt['logs']), 'receipt lineage')
    bw.require(any(l['logIndex']==log['logIndex'] and bw.decode(l)==bw.decode(log)
                   for l in receipt['logs']), 'checkout missing')
    return dict(header=dict(number=int(log['blockNumber'],16),hash=log['blockHash'],
                            timestamp=int(log['blockTimestamp'],16)),
                logs=receipt['logs'],transactions=[dict(receipt,hash=tx,status=int(receipt['status'],16))])


def inputs(root):
    rows = {}
    for path in root.glob('1*.gz'):
        for row in bw.read(path):
            for tx in row.get('transactions',[]):
                key=tx['hash']
                logs=[l for l in row['logs'] if l['transactionHash']==key]
                bw.require(key not in rows and any(map(bw.decode,logs)), 'duplicate or unrelated tx')
                rows[key]=dict(header=row['header'],transactions=[tx],logs=logs)
    pending={}
    for path in sorted(root.glob('logs-*.gz')):
        for log in bw.read(path):
            if int(log['blockNumber'],16)<135555089:
                continue
            key=log['transactionHash']
            if key in rows:
                row=rows[key]
                bw.require(row['header']['hash']==log['blockHash'] and any(
                    bw.decode(l)==bw.decode(log) for l in row['logs']), 'index conflict')
            elif (root/(key+'.gz')).exists():
                rows[key]=receipt_row(bw.read(root/(key+'.gz')),log)
            else:
                pending[key]=(key+'.gz','eth_getTransactionReceipt',[key])
    return rows,list(pending.values())


def audit(rows, edges):
    txs,draws=set(),{}
    output=[]
    for a,z in zip(edges,edges[1:]):
        day=a['before']
        total=Counter()
        ids=[]
        for key,row in rows.items():
            h=row['header']
            n=h['number']
            if not a['block']<n<=z['block']:
                continue
            stats,payments=bw.summarize(day,dict(lo=n,hi=n,rows=[row]),txs,draws)
            bw.require(len(payments)==1 and payments[0][0]==key,'unmatched payment')
            ids.extend(payments[0][2])
            for k in ('transactions','checkouts','draws','usdtWei','gasWei','batchTransactions'):
                total[k]+=int(stats[k])
        expected=set(range(a['next'],z['next']))
        bw.require(set(ids)<=expected,'counter mismatch')
        missing=sorted(expected-set(ids))
        ranges=[]
        for i in missing:
            if not ranges or i>ranges[-1][1]+1:
                ranges.append([i,i])
            else:
                ranges[-1][1]=i
        output.append(dict(date=day,delta=len(expected),missing=len(missing),gaps=ranges,**total))
    bw.require(len(rows)==len(txs),'outside archive')
    return output,draws



def repairs(root, rows, edges):
    """Re-query only bounded internal gaps, including false empty RPC successes."""
    known={}
    for row in rows.values():
        for log in row['logs']:
            if event:=bw.decode(log):
                for n in event[2]:
                    known[n]=row['header']['number']
    for path in root.glob('logs-*.gz'):
        for log in bw.read(path):
            for n in bw.decode(log)[2]:
                height=int(log['blockNumber'],16)
                bw.require(known.setdefault(n,height)==height,'conflicting indexed height')
    for a,z in zip(edges,edges[1:]):
        before=a['next']-1
        lo=a['block']+1
        for n in range(a['next'],z['next']+1):
            if n==z['next']:
                hi=z['block']
            elif n in known:
                hi=known[n]
            else:
                continue
            if n>before+1 and 0<=hi-lo<2500:
                for start in range(lo,hi+1,125):
                    end=min(start+124,hi)
                    name=f'logs-gap-{start}-{end}.gz'
                    if not (root/name).exists():
                        yield name,'eth_getLogs',[dict(address=bw.PROXY,
                              topics=[bw.CHECKOUT,None,bw.PACK],
                              fromBlock=hex(start),toBlock=hex(end))]
            before,lo=n,hi


def pin(root, edges):
    """Bind historical partitions to finalized UTC boundaries before resuming."""
    import requests
    heights=[x['block'] for x in edges]
    payload=[dict(jsonrpc='2.0',id=n,method='eth_getBlockByNumber',params=[hex(n),False])
             for n in heights]
    payload.append(dict(jsonrpc='2.0',id=0,method='eth_blockNumber',params=[]))
    response=post(bw.RPC,json=payload,timeout=40)
    response.raise_for_status()
    blocks={x['id']:x['result'] for x in response.json()}
    bw.require(int(blocks[0],16)>=max(heights)+bw.DEPTH,'unconfirmed')
    for e in edges:
        block=blocks[e['block']]
        bw.require(int(block['number'],16)==e['block'] and
                   0<bw.timestamp(e['before'])-int(block['timestamp'],16)<60,'edge')
    hashes={str(n):blocks[n]['hash'] for n in heights}
    path=root/'anchors.json'
    bw.require(not path.exists() or bw.read(path)==hashes,'chain changed; rebuild isolated cache')
    bw.put(path,hashes)



def diagnostics(root, edges, days):
    """Report only demonstrable omissions. Unknown IDs stay open even after retries."""
    logs={}
    for path in root.glob('logs-*.gz'):
        records=bw.read(path)
        if not path.stem.split('-')[1].isdigit():
            continue
        logs[int(path.stem.split('-')[1])]={l['transactionHash'] for l in records}
    recovered={}
    for path in root.glob('logs-*-*.gz'):
        for log in bw.read(path):
            height=int(log['blockNumber'],16)
            for a,z in zip(edges,edges[1:]):
                if a['block']<height<=z['block']:
                    first=a['block']+1
                    start=first+(height-first)//500*500
                    if start in logs and log['transactionHash'] not in logs[start]:
                        recovered[start]=not logs[start]
                    break
    for a,z,d in zip(edges,edges[1:],days):
        def inside(n):
            return a['block']<n<=z['block']
        d['unqueried']=len(list(shards(root,a,z)))
        d['emptyShards']=sum(inside(n) and not ids for n,ids in logs.items())
        d['incompleteShards']=sum(inside(n) for n in recovered)
        d['falseEmpty']=sum(inside(n) and empty for n,empty in recovered.items())
        d['repairQueue']=0
    return days

def main(root, counters, logs, receipts, repair=0, check=False):
    bw.require(not root.resolve().is_relative_to(Path(__file__).resolve().parents[1]),'private root')
    bw.require(min(logs,receipts,repair)>=0,'invalid budget')
    edges=bw.read(counters)[1:10]
    bw.require(edges[0]['next']==6 and edges[-1]['next']==48828,'wrong boundaries')
    root.mkdir(exist_ok=True,parents=True)
    before=bw.read(root/'coverage.json') if (root/'coverage.json').exists() else {}
    started=time.monotonic()
    if logs or check or repair or receipts:
        pin(root,edges)
    if logs:
        error=root/'error-eth_getLogs.json'
        queue=list(index(root,edges))
        previous=bw.read(error) if error.exists() else {}
        failed=set(previous.get('queue',[]))
        size=2 if previous.get('category')=='transport' and any(x[0] in failed for x in queue) else 5
        batches(root,bw.ARCHIVE,queue,size,logs,6)
    rows,pending=inputs(root)
    if repair:
        batches(root,bw.ARCHIVE,list(repairs(root,rows,edges)),5,repair,6)
        rows,pending=inputs(root)
    hits=len(rows)
    indexed=hits+len(pending)
    if receipts and pending:
        error=root/'error-eth_getTransactionReceipt.json'
        failed=set(bw.read(error)['queue']) if error.exists() else set()
        size=10 if any(x[0] in failed for x in pending) else 50
        batches(root,bw.RPC,pending,size,receipts,2)
        rows,pending=inputs(root)
    days,draws=audit(rows,edges)
    diagnostics(root,edges,days)
    for _,_,args in repairs(root,rows,edges):
        n=int(args[0]['fromBlock'],16)
        days[next(i for i,e in enumerate(edges[1:]) if n<=e['block'])]['repairQueue']+=1
    bw.put(root/'paid.gz',draws)
    bw.put(root/'coverage.json',dict(days=days,paid=len(draws),pendingReceipts=len(pending),
                                   missingShards=len(list(index(root,edges)))))
    elapsed=time.monotonic()-started
    new=len(draws)-before['paid'] if 'paid' in before else None
    import json
    print(json.dumps(dict(verified=len(draws),pending=len(pending),added=new,
               cachedTransactions=hits,indexedTransactions=indexed,
               hitRate=hits/indexed if indexed else None,seconds=elapsed,
               secondsPerThousand=1000*elapsed/new if new and new>0 else None)))


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('counters',type=Path)
    parser.add_argument('--logs',type=int,default=0)
    parser.add_argument('--receipts',type=int,default=0)
    parser.add_argument('--repair',type=int,default=0)
    parser.add_argument('--check',action='store_true')
    main(**vars(parser.parse_args()))
