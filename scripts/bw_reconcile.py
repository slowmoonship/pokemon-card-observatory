"""Reconcile private payment coverage against the frozen launch-to-cutoff archive."""
import sys
from collections import Counter
from pathlib import Path
from bw_backfill import inputs, audit, receipt_row, bw


def reconcile(old,root,catalogue):
    b=old/'bw'
    edges=bw.read(b/'daily-counter.json')
    rows,pending=inputs(root)
    days,draws=audit(rows,edges[1:10])
    transactions=set(rows)
    for x in bw.read(b/'first-payments.json'):
        r=bw.read(b/('first-'+x['tx']+'.json'))
        log,=[l for l in r['logs'] if bw.decode(l)]
        rows[x['tx']]=receipt_row(r,log)
    first={k:r for k,r in rows.items() if r['header']['number']<=edges[1]['block']}
    initial,ids=audit(first,[dict(edges[0],next=1),edges[1]])
    bw.require(set(ids)==set(range(1,6)), 'launch IDs')
    draws.update(ids)
    transactions.update(first)
    days=initial+days
    for a,z in zip(edges[9:],edges[10:]):
        date=a['before']
        page=bw.load_day(b,date,None)
        stats,paid=bw.summarize(date,page,transactions,draws)
        qa=bw.verify(b,date,page,paid,False)
        bw.require(qa['supply'][1]-qa['supply'][0]==stats['mint']-stats['burn'],'supply')
        bw.require((page['lo'],page['hi'],stats['firstId'],stats['lastId'])==
                   (a['block']+1,z['block'],a['next'],z['next']-1),'day mismatch')
        days.append(dict(stats,missing=0,delta=z['next']-a['next']))
    sets=bw.pair_witnesses(catalogue,draws)
    prices=Counter(str(v[1]) for v in draws.values())
    total={k:sum(int(x.get(k,0)) for x in days)
           for k in ['transactions','draws','checkouts','batchTransactions','missing','delta','usdtWei','gasWei']}
    bw.require(total['transactions']==len(transactions) and total['draws']==len(draws)
               and total['delta']==total['missing']+len(draws)==edges[-1]['next']-1,'coverage')
    for k in ['usdtWei','gasWei']:
        total[k]=str(total[k])
    report=dict(total=total,prices=prices,sets=sets,pending=len(pending),days=days)
    bw.put(root/'verified.gz',draws)
    bw.put(root/'history.json',report)
    print(total,prices,sets)


if __name__=='__main__':
    reconcile(*map(Path,sys.argv[1:]))
