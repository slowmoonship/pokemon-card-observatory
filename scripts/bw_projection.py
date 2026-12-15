"""Produce a reviewable public aggregate candidate outside the checkout."""
import argparse
from datetime import date, timedelta
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = "date draws transactions gasWei mint burn firstBlock lastBlock batches openSupply closeSupply unitUSDT buyers checkouts debitUSDT".split()


def checked_int(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected unsigned integer")
    return value


def verified_zero(d):
    return (d.get("verifiedZero") is True and d.get("draws") == 0
            and all(d.get(k) == 0 for k in ("buyers", "transactions", "checkouts", "batchTransactions"))
            and d.get("gasWei") == d.get("usdtWei") == "0"
            and d.get("batches") == d.get("unitPrices") == {})


def project(days):
    output = []
    for d in days:
        day = date.fromisoformat(d["date"])
        if day.isoformat() != d["date"]:
            raise ValueError("noncanonical date")
        row = {k: checked_int(d[k]) for k in FIELDS if k not in ("date","gasWei","batches","unitUSDT","debitUSDT")}
        if not str(d["gasWei"]).isdecimal():
            raise ValueError("invalid gas")
        sizes = {str(checked_int(int(k))): checked_int(v) for k,v in d["batches"].items()}
        if "0" in sizes or len(sizes)!=len(d["batches"]) or sum(sizes.values()) != row["transactions"]:
            raise ValueError("unexpected payment distribution")
        if (row["firstBlock"] > row["lastBlock"] or not (verified_zero(d) if not row["draws"] else
                0 < row["buyers"] <= row["transactions"] and int(d["gasWei"]) > 0)
            or row["checkouts"] != row["transactions"] or row["draws"] != sum(int(n)*v for n,v in sizes.items())
            or int(d["usdtWei"]) != row["draws"] * 128 * 10**18
            or d["unitPrices"] != ({str(128*10**18):row["draws"]} if row["draws"] else {})
            or d.get("unmatchedCheckouts") != 0 or d.get("unmatchedTransfers") != 0
            or row["closeSupply"] - row["openSupply"] != row["mint"] - row["burn"]):
            raise ValueError("incomplete reconciliation")
        if output:
            prior = output[-1]
            if (date.fromisoformat(prior["date"]) + timedelta(days=1) != day
                or prior["lastBlock"]+1 != row["firstBlock"] or prior["closeSupply"] != row["openSupply"]):
                raise ValueError("discontinuous archive")
        row.update(date=day.isoformat(),gasWei=str(int(d["gasWei"])),batches=sizes,
                   unitUSDT=128,debitUSDT=int(d["usdtWei"])//10**18)
        output.append({key: row[key] for key in FIELDS})
    if not output:
        raise ValueError("empty window")
    return output



def payment_history(rows, counters):
    """Fixed public fields only. An unknown day has no payment amounts."""
    if not rows or [dict(date=d['date'],delta=d['delta']) for d in rows]!=counters:
        raise ValueError('counter mismatch')
    if (rows[0]['date'], rows[0]['delta'], rows[0]['transactions'])!=('2026-11-24',5,5):
        raise ValueError('pre-announcement mismatch')
    days=[]
    for d in rows:
        draws=checked_int(d.get('draws',0))
        missing=checked_int(d['missing'])
        if draws+missing!=checked_int(d['delta']):
            raise ValueError('coverage mismatch')
        item=dict(date=date.fromisoformat(d['date']).isoformat(),missing=missing)
        if draws:
            tx=checked_int(d['transactions'])
            multi=checked_int(d['batchTransactions'])
            gas=checked_int(int(d['gasWei']))
            if not (0<tx<=draws and multi<=min(tx,draws-tx) and gas and
                    int(d['usdtWei'])==draws*128*10**18 and d['checkouts']==tx):
                raise ValueError('unverified payment')
            item.update(draws=draws,transactions=tx,batches=multi,gasWei=str(gas),debitUSDT=draws*128)
        elif not missing and verified_zero(d):
            item.update(draws=0, transactions=0, batches=0, gasWei="0", debitUSDT=0)
        days.append(item)
    if days[0]['missing']:
        raise ValueError('missing launch evidence')
    return dict(preAnnouncement=days[0],operations=days[1:])

def candidate(source, archive):
    days = project(archive)
    by_date = {d["date"]:d for d in days}
    for old in source["days"]:
        if any(by_date.get(old["date"],{}).get(k) != v for k,v in old.items() if k in FIELDS):
            raise ValueError("previously reviewed data missing or changed")
        for key in ("dispatch", "requests"):
            if key in old:
                by_date[old["date"]][key] = checked_int(old[key])
    # New dates still require independent asset and counter review. Never update the build digest here.
    return {**source, "days":days}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("summary",type=Path)
    p.add_argument("destination",type=Path)
    args = p.parse_args()
    if args.destination.resolve().is_relative_to(ROOT):
        p.error("stage outside the checkout")
    source = json.loads((ROOT/"web/binance-statistics.json").read_text())
    output = candidate(source,json.loads(args.summary.read_text())["days"])
    temp = args.destination.with_suffix(".part")
    temp.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n")
    temp.replace(args.destination)
