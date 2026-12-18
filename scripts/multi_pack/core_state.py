#!/usr/bin/env python3
"""Five-pack public state builder, strict validator and candidate publisher.

The state tree is intentionally small and self-contained:
  core-packs.json, core-species.json, core-global.json,
  image-index.json, manifest.json, assets/cards/*.jpg, assets/packs/*.

Validation is field-aware, not extension-based: it rejects private keys,
local absolute paths, RPC/API secrets, unexpected files, mismatched data
versions/dates and any hash/size inconsistency. Publishing creates one atomic
git commit on the candidate branch only after the complete tree validates.
"""
import argparse, hashlib, json, re, shutil, subprocess, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE_FILES = ("core-packs.json", "core-species.json", "core-global.json")
WALLETS_FILE = "core-wallets.json"
ALLOWED_TOP = set(CORE_FILES) | {WALLETS_FILE, "manifest.json", "image-index.json"}
ASSET_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".svg"}
SENSITIVE_KEYS = {
    "buyer", "buyer_address", "tx_from", "tx_hash", "wallet", "wallet_address",
    "raw_logs", "receipts", "private_key", "rpc_key", "rpc_endpoints", "api_key",
    "secret", "authorization", "cookie", "password", "token_secret",
    "address", "holder", "holders", "owner", "owners", "recipient", "recipients",
    "short", "bscscan_url",
}
WALLETS_SENSITIVE_KEYS = (SENSITIVE_KEYS - {"address", "short", "bscscan_url"}) | {
    "wallets", "all_wallets", "txhash", "transaction_hash", "tx", "transactions",
    "receipt", "logs", "raw", "raw_log", "seed", "mnemonic",
}
ZERO_ADDRESS = "0x" + "0" * 40
BURN_ADDRESSES = {
    ZERO_ADDRESS,
    "0x000000000000000000000000000000000000dead",
    "0xdead000000000000000042069420694206942069",
}
HEX64_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
ADDRESS_RE = re.compile(r"^0x[0-9a-f]{40}$")
CORE_PACK_KEYS = ("bronze", "silver", "gold", "lucky", "storm")
WALLETS_TOP_KEYS = {"version", "data_version", "generated_at", "dates", "snapshot", "methodology", "views"}
WALLETS_SNAPSHOT_KEYS = {
    "block_number", "captured_at", "mode", "last_full_reconcile_at", "inventory_contract",
    "total_core_tokens", "active_tokens", "active_non_system_holders",
    "inventory_share_excluded", "zero_burn_share_excluded",
}
WALLETS_METHODOLOGY_KEYS = {
    "holding_value", "pnl", "lucky_pre_bonus", "guard", "exclusions", "with_lucky",
    "ex_lucky", "scope_all", "scope_binance", "valuation_date", "disclaimer",
}
WALLETS_ENTRY_KEYS = {
    "rank", "address", "short", "bscscan_url", "is_contract", "holdings_count",
    "holdings_value_usd", "draws", "spend_usd", "ref_value_usd", "profit_usd",
    "profit_ex_top_card_usd", "lucky_draws", "main_pack", "top_card", "reasons",
}
WALLETS_MAIN_PACK_KEYS = {"key", "name", "name_zh", "share", "count"}
WALLETS_TOP_CARD_KEYS = {"name", "grade", "value_usd", "pack_key", "pack_name", "pack_name_zh"}
BOARD_LIST_COUNT = 12
MAX_ENTRIES_PER_BOARD = 10
MAX_TOTAL_ENTRIES = 120
FORBIDDEN_VALUE_PATTERNS = [
    (re.compile(r"/home/"), "ubuntu/home absolute path"),
    (re.compile(r"/Users/"), "local absolute path"),
    (re.compile(r"/root/"), "local absolute path"),
    (re.compile(r"file://"), "local file URI"),
    (re.compile(r"https?://(?:127\.0\.0\.1|localhost)\b"), "local URL"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{10,}"), "GitHub credential"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{10,}"), "GitHub credential"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"64a9df0874fb4a93b9d0a3849de012d3"), "RPC credential"),
    (re.compile(r"bsc-mainnet\.nodereal\.io/v1/"), "RPC endpoint with credential"),
]
SAFE_PUBLIC_URL_PREFIXES = (
    "https://",
)

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def load(path):
    return json.loads(Path(path).read_text())

def write_atomic(path, obj, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":") if compact else None,
                      indent=None if compact else 1, allow_nan=False)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(text)
    tmp.replace(path)

def _validate_public_value(value, path="$"):
    problems = []
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in SENSITIVE_KEYS:
                problems.append(f"sensitive key {path}.{key}")
            problems.extend(_validate_public_value(child, f"{path}.{key}"))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            problems.extend(_validate_public_value(child, f"{path}[{i}]"))
    elif isinstance(value, str):
        for pattern, label in FORBIDDEN_VALUE_PATTERNS:
            if pattern.search(value):
                problems.append(f"forbidden {label} at {path}")
                break
    return problems


def _validate_wallet_value(value, path, problems):
    """Recursive privacy scan for core-wallets.json (tx hashes, sensitive keys, full arrays)."""
    if isinstance(value, dict):
        for key, child in value.items():
            low = str(key).lower()
            if low in WALLETS_SENSITIVE_KEYS:
                problems.append(f"sensitive key {path}.{key}")
            if low in {"wallets", "all_wallets", "holders"} and isinstance(child, list):
                problems.append(f"full wallet array key {path}.{key}")
            _validate_wallet_value(child, f"{path}.{key}", problems)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            _validate_wallet_value(child, f"{path}[{i}]", problems)
    elif isinstance(value, str):
        for pattern, label in FORBIDDEN_VALUE_PATTERNS:
            if pattern.search(value):
                problems.append(f"forbidden {label} at {path}")
                break
        if HEX64_RE.search(value):
            problems.append(f"64-hex value rejected at {path}")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite(value):
    return _is_number(value) and value == value and value not in (float("inf"), float("-inf"))


def _is_nonneg_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


PNL_BUCKET_KEYS = (
    "gt_1000", "pos_100_1000", "pos_0_100", "zero",
    "neg_0_100", "neg_100_1000", "lt_neg_1000",
)
DRAW_TIER_MAIN_KEYS = ("1", "2_9", "10_99", "100_plus")
DRAW_TIER_SUB_KEYS = ("1000_plus",)
ETH_ADDR_ANY_RE = re.compile(r"(?<![0-9a-fA-F])0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")


def _scan_overview_no_address(value, path, problems):
    if isinstance(value, dict):
        for k, child in value.items():
            if str(k).lower() in SENSITIVE_KEYS:
                problems.append(f"sensitive key {path}.{k}")
            _scan_overview_no_address(child, f"{path}.{k}", problems)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            _scan_overview_no_address(child, f"{path}[{i}]", problems)
    elif isinstance(value, str):
        if ETH_ADDR_ANY_RE.search(value):
            problems.append(f"wallet address literal rejected at {path}")
        if HEX64_RE.search(value):
            problems.append(f"64-hex literal rejected at {path}")


