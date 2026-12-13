"""Cross-check paid IDs against the machine's end-of-day nextCheckoutIdPerPack."""
from datetime import date, timedelta
from pathlib import Path
import argparse
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from bw_archive import PACK, PROXY, ARCHIVE, DEPTH, block, edge, put, read, require, rpc, timestamp


def boundaries(root, start, end):
    head = int(rpc("eth_blockNumber", []),16)
    checkpoints = []
    while start <= end+timedelta(days=1):
        day = start.isoformat()
        path = root / f"{day}.counter.json"
        row = read(path) if path.exists() else {}
        if not row or row["hash"] != block(row["block"])["hash"]:
            midnight = timestamp(day)
            height = edge(midnight,head)-1
            previous, following = block(height), block(height+1)
            require(int(previous["timestamp"],16)<midnight<=int(following["timestamp"],16), "UTC boundary")
            raw = rpc("eth_call",[dict(to=PROXY,data="0x06c9b819"+PACK[2:]),hex(height)],ARCHIVE)
            require(len(raw)==66 and block(height)["hash"]==previous["hash"],"counter or reorg")
            row = dict(before=day,block=height,next=int(raw,16),hash=previous["hash"])
            put(path,row)
        require(head-row["block"]>=DEPTH and row["before"]==day,"stale checkpoint")
        checkpoints.append(row)
        start += timedelta(days=1)
    return checkpoints


def compare(points, verified):
    payments = {d["date"]:d for d in verified}
    series = []
    for left,right in zip(points,points[1:]):
        day = left["before"]
        require(date.fromisoformat(day)+timedelta(days=1)==date.fromisoformat(right["before"]), "missing date")
        # First observed receipt issued ID 1 and moved the uninitialized next value 0 to 2.
        require(right["next"] >= left["next"], "counter rollback")
        first_id = max(1,left["next"])
        change = max(1,right["next"])-first_id
        require(change>=0 and left["block"]<right["block"], "reset or out-of-order")
        if day in payments:
            d = payments.pop(day)
            require(d["draws"]==change and d["firstBlock"]==left["block"]+1
                    and d["lastBlock"]==right["block"], "payment coverage mismatch")
            if change:
                require(d["firstId"]==first_id and d["lastId"]+1==right["next"], "ID mismatch")
        series.append(dict(date=day,delta=change))
    require(series and not payments, "missing counter coverage")
    return series


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary",type=Path)
    parser.add_argument("first",type=date.fromisoformat)
    parser.add_argument("--cached",type=Path)
    args = parser.parse_args()
    days = read(args.summary)["days"]
    root = args.summary.parent
    points = read(args.cached) if args.cached else boundaries(root,args.first,date.fromisoformat(days[-1]["date"]))
    require(points[0]["before"]==args.first.isoformat() and points[-1]["before"]==
            (date.fromisoformat(days[-1]["date"])+timedelta(days=1)).isoformat(), "wrong range")
    put(root/"counters.json", compare(points,days))
