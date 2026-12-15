"""Private, snapshot-bound evidence inventory and independent payment replay."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path

from bw_archive import CHECKOUT, PACK, PROXY, TRANSFER, USDT, put, read, require

UNIT = 128 * 10**18


def checksum(path):
    return sha256(path.read_bytes()).hexdigest()


def inventory(root, old, name):
    """Freeze membership before replay. Never select by cache modification time."""
    require(checksum(root/'snapshots'/name)+'.json' == name, 'snapshot hash')
    verified = read(root/'verified.gz')
    txs = {v[2] for v in verified.values()}
    history = read(root/'history.json')['days']
    daily = read(root/'daily/complete.json')['days']
    files = sorted(root.glob('1*.gz'))
    files += [old/'bw'/(d['date']+'.json.gz') for d in history
              if (old/'bw'/(d['date']+'.json.gz')).exists()]
    files += [root/'daily'/(d['date']+'.json.gz') for d in daily]
    files += sorted((old/'bw').glob('first-0x*.json'))
    files += [root/(tx+'.gz') for tx in sorted(txs) if (root/(tx+'.gz')).exists()]
    edges = read(old/'bw/daily-counter.json')
    bounds = [(a['block'], b['block'], a['before']) for a,b in zip(edges, edges[1:])]
    return dict(snapshot=name, verified=verified, history=history, daily=daily, bounds=bounds,
                sources={str(p.resolve()): checksum(p) for p in files})


def pending(root, verified):
    """Inspect candidate events separately, including conflicts with accepted IDs."""
    seen, queued, conflicts, missing = {}, set(), set(), set()
    duplicates = 0
    for path in sorted(root.glob('logs-*.gz')):
        for log in read(path):
            tx = log['transactionHash']
            data = log['data'][2:]
            words = [int(data[i:i+64], 16) for i in range(0, len(data), 64)]
            ids = words[4:]
            if (log['removed'] or log['address'] != PROXY or log['topics'][0] != CHECKOUT
                    or log['topics'][2] != PACK or not ids
                    or words[:4] != [int(USDT,16), 96, UNIT*len(ids), len(ids)]):
                conflicts.add(tx)
                continue
            for n in ids:
                key = str(n)
                row = [log['blockHash'], UNIT, tx]
                if key in seen:
                    duplicates += 1
                if seen.setdefault(key, row) != row or verified.get(key, row) != row:
                    conflicts.add(tx)
                elif key not in verified:
                    queued.add(n)
                    if not (root/(tx+'.gz')).exists():
                        missing.add(tx)
    return dict(candidateIds=sorted(queued), missingReceipts=sorted(missing),
                anomalies=sorted(conflicts), repeatedIds=duplicates)


def transactions(path):
    data = read(path)
    if isinstance(data, dict) and 'transactionHash' in data:
        tx = data['transactionHash']
        require(all(l['transactionHash'] == tx and not l['removed'] and
                    l['blockHash'] == data['blockHash'] for l in data['logs']), 'receipt lineage')
        yield tx, data['blockHash'], None, data, data['logs'], 'receipt'
        return
    for row in data if isinstance(data, list) else data['rows']:
        header = row['header']
        logs = defaultdict(list)
        for log in row.get('logs', []):
            logs[log['transactionHash']].append(log)
        for tx in row.get('transactions', []):
            yield (tx['hash'], header['hash'], header['timestamp'], tx,
                   logs[tx['hash']], 'embedded')


def evidence_counts(tiers, totals):
    counts = {k:tiers.get(k, 0) for k in ('receipt', 'embedded', 'auxiliary', 'pending')}
    require(sum(counts.values()) == totals['draws'] and not counts['pending'], 'tier mismatch')
    counts['unexplained'] = totals['missing']
    require(sum(counts.values()) == totals['delta'], 'serial coverage')
    return counts


def replay(snapshot, manifest):
    require(checksum(snapshot)+'.json' == manifest['snapshot'] == snapshot.name, 'snapshot mismatch')
    verified = manifest['verified']
    expected = {v[2] for v in verified.values()}
    daily = {d['date'] for d in manifest['daily']}
    seen, ids, tiers = {}, {}, Counter()
    for filename, digest in manifest['sources'].items():
        path = Path(filename)
        require(checksum(path) == digest, 'changed evidence')
        for tx, block, stamp, receipt, logs, tier in transactions(path):
            day = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat() if stamp else None
            if tier == 'receipt':
                height = int(receipt['blockNumber'], 16)
                day, = [date for lo,hi,date in manifest['bounds'] if lo < height <= hi]
            if tx not in expected and day not in daily:
                continue
            events = [l for l in logs if l['address'] == PROXY and l['topics'][:1] == [CHECKOUT]
                      and l['topics'][2:3] == [PACK]]
            if not events:
                continue
            event, = events
            raw = event['data'][2:]
            token, offset, cost, count, *numbers = [
                int(raw[i:i+64],16) for i in range(0,len(raw),64)]
            require(token == int(USDT,16) and offset == 96 and count == len(numbers)
                    and cost == UNIT*count > 0, 'checkout')
            transfers = [l for l in logs if l['address'] == USDT
                         and l['topics'][:1] == [TRANSFER] and int(l['topics'][2],16) == int(PROXY,16)]
            require(all(l['topics'][1] == event['topics'][1] for l in transfers)
                    and sum(int(l['data'],16) for l in transfers) == cost
                    and int(str(receipt['status']),0) == 1, 'payment')
            gas = int(receipt['gasUsed'],16)*int(receipt['effectiveGasPrice'],16)
            value = (block, numbers, gas, day)
            if tx in seen:
                require(seen[tx] == value, 'inconsistent transaction')
                continue
            seen[tx] = value
            tiers[tier] += count
            for n in numbers:
                require(n not in ids, 'duplicate serial')
                if day not in daily:
                    require(verified[str(n)] == [block, UNIT, tx], 'triplet mismatch')
                ids[n] = (tx, day)
    totals = Counter()
    cursor = 1
    for d in manifest['history'] + manifest['daily']:
        delta = d['delta'] if 'delta' in d else d['draws']
        end = cursor + delta
        rows = [ids[n] for n in range(cursor,end) if n in ids]
        txs = {tx for tx,_ in rows}
        require(all(day == d['date'] for _,day in rows), 'UTC day')
        counts = dict(draws=len(rows), transactions=len(txs), checkouts=len(txs),
                      batchTransactions=sum(len(seen[t][1]) > 1 for t in txs),
                      gasWei=sum(seen[t][2] for t in txs), usdtWei=UNIT*len(rows),
                      missing=delta-len(rows), delta=delta)
        require(all(v == int(d.get(k,0)) for k,v in counts.items() if k != 'delta'), d['date'])
        totals.update(counts)
        cursor = end
    require(len(verified) == sum(d.get('draws',0) for d in manifest['history']), 'history membership')
    require(set(map(int, verified)) <= ids.keys() and len(ids) == totals['draws']
            and len(seen) == totals['transactions'], 'missing evidence or overlap')
    require(dict(totals) == {k:int(v) for k,v in read(snapshot)['history']['total'].items()},
            'snapshot totals')
    return dict(snapshot=snapshot.name, totals=dict(totals), tiers=evidence_counts(tiers, totals))


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['freeze','replay','pending'])
    parser.add_argument('root', type=Path)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    require(not args.manifest.resolve().is_relative_to(Path(__file__).resolve().parents[1]), 'private only')
    if args.action == 'freeze':
        require(not args.manifest.exists(), 'manifest already exists')
        put(args.manifest, inventory(args.root, args.root.parent/'round3', args.snapshot.name))
    else:
        data = read(args.manifest)
        require(data['snapshot'] == args.snapshot.name, 'wrong manifest')
        if args.action == 'pending':
            result = pending(args.root, data['verified'])
            put(args.root/'pending-audit.json', result)
            print({k:len(v) if isinstance(v,list) else v for k,v in result.items()})
        else:
            print(replay(args.snapshot, data))
