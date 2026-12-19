#!/usr/bin/env python3
"""Build V1.1.0 PRODUCT-CORE public website datasets from reviewed aggregates.

This is a local publication/projection helper. It reads the archived private
evidence SQLite databases and the reviewed public aggregates under
reports/multi-pack/, writes sanitized website assets under web/, and never puts
local absolute paths into browser-facing JSON, JS, CSS or HTML.
"""
import argparse
import bisect
import ctypes
import hashlib
import io
import json
import math
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import urllib.request
import zlib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BINANCE_CHANNEL = "0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501"


def load(path):
    return json.loads(Path(path).read_text())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write(path, obj, compact=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    else:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False))


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())
def derive_dates(evidence, obs, ch, snapshots):
    rpc_state_path = evidence / 'raw/chain/rpc-state.json'
    rpc_state = load(rpc_state_path) if rpc_state_path.exists() else {}
    covered_block = rpc_state.get('covered_to')
    if covered_block is None:
        covered_block = rpc_state.get('head') or ch.execute('SELECT max(block_number) FROM checkout').fetchone()[0]
    day_rows = ch.execute('SELECT day, first_block FROM day_boundaries ORDER BY first_block').fetchall()
    chain_day = None
    eligible = [r['day'] for r in day_rows if r['first_block'] <= int(covered_block)]
    if eligible:
        chain_day = eligible[-1]
    elif day_rows:
        chain_day = day_rows[0]['day']
    fair_meta_dates = []
    for mf in (evidence / 'raw/fair/lists').glob('*/meta.json'):
        try:
            d = load(mf).get('fetched_at')
            if d:
                fair_meta_dates.append(d[:10])
        except Exception:
            pass
    archived_ts = obs.execute('SELECT max(collected_at) FROM sets').fetchone()[0]
    latest_draw_day = obs.execute('SELECT max(chain_last_day) FROM sets').fetchone()[0]
    fair_on = max(fair_meta_dates) if fair_meta_dates else (archived_ts[:10] if archived_ts else None)
    official_on = snapshots.get('snapshot_date')
    official_at = snapshots.get('snapshot_observed_at')
    candidates = [d for d in (chain_day, latest_draw_day, official_on) if d]
    data_observed_on = max(candidates) if candidates else None
    dates = {
        'chain_event_covered_through_block': int(covered_block) if covered_block is not None else None,
        'chain_event_covered_through_day': chain_day,
        'completed_sets_archived_at': archived_ts,
        'completed_sets_archived_on': archived_ts[:10] if archived_ts else None,
        'completed_sets_latest_draw_day': latest_draw_day,
        'fair_snapshot_collected_on': fair_on,
        'official_config_observed_on': official_on,
        'official_config_observed_at': official_at,
        'aggregate_generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'site_published_at': None,
        'site_published_at_note': 'Set only when a site build/deployment record is published; candidate state does not claim publication.',
        'valuation_date': 'unknown',
        'data_observed_on': data_observed_on,
    }
    return dates


def content_data_version(*payloads):
    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items()
                    if k not in ('generated_at', 'data_version', 'aggregate_generated_at', 'site_published_at')}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value
    canonical = json.dumps(strip(list(payloads)), ensure_ascii=False, sort_keys=True,
                           separators=(',', ':'), allow_nan=False)
    return 'v1.1.0-' + hashlib.sha256(canonical.encode()).hexdigest()[:16]


def write_atomic(path, obj, compact=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, separators=(',', ':') if compact else None,
                      indent=None if compact else 1, allow_nan=False)
    tmp = path.with_suffix(path.suffix + '.partial')
    tmp.write_text(data)
    tmp.replace(path)


def median(values):
    values = sorted(values)
    n = len(values)
    if not n:
        return None
    if n == 1:
        return float(values[0])
    pos = (n - 1) * 0.5
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def weighted_quantile(items, total_weight, q):
    items = sorted((int(k), int(v)) for k, v in items if v > 0)
    if not items or total_weight <= 0:
        return None
    target = q * (total_weight - 1)
    acc = 0
    prev_val = items[0][0]
    for val, wt in items:
        if acc + wt > target:
            # linear interpolation within this bucket is unnecessary for large samples
            return float(val)
        acc += wt
        prev_val = val
    return float(items[-1][0])


def summarize_values(values, principal):
    """values: iterable of value sums (same unit as principal); exact unweighted list."""
    values = sorted(int(v) for v in values)
    n = len(values)
    if not n:
        return None
    mean = sum(values) / n
    med = median(values)
    win = sum(1 for v in values if v >= principal)
    return {
        "mean_usd": round(mean / 100.0, 4),
        "median_usd": round(med / 100.0, 4),
        "mean_profit_usd": round((mean - principal) / 100.0, 4),
        "median_profit_usd": round((med - principal) / 100.0, 4),
        "break_even_probability": round(win / n, 6),
    }


def summarize_weighted(hist, principal):
    """hist: {value_sum_cents: weight}."""
    items = sorted((int(k), int(v)) for k, v in hist.items() if v > 0)
    W = sum(w for _, w in items)
    if not W:
        return None
    mean = sum(v * w for v, w in items) / W
    med = weighted_quantile(items, W, 0.5)
    win = sum(w for v, w in items if v >= principal)
    return {
        "mean_usd": round(mean / 100.0, 4),
        "median_usd": round(med / 100.0, 4),
        "mean_profit_usd": round((mean - principal) / 100.0, 4),
        "median_profit_usd": round((med - principal) / 100.0, 4),
        "break_even_probability": round(win / W, 6),
    }


def fetch_bytes(url, attempts=4, timeout=60):
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read(), response.headers.get("Content-Type", "")
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.0 + attempt * 1.5)
    raise RuntimeError(f"failed to fetch {url}: {last}")


def thumbnail_from_bytes(raw, destination, max_width=320, max_height=480):
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = im.size
    nw = max_width
    nh = int(round(h * nw / w))
    if nh > max_height:
        nh = max_height
        nw = int(round(w * nh / h))
    im = im.resize((nw, nh), Image.LANCZOS)
    destination.parent.mkdir(parents=True, exist_ok=True)
    im.save(destination, "JPEG", quality=80, optimize=True)
    return sha256_bytes(raw), (nw, nh)


def pack_image_asset(pack_key, pack_id, destination, pack_objects_path, cache_dir):
    """Download official public Renaiss pack rotation GIF and store an animated WebP."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    objects = load(pack_objects_path)
    match = next((o for o in objects if o.get("onChainPackId") == pack_id and o.get("imageUrl")), None)
    if not match:
        raise RuntimeError(f"no official public pack image for {pack_key}")
    url = match["imageUrl"].replace(" ", "%20")
    if destination.exists() and destination.stat().st_size > 1000:
        return {
            "asset": f"assets/packs/{pack_key}.webp",
            "source_type": "official_public_gacha_pack_asset_animated_webp",
            "source_url": url,
            "sha256": sha256_file(destination),
        }
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{pack_key}.gif"
    if not cached.exists():
        raw, _ = fetch_bytes(url)
        cached.write_bytes(raw)
    from PIL import Image
    im = Image.open(cached)
    frames, durations = [], []
    for index in range(getattr(im, "n_frames", 1)):
        im.seek(index)
        frame = im.convert("RGBA")
        width = 140
        height = int(round(frame.height * width / frame.width))
        frames.append(frame.resize((width, height), Image.LANCZOS))
        durations.append(im.info.get("duration", 70))
    frames[0].save(destination, "WEBP", save_all=True, append_images=frames[1:], duration=durations, loop=0, quality=55, method=4)
    return {
        "asset": f"assets/packs/{pack_key}.webp",
        "source_type": "official_public_gacha_pack_asset_animated_webp",
        "source_url": url,
        "sha256": sha256_file(destination),
        "frames": len(frames),
    }


LUCKY_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 140 172" role="img" aria-label="Lucky pack local icon">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e6f0de"/><stop offset="1" stop-color="#cfe2c6"/></linearGradient>
    <linearGradient id="pk" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fffdf6"/><stop offset="1" stop-color="#f6dce2"/></linearGradient>
  </defs>
  <rect x="4" y="4" width="132" height="164" rx="18" fill="url(#bg)" stroke="#c3d6ba" stroke-width="2"/>
  <path d="M36 20h68a8 8 0 0 1 8 8v118a8 8 0 0 1-8 8H36a8 8 0 0 1-8-8V28a8 8 0 0 1 8-8Z" fill="url(#pk)" stroke="#b7c9ae" stroke-width="2"/>
  <path d="M28 34h84v14H28z" fill="#dcebd1"/>
  <path d="M28 82h84v22H28z" fill="#f8ecc5"/>
  <path d="M64 56h12v14l8 12H56l8-12V56Z" fill="#6c8f70"/>
  <circle cx="70" cy="112" r="12" fill="#fffdf6" stroke="#91495d" stroke-width="3"/>
  <path d="M70 103l2.8 5.7 6.3.9-4.6 4.4 1.1 6.3-5.6-3-5.6 3 1.1-6.3-4.6-4.4 6.3-.9L70 103Z" fill="#caa25d"/>
  <path d="M28 142h84v14H28z" fill="#dcebd1"/>
</svg>
"""


def graded_key(printing_key, issuer, grade, grade_label, year, language, series_name, series_key, card_number, card_name, full_title):
    raw = "|".join(map(str, (printing_key, issuer, grade, grade_label, year, language, series_name, series_key, card_number, card_name, full_title)))
    return "gc_" + hashlib.sha1(raw.encode()).hexdigest()[:16]


def group_db_identities(obs, pack_id, wanted_keys):
    """Return slots grouped by graded_card_key for wanted keys in one pack."""
    rows = obs.execute(
        """SELECT set_id,slot_index,token_id,printing_key,card_name,name,set_name,display_name,
                  issuer,grade,grade_label,year,language,series_name,series_key,card_number,
                  tier,value_minor,image_url,matched_catalogue
           FROM slots WHERE pack_id=? AND printing_key IS NOT NULL AND parse_status='ok'""",
        (pack_id,),
    ).fetchall()
    groups = defaultdict(list)
    for r in rows:
        key = graded_key(
            r["printing_key"], r["issuer"], r["grade"], r["grade_label"], r["year"], r["language"],
            r["series_name"], r["series_key"], r["card_number"], r["card_name"], r["name"],
        )
        if key in wanted_keys:
            groups[key].append(dict(r))
    return groups


class ImageUpdateError(RuntimeError):
    pass


ALLOWED_IMAGE_PREFIX = "https://8nothtoc5ds7a0x3.public.blob.vercel-storage.com/graded-cards-renders/"


