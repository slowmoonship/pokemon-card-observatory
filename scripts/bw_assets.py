"""Read-only BSC NFT index. Keep all raw files outside the release tree."""
import argparse
import gzip
import json
import time
from collections import Counter
from pathlib import Path

NFT='0xf8646a3ca093e97bb404c3b25e675c0394dd5b30'
MACHINE='0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f'
MULTI='0xca11bde05977b3631167028862be2a173976ca11'
TRANSFER='0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
USDT='0x55d398326f99059ff775485246999027b3197955'
PAYOUT='0xf0ecffbac34d9106f18fbd88c870868ca179aca614a98b572a85f6db7e3e1956'
ZERO='0x'+'0'*40


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, value):
    temp=path.with_suffix('.partial')
    temp.write_text(json.dumps(value,sort_keys=True))
    temp.replace(path)


def word(n):
    return f'{n:064x}'


def batch_data(selector, ids):
    # Multicall3.aggregate3, fail the entire page on a reverted view.
    offset=''.join(word(len(ids)*32+i*192) for i in range(len(ids)))
    prefix=word(int(NFT,16))+word(0)+word(96)+word(36)+selector
    return '0x82ad56cb'+word(32)+word(len(ids))+offset+''.join(
        prefix+word(i)+'0'*56 for i in ids)


def decode(data, size):
    raw=bytes.fromhex(data[2:])
    require(len(raw)==64+160*size, 'length')
    def at(p):
        return int.from_bytes(raw[p:p+32],'big')
    require(at(0)==32 and at(32)==size, 'batch header')
    results=[]
    for i in range(size):
        p=64+at(64+i*32)
        require(p==64+32*size+128*i and at(p)==1 and at(p+32)==64 and at(p+64)==32,'bad result')
        results.append(at(p+96))
    return results


class RPC:
    def __init__(self, host):
        import requests
        self.requests=requests
        self.host=host
        self.session=requests.Session()

    def __call__(self, method, params):
        for i in range(5):
            try:
                time.sleep(1)
                r=self.session.post(self.host,json=dict(jsonrpc='2.0',id=1,method=method,params=params),timeout=30)
                r.raise_for_status()
                result=r.json()
                if result.get('result') is None:
                    raise ValueError(str(result.get('error'))[:120])
                return result['result']
            except (self.requests.RequestException,ValueError) as exc:
                if i==4:
                    raise
                print(exc,flush=True)
                time.sleep(min(60,5*2**i))


def snapshot(rpc, height, folder, size):
    folder.mkdir(exist_ok=True,parents=True)
    h=hex(height)
    require(int(rpc('eth_chainId',[]),16)==56,'wrong chain')
    require(int(rpc('eth_getBlockByNumber',['finalized',False])['number'],16)>=height,'not finalized')
    def header():
        b=rpc('eth_getBlockByNumber',[h,False])
        require(b['number']==h,'height')
        return b['hash']
    digest=header()
    supply=int(rpc('eth_call',[dict(to=NFT,data='0x18160ddd'),h]),16)
    def batch(selector, ids):
        return decode(rpc('eth_call',[dict(to=MULTI,data=batch_data(selector,ids)),h]),len(ids))
    owners={}
    for start in range(0,supply,size):
        stop=min(start+size,supply)
        path=folder/f'{digest}-{start}-{stop}.json'
        if path.exists():
            page=json.loads(path.read_text())
        else:
            tokens=batch('4f6ccce7',range(start,stop))
            addresses=batch('6352211e',tokens)
            page={str(t):f'0x{a:040x}' for t,a in zip(tokens,addresses)}
            check_page(page,owners,stop-start)
            save(path,page)
        check_page(page,owners,stop-start)
        owners.update(page)
        print(stop,supply,flush=True)
    balances=Counter(owners.values())
    holders=sorted(balances)
    for i in range(0,len(holders),size):
        group=holders[i:i+size]
        require(batch('70a08231',[int(a,16) for a in group])==[balances[a] for a in group],'balance')
    require(header()==digest and len(owners)==supply,'reorg or supply drift')
    save(folder/'owners.json',dict(number=h,hash=digest,totalSupply=supply,owners=owners))
    print('supply',supply,'holders',len(balances),balances.most_common(5))


def check_page(page,owners,count):
    require(len(page)==count and not page.keys() & owners.keys(),'duplicate or missing token')
    require(all(0<=int(k)<2**256 and k==str(int(k)) for k in page),'token ID')
    require(all(0<int(a,16)<2**160 and len(a)==42 for a in page.values()),'owner')


VAULT='0xb95f8867ff54fd16342cb414c0f57237be7dc512'
DISPATCH='0x1e9915d6191579e839775a2d0f0336d18b6539567168123b83c2ceb405282f2d'


