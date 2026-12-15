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
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
BINANCE_CHANNEL = "0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501"
OBSERVED_ON = "2026-12-15"


def load(path):
    return json.loads(Path(path).read_text())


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


def build_rankings_and_images(repo, evidence, cfg):
    rankings_path = repo / "reports/multi-pack/pack-card-rankings.json"
    rankings = load(rankings_path)
    old_manifest = load(evidence / "reports/gate-data/card-image-manifest.json")
    old_manifest_by_key = {item["graded_card_key"]: item for item in old_manifest["items"]}
    web_cards = repo / "web/assets/cards"
    web_cards.mkdir(parents=True, exist_ok=True)

    product_manifest = {}
    for item in old_manifest["items"]:
        gk = item["graded_card_key"]
        src = evidence / "reports/gate-data" / item["cached_file"]
        dst = web_cards / f"{item['image_id']}.jpg"
        if not dst.exists():
            shutil.copyfile(src, dst)
        entry = dict(item)
        entry["cached_file"] = f"assets/cards/{item['image_id']}.jpg"
        entry["web_asset"] = entry["cached_file"]
        entry["cached_sha256"] = sha256_file(dst)
        entry["reused_previous_cache_or_222_faces"] = bool(item.get("reused_previous_cache_or_222_faces"))
        product_manifest[gk] = entry

    # Determine new targets: Binance-channel top10 + historical top10 + high/low top10.
    targets = []
    new_keys = defaultdict(set)
    pack_by_key = {p["key"]: p for p in rankings["packs"]}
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
                if gk not in product_manifest:
                    new_keys[c["key"]].add(gk)
        for list_key, label in [("high_value_top10", "high_value_top10"), ("low_value_top10", "low_value_top10")]:
            for i, x in enumerate(p[list_key]):
                gk = x["graded_card_key"]
                targets.append({"graded_card_key": gk, "pack_key": c["key"], "pack_name": c["binance_name"], "ranking": label, "rank": i + 1})
                if gk not in product_manifest:
                    new_keys[c["key"]].add(gk)

    if new_keys:
        obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
        obs.row_factory = sqlite3.Row
        candidate_lookup = {}
        for c in cfg["core_packs"]:
            p = pack_by_key[c["key"]]
            for x in p["common_complete_candidate_ranking"]:
                candidate_lookup[x["graded_card_key"]] = x
        for c in cfg["core_packs"]:
            wanted = new_keys.get(c["key"], set())
            if not wanted:
                continue
            groups = group_db_identities(obs, c["pack_id"], wanted)
            for gk in sorted(wanted):
                rows = groups.get(gk, [])
                if not rows:
                    raise RuntimeError(f"could not locate DB rows for new image target {gk} ({c['key']})")
                rep = next((r for r in sorted(rows, key=lambda r: (-int(r["set_id"]), -int(r["slot_index"]))) if r["image_url"]), None)
                if not rep:
                    raise RuntimeError(f"new target {gk} has no source image URL")
                url = rep["image_url"]
                dst = web_cards / f"{gk}.jpg"
                if not dst.exists():
                    raw, _ = fetch_bytes(url)
                    src_hash, _ = thumbnail_from_bytes(raw, dst)
                else:
                    raw = dst.read_bytes()
                    src_hash = sha256_bytes(raw)
                cand = candidate_lookup.get(gk, {})
                names = {
                    "zh": cand.get("names", {}).get("zh"),
                    "en": cand.get("names", {}).get("en") or rep["card_name"],
                    "original": cand.get("names", {}).get("original"),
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
                    "cached_sha256": sha256_file(dst),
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
                }
                product_manifest[gk] = entry

    # Recompute appearances for all targets.
    for item in product_manifest.values():
        item["appearances"] = []
    for t in targets:
        product_manifest[t["graded_card_key"]]["appearances"].append({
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
                "cached_file": f"assets/cards/{mi['image_id']}.jpg",
                "source_url": mi["source"]["source_url"],
                "download_status": "downloaded_thumbnail_cached",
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
            if c["key"] != "lucky" and med is not None:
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
            "are 90% first-hour current-rule models only, not actual quotes. Lucky has no modeled buyback range."
        )

    write(rankings_path, rankings, compact=False)

    manifest_out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "version": "v1.1.0-product-core",
        "data_status": "verified_real_source_images_cached_in_repo_web_assets",
        "policy": "Real Fair API graded-slab renders from the same slot title/grade identity as the ranked card. "
                  "Only target identities newly needed for Binance-channel top5/top10 were added; existing 134 cached "
                  "images, sources and hashes were reused. Browser paths are relative assets/cards/*.jpg.",
        "existing_reused_count": len(old_manifest["items"]),
        "new_target_count": len(product_manifest) - len(old_manifest["items"]),
        "unique_target_identities": len(product_manifest),
        "downloaded_ok": sum(1 for x in product_manifest.values() if x.get("download_status") in ("downloaded_real_source_thumbnail", "downloaded_thumbnail_cached")),
        "download_failed": 0,
        "items": [product_manifest[k] for k in sorted(product_manifest)],
    }
    write(repo / "reports/multi-pack/product-card-images.json", manifest_out, compact=False)
    return rankings, product_manifest