def validate_wallet_pnl_overview(overview, problems):
    """Validate pure-aggregate core-global.json wallet_pnl_overview structure & conservation."""
    if not isinstance(overview, dict):
        problems.append("core-global.json missing wallet_pnl_overview object")
        return
    _scan_overview_no_address(overview, "core-global.json.wallet_pnl_overview", problems)
    meth = overview.get("methodology")
    if not isinstance(meth, dict) or not {"scope", "book_fair", "buyback_90pct", "disclaimer"}.issubset(meth):
        problems.append("wallet_pnl_overview.methodology incomplete")
    views = overview.get("views")
    if not isinstance(views, dict) or set(views) != {"all", "binance"}:
        problems.append("wallet_pnl_overview.views must define exactly all/binance")
        return
    for scope in ("all", "binance"):
        v = views.get(scope)
        p = f"wallet_pnl_overview.views.{scope}"
        if not isinstance(v, dict):
            problems.append(f"{p} is not an object")
            continue
        part = v.get("participation")
        if not isinstance(part, dict):
            problems.append(f"{p}.participation missing")
            continue
        int_fields = ("total_wallets", "archived_wallets", "unarchived_only_wallets",
                      "events", "total_draws", "archived_draws")
        for f in int_fields:
            if not _is_nonneg_int(part.get(f)):
                problems.append(f"{p}.participation.{f} invalid")
        for f in ("total_event_spend_usd", "archived_spend_usd", "archived_fair_value_usd"):
            val = part.get(f)
            if not _is_finite(val) or val < 0:
                problems.append(f"{p}.participation.{f} invalid")
        cov = part.get("archive_coverage_ratio")
        if not _is_finite(cov) or not (0.0 <= cov <= 1.0):
            problems.append(f"{p}.participation.archive_coverage_ratio invalid")
        if all(_is_nonneg_int(part.get(f)) for f in int_fields):
            if part["archived_wallets"] + part["unarchived_only_wallets"] != part["total_wallets"]:
                problems.append(f"{p}.participation wallet count conservation failed")
            if part["archived_draws"] > part["total_draws"]:
                problems.append(f"{p}.participation archived_draws exceeds total_draws")
            if part["total_draws"] > 0 and _is_finite(cov):
                if abs(cov - part["archived_draws"] / part["total_draws"]) > 1e-4:
                    problems.append(f"{p}.participation archive_coverage_ratio mismatch")
        arch_w = part.get("archived_wallets") if _is_nonneg_int(part.get("archived_wallets")) else None
        arch_d = part.get("archived_draws") if _is_nonneg_int(part.get("archived_draws")) else None

        pnl_blocks = {}
        for mode, extra_fields in (
            ("book_fair", ("median_draws", "mean_draws", "median_spend_usd", "mean_spend_usd")),
            ("buyback_90pct", ()),
        ):
            blk = v.get(mode)
            bp = f"{p}.{mode}"
            if not isinstance(blk, dict):
                problems.append(f"{bp} missing")
                continue
            pnl_blocks[mode] = blk
            for f in ("win_wallets", "loss_wallets", "even_wallets"):
                if not _is_nonneg_int(blk.get(f)):
                    problems.append(f"{bp}.{f} invalid")
            for f in ("win_rate", "loss_rate", "even_rate"):
                val = blk.get(f)
                if not _is_finite(val) or not (0.0 <= val <= 1.0):
                    problems.append(f"{bp}.{f} invalid")
            for f in ("total_profit_usd", "total_loss_usd"):
                val = blk.get(f)
                if not _is_finite(val) or val < 0:
                    problems.append(f"{bp}.{f} invalid")
            for f in ("net_pnl_usd", "median_pnl_usd", "mean_pnl_usd", *extra_fields):
                if not _is_finite(blk.get(f)):
                    problems.append(f"{bp}.{f} invalid")
            if all(_is_nonneg_int(blk.get(f)) for f in ("win_wallets", "loss_wallets", "even_wallets")) and arch_w is not None:
                if blk["win_wallets"] + blk["loss_wallets"] + blk["even_wallets"] != arch_w:
                    problems.append(f"{bp} win+loss+even != archived_wallets")
                if arch_w > 0 and all(_is_finite(blk.get(f)) for f in ("win_rate", "loss_rate", "even_rate")):
                    if abs(blk["win_rate"] + blk["loss_rate"] + blk["even_rate"] - 1.0) > 1e-4:
                        problems.append(f"{bp} rates do not sum to 1")
            if all(_is_finite(blk.get(f)) for f in ("total_profit_usd", "total_loss_usd", "net_pnl_usd")):
                if abs((blk["total_profit_usd"] - blk["total_loss_usd"]) - blk["net_pnl_usd"]) > 0.02:
                    problems.append(f"{bp} total_profit - total_loss != net_pnl")

        for bfield, mode in (("buckets_book_fair", "book_fair"), ("buckets_buyback_90pct", "buyback_90pct")):
            buckets = v.get(bfield)
            bp = f"{p}.{bfield}"
            if not isinstance(buckets, list) or len(buckets) != 7:
                problems.append(f"{bp} must have 7 buckets")
                continue
            keys = tuple(b.get("key") for b in buckets if isinstance(b, dict))
            if keys != PNL_BUCKET_KEYS:
                problems.append(f"{bp} keys mismatch: {keys}")
                continue
            b_sum = 0
            s_sum = 0.0
            by_key = {}
            for b in buckets:
                w = b.get("wallets")
                sh = b.get("share")
                if not _is_nonneg_int(w):
                    problems.append(f"{bp}[{b.get('key')}].wallets invalid")
                else:
                    b_sum += w
                    by_key[b["key"]] = w
                if not _is_finite(sh) or not (0.0 <= sh <= 1.0):
                    problems.append(f"{bp}[{b.get('key')}].share invalid")
                else:
                    s_sum += sh
            if arch_w is not None and len(by_key) == 7:
                if b_sum != arch_w:
                    problems.append(f"{bp} sum != archived_wallets")
                if arch_w > 0 and abs(s_sum - 1.0) > 1e-4:
                    problems.append(f"{bp} shares do not sum to 1")
                blk = pnl_blocks.get(mode) or {}
                if _is_nonneg_int(blk.get("win_wallets")):
                    if by_key["gt_1000"] + by_key["pos_100_1000"] + by_key["pos_0_100"] != blk["win_wallets"]:
                        problems.append(f"{bp} positive buckets != win_wallets")
                if _is_nonneg_int(blk.get("even_wallets")):
                    if by_key["zero"] != blk["even_wallets"]:
                        problems.append(f"{bp} zero bucket != even_wallets")
                if _is_nonneg_int(blk.get("loss_wallets")):
                    if by_key["neg_0_100"] + by_key["neg_100_1000"] + by_key["lt_neg_1000"] != blk["loss_wallets"]:
                        problems.append(f"{bp} negative buckets != loss_wallets")

        tiers = v.get("draw_tiers")
        tp = f"{p}.draw_tiers"
        if not isinstance(tiers, dict):
            problems.append(f"{tp} missing")
            continue
        main_tiers = tiers.get("main")
        sub_tiers = tiers.get("sub")
        if not isinstance(main_tiers, list) or tuple(t.get("key") for t in main_tiers if isinstance(t, dict)) != DRAW_TIER_MAIN_KEYS:
            problems.append(f"{tp}.main must have 4 tiers {DRAW_TIER_MAIN_KEYS}")
        else:
            mw = md = 0
            for t in main_tiers:
                for f in ("wallets", "draws"):
                    if not _is_nonneg_int(t.get(f)):
                        problems.append(f"{tp}.main[{t.get('key')}].{f} invalid")
                for f in ("wallet_share", "draw_share", "spend_share"):
                    val = t.get(f)
                    if not _is_finite(val) or not (0.0 <= val <= 1.0):
                        problems.append(f"{tp}.main[{t.get('key')}].{f} invalid")
                if not _is_finite(t.get("spend_usd")) or t["spend_usd"] < 0:
                    problems.append(f"{tp}.main[{t.get('key')}].spend_usd invalid")
                if _is_nonneg_int(t.get("wallets")):
                    mw += t["wallets"]
                if _is_nonneg_int(t.get("draws")):
                    md += t["draws"]
                for m in ("book_fair", "buyback_90pct"):
                    mb = t.get(m)
                    if not isinstance(mb, dict) or not _is_nonneg_int(mb.get("win_wallets")) \
                            or not _is_finite(mb.get("win_rate")) or not (0.0 <= mb["win_rate"] <= 1.0):
                        problems.append(f"{tp}.main[{t.get('key')}].{m} invalid")
                    elif _is_nonneg_int(t.get("wallets")) and mb["win_wallets"] > t["wallets"]:
                        problems.append(f"{tp}.main[{t.get('key')}].{m}.win_wallets > wallets")
                    if t.get("wallets", 0) > 0 and not _is_finite(mb.get("median_pnl_usd")):
                        problems.append(f"{tp}.main[{t.get('key')}].{m}.median_pnl_usd invalid")
            if arch_w is not None and mw != arch_w:
                problems.append(f"{tp}.main wallets sum != archived_wallets")
            if arch_d is not None and md != arch_d:
                problems.append(f"{tp}.main draws sum != archived_draws")
        if not isinstance(sub_tiers, list) or tuple(t.get("key") for t in sub_tiers if isinstance(t, dict)) != DRAW_TIER_SUB_KEYS:
            problems.append(f"{tp}.sub must have {DRAW_TIER_SUB_KEYS}")
        elif isinstance(main_tiers, list) and len(main_tiers) == 4:
            parent = main_tiers[3]
            sub = sub_tiers[0]
            if not _is_nonneg_int(sub.get("wallets")) or not _is_nonneg_int(sub.get("draws")):
                problems.append(f"{tp}.sub[1000_plus] counts invalid")
            elif _is_nonneg_int(parent.get("wallets")) and sub["wallets"] > parent["wallets"]:
                problems.append(f"{tp}.sub[1000_plus].wallets exceeds 100_plus")
            elif _is_nonneg_int(parent.get("draws")) and sub["draws"] > parent["draws"]:
                problems.append(f"{tp}.sub[1000_plus].draws exceeds 100_plus")
            for m in ("book_fair", "buyback_90pct"):
                mb = sub.get(m)
                if not isinstance(mb, dict) or not _is_nonneg_int(mb.get("win_wallets")) \
                        or not _is_finite(mb.get("win_rate")) or not (0.0 <= mb["win_rate"] <= 1.0):
                    problems.append(f"{tp}.sub[1000_plus].{m} invalid")
                if sub.get("wallets", 0) > 0 and not _is_finite(mb.get("median_pnl_usd")):
                    problems.append(f"{tp}.sub[1000_plus].{m}.median_pnl_usd invalid")


