"""Append confirmed days to an isolated private checkpoint."""
from datetime import date, datetime, timedelta, timezone
import bw_archive as chain
from bw_counters import boundaries, compare
from bw_projection import project


def refresh(old, root):
    root.mkdir(exist_ok=True)
    pointer = root/'complete.json'
    base = chain.read(old/'bw/summary.json')
    state = chain.read(pointer) if pointer.exists() else dict(days=[], anchor=base['anchor'])
    previous = (state['days'] or base['days'])[-1]
    day = date.fromisoformat(previous['date']) + timedelta(days=1)
    today = datetime.now(timezone.utc).date()
    while day < today:
        left, right = boundaries(root, day, day)
        chain.require(left['hash'] == state['anchor'] and left['block'] == previous['lastBlock']
                      and left['next'] == previous['lastId']+1, 'previous checkpoint changed')
        page = chain.collect(root, left['block']+1, right['block'], right['hash'])
        stats, payments = chain.summarize(str(day), page, set(), {})
        compare([left,right], [stats])
        qa = chain.verify(root, str(day), page, payments, True)
        stats['openSupply'], stats['closeSupply'] = qa['supply']
        chain.require(stats['openSupply']==previous['closeSupply'] and
                      chain.block(right['block'])['hash']==right['hash'], 'fork or supply gap')
        if not stats['draws']:
            # Private evidence flag only after page, counter, UTC and fork checks.
            chain.require(left['next'] == right['next'], 'counter changed')
            stats['lastId'] = right['next'] - 1
            stats['verifiedZero'] = True
        project([chain.json.loads(chain.json.dumps(stats))])
        chain.put(root/(str(day)+'.json.gz'), page)
        state['days'].append(stats)
        state['anchor']=right['hash']
        chain.put(pointer,state)
        print(day,stats['draws'],stats['transactions'],flush=True)
        previous=stats
        day+=timedelta(days=1)