def build_reference_simulations(obs, cfg, be):
    """Recompute reference-value sum summaries with the same simulator as GATE-DATA."""
    so_path = Path(tempfile.gettempdir()) / "opencode" / "libgate_product.so"
    so_path.parent.mkdir(parents=True, exist_ok=True)
    src = ROOT / "scripts/multi_pack/sim_gate.c"
    if not so_path.exists() or so_path.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(["gcc", "-O3", "-shared", "-fPIC", "-o", str(so_path), str(src)], check=True)
    lib = ctypes.CDLL(str(so_path))
    lib.simulate_base_sums.argtypes = [ctypes.POINTER(ctypes.c_int64), ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.POINTER(ctypes.c_int64)]
    lib.simulate_base_sums.restype = ctypes.c_int

    out = {}
    for c in cfg["core_packs"]:
        pid = c["pack_id"]
        price = c["price_usdt"]
        rows = obs.execute("SELECT set_id,value_minor FROM slots WHERE pack_id=? ORDER BY set_id,slot_index", (pid,)).fetchall()
        sets = defaultdict(list)
        for r in rows:
            if r["value_minor"] is not None:
                sets[int(r["set_id"])].append(int(r["value_minor"]))
        total_sets = obs.execute("SELECT count(*) FROM sets WHERE pack_id=?", (pid,)).fetchone()[0]
        pack_out = {}
        for n in (1, 10, 100):
            principal_cents = int(round(price * 100)) * n
            if n == 1:
                hist = Counter(int(r["value_minor"]) for r in rows if r["value_minor"] is not None)
            else:
                hist = Counter()
                trials = 5000 if total_sets <= 200 else 2000
                for sid in sorted(sets):
                    vals = sets[sid]
                    if len(vals) < n:
                        continue
                    m = len(vals)
                    seed = (zlib.crc32(f"{pid}:{sid}:{n}".encode()) & 0xFFFFFFFF) | 1
                    arr = (ctypes.c_int64 * m)(*vals)
                    out_arr = (ctypes.c_int64 * trials)()
                    rc = lib.simulate_base_sums(arr, m, n, trials, seed, out_arr)
                    if rc != 0:
                        raise RuntimeError(f"simulate_base_sums failed {pid} {n} {sid} {rc}")
                    cnt = Counter(out_arr)
                    for s, cc in cnt.items():
                        hist[int(s)] += m * cc
            summary = summarize_weighted(hist, principal_cents)
            expected = next(p for p in be["core_packs"] if p["key"] == c["key"])["draw_scenarios"][str(n)]["reference_value_break_even"]["break_even_probability"]
            if expected is not None and abs(summary["break_even_probability"] - expected) > 1e-5:
                raise RuntimeError(f"reference simulation mismatch {c['key']} {n}: {summary['break_even_probability']} vs {expected}")
            pack_out[str(n)] = summary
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
    if pack_key != "lucky":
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