def validate_wallets_document(wallets, packs_doc=None, manifest=None):
    """Strict field-whitelist validator for core-wallets.json (no full wallet list)."""
    problems = []
    if not isinstance(wallets, dict):
        return ["core-wallets.json is not an object"]
    if set(wallets) != WALLETS_TOP_KEYS:
        problems.append(f"unexpected wallets top-level keys: {sorted(set(wallets) ^ WALLETS_TOP_KEYS)}")
    _validate_wallet_value(wallets, "core-wallets.json", problems)
    if wallets.get("version") != "1.1.0-product-core":
        problems.append("core-wallets.json unexpected schema version")
    if not isinstance(wallets.get("data_version"), str) or not wallets.get("data_version"):
        problems.append("core-wallets.json missing data_version")
    dates = wallets.get("dates")
    if not isinstance(dates, dict):
        problems.append("core-wallets.json dates is not an object")
        dates = {}
    required_dates = ("chain_event_covered_through_block", "chain_event_covered_through_day",
                      "completed_sets_archived_at", "official_config_observed_on",
                      "aggregate_generated_at", "valuation_date")
    for key in required_dates:
        if key not in dates:
            problems.append(f"core-wallets.json dates missing {key}")
    if dates.get("valuation_date") != "unknown":
        problems.append("core-wallets.json valuation_date must remain unknown")
    if packs_doc is not None:
        if wallets.get("version") != packs_doc.get("version"):
            problems.append("core-wallets.json version mismatch with core-packs.json")
        if wallets.get("data_version") != packs_doc.get("data_version"):
            problems.append("core-wallets.json data_version mismatch with core-packs.json")
        if dates != packs_doc.get("dates"):
            problems.append("core-wallets.json dates mismatch with core-packs.json")
    if wallets.get("generated_at") != dates.get("aggregate_generated_at"):
        problems.append("core-wallets.json generated_at mismatch with aggregate_generated_at")
    if manifest is not None:
        if manifest.get("data_version") != wallets.get("data_version"):
            problems.append("manifest/core-wallets.json data_version mismatch")
        if manifest.get("dates") != dates:
            problems.append("manifest/core-wallets.json dates mismatch")

    snapshot = wallets.get("snapshot")
    if not isinstance(snapshot, dict):
        problems.append("core-wallets.json snapshot is not an object")
        snapshot = {}
    elif set(snapshot) != WALLETS_SNAPSHOT_KEYS:
        problems.append(f"unexpected wallets snapshot keys: {sorted(set(snapshot) ^ WALLETS_SNAPSHOT_KEYS)}")
    inventory_contract = snapshot.get("inventory_contract")
    if not isinstance(inventory_contract, str) or not ADDRESS_RE.fullmatch(inventory_contract) \
            or inventory_contract == ZERO_ADDRESS:
        problems.append("core-wallets.json snapshot inventory_contract invalid")
    block_number = snapshot.get("block_number")
    if not isinstance(block_number, int) or isinstance(block_number, bool) or block_number < 0:
        problems.append("core-wallets.json snapshot block_number invalid")
    for key in ("captured_at", "last_full_reconcile_at"):
        value = snapshot.get(key)
        if not isinstance(value, str) or not value:
            problems.append(f"core-wallets.json snapshot.{key} missing")
        else:
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
            except Exception:
                problems.append(f"core-wallets.json snapshot.{key} not ISO timestamp")
    if snapshot.get("mode") not in {"full", "incremental"}:
        problems.append("core-wallets.json snapshot.mode invalid")
    for key in ("total_core_tokens", "active_tokens", "active_non_system_holders"):
        value = snapshot.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            problems.append(f"core-wallets.json snapshot.{key} invalid")
    if isinstance(snapshot.get("active_tokens"), int) and isinstance(snapshot.get("total_core_tokens"), int):
        if snapshot["active_tokens"] > snapshot["total_core_tokens"]:
            problems.append("core-wallets.json snapshot active_tokens exceeds total")
    for key in ("inventory_share_excluded", "zero_burn_share_excluded"):
        value = snapshot.get(key)
        if not _is_number(value) or not (0 <= value <= 1):
            problems.append(f"core-wallets.json snapshot.{key} invalid")

    methodology = wallets.get("methodology")
    if not isinstance(methodology, dict):
        problems.append("core-wallets.json methodology is not an object")
    else:
        if set(methodology) != WALLETS_METHODOLOGY_KEYS:
            problems.append(f"unexpected wallets methodology keys: {sorted(set(methodology) ^ WALLETS_METHODOLOGY_KEYS)}")
        for key, value in methodology.items():
            if not isinstance(value, str) or not value.strip():
                problems.append(f"core-wallets.json methodology.{key} invalid")

    views = wallets.get("views")
    if not isinstance(views, dict) or set(views) != {"all", "binance"}:
        problems.append("core-wallets.json must define exactly all/binance views")
        views = views if isinstance(views, dict) else {}
    list_count = 0
    total_entries = 0

    def validate_entry(entry, path, expected_rank, seen_addresses):
        nonlocal total_entries
        if not isinstance(entry, dict):
            problems.append(f"wallet entry not object at {path}")
            return
        if set(entry) != WALLETS_ENTRY_KEYS:
            problems.append(f"unexpected wallet entry keys at {path}: {sorted(set(entry) ^ WALLETS_ENTRY_KEYS)}")
        address = entry.get("address")
        if not isinstance(address, str) or not ADDRESS_RE.fullmatch(address):
            problems.append(f"invalid lowercase 42-char address at {path}")
            address = None
        else:
            if address in BURN_ADDRESSES:
                problems.append(f"zero/burn address forbidden at {path}")
            if address == inventory_contract:
                problems.append(f"current inventory contract forbidden at {path}")
            if address in seen_addresses:
                problems.append(f"duplicate wallet address in board at {path}")
            seen_addresses.add(address)
            expected_short = address[:6] + "…" + address[-4:]
            if entry.get("short") != expected_short:
                problems.append(f"short must derive from address at {path}")
            expected_url = f"https://bscscan.com/address/{address}"
            url = entry.get("bscscan_url")
            if url != expected_url:
                problems.append(f"bscscan_url mismatch at {path}")
            if isinstance(url, str) and ("/tx/" in url or "?" in url or "#" in url):
                problems.append(f"bscscan_url must be address-only at {path}")
        rank = entry.get("rank")
        if not isinstance(rank, int) or isinstance(rank, bool) or rank != expected_rank or not (1 <= rank <= MAX_ENTRIES_PER_BOARD):
            problems.append(f"bad rank at {path}")
        if not isinstance(entry.get("is_contract"), bool):
            problems.append(f"is_contract must be boolean at {path}")
        for key in ("holdings_count", "draws", "lucky_draws"):
            value = entry.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                problems.append(f"{key} must be non-negative int at {path}")
        if isinstance(entry.get("lucky_draws"), int) and isinstance(entry.get("draws"), int):
            if entry["lucky_draws"] > entry["draws"]:
                problems.append(f"lucky_draws exceeds draws at {path}")
        for key in ("holdings_value_usd", "spend_usd", "ref_value_usd", "profit_usd", "profit_ex_top_card_usd"):
            value = entry.get(key)
            if not _is_number(value) or value != value or value in (float("inf"), float("-inf")):
                problems.append(f"{key} must be finite number at {path}")
        main_pack = entry.get("main_pack")
        if not isinstance(main_pack, dict) or set(main_pack) != WALLETS_MAIN_PACK_KEYS:
            problems.append(f"main_pack keys invalid at {path}")
        else:
            if main_pack.get("key") not in CORE_PACK_KEYS:
                problems.append(f"main_pack.key invalid at {path}")
            for key in ("name", "name_zh"):
                if not isinstance(main_pack.get(key), str) or not main_pack[key].strip():
                    problems.append(f"main_pack.{key} invalid at {path}")
            if not _is_number(main_pack.get("share")) or not (0 <= main_pack["share"] <= 1):
                problems.append(f"main_pack.share invalid at {path}")
            if not isinstance(main_pack.get("count"), int) or isinstance(main_pack.get("count"), bool) or main_pack["count"] < 0:
                problems.append(f"main_pack.count invalid at {path}")
        top_card = entry.get("top_card")
        if not isinstance(top_card, dict) or set(top_card) != WALLETS_TOP_CARD_KEYS:
            problems.append(f"top_card keys invalid at {path}")
        else:
            if not isinstance(top_card.get("name"), str) or not top_card["name"].strip():
                problems.append(f"top_card.name invalid at {path}")
            if not isinstance(top_card.get("grade"), str):
                problems.append(f"top_card.grade invalid at {path}")
            if not _is_number(top_card.get("value_usd")) or top_card["value_usd"] < 0:
                problems.append(f"top_card.value_usd invalid at {path}")
            if top_card.get("pack_key") not in CORE_PACK_KEYS:
                problems.append(f"top_card.pack_key invalid at {path}")
            for key in ("pack_name", "pack_name_zh"):
                if not isinstance(top_card.get(key), str) or not top_card[key].strip():
                    problems.append(f"top_card.{key} invalid at {path}")
        reasons = entry.get("reasons")
        if not isinstance(reasons, dict) or set(reasons) != {"zh", "en"}:
            problems.append(f"reasons must contain zh/en at {path}")
        else:
            for lang, block in reasons.items():
                if not isinstance(block, dict) or set(block) != {"tag", "lines"}:
                    problems.append(f"reasons.{lang} keys invalid at {path}")
                    continue
                if not isinstance(block.get("tag"), str) or not block["tag"].strip():
                    problems.append(f"reasons.{lang}.tag invalid at {path}")
                lines = block.get("lines")
                if not isinstance(lines, list) or not (2 <= len(lines) <= 3) or not all(isinstance(x, str) and x.strip() for x in lines):
                    problems.append(f"reasons.{lang}.lines must have 2-3 non-empty strings at {path}")
        total_entries += 1

    for scope, view in views.items():
        if not isinstance(view, dict) or set(view) != {"label", "description", "boards"}:
            problems.append(f"view {scope} keys invalid")
            continue
        label = view.get("label")
        if not isinstance(label, dict) or set(label) != {"zh", "en"} or not all(isinstance(label.get(k), str) and label[k].strip() for k in ("zh", "en")):
            problems.append(f"view {scope} label invalid")
        description = view.get("description")
        if not isinstance(description, dict) or set(description) != {"zh", "en"} or not all(isinstance(description.get(k), str) and description[k].strip() for k in ("zh", "en")):
            problems.append(f"view {scope} description invalid")
        boards = view.get("boards")
        if not isinstance(boards, dict) or set(boards) != {"holding_count", "holding_value", "profit", "loss"}:
            problems.append(f"view {scope} boards keys invalid")
            continue
        for board in ("holding_count", "holding_value"):
            rows = boards.get(board)
            if not isinstance(rows, list):
                problems.append(f"view {scope}.{board} must be a list")
                continue
            list_count += 1
            if len(rows) > MAX_ENTRIES_PER_BOARD:
                problems.append(f"view {scope}.{board} exceeds {MAX_ENTRIES_PER_BOARD} entries")
            seen = set()
            for i, row in enumerate(rows):
                validate_entry(row, f"views.{scope}.boards.{board}[{i}]", i + 1, seen)
        for board in ("profit", "loss"):
            modes = boards.get(board)
            if not isinstance(modes, dict) or set(modes) != {"with_lucky", "ex_lucky"}:
                problems.append(f"view {scope}.{board} must define with_lucky/ex_lucky")
                continue
            for mode in ("with_lucky", "ex_lucky"):
                rows = modes.get(mode)
                if not isinstance(rows, list):
                    problems.append(f"view {scope}.{board}.{mode} must be a list")
                    continue
                list_count += 1
                if len(rows) > MAX_ENTRIES_PER_BOARD:
                    problems.append(f"view {scope}.{board}.{mode} exceeds {MAX_ENTRIES_PER_BOARD} entries")
                seen = set()
                for i, row in enumerate(rows):
                    validate_entry(row, f"views.{scope}.boards.{board}.{mode}[{i}]", i + 1, seen)
    if list_count != BOARD_LIST_COUNT:
        problems.append(f"expected {BOARD_LIST_COUNT} board lists, got {list_count}")
    if total_entries > MAX_TOTAL_ENTRIES:
        problems.append(f"total wallet entries exceed {MAX_TOTAL_ENTRIES}: {total_entries}")
    return problems

