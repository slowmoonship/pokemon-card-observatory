#!/usr/bin/env python3
"""Lightweight, isolated BSC NFT holdings snapshot for the five core packs.

The snapshot is private evidence. It only reads the two archival SQLite
databases in read-only mode and writes atomically into an isolated holdings
directory. Full mode locks one finalized block number/hash, reads the dynamic
inventory custody getter (0x15d52a5c), and refreshes every core-pack tokenId via
Multicall3 aggregate3 (pages of at most 100). Incremental mode verifies the
checkpoint, replays ERC-721 Transfer logs in endpoint-safe chunks and refreshes
only changed/new tokenIds. Any reorg, hash mismatch, missing checkpoint or
stale full reconcile falls back to a full snapshot.

RPC endpoints are taken from --rpc-url/--fallback-url or environment variables,
with the reviewed archive module defaults as a fallback; credentials are never
printed. First-run/checkpoint units are designed to fail closed: corrupt
checkpoint/snapshot files raise instead of being silently overwritten.
"""
import argparse
import fcntl
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROXY = "0xd4d18607d6111c5fa2f93a4a5b2c0e28f1563f9f"
NFT = "0xf8646a3ca093e97bb404c3b25e675c0394dd5b30"
MULTI = "0xca11bde05977b3631167028862be2a173976ca11"
INVENTORY_SELECTOR = "0x15d52a5c"
OWNER_OF_SELECTOR = "0x6352211e"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ZERO = "0x" + "0" * 40
BURN_ADDRESSES = (
    "0x000000000000000000000000000000000000dead",
    "0x000000000000000000000000000000000000dEaD",
    "0xdead000000000000000042069420694206942069",
)
BINANCE_CHANNEL = "0x2e622bb0dfd32f36aefb84dc4eb14ced42afa80a84f3a4cb31b21488f2a61501"
MAIN_LOG_SPAN = 45000
FALLBACK_LOG_SPAN = 10000
FULL_RECONCILE_SECONDS = 7 * 24 * 3600
PAGE_SIZE = 100
SCHEMA_VERSION = "1.0"

sys.path.insert(0, str(ROOT / "scripts"))


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(Path(path).read_text())


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def is_address(value):
    return isinstance(value, str) and bool(re.fullmatch(r"0x[0-9a-f]{40}", value))


def normalize_address(value):
    require(isinstance(value, str) and bool(re.fullmatch(r"0x[0-9a-fA-F]{40}", value)),
            f"invalid address: {value!r}")
    return value.lower()


def write_atomic(path, obj, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":") if compact else None,
                      indent=None if compact else 1, allow_nan=False)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(data)
    tmp.replace(path)


def parse_time(value):
    require(isinstance(value, str) and value, "timestamp missing")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def core_pack_config(config_path):
    cfg = load(config_path)
    packs = cfg.get("core_packs") or []
    require(len(packs) == 5, "config must define five core packs")
    result = []
    for pack in packs:
        pid = str(pack.get("pack_id") or "").lower()
        require(bool(re.fullmatch(r"0x[0-9a-f]{64}", pid)), f"bad core pack_id for {pack.get('key')}")
        result.append({"key": pack.get("key"), "pack_id": pid})
    return result


def get_token_universe(observatory_db, config_path):
    packs = core_pack_config(config_path)
    pids = [p["pack_id"] for p in packs]
    obs = sqlite3.connect(f"file:{observatory_db}?mode=ro", uri=True)
    try:
        rows = obs.execute(
            f"SELECT DISTINCT token_id FROM slots WHERE pack_id IN ({','.join('?' * len(pids))})",
            pids,
        ).fetchall()
    finally:
        obs.close()
    tokens = sorted({str(int(r[0])) for r in rows if r[0] is not None}, key=int)
    require(tokens, "no core-pack tokenIds found in observatory DB")
    return tokens


def latest_core_token_meta(observatory_db, config_path):
    """Latest archived slot per core tokenId (by archive time, genesis block, set, slot)."""
    packs = core_pack_config(config_path)
    pids = [p["pack_id"] for p in packs]
    obs = sqlite3.connect(f"file:{observatory_db}?mode=ro", uri=True)
    obs.row_factory = sqlite3.Row
    try:
        rows = obs.execute(
            f"""SELECT sl.token_id, sl.value_minor, st.collected_at, st.genesis_block,
                       sl.set_id, sl.slot_index, sl.pack_id, sl.card_name, sl.name,
                       sl.issuer, sl.grade, sl.grade_label, sl.series_name, sl.card_number
                FROM slots sl JOIN sets st ON st.pack_id=sl.pack_id AND st.set_id=sl.set_id
                WHERE sl.pack_id IN ({','.join('?' * len(pids))})
                ORDER BY sl.token_id, st.collected_at DESC, st.genesis_block DESC, sl.set_id DESC, sl.slot_index DESC""",
            pids,
        ).fetchall()
    finally:
        obs.close()
    latest = {}
    for r in rows:
        tok = str(r["token_id"])
        if tok in latest:
            continue
        latest[tok] = {
            "value_minor": int(r["value_minor"]) if r["value_minor"] is not None else None,
            "archived_at": r["collected_at"],
            "genesis_block": r["genesis_block"],
            "set_id": r["set_id"],
            "slot_index": r["slot_index"],
            "pack_id": r["pack_id"],
            "card_name": r["card_name"],
            "name": r["name"],
            "issuer": r["issuer"],
            "grade": r["grade"],
            "grade_label": r["grade_label"],
            "series_name": r["series_name"],
            "card_number": r["card_number"],
        }
    require(len(latest) == len(set(latest)), "duplicate token valuation state")
    return latest


