"""Build Pages exclusively from reviewed static files and validated public facts."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from collections import Counter
from datetime import date, datetime, timezone
import re
from urllib.parse import urlsplit
import sys
from ledger import CONTRACTS, ROOT, export, load, validate
sys.path.insert(0, str(Path(__file__).resolve().parent / "multi_pack"))
import core_state

SPECIES_ART = (
    25, 6, 151, 150, 133, 134, 135, 136, 196, 197, 470, 471, 700, 249, 250, 384, 382, 383, 94, 129, 130,
)
PUBLIC_FILES = (
    "index.html", "archive.html", "binance.css", "binance.js", "history.mjs", "binance-statistics.json", "methodology.html", "styles.css", "app.js", "social.js", "datasets.js",
    "species.js", "illustrations.js", "cohort.js", "collection.js", "collection-catalogue.json",
    "core.css", "core.js", "core-packs.json", "core-species.json", "core-global.json", "core-wallets.json",
)
CORE_DATA_FILES = ("core-packs.json", "core-species.json", "core-global.json", "core-wallets.json")
ART = (
    "assets/research-pond.webp",
    "assets/study-room.webp", "assets/collection-room.webp", "assets/archive-room.webp",
    "assets/slowbro-pond.webp", "assets/slowbro-desk.webp", "assets/slowbro-album.webp",
    "assets/slowbro-fishing.webp", "assets/slowbro-sleep.webp", "assets/slowbro-mark.webp",
    *(f"assets/species/{species_id}.webp" for species_id in SPECIES_ART),
)
COHORT_SUFFIXES = {".json", ".csv", ".md", ".txt", ".parquet"}


COLLECTION_SOURCE_PATHS = {
    "www.pokemon-card.com": ("/card-search/", "/info/", "/products/", "/ex/"),
    "www.pokemon.co.jp": ("/ex/sv/",),
    "assets.pokemon.com": ("/assets/cms2/pdf/trading-card-game/checklist/",),
    "www.pokemon.com": ("/static-assets/content-assets/cms2/pdf/trading-card-game/checklist/",),
    "www.fanaticscollect.com": ("/weekly/",),
}


def validate_collection(catalogue):
    """Allow only the reviewed editorial schema and approved publication granularity."""
    def require(condition):
        if not condition:
            raise ValueError("collection catalogue exceeds the reviewed publication schema")

    def text(value):
        return isinstance(value, str) and bool(value.strip()) and not re.search(r"/cert/|https?://|\d{8,}", value)

    def pair(value):
        return isinstance(value, list) and len(value) == 2 and all(map(text, value))

    require(set(catalogue) == {"species", "cards", "pools"})
    require([row["id"] for row in catalogue["species"]] == [25, 150, 6, 80])
    for row in catalogue["species"]:
        require(set(row) == {"id", "names", "ja", "type", "story"})
        require(text(row["ja"]) and all(pair(row[key]) for key in ("names", "type", "story")))

    pool_sizes = {156: 308, 157: 383, 158: 287}
    require([row["id"] for row in catalogue["pools"]] == list(pool_sizes))
    for row in catalogue["pools"]:
        require(set(row) == {"id", "slots", "formed", "root", "pairedArPercent", "upperTierPercent"})
        require(row["slots"] == pool_sizes[row["id"]] and datetime.fromisoformat(row["formed"]).utcoffset() is not None)
        require(re.fullmatch(r"0x[0-9a-f]{64}", row["root"]))
        for percent in [row["pairedArPercent"], *row["upperTierPercent"]]:
            require(type(percent) is int and 0 <= percent <= 100)
        require(len(row["upperTierPercent"]) == 2)

    fields = {"id", "dex", "names", "ja", "language", "series", "code", "number", "year",
              "form", "rarity", "story", "sources", "seenIn"}
    require(Counter(card["dex"] for card in catalogue["cards"]) == {25: 4, 150: 2, 6: 3})
    require(len({card["id"] for card in catalogue["cards"]}) == len(catalogue["cards"]))
    for card in catalogue["cards"]:
        require(fields <= set(card) <= fields | {"related", "date"})
        require(re.fullmatch(r"[a-z0-9-]+", card["id"]) and card["language"] in {"en", "ja"})
        require(all(pair(card[key]) for key in ("names", "series", "form", "story")))
        require(all(text(card[key]) for key in ("code", "number")))
        require(all(card[key] is None or text(card[key]) for key in ("ja", "rarity")))
        require(type(card["year"]) is int and 1996 <= card["year"] <= 2100)
        if "date" in card:
            require(date.fromisoformat(card["date"]).year == card["year"])
        if "related" in card:
            require(card["related"] == [["Zekrom", "捷克罗姆", 644]] and card["id"] == "pikachu-zekrom")
        require(0 < len(card["seenIn"]) <= 3 and set(card["seenIn"]) <= set(pool_sizes))
        require(card["sources"])
        for en, zh, href in card["sources"]:
            url = urlsplit(href)
            paths = COLLECTION_SOURCE_PATHS.get(url.netloc, ())
            require(text(en) and text(zh) and url.scheme == "https" and url.path.startswith(paths))
            require(not url.query and not url.fragment and not re.search(r"/cert/|\.(?:jpg|png|webp)$", url.path))


def copy_tree(source_name, destination):
    source = ROOT / "web" / source_name
    copied = []
    if not source.exists():
        return copied
    for path in sorted(item for item in source.rglob("*") if item.is_file()):
        if path.name != "SHA256SUMS" and (path.suffix.lower() not in COHORT_SUFFIXES or "private" in path.parts):
            raise ValueError(f"unexpected {source_name} artifact")
        relative = Path(source_name) / path.relative_to(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        copied.append(relative.as_posix())
    return copied


def copy_cohort(destination):
    return [*copy_tree("cohort", destination), *copy_tree("activity", destination)]


def copy_core_assets(destination):
    copied = []
    for folder in ("assets/cards", "assets/packs"):
        source = ROOT / "web" / folder
        if not source.is_dir():
            raise ValueError(f"missing core asset directory {folder}")
        for path in sorted(item for item in source.iterdir() if item.is_file()):
            if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".svg"}:
                raise ValueError(f"unexpected core asset {path.name}")
            target = destination / folder / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            copied.append(f"{folder}/{path.name}")
    return copied


def validate_core_product(destination):
    for name in CORE_DATA_FILES:
        raw = (destination / name).read_text()
        if "/home/" in raw or "file://" in raw:
            raise ValueError(f"local absolute path in {name}")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"bad {name}")
    packs = json.loads((destination / "core-packs.json").read_text())
    core = {p["key"]: p for p in packs["packs"]}
    if set(core) != {"bronze", "silver", "gold", "lucky", "storm"}:
        raise ValueError("unexpected core pack set")
    if [p["binance_name"] for p in sorted(packs["packs"], key=lambda x: x["price_usdt"])] != ["Bronze", "Silver", "Gold", "Lucky", "Storm"]:
        raise ValueError("bad core pack order")
    for pack in packs["packs"]:
        asset = pack["pack_image"]["asset"]
        if not asset.startswith("assets/") or not (destination / asset).is_file():
            raise ValueError(f"missing pack image {asset}")
        if not isinstance(pack["rankings"]["binance"]["top5"], list) or len(pack["rankings"]["binance"]["top5"]) != 5:
            raise ValueError("bad top5")
        if len(pack["rankings"]["binance"]["top10"]) != 10 or len(pack["rankings"]["historical"]["top10"]) != 10:
            raise ValueError("bad top10")
        for group in (pack["rankings"]["binance"]["top10"], pack["rankings"]["historical"]["top10"], pack["rankings"]["high_value"]["top10"], pack["rankings"]["low_value"]["top10"]):
            for card in group:
                img = card.get("image")
                if not img or not img.startswith("assets/") or not (destination / img).is_file():
                    raise ValueError(f"missing card image {img}")
        if not isinstance(pack.get("first_hour"), dict):
            raise ValueError("missing buyback model for " + pack["key"])
    species = json.loads((destination / "core-species.json").read_text())
    if len(species.get("packs", [])) != 5 or not species.get("species"):
        raise ValueError("bad species projection")
    for src in species["species"]:
        portrait = src.get("portrait")
        if portrait and (not portrait.startswith("assets/") or not (destination / portrait).is_file()):
            raise ValueError(f"missing portrait {portrait}")
    glob = json.loads((destination / "core-global.json").read_text())
    if len(glob.get("packs", [])) != 5 or not glob.get("daily"):
        raise ValueError("bad global projection")
    if sum(p["binance_draws"] for p in glob["packs"]) != glob["totals"]["binance_draws"]:
        raise ValueError("global totals mismatch")
    overview_problems = []
    core_state.validate_wallet_pnl_overview(glob.get("wallet_pnl_overview"), overview_problems)
    if overview_problems:
        raise ValueError("invalid wallet_pnl_overview: " + "; ".join(overview_problems[:10]))
    for fname, doc in (("core-packs.json", packs), ("core-species.json", species), ("core-global.json", glob)):
        pub_problems = core_state._validate_public_value(doc, fname)
        if pub_problems:
            raise ValueError(f"sensitive field in {fname}: " + "; ".join(pub_problems[:10]))
    wallets = json.loads((destination / "core-wallets.json").read_text())
    wallet_problems = core_state.validate_wallets_document(wallets, packs)
    if wallet_problems:
        raise ValueError("invalid core-wallets.json: " + "; ".join(wallet_problems[:10]))
    if wallets.get("dates") != packs.get("dates") or wallets.get("data_version") != packs.get("data_version"):
        raise ValueError("core-wallets version/date mismatch")
    for rel in ("core.js", "core.css", "index.html"):
        if "/home/alex" in (destination / rel).read_text():
            raise ValueError(f"local absolute path in {rel}")


def prepare(state_file, destination, binance_ref=None, core_state_dir=None, core_state_sha=None):
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Pages output must be a fresh directory")
    core_manifest = None
    core_summary = None
    if core_state_dir:
        core_state_dir = Path(core_state_dir)
        core_summary = core_state.verify_state_dir(core_state_dir, expected_sha=core_state_sha or None)
        core_manifest = load(core_state_dir / "manifest.json")
    state = validate(load(state_file), load(ROOT / "config/cohort.json"))
    species = load(ROOT / "config/species.json")
    keys = {"id", "en", "zh", "generation", "group", "eevee_family"}
    if len(species) != 21 or len({row["id"] for row in species}) != len(species):
        raise ValueError("unexpected focus registry")
    for row in species:
        if set(row) != keys or row["group"] not in {"ordinary","legendary","mythical"}:
            raise ValueError("unexpected species payload")
    validate_collection(load(ROOT / "web/collection-catalogue.json"))
    # Approval covers this projection only. Any change requires a fresh field review.
    digest = hashlib.sha256((ROOT / "web/binance-statistics.json").read_bytes()).hexdigest()
    if digest != "544805f7e83fe505df01db49ea8cefbee3858cfc6cbee649ff0357d7beb7c4b7":
        raise ValueError("unreviewed Binance statistics")
    for name in PUBLIC_FILES:
        if core_manifest and name in CORE_DATA_FILES:
            continue
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "web" / name, path)
    if core_manifest:
        for name in CORE_DATA_FILES:
            shutil.copyfile(core_state_dir / name, destination / name)
    player = ROOT/'web/player.json'
    if hashlib.sha256(player.read_bytes()).hexdigest() != "6c1afec61b28362181f661a86b48372a999f2e0de69c220ac64978313a7922b2":
        raise ValueError("unexpected player projection")
    stats = load(destination/'binance-statistics.json')
    projection = load(player)
    if binance_ref:
        from bw_public import from_git, verify
        manifest, (stats, projection) = verify(from_git(binance_ref))
        print("Verified Binance", manifest["through"], manifest["version"])
    stats.update(projection)
    faces = load(ROOT/'config/faces.json')
    portraits = load(ROOT/'config/portraits.json')
    extras = set()
    for folder, records in [('dex', portraits), ('faces', faces)]:
        for key, entry in records.items():
            digest = entry['sha256']
            if not re.fullmatch('[a-f0-9]{64}', digest) or (folder == 'dex' and not key.isdecimal()):
                raise ValueError('bad artwork id')
            file = key+'.png' if folder == 'dex' else digest+Path(entry['url']).suffix
            if Path(file).suffix not in ('.png','.webp','.avif'):
                raise ValueError('bad artwork type')
            name = 'assets/'+folder+'/'+file
            if hashlib.sha256((ROOT/'web'/name).read_bytes()).hexdigest() != digest:
                raise ValueError('artwork checksum mismatch')
            extras.add(name)
            entry['src'] = './'+name
    stats['portraits'] = {key: entry['src'] for key,entry in portraits.items()}
    for w in stats['windows'].values():
        if w['asOf'] != stats['days'][-1]['date']:
            raise ValueError('stale species snapshot')
        for card in w['cards']:
            face = faces.get(card['printing'])
            if face:
                card['source'] = card['source'] or face['page']
                card['face'] = {k: face[k] for k in ('src','page','artist','width','height')}
    (destination/'binance-statistics.json').write_text(json.dumps(stats, ensure_ascii=False, separators=(",", ":")))
    for name in (*ART, *extras):
        (destination/name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/'web'/name, destination/name)
    extras.update(ART)
    for name in ('bw_faces.js','bw_faces.css'):
        shutil.copyfile(ROOT/'scripts'/name, destination/name)
        extras.add(name)
    export(state, destination / "data", species)
    shutil.copyfile(ROOT / "docs/POKEAPI-LICENSE.md", destination / "POKEAPI-LICENSE.md")
    shutil.copyfile(ROOT / "docs/binance-v1.md", destination / "BINANCE-METHODS.md")
    shutil.copyfile(ROOT / "docs/renaiss-publication.md", destination / "renaiss-publication.md")
    if core_manifest:
        core_assets = []
        for rel in sorted((f["path"] for f in core_manifest.get("files", []))):
            if not rel.startswith("assets/"):
                continue
            src = core_state_dir / rel
            if not src.is_file():
                raise ValueError(f"missing state asset {rel}")
            target = destination / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)
            core_assets.append(rel)
        # Verify core JSON versions and date consistency with the pinned state manifest.
        docs = {name: load(destination / name) for name in CORE_DATA_FILES}
        if len({d.get("data_version") for d in docs.values()}) != 1 or docs["core-packs.json"].get("data_version") != core_manifest.get("data_version"):
            raise ValueError("core data versions do not match pinned state manifest")
        if docs["core-packs.json"].get("dates") != core_manifest.get("dates"):
            raise ValueError("core dates do not match pinned state manifest")
        build_meta = {
            "schema_version": "1.0",
            "state_component": core_manifest.get("component"),
            "data_version": core_manifest["data_version"],
            "state_sha": core_state_sha or None,
            "dates": core_manifest["dates"],
            "core_files_sha256": {name: hashlib.sha256((destination / name).read_bytes()).hexdigest() for name in CORE_DATA_FILES},
            "website_build_generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "site_published_at": None,
            "publication_note": "Candidate/site build preparation only; actual Pages publication time is recorded by the deployment environment, not by this file.",
        }
        (destination / "core-state-build.json").write_text(json.dumps(build_meta, ensure_ascii=False, indent=1))
    else:
        core_assets = copy_core_assets(destination)
    copied = copy_cohort(destination)
    allowed = {*PUBLIC_FILES, *extras, *core_assets, "POKEAPI-LICENSE.md", "BINANCE-METHODS.md", "renaiss-publication.md", *copied} | {f"data/{key}.json" for key in CONTRACTS}
    if core_manifest:
        allowed.add("core-state-build.json")
    if {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()} != allowed:
        raise ValueError("unexpected deployment artifact")
    validate_core_product(destination)
    if core_manifest:
        # Verify every copied state asset still hashes to the manifest value.
        for f in core_manifest.get("files", []):
            rel = f["path"]
            if rel.startswith("assets/"):
                if hashlib.sha256((destination / rel).read_bytes()).hexdigest() != f["sha256"]:
                    raise ValueError(f"state asset hash changed during build: {rel}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, default=ROOT / "config/seed.json")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--binance-ref")
    parser.add_argument("--core-state-dir", type=Path)
    parser.add_argument("--core-state-sha")
    options = parser.parse_args()
    prepare(options.state, options.out, options.binance_ref, options.core_state_dir, options.core_state_sha)