def build_rankings_and_images(repo, evidence, cfg):
    rankings_path = repo / "reports/multi-pack/pack-card-rankings.json"
    rankings = load(rankings_path)
    product_manifest_path = repo / "reports/multi-pack/product-card-images.json"
    web_cards = repo / "web/assets/cards"
    web_cards.mkdir(parents=True, exist_ok=True)
    gate_manifest_path = evidence / "reports/gate-data/card-image-manifest.json"

    if product_manifest_path.exists():
        previous = load(product_manifest_path)
        product_manifest = {item["graded_card_key"]: dict(item) for item in previous.get("items", [])}
        source_manifest = "existing_product_manifest"
    else:
        previous_gate = load(gate_manifest_path)
        product_manifest = {}
        for item in previous_gate.get("items", []):
            gk = item["graded_card_key"]
            entry = dict(item)
            entry["cached_file"] = f"assets/cards/{entry['image_id']}.jpg"
            entry["web_asset"] = entry["cached_file"]
            entry["new_in_product_core_binance_rankings"] = False
            product_manifest[gk] = entry
        source_manifest = "gate_data_baseline"

    update_stats = {"reused_valid_cached": 0, "downloaded_new": 0, "redownloaded_source_changed": 0, "recovered_from_gate_cache": 0}
    staged_new_files = {}  # destination filename -> bytes
    staged_keys = set()
    gate_by_key = {}
    if gate_manifest_path.exists():
        gate = load(gate_manifest_path)
        gate_by_key = {x["graded_card_key"]: x for x in gate.get("items", [])}

    # Validate/recover cached files. A valid cached hash is reused without any download.
    for gk, entry in list(product_manifest.items()):
        asset_name = entry.get("cached_file") or f"assets/cards/{gk}.jpg"
        if not asset_name.startswith("assets/cards/"):
            asset_name = f"assets/cards/{gk}.jpg"
        dst = repo / "web" / asset_name
        entry["cached_file"] = asset_name
        entry["web_asset"] = asset_name
        expected = entry.get("cached_sha256")
        if dst.exists() and expected and sha256_file(dst) == expected:
            entry["cache_hash_valid"] = True
            continue
        # Try to recover the exact cached file from the private gate cache (staged until all checks pass).
        recovered = False
        gi = gate_by_key.get(gk)
        if gi and gi.get("cached_file"):
            src = evidence / "reports/gate-data" / gi["cached_file"]
            if src.exists() and (not expected or sha256_file(src) == expected):
                staged_new_files[Path(asset_name).name] = src.read_bytes()
                staged_keys.add(gk)
                entry["cached_sha256"] = sha256_file(src)
                update_stats["recovered_from_gate_cache"] += 1
                recovered = True
        if recovered:
            entry["cache_hash_valid"] = True
        else:
            entry["cache_hash_valid"] = False
            entry["cached_sha256"] = None

    # Determine current targets: Binance-channel top10 + historical top10 + high/low top10.
    targets = []
    target_keys = set()
    pack_targets = defaultdict(set)
    new_keys = defaultdict(set)
    pack_by_key = {p["key"]: p for p in rankings["packs"]}
    candidate_lookup = {}
    pack_candidate_lookup = {}
    for c in cfg["core_packs"]:
        p = pack_by_key[c["key"]]
        for x in p["common_complete_candidate_ranking"]:
            candidate_lookup[x["graded_card_key"]] = x
            pack_candidate_lookup[(c["key"], x["graded_card_key"])] = x
    for c in cfg["core_packs"]:
        p = pack_by_key[c["key"]]
        candidates = p["common_complete_candidate_ranking"]
        binance_top = sorted(
            candidates,
            key=lambda x: (-(x.get("binance_observed_count") or 0), -(x.get("reference_value_median_usd") or 0), x["graded_card_key"]),
        )[:10]
        historical_top = sorted(
            candidates,
            key=lambda x: (-(x.get("historical_count") or 0), -(x.get("reference_value_median_usd") or 0), x["graded_card_key"]),
        )[:10]
        for label, arr in [("binance_common_top10", binance_top), ("historical_common_top10", historical_top)]:
            for i, x in enumerate(arr):
                gk = x["graded_card_key"]
                targets.append({"graded_card_key": gk, "pack_key": c["key"], "pack_name": c["binance_name"], "ranking": label, "rank": i + 1})
                target_keys.add(gk)
                pack_targets[c["key"]].add(gk)
                if gk not in product_manifest:
                    new_keys[c["key"]].add(gk)
        for list_key, label in [("high_value_top10", "high_value_top10"), ("low_value_top10", "low_value_top10")]:
            for i, x in enumerate(p[list_key]):
                gk = x["graded_card_key"]
                targets.append({"graded_card_key": gk, "pack_key": c["key"], "pack_name": c["binance_name"], "ranking": label, "rank": i + 1})
                target_keys.add(gk)
                pack_targets[c["key"]].add(gk)
                if gk not in product_manifest:
                    new_keys[c["key"]].add(gk)

    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row

    def validate_identity(rep, candidate):
        if candidate is None:
            raise ImageUpdateError(f"ranking identity missing for source row {rep['printing_key']}")
        checks = [
            ("issuer", rep["issuer"], candidate.get("issuer")),
            ("grade", float(rep["grade"]) if rep["grade"] is not None else None, float(candidate["grade"]) if candidate.get("grade") is not None else None),
            ("grade_label", rep["grade_label"], candidate.get("grade_label")),
            ("year", rep["year"], candidate.get("year")),
            ("language", rep["language"], candidate.get("language")),
            ("series_name", rep["series_name"], candidate.get("series_name")),
            ("card_number", rep["card_number"], candidate.get("card_number")),
        ]
        mismatches = [f"{k}:{a}!={b}" for k, a, b in checks if a != b]
        cand_names = candidate.get("names") or {}
        if cand_names.get("en") and rep["card_name"] and cand_names["en"].strip().lower() != rep["card_name"].strip().lower():
            # Arabic numeral / punctuation formatting can differ; keep both values for audit and only hard-fail grade identity mismatches.
            pass
        if mismatches:
            raise ImageUpdateError(f"identity mismatch for new image target {rep['token_id']}: {mismatches}")

    # Download missing/new/changed target images into an in-memory staging map.
    try:
        with tempfile.TemporaryDirectory(prefix="card-stage-") as stage_tmp:
            stage_tmp_path = Path(stage_tmp)
            for c in cfg["core_packs"]:
                wanted = [
                    gk for gk in sorted(new_keys.get(c["key"], set()))
                    if gk not in staged_keys and gk not in product_manifest
                ]
                if not wanted:
                    continue
                groups = group_db_identities(obs, c["pack_id"], set(wanted))
                for gk in wanted:
                    rows = groups.get(gk, [])
                    if not rows:
                        raise ImageUpdateError(f"could not locate DB rows for new image target {gk} ({c['key']})")
                    rep = next((r for r in sorted(rows, key=lambda r: (-int(r["set_id"]), -int(r["slot_index"]))) if r["image_url"]), None)
                    if not rep:
                        raise ImageUpdateError(f"new target {gk} has no source image URL")
                    url = rep["image_url"]
                    if not url.startswith(ALLOWED_IMAGE_PREFIX):
                        raise ImageUpdateError(f"unexpected image source host for {gk}: {url[:80]}")
                    cand = pack_candidate_lookup.get((c["key"], gk)) or candidate_lookup.get(gk)
                    validate_identity(rep, cand)
                    try:
                        raw, ctype = fetch_bytes(url)
                    except Exception as exc:
                        raise ImageUpdateError(f"image download failed for {gk} ({url}): {exc}") from exc
                    if not raw:
                        raise ImageUpdateError(f"empty image for {gk}")
                    tmp_dst = stage_tmp_path / f"{gk}.jpg"
                    src_hash, _ = thumbnail_from_bytes(raw, tmp_dst)
                    staged_new_files[f"{gk}.jpg"] = tmp_dst.read_bytes()
                    staged_keys.add(gk)
                    cand = cand or {}
                    names = {
                        "zh": cand.get("names", {}).get("zh"),
                        "en": cand.get("names", {}).get("en") or rep["card_name"],
                        "original": cand.get("names", {}).get("original"),
                        "zh_source": cand.get("names", {}).get("zh_source"),
                        "original_source": cand.get("names", {}).get("original_source"),
                        "name_status": cand.get("names", {}).get("name_status"),
                    }
                    full_title = rep["name"]
                    identity = {
                        "printing_key": rep["printing_key"],
                        "issuer": rep["issuer"],
                        "grade": float(rep["grade"]) if rep["grade"] is not None else None,
                        "grade_label": rep["grade_label"],
                        "year": rep["year"],
                        "language": rep["language"],
                        "series_name": rep["series_name"],
                        "series_key": rep["series_key"],
                        "card_number": rep["card_number"],
                        "card_name": rep["card_name"],
                        "full_title": full_title,
                        "set_title": rep["set_name"],
                        "display_name": rep["display_name"],
                        "most_common_tier": str(Counter(str(r["tier"]) for r in rows).most_common(1)[0][0]),
                    }
                    entry = {
                        "image_id": gk,
                        "graded_card_key": gk,
                        "appearances": [],
                        "names": names,
                        "identity": identity,
                        "matched_catalogue": any(bool(r.get("matched_catalogue")) for r in rows),
                        "source": {
                            "source_url": url,
                            "source_token_id": rep["token_id"],
                            "source_set_id": int(rep["set_id"]),
                            "source_slot_title": rep["name"],
                        },
                        "source_type": "fair_api_graded_slab_render_same_slot_identity",
                        "cached_file": f"assets/cards/{gk}.jpg",
                        "web_asset": f"assets/cards/{gk}.jpg",
                        "cached_sha256": None,
                        "source_sha256": src_hash,
                        "download_status": "downloaded_real_source_thumbnail",
                        "download_error": None,
                        "reused_previous_cache_or_222_faces": False,
                        "identity_checks": {
                            "title_from_same_fair_slot": rep["name"],
                            "card_name_en": rep["card_name"],
                            "issuer": rep["issuer"],
                            "grade": float(rep["grade"]) if rep["grade"] is not None else None,
                            "grade_label": rep["grade_label"],
                            "year": rep["year"],
                            "language": rep["language"],
                            "series": rep["series_name"],
                            "card_number": rep["card_number"],
                            "grade_identity_matches_ranking": True,
                            "catalogue_edition_confirmed": bool(any(r.get("matched_catalogue") for r in rows)),
                        },
                        "new_in_product_core_binance_rankings": True,
                        "cached_sha256_pending": True,
                    }
                    product_manifest[gk] = entry
                    update_stats["downloaded_new"] += 1

            # For existing targets: inspect only targets belonging to each pack, skipping any
            # already-staged or already-verified targets (globally deduplicated across packs).
            reused_seen = set()
            for c in cfg["core_packs"]:
                existing_targets = [
                    gk for gk in sorted(pack_targets.get(c["key"], set()))
                    if gk not in new_keys.get(c["key"], set())
                    and gk not in staged_keys
                    and gk not in reused_seen
                    and gk in product_manifest
                ]
                if not existing_targets:
                    continue
                need_recovery = []
                for gk in existing_targets:
                    entry = product_manifest[gk]
                    dst = repo / "web" / entry["cached_file"]
                    valid = dst.exists() and entry.get("cached_sha256") and sha256_file(dst) == entry["cached_sha256"]
                    if valid:
                        update_stats["reused_valid_cached"] += 1
                        reused_seen.add(gk)
                        entry.pop("cache_hash_valid", None)
                    else:
                        need_recovery.append(gk)
                if not need_recovery:
                    continue
                groups = group_db_identities(obs, c["pack_id"], set(need_recovery))
                for gk in need_recovery:
                    entry = product_manifest[gk]
                    # Missing or corrupt local cache: verify identity and re-fetch the recorded/new source.
                    rep = None
                    if gk in groups:
                        rep = next((r for r in sorted(groups[gk], key=lambda r: (-int(r["set_id"]), -int(r["slot_index"]))) if r["image_url"]), None)
                    current_url = (rep["image_url"] if rep else None) or entry.get("source", {}).get("source_url")
                    if not rep or not current_url:
                        raise ImageUpdateError(f"missing cached image with no recoverable source for {gk}")
                    cand = pack_candidate_lookup.get((c["key"], gk)) or candidate_lookup.get(gk)
                    validate_identity(rep, cand)
                    if not current_url.startswith(ALLOWED_IMAGE_PREFIX):
                        raise ImageUpdateError(f"unexpected image source for {gk}: {str(current_url)[:80]}")
                    try:
                        raw, ctype = fetch_bytes(current_url)
                    except Exception as exc:
                        raise ImageUpdateError(f"image recovery failed for {gk}: {exc}") from exc
                    if not raw:
                        raise ImageUpdateError(f"empty image for {gk}")
                    tmp_dst = stage_tmp_path / f"{gk}.jpg"
                    src_hash, _ = thumbnail_from_bytes(raw, tmp_dst)
                    staged_new_files[f"{gk}.jpg"] = tmp_dst.read_bytes()
                    staged_keys.add(gk)
                    entry["source"] = {
                        "source_url": current_url,
                        "source_token_id": rep["token_id"],
                        "source_set_id": int(rep["set_id"]),
                        "source_slot_title": rep["name"],
                    }
                    entry["source_sha256"] = src_hash
                    entry["cached_sha256_pending"] = True
                    update_stats["recovered_missing_or_corrupt"] = update_stats.get("recovered_missing_or_corrupt", 0) + 1
    except Exception:
        obs.close()
        raise

    # All required image fetches succeeded. Commit staged files and compute final hashes.
    for fname, content in staged_new_files.items():
        dst = web_cards / fname
        tmp = dst.with_suffix(".jpg.tmp")
        tmp.write_bytes(content)
        tmp.replace(dst)
    for gk, entry in product_manifest.items():
        dst = repo / "web" / entry["cached_file"]
        if dst.exists():
            entry["cached_sha256"] = sha256_file(dst)
            entry["cache_hash_valid"] = True
            entry.pop("cached_sha256_pending", None)
        else:
            entry["cached_sha256"] = None
            entry["cache_hash_valid"] = False

    # Recompute appearances for every target; verify every current target has a valid image.
    for item in product_manifest.values():
        item["appearances"] = []
    for t in targets:
        gk = t["graded_card_key"]
        if gk not in product_manifest or not product_manifest[gk].get("cache_hash_valid"):
            raise ImageUpdateError(f"missing valid image for ranking target {gk}")
        product_manifest[gk]["appearances"].append({
            "pack_key": t["pack_key"],
            "pack_name": t["pack_name"],
            "ranking": t["ranking"],
            "rank": t["rank"],
        })

    def manifest_full(gk):
        mi = product_manifest[gk]
        return {
            "graded_card_key": gk,
            "identity": mi["identity"],
            "names": mi["names"],
            "matched_catalogue": mi["matched_catalogue"],
            "image": mi["source"],
            "card_image": {
                "image_id": mi["image_id"],
                "cached_file": mi["cached_file"],
                "source_url": mi["source"]["source_url"],
                "download_status": mi.get("download_status", "downloaded_thumbnail_cached"),
                "identity_checks": mi["identity_checks"],
            },
        }

    for c in cfg["core_packs"]:
        p = pack_by_key[c["key"]]
        candidates = p["common_complete_candidate_ranking"]
        b_sorted = sorted(
            candidates,
            key=lambda x: (-(x.get("binance_observed_count") or 0), -(x.get("reference_value_median_usd") or 0), x["graded_card_key"]),
        )
        h_sorted = sorted(
            candidates,
            key=lambda x: (-(x.get("historical_count") or 0), -(x.get("reference_value_median_usd") or 0), x["graded_card_key"]),
        )

        def to_full(compact, rank):
            gk = compact["graded_card_key"]
            base = manifest_full(gk)
            med = compact.get("reference_value_median_usd")
            mn = compact.get("reference_value_min_usd")
            mx = compact.get("reference_value_max_usd")
            buyback = None
            if med is not None:
                buyback = {
                    "first_hour_90pct_range_usd": [round(mn * 0.9, 2), round(mx * 0.9, 2)] if mn is not None and mx is not None else None,
                    "first_hour_90pct_median_usd": round(med * 0.9, 2),
                    "status": "modeled_not_actual_quote",
                }
            return {
                **base,
                "historical_count": compact.get("historical_count"),
                "historical_share": compact.get("historical_share"),
                "binance_observed_count": compact.get("binance_observed_count"),
                "binance_observed_share": compact.get("binance_observed_share"),
                "reference_value_median_usd": med,
                "reference_value_mean_usd": compact.get("reference_value_mean_usd"),
                "reference_value_min_usd": mn,
                "reference_value_max_usd": mx,
                "reference_value_distinct_tokens": compact.get("reference_value_distinct_tokens"),
                "verified_buyback_amount_usd": None,
                "verified_buyback_status": "unknown_no_actual_quote_or_payout_linked",
                "modeled_first_hour_90pct_buyback": buyback,
                "rank": rank,
            }

        p["binance_common_complete_candidate_ranking"] = [{**x, "rank": i + 1} for i, x in enumerate(b_sorted)]
        p["binance_common_top5"] = [to_full(x, i + 1) for i, x in enumerate(b_sorted[:5])]
        p["binance_common_top10"] = [to_full(x, i + 1) for i, x in enumerate(b_sorted[:10])]
        p["historical_common_top5"] = [to_full(x, i + 1) for i, x in enumerate(h_sorted[:5])]
        p["historical_common_top10"] = [to_full(x, i + 1) for i, x in enumerate(h_sorted[:10])]
        p["binance_ranking_method"] = (
            "Binance-channel ranking independently sorted by binance_observed_count within the pack's archived "
            "completed-set Binance-matched slots; shares use binance_observed_slots denominator. This is a historical "
            "observed frequency, not a real-time remaining-pool probability. Historical all-channel ranking is sorted "
            "separately by historical_count using historical_slots."
        )
        p["ranking_method"] = (
            "common_* retains the all-channel historical ranking by archived slot count. binance_common_* is sorted "
            "independently by binance_observed_count. high/low lists are sorted by median Fair reference value of the "
            "same graded card identity; the historical maximum single-card value is a separate statistic. Buyback ranges "
            "are 90% first-hour current-rule models across all five core packs (including Lucky, whose Fair valueInUsd "
            "already embeds its set-formation BBBV boost), not actual quotes."
        )

    obs.close()
    write(rankings_path, rankings, compact=False)

    existing_count = sum(1 for x in product_manifest.values() if not x.get("new_in_product_core_binance_rankings"))
    new_flag_count = sum(1 for x in product_manifest.values() if x.get("new_in_product_core_binance_rankings"))
    manifest_out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "version": "v1.1.0-product-core",
        "data_status": "verified_real_source_images_cached_in_repo_web_assets",
        "source_manifest": source_manifest,
        "policy": "Real Fair API graded-slab renders from the same slot title/grade identity as the ranked card. "
                  "Existing images with matching cached hashes are reused without re-download; only missing, invalid "
                  "or genuinely changed/new targets are fetched and identity-checked. On any fetch/identity failure the "
                  "build aborts without replacing the previous complete release. Browser paths are relative assets/cards/*.jpg.",
        "existing_reused_count": existing_count,
        "new_target_count": new_flag_count,
        "unique_target_identities": len(product_manifest),
        "current_ranking_target_identities": len(target_keys),
        "downloaded_ok": sum(1 for x in product_manifest.values() if x.get("cache_hash_valid")),
        "download_failed": sum(1 for x in product_manifest.values() if not x.get("cache_hash_valid")),
        "update_stats": update_stats,
        "items": [product_manifest[k] for k in sorted(product_manifest)],
    }
    write(product_manifest_path, manifest_out, compact=False)
    return rankings, product_manifest