class RpcError(RuntimeError):
    pass


class RpcClient:
    """Main/fallback RPC with bounded retries/backoff. Never log endpoint URLs."""

    def __init__(self, primary_url=None, fallback_url=None, timeout=45, sleep=time.sleep, session=None):
        if primary_url is None or fallback_url is None:
            env_primary = os.environ.get("CORE_RPC_URL")
            env_fallback = os.environ.get("CORE_RPC_FALLBACK_URL")
            if primary_url is None:
                primary_url = env_primary
            if fallback_url is None:
                fallback_url = env_fallback
            if primary_url is None or fallback_url is None:
                try:
                    import chain_rpc_archive as cra
                    if primary_url is None:
                        primary_url = getattr(cra, "RPC", None)
                    if fallback_url is None:
                        fallback_url = getattr(cra, "RPC_FALLBACK", None)
                except Exception:
                    pass
        require(bool(primary_url), "primary RPC endpoint not configured")
        self.endpoints = [{"label": "primary", "url": primary_url, "max_log_span": MAIN_LOG_SPAN}]
        if fallback_url and fallback_url != primary_url:
            self.endpoints.append({"label": "fallback", "url": fallback_url, "max_log_span": FALLBACK_LOG_SPAN})
        self.timeout = timeout
        self.sleep = sleep
        self.requests = 0
        self.min_interval = 0.08
        self.last_request_at = 0.0
        self.http_errors = Counter()
        if session is None:
            import requests
            session = requests.Session()
        self.session = session

    @staticmethod
    def _execution_reverted(error):
        text = json.dumps(error, ensure_ascii=False).lower() if not isinstance(error, str) else error.lower()
        return "revert" in text or '"code": 3' in text or '"code":3' in text

    def _call_endpoint(self, endpoint, method, params, timeout=None):
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        if self.min_interval:
            wait = self.min_interval - (time.monotonic() - self.last_request_at)
            if wait > 0:
                self.sleep(wait)
        self.last_request_at = time.monotonic()
        self.requests += 1
        try:
            response = self.session.post(endpoint["url"], json=payload, timeout=timeout or self.timeout)
            if getattr(response, "status_code", 200) != 200:
                self.http_errors["http_" + str(response.status_code)] += 1
                return None, f"HTTP {response.status_code}"
            body = response.json()
            if "result" in body:
                return body["result"], None
            error = body.get("error")
            if self._execution_reverted(error):
                raise RpcError("execution reverted")
            return None, str(error)[:160]
        except RpcError:
            raise
        except Exception as exc:  # network/JSON errors
            self.http_errors[type(exc).__name__] += 1
            return None, type(exc).__name__

    def call(self, method, params, attempts=5, timeout=None):
        last = None
        for attempt in range(attempts):
            for endpoint in self.endpoints:
                result, error = self._call_endpoint(endpoint, method, params, timeout=timeout)
                if error is None:
                    return result
                last = error
            if attempt + 1 < attempts:
                delay = min(12.0, 2.0 ** attempt + random.random() * 0.8)
                if last and "429" in str(last):
                    delay = max(delay, min(15.0, 3.0 * (attempt + 1)))
                self.sleep(delay)
        raise RpcError(f"rpc {method} failed: {last}")

    def get_logs(self, from_block, to_block, address, topics):
        """Fetch logs with endpoint-specific safe block spans (main <=45k, fallback <=10k)."""
        logs = []
        cursor = int(from_block)
        to_block = int(to_block)
        while cursor <= to_block:
            completed = False
            last = None
            for attempt in range(3):
                for endpoint in self.endpoints:
                    end = min(cursor + endpoint["max_log_span"] - 1, to_block)
                    try:
                        result, error = self._call_endpoint(
                            endpoint, "eth_getLogs",
                            [{"address": address, "topics": topics,
                              "fromBlock": hex(cursor), "toBlock": hex(end)}],
                            timeout=max(self.timeout, 90),
                        )
                    except RpcError as exc:
                        result, error = None, str(exc)
                    if error is None and isinstance(result, list):
                        logs.extend(result)
                        cursor = end + 1
                        completed = True
                        break
                    last = error
                if completed:
                    break
                self.sleep(min(6.0, 1.2 * (attempt + 1)))
            if not completed:
                raise RpcError(f"eth_getLogs failed for range starting {cursor}: {last}")
        return logs


def decode_address_word(value):
    require(isinstance(value, str) and value.startswith("0x"), "bad address word")
    raw = value[2:]
    require(len(raw) == 64, "address word length")
    address = "0x" + raw[-40:].lower()
    require(is_address(address), "invalid decoded address")
    return address


def read_inventory_contract(client, block_hex):
    result = client.call("eth_call", [{"to": PROXY, "data": INVENTORY_SELECTOR}, block_hex])
    address = decode_address_word(result)
    require(address != ZERO, "inventory contract is zero address")
    return address


