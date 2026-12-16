#!/usr/bin/env python3
"""Refresh current public official snapshots for the five core packs.

Fetches the public Renaiss v2 pack API and public Gacha page for the four
publicly readable packs (Lucky remains builder-gated/unknown). Buyback rule
changes are detected before any repository config is written; if a rule change
is detected the script exits with code 2 and records an anomaly so affected
buyback model results are not published until the rule is re-verified.
"""
import argparse, json, re, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_BASE = "https://api.renaiss.xyz/v2/gacha/packs"
EXPECTED_BUYBACK = [
    {"buybackPercentage": 90, "buybackExpiredInSeconds": 3600},
    {"buybackPercentage": 85, "buybackExpiredInSeconds": 86400},
    {"buybackPercentage": 50, "buybackExpiredInSeconds": 259200},
]

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def fetch(url, attempts=3, timeout=30):
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json,text/html"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace"), r.status
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(1.0 + attempt)
    raise RuntimeError(f"GET {url} failed: {last}")

def extract_flight(html):
    parts = []
    for m in re.finditer(r"self\.__next_f\.push\((\[.*?\])\)\s*</script>", html, re.S):
        try:
            arr = json.loads(m.group(1))
            if len(arr) >= 2 and isinstance(arr[1], str):
                parts.append(arr[1])
        except Exception:
            continue
    return "".join(parts)

def extract_pool(text):
    i = text.find('"pool":[')
    if i < 0:
        raise ValueError("live pool not found in public gacha page")
    start = text.find("[", i)
    depth = 0; j = start; in_str = False; esc = False
    while j < len(text):
        c = text[j]
        if in_str:
            if esc: esc = False
            elif c == "\\": esc = True
            elif c == '"': in_str = False
        else:
            if c == '"': in_str = True
            elif c == "[": depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    break
        j += 1
    return json.loads(text[start:j+1])

def extract_subpack(text):
    i = text.find('"subpack":{')
    if i < 0:
        return None
    start = text.find("{", i)
    depth = 0; j = start; in_str = False; esc = False
    while j < len(text):
        c = text[j]
        if in_str:
            if esc: esc = False
            elif c == "\\": esc = True
            elif c == '"': in_str = False
        else:
            if c == '"': in_str = True
            elif c == "{": depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
        j += 1
    return json.loads(text[start:j+1])


