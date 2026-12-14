"""Join reviewed private card draws to verified redemption requests by NFT."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path

from binance_analysis import experiment, book_risk
from bw_assets import NFT, VAULT, address, require, vault_activity
from prepare import ROOT


def read(file):
    return json.loads(file.read_text())


def verify_book(window, sample, sid):
    principal = window["book"]["costCents"]
    values = [r["reference_usd_cents"] for r in sample]
    require(len(values) == window["draws"] and principal == 12800 and
            all(int(r["usdt_wei"]) == principal * 10**16 for r in sample), "principal mismatch")
    one = book_risk(values, principal)
    require(one["thresholdShare"] == window["book"]["probabilities"]["1"], "single draw mismatch")
    window["book"]["meanShortfall"] = one["meanShortfall"]
    for n in (10, 100):
        # Replay exactly the same draw order and seeds. Tier counts affect only upperHit.
        result = experiment(values, 0, n, 20261208 + int(sid)*1000 + n, threshold=principal)
        old = window["experiments"][str(n)]
        for field in ("trials", "mean", "sd", "thresholdShare", "histogram"):
            require(old[field] == result[field], "scenario mismatch")
        require(result["thresholdShare"] == window["book"]["probabilities"][str(n)], "probability mismatch")
        old.update({field: result[field] for field in ("mc95", "meanShortfall")})


def attach(cards, assets, fx, flows=None, history=None):
    data = read(cards/"binance-research.json")
    data["fx"] = read(fx)["days"]
    index = read(assets/"index.json")
    getters = read(assets/"roles-end.json")
    treasury = address(getters["0x4626402b"]["result"])
    # Validates request sender, order, token, fee, and receipt block hash.
    vault_activity(index,assets/"receipts",treasury)
    block = index["days"][-1]["lastBlock"]
    require(int(getters["height"],16)==block, "wrong role snapshot")
    events = {e["token"] for e in index["events"] if e["recipient"]==VAULT}
    draws = read(cards/"draws.json")
    for key,window in data["windows"].items():
        require(window["ownerBlock"]==block, "wrong ownership snapshot")
        seen = set()
        counts = defaultdict(set)
        for row in draws:
            if key!="all" and key!=str(row["set_id"]):
                continue
            token = row["token_id"]
            require(row["contract"]==NFT,"wrong collection")
            if token in events:
                seen.add(token)
                for dex in row["dex"]:
                    counts[dex].add(token)
        window["requested"] = len(seen)
        for species in window["species"]:
            species["requested"] = len(counts[species["id"]])
        if key != "all":
            verify_book(window, [r for r in draws if str(r["set_id"]) == key], key)
        elif flows:
            report = read(flows)
            by_id = {row["dex"]: row for row in report["species"]}
            require(len(by_id) == len(window["species"]), "species mismatch")
            for species in window["species"]:
                row = by_id[species["id"]]
                require(row["unique"] == species["assets"] and row["requests"] == species["requested"]
                        and 0 <= row["dispatch"] <= row["requests"] and 0 <= row["inventory"] <= row["unique"],
                        "asset counts mismatch")
                species.update(inventory=row["inventory"], dispatch=row["dispatch"])
            data["flows"] = {k: report[k] for k in ("unknownTop10", "codedTop10", "sharedExits", "sharedReturns")}
            window["comparables"] = [r for r in report["saleSeries"]
                if r["identity"] == ["comparable_sale", "ja:cp6:11", "ja", "First Edition holo",
                                     "PSA", 10, "USD", "Fanatics Collect auction", True]]
            window["repeatTokens"] = report["repeatTokens"]
            window["multiSlots"] = report["multiSlots"]
    if history:
        archive = read(history)
        total = archive["total"]
        require(total["delta"] == total["draws"] + total["missing"] and
                sum(x["delta"] for x in archive["days"]) == total["delta"], "history mismatch")
        data["history"] = dict(total=total, partial=[
            {k: r[k] for k in ("date", "draws", "transactions", "delta", "usdtWei", "gasWei")}
            for r in archive["days"] if r.get("draws") and "gaps" in r])
    return data


def update_assets(data, old, daily):
    """Update private species counts only after order and custody reconciliation."""
    extension=read(daily/'rollforward.json')
    report=extension['report']
    total=data['history']['total']
    for day in read(daily/'complete.json')['days']:
        for key in ('draws','transactions','checkouts','batchTransactions'):
            total[key]+=day[key]
        for key in ('gasWei','usdtWei'):
            total[key]=str(int(total[key])+int(day[key]))
        total['delta']+=day['draws']
    require(total['delta']==total['draws']+total['missing'],'extended coverage mismatch')
    block=extension['ownership']['height']
    snap=read(daily/'owners.json')
    require(int(snap['number'],16)==block,'owner date mismatch')
    owners=snap['owners']
    stock=read(old/'assets/balance.json')['owner']
    draws=read(old/'cards/draws.json')
    orders=read(daily/'orders.json')
    requested={o['token'] for o in orders if 'requested' in o}
    dispatched={o['token'] for o in orders if 'requested' in o and 'dispatched' in o}
    for key,window in data['windows'].items():
        sample=[d for d in draws if key=='all' or key==str(d['set_id'])]
        tokens={d['token_id'] for d in sample}
        require(len(tokens)==window['assets'],'sample mismatch')
        window.update(ownerBlock=block,requested=len(tokens & requested),
                      asOf=extension['ownership']['time'][:10])
        for species in window['species']:
            ids={d['token_id'] for d in sample if species['id'] in d['dex']}
            require(len(ids)==species['assets'],'species assets')
            species.update(held=sum(t in owners for t in ids),requested=len(ids & requested),
                           dispatch=len(ids & dispatched),inventory=sum(owners.get(t)==stock for t in ids))
    data['flows']={k:report[k] for k in ('sharedExits','sharedReturns')}
    roles=daily/'roles.json'
    if roles.exists() and read(roles)['height']==block:
        for k in ('unknownTop10','codedTop10'):
            data['flows'][k]=read(roles)[k]


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("cards","assets","fx","destination"):
        parser.add_argument(arg,type=Path)
    parser.add_argument("--flows", type=Path)
    parser.add_argument("--history", type=Path)
    args=parser.parse_args()
    if args.destination.resolve().is_relative_to(ROOT):
        parser.error("private output must stay outside the checkout")
    result=attach(args.cards,args.assets,args.fx,args.flows,args.history)
    args.destination.mkdir(parents=True,exist_ok=True)
    path=args.destination/"binance-research.json"
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(result,ensure_ascii=False))
    temp.replace(path)