def lock_block(client, block_override=None):
    if block_override is not None:
        block = client.call("eth_getBlockByNumber", [hex(int(block_override)), False])
    else:
        block = client.call("eth_getBlockByNumber", ["finalized", False])
    require(isinstance(block, dict) and block.get("number") and block.get("hash"), "block header missing")
    height = int(block["number"], 16)
    block_hash = str(block["hash"]).lower()
    require(bool(re.fullmatch(r"0x[0-9a-f]{64}", block_hash)), "bad block hash")
    return height, block_hash


def verify_block_hash(client, height, expected_hash):
    block = client.call("eth_getBlockByNumber", [hex(int(height)), False])
    require(isinstance(block, dict), "block header missing during reorg check")
    require(int(block["number"], 16) == int(height), "block number changed during reorg check")
    return str(block["hash"]).lower() == str(expected_hash).lower()


def load_excluded_config(path):
    if not path or not Path(path).exists():
        return []
    raw = load(path)
    if isinstance(raw, dict):
        raw = raw.get("excluded_contracts", [])
    require(isinstance(raw, list), "excluded_contracts.json must contain a list")
    addresses = []
    for item in raw:
        if isinstance(item, dict):
            addr = item.get("address")
            require(isinstance(addr, str), "excluded contract object entry must include address string")
            addresses.append(normalize_address(addr))
        else:
            require(isinstance(item, str), "excluded contract entry must be an address")
            addresses.append(normalize_address(item))
    return sorted(set(addresses))


def system_exclusions(inventory_contract, config_excluded):
    zero_burn = sorted({ZERO, *BURN_ADDRESSES})
    all_excluded = sorted(set(zero_burn) | {inventory_contract} | set(config_excluded))
    return {
        "inventory_contract": inventory_contract,
        "zero_address": ZERO,
        "burn_addresses": sorted({a.lower() for a in BURN_ADDRESSES}),
        "zero_burn_addresses": zero_burn,
        "config_excluded": sorted(set(config_excluded)),
        "all": all_excluded,
    }


def _word(n):
    # uint256 word; tokenIds near 2**256 would otherwise format wider than 64 hex chars.
    return f"{int(n) & ((1 << 256) - 1):064x}"


def owner_of_batch_data(ids, allow_failure=1):
    """Multicall3 aggregate3(ownerOf(tokenId)) page calldata (bw_assets layout, uint256-safe)."""
    offset = "".join(_word(len(ids) * 32 + i * 192) for i in range(len(ids)))
    prefix = _word(int(NFT, 16)) + _word(allow_failure) + _word(96) + _word(36) + OWNER_OF_SELECTOR[2:]
    return "0x82ad56cb" + _word(32) + _word(len(ids)) + offset + "".join(
        prefix + _word(i) + "0" * 56 for i in ids)


def decode_owner_results(raw, size):
    """Decode Multicall3.aggregate3 Result[] = {bool success; bytes returnData}[]."""
    require(isinstance(raw, str) and raw.startswith("0x"), "bad multicall response")
    data = bytes.fromhex(raw[2:])
    def word_at(pos):
        require(pos + 32 <= len(data), "multicall response truncated")
        return int.from_bytes(data[pos:pos + 32], "big")
    require(word_at(0) == 32 and word_at(32) == size, "multicall batch header")
    base = 64
    owners = []
    for i in range(size):
        offset = word_at(base + 32 * i)
        item = base + offset
        require(item + 96 <= len(data), "multicall item truncated")
        success = word_at(item)
        require(word_at(item + 32) == 64, "multicall returnData offset")
        length = word_at(item + 64)
        if success == 0:
            owners.append(None)
            continue
        require(success == 1 and length == 32, "bad ownerOf returnData")
        owner = "0x" + data[item + 96:item + 128][-20:].hex()
        owners.append(owner.lower())
    return owners


def query_owners(client, token_ids, block_hex, page_size=PAGE_SIZE):
    """Batch ownerOf via Multicall3 aggregate3 (allowFailure=1 handles burned/nonexistent NFTs)."""
    require(1 <= page_size <= 100, "multicall page size must be <= 100")
    owners = {}
    tokens = [int(t) for t in token_ids]
    for start in range(0, len(tokens), page_size):
        chunk = tokens[start:start + page_size]
        data = owner_of_batch_data(chunk, allow_failure=1)
        raw = client.call("eth_call", [{"to": MULTI, "data": data}, block_hex])
        results = decode_owner_results(raw, len(chunk))
        for token, owner in zip(chunk, results):
            owners[str(token)] = owner
    for token in tokens:
        require(str(token) in owners, f"missing ownerOf result for {token}")
    return owners


def fetch_transfer_changes(client, from_block, to_block, tracked_tokens):
    if from_block > to_block:
        return set(), 0
    logs = client.get_logs(from_block, to_block, NFT, [TRANSFER])
    changed = set()
    for log in logs:
        if log.get("removed"):
            continue
        if str(log.get("address", "")).lower() != NFT:
            continue
        topics = [str(t).lower() for t in (log.get("topics") or [])]
        if len(topics) != 4 or topics[0] != TRANSFER:
            continue
        token = str(int(topics[3], 16))
        require(bool(re.fullmatch(r"0x[0-9a-f]{64}", topics[1])) and
                bool(re.fullmatch(r"0x[0-9a-f]{64}", topics[2])), "bad transfer topics")
        if tracked_tokens is None or token in tracked_tokens:
            changed.add(token)
    return changed, len(logs)