def rule_anomalies(key, pack, expected_pack_id=None):
    anomalies = []
    if expected_pack_id and pack.get("onChainPackId", "").lower() != expected_pack_id.lower():
        anomalies.append({"type": "pack_id_changed", "pack": key, "expected": expected_pack_id, "observed": pack.get("onChainPackId")})
    buyback = pack.get("buybackConfig") or []
    if buyback != EXPECTED_BUYBACK:
        anomalies.append({"type": "buyback_rule_changed", "pack": key, "expected": EXPECTED_BUYBACK, "observed": buyback})
    if pack.get("instantBuybackPercentage") not in (None, 90):
        anomalies.append({"type": "instant_buyback_changed", "pack": key, "observed": pack.get("instantBuybackPercentage")})
    return anomalies

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/home/alex/slowmoonship/TCGCard/multi-pack-evidence")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--metrics-out", default="")
    ap.add_argument("--api-base", default=API_BASE)
    ap.add_argument("--page-base", default="https://www.renaiss.xyz/gacha/")
    args = ap.parse_args()
    root = Path(args.root); repo = Path(args.repo)
    cfg_path = repo / "config/gate-data.json"
    cfg = json.loads(cfg_path.read_text())
    observed_at = now_iso(); observed_date = observed_at[:10]
    t0 = time.time(); requests_count = 0
    updates = {}
    anomalies = []
    try:
        for c in cfg["core_packs"]:
            key = c["key"]; slug = c.get("gacha_slug")
            old_snap = c["official_snapshot"]
            if key == "lucky" or not slug:
                # Keep unknown fields unknown; record that public snapshot was not available.
                new_snap = dict(old_snap)
                new_snap["snapshot_observed_at"] = observed_at
                new_snap["snapshot_date"] = observed_date
                new_snap["observed_result"] = "not_public_builder_gated_unchanged"
                updates[key] = {"snapshot": new_snap, "raw": None, "html": None, "pool": None}
                continue
            raw, status = fetch(args.api_base + "/" + slug); requests_count += 1
            pack = json.loads(raw)["cardPack"]
            html, hstatus = fetch(args.page_base + slug); requests_count += 1
            flight = extract_flight(html)
            pool = extract_pool(flight)
            subpack = extract_subpack(flight)
            anomalies.extend(rule_anomalies(key, pack, c["pack_id"]))
            buyback = pack.get("buybackConfig") or []
            vals = [int(x["buybackBaseValueInUsd"]) for x in pool if x.get("buybackBaseValueInUsd") not in (None, "")]
            if not vals:
                raise RuntimeError(f"empty live pool for {key}")
            new_snap = dict(old_snap)
            new_snap.update({
                "snapshot_observed_at": observed_at,
                "snapshot_date": observed_date,
                "machine_name": pack.get("name"),
                "price_usdt": int(pack["priceInUsdt"]) / 1e18,
                "expected_value_metadata_usd": int(pack["expectedValueInUsd"]) / 100.0,
                "active_set_expected_value_usd": int(pack.get("activeSetExpectedValueInUsd", 0)) / 100.0 if pack.get("activeSetExpectedValueInUsd") is not None else None,
                "current_live_pool_max_bbbv_usd": max(vals) / 100.0,
                "current_live_pool_snapshot_count": len(pool),
                "tiers": {t["name"]: {"min": t["priceRangeInUsd"]["min"], "max": t["priceRangeInUsd"]["max"]} for t in pack.get("tiers", [])},
                "official_tier_chances": subpack,
                "buyback_config": buyback,
                "instant_buyback_pct": pack.get("instantBuybackPercentage") or (buyback[0]["buybackPercentage"] if buyback else None),
                "public_api_tiers": pack.get("tiers"),
                "public_status": "verified_public_gacha_snapshot",
                "observed_result": "refreshed_public_api_and_gacha_page",
            })
            updates[key] = {"snapshot": new_snap, "raw": raw, "html": html, "flight": flight, "pool": pool, "pack": pack}
        summary = {
            "time": observed_at, "elapsed_seconds": round(time.time() - t0, 3),
            "success": not anomalies, "requests": requests_count,
            "packs_refreshed": [k for k, v in updates.items() if v.get("snapshot", {}).get("observed_result") == "refreshed_public_api_and_gacha_page"],
            "anomalies": anomalies,
        }
        if anomalies:
            # Do not write any snapshot/config/raw change when a rule anomaly is found.
            summary["published"] = False
            print(json.dumps(summary, ensure_ascii=False, indent=1))
            if args.metrics_out:
                Path(args.metrics_out).write_text(json.dumps(summary, ensure_ascii=False, indent=1))
            return 2
        # Persist refreshed raw evidence and gacha metadata.
        meta_path = root / "raw/gacha-pack-meta.json"
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"pages": {}}
        for c in cfg["core_packs"]:
            key = c["key"]; slug = c.get("gacha_slug"); u = updates[key]
            if not u.get("raw"): continue
            (root / "raw/gate-data" / f"pack-{slug}.json").write_text(u["raw"])
            (root / f"raw/gacha-{slug}.html").write_text(u["html"])
            pages = meta.setdefault("pages", {})
            old_page = pages.get(slug, {})
            pack = u["pack"]
            page = dict(old_page)
            page.update({
                "id": pack.get("id"), "name": pack.get("name"), "onChainPackId": pack.get("onChainPackId"),
                "priceInUsdt": pack.get("priceInUsdt"), "expectedValueInUsd": pack.get("expectedValueInUsd"),
                "packType": pack.get("packType"), "stage": pack.get("stage"),
                "activeFrom": pack.get("activeFrom"), "activeUntil": pack.get("activeUntil"),
                "instantBuybackPercentage": pack.get("instantBuybackPercentage"),
                "tiersConfig": old_page.get("tiersConfig"),
                "vendingMachineAddress": pack.get("vendingMachineAddress") or old_page.get("vendingMachineAddress"),
                "price_usdt": int(pack["priceInUsdt"]) / 1e18,
                "expected_value_usd": int(pack["expectedValueInUsd"]) / 100.0,
                "tiers_bounds": old_page.get("tiers_bounds"),
                "official_tier_chances": extract_subpack(u["flight"]) or old_page.get("official_tier_chances"),
                "live_pool_snapshot": u["pool"],
                "url": f"https://www.renaiss.xyz/gacha/{slug}",
                "fetched_at": observed_at,
                "public_api_snapshot": pack,
            })
            pages[slug] = page
        meta["fetched_at"] = observed_at
        tmp = meta_path.with_suffix(".partial"); tmp.write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":"))); tmp.replace(meta_path)
        for c in cfg["core_packs"]:
            c["official_snapshot"] = updates[c["key"]]["snapshot"]
        cfg["generated_at"] = observed_date
        cfg.setdefault("dates", {})["official_gacha_snapshot_date"] = observed_date
        cfg.setdefault("dates", {})["official_snapshot_observed_at"] = observed_at
        tmp_cfg = cfg_path.with_suffix(".partial")
        tmp_cfg.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n")
        tmp_cfg.replace(cfg_path)
        summary["published"] = True
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        if args.metrics_out:
            Path(args.metrics_out).write_text(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:
        summary = {"time": observed_at, "elapsed_seconds": round(time.time() - t0, 3), "success": False, "requests": requests_count, "published": False, "error": f"{type(exc).__name__}: {exc}", "anomalies": anomalies}
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        if args.metrics_out:
            Path(args.metrics_out).write_text(json.dumps(summary, ensure_ascii=False, indent=1))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