def _validate_image_ref(ref, path, problems):
    if not isinstance(ref, str) or not ref.startswith("assets/"):
        problems.append(f"invalid asset path at {path}: {ref!r}")
    elif "/home/" in ref or ".." in ref.split("/"):
        problems.append(f"unsafe asset path at {path}: {ref}")

def validate_document_set(documents, manifest=None, files=None, wallets=None):
    """Validate core JSON documents and optional manifest/file map."""
    problems = []
    if set(documents) != set(CORE_FILES):
        problems.append(f"unexpected core documents: {sorted(documents)}")
        return problems
    if wallets is not None:
        problems.extend(validate_wallets_document(wallets, documents.get("core-packs.json"), manifest))
    for name, doc in documents.items():
        if not isinstance(doc, dict):
            problems.append(f"{name} is not an object")
            continue
        problems.extend(_validate_public_value(doc, name))
        if not doc.get("data_version"):
            problems.append(f"{name} missing data_version")
        if doc.get("version") != "1.1.0-product-core":
            problems.append(f"{name} unexpected schema version")
    versions = {name: doc.get("data_version") for name, doc in documents.items() if isinstance(doc, dict)}
    if len(set(versions.values())) != 1 or None in versions.values():
        problems.append(f"core data_version mismatch: {versions}")
    packs = documents["core-packs.json"]
    species = documents["core-species.json"]
    glob = documents["core-global.json"]
    if len(packs.get("packs", [])) != 5:
        problems.append("core-packs must contain five packs")
    pack_keys = [p.get("key") for p in sorted(packs.get("packs", []), key=lambda x: x.get("price_usdt", 0))]
    if pack_keys != ["bronze", "silver", "gold", "lucky", "storm"]:
        problems.append(f"bad pack order/keys: {pack_keys}")
    for p in packs.get("packs", []):
        key = p.get("key")
        if not isinstance(p.get("first_hour"), dict):
            problems.append(f"missing first_hour model for {key}")
        else:
            fh = p["first_hour"]
            if fh.get("data_status") != "modeled_retrospective_current_rule_not_actual_cash":
                problems.append(f"unexpected first_hour data_status for {key}")
            for num_k in ("break_even_probability", "loss_probability", "median_payout_usd", "mean_profit_usd", "median_profit_usd", "mean_return_pct"):
                if not _is_finite(fh.get(num_k)):
                    problems.append(f"non-finite first_hour.{num_k} for {key}")
        for n in ("1", "10", "100"):
            sc = (p.get("draw_scenarios") or {}).get(n) or {}
            bb = sc.get("buyback") or {}
            for w in ("first_hour", "hours_1_24", "hours_24_72"):
                bw = bb.get(w) or {}
                if bw.get("data_status") != "modeled_retrospective_current_rule_not_actual_cash":
                    problems.append(f"missing modeled buyback {key} {n} {w}")
        if not isinstance(p.get("official_snapshot"), dict):
            problems.append(f"missing official snapshot for {key}")
        ranks = p.get("rankings") or {}
        for group in ("binance", "historical", "high_value", "low_value"):
            top10 = (ranks.get(group) or {}).get("top10")
            if not isinstance(top10, list) or len(top10) != 10:
                problems.append(f"bad top10 for {key} {group}")
                continue
            for i, card in enumerate(top10):
                _validate_image_ref(card.get("image"), f"core-packs.packs[{key}].rankings.{group}.top10[{i}].image", problems)
        pack_img = (p.get("pack_image") or {}).get("asset")
        _validate_image_ref(pack_img, f"core-packs.packs[{key}].pack_image.asset", problems)
    for row in packs.get("comparison", []):
        if "first_hour_rank" in row:
            problems.append("comparison must not expose ranking marker field")
        if not row.get("in_buyback_ranking"):
            problems.append(f"comparison pack excluded from buyback ranking: {row.get('key')}")
    if len(species.get("packs", [])) != 5 or not species.get("species"):
        problems.append("bad species projection")
    for row in species.get("species", []):
        if row.get("portrait"):
            _validate_image_ref(row["portrait"], f"core-species.species[{row.get('dex')}].portrait", problems)
    if len(glob.get("packs", [])) != 5 or not glob.get("daily"):
        problems.append("bad global projection")
    if sum(p.get("binance_draws", 0) for p in glob.get("packs", [])) != (glob.get("totals") or {}).get("binance_draws"):
        problems.append("global totals mismatch")
    validate_wallet_pnl_overview(glob.get("wallet_pnl_overview"), problems)
    daily_rows = glob.get("daily") or []
    for i, row in enumerate(daily_rows):
        if not isinstance(row.get("incomplete"), bool) or not isinstance(row.get("complete"), bool) or row.get("incomplete") == row.get("complete"):
            problems.append(f"core-global.daily[{i}] missing incomplete/complete flags")
        if i < len(daily_rows) - 1 and row.get("incomplete"):
            problems.append("only the final UTC day may be marked incomplete")
    if daily_rows:
        covered_day = (packs.get("dates") or {}).get("chain_event_covered_through_day")
        last_row = daily_rows[-1]
        if last_row.get("incomplete") and last_row.get("date") != covered_day:
            problems.append("incomplete day must match chain_event_covered_through_day")
        if not last_row.get("incomplete") and last_row.get("date") == covered_day:
            problems.append("ongoing UTC day must be marked incomplete")
    # dates must be distinguishable and derived, not a single fixed placeholder
    dates = packs.get("dates") or {}
    required_dates = ("chain_event_covered_through_block", "chain_event_covered_through_day",
                      "completed_sets_archived_at", "official_config_observed_on",
                      "aggregate_generated_at", "valuation_date")
    for key in required_dates:
        if key not in dates:
            problems.append(f"core-packs.dates missing {key}")
    if dates.get("valuation_date") != "unknown":
        problems.append("valuation_date must remain unknown")
    if not dates.get("chain_event_covered_through_block") or not dates.get("official_config_observed_on"):
        problems.append("missing derived data cutoff dates")
    if packs.get("data_observed_on") and dates.get("data_observed_on") and packs.get("data_observed_on") != dates.get("data_observed_on"):
        problems.append("core-packs data_observed_on mismatch")
    if species.get("dates") != dates or glob.get("dates") != dates:
        problems.append("core JSON files expose inconsistent dates")
    if species.get("data_version") != packs.get("data_version") or glob.get("data_version") != packs.get("data_version"):
        problems.append("core JSON data_version mismatch")
    if manifest is not None:
        if manifest.get("component") != "core-five-packs-public-state":
            problems.append("bad manifest component")
        if manifest.get("data_version") != packs.get("data_version"):
            problems.append("manifest/core data_version mismatch")
        if manifest.get("dates") != dates:
            problems.append("manifest/core dates mismatch")
        if files is not None:
            listed = {f["path"]: f for f in manifest.get("files", [])}
            if set(listed) != set(files):
                problems.append(f"manifest file list mismatch: extra={sorted(set(files)-set(listed))[:5]} missing={sorted(set(listed)-set(files))[:5]}")
            for rel, f in listed.items():
                data = files.get(rel)
                if data is None:
                    continue
                if len(data) != f.get("bytes") or sha256_bytes(data) != f.get("sha256"):
                    problems.append(f"hash/size mismatch for {rel}")
            resources = manifest.get("resources") or []
            for res in resources:
                rel = res.get("path")
                if rel not in files:
                    problems.append(f"resource missing from files: {rel}")
                else:
                    if sha256_bytes(files[rel]) != res.get("sha256"):
                        problems.append(f"resource hash mismatch: {rel}")
                if res.get("kind") == "card_image":
                    if not str(rel).startswith("assets/cards/"):
                        problems.append(f"bad card resource path: {rel}")
                if res.get("kind") == "pack_image":
                    if not str(rel).startswith("assets/packs/"):
                        problems.append(f"bad pack resource path: {rel}")
            # referenced images must exist
            for p in packs.get("packs", []):
                refs = [(p.get("pack_image") or {}).get("asset")]
                ranks = p.get("rankings") or {}
                for group in ("binance", "historical", "high_value", "low_value"):
                    refs.extend(c.get("image") for c in ((ranks.get(group) or {}).get("top10") or []))
                for ref in refs:
                    if ref and ref not in files:
                        problems.append(f"referenced image missing from state: {ref}")
    # consistency between page/global/species observed dates and manifest dates
    return problems