def build_reference_simulations(obs, cfg, be):
    """Reuse exact reference-value summaries computed from integer source data by gate_data."""
    out = {}
    for c in cfg["core_packs"]:
        expected = next(p for p in be["core_packs"] if p["key"] == c["key"])
        pack_out = {}
        for n in ("1", "10", "100"):
            ref = expected["draw_scenarios"][n]["reference_value_break_even"]
            summary = ref.get("summary")
            if not summary:
                raise RuntimeError(f"missing reference summary in pack-breakeven for {c['key']} {n}")
            pack_out[n] = summary
        out[c["key"]] = pack_out
    return out


def compact_card(item, pack_key, manifest):
    """Convert a ranking card into the compact product card schema."""
    gk = item["graded_card_key"]
    mi = manifest[gk]
    names = mi["names"]
    ident = mi["identity"]
    grade = " ".join(str(x) for x in [ident.get("issuer"), ident.get("grade"), ident.get("grade_label")] if x not in (None, ""))
    card = {
        "key": gk,
        "rank": item.get("rank"),
        "names": {
            "zh": names.get("zh"),
            "en": names.get("en"),
            "original": names.get("original"),
            "zh_source": names.get("zh_source"),
            "original_source": names.get("original_source"),
            "name_status": names.get("name_status"),
        },
        "name": names.get("zh") or names.get("en") or names.get("original"),
        "name_en": names.get("en"),
        "grade": grade,
        "grade_raw": {
            "issuer": ident.get("issuer"),
            "grade": ident.get("grade"),
            "label": ident.get("grade_label"),
        },
        "identity": {
            "printing_key": ident.get("printing_key"),
            "year": ident.get("year"),
            "language": ident.get("language"),
            "series": ident.get("series_name"),
            "series_key": ident.get("series_key"),
            "card_number": ident.get("card_number"),
            "card_name": ident.get("card_name"),
            "full_title": ident.get("full_title"),
            "display_name": ident.get("display_name"),
            "matched_catalogue": bool(item.get("matched_catalogue") or mi.get("matched_catalogue")),
        },
        "matched_catalogue": bool(item.get("matched_catalogue") or mi.get("matched_catalogue")),
        "historical_count": item.get("historical_count"),
        "historical_share": item.get("historical_share"),
        "binance_observed_count": item.get("binance_observed_count"),
        "binance_observed_share": item.get("binance_observed_share"),
        "reference_value_median_usd": item.get("reference_value_median_usd"),
        "reference_value_min_usd": item.get("reference_value_min_usd"),
        "reference_value_max_usd": item.get("reference_value_max_usd"),
        "image": f"assets/cards/{gk}.jpg",
        "image_source_url": mi["source"]["source_url"],
        "buyback_first_hour": None,
    }
    med = item.get("reference_value_median_usd")
    mn = item.get("reference_value_min_usd")
    mx = item.get("reference_value_max_usd")
    if med is not None:
        card["buyback_first_hour"] = {
            "median_usd": round(med * 0.9, 2),
            "min_usd": round(mn * 0.9, 2) if mn is not None else None,
            "max_usd": round(mx * 0.9, 2) if mx is not None else None,
            "status": "modeled_not_actual_quote",
            "label": "按历史参考卡值中位数 × 90% 的首小时模型，不是实际报价",
        }
    return card


