"""Private NFT delta from a verified enumeration and complete payment pages."""
from collections import Counter
from datetime import datetime, timezone
import shutil
import bw_archive as chain
import bw_assets as assets
import bw_flows as flows


def advance(old, daily):
    base=old/'assets'
    checkpoint=chain.read(daily/'complete.json')
    paths=[daily/(d['date']+'.json.gz') for d in checkpoint['days']]
    snap=chain.read(base/'pages/owners.json')
    chain.require(int(snap['number'],16)+1==checkpoint['days'][0]['firstBlock'] and
                  snap['hash']==chain.read(old/'bw/summary.json')['anchor'],'wrong opening')
    receipts=daily/'receipts'
    if not receipts.exists():
        shutil.copytree(base/'receipts',receipts)
    assets.receipts_for_vault(paths,receipts,chain.rpc)
    assets.replay(paths,receipts,snap['totalSupply'],daily/'delta.json')
    delta=chain.read(daily/'delta.json')
    owners=snap['owners']
    for e in delta['events']:
        token=e['token']
        chain.require(owners.get(token,assets.ZERO)==e['sender'],'opening owner mismatch')
        if e['recipient']==assets.ZERO:
            del owners[token]
        else:
            owners[token]=e['recipient']
    last=checkpoint['days'][-1]
    snap.update(number=hex(last['lastBlock']),hash=checkpoint['anchor'],totalSupply=last['closeSupply'])
    def rpc(method,args):
        return chain.rpc(method,args,chain.ARCHIVE)
    roles,balance=assets.read_inventory(rpc,snap)
    chain.require(balance['owner']==chain.read(base/'balance.json')['owner'],'inventory migration')
    draws=chain.read(old/'cards/draws.json')
    sample={d['token_id'] for d in draws}
    counts=assets.inventory(snap,roles,balance,sample)
    holders=Counter(owners.values())
    retired=sample-owners.keys()
    index=chain.read(base/'index.json')
    for key in ('days','events'):
        index[key].extend(delta[key])
    vault=assets.vault_activity(index,receipts,assets.address(roles['0x4626402b']['result']))
    times={}
    for d in index['days']:
        path=d['date']+'.json.gz'
        for row in chain.read((daily if (daily/path).exists() else old/'bw')/path)['rows']:
            h=row['header']
            times[h['hash']]=h['timestamp']
    orders=flows.redemption(index['events'],receipts,times)
    dispatched={o['token'] for o in orders if 'requested' in o and 'dispatched' in o}
    burns={e['token'] for e in delta['events'] if e['kind']=='burn' and e['dispatchOrder']}
    chain.require(retired<=burns & dispatched,'unexplained missing sample')
    names={s['id']:s['names'] for s in chain.read(old/'cards/binance-research.json')['windows']['all']['species']}
    report=flows.aggregate(draws,index['events'],orders,owners,balance['owner'],times,names)
    report['bw']['burned']=len(retired)
    ownership=dict(height=counts['block'],time=datetime.fromtimestamp(times[snap['hash']],timezone.utc).isoformat(),
                   supply=len(owners),inventory=counts['inventory'],sample=len(sample),holders=counts['sampleHolders'],
                   sampleInventory=counts['sampleInventory'],sampleVault=sum(owners.get(t)==assets.VAULT for t in sample),
                   vaultAssets=holders[assets.VAULT],sharedHolders=len(holders))
    chain.put(daily/'owners.json',snap)
    chain.put(daily/'orders.json',orders)
    chain.put(daily/'rollforward.json',dict(ownership=ownership,vault=vault,report=report))


def classify(old, daily):
    """Repeat the reviewed top-ten code check at the new custody boundary."""
    checkpoint = chain.read(daily/'complete.json')
    height = checkpoint['days'][-1]['lastBlock']
    path = daily/'roles.json'
    if path.exists() and chain.read(path)['height'] == height:
        return
    snap = chain.read(daily/'owners.json')
    chain.require(int(snap['number'],16)==height and snap['hash']==checkpoint['anchor'],
                  'wrong custody boundary')
    stock = chain.read(old/'assets/balance.json')['owner']
    top = Counter(a for a in snap['owners'].values() if a not in (stock,assets.VAULT)).most_common(10)
    def boundary():
        block = chain.rpc('eth_getBlockByNumber',[hex(height),False],chain.ARCHIVE)
        chain.require(block['hash']==snap['hash'], 'code snapshot boundary')
    boundary()
    coded = 0
    for address,count in top:
        code = chain.rpc('eth_getCode',[address,hex(height)],chain.ARCHIVE)
        chain.require(isinstance(code,str) and code.startswith('0x') and
                      len(bytes.fromhex(code[2:]))*2==len(code)-2, 'invalid code response')
        if code!='0x':
            coded += count
    boundary()
    chain.put(path, dict(height=height, unknownTop10=sum(n for a,n in top), codedTop10=coded))