def address(topic):
    require(len(topic)==66 and int(topic,16)<2**160,'address padding')
    return '0x'+topic[-40:]


def dispatch(receipt, burn, block_hash):
    """Confirm a redemption dispatch, never delivery. A lone burn is insufficient."""
    token=burn['topics'][3]
    if (receipt.get('transactionHash')!=burn['transactionHash'] or receipt['status']!='0x1'
        or receipt['blockHash']!=block_hash or burn['address']!=NFT
        or burn['topics'][:3]!=[TRANSFER,'0x'+word(int(VAULT,16)),'0x'+word(0)]):
        return None
    matches=[]
    seen=False
    for log in receipt['logs']:
        topics=log['topics']
        require(not log.get('removed') and log['transactionHash']==receipt['transactionHash'],'wrong receipt')
        if log['address']==NFT and topics==burn['topics'] and int(log['logIndex'],16)==burn['logIndex']:
            seen=True
        if (seen and log['address']==VAULT and len(topics)==4 and topics[0]==DISPATCH
            and topics[2]==token and int(topics[1],16) and address(topics[3])!=ZERO):
            data=bytes.fromhex(log['data'][2:])
            if (len(data)==192 and int.from_bytes(data[:32],'big')<2**160
                and data[32:96].hex()==word(64)+word(65) and not any(data[161:])):
                matches.append(topics[1])
    return matches[0] if len(matches)==1 else None


def buybacks(rows):
    """BuybackSuccess on the shared vending machine, with an actual USDT transfer."""
    result={}
    seen=set()
    for block in rows:
        txs={t['hash']:t for t in block.get('transactions',[])}
        for log in block.get('logs',[]):
            topics=log['topics']
            if log['address']!=MACHINE or not topics or topics[0]!=PAYOUT:
                continue
            tx=log['transactionHash']
            require(tx not in result and txs[tx]['status']==1 and len(topics)==2,'payout transaction')
            raw=log['data'][2:]
            require(len(raw)%64==0,'payout length')
            currency,amount,offset,n,*ids=[int(raw[k:k+64],16) for k in range(0,len(raw),64)]
            require(currency==int(USDT,16) and amount>0 and offset==96 and n==len(ids)>0
                    and n==len(set(ids)) and not seen.intersection(ids),'payout ids')
            seen.update(ids)
            logs=[l for l in block['logs'] if l['transactionHash']==tx]
            moves=[l for l in logs if l['address']==USDT and l['topics'][0]==TRANSFER]
            require(len(moves)==1 and address(moves[0]['topics'][1])==MACHINE
                    and moves[0]['topics'][2]==topics[1] and int(moves[0]['data'],16)==amount,'USDT mismatch')
            result[tx]=dict(amountWei=str(amount),keys=[str(i) for i in ids],recipient=address(topics[1]),
                            nftTransfer=any(l['address']==NFT and l['topics'][0]==TRANSFER for l in logs))
    return result


def replay(paths, receipts, opening, output, closing=None):
    """Rolling partial state from contiguous archives. Missed prehistory stays unknown."""
    owners={}
    journal=[]
    seen=set()
    days=[]
    cursor=None
    supply=opening
    require(bool(paths),'empty archive')
    for path in paths:
        with gzip.open(path) as f:
            window=json.load(f)
        lo,hi=window['lo'],window['hi']
        require((cursor is None or cursor==lo) and window['rows'][-1]['header']['number']==hi,'coverage gap')
        cursor=lo
        counts=Counter()
        for block in window['rows']:
            h=block['header']
            require(cursor<=h['number']<=hi,'block order')
            cursor=h['number']+1
            for log in sorted(block.get('logs',[]),key=lambda l:l['logIndex']):
                t=log['topics']
                if log['address']!=NFT or not t or t[0]!=TRANSFER:
                    continue
                key=(log['transactionHash'],log['logIndex'])
                require(len(t)==4 and key not in seen and not log.get('removed'),'invalid transfer')
                seen.add(key)
                old,new,token=address(t[1]),address(t[2]),str(int(t[3],16))
                require((old,new)!=(ZERO,ZERO) and owners.get(token,old)==old,'owner discontinuity')
                kind='transfer'
                order=None
                if old==ZERO:
                    counts['remint']+=int(token in owners)
                    kind='mint'
                    supply+=1
                elif new==ZERO:
                    kind='burn'
                    supply-=1
                    p=receipts/(key[0]+'.json')
                    if p.is_file():
                        order=dispatch(json.loads(p.read_text()),log,h['hash'])
                        counts['dispatch']+=int(order is not None)
                        counts['burnReceipts']+=1
                counts[kind]+=1
                owners[token]=new
                journal.append(dict(block=h['number'],hash=h['hash'],tx=key[0],log=key[1],token=token,
                                    sender=old,recipient=new,kind=kind,dispatchOrder=order))
        days.append(dict(date=path.name[:10],lastBlock=hi,supply=supply,**counts))
    if closing is not None:
        require(closing['hash']==h['hash'],'snapshot reorg')
        require(int(closing['number'],16)==cursor-1 and closing['totalSupply']==len(closing['owners'])==supply,
                'snapshot boundary')
        require(all(closing['owners'].get(t,ZERO)==v for t,v in owners.items()),'closing ownership')
    save(output,dict(days=days,events=journal,nextBlock=cursor))
    return days