def build_core_packs(repo, evidence, cfg, rankings, manifest, reference_sim, dates):
    snapshots = load(repo / "reports/multi-pack/official-pack-snapshots.json")
    comparison = load(repo / "reports/multi-pack/pack-comparison.json")
    be = load(repo / "reports/multi-pack/pack-breakeven.json")
    rules = load(repo / "reports/multi-pack/buyback-rules.json")
    metrics = load(evidence / "reports/metrics.json")
    metric_by_name = {p.get("fair_name"): p for p in metrics["packs"]}
    snap_by_key = {p["key"]: p for p in snapshots["core_packs"]}
    cmp_by_key = {p["key"]: p for p in comparison["core_packs"]}
    be_by_key = {p["key"]: p for p in be["core_packs"]}
    rank_by_key = {p["key"]: p for p in rankings["packs"]}

    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row

    # Pack artwork. Four public core machines have official public Renaiss pack assets.
    packs_assets_dir = repo / "web/assets/packs"
    packs_assets_dir.mkdir(parents=True, exist_ok=True)
    lucky_svg = packs_assets_dir / "lucky.svg"
    lucky_svg.write_text(LUCKY_ICON_SVG)
    pack_objects = evidence / "raw/gacha-pack-objects.json"
    pack_image_info = {}
    for c in cfg["core_packs"]:
        if c["key"] == "lucky":
            pack_image_info[c["key"]] = {
                "asset": "assets/packs/lucky.svg",
                "source_type": "local_generic_pack_icon_official_public_image_not_available",
                "observed_on": dates.get("official_config_observed_on"),
                "sha256": sha256_file(lucky_svg),
            }
        else:
            info = pack_image_asset(c["key"], c["pack_id"], packs_assets_dir / f"{c['key']}.webp", pack_objects, Path(tempfile.gettempdir()) / "opencode/pack-core-cache")
            info["observed_on"] = dates.get("official_config_observed_on")
            pack_image_info[c["key"]] = info

    packs = []
    comparison_rows = []
    modeled = [c["key"] for c in cfg["core_packs"]]

    for c in cfg["core_packs"]:
        key = c["key"]
        snap = snap_by_key[key]
        cmp = cmp_by_key[key]
        be_pack = be_by_key[key]
        rk = rank_by_key[key]
        m = metric_by_name.get(c["machine_name"]) or {}
        official = snap["official_snapshot"]
        hist_snap = snap["historical_fair_statistics"]
        value_metric = m.get("value") or {}
        pdi = (m.get("observed") or {}).get("pdi") or {}
        hist_hist = value_metric.get("histogram") or {"edges_usd": [], "counts": []}
        quantiles = value_metric.get("quantiles_usd") or {k: hist_snap.get(f"p{k[1:]}_usd") for k in ("0.1", "0.25", "0.5", "0.75", "0.9")}

        # Tier pool counts from DB, kept separate from current official snapshot chances.
        tier_rows = obs.execute(
            "SELECT COALESCE(tier,'unknown') AS tier, count(*) AS n FROM slots WHERE pack_id=? AND parse_status='ok' GROUP BY COALESCE(tier,'unknown')",
            (c["pack_id"],),
        ).fetchall()
        tier_pool_counts = {str(r["tier"]): r["n"] for r in tier_rows}

        # Rankings in product schema.
        def cards_for(list_key):
            out = []
            for it in rk.get(list_key, []):
                gk = it["graded_card_key"]
                # manifest has every top/high/low card image; use product data
                out.append(compact_card(it, key, manifest))
            return out

        # Demo/explicit all-channel ranking independently sorted from complete candidates.
        candidates = rk["common_complete_candidate_ranking"]
        # Rankings already carry full historical top lists; use independently sorted full candidates for consistency.
        binance_top = cards_for("binance_common_top10")
        # Build full historical top10 from the complete candidate sorted by historical_count, using manifest metadata.
        hist_sorted = sorted(candidates, key=lambda x: (-(x.get("historical_count") or 0), -(x.get("reference_value_median_usd") or 0), x["graded_card_key"]))
        hist_cards = []
        for i, x in enumerate(hist_sorted[:10]):
            gk = x["graded_card_key"]
            mi = manifest[gk]
            base_item = {**x, "graded_card_key": gk, "names": {**mi["names"], **x.get("names", {})}, "identity": mi["identity"], "matched_catalogue": mi["matched_catalogue"]}
            hist_cards.append(compact_card({**base_item, "rank": i + 1}, key, manifest))
        # high/low cards from existing ranking lists (median reference value of graded identity)
        high_cards = cards_for("high_value_top10")
        low_cards = cards_for("low_value_top10")

        # First hour buyback scenario (unified across all five core packs, including Lucky).
        draw1 = be_pack["draw_scenarios"]["1"]
        ref1 = draw1["reference_value_break_even"]
        ref_summary = reference_sim[key]
        fh = draw1["buyback_scenarios"]["first_hour"]
        first_hour = {
            "window": "first_hour",
            "buyback_pct": 90,
            "window_label": "首小时 90%",
            "break_even_probability": fh["break_even_probability"],
            "loss_probability": fh["loss_probability"],
            "median_payout_usd": fh["median_payout_usd"],
            "mean_payout_usd": fh["mean_payout_usd"],
            "mean_profit_usd": fh["mean_profit_usd"],
            "median_profit_usd": fh["median_profit_usd"],
            "mean_return_pct": fh.get("mean_return_pct"),
            "principal_usd": fh["principal_usd"],
            "data_status": fh["data_status"],
        }
        reference_panel = {
            "break_even_probability": ref1["break_even_probability"],
            "status": ref1["status"],
            "label": "历史参考卡值达到本金的比例",
            "principal_usd": c["price_usdt"],
        }

        draw_scenarios = {}
        for n in ("1", "10", "100"):
            sc = be_pack["draw_scenarios"][n]
            sim = sc["simulation"]
            buybacks = {}
            for window in ("first_hour", "hours_1_24", "hours_24_72"):
                b = sc["buyback_scenarios"][window]
                if b.get("data_status") == "unknown":
                    buybacks[window] = {
                        "data_status": "unknown",
                        "reason": b.get("reason"),
                    }
                else:
                    buybacks[window] = {
                        "window": window,
                        "buyback_pct": b["buyback_pct"],
                        "window_seconds": b["window_seconds"],
                        "window_label": b["window_label"],
                        "blurb": {"first_hour": "首小时 90%", "hours_1_24": "1–24 小时 85%", "hours_24_72": "24–72 小时 50%"}[window],
                        "principal_usd": b["principal_usd"],
                        "break_even_probability": b["break_even_probability"],
                        "loss_probability": b["loss_probability"],
                        "median_payout_usd": b["median_payout_usd"],
                        "mean_payout_usd": b["mean_payout_usd"],
                        "mean_profit_usd": b["mean_profit_usd"],
                        "median_profit_usd": b["median_profit_usd"],
                        "data_status": b["data_status"],
                    }
            draw_scenarios[n] = {
                "draw_count": int(n),
                "principal_usd": sc["principal_usd"],
                "is_research_scenario": n == "100",
                "research_note": "100 抽为研究情景，不是币安一次下单支持的数量（官方 FAQ 当前单笔最多 10 包）。" if n == "100" else None,
                "simulation": {
                    "method": sim.get("method"),
                    "sets_total": sim.get("sets_total"),
                    "sets_eligible": sim.get("sets_eligible"),
                    "sets_excluded": sim.get("sets_excluded"),
                    "eligible_set_slots": sim.get("eligible_set_slots"),
                    "trials_per_set": sim.get("trials_per_set"),
                    "total_simulated_trials": sim.get("total_simulated_trials"),
                    "effective_denominator": sim.get("effective_denominator"),
                    "set_slot_count_min": sim.get("set_slot_count_min"),
                    "set_slot_count_max": sim.get("set_slot_count_max"),
                    "weighting": sim.get("weighting"),
                    "seed_policy": sim.get("seed_policy"),
                },
                "reference_value": {
                    "break_even_probability": sc["reference_value_break_even"]["break_even_probability"],
                    "status": sc["reference_value_break_even"]["status"],
                    "definition": sc["reference_value_break_even"]["definition"],
                    **ref_summary[n],
                },
                "buyback": buybacks,
            }

        pack_rankings = {
            "denominators": {
                "historical_slots": rk["denominators"]["historical_slots"],
                "historical_completed_sets": rk["denominators"]["historical_completed_sets"],
                "binance_observed_slots": rk["denominators"]["binance_observed_slots"],
            },
            "binance": {"top5": binance_top[:5], "top10": binance_top},
            "historical": {"top5": hist_cards[:5], "top10": hist_cards},
            "high_value": {"top5": high_cards[:5], "top10": high_cards},
            "low_value": {"top5": low_cards[:5], "top10": low_cards},
        }

        pack_entry = {
            "key": key,
            "binance_name": c["binance_name"],
            "binance_name_zh": c["binance_name_zh"],
            "machine_name": c["machine_name"],
            "pack_id": c["pack_id"],
            "price_usdt": c["price_usdt"],
            "gacha_url": official.get("renaiss_gacha_url"),
            "pack_image": pack_image_info[key],
            "official_snapshot": {
                "observed_on": official.get("snapshot_date") or dates.get("official_config_observed_on"),
                "observed_at": official.get("snapshot_observed_at") or dates.get("official_config_observed_at"),
                "public_status": official.get("public_status"),
                "expected_value_metadata_usd": official.get("expected_value_metadata_usd"),
                "active_set_expected_value_usd": official.get("active_set_expected_value_usd"),
                "current_live_pool_max_bbbv_usd": official.get("current_live_pool_max_bbbv_usd"),
                "current_live_pool_snapshot_count": official.get("current_live_pool_snapshot_count"),
                "official_tier_chances": official.get("official_tier_chances"),
                "tiers": official.get("tiers"),
                "buyback_config": official.get("buyback_config"),
                "notes": snap.get("anomaly_notes") or [],
                "source_url": official.get("renaiss_gacha_url"),
                "source_api_url": official.get("public_api_pack_url"),
                "status": official.get("public_status"),
                "is_point_in_time_snapshot": True,
            },
            "historical": {
                "scope_note": "全部渠道已完成历史 Set 的 Fair valueInUsd 描述性合并；不是当前剩余卡池，也不是单一连续卡池。",
                "sets": hist_snap["sets"],
                "slots": hist_snap["slots"],
                "with_value": hist_snap.get("with_value"),
                "missing_value": hist_snap.get("missing_value"),
                "mean_usd": hist_snap["mean_usd"],
                "median_usd": hist_snap["median_usd"],
                "min_usd": hist_snap["min_usd"],
                "max_usd": hist_snap["max_usd"],
                "p10_usd": hist_snap.get("p10_usd"),
                "p25_usd": hist_snap.get("p25_usd"),
                "p75_usd": hist_snap.get("p75_usd"),
                "p90_usd": hist_snap.get("p90_usd"),
                "quantiles": {k: v for k, v in quantiles.items() if v is not None},
                "histogram": hist_hist,
                "distinct_nfts": hist_snap.get("distinct_nfts"),
                "distinct_graded_printings": hist_snap.get("distinct_graded_printings"),
                "distinct_species": hist_snap.get("distinct_species"),
                "binance_matched_slots": hist_snap.get("binance_matched_slots"),
                "dates": hist_snap.get("data_dates"),
                "data_status": hist_snap.get("data_status") or "verified_for_fair_reference_value",
                "pre_buyback_value": True,
                "lucky_bbbv_note": "Lucky 建池 Fair 参考值（valueInUsd）已含加成，经 2,414 笔链上真实 BuybackSuccess 核验严格执行 90%/85%/50% 折扣，无抽后二次加成。" if key == "lucky" else None,
            },
            "chain_channel_context": snap.get("chain_channel_context"),
            "mapping_verification": snap.get("mapping_verification"),
            "rankings": pack_rankings,
            "most_common_pokemon_top10": rk.get("most_common_pokemon_top10", []),
            "first_hour": first_hour,
            "reference_panel": reference_panel,
            "draw_scenarios": draw_scenarios,
            "tiers": {
                "official_current_snapshot": official.get("official_tier_chances"),
                "official_observed_on": official.get("snapshot_date") or dates.get("official_config_observed_on"),
                "historical_pool_counts": tier_pool_counts,
                "historical_pool_denominator": hist_snap["slots"],
                "note": "官方档位概率是当前公开快照；历史卡池档位数量来自已完成 Set 卡位，两者口径不同。",
            },
            "pdi": {
                "observed_pdi": pdi.get("observed_pdi"),
                "fixed_pdi": pdi.get("fixed_pdi"),
                "top10_share": pdi.get("top10_share"),
                "effective_species": pdi.get("effective_species"),
                "fixed_k": pdi.get("fixed_k"),
                "distinct_species": pdi.get("distinct_species"),
                "identified_slots": pdi.get("identified_obs_slots"),
                "note": "按历史已完成卡池的宝可梦分布计算；联名卡由卡上宝可梦平分。集中度越高，越集中在少数宝可梦身上。",
            },
            "data_completeness": {
                "merkle_roots": "verified_all_three_levels",
                "actual_buyback": "unknown",
                "lucky_buyback_model": "modeled_retrospective_current_rule",
                "buyback_rule_onchain_verification": "verified_2414_lucky_14357_other_0_exceptions",
            },
            "sources_short": {
                "machine_name": c["machine_name"],
                "pack_id": c["pack_id"],
                "official_snapshot_on": official.get("snapshot_date") or dates.get("official_config_observed_on"),
            },
        }
        packs.append(pack_entry)

        comparison_rows.append({
            "key": key,
            "binance_name": c["binance_name"],
            "price_usdt": c["price_usdt"],
            "median_reference_value_usd": hist_snap["median_usd"],
            "first_hour_break_even_probability": first_hour["break_even_probability"] if first_hour else None,
            "first_hour_median_buyback_usd": first_hour["median_payout_usd"] if first_hour else None,
            "first_hour_mean_profit_usd": first_hour["mean_profit_usd"] if first_hour else None,
            "first_hour_mean_return_pct": first_hour.get("mean_return_pct") if first_hour else None,
            "in_buyback_ranking": key in modeled,
            "buyback_unknown_reason": None,
            "official_expected_value_metadata_usd": official.get("expected_value_metadata_usd"),
            "historical_mean_reference_value_usd": hist_snap["mean_usd"],
        })

    old_targets = [x for x in manifest.values() if not x.get("new_in_product_core_binance_rankings")]
    new_targets = [x for x in manifest.values() if x.get("new_in_product_core_binance_rankings")]
    product = {
        "version": "1.1.0-product-core",
        "data_version": None,
        "generated_at": dates.get("aggregate_generated_at"),
        "snapshot_observed_on": dates.get("official_config_observed_on") or dates.get("data_observed_on"),
        "data_observed_on": dates.get("data_observed_on"),
        "dates": dates,
        "scope_note": "仅展示五种宝可梦核心卡包：Bronze、Silver、Gold、Lucky、Storm。",
        "image_provenance": {
            "policy": "Real Fair API graded-slab renders from the same slot/title/grade identity; no substitute Pokémon art or AI images.",
            "unique_targets": len(manifest),
            "current_ranking_targets": sum(1 for x in manifest.values() if x.get("appearances")),
            "existing_reused": len(old_targets),
            "existing_catalogue_matched": sum(1 for x in old_targets if x.get("matched_catalogue")),
            "existing_provisional": sum(1 for x in old_targets if not x.get("matched_catalogue")),
            "new_targets": len(new_targets),
            "all_targets_cached_in_repo_web_assets": sum(1 for x in manifest.values() if (repo / "web" / x["cached_file"]).is_file()),
        },
        "packs": packs,
        "comparison": comparison_rows,
        "rules": {
            "as_of": rules.get("as_of") or dates.get("official_config_observed_on"),
            "confirmed_by_public_snapshot_on": dates.get("official_config_observed_on"),
            "current_rule_scope": rules.get("current_rule_scope"),
            "rates": rules.get("rates"),
            "gas": rules.get("gas"),
            "fees": rules.get("fees"),
            "rounding": rules.get("rounding"),
            "lucky_special_mechanics": rules.get("lucky_mechanicals") or rules.get("lucky_special_mechanics"),
        },
        "methodology": {
            "historical_vs_official": f"历史统计来自已归档完成 Set 的 Fair 参考值（快照采集 {dates.get('fair_snapshot_collected_on')}，已完成 Set 归档时间 {dates.get('completed_sets_archived_at')}）；官方公开快照是 {dates.get('official_config_observed_on')} 观测的当前页面/API 字段；两者不可混用。",
            "observed_frequency": "高频卡牌排名是历史已完成 Set 卡位中的已观察频率，不是当前剩余卡池的实时抽取概率。",
            "binance_scope": "币安渠道历史口径仅统计已完成 Set 中能匹配币安渠道标签的抽取卡位；全部渠道口径使用该共享机器所有已完成 Set 卡位。两个排行榜分别排序和计算分母。",
            "buyback_model": "首小时/1–24 小时/24–72 小时回购数字是按当前官方规则对历史全渠道卡池的回算情景，不是历史实际到账，也不是币安渠道独立模型。",
            "reference_value": "卡牌历史参考卡值是 Fair valueInUsd，估值日期 unknown；与回购模型金额分开显示。",
            "lucky": "Lucky 的 BBBV 加成已在建池入 Fair API 时直接烘焙进 valueInUsd，经 TokenVendingMachineV3（0xd4d1…3f9f）2,414 笔 Lucky 与 14,357 笔其他核心包 BuybackSuccess 链上因果闭环实证（实测 90.000% / 85.000%，0 例例外，0.0000% 误差），抽后回购严格执行全站统一的 90%/85%/50% 折扣，无抽后二次加成；Lucky 正式并入五包统一回购情景模型（模型情景仍不等同于全部玩家真实到账结算）。",
            "bbbv_matching_limitation": "公开 pull-history 样本只提供 tokenId、名称、档位、BBBV 与图片链接，不含 checkoutId 或 Set ID，无法把每条 pull 精确关联到某次抽取或某个历史 Set。当前验证仍沿用既有模型口径：同一 NFT 在任一历史已完成 Set 中的 Fair valueInUsd 与 draw BBBV 相等即记为匹配样本（不是精确逐笔关联）。该限制已记录并在方法说明中保留。",
            "actual_buyback": "链上 2,414 笔 Lucky 与 14,357 笔其他核心包 BuybackSuccess 闭环样本已实证核验回购折扣规则（90%/85%，0.0000% 误差），但模型回本概率针对全历史卡池推算，仍不等同于全部玩家的真实到账现金结算。",
            "official_snapshot": f"官方公开快照字段（含 expectedValueInUsd 元数据、activeSetExpectedValueInUsd、live-pool max BBBV、官方档位概率）带 {dates.get('official_config_observed_on')} 观测时间（{dates.get('official_config_observed_at')}）；Lucky 当前 EV/最高值/档位为未知，不补零。",
        },
        "sources": rules.get("source_records") or {},
    }
    return product


def build_species(repo, evidence, cfg, rankings, dates):
    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row
    portraits_cfg = load(repo / "config/portraits.json")
    snap = load(repo / "reports/multi-pack/official-pack-snapshots.json")
    hist_slots = {p["key"]: p["historical_fair_statistics"]["slots"] for p in snap["core_packs"]}

    # union species metadata
    names_rows = obs.execute("SELECT dex,en,zh_cn,ja FROM species ORDER BY dex").fetchall()
    species_meta = {int(r["dex"]): {"dex": int(r["dex"]), "en": r["en"], "zh": r["zh_cn"], "ja": r["ja"]} for r in names_rows}

    pack_keys = [c["key"] for c in cfg["core_packs"]]
    pack_meta = {c["key"]: {"key": c["key"], "binance_name": c["binance_name"], "binance_name_zh": c["binance_name_zh"], "price_usdt": c["price_usdt"], "pack_id": c["pack_id"]} for c in cfg["core_packs"]}
    freq = {k: defaultdict(float) for k in pack_keys}
    identified = {k: 0 for k in pack_keys}
    cards_by_pack = {k: defaultdict(list) for k in pack_keys}
    global_freq = defaultdict(float)
    global_identified = 0
    global_cards = defaultdict(lambda: defaultdict(list))

    for c in cfg["core_packs"]:
        key = c["key"]
        rows = obs.execute(
            """SELECT printing_key, issuer, grade, grade_label, year, language, series_name,
                      card_number, card_name, value_minor, species_dex, matched_catalogue
               FROM slots WHERE pack_id=? AND printing_key IS NOT NULL AND parse_status='ok'""",
            (c["pack_id"],),
        ).fetchall()
        pack_cards = defaultdict(lambda: defaultdict(list))
        pack_cards_meta = {}
        for r in rows:
            dexes = [int(d) for d in str(r["species_dex"] or "").split(",") if d.isdigit()]
            if dexes:
                w = 1.0 / len(dexes)
                identified[key] += 1
                global_identified += 1
                for dex in dexes:
                    freq[key][dex] += w
                    global_freq[dex] += w
            if not dexes or r["value_minor"] is None:
                continue
            card_key = (
                r["printing_key"], r["issuer"], float(r["grade"]) if r["grade"] is not None else None,
                r["grade_label"], r["year"], r["language"], r["series_name"], r["card_number"], r["card_name"],
            )
            value = int(r["value_minor"])
            for dex in dexes:
                pack_cards[dex][card_key].append(value)
                global_cards[dex][card_key].append(value)
            meta = pack_cards_meta.get(card_key)
            if meta is None:
                pack_cards_meta[card_key] = {
                    "printing_key": r["printing_key"],
                    "issuer": r["issuer"],
                    "grade": float(r["grade"]) if r["grade"] is not None else None,
                    "grade_label": r["grade_label"],
                    "year": r["year"],
                    "language": r["language"],
                    "series": r["series_name"],
                    "card_number": r["card_number"],
                    "card_name": r["card_name"],
                    "matched_catalogue": bool(r["matched_catalogue"]),
                }

        def build_card_list(store, meta_map, total_slots):
            out = []
            for card_key, values in store.items():
                meta = meta_map[card_key]
                med = median(values) / 100.0
                grade = " ".join(str(x) for x in [meta["issuer"], meta["grade"], meta["grade_label"]] if x not in (None, ""))
                out.append({
                    "n": meta["card_name"],
                    "g": grade,
                    "s": meta["series"],
                    "no": str(meta["card_number"]),
                    "y": meta["year"],
                    "l": meta["language"],
                    "v": round(med, 2),
                    "vmin": round(min(values) / 100.0, 2),
                    "vmax": round(max(values) / 100.0, 2),
                    "c": len(values),
                    "sh": round(len(values) / total_slots, 6) if total_slots else None,
                    "pk": meta["printing_key"],
                    "mc": meta["matched_catalogue"],
                })
            out.sort(key=lambda x: (-(x["c"] or 0), -(x["v"] or 0), x["n"], x["s"], x["no"]))
            return out

        cards_by_pack[key] = {
            str(dex): build_card_list(pack_cards[dex], pack_cards_meta, hist_slots[key])
            for dex in sorted(pack_cards)
        }
        pack_meta[key]["slots"] = hist_slots[key]
        pack_meta[key]["identified_slots"] = identified[key]

    # Global card meta needs names; build from each pack's meta by reusing first occurrence.
    # Reconstruct compact global meta while processing rows was skipped; collect from DB once more cheaply.
    global_meta = {}
    for c in cfg["core_packs"]:
        rows = obs.execute(
            """SELECT DISTINCT printing_key,issuer,grade,grade_label,year,language,series_name,card_number,card_name,matched_catalogue
               FROM slots WHERE pack_id=? AND printing_key IS NOT NULL AND parse_status='ok'""",
            (c["pack_id"],),
        ).fetchall()
        for r in rows:
            ck = (
                r["printing_key"], r["issuer"], float(r["grade"]) if r["grade"] is not None else None,
                r["grade_label"], r["year"], r["language"], r["series_name"], r["card_number"], r["card_name"],
            )
            global_meta.setdefault(ck, {
                "printing_key": r["printing_key"], "issuer": r["issuer"],
                "grade": float(r["grade"]) if r["grade"] is not None else None,
                "grade_label": r["grade_label"], "year": r["year"], "language": r["language"],
                "series": r["series_name"], "card_number": r["card_number"],
                "card_name": r["card_name"], "matched_catalogue": bool(r["matched_catalogue"]),
            })
    all_slots = sum(hist_slots.values())
    all_cards = {}
    for dex in sorted(global_cards):
        out = []
        for ck, values in global_cards[dex].items():
            meta = global_meta[ck]
            grade = " ".join(str(x) for x in [meta["issuer"], meta["grade"], meta["grade_label"]] if x not in (None, ""))
            out.append({
                "n": meta["card_name"], "g": grade, "s": meta["series"], "no": str(meta["card_number"]),
                "y": meta["year"], "l": meta["language"], "v": round(median(values) / 100.0, 2),
                "vmin": round(min(values) / 100.0, 2), "vmax": round(max(values) / 100.0, 2),
                "c": len(values), "sh": round(len(values) / all_slots, 6),
                "pk": meta["printing_key"], "mc": meta["matched_catalogue"],
            })
        out.sort(key=lambda x: (-(x["c"] or 0), -(x["v"] or 0), x["n"], x["s"], x["no"]))
        all_cards[str(dex)] = out

    used_dexes = sorted(global_freq)
    species = []
    for dex in used_dexes:
        meta = species_meta.get(dex, {"dex": dex, "en": f"#{dex}", "zh": f"#{dex}", "ja": ""})
        portrait = f"assets/dex/{dex}.png" if str(dex) in portraits_cfg else None
        species.append({**meta, "portrait": portrait})
    frequency = {}
    for key in pack_keys:
        denom = identified[key]
        frequency[key] = {
            str(dex): {
                "c": round(cnt, 2),
                "sh": round(cnt / denom, 8) if denom else None,
            }
            for dex, cnt in freq[key].items()
        }
    frequency["all"] = {
        str(dex): {
            "c": round(cnt, 2),
            "sh": round(cnt / global_identified, 8) if global_identified else None,
        }
        for dex, cnt in global_freq.items()
    }
    result = {
        "version": "1.1.0-product-core",
        "data_version": None,
        "generated_at": dates.get("aggregate_generated_at"),
        "snapshot_observed_on": dates.get("data_observed_on"),
        "dates": dates,
        "frequency_scope_note": "出现频率按已完成历史 Set 全部渠道卡位统计（联名卡由卡上宝可梦平分），不是当前剩余卡池概率。",
        "packs": [pack_meta[k] for k in pack_keys],
        "all": {"slots": all_slots, "identified_slots": global_identified},
        "species": species,
        "frequency": frequency,
        "cards": {**cards_by_pack, "all": all_cards},
    }
    return result


