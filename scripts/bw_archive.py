"""Manual archive of BW 128 checkouts and shared NFT flows, on BNB Chain.

Run from a private directory. Dates are inclusive, UTC. Online mode needs
requests. Filters begin with successful machine events. Unmatched counts
cover only the selected transactions. Never expose raw pages, addresses, receipts or the catalogue.
"""
import argparse
if __package__:
    from .bw_meter import post
else:
    from bw_meter import post
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import sqlite3
import time

PROXY = "0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f"
NFT = "0xf8646a3ca093e97bb404c3b25e675c0394dd5b30"
USDT = "0x55d398326f99059ff775485246999027b3197955"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
CHECKOUT = "0xd316cbf877f67321c8b602d7d52e44a8db95db232743952de19656b67ccbb419"
PACK = "0x3ae077b5fe295582972b50943e3efd4f3110d01b1aa1ec9032e56a2579b02611"
SQD = "https://portal.sqd.dev/datasets/binance-mainnet/stream"
RPC = "https://bsc-dataseed.bnbchain.org"
ARCHIVE = "https://bsc.api.pocket.network"
DEPTH = 64


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def put(path, data):
    tmp = path.with_suffix(".partial")
    raw = json.dumps(data, indent=None if path.suffix == ".gz" else 2).encode()
    tmp.write_bytes(gzip.compress(raw) if path.suffix == ".gz" else raw)
    tmp.replace(path)


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes())


def decode(log):
    topics = log["topics"]
    if log["address"] != PROXY or topics[:1] != [CHECKOUT] or topics[2:3] != [PACK]:
        return None
    raw = log["data"][2:]
    require(len(topics) == 4 and len(raw) % 64 == 0, "unknown checkout layout")
    token, offset, cost, count, *ids = [int(raw[i:i+64], 16) for i in range(0, len(raw), 64)]
    require(token == int(USDT, 16) and offset == 96 and len(ids) == count > 0
            and cost > 0 and cost % count == 0, "invalid payment")
    return topics[1], cost, ids