def verify_state_dir(directory, expected_sha=None):
    directory = Path(directory)
    files = {}
    if not directory.is_dir():
        raise ValueError(f"state directory not found: {directory}")
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink not allowed in state: {path}")
        if not path.is_file():
            continue
        rel = path.relative_to(directory).as_posix()
        if rel == "manifest.json":
            continue
        parts = rel.split("/")
        if len(parts) == 1:
            if rel not in ALLOWED_TOP or rel == "manifest.json":
                raise ValueError(f"unexpected top-level state file: {rel}")
        elif parts[0] == "assets":
            if len(parts) < 3 or parts[1] not in ("cards", "packs") or Path(rel).suffix.lower() not in ASSET_SUFFIXES:
                raise ValueError(f"unexpected state asset: {rel}")
        else:
            raise ValueError(f"unexpected state file: {rel}")
        files[rel] = path.read_bytes()
    if "manifest.json" not in (p.name for p in directory.iterdir()):
        raise ValueError("missing manifest.json")
    manifest = json.loads((directory / "manifest.json").read_text())
    problems = _validate_public_value(manifest, "manifest.json")
    if problems:
        raise ValueError("; ".join(problems[:20]))
    docs = {name: json.loads(files[name].decode()) for name in CORE_FILES if name in files}
    if set(docs) != set(CORE_FILES):
        raise ValueError("missing one or more core JSON files")
    if WALLETS_FILE not in files:
        raise ValueError("missing core-wallets.json")
    if "image-index.json" not in files:
        raise ValueError("missing image-index.json")
    try:
        wallets_doc = json.loads(files[WALLETS_FILE].decode())
    except Exception as exc:
        raise ValueError(f"invalid core-wallets.json: {exc}")
    try:
        image_index = json.loads(files["image-index.json"].decode())
    except Exception as exc:
        raise ValueError(f"invalid image-index.json: {exc}")
    problems = validate_document_set(docs, manifest, files, wallets=wallets_doc)
    if problems:
        raise ValueError("; ".join(problems[:30]))
    # image-index must agree with manifest resource hashes and files
    idx_entries = image_index.get("images", [])
    if not isinstance(idx_entries, list):
        raise ValueError("image-index images must be a list")
    for entry in idx_entries:
        rel = entry.get("path")
        if rel not in files or sha256_bytes(files[rel]) != entry.get("sha256"):
            raise ValueError(f"image-index entry mismatch: {rel}")
    summary = {
        "ok": True,
        "data_version": manifest["data_version"],
        "dates": manifest["dates"],
        "schema_version": manifest.get("schema_version"),
        "files": len(manifest.get("files", [])) + 1,
        "resources": len(manifest.get("resources", [])),
        "core_packs": len(docs["core-packs.json"].get("packs", [])),
        "wallets_snapshot_block": wallets_doc.get("snapshot", {}).get("block_number"),
        "expected_sha": expected_sha,
    }
    return summary