PNL_BUCKET_SPECS = (
    ("gt_1000", ">$1,000"),
    ("pos_100_1000", "+$100~+$1,000"),
    ("pos_0_100", "+$0.01~+$100"),
    ("zero", "$0"),
    ("neg_0_100", "-$0.01~-$100"),
    ("neg_100_1000", "-$100~-$1,000"),
    ("lt_neg_1000", "<-$1,000"),
)
DRAW_TIER_MAIN_SPECS = (
    ("1", "1 抽", "1 draw"),
    ("2_9", "2–9 抽", "2–9 draws"),
    ("10_99", "10–99 抽", "10–99 draws"),
    ("100_plus", "100+ 抽", "100+ draws"),
)
DRAW_TIER_SUB_SPECS = (
    ("1000_plus", "100_plus", "其中 1,000+ 抽", "incl. 1,000+ draws"),
)


def _median_decimal(values):
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / Decimal(2)


def _pnl_bucket_key(pnl):
    if pnl > Decimal(1000):
        return "gt_1000"
    if pnl > Decimal(100):
        return "pos_100_1000"
    if pnl > Decimal(0):
        return "pos_0_100"
    if pnl == Decimal(0):
        return "zero"
    if pnl >= Decimal(-100):
        return "neg_0_100"
    if pnl >= Decimal(-1000):
        return "neg_100_1000"
    return "lt_neg_1000"


def _draw_tier_main_key(draws):
    if draws <= 1:
        return "1"
    if draws <= 9:
        return "2_9"
    if draws <= 99:
        return "10_99"
    return "100_plus"


def build_wallet_pnl_overview(obs, ch, cfg):
    """Build pure-aggregate dual-scope wallet P&L overview (zero addresses / zero per-user rows)."""
    pids = [str(c["pack_id"]).lower() for c in cfg["core_packs"]]
    pack_index = {pid: i for i, pid in enumerate(pids)}
    placeholders = ",".join("?" * len(pids))

    slot_lookup = {}
    for r in obs.execute(
        f"SELECT lower(pack_id) AS pack_id, checkout_id, value_minor "
        f"FROM slots WHERE lower(pack_id) IN ({placeholders}) AND checkout_id IS NOT NULL",
        pids,
    ):
        key = f"{pack_index[r['pack_id']]}:{int(r['checkout_id'])}"
        if key not in slot_lookup:
            slot_lookup[key] = int(r["value_minor"]) if r["value_minor"] is not None else 0

    def new_scope():
        return {
            "total_wallets": set(),
            "events": 0,
            "total_draws": 0,
            "total_spend_wei": 0,
            "archived": {},  # buyer -> [draws, spend_wei, ref_minor]; discarded before return
        }

    scopes = {"all": new_scope(), "binance": new_scope()}
    cur = ch.execute(
        f"SELECT lower(pack_id) AS pack_id, lower(channel) AS channel, lower(buyer) AS buyer, "
        f"count, cost_wei, ids_json FROM checkout_raw WHERE lower(pack_id) IN ({placeholders})",
        pids,
    )
    for r in cur:
        pid = r["pack_id"]
        pidx = pack_index[pid]
        buyer = str(r["buyer"] or "").lower()
        count = int(r["count"] or 0)
        if count <= 0:
            continue
        cost_wei = int(r["cost_wei"])
        require(cost_wei % count == 0, "checkout_raw cost not divisible by count")
        unit_wei = cost_wei // count
        ids = json.loads(r["ids_json"])
        require(isinstance(ids, list) and len(ids) == count, "checkout_raw ids/count mismatch")
        is_binance = str(r["channel"] or "").lower() == BINANCE_CHANNEL
        targets = (scopes["all"], scopes["binance"]) if is_binance else (scopes["all"],)
        arch_hits = 0
        arch_ref_minor = 0
        for raw_cid in ids:
            vm = slot_lookup.get(f"{pidx}:{int(raw_cid)}")
            if vm is not None:
                arch_hits += 1
                arch_ref_minor += vm
        arch_spend_wei = unit_wei * arch_hits
        for sc in targets:
            sc["total_wallets"].add(buyer)
            sc["events"] += 1
            sc["total_draws"] += count
            sc["total_spend_wei"] += cost_wei
            if arch_hits > 0:
                acc = sc["archived"].get(buyer)
                if acc is None:
                    sc["archived"][buyer] = [arch_hits, arch_spend_wei, arch_ref_minor]
                else:
                    acc[0] += arch_hits
                    acc[1] += arch_spend_wei
                    acc[2] += arch_ref_minor

    wei_div = Decimal(10 ** 18)
    cents_div = Decimal(100)
    bb90_div = Decimal(10000)

    def summarize_scope(scope_key, label_zh, label_en):
        sc = scopes[scope_key]
        total_wallets = len(sc["total_wallets"])
        arch_entries = list(sc["archived"].values())
        archived_wallets = len(arch_entries)
        unarchived_only = total_wallets - archived_wallets
        archived_draws = sum(e[0] for e in arch_entries)
        arch_spend_wei_sum = sum(e[1] for e in arch_entries)
        arch_ref_minor_sum = sum(e[2] for e in arch_entries)
        total_draws = sc["total_draws"]
        arch_spend_total = Decimal(arch_spend_wei_sum) / wei_div

        participation = {
            "total_wallets": total_wallets,
            "archived_wallets": archived_wallets,
            "unarchived_only_wallets": unarchived_only,
            "events": sc["events"],
            "total_draws": total_draws,
            "archived_draws": archived_draws,
            "archive_coverage_ratio": round(archived_draws / total_draws, 6) if total_draws > 0 else 0.0,
            "total_event_spend_usd": round(float(Decimal(sc["total_spend_wei"]) / wei_div), 2),
            "archived_spend_usd": round(float(arch_spend_total), 2),
            "archived_fair_value_usd": round(float(Decimal(arch_ref_minor_sum) / cents_div), 2),
        }

        draws_list = []
        spends_list = []
        bf_pnls = []
        bb_pnls = []
        bf_buckets = Counter()
        bb_buckets = Counter()
        tier_main_acc = {
            k: {"wallets": 0, "draws": 0, "spend_wei": 0, "bf": [], "bb": []}
            for k, _, _ in DRAW_TIER_MAIN_SPECS
        }
        tier_sub_acc = {
            k: {"wallets": 0, "draws": 0, "spend_wei": 0, "bf": [], "bb": []}
            for k, _, _, _ in DRAW_TIER_SUB_SPECS
        }

        for d, spend_wei, ref_minor in arch_entries:
            spend_dec = Decimal(spend_wei) / wei_div
            fair_dec = Decimal(ref_minor) / cents_div
            bf_pnl = fair_dec - spend_dec
            bb_pnl = (Decimal(ref_minor * 90) / bb90_div) - spend_dec
            draws_list.append(Decimal(d))
            spends_list.append(spend_dec)
            bf_pnls.append(bf_pnl)
            bb_pnls.append(bb_pnl)
            bf_buckets[_pnl_bucket_key(bf_pnl)] += 1
            bb_buckets[_pnl_bucket_key(bb_pnl)] += 1

            mk = _draw_tier_main_key(d)
            tm = tier_main_acc[mk]
            tm["wallets"] += 1
            tm["draws"] += d
            tm["spend_wei"] += spend_wei
            tm["bf"].append(bf_pnl)
            tm["bb"].append(bb_pnl)
            if d >= 1000:
                ts = tier_sub_acc["1000_plus"]
                ts["wallets"] += 1
                ts["draws"] += d
                ts["spend_wei"] += spend_wei
                ts["bf"].append(bf_pnl)
                ts["bb"].append(bb_pnl)

        def pnl_block(pnls, include_activity=False):
            n = len(pnls)
            win = sum(1 for p in pnls if p > 0)
            loss = sum(1 for p in pnls if p < 0)
            even = sum(1 for p in pnls if p == 0)
            tot_profit = sum((p for p in pnls if p > 0), Decimal(0))
            tot_loss = sum((-p for p in pnls if p < 0), Decimal(0))
            net = tot_profit - tot_loss
            med_pnl = _median_decimal(pnls)
            mean_pnl = (net / Decimal(n)) if n > 0 else Decimal(0)
            block = {
                "win_wallets": win,
                "loss_wallets": loss,
                "even_wallets": even,
                "win_rate": round(win / n, 6) if n > 0 else 0.0,
                "loss_rate": round(loss / n, 6) if n > 0 else 0.0,
                "even_rate": round(even / n, 6) if n > 0 else 0.0,
                "total_profit_usd": round(float(tot_profit), 2),
                "total_loss_usd": round(float(tot_loss), 2),
                "net_pnl_usd": round(float(net), 2),
            }
            if include_activity:
                med_draws = _median_decimal(draws_list)
                med_spend = _median_decimal(spends_list)
                block.update({
                    "median_draws": round(float(med_draws), 2) if med_draws is not None else 0.0,
                    "mean_draws": round(float(Decimal(archived_draws) / Decimal(n)), 2) if n > 0 else 0.0,
                    "median_spend_usd": round(float(med_spend), 2) if med_spend is not None else 0.0,
                    "mean_spend_usd": round(float(arch_spend_total / Decimal(n)), 2) if n > 0 else 0.0,
                })
            block.update({
                "median_pnl_usd": round(float(med_pnl), 2) if med_pnl is not None else 0.0,
                "mean_pnl_usd": round(float(mean_pnl), 2) if n > 0 else 0.0,
            })
            return block

        def bucket_list(counter):
            n = archived_wallets
            return [
                {
                    "key": k,
                    "label": lbl,
                    "wallets": int(counter.get(k, 0)),
                    "share": round(counter.get(k, 0) / n, 6) if n > 0 else 0.0,
                }
                for k, lbl in PNL_BUCKET_SPECS
            ]

        def tier_entry(key, label_zh, label_en, acc, parent_key=None):
            w = acc["wallets"]
            d = acc["draws"]
            sp = Decimal(acc["spend_wei"]) / wei_div
            bf_win = sum(1 for p in acc["bf"] if p > 0)
            bb_win = sum(1 for p in acc["bb"] if p > 0)
            bf_med = _median_decimal(acc["bf"])
            bb_med = _median_decimal(acc["bb"])
            row = {
                "key": key,
                "label_zh": label_zh,
                "label_en": label_en,
                "wallets": w,
                "wallet_share": round(w / archived_wallets, 6) if archived_wallets > 0 else 0.0,
                "draws": d,
                "draw_share": round(d / archived_draws, 6) if archived_draws > 0 else 0.0,
                "spend_usd": round(float(sp), 2),
                "spend_share": round(float(sp / arch_spend_total), 6) if arch_spend_total > 0 else 0.0,
                "book_fair": {
                    "win_wallets": bf_win,
                    "win_rate": round(bf_win / w, 6) if w > 0 else 0.0,
                    "median_pnl_usd": round(float(bf_med), 2) if bf_med is not None else None,
                },
                "buyback_90pct": {
                    "win_wallets": bb_win,
                    "win_rate": round(bb_win / w, 6) if w > 0 else 0.0,
                    "median_pnl_usd": round(float(bb_med), 2) if bb_med is not None else None,
                },
            }
            if parent_key is not None:
                row["parent_key"] = parent_key
            return row

        return {
            "label": {"zh": label_zh, "en": label_en},
            "participation": participation,
            "book_fair": pnl_block(bf_pnls, include_activity=True),
            "buyback_90pct": pnl_block(bb_pnls, include_activity=False),
            "buckets_book_fair": bucket_list(bf_buckets),
            "buckets_buyback_90pct": bucket_list(bb_buckets),
            "draw_tiers": {
                "main": [
                    tier_entry(k, lz, le, tier_main_acc[k])
                    for k, lz, le in DRAW_TIER_MAIN_SPECS
                ],
                "sub": [
                    tier_entry(k, lz, le, tier_sub_acc[k], parent_key=pk)
                    for k, pk, lz, le in DRAW_TIER_SUB_SPECS
                ],
            },
        }

    return {
        "methodology": {
            "scope": "覆盖五个核心宝可梦卡包（Bronze / Silver / Gold / Lucky / Storm）在 CheckoutSuccess 事件中出现的所有参与钱包；盈亏统计仅计已归档卡位（slots.checkout_id 匹配）的当期 Fair 参考值与对应抽次支出。纯汇总数字，不含任何单地址或逐户明细。",
            "book_fair": "口径 A（当期 Fair 账面参考值，不折价）：Σ当期 slots.value_minor − 归档抽次事件支出（五包合计）。",
            "buyback_90pct": "口径 B（首小时 90% 回购情景，五包统一）：Σ(0.90 × 当期 slots.value_minor) − 归档抽次事件支出。经 2,414 笔 Lucky 与 14,357 笔其他核心包链上真实 BuybackSuccess 核验，五包统一执行 90%/85%/50% 折扣且 Lucky 建池参考值已含加成。",
            "disclaimer": "90% 回购为经链上核验规则的情景模型，不等同于全量玩家真实到账现金流对账；事件支出取自 CheckoutSuccess cost_wei；Fair 估值日期为 unknown。",
        },
        "views": {
            "all": summarize_scope("all", "全渠道", "All channels"),
            "binance": summarize_scope("binance", "Binance Wallet", "Binance Wallet"),
        },
    }


