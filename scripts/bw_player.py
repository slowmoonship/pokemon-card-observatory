"""Recompute the player projection offline, with no row-level asset or order data."""
import json
from pathlib import Path
import sys
from binance_analysis import analyze, book_risk
from bw_cards import title_species, book
from bw_projection import ROOT
from bw_archive import require, read


def select(row, fields):
    return {k: row[k] for k in fields.split()}


def project(evidence, database):
    registry = read(evidence/'round2/card-image-registry.json')
    directory = evidence/'round5/snapshots'
    snapshot = read(directory/read(directory/'current.json')['name'])
    draws = read(evidence/'round3/cards/draws.json')
    data = analyze(database, registry, threshold=12800, title_mapping=title_species)
    # Normalize integer keys before comparing independently persisted results.
    data = json.loads(json.dumps(data))
    for sid, w in data['windows'].items():
        old = snapshot['windows'][sid]
        sample = [d for d in draws if sid == 'all' or str(d['set_id']) == sid]
        require(w['values'] == old['values'] and len(sample) == w['values']['count'] == w['draws'],
                'reference coverage mismatch')
        values = [d['reference_usd_cents'] for d in sample]
        scenario = book(values, [int(d['usdt_wei']) for d in sample], w['experiments'])
        scenario['meanShortfall'] = book_risk(values, scenario['costCents'])['meanShortfall']
        w['book'] = json.loads(json.dumps(scenario))
        require(w['experiments'] == old['experiments'] and (sid == 'all' or w['book'] == old['book']),
                'experiment mismatch')
        w.update(select(old, 'requested asOf'))
        if sid == 'all':
            w.update(select(old, 'multiSlots repeatTokens'))
            w['comparables'] = [dict(sales=[select(s,'date minor url') for s in series['sales']])
                                for series in old['comparables']]
        for s, prior in zip(w['species'], old['species'], strict=True):
            require(all(prior[k] == v for k,v in s.items()), 'species mismatch')
            s.update(select(prior, 'held requested inventory dispatch'))
        for c, prior in zip(w['cards'], old['cards'], strict=True):
            require(all(prior[k] == v for k,v in c.items() if k != 'source'), 'card mismatch')
            r = registry[c['printing']]
            if c['printing'] == 'ja:holon phantoms jp:3':
                require(c['number']=='003' and r['number']=='003/052', 'Flygon identity changed')
                c['source'] = None
                del c['title']
                continue
            require(all(c[k] == r[k] for k in ('name','language','number','year','series'))
                    and c['grade'] in r['historicalGrades'], 'edition mismatch')
            del c['title']
    data['flows'] = select(snapshot['flows'], 'unknownTop10 codedTop10 sharedExits sharedReturns')
    data['fx'] = [select(s,'date gasUSD') for s in snapshot['fx']]
    return data


if __name__ == '__main__':
    data = project(Path(sys.argv[1]), Path(sys.argv[2]))
    (ROOT/'web/player.json').write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',',':')))