def build_state_tree(repo, out_dir):
    repo = Path(repo)
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    docs = {}
    for name in CORE_FILES:
        src = repo / "web" / name
        if not src.exists():
            raise ValueError(f"missing {src}")
        docs[name] = load(src)
    wallets_src = repo / "web" / WALLETS_FILE
    if not wallets_src.exists():
        raise ValueError(f"missing {wallets_src}")
    wallets_doc = load(wallets_src)
    problems = validate_document_set(docs, wallets=wallets_doc)
    if problems:
        raise ValueError("; ".join(problems[:30]))
    product_manifest = {}
    pm_path = repo / "reports/multi-pack/product-card-images.json"
    if pm_path.exists():
        product_manifest = {x["graded_card_key"]: x for x in load(pm_path).get("items", [])}
    # Copy the three core JSONs and the whitelisted wallets projection.
    for name in CORE_FILES:
        write_atomic(out_dir / name, docs[name], compact=True)
    write_atomic(out_dir / WALLETS_FILE, wallets_doc, compact=True)
    resources = []
    copied = {}
    resource_seen = set()
    def add_resource(kind, key, rel, source_path, extra=None):
        rel = rel.replace("\\", "/")
        dedup = (kind, key, rel)
        if dedup in resource_seen:
            return
        resource_seen.add(dedup)
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel not in copied:
            if not source_path.exists():
                raise ValueError(f"missing referenced asset: {rel}")
            data = source_path.read_bytes()
            tmp = dst.with_suffix(dst.suffix + ".partial")
            tmp.write_bytes(data); tmp.replace(dst)
            copied[rel] = sha256_bytes(data)
        entry = {"kind": kind, "key": key, "path": rel, "sha256": copied[rel], "bytes": (out_dir / rel).stat().st_size}
        if extra:
            entry.update(extra)
        resources.append(entry)
    for p in docs["core-packs.json"]["packs"]:
        key = p["key"]
        pack_img = p["pack_image"]["asset"]
        add_resource("pack_image", key, pack_img, repo / "web" / pack_img,
                     {"source_type": p["pack_image"].get("source_type"), "source_url": p["pack_image"].get("source_url")})
        ranks = p["rankings"]
        for group in ("binance", "historical", "high_value", "low_value"):
            for card in (ranks.get(group) or {}).get("top10", []):
                gk = card["key"]
                rel = card["image"]
                pm = product_manifest.get(gk, {})
                if pm:
                    if pm.get("cached_file") != rel:
                        raise ValueError(f"product manifest path mismatch for {gk}")
                    expected = pm.get("cached_sha256")
                    actual = sha256_file(repo / "web" / rel)
                    if expected and actual != expected:
                        raise ValueError(f"cached image hash mismatch for {gk}")
                    if not (pm.get("identity_checks") or {}).get("grade_identity_matches_ranking"):
                        raise ValueError(f"identity check not passed for {gk}")
                extra = {"graded_card_key": gk, "pack_key": key,
                         "identity_checks": (pm.get("identity_checks") if pm else None),
                         "source_url": (pm.get("source") or {}).get("source_url") if pm else card.get("image_source_url")}
                add_resource("card_image", gk, rel, repo / "web" / rel, extra)
    # image-index.json: public verifiable resource index
    image_index = {
        "schema_version": "1.0",
        "data_version": docs["core-packs.json"]["data_version"],
        "generated_at": docs["core-packs.json"]["dates"]["aggregate_generated_at"],
        "policy": "Real Fair graded-slab renders from the same slot/title/grade identity, plus four official public pack assets and one local generic Lucky icon. Hashes bind every browser asset to this state.",
        "images": sorted(resources, key=lambda x: (x["kind"], x["path"], x["key"])),
    }
    write_atomic(out_dir / "image-index.json", image_index)
    # Manifest file hashes (manifest excluded itself).
    files = []
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(out_dir).as_posix()
        files.append({"path": rel, "sha256": sha256_file(path), "bytes": path.stat().st_size})
    dates = docs["core-packs.json"]["dates"]
    manifest = {
        "schema_version": "1.0",
        "component": "core-five-packs-public-state",
        "generated_at": now_iso(),
        "data_version": docs["core-packs.json"]["data_version"],
        "dates": dates,
        "publication_status": "candidate_not_deployed",
        "files": files,
        "resources": sorted(resources, key=lambda x: (x["kind"], x["path"], x["key"])),
        "totals": {"files": len(files) + 1, "bytes": sum(f["bytes"] for f in files),
                   "card_images": sum(1 for r in resources if r["kind"] == "card_image"),
                   "pack_images": sum(1 for r in resources if r["kind"] == "pack_image")},
        "public_field_validation": {
            "performed": True,
            "policy": "core-packs/core-species/core-global and manifest reject sensitive wallet/payment keys (address/holder/owner/recipient/short/bscscan_url/buyer/tx_hash etc.), private keys, credentials, local absolute paths and unexpected caches; core-wallets.json uses a separate strict field whitelist limited to dual-scope x four-board top-10 entries (<=12 lists, <=120 entries), fixed lowercase address/short/bscscan-address links, no full wallet lists, no transaction hashes or 64-hex values, no current inventory/zero/burn addresses, and version/data_version/dates/hash consistency",
        },
    }
    write_atomic(out_dir / "manifest.json", manifest)
    summary = verify_state_dir(out_dir)
    return manifest, summary