def build_core_packs(repo, evidence, cfg, rankings, manifest, reference_sim):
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
                "observed_on": OBSERVED_ON,
                "sha256": sha256_file(lucky_svg),
            }
        else:
            info = pack_image_asset(c["key"], c["pack_id"], packs_assets_dir / f"{c['key']}.webp", pack_objects, Path(tempfile.gettempdir()) / "opencode/pack-core-cache")
            info["observed_on"] = OBSERVED_ON
            pack_image_info[c["key"]] = info

    packs = []
    comparison_rows = []
    first_hour_rank = {}
    modeled = [c["key"] for c in cfg["core_packs"] if c["key"] != "lucky"]
    ranked = sorted(modeled, key=lambda k: -(be_by_key[k]["draw_scenarios"]["1"]["buyback_scenarios"]["first_hour"]["break_even_probability"]))
    for i, k in enumerate(ranked):
        first_hour_rank[k] = i + 1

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

        # First hour / Lucky reference panel.
        draw1 = be_pack["draw_scenarios"]["1"]
        ref1 = draw1["reference_value_break_even"]
        ref_summary = reference_sim[key]
        if key == "lucky":
            first_hour = None
            reference_panel = {
                "break_even_probability": ref1["break_even_probability"],
                "status": ref1["status"],
                "label": "历史参考卡值达到本金的比例",
                "principal_usd": c["price_usdt"],
                "historical": {
                    "median_usd": hist_snap["median_usd"],
                    "mean_usd": hist_snap["mean_usd"],
                    "min_usd": hist_snap["min_usd"],
                    "max_usd": hist_snap["max_usd"],
                },
                "note": "Lucky 抽中后可能有额外价值提升，具体规则尚未核实；暂不展示回购金额和回购概率。",
            }
        else:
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
                "observed_on": official.get("snapshot_date") or OBSERVED_ON,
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
                "lucky_pre_bonus_note": "Lucky 的 Fair valueInUsd 是抽中后额外提升前的基础值。" if key == "lucky" else None,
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
                "official_observed_on": OBSERVED_ON,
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
                "lucky_buyback_model": "unknown" if key == "lucky" else "modeled_retrospective_current_rule",
            },
            "sources_short": {
                "machine_name": c["machine_name"],
                "pack_id": c["pack_id"],
                "official_snapshot_on": OBSERVED_ON,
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
            "first_hour_rank": first_hour_rank.get(key),
            "in_buyback_ranking": key in first_hour_rank,
            "buyback_unknown_reason": None if first_hour else "Lucky 抽中后额外价值提升机制尚未核实，正式回购模型未知。",
            "official_expected_value_metadata_usd": official.get("expected_value_metadata_usd"),
            "historical_mean_reference_value_usd": hist_snap["mean_usd"],
        })

    old_targets = [x for x in manifest.values() if not x.get("new_in_product_core_binance_rankings")]
    new_targets = [x for x in manifest.values() if x.get("new_in_product_core_binance_rankings")]
    product = {
        "version": "1.1.0-product-core",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "snapshot_observed_on": OBSERVED_ON,
        "scope_note": "仅展示五种宝可梦核心卡包：Bronze、Silver、Gold、Lucky、Storm。",
        "image_provenance": {
            "policy": "Real Fair API graded-slab renders from the same slot/title/grade identity; no substitute Pokémon art or AI images.",
            "unique_targets": len(manifest),
            "existing_reused": len(old_targets),
            "existing_catalogue_matched": sum(1 for x in old_targets if x.get("matched_catalogue")),
            "existing_provisional": sum(1 for x in old_targets if not x.get("matched_catalogue")),
            "new_targets": len(new_targets),
            "all_targets_cached_in_repo_web_assets": sum(1 for x in manifest.values() if (repo / "web" / x["cached_file"]).is_file()),
        },
        "packs": packs,
        "comparison": comparison_rows,
        "rules": {
            "as_of": rules.get("as_of") or OBSERVED_ON,
            "current_rule_scope": rules.get("current_rule_scope"),
            "rates": rules.get("rates"),
            "gas": rules.get("gas"),
            "fees": rules.get("fees"),
            "rounding": rules.get("rounding"),
            "lucky_special_mechanics": rules.get("lucky_mechanicals") or rules.get("lucky_special_mechanics"),
        },
        "methodology": {
            "historical_vs_official": "历史统计来自已归档完成 Set 的 Fair 参考值；官方公开快照是 2026-12-15 观测的当前页面/API 字段；两者不可混用。",
            "observed_frequency": "高频卡牌排名是历史已完成 Set 卡位中的已观察频率，不是当前剩余卡池的实时抽取概率。",
            "binance_scope": "币安渠道历史口径仅统计已完成 Set 中能匹配币安渠道标签的抽取卡位；全部渠道口径使用该共享机器所有已完成 Set 卡位。两个排行榜分别排序和计算分母。",
            "buyback_model": "首小时/1–24 小时/24–72 小时回购数字是按当前官方规则对历史全渠道卡池的回算情景，不是历史实际到账，也不是币安渠道独立模型。",
            "reference_value": "卡牌历史参考卡值是 Fair valueInUsd，估值日期 unknown；与回购模型金额分开显示。",
            "lucky": "Lucky 抽中后逐卡 BBBV 提升未公开，正式回购概率和金额保持未知；仅展示历史参考卡值口径。",
            "bbbv_matching_limitation": "公开 pull-history 样本只提供 tokenId、名称、档位、BBBV 与图片链接，不含 checkoutId 或 Set ID，无法把每条 pull 精确关联到某次抽取或某个历史 Set。当前验证仍沿用既有模型口径：同一 NFT 在任一历史已完成 Set 中的 Fair valueInUsd 与 draw BBBV 相等即记为匹配样本（不是精确逐笔关联）。该限制已记录并在方法说明中保留。",
            "actual_buyback": "没有逐笔闭环的真实回购到账样本；模型回本概率不是实际现金回本率。",
            "official_snapshot": "官方公开快照字段（含 expectedValueInUsd 元数据、activeSetExpectedValueInUsd、live-pool max BBBV、官方档位概率）带 2026-12-15 观测时间；Lucky 当前 EV/最高值/档位为未知，不补零。",
        },
        "sources": rules.get("source_records") or {},
    }
    write(repo / "web/core-packs.json", product)
    return product