def holder_stats(owners, exclusions):
    balances = Counter(addr for addr in owners.values() if addr)
    zero_burn = set(exclusions["zero_burn_addresses"])
    inventory = exclusions["inventory_contract"]
    config_excluded = set(exclusions["config_excluded"])
    total = len(owners)
    burned = sum(1 for v in owners.values() if v is None)
    inventory_tokens = sum(1 for v in owners.values() if v == inventory)
    zero_burn_tokens = sum(1 for v in owners.values() if v in zero_burn) + burned
    config_tokens = sum(1 for v in owners.values() if v in config_excluded)
    active_tokens = total - inventory_tokens - zero_burn_tokens - config_tokens
    active_balances = {addr: count for addr, count in balances.items()
                       if addr not in zero_burn and addr != inventory and addr not in config_excluded}
    require(sum(active_balances.values()) == active_tokens, "active token accounting mismatch")
    return {
        "total_tokens": total,
        "inventory_tokens": inventory_tokens,
        "zero_burn_tokens": zero_burn_tokens,
        "burned_nonexistent_tokens": burned,
        "config_excluded_tokens": config_tokens,
        "active_tokens": active_tokens,
        "active_non_system_holders": len(active_balances),
        "inventory_share": round(inventory_tokens / total, 6) if total else None,
        "zero_burn_share": round(zero_burn_tokens / total, 6) if total else None,
        "config_excluded_share": round(config_tokens / total, 6) if total else None,
        "active_balances": active_balances,
    }


def pnl_board_candidates(observatory_db, checkout_db, config_path, exclusions, limit=20):
    """Return deduplicated candidate addresses for all/binance profit & loss boards (with_lucky & ex_lucky)."""
    packs = core_pack_config(config_path)
    pids = [p["pack_id"] for p in packs]
    pack_key_by_id = {p["pack_id"]: p["key"] for p in packs}
    pack_index = {pid: i for i, pid in enumerate(pids)}
    excluded = set((exclusions or {}).get("all") or [])

    obs = sqlite3.connect(f"file:{observatory_db}?mode=ro", uri=True)
    ch = sqlite3.connect(f"file:{checkout_db}?mode=ro", uri=True)
    try:
        slot_value = {}
        for pid, cid, val_minor in obs.execute(
            f"SELECT lower(pack_id), checkout_id, value_minor FROM slots "
            f"WHERE lower(pack_id) IN ({','.join('?' * len(pids))}) AND checkout_id IS NOT NULL",
            pids,
        ):
            key = f"{pack_index[pid]}:{int(cid)}"
            if key not in slot_value:
                slot_value[key] = int(val_minor) if val_minor is not None else 0

        def new_st():
            return {"draws": 0, "draws_ex": 0, "spend_wei": 0, "spend_ex_wei": 0, "ref_minor": 0, "ref_ex_minor": 0}

        draw_all = defaultdict(new_st)
        draw_bin = defaultdict(new_st)
        for pid_raw, channel_raw, buyer_raw, count_raw, cost_raw, ids_raw in ch.execute(
            f"SELECT lower(pack_id), lower(channel), lower(buyer), count, cost_wei, ids_json "
            f"FROM checkout_raw WHERE lower(pack_id) IN ({','.join('?' * len(pids))})",
            pids,
        ):
            if not buyer_raw or buyer_raw in excluded:
                continue
            count = int(count_raw or 0)
            if count <= 0:
                continue
            cost_wei = int(cost_raw)
            if cost_wei % count != 0:
                continue
            unit_wei = cost_wei // count
            ids = json.loads(ids_raw)
            if not isinstance(ids, list) or len(ids) != count:
                continue
            pidx = pack_index[pid_raw]
            is_lucky = pack_key_by_id[pid_raw] == "lucky"
            is_binance = channel_raw == BINANCE_CHANNEL
            for raw_cid in ids:
                vm = slot_value.get(f"{pidx}:{int(raw_cid)}")
                if vm is None:
                    continue
                targets = (draw_all[buyer_raw], draw_bin[buyer_raw]) if is_binance else (draw_all[buyer_raw],)
                for st in targets:
                    st["draws"] += 1
                    st["spend_wei"] += unit_wei
                    st["ref_minor"] += vm
                    if not is_lucky:
                        st["draws_ex"] += 1
                        st["spend_ex_wei"] += unit_wei
                        st["ref_ex_minor"] += vm
    finally:
        obs.close()
        ch.close()

    candidates = set()
    wei_scale = Decimal(10 ** 18)
    cent_scale = Decimal(100)
    for draw_stats in (draw_all, draw_bin):
        for mode in ("with_lucky", "ex_lucky"):
            rows = []
            for addr, st in draw_stats.items():
                draws = st["draws_ex"] if mode == "ex_lucky" else st["draws"]
                if draws < 5:
                    continue
                ref_m = st["ref_ex_minor"] if mode == "ex_lucky" else st["ref_minor"]
                sp_w = st["spend_ex_wei"] if mode == "ex_lucky" else st["spend_wei"]
                profit = Decimal(ref_m) / cent_scale - Decimal(sp_w) / wei_scale
                rows.append((profit, addr))
            rows_profit = sorted(rows, key=lambda x: (-x[0], x[1]))[:limit]
            rows_loss = sorted(rows, key=lambda x: (x[0], x[1]))[:limit]
            for _, addr in rows_profit:
                candidates.add(addr)
            for _, addr in rows_loss:
                candidates.add(addr)
    return sorted(candidates)