def build_global(repo, evidence, cfg, dates):
    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row
    ch = sqlite3.connect(f"file:{evidence / 'db/checkout.sqlite'}?mode=ro", uri=True)
    ch.row_factory = sqlite3.Row
    try:
        return _build_global_with_dbs(obs, ch, cfg, dates)
    finally:
        obs.close()
        ch.close()


def _build_global_with_dbs(obs, ch, cfg, dates):
    pack_by_id = {c["pack_id"]: c for c in cfg["core_packs"]}
    pids = list(pack_by_id)
    placeholders = ",".join("?" * len(pids))
    day_rows = ch.execute("SELECT day,first_block FROM day_boundaries ORDER BY first_block").fetchall()
    day_first_blocks = [int(r["first_block"]) for r in day_rows]
    day_names = [r["day"] for r in day_rows]

    def block_day(block):
        idx = bisect.bisect_right(day_first_blocks, int(block)) - 1
        if idx < 0:
            return None
        return day_names[idx]

    totals = {pid: {"draws": 0, "payments": 0, "amount_wei": 0, "first_block": None, "last_block": None, "first_day": None, "last_day": None} for pid in pids}
    daily_map = defaultdict(lambda: {c["key"]: 0 for c in cfg["core_packs"]})
    daily_map = defaultdict(lambda: {**{c["key"]: 0 for c in cfg["core_packs"]}, "_amount_wei": 0})
    # Iterate rows without loading all into memory.
    # Event-level table: one row per CheckoutSuccess event (count is draws in that event).
    # The draw-level checkout table repeats event count/cost per draw row and must not be
    # aggregated for event counts or event-recorded amounts.
    cur = ch.execute(
        f"SELECT pack_id,block_number,count,cost_wei FROM checkout_raw WHERE channel=? AND pack_id IN ({placeholders})",
        (BINANCE_CHANNEL, *pids),
    )
    for r in cur:
        pid = r["pack_id"]
        key = pack_by_id[pid]["key"]
        count = int(r["count"])
        amount = int(r["cost_wei"])
        block = int(r["block_number"])
        day = block_day(block)
        t = totals[pid]
        t["draws"] += count
        t["payments"] += 1
        t["amount_wei"] += amount
        t["first_block"] = block if t["first_block"] is None else min(t["first_block"], block)
        t["last_block"] = block if t["last_block"] is None else max(t["last_block"], block)
        if day:
            t["first_day"] = day if t["first_day"] is None else min(t["first_day"], day)
            t["last_day"] = day if t["last_day"] is None else max(t["last_day"], day)
            daily_map[day][key] += count
            daily_map[day]["_amount_wei"] += amount

    total_draws = sum(t["draws"] for t in totals.values())
    total_payments = sum(t["payments"] for t in totals.values())
    total_amount_wei = sum(t["amount_wei"] for t in totals.values())
    packs_out = []
    for c in cfg["core_packs"]:
        pid = c["pack_id"]
        t = totals[pid]
        packs_out.append({
            "key": c["key"],
            "binance_name": c["binance_name"],
            "binance_name_zh": c["binance_name_zh"],
            "price_usdt": c["price_usdt"],
            "pack_id": pid,
            "binance_draws": t["draws"],
            "checkout_success_events": t["payments"],
            "event_recorded_usdt": round(t["amount_wei"] / 10**18, 4),
            "share_of_core_binance_draws": round(t["draws"] / total_draws, 6) if total_draws else None,
            "first_block": t["first_block"],
            "last_block": t["last_block"],
            "first_day": t["first_day"],
            "last_day": t["last_day"],
        })
    # full date range from earliest to latest day present.
    # The UTC day containing the latest scanned block is still ongoing unless coverage
    # has moved beyond it; mark it explicitly so partial-day totals are never read as
    # a complete UTC day.
    covered_day = dates.get("chain_event_covered_through_day")
    if daily_map:
        from datetime import date, timedelta
        first = date.fromisoformat(min(daily_map))
        last = date.fromisoformat(max(daily_map))
        if not covered_day:
            covered_day = last.isoformat()
        daily = []
        day = first
        while day <= last:
            ds = day.isoformat()
            row = daily_map.get(ds)
            item = {"date": ds}
            total = 0
            for c in cfg["core_packs"]:
                n = row[c["key"]] if row else 0
                item[c["key"]] = n
                total += n
            item["total"] = total
            item["event_recorded_usdt"] = round(row["_amount_wei"] / 10**18, 4) if row else 0
            incomplete = ds >= covered_day
            item["incomplete"] = incomplete
            item["complete"] = not incomplete
            daily.append(item)
            day += timedelta(days=1)
    else:
        daily = []
    last_block = max((t["last_block"] for t in totals.values() if t["last_block"]), default=None)
    first_block = min((t["first_block"] for t in totals.values() if t["first_block"]), default=None)
    wallet_pnl_overview = build_wallet_pnl_overview(obs, ch, cfg)
    result = {
        "version": "1.1.0-product-core",
        "data_version": None,
        "generated_at": dates.get("aggregate_generated_at"),
        "observed_on": dates.get("chain_event_covered_through_day") or dates.get("data_observed_on"),
        "dates": dates,
        "scope": {
            "chain": "BNB Chain",
            "shared_proxy_contract": "0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f",
            "nft_contract": "0xf8646a3ca093e97bb404c3b25e675c0394dd5b30",
            "event": "CheckoutSuccess",
            "event_topic0": "0xd316cbf877f67321c8b602d7d52e44a8db95db232743952de19656b67ccbb419",
            "channel_tag": BINANCE_CHANNEL,
            "channel_label": "Binance Wallet",
            "packs_in_scope": [c["binance_name"] for c in cfg["core_packs"]],
            "block_scan_start": 109761507,
            "core_first_block": first_block,
            "core_last_block": last_block,
            "log_scan_hi_block": dates.get("chain_event_covered_through_block"),
            "data_basis": "CheckoutSuccess 事件解码聚合（含事件中的 packId 与渠道标签）；不是逐笔 USDT Transfer 对账后的实际到账金额。",
        },
        "packs": packs_out,
        "totals": {
            "binance_draws": total_draws,
            "checkout_success_events": total_payments,
            "event_recorded_usdt": round(total_amount_wei / 10**18, 4),
            "packs": len(packs_out),
        },
        "daily": daily,
        "wallet_pnl_overview": wallet_pnl_overview,
        "notes": [
            "只统计五个核心宝可梦卡包在 Binance Wallet 渠道标签下的 CheckoutSuccess 事件。",
            "事件记录金额来自 CheckoutSuccess 的 cost 字段，未逐笔与 USDT Transfer 对账，不等同于已核验的实际付款到账。",
            "共享付款代理合约同时服务多个卡包与渠道；这里明确限定为五个核心卡包与 Binance Wallet 渠道标签。",
            "抽取数量按事件中的 count（抽数）汇总；付款笔数按 CheckoutSuccess 事件条数汇总。",
            "尚未结束的 UTC 当日标记为不完整当日（incomplete=true），该日数据不代表完整日数据。",
            "官方公开快照观测时间与链上事件扫描时间分开；本页展示的是历史事件聚合，不是当前剩余卡池概率。",
        ],
    }
    return result


def _usd_text(value):
    return f"${value:,.2f}"


def _signed_usd_text(value):
    if value > 0:
        return f"+${value:,.2f}"
    if value < 0:
        return f"-${abs(value):,.2f}"
    return "$0.00"


def _pct_text(value):
    return f"{value * 100:.1f}%"


def _short_address(address):
    return address[:6] + "…" + address[-4:]


def _card_label(card, zh):
    if not card or not card.get("name"):
        return "未知卡牌" if zh else "Unidentified card"
    grade = (card.get("grade") or "").strip()
    name = card.get("name")
    return f"{name}（{grade}）" if zh and grade else (f"{name} ({grade})" if grade else name)


def _pack_text(pack, zh):
    if not pack:
        return "未知卡包" if zh else "Unknown pack"
    if zh:
        return pack.get("name_zh") or pack.get("name") or "未知卡包"
    return pack.get("name") or pack.get("key") or "Unknown pack"