def _git(cwd, *args, raw=None, env=None):
    base_env = dict(__import__("os").environ)
    base_env.setdefault("GIT_TERMINAL_PROMPT", "0")
    base_env.setdefault("GIT_AUTHOR_NAME", "pokemon-card-observatory-bot")
    base_env.setdefault("GIT_AUTHOR_EMAIL", "41898282+github-actions[bot]@users.noreply.github.com")
    base_env.setdefault("GIT_COMMITTER_NAME", base_env["GIT_AUTHOR_NAME"])
    base_env.setdefault("GIT_COMMITTER_EMAIL", base_env["GIT_AUTHOR_EMAIL"])
    base_env.update(env or {})
    return subprocess.check_output(["git", *args], cwd=cwd, input=raw, env=base_env, timeout=90).decode().strip()

def _resolve_remote(repo, remote):
    # update_core.py publishes from a validation-only staging copy without .git;
    # fall back to this repository's own remote configuration so origin resolves.
    for candidate in (repo, ROOT):
        try:
            resolved = subprocess.check_output(["git", "-C", str(candidate), "remote", "get-url", remote], stderr=subprocess.DEVNULL).decode().strip()
            if resolved:
                return resolved
        except Exception:
            continue
    return remote


def _manifest_listing(manifest):
    return {f["path"]: (f.get("sha256"), f.get("bytes")) for f in manifest.get("files", [])}


def verify_remote_state(repo, branch, remote, expected_sha=None, expected_data_version=None, expected_manifest=None):
    """Independently read the remote branch SHA/tree/manifest and validate the fetched state.

    This never trusts local Git objects or the working tree: it resolves the remote ref,
    fetches it into a fresh temporary repository, extracts the fetched tree and runs the
    full field/hash/size/date validation on those bytes.
    """
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch):
        raise ValueError(f"invalid state branch name: {branch}")
    remote_target = _resolve_remote(repo, remote)
    remote_ref = f"refs/heads/{branch}"
    with tempfile.TemporaryDirectory(prefix="core-state-remote-verify-") as td:
        td = Path(td)
        work = td / "git"
        work.mkdir()
        _git(work, "init", "-q")
        ls = _git(work, "ls-remote", "--heads", remote_target, remote_ref)
        rows = [line.split() for line in ls.splitlines() if line.strip()]
        match = next((r for r in rows if len(r) >= 2 and r[1] == remote_ref), None)
        if not match:
            raise ValueError(f"remote state branch missing: {remote_ref}")
        remote_sha = match[0]
        if expected_sha and remote_sha != expected_sha:
            raise ValueError(f"remote state sha mismatch: expected {expected_sha}, got {remote_sha}")
        _git(work, "fetch", "-q", "--no-tags", "--depth=1", remote_target, remote_ref)
        fetched = _git(work, "rev-parse", "FETCH_HEAD")
        if fetched != remote_sha:
            raise ValueError(f"remote branch moved while verifying: ls-remote {remote_sha}, fetched {fetched}")
        verify_dir = td / "remote-tree"
        verify_dir.mkdir()
        archive = subprocess.check_output(["git", "-C", str(work), "archive", fetched])
        subprocess.run(["tar", "-x", "-C", str(verify_dir)], input=archive, check=True)
        remote_summary = verify_state_dir(verify_dir, expected_sha=remote_sha)
        remote_manifest = load(verify_dir / "manifest.json")
        if expected_data_version and remote_manifest.get("data_version") != expected_data_version:
            raise ValueError(f"remote data_version mismatch: expected {expected_data_version}, got {remote_manifest.get('data_version')}")
        if expected_manifest is not None:
            if (remote_manifest.get("data_version") != expected_manifest.get("data_version")
                    or remote_manifest.get("dates") != expected_manifest.get("dates")
                    or remote_manifest.get("resources") != expected_manifest.get("resources")
                    or _manifest_listing(remote_manifest) != _manifest_listing(expected_manifest)):
                raise ValueError("remote manifest does not match the verified local state")
        return {"remote_sha": remote_sha, "branch": branch, "manifest": remote_manifest,
                "summary": remote_summary, "remote_state_verified": True}