def timestamp(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def summarize(day, page, seen_tx, draws):
    start = timestamp(day)
    rows = page["rows"]
    lo, hi = page["lo"], page["hi"]
    require(rows, "missing archive rows")
    require(rows[0]["header"]["number"] == lo and rows[-1]["header"]["number"] == hi, "missing edge")
    cursor = lo - 1
    units, sizes, payers = Counter(), Counter(), Counter()
    buyers, logs, payments, numbers = set(), set(), [], []
    mint = burn = paid = gas = checkouts = 0
    for row in rows:
        h = row["header"]
        require(cursor < h["number"] <= hi and start <= h["timestamp"] < start + 86400, "block order or UTC")
        cursor = h["number"]
        by_tx = defaultdict(list)
        txs = {t["hash"]: t for t in row.get("transactions", [])}
        require(len(txs) == len(row.get("transactions", [])), "duplicate transaction")
        for log in row.get("logs", []):
            key = (log["transactionHash"], log["logIndex"])
            require(key not in logs, "duplicate log")
            logs.add(key)
            by_tx[key[0]].append(log)
            t = log["topics"]
            if log["address"] == NFT and t[:1] == [TRANSFER]:
                require(len(t) == 4, "NFT transfer layout")
                mint += int(t[1], 16) == 0
                burn += int(t[2], 16) == 0
        for txid, items in by_tx.items():
            events = [x for log in items if (x := decode(log))]
            if not events:
                continue
            require(txid not in seen_tx, "duplicate payment")
            seen_tx.add(txid)
            tx = txs[txid]
            require(tx["status"] == 1, "failed transaction")
            incoming, expected = Counter(), Counter()
            for log in items:
                t = log["topics"]
                if log["address"] == USDT and t[:1] == [TRANSFER] and int(t[2], 16) == int(PROXY, 16):
                    incoming[t[1]] += int(log["data"], 16)
            batch = []
            for buyer, cost, ids in events:
                expected[buyer] += cost
                buyers.add(buyer)
                paid += cost
                checkouts += 1
                unit = cost // len(ids)
                units[str(unit)] += len(ids)
                for i in ids:
                    require(i not in draws, "duplicate draw")
                    draws[i] = (h["hash"], unit, txid)
                batch.extend(ids)
            require(incoming == expected, "unmatched checkout or payment")
            numbers.extend(batch)
            sizes[len(batch)] += 1
            gas += int(tx["gasUsed"], 16) * int(tx["effectiveGasPrice"], 16)
            same = any(int(b, 16) == int(tx["from"], 16) for b in expected)
            payers["same" if same else "different"] += 1
            payments.append([txid, cursor, batch, len(events)])
    require(not numbers or max(numbers) - min(numbers) + 1 == len(numbers), "draw gap")
    n = len(payments)
    stats = dict(date=day, firstBlock=lo, lastBlock=hi, transactions=n, draws=len(numbers),
                 checkouts=checkouts, buyers=len(buyers), batches=sizes, batchTransactions=n-sizes[1],
                 averageDraws=len(numbers)/n if n else None, unitPrices=units, gasPayer=payers,
                 usdtWei=str(paid), gasWei=str(gas), mint=mint, burn=burn, platformFee=None,
                 redeemed=None, unmatchedTransfers=0, unmatchedCheckouts=0,
                 firstId=min(numbers, default=None), lastId=max(numbers, default=None))
    return stats, payments


def request(url, payload):
    import requests
    for i in range(9):
        retry = 0
        time.sleep(.4)
        try:
            r = post(url, json=payload, timeout=35)
            if r.status_code in (400, 401, 403):
                raise ValueError(f"{url} {r.status_code}")
            retry = r.headers.get("Retry-After", "")
            retry = int(retry) if retry.isdecimal() else 0
            if r.status_code in (429, 529):
                raise RuntimeError(f'{url} paused after HTTP {r.status_code}, Retry-After {retry}')
            r.raise_for_status()
            if url == SQD:
                rows = [json.loads(line) for line in r.content.splitlines() if line]
                if rows:
                    return rows
            elif (v := r.json().get("result")) is not None:
                return v
        except (requests.RequestException, json.JSONDecodeError):
            pass
        if i < 8:
            time.sleep(max(retry, min(30, 2 ** i)))
    raise RuntimeError(f"{url} unavailable, retry the same command")


def rpc(method, args, url=RPC):
    return request(url, dict(jsonrpc="2.0", id=1, method=method, params=args))


def block(n):
    return rpc("eth_getBlockByNumber", [hex(n), False])


def edge(ts, head):
    lo, hi = 1, head - DEPTH
    require(int(block(hi)["timestamp"], 16) >= ts, "insufficient confirmations")
    while lo < hi:
        mid = (lo + hi) // 2
        if int(block(mid)["timestamp"], 16) < ts:
            lo = mid + 1
        else:
            hi = mid
    return lo


def query(lo, hi):
    fields = {k: {field: True for field in cols.split()} for k, cols in (
        ("block", "number hash timestamp"),
        ("log", "address topics data transactionIndex logIndex transactionHash"),
        ("transaction", "hash gasUsed effectiveGasPrice from to status"))}
    filters = [dict(address=[PROXY], topic0=[CHECKOUT], topic2=[PACK], transaction=True, transactionLogs=True),
               dict(address=[NFT], topic0=[TRANSFER])]
    return request(SQD, dict(type="evm", fromBlock=lo, toBlock=hi, logs=filters, fields=fields))


def collect(root, lo, hi, anchor):
    folder = root / f"{lo}-{hi}-{anchor}"
    folder.mkdir(exist_ok=True)
    cursor, rows = lo, []
    while cursor <= hi:
        path = folder / f"{cursor}.gz"
        batch = read(path) if path.exists() else query(cursor, hi)
        require(isinstance(batch, list) and batch, "empty archive response")
        end = batch[-1]["header"]["number"]
        require(cursor == batch[0]["header"]["number"] <= end <= hi, "invalid pagination")
        if end == hi:
            require(batch[-1]["header"]["hash"] == anchor, "chain changed")
        if not path.exists():
            put(path, batch)
        cursor = end + 1
        rows.extend(batch)
    return dict(lo=lo, hi=hi, rows=rows)


def load_day(root, day, head):
    path = root / (day + ".json.gz")
    page = read(path) if path.exists() else None
    if head is None:
        if page is None:
            raise FileNotFoundError(path)
        return page
    if page:
        require(head - page["hi"] >= DEPTH, "insufficient confirmations")
        last = page["rows"][-1]["header"]
        if last["hash"] == block(page["hi"])["hash"]:
            return page
    lo, hi = edge(timestamp(day), head), edge(timestamp(day)+86400, head) - 1
    page = collect(root, lo, hi, block(hi)["hash"])
    put(path, page)
    return page


def verify(root, day, page, payments, online):
    anchor = page["rows"][-1]["header"]["hash"]
    path = root / (day + ".qa.json")
    if path.exists() and (qa := read(path))["anchor"] == anchor:
        return qa
    require(online, "missing or stale QA")
    lo, hi = page["lo"], page["hi"]
    blocks = [block(n) for n in (lo-1, lo, hi, hi+1)]
    times = [int(b["timestamp"], 16) for b in blocks]
    start = timestamp(day)
    require(times[0] < start <= times[1] <= times[2] < start+86400 <= times[3], "UTC boundary")
    require(blocks[1]["hash"] == page["rows"][0]["header"]["hash"]
            and blocks[2]["hash"] == anchor, "reorg")
    samples = []
    if payments:
        for tx, n, ids, count in (payments[0], max(payments, key=lambda x: len(x[2])), payments[-1]):
            receipt = rpc("eth_getTransactionReceipt", [tx])
            require(receipt["status"] == "0x1" and int(receipt["blockNumber"], 16) == n, "receipt")
            decoded = [x for l in receipt["logs"] if (x := decode(l))]
            require(len(decoded) == count and [i for d in decoded for i in d[2]] == ids, "receipt ids")
            source = next(row for row in page["rows"] if row["header"]["number"] == n)
            original = next(t for t in source["transactions"] if t["hash"] == tx)
            require(receipt["blockHash"] == source["header"]["hash"], "receipt block")
            for field in ("gasUsed", "effectiveGasPrice", "from"):
                require(receipt[field] == original[field], field)
            original_logs = [(l["address"], l["topics"], l["data"]) for l in source["logs"]
                             if l["transactionHash"] == tx]
            require(original_logs == [(l["address"], l["topics"], l["data"]) for l in receipt["logs"]],
                    "receipt logs")
            samples.append(tx)
    supply = [int(rpc("eth_call", [dict(to=NFT, data="0x18160ddd"), hex(n)], ARCHIVE), 16)
              for n in (lo-1, hi)]
    qa = dict(times=times, receipts=samples, anchor=anchor, supply=supply)
    put(path, qa)
    return qa


def pair_witnesses(catalogue, draws):
    coverage = defaultdict(Counter)
    seen = set()
    with sqlite3.connect(catalogue.resolve().as_uri() + "?mode=ro", uri=True) as db:
        for sid, idx, raw in db.execute("SELECT set_id, checkout_id, draw_witness_json FROM occurrence"):
            require(idx not in seen, "duplicate witness")
            seen.add(idx)
            if idx in draws:
                witness = json.loads(raw)
                anchor, unit, tx = draws[idx]
                require(witness["checkoutId"] == idx and witness["blockHash"].lower() == anchor, "witness")
                coverage[sid][str(unit)] += 1
    return coverage


def archive(root, first, last, online=False, catalogue=None):
    require(first <= last and last < datetime.now(timezone.utc).date(), "incomplete date range")
    root.mkdir(exist_ok=True, parents=True)
    head = int(rpc("eth_blockNumber", []), 16) if online else None
    txs, draws, days, previous_id = set(), {}, [], None
    for offset in range((last-first).days + 1):
        day = (first+timedelta(days=offset)).isoformat()
        page = load_day(root, day, head)
        stats, payments = summarize(day, page, txs, draws)
        qa = verify(root, day, page, payments, online)
        opening, closing = qa["supply"]
        require(closing-opening == stats["mint"]-stats["burn"], "supply reconciliation")
        stats.update(openSupply=opening, closeSupply=closing)
        if days:
            require(days[-1]["closeSupply"] == opening and days[-1]["lastBlock"] + 1 == page["lo"], "gap")
        if stats["draws"]:
            require(previous_id is None or previous_id+1 == stats["firstId"], "nonconsecutive ids")
            previous_id = stats["lastId"]
        days.append(stats)
    output = dict(days=days, nextBlock=days[-1]["lastBlock"]+1, anchor=qa["anchor"],
                  confirmations=DEPTH, scope="Successful BW checkout transactions only")
    if catalogue:
        output["sets"] = pair_witnesses(catalogue, draws)
    path = root / "summary.json"
    old = read(path)["days"] if path.exists() else []
    current = json.loads(json.dumps(days))
    put(root / "diff.json", dict(addedOrChanged=[d["date"] for d in current if d not in old],
                                 removedOrChanged=[d["date"] for d in old if d not in current]))
    put(path, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("first", type=date.fromisoformat)
    parser.add_argument("last", type=date.fromisoformat)
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--catalogue", type=Path)
    archive(**vars(parser.parse_args()))
