"""Join reviewed private card draws to verified redemption requests by NFT."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path

from bw_assets import NFT, VAULT, address, require, vault_activity
from prepare import ROOT


def read(file):
    return json.loads(file.read_text())


def attach(cards, assets, fx):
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
    return data


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("cards","assets","fx","destination"):
        parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    if args.destination.resolve().is_relative_to(ROOT):
        parser.error("private output must stay outside the checkout")
    result=attach(args.cards,args.assets,args.fx)
    args.destination.mkdir(parents=True,exist_ok=True)
    path=args.destination/"binance-research.json"
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(result,ensure_ascii=False))
    temp.replace(path)