def publish_state(repo, branch, remote, message=None, out_dir=None, allow_production=False):
    repo = Path(repo)
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch) or branch in ("main", "master", "binance-state", "obs-state"):
        raise ValueError(f"candidate branch name not allowed: {branch}")
    if branch == "core-state" and not allow_production:
        raise ValueError("publishing production core-state requires explicit --allow-production-switch authorization")
    with tempfile.TemporaryDirectory(prefix="core-state-publish-") as tmp:
        tmp = Path(tmp)
        tree_dir = Path(out_dir) if out_dir else tmp / "tree"
        manifest, summary = build_state_tree(repo, tree_dir)
        new_version = manifest["data_version"]
        work = tmp / "git"
        work.mkdir()
        _git(work, "init", "-q")
        remote_ref = f"refs/heads/{branch}"
        remote_target = _resolve_remote(repo, remote)
        ls = _git(work, "ls-remote", "--heads", remote_target, remote_ref)
        parent = None
        if ls.strip():
            _git(work, "fetch", "-q", "--no-tags", "--depth=1", remote_target, remote_ref)
            parent = _git(work, "rev-parse", "FETCH_HEAD")
            old_manifest_raw = subprocess.check_output(["git", "-C", str(work), "show", f"{parent}:manifest.json"])
            old_manifest = json.loads(old_manifest_raw)
            if old_manifest.get("data_version") == new_version:
                # Idempotent: same data version must imply identical data content.
                old_listed = _manifest_listing(old_manifest)
                new_listed = _manifest_listing(manifest)
                same = (old_listed == new_listed and old_manifest.get("dates") == manifest.get("dates")
                        and old_manifest.get("resources") == manifest.get("resources"))
                if same:
                    # Even when skipping the push, confirm the remote branch/SHA/manifest is valid.
                    remote_check = verify_remote_state(repo, branch, remote, expected_sha=parent,
                                                       expected_data_version=new_version, expected_manifest=manifest)
                    return {"pushed": False, "reason": "unchanged_data_version", "sha": remote_check["remote_sha"],
                            "branch": branch, "manifest": remote_check["manifest"], "summary": remote_check["summary"],
                            "remote_state_verified": True}
                # The three core JSON files and all image assets must be byte-identical for the
                # same data_version. Only derived manifest/image-index metadata may be refreshed.
                core_same = all(old_listed.get(name) == new_listed.get(name) for name in (*CORE_FILES, WALLETS_FILE))
                old_assets = {k: v for k, v in old_listed.items() if k.startswith("assets/")}
                new_assets = {k: v for k, v in new_listed.items() if k.startswith("assets/")}
                if not (core_same and old_assets == new_assets):
                    raise ValueError("same data_version with different core data or assets; refusing to publish inconsistent candidate")
        # Build one tree containing every file, then commit once.
        env = {"GIT_INDEX_FILE": str(tmp / "index")}
        _git(work, "read-tree", "--empty", env=env)
        for path in sorted(tree_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(tree_dir).as_posix()
            blob = subprocess.check_output(["git", "-C", str(work), "hash-object", "-w", str(path)]).decode().strip()
            _git(work, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}", env=env)
        tree = _git(work, "write-tree", env=env)
        args = ["commit-tree", tree]
        if parent:
            args += ["-p", parent]
        args += ["-m", message or f"Publish five-pack public state {new_version}"]
        commit = _git(work, *args)
        _git(work, "push", remote_target, f"{commit}:{remote_ref}")
        # Read the branch SHA, manifest and full tree back from the remote independently.
        remote_check = verify_remote_state(repo, branch, remote, expected_sha=commit,
                                           expected_data_version=new_version, expected_manifest=manifest)
        return {"pushed": True, "sha": remote_check["remote_sha"], "parent": parent, "branch": branch,
                "manifest": remote_check["manifest"], "summary": remote_check["summary"],
                "remote_state_verified": True}

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--repo", default=str(ROOT)); b.add_argument("--out", required=True); b.add_argument("--metrics-out", default="")
    v = sub.add_parser("verify")
    v.add_argument("--dir", required=True); v.add_argument("--expected-sha", default=""); v.add_argument("--metrics-out", default="")
    vr = sub.add_parser("verify-remote")
    vr.add_argument("--repo", default=str(ROOT)); vr.add_argument("--branch", default="core-state-candidate")
    vr.add_argument("--remote", default="origin"); vr.add_argument("--expected-sha", default="")
    vr.add_argument("--expected-data-version", default=""); vr.add_argument("--metrics-out", default="")
    p = sub.add_parser("publish")
    p.add_argument("--repo", default=str(ROOT)); p.add_argument("--branch", default="core-state-candidate")
    p.add_argument("--remote", default="origin"); p.add_argument("--message", default="")
    p.add_argument("--save-dir", default=""); p.add_argument("--metrics-out", default="")
    p.add_argument("--allow-production-switch", action="store_true")
    args = ap.parse_args()
    try:
        if args.command == "build":
            manifest, summary = build_state_tree(args.repo, args.out)
            result = {"ok": True, "data_version": manifest["data_version"], "dates": manifest["dates"],
                      "summary": summary, "manifest": manifest}
        elif args.command == "verify":
            summary = verify_state_dir(args.dir, expected_sha=args.expected_sha or None)
            result = {"ok": True, **summary}
        elif args.command == "verify-remote":
            checked = verify_remote_state(args.repo, args.branch, args.remote, expected_sha=args.expected_sha or None,
                                          expected_data_version=args.expected_data_version or None)
            result = {"ok": True, "remote_state_verified": True, "sha": checked["remote_sha"],
                      "branch": checked["branch"], "summary": checked["summary"],
                      "data_version": checked["manifest"].get("data_version")}
        else:
            result = publish_state(args.repo, args.branch, args.remote, message=args.message or None,
                                   out_dir=args.save_dir or None, allow_production=args.allow_production_switch)
            result = {k: v for k, v in result.items() if k != "manifest"}
            result["ok"] = True
        print(json.dumps(result, ensure_ascii=False, indent=1))
        if getattr(args, "metrics_out", ""):
            Path(args.metrics_out).write_text(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(result, ensure_ascii=False, indent=1))
        if getattr(args, "metrics_out", ""):
            Path(args.metrics_out).write_text(json.dumps(result, ensure_ascii=False, indent=1))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