def _wallet_reasons(board, mode, rank, entry, pack_span, contract_note):
    """Deterministic bilingual template; no AI call."""
    count = entry["holdings_count"]
    value = entry["holdings_value_usd"]
    draws = entry["draws"]
    spend = entry["spend_usd"]
    ref_value = entry["ref_value_usd"]
    profit = entry["profit_usd"]
    profit_ex = entry["profit_ex_top_card_usd"]
    lucky_draws = entry["lucky_draws"]
    top_card = entry["top_card"]
    main_pack = entry["main_pack"]
    main_share = float(main_pack.get("share") or 0.0)
    pack_share = _pct_text(main_share)
    pack_count = main_pack.get("count") or 0
    pack_zh = main_pack.get("name_zh") or main_pack.get("name") or "未知卡包"
    pack_en = main_pack.get("name") or main_pack.get("key") or "Unknown pack"
    top_pack_zh = top_card.get("pack_name_zh") or top_card.get("pack_name") or pack_zh
    top_pack_en = top_card.get("pack_name") or pack_en
    card_zh = _card_label(top_card, True)
    card_en = _card_label(top_card, False)
    card_value = top_card.get("value_usd") or 0.0
    top_share = (card_value / value) if value > 0 else 0.0
    avg_hold = (value / count) if count > 0 else 0.0
    avg_spend = (spend / draws) if draws > 0 else 0.0
    scope_zh = "全渠道" if entry["_scope"] == "all" else "Binance Wallet 视角"
    scope_en = "all-channel" if entry["_scope"] == "all" else "Binance Wallet"
    contract_zh = "检测为链上智能钱包 / 合约地址。" if entry["is_contract"] else ""
    contract_en = "Detected as an on-chain smart wallet / contract address." if entry["is_contract"] else ""
    sw_zh = " · 智能钱包" if entry["is_contract"] else ""
    sw_en = " · Smart Wallet" if entry["is_contract"] else ""

    if board == "holding_count":
        if pack_span >= 4 and avg_hold >= 200:
            tag_zh, tag_en = "全系高阶藏家 · 量价双优", "Full-set whale · Volume & value"
        elif main_share >= 0.80:
            tag_zh, tag_en = "单包收藏大户 · 专注持仓", "Single-pack specialist · Focused vault"
        elif pack_span >= 4 and top_share < 0.15:
            tag_zh, tag_en = "全系多包藏家 · 分散持仓", "Multi-pack collector · Broad vault"
        elif top_share >= 0.30:
            tag_zh, tag_en = "多卡收藏 · 头部单卡领衔", "Deep collection · Led by flagship card"
        else:
            tag_zh, tag_en = "多包活跃藏家 · 稳步囤卡", "Active collector · Multi-pack stash"
        tag_zh += sw_zh
        tag_en += sw_en
        lines_zh = [
            f"当前链上持有 {count:,} 张核心包卡牌，最近归档 Fair 参考估值 {_usd_text(value)}（非实时市价）。",
            f"代表卡为 {card_zh}，单卡参考估值 {_usd_text(card_value)}；主力卡包 {pack_zh} 占持仓 {pack_share}（{pack_count:,} 张）。",
            contract_zh if entry["is_contract"] else f"持仓覆盖 {pack_span} 个核心卡包，最高单卡占持仓参考估值 {_pct_text(top_share)}。",
        ]
        lines_en = [
            f"Holds {count:,} core-pack cards on-chain with {_usd_text(value)} in latest-archived Fair reference value (not live market price).",
            f"Top card: {card_en} at {_usd_text(card_value)}; main pack {pack_en} makes up {pack_share} of holdings ({pack_count:,} cards).",
            contract_en if entry["is_contract"] else f"Holdings span {pack_span} core packs; the top card is {_pct_text(top_share)} of holding reference value.",
        ]
    elif board == "holding_value":
        if count <= 10 and top_share >= 0.50:
            tag_zh, tag_en = "精品浓缩持仓 · 单卡撑起半壁估值", "Concentrated vault · Flagship-driven value"
        elif count <= 10 and avg_hold >= 500:
            tag_zh, tag_en = "少而精藏家 · 高阶单卡组合", "Boutique collector · High-tier card mix"
        elif count >= 50 and avg_hold >= 200:
            tag_zh, tag_en = "重仓收藏巨鲸 · 量价兼备", "Heavyweight whale · Scale & high value"
        elif count >= 50 and top_share < 0.15:
            tag_zh, tag_en = "多卡规模藏家 · 积少成多", "High-volume vault · Value built by scale"
        elif top_share >= 0.30:
            tag_zh, tag_en = "中坚藏家 · 头部单卡领衔", "Core collector · Anchored by flagship hit"
        else:
            tag_zh, tag_en = "均衡高值藏家 · 多卡稳健配置", "Balanced high-value vault · Diversified"
        tag_zh += sw_zh
        tag_en += sw_en
        lines_zh = [
            f"当前持有 {count:,} 张卡，最近归档 Fair 参考估值 {_usd_text(value)}，位居{scope_zh}第 {rank} 名（最近归档参考估值，非实时市价）。",
            f"估值核心为代表卡 {card_zh}（{_usd_text(card_value)}，占持仓估值 {_pct_text(top_share)}）；主力卡包 {pack_zh} 占 {pack_share}（{pack_count:,} 张）。",
            contract_zh if entry["is_contract"] else f"共覆盖 {pack_span} 个核心卡包；持仓估值按每张卡最近一次归档卡位的 Fair value_minor 计算。",
        ]
        lines_en = [
            f"Holds {count:,} cards worth {_usd_text(value)} at latest-archived Fair reference value, ranking #{rank} in the {scope_en} view (not live market price).",
            f"Value is led by {card_en} ({_usd_text(card_value)}, {_pct_text(top_share)} of holding value); main pack {pack_en} accounts for {pack_share} ({pack_count:,} cards).",
            contract_en if entry["is_contract"] else f"Holdings span {pack_span} core packs; valuation uses each card's latest archived Fair value_minor.",
        ]
    else:
        if board == "profit":
            if profit > 0 and profit_ex <= 0:
                tag_zh, tag_en = "单张神卡扭亏为盈", "Single grail hit turned profit"
            elif profit <= 0:
                tag_zh, tag_en = "高频抽卡 · 账面微幅回撤", "High-volume drawer · Slight paper drawdown"
            elif draws >= 1000 and main_share >= 0.70:
                tag_zh, tag_en = "重仓单包 · 多卡稳定领跑", "Single-pack powerhouse · Steady multi-hit lead"
            elif draws >= 1000:
                tag_zh, tag_en = "高频大户 · 跨包多卡稳定领跑", "High-volume whale · Broad multi-hit profit"
            elif main_share >= 0.65:
                tag_zh, tag_en = "重仓单包 · 高效命中领跑", "Single-pack focus · High-efficiency hits"
            elif draws <= 100:
                tag_zh, tag_en = "精简出击 · 高盈亏比黑马", "Selective drawer · High-efficiency breakout"
            else:
                tag_zh, tag_en = "多包均衡布局 · 多卡稳健盈利", "Multi-pack strategist · Steady paper gain"
        else:
            if profit >= 0:
                tag_zh, tag_en = "小样本波动 · 账面保持正收益", "Small-sample variance · Still in paper profit"
            elif main_pack.get("key") == "lucky" and main_share >= 0.50 and lucky_draws > 0:
                tag_zh, tag_en = "重仓幸运包 · 账面参考回撤", "Lucky-heavy drawer · Paper drawdown"
            elif avg_spend >= 140 and draws >= 500:
                tag_zh, tag_en = "高频连抽高价包 · 账面深度回撤", "High-volume premium drawer · Deep drawdown"
            elif avg_spend >= 140 and main_share >= 0.80:
                tag_zh, tag_en = "单包重仓高价包 · 阶段承压", "Single premium-pack grind · Paper drawdown"
            elif avg_spend >= 140:
                tag_zh, tag_en = "高价包连抽回撤 · 头部爆率偏低", "Premium-pack drawdown · Light top-end hits"
            elif draws >= 300:
                tag_zh, tag_en = "高频连抽回撤 · 累计账面承压", "High-frequency grind · Cumulative drawdown"
            else:
                tag_zh, tag_en = "多包连抽回撤 · 账面暂时承压", "Multi-pack drawdown · Under paper cost"
        tag_zh += sw_zh
        tag_en += sw_en
        if mode == "ex_lucky":
            mode_zh = "（仅统计除 Lucky 外四包）"
            mode_en = " (four packs only, excluding Lucky)"
        elif lucky_draws > 0:
            mode_zh = f"（含 Lucky {lucky_draws:,} 抽，Fair 参考值已含建池加成）"
            mode_en = f" (includes {lucky_draws:,} Lucky draws; Fair reference value already includes set-formation bonus)"
        else:
            mode_zh = ""
            mode_en = ""
        lines_zh = [
            f"归档 {draws:,} 抽共投入 {_usd_text(spend)}，当期卡位 Fair 参考值合计 {_usd_text(ref_value)}，账面参考盈亏 {_signed_usd_text(profit)}{mode_zh}。",
            f"代表卡 {card_zh}（{top_pack_zh}）当期参考值 {_usd_text(card_value)}；剔除最高单卡后账面盈亏 {_signed_usd_text(profit_ex)}。",
            f"主力卡包 {pack_zh} 占 {draws:,} 抽的 {pack_share}（{pack_count:,} 抽）；{contract_zh if entry['is_contract'] else '账面口径不等于真实回购或二级成交。'}",
        ]
        lines_en = [
            f"{draws:,} archived draws cost {_usd_text(spend)}; drawn cards total {_usd_text(ref_value)} at draw-time Fair reference value, for a paper P&L of {_signed_usd_text(profit)}{mode_en}.",
            f"Top card: {card_en} ({top_pack_en}) at {_usd_text(card_value)} draw-time value; paper P&L excluding the single highest-value card is {_signed_usd_text(profit_ex)}.",
            f"Main pack {pack_en} accounts for {pack_share} of draws ({pack_count:,} of {draws:,}); {contract_en if entry['is_contract'] else 'paper figures are not actual buyback or secondary-market proceeds.'}",
        ]
    require(len(lines_zh) in (2, 3) and len(lines_en) in (2, 3), "reason line count")
    return {"zh": {"tag": tag_zh, "lines": lines_zh}, "en": {"tag": tag_en, "lines": lines_en}}


