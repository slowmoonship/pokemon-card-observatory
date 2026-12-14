"""Offline private flows and comparable sales from pinned research archives."""
import gzip
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from bw_assets import (MACHINE, NFT, USDT, VAULT, ZERO, REQUEST, DISPATCH, CANCEL,
                       TRANSFER, address, inventory, require, save, vault_activity)


def read(path):
    return json.loads(path.read_text())


def paths(events, stock, times, since=0):
    start = None
    back = []
    exits = 0
    previous = None
    for e in events:
        t = times[e['hash']]
        a, b = e['sender'], e['recipient']
        require(previous in (None, a), 'owner discontinuity')
        previous = b
        if t <= since:
            continue
        if a == ZERO or b == ZERO:
            start = None
        elif a == stock and b not in (stock, VAULT):
            start = t
            exits += 1
        elif b == stock and start is not None:
            require(t >= start, 'negative duration')
            back.append(t - start)
            start = None
    return exits, back


def redemption(events, receipts, times):
    orders = {}
    for e in events:
        if VAULT not in (e['recipient'], e['sender']):
            continue
        tag = REQUEST if e['recipient'] == VAULT else DISPATCH if e['recipient'] == ZERO else CANCEL
        r = read(receipts / (e['tx'] + '.json'))
        order, = [l['topics'][1] for l in r['logs'] if l['address'] == VAULT
                  and l['topics'][0] == tag and int(l['topics'][2], 16) == int(e['token'])]
        item = orders.setdefault((order, e['token']), dict(order=order, token=e['token']))
        key = {REQUEST:'requested', DISPATCH:'dispatched', CANCEL:'canceled'}[tag]
        require(key not in item and 'dispatched' not in item and 'canceled' not in item, 'order sequence')
        item[key] = times[e['hash']]
        item[key+'Tx'] = e['tx']
    return list(orders.values())


def aggregate(draws, events, orders, owners, stock, times, names):
    by_token = defaultdict(list)
    for e in events:
        by_token[e['token']].append(e)
    shared = [paths(es, stock, times) for es in by_token.values()]
    cards = defaultdict(list)
    checkouts = set()
    for d in draws:
        require(d['contract'] == NFT and d['checkout_id'] not in checkouts, 'draw identity')
        checkouts.add(d['checkout_id'])
        cards[d['token_id']].append(d)
    stats = {}
    for token, occurrences in cards.items():
        first = min(datetime.fromisoformat(d['paid_at']).timestamp() for d in occurrences)
        require(len({(tuple(d['dex']), d['printing_id'], d['language'], d['grade'], d['issuer'],
                      d['physical_variant']) for d in occurrences}) == 1, 'conflicting identity')
        es = by_token[token]
        require(token in owners or (es and es[-1]['recipient'] == ZERO), 'missing asset')
        require(not any(e['kind']=='burn' and times[e['hash']] < first for e in es), 'ambiguous remint')
        exits, back = paths(es, stock, times, first)
        requests = [o for o in orders if o['token']==token and o.get('requested',0)>first]
        stats[token] = dict(slots=len(occurrences), inventory=int(owners.get(token)==stock),
                            exits=int(bool(exits)), returns=int(bool(back)), requests=int(bool(requests)),
                            dispatch=int(any('dispatched' in o for o in requests)))
    def roll(tokens):
        return dict(unique=len(tokens), **{k:sum(stats[t][k] for t in tokens) for k in next(iter(stats.values()))})
    species = defaultdict(set)
    groups = defaultdict(set)
    for token, rows in cards.items():
        d = rows[0]
        for dex in d['dex']:
            species[dex].add(token)
        if d['printing_id']:
            key = tuple(d[k] for k in ('printing_id','language','physical_variant','issuer','grade','grade_label'))
            groups[key].add(token)
    rows = [dict(dex=i,names=names[i],**roll(tokens)) for i,tokens in species.items()]
    return dict(species=sorted(rows,key=lambda r:(-r['requests'],-r['unique'],r['dex'])),
                bw=roll(cards), repeatTokens=sum(len(ds)>1 for ds in cards.values()),
                multiSlots=sum(len(d['dex'])>1 for d in draws),
                sharedExits=sum(bool(n) for n,_ in shared), sharedReturns=sum(bool(b) for _,b in shared),
                sharedReturnSeconds=sorted(s for _,b in shared for s in b),
                editions=[dict(identity=key, **roll(tokens)) for key,tokens in groups.items()])