def contract_checks_for_top_holders(client, block_hex, active_balances, token_meta, owners, exclusions, limit=30,
                                    buyers_set=None, extra_candidates=None):
    """Read-only eth_getCode for union of all/binance top holders and public P&L board candidates."""
    zero_burn = set(exclusions["zero_burn_addresses"])
    inventory = exclusions["inventory_contract"]
    config_excluded = set(exclusions["config_excluded"])
    all_excluded = set(exclusions.get("all") or []) | zero_burn | {inventory} | config_excluded
    values = {addr: 0 for addr in active_balances}
    for token, owner in owners.items():
        if owner in values and owner not in all_excluded:
            meta = token_meta.get(token)
            if meta and meta.get("value_minor") is not None:
                values[owner] += int(meta["value_minor"])
    by_count = sorted(active_balances, key=lambda a: (-active_balances[a], a))[:limit]
    by_value = sorted(active_balances, key=lambda a: (-values[a], -active_balances[a], a))[:limit]
    candidate_set = set(by_count) | set(by_value)
    if buyers_set:
        bin_holders = [a for a in active_balances if a in buyers_set]
        candidate_set |= set(sorted(bin_holders, key=lambda a: (-active_balances[a], a))[:limit])
        candidate_set |= set(sorted(bin_holders, key=lambda a: (-values[a], -active_balances[a], a))[:limit])
    if extra_candidates:
        candidate_set |= {str(a).lower() for a in extra_candidates if a}
    candidates = sorted(a for a in candidate_set if a not in all_excluded and is_address(a))
    checks = {}
    for address in candidates:
        code = client.call("eth_getCode", [address, block_hex])
        require(isinstance(code, str) and code.startswith("0x"), "invalid eth_getCode result")
        code_hex = code[2:]
        require(len(code_hex) % 2 == 0, "odd eth_getCode byte length")
        code_size = len(code_hex) // 2
        checks[address] = {
            "code_size": code_size,
            "is_contract": code_size > 0,
            "checked_block": int(block_hex, 16),
        }
    return checks


def binance_buyer_sets(checkout_db, config_path, active_holder_addresses):
    pids = [p["pack_id"] for p in core_pack_config(config_path)]
    ch = sqlite3.connect(f"file:{checkout_db}?mode=ro", uri=True)
    try:
        rows = ch.execute(
            f"SELECT DISTINCT lower(buyer) FROM checkout_raw "
            f"WHERE channel=? AND pack_id IN ({','.join('?' * len(pids))})",
            (BINANCE_CHANNEL, *pids),
        ).fetchall()
    finally:
        ch.close()
    buyers = {str(r[0]).lower() for r in rows if r[0]}
    intersection = buyers & set(active_holder_addresses)
    return buyers, intersection


def binance_buyer_intersection(checkout_db, config_path, active_holder_addresses):
    buyers, intersection = binance_buyer_sets(checkout_db, config_path, active_holder_addresses)
    return len(buyers), len(intersection)


def checkpoint_payload(snapshot_bytes, snapshot, mode, last_full_reconcile_at):
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "block_number": snapshot["block"]["number"],
        "block_hash": snapshot["block"]["hash"],
        "last_full_reconcile_at": last_full_reconcile_at,
        "updated_at": snapshot["generated_at"],
        "latest_inventory_contract": snapshot["latest_inventory_contract"],
        "snapshot_sha256": sha256_bytes(snapshot_bytes),
        "snapshot_file": "snapshot.json",
    }


