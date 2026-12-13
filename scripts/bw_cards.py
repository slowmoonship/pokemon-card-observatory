"""Offline enrichment of the three verified Sets. Outputs are private, outside Pages."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import statistics

from binance_analysis import ROOT, analyze

CHECKOUT = "0xd316cbf877f67321c8b602d7d52e44a8db95db232743952de19656b67ccbb419"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
USDT = "0x55d398326f99059ff775485246999027b3197955"
WEI = 10 ** 18


# Exact reviewed Fair title aliases. No fuzzy search or edition inference.
TITLES = {
    "Metagross Delta Species": (376, "Metagross"), "Glaceon Vmax-Hyper": (471, "Glaceon"),
    "Garchomp C LV.X": (445, "Garchomp"), "Mischievous Pichu": (172, "Pichu"),
    "Pikachu in Batik Shirt": (25, "Pikachu"), "Sr Calyrex VMAX": (898, "Calyrex"),
    "Bronzor": (436, "Bronzor"), "Galarian Articuno V": (144, "Articuno")
}


def title_species(title, registry):
    match = re.fullmatch(r"#\S+ (.+)", title or "")
    if not match or match[1] not in TITLES:
        return set()
    dex, name = TITLES[match[1]]
    if registry[dex][0] != name:
        raise ValueError("unexpected species identifier")
    return {dex}


def payment_index(blocks, machine, proxy):
    """Join successful Checkout to the same buyer's USDT debit in the same transaction."""
    by_id = {}
    for block in blocks:
        header = block["header"]
        txs = {tx["hash"]: tx for tx in block.get("transactions", [])}
        receipts = defaultdict(list)
        for log in block.get("logs", []):
            receipts[log["transactionHash"]].append(log)
        for tx, logs in receipts.items():
            purchases, debits = {}, Counter()
            for event in logs:
                topics, data = event["topics"], event["data"]
                if event["address"] == USDT and topics[0] == TRANSFER and int(topics[2], 16) == int(proxy, 16):
                    debits[topics[1]] += int(data, 16)
                if event["address"] != proxy or topics[0] != CHECKOUT or topics[2] != machine:
                    continue
                if len(data) % 64 != 2 or txs[tx]["status"] != 1:
                    raise ValueError("invalid checkout")
                currency, offset, amount, count, *ids = [int(data[i:i+64], 16) for i in range(2, len(data), 64)]
                if (currency != int(USDT, 16) or offset != 96 or count != len(ids)
                        or not count or len(topics) != 4 or amount != 128 * WEI * count or purchases):
                    raise ValueError("unexpected checkout format or price")
                purchases[topics[1]] = (amount, ids)
            for buyer, (cost, ids) in purchases.items():
                if debits != {buyer: cost}:
                    raise ValueError("USDT transfer mismatch")
                for checkout in ids:
                    if checkout in by_id:
                        raise ValueError("duplicate paid draw")
                    by_id[checkout] = (header["hash"], tx, header["timestamp"], cost // len(ids))
    return by_id


def face(card, row):
    """Only a personal on-screen API reference. No image files enter either build."""
    if (row.get("id") != card["printing"] or row.get("type") != "catalogue face"
            or row.get("apiStatus") != 200 or not row.get("decoded")
            or any(row.get(k) != card[k] for k in ("language", "series", "number", "name", "year"))
            or card["grade"] not in row.get("historicalGrades", [])
            or not all(row.get("catalogueChecks", {}).get(k) is True for k in ("language", "name", "number", "set"))):
        return None
    url = row.get("secondaryImage") or row["originalImage"]
    match = re.fullmatch(r"https://assets\.tcgdex\.net/(ja|en)/[A-Za-z0-9]+/([A-Za-z0-9.]+)/(\d+)/high\.webp", url)
    if not match:
        return None
    language, expansion, local = match.groups()
    if (language == card["language"] and int(local) == int(card["number"].split("/")[0])
            and row["api"] == f"https://api.tcgdex.net/v2/{language}/cards/{expansion}-{local}"):
        return url


def book(values, costs, experiments):
    """USD reference versus nominal dollar parity. No timestamp or FX inference."""
    if not values or len(costs) != len(values) or set(costs) != {128 * WEI}:
        raise ValueError("incomplete or variable pricing")
    cost = 12800
    return {"costCents": cost, "ratio": statistics.mean(values) / cost,
            "probabilities": {1: sum(v >= cost for v in values) / len(values),
                              **{n: exp["thresholdShare"] for n, exp in experiments.items()}}}


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    tmp.replace(path)


def record_history(path, observations):
    """Idempotent, append-only observations. Unknown print variants cannot form a series."""
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS history(
          digest TEXT PRIMARY KEY, kind TEXT NOT NULL, observed TEXT, effective TEXT,
          printing TEXT, language TEXT, variant TEXT, issuer TEXT, grade INTEGER,
          series TEXT, payload TEXT NOT NULL)""")
        for item in observations:
            payload = json.dumps(item, sort_keys=True, ensure_ascii=False)
            dims = [item.get(key) for key in ("printing_id", "language", "variant", "issuer", "grade")]
            scope = [item["kind"], *dims, item.get("currency"), item.get("venue"), item.get("includes_buyer_premium")]
            series = json.dumps(scope) if all(dims) and item.get("effective") else None
            db.execute("INSERT OR IGNORE INTO history VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (hashlib.sha256(payload.encode()).hexdigest(), item["kind"], item.get("observed_on"),
                        item.get("effective"), *dims, series, payload))
        return dict(db.execute("SELECT kind, count(*) FROM history GROUP BY kind"))


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def check_snapshot(current, tokens, block):
    newer = int(current["number"], 16)
    owners = current["owners"]
    if (newer <= block or not re.fullmatch("0x[0-9a-f]{64}", current["hash"])
            or (tokens != set(owners) and len(owners) != int(current.get("totalSupply", -1)))
            or not all(0 < int(v, 16) < 2**160 for v in owners.values())):
        raise ValueError("expected newer complete sample or full owner snapshot")
    return newer, tokens & owners.keys()


def enrich(database, archive, output, latest=None):
    registry = json.loads((archive / "card-image-registry.json").read_text())
    data = analyze(database, registry, threshold=12800, title_mapping=title_species)
    snapshot = json.loads((archive / "owners.json").read_text())
    with sqlite3.connect(database.resolve().as_uri()+"?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        machine, proxy = db.execute("SELECT id, proxy FROM machine WHERE channel_id='binance-wallet' AND chain_id=56").fetchone()
        rows = [dict(r) for r in db.execute("""
            SELECT o.set_id, o.checkout_id, o.draw_witness_json, o.reference_usd_cents, o.reference_at, o.source_title,
                   o.observed_at, p.archived_at, a.token_id, a.contract, a.printing_id, a.physical_variant,
                   o.issuer, o.grade, o.grade_label, t.language
            FROM occurrence o JOIN asset a ON a.id=o.asset_id
            JOIN pool p ON (o.set_id=p.id AND o.machine_id=p.machine_id)
            LEFT JOIN printing t ON a.printing_id=t.id
            WHERE o.machine_id=? ORDER BY o.set_id, o.draw_rank""", (machine,)) if r["set_id"] in data["windows"]]
        species = defaultdict(set)
        for sid, token, dex in db.execute("""
                SELECT set_id, token_id, dex FROM occurrence_species s JOIN asset a ON a.id=s.asset_id
                WHERE s.machine_id=?""", (machine,)):
            species[sid, token].add(dex)
        names = {r[0]: (r[1], r[2]) for r in db.execute("SELECT dex, en, zh_cn FROM species")}
        history = []
        for details, language in db.execute("""
                SELECT details_json, language FROM external_evidence e JOIN printing p ON e.printing_id=p.id
                WHERE e.kind IN ('comparable_sale','grader_population_snapshot')"""):
            item = json.loads(details)
            if item["caveat"].startswith("First Edition holo."):
                item["variant"] = "First Edition holo"
            history.append(dict(item, language=language, effective=item.get("sale_date")))

    def blocks():
        for path in sorted(archive.glob("????-??-??.json.gz")):
            with gzip.open(path) as stream:
                yield from json.load(stream)["rows"]

    payments = payment_index(blocks(), machine, proxy)
    block = int(snapshot["number"], 16)
    tokens = {r["token_id"] for r in rows}
    if (tokens != set(snapshot["owners"]) or not all(int(v, 16) for v in snapshot["owners"].values())
            or {r["contract"] for r in rows} != {"0xf8646a3ca093e97bb404c3b25e675c0394dd5b30"}):
        raise ValueError("owner snapshot coverage mismatch")
    observed, mapped_assets, additions = set(), set(), []
    for row in rows:
        token, idx = row["token_id"], row["checkout_id"]
        dex = species[row["set_id"], token]
        if not dex:
            extra = title_species(row["source_title"], names)
            if extra:
                dex.update(extra)
                additions.append(idx)
        row["dex"] = sorted(dex)
        if dex:
            mapped_assets.add(token)
        row["basis"] = ("reviewed Fair title and species registry" if idx in additions else
                        "frozen occurrence_species" if dex else "no approved species match, may include non-Pokémon cards")
        proof = json.loads(row.pop("draw_witness_json"))
        blockhash, tx, timestamp, price = payments[idx]
        if proof["checkoutId"] != idx or blockhash.lower() != proof["blockHash"].lower():
            raise ValueError("witness does not match payment")
        row.update(paid_at=iso(timestamp), tx=tx, usdt_wei=str(price))
        identity = dict(printing_id=row["printing_id"], language=row["language"], variant=row["physical_variant"],
                        issuer=row["issuer"], grade=row["grade"], grade_label=row["grade_label"],
                        token=token, contract=row["contract"])
        history.append(dict(identity, kind="reference", currency="USD", amount_minor=row["reference_usd_cents"],
                            checkout=idx, effective=row["reference_at"], observed_on=row["observed_at"] or row["archived_at"]))
        if token not in observed:
            observed.add(token)
            history.append(dict(identity, kind="owner", owner=snapshot["owners"][token], block=block,
                                blockHash=snapshot["hash"], observed_on=iso(int(snapshot["timestamp"], 16))))

    held, changes = tokens, None
    if latest:
        current = json.loads(latest.read_text())
        block, held = check_snapshot(current, tokens, block)
        changes = sum(current["owners"][token] != snapshot["owners"][token] for token in held)
        time = iso(int(current["timestamp"], 16)) if current.get("timestamp") else None
        for prior in list(history):
            if prior["kind"] == "owner":
                history.append(dict(prior, block=block, blockHash=current["hash"],
                                    owner=current["owners"].get(prior["token"]), observed_on=time))

    faces, ranked, study = set(), set(), {}
    for sid, window in data["windows"].items():
        sample = [r for r in rows if sid == "all" or r["set_id"] == sid]
        if sid != "all":
            window["book"] = book([r["reference_usd_cents"] for r in sample],
                                  [int(r["usdt_wei"]) for r in sample], window["experiments"])
        by_dex = defaultdict(set)
        for row in sample:
            for dex in species[row["set_id"], row["token_id"]]:
                by_dex[dex].add(row["token_id"])
        for item in window["species"]:
            item["held"] = len(by_dex[item["id"]] & held)
        window["ownerBlock"] = block
        if (sum(bool(r["dex"]) for r in sample) != window["identified"]
                or len(sample) != window["draws"] or len(by_dex) != window["observedK"]
                or any(len(by_dex[c["id"]]) != c["assets"] for c in window["species"])):
            raise ValueError("independent species count mismatch")
        for card in window["cards"]:
            source = face(card, registry[card["printing"]])
            if source:
                card["referenceFace"] = source
                faces.add(card["printing"])
        for metric in ("count", "value"):
            for sign in (1, -1):
                ranked.update(c["printing"] for c in sorted(window["cards"],
                              key=lambda c: (sign*c[metric], c["key"]))[:10])
        study[sid] = {k: window[k] for k in ("draws", "assets", "identified", "matchedAssets", "versions",
                      "fixedPdi", "observedPdi", "effectiveSpecies", "top10Share", "values", "experiments", "book")
                      if k in window}

    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    audit = dict(paidDraws=len(payments), matched=len(rows), speciesAssets=len(mapped_assets),
                 titleMatches=len(additions), ownerChanges=changes,
                 ownerBlock=block, held=len(held), eligibleLocalFaces=len(faces), ranked=len(ranked), rankedFaces=len(ranked & faces),
                 referenceTimes=sum(r["reference_at"] is not None for r in rows),
                 history=record_history(output/"history.sqlite", history), windows=study)
    write_json(output/"audit.json", audit)
    write_json(output/"draws.json", rows)
    write_json(output/"binance-research.json", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("archive", type=Path, help="Verified daily chain files, image registry and owner snapshot")
    parser.add_argument("output", type=Path)
    parser.add_argument("--latest", type=Path, help="newer complete owner snapshot from bw_assets")
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT.resolve()):
        parser.error("private directory required outside the repository")
    os.umask(0o077)
    enrich(args.database, args.archive, args.output, args.latest)