def sales(db):
    groups = defaultdict(list)
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True) as c:
        for series, date, payload in c.execute("""select series,effective,payload from history
               where kind='comparable_sale' and series is not null order by effective"""):
            if None in json.loads(series) or not date:
                continue
            p = json.loads(payload)
            groups[series].append(dict(date=date, minor=p['amount_minor'], url=p['url']))
    return [dict(identity=json.loads(k),sales=v) for k,v in groups.items()]



def payout_input(tx, payout):
    """Check the dynamic tuple against BuybackSuccess and the measured transfer."""
    raw = tx['input']
    require(tx['to'] == MACHINE and raw[:10] == '0x2780e92d' and (len(raw)-10)%64 == 0,
            'unexpected buyback call')
    words = [int(raw[i:i+64],16) for i in range(10,len(raw),64)]
    n = len(payout['keys'])
    require(words[0] == 96 and words[3] == int(payout['recipient'],16)
            and words[4] == 160 and words[5] == int(USDT,16)
            and words[6] == int(payout['amountWei']) and words[7] == (6+n)*32
            and words[8] == words[9+n] == n and words[1] == (10+2*n)*32
            and list(map(str,words[10+n:10+2*n])) == payout['keys'], 'buyback input mismatch')
    return words[9:9+n]


def attribution(folder, probe, draws):
    payouts=read(folder/'buybacks.json')
    keys=[k for p in payouts.values() for k in p['keys']]
    require(len(keys)==len(set(keys)), 'duplicate payout key')
    sizes=[]
    for txid,payout in payouts.items():
        if len(payout['keys'])>1:
            tx=read(probe/(txid+'.json'))
            require(tx['hash']==txid,'buyback hash')
            sizes.append(len(payout_input(tx,payout)))
    return dict(transactions=len(payouts), keys=len(keys), batchSizes=sorted(sizes),
                withTransfer=sum(p['nftTransfer'] for p in payouts.values()),
                witnessTokenMatches=len(set(keys)&{d['token_id'] for d in draws}),
                witnessDrawMatches=len(set(keys)&{str(d['checkout_id']) for d in draws}))


def main(root, out):
    folder = root/'assets'
    probe = out/'flow'
    snap = read(folder/'pages/owners.json')
    role = read(folder/'roles-end.json')
    stock = read(folder/'balance.json')['owner']
    draws = read(root/'cards/draws.json')
    ids = {d['token_id'] for d in draws}
    inventory(snap, role, read(folder/'balance.json'), ids)
    index = read(folder/'index.json')
    require(index['nextBlock']==int(snap['number'],16)+1, 'snapshot mismatch')
    times = {}
    for day in index['days']:
        with gzip.open(root/'bw'/(day['date']+'.json.gz')) as f:
            for b in json.load(f)['rows']:
                times[b['header']['hash']] = b['header']['timestamp']
    vault_activity(index, folder/'receipts', address(role['0x4626402b']['result']))
    orders = redemption(index['events'],folder/'receipts',times)
    records = {d['token_id']:d for d in draws}
    for o in orders:
        o['current'] = snap['owners'].get(o['token'])
        if o['token'] in records:
            d = records[o['token']]
            o.update(printing=d['printing_id'],dex=d['dex'],set=d['set_id'])
    save(out/'orders.json',orders)
    names = {s['id']:s['names'] for s in read(root/'cards/binance-research.json')['windows']['all']['species']}
    result = aggregate(draws,index['events'],orders,snap['owners'],stock,times,names)
    for i in (0,1):
        require(read(probe/f'block{i}.json')['hash']==snap['hash'],'code snapshot boundary')
    top = Counter(a for a in snap['owners'].values() if a not in (stock,VAULT)).most_common(10)
    result['unknownTop10'] = sum(n for a,n in top)
    result['codedTop10'] = sum(n for a,n in top if read(probe/(a+'.json'))!='0x')
    result['buybackAudit'] = attribution(folder,probe,draws)
    keys={int(k) for payout in read(folder/'buybacks.json').values() for k in payout['keys']}
    next_id=read(root/'bw/daily-counter.json')[-1]['next']
    result['buybackAudit'].update(
        activeTokenMatches=len(keys.intersection(map(int,snap['owners']))),
        redemptionOrderMatches=len(keys.intersection(int(o['order'],16) for o in orders)),
        machineIdMatches=sum(1<=n<next_id for n in keys))
    result['saleSeries'] = sales(root/'cards/history.sqlite')
    save(out/'assets.json',result)
    print({k:v for k,v in result.items() if k not in ('species','editions','saleSeries')})


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
