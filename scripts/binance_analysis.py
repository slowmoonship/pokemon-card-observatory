"""Build a private aggregate preview from the frozen, verified catalogue.

This command is offline and keeps outputs separate from the Pages builder.
"""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import json
from math import comb, sqrt
from pathlib import Path
import random
import sqlite3
import statistics

from ledger import ROOT


def imbalance(probabilities, k):
    if not probabilities or k < 2:
        return None
    if k < len(probabilities) or sum(probabilities) != 1 or min(probabilities) < 0:
        raise ValueError("invalid species distribution")
    baseline = Fraction(1, k)
    distance = sum(abs(p - baseline) for p in probabilities) + (k - len(probabilities)) * baseline
    return float(50 * distance / (1 - baseline))


def quantile(sorted_values, point):
    offset = Fraction(point, 100) * (len(sorted_values) - 1)
    left = int(offset)
    right = min(left + 1, len(sorted_values) - 1)
    return float(sorted_values[left] + (sorted_values[right] - sorted_values[left]) * (offset - left))


def histogram(values, edges):
    rows = [{"from": lo, "to": hi, "count": 0} for lo, hi in zip(edges, edges[1:] + [None])]
    for value in values:
        for row in reversed(rows):
            if value >= row["from"]:
                row["count"] += 1
                break
        else:
            raise ValueError("value falls below histogram floor")
    return rows


def describe(values):
    if not values:
        return None
    values = sorted(values)
    return {
        "count": len(values), "min": values[0], "max": values[-1],
        "mean": statistics.mean(values),
        "quantiles": {q: quantile(values, q) for q in (10, 25, 50, 75, 90, 95)},
        "histogram": histogram(values, [0, 5000, 10000, 15000, 25000, 50000, 100000]),
        "top8Share": sum(values[-8:]) / sum(values) if sum(values) else None,
    }


def book_risk(totals, principal):
    """Conditional shortfall in cents and 95% Wilson interval for simulation error only."""
    if not totals:
        return None
    losses = [principal - total for total in totals if total < principal]
    n = len(totals)
    p = (n - len(losses)) / n
    z = 1.959963984540054
    center = n*p + z*z/2
    radius = z*sqrt(n*p*(1-p) + z*z/4)
    return {"thresholdShare": p,
            "meanShortfall": statistics.mean(losses) if losses else None,
            "mc95": [max(0, (center-radius)/(n+z*z)), min(1, (center+radius)/(n+z*z))]}