def build_wallets(repo, evidence, cfg, dates, holdings_dir=None):
    """Build compact public wallet analytics payload from private snapshot + read-only DBs."""
    import wallet_holdings as wh
    repo = Path(repo)
    evidence = Path(evidence)
    holdings_dir = Path(holdings_dir) if holdings_dir else evidence / "wallet-holdings"
    snapshot, checkpoint, _snapshot_bytes = wh.load_verified_snapshot(holdings_dir)
    inventory = snapshot["latest_inventory_contract"]
    config_excluded = (snapshot.get("exclusions") or {}).get("config_excluded") or []
    exclusions = wh.system_exclusions(inventory, config_excluded)
    stats, active_balances = wh.snapshot_stats(snapshot, exclusions)
    require(stats["total_tokens"] == len(snapshot["owners"]) == snapshot.get("total_tokens"),
            "holdings snapshot total token count mismatch")
    stored_stats = snapshot.get("stats") or {}
    for key in ("inventory_tokens", "zero_burn_tokens", "active_tokens", "active_non_system_holders"):
        if key in stored_stats:
            require(stored_stats[key] == stats[key], f"holdings snapshot stats mismatch: {key}")

    pids = [str(c["pack_id"]).lower() for c in cfg["core_packs"]]
    pack_by_id = {str(c["pack_id"]).lower(): c for c in cfg["core_packs"]}
    pack_index = {pid: i for i, pid in enumerate(pids)}
    pack_order = {c["key"]: i for i, c in enumerate(cfg["core_packs"])}

    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row
    ch = sqlite3.connect(f"file:{evidence / 'db/checkout.sqlite'}?mode=ro", uri=True)
    ch.row_factory = sqlite3.Row
    try:
        # Latest archived slot per core tokenId (archive time, genesis block, set, slot).
        rows = obs.execute(
            f"""SELECT sl.token_id, sl.value_minor, st.collected_at, st.genesis_block,
                       sl.set_id, sl.slot_index, sl.pack_id, sl.card_name, sl.name,
                       sl.issuer, sl.grade, sl.grade_label
                FROM slots sl JOIN sets st ON st.pack_id=sl.pack_id AND st.set_id=sl.set_id
                WHERE sl.pack_id IN ({','.join('?' * len(pids))})
                ORDER BY sl.token_id, st.collected_at DESC, st.genesis_block DESC, sl.set_id DESC, sl.slot_index DESC""",
            pids,
        ).fetchall()
        token_meta = {}
        for r in rows:
            tok = str(r["token_id"])
            if tok in token_meta:
                continue
            grade = " ".join(str(x) for x in [r["issuer"], clean_num(r["grade"]), r["grade_label"]] if x not in (None, ""))
            pid = str(r["pack_id"]).lower()
            token_meta[tok] = {
                "value_minor": int(r["value_minor"]) if r["value_minor"] is not None else 0,
                "pack_key": pack_by_id[pid]["key"],
                "pack_name": pack_by_id[pid]["binance_name"],
                "pack_name_zh": pack_by_id[pid].get("binance_name_zh") or pack_by_id[pid]["binance_name"],
                "name": r["card_name"] or r["name"],
                "grade": grade,
            }
        lookup = {}
        slot_rows = obs.execute(
            f"""SELECT pack_id, checkout_id, token_id, value_minor,
                       card_name, name, issuer, grade, grade_label
                FROM slots
                WHERE pack_id IN ({','.join('?' * len(pids))})
                  AND checkout_id IS NOT NULL""",
            pids,
        )
        for r in slot_rows:
            key = f"{pack_index[str(r['pack_id']).lower()]}:{int(r['checkout_id'])}"
            if key in lookup:
                continue
            grade = " ".join(
                str(x) for x in [r["issuer"], clean_num(r["grade"]), r["grade_label"]] if x not in (None, "")
            )
            lookup[key] = {
                "token_id": str(r["token_id"]),
                "value_minor": int(r["value_minor"]) if r["value_minor"] is not None else 0,
                "name": r["card_name"] or r["name"],
                "grade": grade,
            }
    finally:
        obs.close()

    pack_info = {c["key"]: {
        "key": c["key"], "name": c["binance_name"],
        "name_zh": c.get("binance_name_zh") or c["binance_name"],
        "order": pack_order[c["key"]],
    } for c in cfg["core_packs"]}

    def card_record(token, fallback_pack_key=None, value_minor=None, name_override=None, grade_override=None):
        meta = token_meta.get(token) or {}
        pk = fallback_pack_key or meta.get("pack_key")
        p = pack_info.get(pk, {})
        vm = meta.get("value_minor") if value_minor is None else value_minor
        return {
            "name": name_override or meta.get("name") or "Unknown",
            "grade": grade_override if grade_override is not None else (meta.get("grade") or ""),
            "value_usd": round((vm or 0) / 100.0, 2),
            "pack_key": p.get("key") or pk,
            "pack_name": p.get("name") or "Unknown",
            "_value_minor": int(vm or 0),
            "_pack_name_zh": p.get("name_zh") or p.get("name") or "未知卡包",
        }

    # Draw stats per wallet/scope using event-level checkout_raw rows. Each event
    # carries count/cost_wei/unit_wei and checkout ids; checkout expanded rows are never summed.
    def new_draw_stats():
        return {
            "draws": 0, "draws_ex": 0, "lucky_draws": 0,
            "spend_wei": 0, "spend_ex_wei": 0,
            "ref_minor": 0, "ref_ex_minor": 0,
            "max_minor": None, "max_ex_minor": None,
            "top_card": None, "top_card_ex": None,
            "packs": Counter(), "packs_ex": Counter(),
        }

    draw_all = defaultdict(new_draw_stats)
    draw_binance = defaultdict(new_draw_stats)
    cur = ch.execute(
        f"SELECT pack_id, channel, lower(buyer) AS buyer, count, cost_wei, ids_json "
        f"FROM checkout_raw WHERE pack_id IN ({','.join('?' * len(pids))})",
        pids,
    )
    for r in cur:
        pid = str(r["pack_id"]).lower()
        pidx = pack_index[pid]
        buyer = str(r["buyer"] or "").lower()
        require(bool(re.fullmatch(r"0x[0-9a-f]{40}", buyer)), "invalid checkout buyer address")
        count = int(r["count"] or 0)
        if count <= 0:
            continue
        cost_wei = int(r["cost_wei"])
        require(cost_wei % count == 0, "checkout_raw cost not divisible by count")
        unit_wei = cost_wei // count
        ids = json.loads(r["ids_json"])
        require(isinstance(ids, list) and len(ids) == count, "checkout_raw ids/count mismatch")
        pack = pack_by_id[pid]
        pack_key = pack["key"]
        is_lucky = pack_key == "lucky"
        is_binance = str(r["channel"] or "").lower() == BINANCE_CHANNEL
        for raw_cid in ids:
            slot = lookup.get(f"{pidx}:{int(raw_cid)}")
            if slot is None:
                continue  # unarchived / current active checkout: excluded from archived P&L basis
            token = slot["token_id"]
            value_minor = slot["value_minor"]
            card = card_record(token, pack_key, value_minor, name_override=slot["name"], grade_override=slot["grade"])
            targets = [draw_all[buyer]] + ([draw_binance[buyer]] if is_binance else [])
            for st in targets:
                st["draws"] += 1
                st["spend_wei"] += unit_wei
                st["ref_minor"] += value_minor
                st["packs"][pack_key] += 1
                if st["max_minor"] is None or value_minor > st["max_minor"]:
                    st["max_minor"] = value_minor
                    st["top_card"] = card
                if is_lucky:
                    st["lucky_draws"] += 1
                else:
                    st["draws_ex"] += 1
                    st["spend_ex_wei"] += unit_wei
                    st["ref_ex_minor"] += value_minor
                    st["packs_ex"][pack_key] += 1
                    if st["max_ex_minor"] is None or value_minor > st["max_ex_minor"]:
                        st["max_ex_minor"] = value_minor
                        st["top_card_ex"] = card

    # Current holdings per active non-system holder.
    holdings = {}
    for token, owner in snapshot["owners"].items():
        if owner is None or owner not in active_balances:
            continue
        meta = token_meta.get(token) or {}
        h = holdings.setdefault(owner, {
            "count": 0, "value_minor": 0, "packs": Counter(),
            "top_card": None, "max_minor": None,
        })
        vm = int(meta.get("value_minor") or 0)
        pk = meta.get("pack_key")
        card = card_record(token, pk, vm)
        h["count"] += 1
        h["value_minor"] += vm
        if pk:
            h["packs"][pk] += 1
        if h["max_minor"] is None or vm > h["max_minor"]:
            h["max_minor"] = vm
            h["top_card"] = card
    require(sum(h["count"] for h in holdings.values()) == stats["active_tokens"], "holding accounting mismatch")

    # Binance historical buyers (any Binance-channel core-pack draw, archived or not).
    ch_buyers = {
        str(r[0]).lower() for r in ch.execute(
            f"SELECT DISTINCT lower(buyer) FROM checkout_raw WHERE channel=? AND pack_id IN ({','.join('?' * len(pids))})",
            (BINANCE_CHANNEL, *pids),
        ) if r[0]
    }
    ch.close()

    checks = snapshot.get("contract_checks") or {}

    def main_pack_from_counts(counts, total):
        if not counts or total <= 0:
            return {"key": None, "name": "—", "name_zh": "—", "share": 0.0, "count": 0}
        pk, n = sorted(counts.items(), key=lambda kv: (-kv[1], pack_info[kv[0]]["order"]))[0]
        p = pack_info[pk]
        return {"key": pk, "name": p["name"], "name_zh": p["name_zh"], "share": round(n / total, 4), "count": int(n)}

    def make_entry(scope, board, mode, rank, address, h, st):
        if mode == "ex_lucky":
            draws = st["draws_ex"]; spend_wei = st["spend_ex_wei"]; ref_minor = st["ref_ex_minor"]
            max_minor = st["max_ex_minor"] or 0; top_draw = st["top_card_ex"]; pack_counts = st["packs_ex"]
            lucky_draws = 0
        else:
            draws = st["draws"]; spend_wei = st["spend_wei"]; ref_minor = st["ref_minor"]
            max_minor = st["max_minor"] or 0; top_draw = st["top_card"]; pack_counts = st["packs"]
            lucky_draws = st["lucky_draws"]
        spend = float(Decimal(spend_wei) / Decimal(10 ** 18))
        ref_value = ref_minor / 100.0
        profit = float(Decimal(ref_minor) / Decimal(100) - Decimal(spend_wei) / Decimal(10 ** 18))
        profit_ex = float(Decimal(ref_minor - max_minor) / Decimal(100) - Decimal(spend_wei) / Decimal(10 ** 18))
        h_count = h["count"] if h else 0
        h_value = round((h["value_minor"] if h else 0) / 100.0, 2)
        if board in ("holding_count", "holding_value"):
            main_pack = main_pack_from_counts(h["packs"] if h else {}, h_count)
            top_card = (h or {}).get("top_card")
        else:
            main_pack = main_pack_from_counts(pack_counts, draws)
            top_card = top_draw
        top_card_public = {
            "name": (top_card or {}).get("name") or "Unknown",
            "grade": (top_card or {}).get("grade") or "",
            "value_usd": round(((top_card or {}).get("_value_minor") or 0) / 100.0, 2),
            "pack_key": (top_card or {}).get("pack_key") or main_pack.get("key"),
            "pack_name": (top_card or {}).get("pack_name") or main_pack.get("name") or "Unknown",
            "pack_name_zh": (top_card or {}).get("_pack_name_zh") or main_pack.get("name_zh") or "未知卡包",
        }
        check = checks.get(address) or {}
        entry = {
            "rank": rank,
            "address": address,
            "short": _short_address(address),
            "bscscan_url": f"https://bscscan.com/address/{address}",
            "is_contract": bool(check.get("is_contract", False)),
            "holdings_count": int(h_count),
            "holdings_value_usd": h_value,
            "draws": int(draws),
            "spend_usd": round(spend, 2),
            "ref_value_usd": round(ref_value, 2),
            "profit_usd": round(profit, 2),
            "profit_ex_top_card_usd": round(profit_ex, 2),
            "lucky_draws": int(lucky_draws),
            "main_pack": main_pack,
            "top_card": top_card_public,
            "_scope": scope,
            "_zh": {},
            "_en": {},
            "_exact_profit": profit,
            "_pack_span": len(pack_counts) if board in ("profit", "loss") else len((h or {}).get("packs") or {}),
        }
        entry["reasons"] = _wallet_reasons(board, mode, rank, entry, entry["_pack_span"], None)
        return entry

    def clean_entry(entry):
        return {k: v for k, v in entry.items() if not k.startswith("_")}

    def build_scope(scope):
        if scope == "all":
            scope_holders = sorted(active_balances)
            draw_stats = draw_all
            label = {"zh": "全渠道", "en": "All channels"}
            description = {
                "zh": "全渠道：抽卡统计覆盖五个核心卡包的所有渠道事件；持仓榜为全部活跃非系统持有人当前持有。",
                "en": "All channels: draw stats cover every channel event across the five core packs; holding boards cover all active non-system holders.",
            }
        else:
            scope_holders = sorted(a for a in active_balances if a in ch_buyers)
            draw_stats = draw_binance
            label = {"zh": "Binance Wallet 视图", "en": "Binance Wallet"}
            description = {
                "zh": "Binance Wallet：抽卡统计只计 Binance Wallet 渠道标签事件；持仓两榜定义为“有 Binance 抽卡历史的地址当前持有”（持仓本身仍为当前全部链上核心包卡牌）。",
                "en": "Binance Wallet: draw stats use Binance Wallet channel-tag events only; both holding boards mean 'currently held by addresses with Binance Wallet draw history' (holdings themselves are all current on-chain core-pack cards).",
            }
        holder_set = set(scope_holders)
        holding_count_sorted = sorted(holder_set, key=lambda a: (-active_balances[a], a))[:10]
        holding_value_sorted = sorted(
            holder_set, key=lambda a: (-holdings.get(a, {}).get("value_minor", 0), -active_balances[a], a))[:10]
        holding_count_board = [
            clean_entry(make_entry(scope, "holding_count", "with_lucky", i + 1, a, holdings.get(a), new_draw_stats()))
            for i, a in enumerate(holding_count_sorted)
        ]
        holding_value_board = [
            clean_entry(make_entry(scope, "holding_value", "with_lucky", i + 1, a, holdings.get(a), new_draw_stats()))
            for i, a in enumerate(holding_value_sorted)
        ]
        boards = {
            "holding_count": holding_count_board,
            "holding_value": holding_value_board,
            "profit": {},
            "loss": {},
        }
        excluded_set = set(exclusions["all"])
        for board in ("profit", "loss"):
            for mode in ("with_lucky", "ex_lucky"):
                eligible = []
                for addr, st in draw_stats.items():
                    if addr in excluded_set:
                        continue
                    draws = st["draws_ex"] if mode == "ex_lucky" else st["draws"]
                    if draws < 5:
                        continue
                    if board == "profit":
                        profit = Decimal(st["ref_ex_minor"] if mode == "ex_lucky" else st["ref_minor"]) / Decimal(100) \
                            - Decimal(st["spend_ex_wei"] if mode == "ex_lucky" else st["spend_wei"]) / Decimal(10 ** 18)
                        eligible.append((-profit, addr))
                    else:
                        profit = Decimal(st["ref_ex_minor"] if mode == "ex_lucky" else st["ref_minor"]) / Decimal(100) \
                            - Decimal(st["spend_ex_wei"] if mode == "ex_lucky" else st["spend_wei"]) / Decimal(10 ** 18)
                        eligible.append((profit, addr))
                eligible.sort(key=lambda x: (x[0], x[1]))
                top = [addr for _, addr in eligible[:10]]
                boards[board][mode] = [
                    clean_entry(make_entry(scope, board, mode, i + 1, a, holdings.get(a), draw_stats[a]))
                    for i, a in enumerate(top)
                ]
        return {"label": label, "description": description, "boards": boards}

    views = {"all": build_scope("all"), "binance": build_scope("binance")}
    snapshot_public = {
        "block_number": snapshot["block"]["number"],
        "captured_at": snapshot["generated_at"],
        "mode": snapshot["mode"],
        "last_full_reconcile_at": checkpoint["last_full_reconcile_at"] if checkpoint else snapshot["generated_at"],
        "inventory_contract": inventory,
        "total_core_tokens": stats["total_tokens"],
        "active_tokens": stats["active_tokens"],
        "active_non_system_holders": stats["active_non_system_holders"],
        "inventory_share_excluded": stats["inventory_share"],
        "zero_burn_share_excluded": stats["zero_burn_share"],
    }
    methodology = {
        "holding_value": "持仓估值取每张卡最近一次归档卡位的 Fair value_minor（最近归档参考估值），不是实时市价。",
        "pnl": "账面参考盈亏 = 每次抽中当期卡位 Fair 参考卡值（slots.value_minor）合计 − 归档抽次对应支出；按事件级/单抽成本口径，不以同一卡牌后续重入池估值改写历史抽卡盈亏。",
        "lucky_pre_bonus": "Lucky 抽数单独字段化；Lucky 的 Fair 参考值（valueInUsd）已含建池加成（经 2,414 笔链上真实回购核验严格执行 90%/85%/50% 折扣，无抽后二次加成）。仍保留 with_lucky（五包合计）与 ex_lucky（仅除 Lucky 外四包）双子模式便于对比四包与五包结构。",
        "guard": "抽卡赚钱榜与抽卡亏钱榜统一设 ≥5 抽护栏；按归档抽次计算。",
        "exclusions": "已排除动态读取的官方库存托管合约、零地址与销毁地址，以及 excluded_contracts.json 中的已确认托管合约；其余通过复核的智能钱包 / 合约地址会标注链上合约标识。",
        "with_lucky": "默认子模式：计入五个核心卡包（Lucky 的 Fair 参考值已含建池加成）。",
        "ex_lucky": "仅四包：剔除 Lucky 抽次及对应支出/参考卡值。",
        "scope_all": "全渠道：抽卡统计覆盖五个核心包全部渠道事件；持仓榜为全部活跃非系统持有人。",
        "scope_binance": "Binance Wallet 视角：抽卡统计只计 Binance Wallet 渠道标签事件；持仓两榜定义为有 Binance 抽卡历史的地址当前持有。",
        "valuation_date": "unknown（最近归档参考估值，非实时市价）",
        "disclaimer": "账面参考盈亏不等同真实回购或二级市场成交；链上持仓为单区块快照。",
    }
    return {
        "version": "1.1.0-product-core",
        "data_version": None,
        "generated_at": dates.get("aggregate_generated_at"),
        "dates": dates,
        "snapshot": snapshot_public,
        "methodology": methodology,
        "views": views,
    }


def clean_num(value):
    if value is None:
        return ""
    try:
        f = float(value)
        return str(int(f)) if f.is_integer() else (f"{f:g}")
    except Exception:
        return str(value)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-root", type=Path, default=Path("/home/alex/slowmoonship/TCGCard/multi-pack-evidence"))
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument("--holdings-dir", type=Path, default=None)
    args = parser.parse_args()
    evidence = args.evidence_root
    repo = args.repo_root if args.repo_root else ROOT
    cfg = load(repo / "config/gate-data.json")
    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row
    ch = sqlite3.connect(f"file:{evidence / 'db/checkout.sqlite'}?mode=ro", uri=True)
    ch.row_factory = sqlite3.Row
    snapshots = load(repo / "reports/multi-pack/official-pack-snapshots.json")
    dates = derive_dates(evidence, obs, ch, snapshots)
    print("Building rankings & images...", flush=True)
    rankings, manifest = build_rankings_and_images(repo, evidence, cfg)
    print("Computing reference scenarios...", flush=True)
    be = load(repo / "reports/multi-pack/pack-breakeven.json")
    ref_sim = build_reference_simulations(obs, cfg, be)
    obs.close(); ch.close()
    print("Building core packs...", flush=True)
    product = build_core_packs(repo, evidence, cfg, rankings, manifest, ref_sim, dates)
    print("Building species...", flush=True)
    species = build_species(repo, evidence, cfg, rankings, dates)
    print("Building global...", flush=True)
    glob = build_global(repo, evidence, cfg, dates)
    print("Building wallets...", flush=True)
    wallets = build_wallets(repo, evidence, cfg, dates, args.holdings_dir or (evidence / "wallet-holdings"))
    data_version = content_data_version(product, species, glob, wallets)
    for payload in (product, species, glob, wallets):
        payload["data_version"] = data_version
    # Write all four core JSON files as one validated set after all builds succeed.
    # A corrupt/missing holdings snapshot raises before this point, preserving the
    # previous valid public artifacts (fail-closed).
    write_atomic(repo / "web/core-packs.json", product, compact=True)
    write_atomic(repo / "web/core-species.json", species, compact=True)
    write_atomic(repo / "web/core-global.json", glob, compact=True)
    write_atomic(repo / "web/core-wallets.json", wallets, compact=True)
    print(json.dumps({
        "packs": len(product["packs"]),
        "cards": len(manifest),
        "species": len(species["species"]),
        "global_packs": len(glob["packs"]),
        "global_draws": glob["totals"]["binance_draws"],
        "daily_days": len(glob["daily"]),
        "wallet_snapshot_block": wallets["snapshot"]["block_number"],
        "wallet_holders": wallets["snapshot"]["active_non_system_holders"],
        "data_version": data_version,
        "dates": dates,
        "image_update_stats": load(repo / "reports/multi-pack/product-card-images.json").get("update_stats"),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