def load_verified_snapshot(holdings_dir, require_checkpoint=True):
    holdings_dir = Path(holdings_dir)
    snapshot_path = holdings_dir / "snapshot.json"
    checkpoint_path = holdings_dir / "checkpoint.json"
    if not snapshot_path.exists() or (require_checkpoint and not checkpoint_path.exists()):
        raise ValueError("wallet holdings snapshot/checkpoint missing")
    snapshot_bytes = snapshot_path.read_bytes()
    try:
        snapshot = json.loads(snapshot_bytes)
    except Exception as exc:
        raise ValueError(f"corrupt wallet holdings snapshot: {exc}")
    checkpoint = None
    if checkpoint_path.exists():
        try:
            checkpoint = json.loads(checkpoint_path.read_text())
        except Exception as exc:
            raise ValueError(f"corrupt wallet holdings checkpoint: {exc}")
        require(checkpoint.get("schema_version") == SCHEMA_VERSION, "checkpoint schema version mismatch")
        require(checkpoint.get("snapshot_sha256") == sha256_bytes(snapshot_bytes),
                "wallet holdings snapshot hash mismatch")
        require(isinstance(checkpoint.get("block_number"), int) and checkpoint["block_number"] >= 0,
                "checkpoint block_number invalid")
        require(bool(re.fullmatch(r"0x[0-9a-f]{64}", str(checkpoint.get("block_hash", "")))),
                "checkpoint block_hash invalid")
        require(bool(checkpoint.get("last_full_reconcile_at")), "checkpoint last_full_reconcile_at missing")
        require(checkpoint.get("block_number") == (snapshot.get("block") or {}).get("number"),
                "checkpoint/snapshot block number mismatch")
        require(checkpoint.get("block_hash") == (snapshot.get("block") or {}).get("hash"),
                "checkpoint/snapshot block hash mismatch")
    elif require_checkpoint:
        raise ValueError("wallet holdings checkpoint missing")
    require(snapshot.get("schema_version") == SCHEMA_VERSION, "snapshot schema version mismatch")
    block = snapshot.get("block") or {}
    require(isinstance(block.get("number"), int) and block["number"] >= 0, "snapshot block number invalid")
    require(bool(re.fullmatch(r"0x[0-9a-f]{64}", str(block.get("hash", "")))), "snapshot block hash invalid")
    require(is_address(snapshot.get("latest_inventory_contract")), "snapshot inventory contract invalid")
    owners = snapshot.get("owners")
    require(isinstance(owners, dict) and owners, "snapshot owners missing")
    for token, owner in owners.items():
        require(isinstance(token, str) and token == str(int(token)) and int(token) >= 0, "snapshot tokenId invalid")
        require(owner is None or (isinstance(owner, str) and bool(re.fullmatch(r"0x[0-9a-f]{40}", owner))),
                "snapshot owner invalid")
    require(isinstance(snapshot.get("contract_checks"), dict), "snapshot contract_checks missing")
    return snapshot, checkpoint, snapshot_bytes


def snapshot_stats(snapshot, exclusions):
    stats = holder_stats(snapshot["owners"], exclusions)
    active_balances = stats.pop("active_balances")
    return stats, active_balances


def build_top15_features(active_balances, owners, token_meta, contract_checks, binance_buyers=None, limit=15):
    values = Counter()
    for token, owner in owners.items():
        if owner in active_balances:
            meta = token_meta.get(token) or {}
            if meta.get("value_minor") is not None:
                values[owner] += int(meta["value_minor"])
    top_count = sorted(active_balances, key=lambda a: (-active_balances[a], a))[:limit]
    top_value = sorted(active_balances, key=lambda a: (-values[a], -active_balances[a], a))[:limit]
    union = sorted(set(top_count) | set(top_value), key=lambda a: (-active_balances[a], a))
    out = []
    for addr in union:
        check = contract_checks.get(addr) or {}
        out.append({
            "address": addr,
            "masked": addr[:6] + "…" + addr[-4:],
            "holdings_count": active_balances[addr],
            "reference_value_usd": round(values[addr] / 100.0, 2),
            "code_size": check.get("code_size"),
            "is_contract": bool(check.get("is_contract", False)),
            "in_count_top15": addr in top_count,
            "in_value_top15": addr in top_value,
            "known_binance_buyer": (addr in binance_buyers) if binance_buyers is not None else None,
        })
    return out


def write_snapshot_atomic(holdings_dir, snapshot, checkpoint):
    holdings_dir = Path(holdings_dir)
    holdings_dir.mkdir(parents=True, exist_ok=True)
    snapshot_text = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    snapshot_bytes = snapshot_text.encode()
    checkpoint = {**checkpoint, "snapshot_sha256": sha256_bytes(snapshot_bytes)}
    snapshot_path = holdings_dir / "snapshot.json"
    checkpoint_path = holdings_dir / "checkpoint.json"
    tmp_snapshot = snapshot_path.with_suffix(".json.partial")
    tmp_checkpoint = checkpoint_path.with_suffix(".json.partial")
    tmp_snapshot.write_bytes(snapshot_bytes)
    tmp_checkpoint.write_text(json.dumps(checkpoint, ensure_ascii=False, indent=1, allow_nan=False))
    tmp_snapshot.replace(snapshot_path)
    tmp_checkpoint.replace(checkpoint_path)
    return checkpoint


