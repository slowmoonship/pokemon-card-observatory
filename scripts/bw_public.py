"""Public data contract. The reviewed website fixes all non-operational fields."""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re

from bw_projection import ROOT, checked_int

FILES = ('binance-statistics.json', 'player.json')
REF = 'refs/heads/binance-state'


def check(ok, label):
    if not ok:
        raise ValueError(label)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def baseline():
    return [json.loads((ROOT/'web'/f).read_bytes()) for f in FILES]


def validate(stats, player):
    # Reconstruct the expected payload from immutable samples and explicitly
    # admitted measurements. Compare serialized types too (true != 1).
    s, p = baseline()
    last = stats['days'][-1]
    end = last['date']
    check(date.fromisoformat(end) < datetime.now(timezone.utc).date(), 'unfinished UTC day')
    for d in stats['days'][len(s['days']):]:
        prev = s['days'][-1]
        check(d['date'] == str(date.fromisoformat(prev['date']) + timedelta(days=1)),
              'non-contiguous day')
        check(set(d) == set(prev), 'daily fields')
        for k in d.keys() - {'date','gasWei','batches'}:
            checked_int(d[k])
        if d['draws']:
            check(re.fullmatch('[1-9][0-9]{0,29}', d['gasWei']) and d['buyers'] > 0, 'gas or buyers')
        else:
            check(d['gasWei'] == '0' and d['buyers'] == 0 and d['batches'] == {}, 'zero day')
        sizes = d['batches']
        check(isinstance(sizes, dict) and all(re.fullmatch('[1-9][0-9]{0,8}', k)
              and checked_int(n) for k,n in sizes.items()), 'batch sizes')
        check(d['buyers'] <= d['transactions'] == d['checkouts'] == sum(sizes.values())
              and d['draws'] == sum(int(k)*v for k,v in sizes.items())
              and d['unitUSDT'] == 128 and d['debitUSDT'] == 128*d['draws'], 'payment')
        check(prev['lastBlock']+1 == d['firstBlock'] <= d['lastBlock']
              and prev['closeSupply'] == d['openSupply']
              and d['closeSupply'] == d['openSupply']+d['mint']-d['burn'], 'NFT continuity')
        s['days'].append(d)
        s['counters'].append(dict(date=d['date'], delta=d['draws']))
        s['history']['operations'].append(dict(
            date=d['date'], missing=0, draws=d['draws'], transactions=d['transactions'],
            batches=sum(v for k,v in sizes.items() if k!='1'), gasWei=d['gasWei'],
            debitUSDT=d['debitUSDT']))
    if end != s['ownership']['time'][:10]:
        for group in ('ownership','redemption','lifecycle'):
            for key in s[group]:
                if key not in ('time','feeWei','sample'):
                    s[group][key] = checked_int(stats[group][key])
        o, r, life = s['ownership'], s['redemption'], s['lifecycle']
        o['time'] = stats['ownership']['time']
        check(re.fullmatch(end+r'T23:59:[0-5][0-9]\+00:00',o['time']), 'ownership cutoff')
        check(o['height']==last['lastBlock'] and o['supply']==last['closeSupply']
              and o['sampleInventory']<=o['inventory']<=o['supply']
              and o['sampleVault']<=o['vaultAssets']<=o['supply'], 'ownership')
        r['feeWei'] = stats['redemption']['feeWei']
        check(re.fullmatch('0|[1-9][0-9]{0,31}', r['feeWei'])
              and r['requests']==r['matchedCancel']+r['matchedDispatch']+r['pendingInWindow']
              and r['requests']==sum(d['requests'] for d in s['days']), 'redemption')
        check(life['burned']<=life['dispatch']<=life['requests']
              and life['returns']<=life['exits']<=o['sample'], 'lifecycle')
        for k in p['flows']:
            p['flows'][k] = checked_int(player['flows'][k])
        check(p['flows']['codedTop10']<=p['flows']['unknownTop10']<=o['supply'], 'flows')
        for sid,w in p['windows'].items():
            new = player['windows'][sid]
            w.update(asOf=end, requested=checked_int(new['requested']))
            check(w['requested']<=w['assets'], 'window')
            for row,src in zip(w['species'],new['species'],strict=True):
                for k in ('held','requested','inventory','dispatch'):
                    row[k] = checked_int(src[k])
                check(row['inventory']<=row['held']<=row['assets'] and
                      row['dispatch']<=row['requested']<=row['assets'], 'species')
    check(encode([s,p])==encode([stats,player]), 'unapproved fields, history or sample')
    return end


def bundle(stats, player):
    end = validate(stats, player)
    data = dict(zip(FILES, map(encode, (stats,player))))
    hashes = {k:digest(v) for k,v in data.items()}
    data['manifest.json'] = encode(dict(schema=1, through=end, sha256=hashes,
        version=digest(encode(hashes)), generated=datetime.now(timezone.utc).isoformat()))
    return data


def verify(data):
    check(set(data)=={*FILES,'manifest.json'}, 'unexpected files')
    m = json.loads(data['manifest.json'])
    hashes = {k:digest(data[k]) for k in FILES}
    pair = [json.loads(data[k]) for k in FILES]
    check(all(encode(x)==data[k] for k,x in zip(FILES,pair)), 'noncanonical data')
    end = validate(*pair)
    stamp = datetime.fromisoformat(m['generated'])
    check(stamp.tzinfo==timezone.utc and stamp.date()>date.fromisoformat(end)
          and data['manifest.json']==encode(dict(schema=1,through=end,sha256=hashes,
          version=digest(encode(hashes)),generated=stamp.isoformat())), 'invalid manifest')
    return m, pair


def from_git(ref, cwd=ROOT):
    import subprocess
    def git(*args):
        return subprocess.check_output(['git',*args],cwd=cwd)
    tree = git('ls-tree','-z',ref).decode().split('\0')[:-1]
    check(len(tree)==3 and all(t.startswith('100644 blob ') for t in tree), 'branch tree')
    return {t.split('\t')[1]:git('show',ref+':'+t.split('\t')[1]) for t in tree}