def registry(roles):
    for key,row in roles.items():
        require(len(key)==42 and key.startswith('0x') and int(key,16)>0 and row.get('role') in
                {'inventory','repurchase','issuer','custody','redemption','contract','nonplatform','unknown'},
                'bad address role')
        require(row['role']=='unknown' or bool(row.get('evidence','').strip()),'unsupported role')
    return roles


REQUEST='0xa26997ae678ef2b99b0fc78e986f73b97a515e8ec8bdc8f6f6d38d6176ea0826'
CANCEL='0x2af2f27af16d5b3f52fa2d85e5fd45ea29b67e799822fbf7bfe95d64b0af5bc0'
FEE='0xfcb8a9fec8ac8a87ae7214a3ca5f0894b3d32cd1e51dc8290e7d74386b03932c'
COLLECTOR='0x3f364c839fa0c81485d39e2887917153d95e63af'


def vault_activity(index, receipts, treasury):
    """Review custody events and actual token debits without inferring shipment."""
    requests={}
    resolved=set()
    fees={}
    counts=Counter()
    days={d['date']: Counter() for d in index['days']}
    for event in index['events']:
        entering=event['recipient']==VAULT
        if not entering and event['sender']!=VAULT:
            continue
        tx=event['tx']
        rid=event['token']
        receipt=json.loads((receipts/(tx+'.json')).read_text())
        require(receipt['transactionHash']==tx and receipt['status']=='0x1'
                and receipt['blockHash']==event['hash'],'receipt mismatch')
        logs=receipt['logs']
        require(all(l['transactionHash']==tx and not l.get('removed') for l in logs),'mixed receipt')
        tag=REQUEST if entering else DISPATCH if event['kind']=='burn' else CANCEL
        parties=[TRANSFER]+['0x'+word(int(event[k],16)) for k in ('sender','recipient')]+['0x'+word(int(rid))]
        require(any(l['address']==NFT and l['topics']==parties and int(l['logIndex'],16)==event['log']
                    for l in logs),'vault transfer')
        found=[l['topics'] for l in logs if l['address']==VAULT and len(l['topics'])==4 and
               l['topics'][0]==tag and l['topics'][2]==parties[-1] and not l.get('removed')]
        require(len(found)==1,'ambiguous custody event')
        _,order,token,owner=found[0]
        # Dispatch has a distinct indexed address. Correlate by order and NFT.
        key=(order,token)
        day=days[next(d['date'] for d in index['days'] if d['lastBlock']>=event['block'])]
        if entering:
            require(key not in requests and event['sender']==address(owner),'request mismatch')
            requests[key]=tx
            day['requests']+=1
            if tx not in fees:
                charges=[l for l in logs if l['address']==COLLECTOR and l['topics']==[FEE]]
                debits=[l for l in logs if l['address']==USDT and l['topics'][0]==TRANSFER]
                require(len(charges)==len(debits)==1 and charges[0]['data']==debits[0]['data']
                        and address(debits[0]['topics'][2])==treasury and debits[0]['topics'][1]==owner,
                        'unverified fee')
                fees[tx]=int(charges[0]['data'],16)
                day['feeWei']+=fees[tx]
        else:
            require(key not in resolved,'duplicate resolution')
            resolved.add(key)
            if tag==DISPATCH:
                require(event['dispatchOrder']==order,'dispatch mismatch')
                day['dispatch']+=1
                counts['matchedDispatch']+=int(key in requests)
            else:
                require(event['recipient']==address(owner),'return mismatch')
                day['canceled']+=1
                counts['matchedCancel']+=int(key in requests)
    return dict(days=days,requestTransactions=len(fees),requests=len(requests),feeWei=str(sum(fees.values())),
                pendingInWindow=len(requests.keys()-resolved),singleWeiFees=sum(v==1 for v in fees.values()),**counts)