def run_full(client, token_ids, observatory_db, checkout_db, config_path, holdings_dir,
             config_excluded, block_override=None, summary_out=None):
    started = time.time()
    token_meta = latest_core_token_meta(observatory_db, config_path)
    height, block_hash = lock_block(client, block_override)
    block_hex = hex(height)
    inventory = read_inventory_contract(client, block_hex)
    exclusions = system_exclusions(inventory, config_excluded)
    owners = query_owners(client, token_ids, block_hex)
    require(verify_block_hash(client, height, block_hash), "block hash changed during full snapshot (reorg)")
    stats, active_balances = snapshot_stats({"owners": owners}, exclusions)
    buyers_set, intersection_set = binance_buyer_sets(checkout_db, config_path, active_balances.keys())
    binance_buyers_n, binance_intersection_n = len(buyers_set), len(intersection_set)
    pnl_candidates = pnl_board_candidates(observatory_db, checkout_db, config_path, exclusions)
    checks = contract_checks_for_top_holders(
        client, block_hex, active_balances, token_meta, owners, exclusions,
        buyers_set=buyers_set, extra_candidates=pnl_candidates,
    )
    generated_at = now_iso()
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "mode": "full",
        "generated_at": generated_at,
        "elapsed_seconds": round(time.time() - started, 3),
        "requests": client.requests,
        "block": {"number": height, "hash": block_hash},
        "latest_inventory_contract": inventory,
        "exclusions": exclusions,
        "total_tokens": len(owners),
        "owners": owners,
        "contract_checks": checks,
        "stats": stats,
    }
    checkpoint = {
        "schema_version": SCHEMA_VERSION,
        "mode": "full",
        "block_number": height,
        "block_hash": block_hash,
        "last_full_reconcile_at": generated_at,
        "updated_at": generated_at,
        "latest_inventory_contract": inventory,
        "contract_checks_count": len(checks),
    }
    saved = write_snapshot_atomic(holdings_dir, snapshot, checkpoint)
    summary = {
        "mode": "full", "block_number": height, "block_hash": block_hash,
        "latest_inventory_contract": inventory,
        "elapsed_seconds": round(time.time() - started, 3), "requests": client.requests,
        "total_independent_tokens": len(owners),
        "inventory_tokens": stats["inventory_tokens"], "inventory_share": stats["inventory_share"],
        "zero_burn_tokens": stats["zero_burn_tokens"], "zero_burn_share": stats["zero_burn_share"],
        "active_tokens": stats["active_tokens"],
        "active_non_system_holders": stats["active_non_system_holders"],
        "binance_historical_buyers": binance_buyers_n,
        "binance_buyer_intersection": binance_intersection_n,
        "contract_checks": len(checks),
        "contract_holders_top15": [x for x in build_top15_features(
            active_balances, owners, token_meta, checks, buyers_set, limit=15) if x["is_contract"]],
        "checkpoint_sha256": saved["snapshot_sha256"],
        "finished_at": now_iso(),
    }
    write_atomic(Path(holdings_dir) / "last-run-summary.json", summary)
    if summary_out:
        write_atomic(summary_out, summary)
    return summary


def should_full_fallback(client, checkpoint, snapshot, now):
    if checkpoint is None or snapshot is None:
        return "missing_checkpoint"
    try:
        spent = now - parse_time(checkpoint.get("last_full_reconcile_at"))
    except Exception:
        return "invalid_last_full_reconcile_at"
    if spent.total_seconds() > FULL_RECONCILE_SECONDS:
        return "full_reconcile_expired"
    try:
        if not verify_block_hash(client, checkpoint["block_number"], checkpoint["block_hash"]):
            return "reorg_hash_mismatch"
    except Exception:
        return "checkpoint_block_unavailable"
    return None