def build_species(repo, evidence, cfg, rankings):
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
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "snapshot_observed_on": OBSERVED_ON,
        "frequency_scope_note": "出现频率按已完成历史 Set 全部渠道卡位统计（联名卡由卡上宝可梦平分），不是当前剩余卡池概率。",
        "packs": [pack_meta[k] for k in pack_keys],
        "all": {"slots": all_slots, "identified_slots": global_identified},
        "species": species,
        "frequency": frequency,
        "cards": {**cards_by_pack, "all": all_cards},
    }
    write(repo / "web/core-species.json", result)
    return result


def build_global(repo, evidence, cfg):
    ch = sqlite3.connect(f"file:{evidence / 'db/checkout.sqlite'}?mode=ro", uri=True)
    ch.row_factory = sqlite3.Row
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
    cur = ch.execute(
        f"SELECT pack_id,block_number,count,cost_wei FROM checkout WHERE channel=? AND pack_id IN ({placeholders})",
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
    # full date range from earliest to latest day present
    if daily_map:
        from datetime import date, timedelta
        first = date.fromisoformat(min(daily_map))
        last = date.fromisoformat(max(daily_map))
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
            daily.append(item)
            day += timedelta(days=1)
    else:
        daily = []
    last_block = max((t["last_block"] for t in totals.values() if t["last_block"]), default=None)
    first_block = min((t["first_block"] for t in totals.values() if t["first_block"]), default=None)
    result = {
        "version": "1.1.0-product-core",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "observed_on": OBSERVED_ON,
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
            "log_scan_hi_block": 139462486,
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
        "notes": [
            "只统计五个核心宝可梦卡包在 Binance Wallet 渠道标签下的 CheckoutSuccess 事件。",
            "事件记录金额来自 CheckoutSuccess 的 cost 字段，未逐笔与 USDT Transfer 对账，不等同于已核验的实际付款到账。",
            "共享付款代理合约同时服务多个卡包与渠道；这里明确限定为五个核心卡包与 Binance Wallet 渠道标签。",
            "抽取数量按事件中的 count（抽数）汇总；付款笔数按 CheckoutSuccess 事件条数汇总。",
            "官方公开快照观测时间与链上事件扫描时间分开；本页展示的是历史事件聚合，不是当前剩余卡池概率。",
        ],
    }
    write(repo / "web/core-global.json", result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-root", type=Path, default=Path("/home/alex/slowmoonship/TCGCard/multi-pack-evidence"))
    args = parser.parse_args()
    evidence = args.evidence_root
    repo = ROOT
    cfg = load(repo / "config/gate-data.json")
    print("Building rankings & images...", flush=True)
    rankings, manifest = build_rankings_and_images(repo, evidence, cfg)
    print("Computing reference scenarios...", flush=True)
    be = load(repo / "reports/multi-pack/pack-breakeven.json")
    obs = sqlite3.connect(f"file:{evidence / 'db/observatory.sqlite'}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row
    ref_sim = build_reference_simulations(obs, cfg, be)
    obs.close()
    print("Building core packs...", flush=True)
    product = build_core_packs(repo, evidence, cfg, rankings, manifest, ref_sim)
    print("Building species...", flush=True)
    species = build_species(repo, evidence, cfg, rankings)
    print("Building global...", flush=True)
    glob = build_global(repo, evidence, cfg)
    print(json.dumps({
        "packs": len(product["packs"]),
        "cards": len(manifest),
        "species": len(species["species"]),
        "global_packs": len(glob["packs"]),
        "global_draws": glob["totals"]["binance_draws"],
        "daily_days": len(glob["daily"]),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