def experiment(values, upper, draws, seed, trials=20000, threshold=None):
    if len(values) < draws:
        return None
    size = len(values)
    if not 0 <= upper <= size or draws < 1:
        raise ValueError("invalid draw experiment")
    rng = random.Random(seed)
    totals = sorted(sum(rng.sample(values, draws)) for _ in range(trials))
    mean = draws * statistics.mean(values)
    variance = draws * statistics.pvariance(values) * (size - draws) / (size - 1) if size > 1 else 0
    sample_mean = statistics.mean(totals)
    if abs(sample_mean - mean) > 6 * sqrt(variance / trials):
        raise ValueError("simulation mean disagrees with finite-population formula")
    stride = max(100, (((totals[-1] - totals[0]) // 10 + 99) // 100) * 100)
    edges = list(range(totals[0] // stride * stride, totals[-1] + 1, stride))
    return {
        "mean": mean, "sd": sqrt(variance),
        "quantiles": {q: quantile(totals, q) for q in (5, 25, 50, 75, 95)},
        "histogram": histogram(totals, edges), "trials": trials,
        **(book_risk(totals, draws * threshold)
           if threshold is not None else {}),
        "upperHit": 1 - comb(size - upper, draws) / comb(size, draws),
    }


def species_distribution(rows, mapping, registry):
    mapped = defaultdict(list)
    weights = defaultdict(Fraction)
    for row in rows:
        species = mapping[(row["set_id"], row["asset_id"])]
        for dex in species:
            mapped[dex].append(row)
            weights[dex] += Fraction(1, len(species))
    identified = int(sum(weights.values()))
    probabilities = sorted((weight / identified for weight in weights.values()), reverse=True)
    stats = {}
    for dex, occurrences in mapped.items():
        values = [row["reference_usd_cents"] for row in occurrences if row["reference_usd_cents"] is not None]
        stats[dex] = {
            "id": dex, "names": registry[dex],
            "share": float(weights[dex] / identified),
            "count": len(occurrences), "appearance": len(occurrences) / len(rows),
            "assets": len({row["asset_id"] for row in occurrences}),
            "versions": len({row["printing_id"] for row in occurrences if row["printing_id"]}),
            "values": describe(values),
            "cards": sorted({row["group"] for row in occurrences if row["group"] is not None}),
        }
    return {
        "species": sorted(stats.values(), key=lambda item: (-item["share"], item["id"])),
        "identified": identified, "unknown": len(rows) - identified,
        "fixedK": len(registry), "observedK": len(mapped),
        "fixedPdi": imbalance(probabilities, len(registry)),
        "observedPdi": imbalance(probabilities, len(mapped)),
        "top10Share": float(sum(probabilities[:10])) if identified else None,
        "effectiveSpecies": float(1 / sum(p * p for p in probabilities)) if identified else None,
    }


def count_cards(rows, mapping, registry, printings, image_links):
    grouped = defaultdict(list)
    for row in rows:
        if row["group"] is not None:
            grouped[row["group"]].append(row)
    result = []
    for key, occurrences in sorted(grouped.items()):
        row = occurrences[0]
        printing = printings[row["printing_id"]]
        values = sorted(o["reference_usd_cents"] for o in occurrences if o["reference_usd_cents"] is not None)
        dex_ids = sorted({dex for o in occurrences for dex in mapping[(o["set_id"], o["asset_id"])]})
        sources = json.loads(printing["sources_json"])
        source = image_links.get(printing["id"], {}).get("sourcePage")
        if not source:
            source = next((url for url in sources if url.startswith("https://www.pokemon-card.com/")), None)
        result.append({
            "key": key, "printing": printing["id"],
            "name": next(iter(json.loads(printing["catalogue_names_json"]).values()), row["source_title"]),
            "names": json.loads(printing["catalogue_names_json"]), "title": row["source_title"],
            "series": printing["series_name"], "number": printing["card_number"],
            "year": printing["release_year"], "language": printing["language"],
            "grade": " ".join(str(row[k]) for k in ("issuer", "grade", "grade_label") if row[k] is not None),
            "score": row["grade"], "variant": row["physical_variant"],
            "rarity": printing["publisher_rarity"], "species": [registry[dex] for dex in dex_ids],
            "count": len(occurrences), "share": len(occurrences) / len(rows),
            "value": statistics.median(values) if values else None,
            "range": [values[0], values[-1]] if values else None,
            "source": source,
        })
    return result


def analyze(database, image_links, threshold=None, title_mapping=None):
    uri = database.resolve().as_uri() + "?mode=ro"
    catalogue = json.loads((ROOT / "web/collection-catalogue.json").read_text())
    public_pools = {pool["id"]: pool for pool in catalogue["pools"]}
    with sqlite3.connect(uri, uri=True) as db:
        db.row_factory = sqlite3.Row
        pools = [dict(row) for row in db.execute("SELECT * FROM pool ORDER BY id") if row["id"] in public_pools]
        if len(pools) != len(public_pools) or len({row["machine_id"] for row in pools}) != 1:
            raise ValueError("expected one independently verified machine and the reviewed Sets")
        registry = {row["dex"]: [row["en"], row["zh_cn"]] for row in db.execute("SELECT * FROM species")}
        printings = {row["id"]: dict(row) for row in db.execute("SELECT * FROM printing")}
        machine_id = pools[0]["machine_id"]
        placeholders = ",".join("?" for _ in pools)
        scope = (machine_id, *public_pools)
        rows = [dict(row) for row in db.execute(f"""
            SELECT o.set_id, o.asset_id, o.tier, o.reference_usd_cents, o.checkout_id, o.draw_rank,
                   o.source_title, o.issuer, o.grade, o.grade_label, a.printing_id, a.physical_variant
            FROM occurrence o JOIN asset a ON a.id=o.asset_id
            WHERE o.machine_id=? AND o.set_id IN ({placeholders}) ORDER BY o.set_id, o.draw_rank
        """, scope)]
        mapping = defaultdict(set)
        for row in db.execute(f"""
            SELECT set_id, asset_id, dex FROM occurrence_species
            WHERE machine_id=? AND set_id IN ({placeholders})
        """, scope):
            mapping[(row["set_id"], row["asset_id"])].add(row["dex"])

    if title_mapping:
        for row in rows:
            entry = mapping[(row["set_id"], row["asset_id"])]
            if not entry:
                entry.update(title_mapping(row["source_title"], registry))

    # Numeric group keys contain no asset or certificate identifier.
    groups = {}
    for row in rows:
        identity = tuple(row[key] for key in ("printing_id", "physical_variant", "issuer", "grade", "grade_label"))
        row["group"] = groups.setdefault(identity, len(groups)) if row["printing_id"] else None

    windows = {}
    for pool in pools:
        set_id = pool["id"]
        selected = [row for row in rows if row["set_id"] == set_id]
        verify = json.loads(pool["verification_json"])
        size = public_pools[set_id]["slots"]
        if (len(selected) != size or pool["formation_trigger_at"] != public_pools[set_id]["formed"]
                or pool["commitment"] != public_pools[set_id]["root"]
                or verify["recomputed_root"] != verify["chain_root"]
                or verify["chain_root"] != pool["commitment"]
                or verify["replay"] != {"status": "verified", "verified": size}
                or {row["draw_rank"] for row in selected} != set(range(1, size + 1))
                or len({row["asset_id"] for row in selected}) != size):
            raise ValueError(f"unverified historical set {set_id}")
    checkouts = [row["checkout_id"] for row in rows]
    if None in checkouts or len(set(checkouts)) != len(rows):
        raise ValueError("duplicated or missing draw witnesses")
    for set_id in [*public_pools, "all"]:
        selected = [r for r in rows if set_id == "all" or r["set_id"] == set_id]
        assets = {row["asset_id"] for row in selected}
        matched = {row["asset_id"] for row in selected if row["printing_id"]}
        values = [row["reference_usd_cents"] for row in selected if row["reference_usd_cents"] is not None]
        upper = sum(row["tier"] in ("A", "S") for row in selected)
        windows[set_id] = {
            "tiers": dict(sorted(Counter(r["tier"] for r in selected).items())),
            "draws": len(selected), "assets": len(assets), "matchedAssets": len(matched),
            "versions": len({row["printing_id"] for row in selected if row["printing_id"]}),
            **species_distribution(selected, mapping, registry),
            "cards": count_cards(selected, mapping, registry, printings, image_links),
            "values": describe(values),
            "experiments": {n: experiment(values, upper, n, 20261208 + set_id * 1000 + n, threshold=threshold)
                            for n in (10, 100)} if set_id != "all" and len(values) == len(selected) else {},
        }
    return {"windows": windows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqlite", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--image-registry", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(ROOT.resolve()) or output.name != "binance-research.json":
        parser.error("choose a private directory outside the repository and filename binance-research.json")
    images = json.loads(args.image_registry.read_text()) if args.image_registry else {}
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with output.open("w") as stream:
        json.dump(analyze(args.sqlite, images), stream, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