def run_incremental(client, token_ids, observatory_db, checkout_db, config_path, holdings_dir,
                    config_excluded, block_override=None, summary_out=None, force_full_reason_only=False):
    started = time.time()
    token_meta = latest_core_token_meta(observatory_db, config_path)
    try:
        previous, checkpoint, _ = load_verified_snapshot(holdings_dir)
    except ValueError as exc:
        if "missing" in str(exc):
            summary = run_full(client, token_ids, observatory_db, checkout_db, config_path,
                               holdings_dir, config_excluded, block_override, summary_out)
            summary["fallback_reason"] = "missing_checkpoint"
            write_atomic(Path(holdings_dir) / "last-run-summary.json", summary)
            if summary_out:
                write_atomic(summary_out, summary)
            return summary
        raise
    now = datetime.now(timezone.utc)
    reason = should_full_fallback(client, checkpoint, previous, now)
    if reason:
        summary = run_full(client, token_ids, observatory_db, checkout_db, config_path,
                           holdings_dir, config_excluded, block_override, summary_out)
        summary["mode"] = "full"
        summary["fallback_reason"] = reason
        write_atomic(Path(holdings_dir) / "last-run-summary.json", summary)
        if summary_out:
            write_atomic(summary_out, summary)
        return summary
    if force_full_reason_only:
        return None
    height, block_hash = lock_block(client, block_override)
    if height < checkpoint["block_number"]:
        summary = run_full(client, token_ids, observatory_db, checkout_db, config_path,
                           holdings_dir, config_excluded, block_override, summary_out)
        summary["fallback_reason"] = "block_regressed"
        write_atomic(Path(holdings_dir) / "last-run-summary.json", summary)
        if summary_out:
            write_atomic(summary_out, summary)
        return summary
    block_hex = hex(height)
    inventory = read_inventory_contract(client, block_hex)
    if inventory != previous["latest_inventory_contract"]:
        summary = run_full(client, token_ids, observatory_db, checkout_db, config_path,
                           holdings_dir, config_excluded, block_override, summary_out)
        summary["fallback_reason"] = "inventory_contract_changed"
        write_atomic(Path(holdings_dir) / "last-run-summary.json", summary)
        if summary_out:
            write_atomic(summary_out, summary)
        return summary
    exclusions = system_exclusions(inventory, config_excluded)
    owners = dict(previous["owners"])
    new_tokens = sorted(set(token_ids) - set(owners), key=int)
    tracked = set(owners) | set(token_ids)
    changed, log_count = fetch_transfer_changes(client, checkpoint["block_number"] + 1, height, tracked)
    refresh = sorted(changed | set(new_tokens), key=int)
    if refresh:
        refreshed = query_owners(client, refresh, block_hex)
        owners.update(refreshed)
    require(verify_block_hash(client, height, block_hash), "block hash changed during incremental snapshot (reorg)")
    stats, active_balances = snapshot_stats({"owners": owners}, exclusions)
    buyers_set, intersection_set = binance_buyer_sets(checkout_db, config_path, active_balances.keys())
    binance_buyers_n, binance_intersection_n = len(buyers_set), len(intersection_set)
    pnl_candidates = pnl_board_candidates(observatory_db, checkout_db, config_path, exclusions)
    checks = contract_checks_for_top_holders(
        client, block_hex, active_balances, token_meta, owners, exclusions,
        buyers_set=buyers_set, extra_candidates=pnl_candidates,
    )
    generated_at = now_iso()
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "mode": "incremental",
        "generated_at": generated_at,
        "elapsed_seconds": round(time.time() - started, 3),
        "requests": client.requests,
        "block": {"number": height, "hash": block_hash},
        "latest_inventory_contract": inventory,
        "exclusions": exclusions,
        "total_tokens": len(owners),
        "owners": owners,
        "contract_checks": checks,
        "stats": stats,
    }
    checkpoint_out = {
        "schema_version": SCHEMA_VERSION,
        "mode": "incremental",
        "block_number": height,
        "block_hash": block_hash,
        "last_full_reconcile_at": checkpoint["last_full_reconcile_at"],
        "updated_at": generated_at,
        "latest_inventory_contract": inventory,
        "contract_checks_count": len(checks),
    }
    saved = write_snapshot_atomic(holdings_dir, snapshot, checkpoint_out)
    summary = {
        "mode": "incremental", "block_number": height, "block_hash": block_hash,
        "previous_block_number": checkpoint["block_number"],
        "latest_inventory_contract": inventory,
        "elapsed_seconds": round(time.time() - started, 3), "requests": client.requests,
        "logs_fetched": log_count, "changed_tokens": len(changed), "new_tokens": len(new_tokens),
        "refreshed_tokens": len(refresh),
        "total_independent_tokens": len(owners),
        "inventory_tokens": stats["inventory_tokens"], "inventory_share": stats["inventory_share"],
        "zero_burn_tokens": stats["zero_burn_tokens"], "zero_burn_share": stats["zero_burn_share"],
        "active_tokens": stats["active_tokens"],
        "active_non_system_holders": stats["active_non_system_holders"],
        "binance_historical_buyers": binance_buyers_n,
        "binance_buyer_intersection": binance_intersection_n,
        "contract_checks": len(checks),
        "contract_holders_top15": [x for x in build_top15_features(
            active_balances, owners, token_meta, checks, buyers_set, limit=15) if x["is_contract"]],
        "checkpoint_sha256": saved["snapshot_sha256"],
        "finished_at": now_iso(),
    }
    write_atomic(Path(holdings_dir) / "last-run-summary.json", summary)
    if summary_out:
        write_atomic(summary_out, summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["full", "incremental"], default="full")
    parser.add_argument("--holdings-dir", type=Path,
                        default=Path("/home/alex/slowmoonship/TCGCard/multi-pack-evidence/wallet-holdings"))
    parser.add_argument("--observatory-db", type=Path,
                        default=Path("/home/alex/slowmoonship/TCGCard/multi-pack-evidence/db/observatory.sqlite"))
    parser.add_argument("--checkout-db", type=Path,
                        default=Path("/home/alex/slowmoonship/TCGCard/multi-pack-evidence/db/checkout.sqlite"))
    parser.add_argument("--config", type=Path, default=ROOT / "config/gate-data.json")
    parser.add_argument("--excluded-contracts", type=Path, default=None)
    parser.add_argument("--rpc-url", default=None)
    parser.add_argument("--fallback-url", default=None)
    parser.add_argument("--block", type=int, default=None)
    parser.add_argument("--metrics-out", type=Path, default=None)
    args = parser.parse_args()
    holdings_dir = args.holdings_dir.resolve()
    if args.excluded_contracts:
        config_excluded = load_excluded_config(args.excluded_contracts)
    else:
        config_excluded = sorted(set(load_excluded_config(ROOT / "config/excluded_contracts.json"))
                                 | set(load_excluded_config(holdings_dir / "excluded_contracts.json")))
    holdings_dir.mkdir(parents=True, exist_ok=True)
    lock_path = holdings_dir / ".wallet_holdings.lock"
    lock = open(lock_path, "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another wallet_holdings process is running", file=sys.stderr)
        return 3
    try:
        token_ids = get_token_universe(args.observatory_db, args.config)
        client = RpcClient(args.rpc_url, args.fallback_url)
        if args.mode == "full":
            summary = run_full(client, token_ids, args.observatory_db, args.checkout_db,
                               args.config, holdings_dir, config_excluded, args.block, args.metrics_out)
        else:
            summary = run_incremental(client, token_ids, args.observatory_db, args.checkout_db,
                                      args.config, holdings_dir, config_excluded, args.block, args.metrics_out)
        printable = {k: summary.get(k) for k in (
            "mode", "block_number", "elapsed_seconds", "requests", "refreshed_tokens",
            "total_independent_tokens", "inventory_share", "zero_burn_share",
            "active_non_system_holders", "binance_buyer_intersection", "fallback_reason")}
        print(json.dumps({k: v for k, v in printable.items() if v is not None}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"wallet_holdings failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            fcntl.flock(lock, fcntl.LOCK_UN)
        except Exception:
            pass
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