def read_inventory(rpc,snapshot):
    height=snapshot['number']
    values={'height':height,'hash':snapshot['hash']}
    for selector in ('0x15d52a5c','0x5bf8633a','0x4626402b'):
        values[selector]={'result':rpc('eth_call',[dict(to=MACHINE,data=selector),height])}
    holder=address(values['0x15d52a5c']['result'])
    data='0x70a08231'+word(int(holder,16))
    count=int(rpc('eth_call',[dict(to=NFT,data=data),height]),16)
    require(rpc('eth_getBlockByNumber',[height,False])['hash']==snapshot['hash'],'inventory reorg')
    return values,dict(height=height,owner=holder,balance=count)


def inventory(snapshot, getters, balance, sample):
    """Classify on-chain roles only at the exact machine getter block."""
    for source in (getters,balance):
        require(source['height']==snapshot['number'],'height mismatch')
    require(getters['hash']==snapshot['hash'],'snapshot mismatch')
    require(address(getters['0x5bf8633a']['result'])==NFT,'nftAddress mismatch')
    vault=address(getters['0x15d52a5c']['result'])
    require(vault==balance['owner'] and vault!=ZERO,'inventory mismatch')
    owners=snapshot['owners']
    holders=Counter(owners.values())
    require(len(owners)==snapshot['totalSupply'] and holders[vault]==balance['balance'],'bad inventory')
    subset=Counter(owners.get(t) for t in sample)
    return dict(block=int(snapshot['number'],16),supply=len(owners),holders=len(holders),
                inventory=holders[vault],other=len(owners)-holders[vault],
                sample=len(sample),sampleActive=len(sample)-subset[None],
                sampleInventory=subset[vault],sampleHolders=len(set(subset)-{None}))


def receipts_for_vault(paths, folder, rpc):
    folder.mkdir(exist_ok=True,parents=True)
    for path in paths:
        with gzip.open(path) as f:
            for b in json.load(f)['rows']:
                for log in b.get('logs',[]):
                    t=log['topics']
                    if log['address']==NFT and len(t)==4 and t[0]==TRANSFER and any(
                            address(topic)==VAULT for topic in t[1:3]):
                        tx=log['transactionHash']
                        require(len(tx)==66 and int(tx,16)>0 and tx.startswith('0x'),'transaction hash')
                        target=folder/(tx+'.json')
                        if not target.exists():
                            receipt=rpc('eth_getTransactionReceipt',[tx])
                            require(receipt['blockHash']==b['header']['hash'] and receipt['transactionHash']==tx,
                                    'receipt reorg')
                            save(target,receipt)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    snap=sub.add_parser('snapshot',help='requires requests and an archive RPC')
    snap.add_argument('url')
    snap.add_argument('height',type=int)
    snap.add_argument('folder',type=Path)
    snap.add_argument('--size',type=int,default=400)
    index=sub.add_parser('replay')
    index.add_argument('opening',type=int)
    index.add_argument('receipts',type=Path)
    index.add_argument('output',type=Path)
    index.add_argument('days',type=Path,nargs='+')
    index.add_argument('--closing',type=Path)
    payouts=sub.add_parser('buybacks')
    payouts.add_argument('archive',type=Path)
    payouts.add_argument('output',type=Path)
    receipts=sub.add_parser('receipts')
    receipts.add_argument('url')
    receipts.add_argument('folder',type=Path)
    receipts.add_argument('days',type=Path,nargs='+')
    vault=sub.add_parser('vault')
    vault.add_argument('index',type=Path)
    vault.add_argument('receipts',type=Path)
    vault.add_argument('treasury')
    vault.add_argument('output',type=Path)
    classify=sub.add_parser('inventory')
    classify.add_argument('url')
    classify.add_argument('folder',type=Path)
    classify.add_argument('sample',type=Path,help='JSON list of unique decimal NFT IDs')
    args=parser.parse_args()
    if args.action=='inventory':
        owners=json.loads((args.folder/'owners.json').read_text())
        sample=json.loads(args.sample.read_text())
        require(isinstance(sample,list) and len(sample)==len(set(sample))
                and all(isinstance(t,str) and str(int(t))==t for t in sample),'sample')
        values,balance=read_inventory(RPC(args.url),owners)
        summary=inventory(owners,values,balance,sample)
        save(args.folder/'inventory.json',dict(values=values,balance=balance,summary=summary))
        return
    if args.action=='receipts':
        return receipts_for_vault(args.days,args.folder,RPC(args.url))
    if args.action=='vault':
        return save(args.output,vault_activity(json.loads(args.index.read_text()),args.receipts,args.treasury))
    if args.action=='snapshot':
        snapshot(RPC(args.url),args.height,args.folder,args.size)
    elif args.action=='replay':
        print(replay(args.days,args.receipts,args.opening,args.output,
                     json.loads(args.closing.read_text()) if args.closing else None))
    else:
        with gzip.open(args.archive) as f:
            save(args.output,buybacks(json.load(f)))


if __name__=='__main__':
    main()
