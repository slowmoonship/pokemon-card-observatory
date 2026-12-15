"""Stage independently reconciled aggregate fields for manual review."""
from bw_archive import read, put, require
from bw_projection import candidate, payment_history, checked_int, ROOT


def generate(old,root):
    source=read(ROOT/'web/binance-statistics.json')
    history=read(root/'history.json')['days']
    days=read(old/'bw/summary.json')['days']
    assets=read(root/'assets.json')
    daily=root/'daily'
    if (daily/'complete.json').exists():
        extra=read(daily/'complete.json')['days']
        extension=read(daily/'rollforward.json')
        require(extension['ownership']['height']==extra[-1]['lastBlock'] and
                extension['ownership']['supply']==extra[-1]['closeSupply'],'stale NFT snapshot')
        days+=extra
        history+=[dict(d,missing=0,delta=d['draws']) for d in extra]
        assets=extension['report']
        ownership=extension['ownership']
        source['ownership']={k:checked_int(ownership[k]) for k in source['ownership'] if k!='time'}
        from datetime import datetime
        source['ownership']['time']=datetime.fromisoformat(ownership['time']).isoformat()
        vault=extension['vault']
        require(vault['requests']==vault['matchedCancel']+vault['matchedDispatch']+vault['pendingInWindow'],
                'redemption mismatch')
        source['redemption']={k:checked_int(vault[k]) for k in source['redemption'] if k!='feeWei'}
        source['redemption']['feeWei']=str(checked_int(int(vault['feeWei'])))
    output=candidate(source,days)
    if len(days)>len(read(old/'bw/summary.json')['days']):
        for d in output['days']:
            for key in ('dispatch','requests'):
                d[key]=checked_int(vault['days'][d['date']].get(key,0))
    counters=[dict(date=d['date'],delta=checked_int(d['delta'])) for d in read(old/'bw/counters.json')]
    counters.extend(dict(date=d['date'],delta=d['draws']) for d in days if d['date']>counters[-1]['date'])
    output['counters']=counters
    output['history']=payment_history(history,counters)
    for d,h in zip(output['days'],output['history']['operations'][-len(days):],strict=True):
        require(not h['missing'] and all(h[k]==d[k] for k in ('date','draws','transactions','debitUSDT','gasWei')),
                'window disagrees with payments')
    output['lifecycle']={k:checked_int(assets['bw'][k]) for k in ('exits','returns','requests','dispatch')}
    output['lifecycle']['burned']=checked_int(assets['bw'].get('burned',0))
    require(output['lifecycle']['burned']<=output['lifecycle']['dispatch']<=output['lifecycle']['requests'],
            'unmatched burn')
    require(output['lifecycle']['returns']<=output['lifecycle']['exits']<=output['ownership']['sample']
            and assets['bw']['inventory']==output['ownership']['sampleInventory'],'sample mismatch')
    return output


def stage(old,root):
    put(root/'candidate.json',generate(old,root))
