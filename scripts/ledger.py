"""Collect and publish a minimal, independently verified Solana cohort."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import argparse
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RPCS = ("https://api.mainnet.solana.com", "https://solana-rpc.publicnode.com")
SINK = "GachaNgyXTU3zFogQ8Z5jR2BLXs8215X2AtEH18VxJq3"
CORE = "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d"
COLLECTION = "CCryptUfeFSZ3Fgc9FLeKrhLVAP67FSqi1GuVoj9CRac"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
MEMO_IDS = {"MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"}
MEMO = re.compile(r"([a-zA-Z0-9_-]*?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}):(open|send|buyback)(?::r[0-9a-f]+)?")
ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
SIG = re.compile(r"[1-9A-HJ-NP-Za-km-z]{80,90}")
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SOURCE = "Solana mainnet / finalized"
ROLES = ("open", "send", "buyback")
CONTRACTS = {
    "overview": "Cohort spot checks and matched cycles; open, send and buyback are distinct events.",
    "daily_market_metrics": "Verified sends in the tracked mint cohort, grouped by UTC day.",
    "machine_metrics": "Cycles grouped by exact USDC payment; the chain does not identify a pack catalogue.",
    "latest_events": "Verified finalized cohort events, sorted by block time.",
    "species_market_metrics": "Research registry based on attributed PokéAPI facts. Market observations unavailable.",
    "card_lifecycle_metrics": "One Core mint. Payment, transfer and return joined by memo and matching accounts.",
    "data_status": "Last check and latest verified event are independent timestamps.",
}


def utc(value=None):
    dt = datetime.fromtimestamp(value, timezone.utc) if value is not None else datetime.now(timezone.utc)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as out:
            json.dump(obj, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.write("\n")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


class SourceUnavailable(Exception):
    pass


class Rpc:
    def __init__(self):
        self.requests = 0
        self.last_request = 0
        self.preferred = 0

    def call(self, method, params):
        data = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        for step in range(4):
            endpoint = RPCS[(self.preferred + step) % len(RPCS)]
            time.sleep(max(0, 1.15 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            self.requests += 1
            if self.requests > 100:
                raise SourceUnavailable("request_budget")
            try:
                request = Request(endpoint, data, {"Content-Type": "application/json"}, method="POST")
                with urlopen(request, timeout=12) as response:
                    payload = json.load(response)
                if payload.get("id") == 1 and payload.get("result") is not None:
                    self.preferred = RPCS.index(endpoint)
                    return payload["result"]
            except HTTPError as exc:
                delay = exc.headers.get("Retry-After", "")
                if exc.code == 429 and delay.isdecimal() and int(delay) > 10:
                    raise SourceUnavailable("rate_limit")
                if delay.isdecimal():
                    time.sleep(min(10, int(delay)))
            except (URLError, TimeoutError, ValueError, OSError):
                pass
            if step >= 1:
                time.sleep(2 ** step)
        raise SourceUnavailable("rpc_unavailable")

    def tx(self, sig):
        tx = self.call("getTransaction", [sig, {"encoding": "jsonParsed", "commitment": "finalized",
                                               "maxSupportedTransactionVersion": 0}])
        if tx.get("transaction", {}).get("signatures", [None])[0] != sig:
            raise SourceUnavailable("signature_mismatch")
        return tx

    def history(self, address, before=None):
        options = {"limit": 100, "commitment": "finalized"}
        if before:
            options["before"] = before
        rows = self.call("getSignaturesForAddress", [address, options])
        if not isinstance(rows, list) or any(not SIG.fullmatch(row.get("signature", "")) for row in rows):
            raise SourceUnavailable("invalid_index")
        return rows


def opcode(value):
    number = 0
    for char in value:
        number = number * 58 + ALPHABET.index(char)
    raw = bytes(len(value) - len(value.lstrip("1"))) + number.to_bytes((number.bit_length() + 7)//8, "big")
    return raw[:1]


def instruction_stream(tx):
    yield from tx["transaction"]["message"]["instructions"]
    for group in tx["meta"].get("innerInstructions") or []:
        yield from group["instructions"]


def parse(tx, mint):
    meta = tx.get("meta")
    if not meta or meta.get("err") is not None or type(tx.get("blockTime")) is not int:
        return None
    instructions = list(instruction_stream(tx))
    signer = {a["pubkey"] for a in tx["transaction"]["message"]["accountKeys"]
              if isinstance(a, dict) and a.get("signer")}
    memos = [match for ix in instructions if ix.get("programId") in MEMO_IDS and
             isinstance(ix.get("parsed"), str) and (match := MEMO.fullmatch(ix["parsed"]))]
    if len(memos) != 1:
        return None
    memo, role = memos[0].groups()
    keys = tx["transaction"]["message"]["accountKeys"]
    by_account = defaultdict(set)
    net = defaultdict(int)
    for sign, field in ((-1, "preTokenBalances"), (1, "postTokenBalances")):
        for item in meta.get(field) or []:
            if item.get("mint") != USDC or not item.get("owner") or item["uiTokenAmount"]["decimals"] != 6:
                continue
            account = keys[item["accountIndex"]]
            by_account[account["pubkey"] if isinstance(account, dict) else account].add(item["owner"])
            net[item["owner"]] += sign * int(item["uiTokenAmount"]["amount"])
    transfers = []
    cards = []
    for ix in instructions:
        program = ix.get("programId")
        accounts = ix.get("accounts") or []
        if program == CORE and len(accounts) >= 5 and accounts[:2] == [mint, COLLECTION] and opcode(ix.get("data", "")) == b"\x0e":
            cards.append((accounts[3], accounts[4]))
        parsed = ix.get("parsed")
        if program != TOKEN or not isinstance(parsed, dict) or parsed.get("type") not in {"transfer", "transferChecked"}:
            continue
        info = parsed["info"]
        owners = [by_account[info[label]] for label in ("source", "destination")]
        if any(len(result) != 1 for result in owners) or info.get("mint", USDC) != USDC:
            continue
        src, dst = [next(iter(owner)) for owner in owners]
        amount = int(info.get("tokenAmount", {}).get("amount", info.get("amount", 0)))
        if amount > 0:
            transfers.append((src, dst, amount))
    event = {"memo": memo, "role": role, "signature": tx["transaction"]["signatures"][0],
             "timestamp": tx["blockTime"], "slot": tx["slot"]}
    if role == "open":
        money = [(src, n) for src, dst, n in transfers if dst == SINK and net[dst] == n and src in signer]
        if len(money) == 1 and not cards:
            player, amount = money[0]
            if net[player] == -amount:
                return {**event, "player": player, "atoms": amount, "funding": "direct"}
            funding = [(src, n) for src, dst, n in transfers if dst == player and src not in {player, SINK}
                       and n == amount and net[src] == -amount]
            if len(funding) == 1 and net[player] == 0:
                return {**event, "player": player, "atoms": amount, "funding": "routed"}
        return None
    if len(cards) != 1 or cards[0][0] not in signer or cards[0][0] == cards[0][1]:
        return None
    if role == "send":
        return {**event, "player": cards[0][1], "inventory": cards[0][0], "atoms": None}
    money = [(dst, n) for src, dst, n in transfers if src == SINK and dst == cards[0][0]
             and net[src] == -n and net[dst] == n]
    if len(money) == 1:
        return {**event, "player": cards[0][0], "inventory": cards[0][1], "atoms": money[0][1]}
    return None


def pair(events):
    groups = defaultdict(lambda: defaultdict(dict))
    for row in events:
        if row:
            groups[row["memo"]][row["role"]][row["signature"]] = row
    cycles = []
    pending = set()
    for roles in groups.values():
        if any(len(roles[role]) != 1 for role in ROLES):
            pending.update(row["signature"] for role in ("send", "buyback") for row in roles[role].values())
            continue
        payment, award, back = (next(iter(roles[role].values())) for role in ROLES)
        if (payment["player"] != award["player"] or back["player"] != award["player"]
                or back["inventory"] != award["inventory"]
                or not payment["slot"] <= award["slot"] <= back["slot"]
                or not payment["timestamp"] <= award["timestamp"] <= back["timestamp"]):
            continue
        cycle = {public: {key: row[key] for key in ("signature", "timestamp", "slot", "atoms")}
                 for public, row in zip(("payment", "award", "buyback"), (payment, award, back))}
        cycle["payment"]["funding"] = payment["funding"]
        cycles.append(cycle)
    return sorted(cycles, key=lambda r: (r["award"]["slot"], r["award"]["signature"])), pending


def bootstrap(rpc, config, fixtures=None):
    signatures = config["transactions"]
    evidence = [fixtures[sig] if fixtures is not None else rpc.tx(sig) for sig in signatures]
    cycles, pending = pair(parse(tx, config["mint"]) for tx in evidence)
    if pending or not cycles or len(cycles) * 3 != len(signatures):
        raise ValueError(f"historical evidence only verified {len(cycles)} of {len(signatures)//3} cycles")
    return {"schema_version": 1, "mint": config["mint"], "cycles": cycles, "checkpoint": None,
            "pending": [], "poll_started": None, "last_success": None, "last_attempt": utc(),
            "status": "archive", "requests": rpc.requests}


def update(rpc, state, now):
    mint = state["mint"]
    head = None
    before = None
    selected = set(state["pending"])
    oldest = None
    crossed = False
    cutoff = now - 24*60*60
    known = {row[k]["signature"] for row in state["cycles"] for k in ("payment", "award", "buyback")}
    for _ in range(3):
        rows = rpc.history(mint, before)
        if before is None:
            head = rows[0]["signature"] if rows else state["checkpoint"]
        if not rows:
            crossed = state["checkpoint"] is None
            break
        for row in rows:
            stamp = row.get("blockTime")
            oldest = stamp if stamp is not None else oldest
            if row["signature"] == state["checkpoint"] or (not state["checkpoint"] and stamp is not None and stamp < cutoff):
                crossed = True
                break
            if row.get("err") is None:
                # The address index is a discovery hint. The parsed transaction is the proof.
                if re.search(r":(?:send|buyback)(?::r[0-9a-f]+)?$", row.get("memo") or ""):
                    selected.add(row["signature"])
        if crossed:
            break
        if len(rows) < 100:
            crossed = state["checkpoint"] is None
            break
        before = rows[-1]["signature"]
    if not crossed or len(selected - known) > 24:
        raise SourceUnavailable("coverage_budget")
    events = []
    for sig in sorted(selected - known):
        event = parse(rpc.tx(sig), mint)
        if event and now - event["timestamp"] <= 7*86400:
            events.append(event)
    opened = {row["memo"] for row in events if row["role"] == "open"}
    for event in list(events):
        if event["role"] != "send" or event["memo"] in opened:
            continue
        for row in rpc.history(event["player"], before=event["signature"]):
            memo = row.get("memo") or ""
            if row.get("err") is None and memo.endswith(event["memo"] + ":open"):
                payment = parse(rpc.tx(row["signature"]), mint)
                if payment:
                    events.append(payment)
                    opened.add(event["memo"])
                    break
    cycles, waiting = pair(events)
    cycles = sorted(state["cycles"] + cycles, key=lambda r: (r["award"]["slot"], r["award"]["signature"]))
    return {**state, "cycles": cycles, "checkpoint": head, "pending": sorted(waiting),
            "poll_started": state["poll_started"] if state["poll_started"] is not None else oldest if oldest is not None else now,
            "last_success": utc(now), "last_attempt": utc(now), "status": "checked", "requests": rpc.requests}


def validate(state, config):
    fields = {"schema_version","mint","cycles","checkpoint","pending","poll_started","last_success","last_attempt","status","requests"}
    if set(state) != fields or state["schema_version"] != 1 or state["mint"] != config["mint"] or not ADDRESS.fullmatch(state["mint"]):
        raise ValueError("state schema mismatch")
    if state["status"] not in {"archive","checked","retained"} or type(state["requests"]) is not int or not 0 <= state["requests"] <= 100:
        raise ValueError("invalid run record")
    seen = set()
    if not state["cycles"]:
        raise ValueError("cannot publish empty evidence")
    for cycle in state["cycles"]:
        if set(cycle) != {"payment","award","buyback"}:
            raise ValueError("unexpected event")
        slots, times = [], []
        for label in ("payment", "award", "buyback"):
            row = cycle[label]
            sig = row["signature"]
            allowed = {"signature","timestamp","slot","atoms"}
            if label == "payment":
                allowed.add("funding")
                if row.get("funding") not in {"direct","routed"}:
                    raise ValueError("invalid funding rail")
            if set(row) != allowed or not SIG.fullmatch(sig) or sig in seen:
                raise ValueError("invalid or duplicate evidence")
            if type(row["timestamp"]) is not int or type(row["slot"]) is not int or row["slot"] <= 0:
                raise ValueError("invalid Solana time or slot")
            if label == "award":
                if row["atoms"] is not None:
                    raise ValueError("asset movement has no USDC amount")
            elif type(row["atoms"]) is not int or not 0 < row["atoms"] < 10**14:
                raise ValueError("invalid USDC amount")
            seen.add(sig)
            slots.append(row["slot"])
            times.append(row["timestamp"])
        if slots != sorted(slots) or times != sorted(times):
            raise ValueError("non-chronological cycle")
    for sig in [*state["pending"], state["checkpoint"]]:
        if sig is not None and not SIG.fullmatch(sig):
            raise ValueError("invalid checkpoint")
    for stamp in (state["last_attempt"], state["last_success"]):
        if stamp is not None:
            datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    if len(state["pending"]) > 24 or state["poll_started"] is not None and type(state["poll_started"]) is not int:
        raise ValueError("invalid pending or scope")
    return state


def export(state, destination, species):
    cycles = state["cycles"]
    latest = max(row["buyback"]["timestamp"] for row in cycles)
    oldest = min(row["payment"]["timestamp"] for row in cycles)
    generated = utc()
    last = state["last_success"]
    end = int(datetime.fromisoformat(last).timestamp()) if last else None
    window = [row for row in cycles if end and end-86400 < row["award"]["timestamp"] <= end]
    window_available = end is not None and state["poll_started"] is not None and state["poll_started"] <= end-86400
    paid = sum(row["payment"]["atoms"] for row in cycles)
    refund = sum(row["buyback"]["atoms"] for row in cycles)
    daily = defaultdict(int)
    groups = defaultdict(lambda: {"cycles": 0, "paid_atoms": 0, "recovered_atoms": 0})
    entries = []
    for row in cycles:
        daily[utc(row["award"]["timestamp"])[:10]] += 1
        group = groups[row["payment"]["atoms"]]
        group["cycles"] += 1
        group["paid_atoms"] += row["payment"]["atoms"]
        group["recovered_atoms"] += row["buyback"]["atoms"]
        entries.extend({"kind": kind, **entry} for kind, entry in row.items())
    archive_transactions = set(load(ROOT / "config/cohort.json")["transactions"])
    archive_awards = [row["award"]["signature"] for row in cycles if row["award"]["signature"] in archive_transactions]
    status = state["status"]
    panels = {
        "overview": {"cohort_size": 1, "cycles": len(cycles), "paid_atoms": paid, "recovered_atoms": refund,
                     "direct_cycles": sum(row["payment"]["funding"] == "direct" for row in cycles),
                     "matched_24h": len(window) if window_available else None,
                     "matched_24h_reason": None if window_available else "coverage_pending",
                     "market_total_24h": None, "market_total_reason": "outside_monitored_scope"},
        "daily_market_metrics": [{"date": date, "cycles": cnt} for date, cnt in sorted(daily.items())],
        "machine_metrics": [{"price_atoms": n, **c} for n, c in sorted(groups.items())],
        "latest_events": sorted(entries, key=lambda e: (e["timestamp"], e["slot"]), reverse=True)[:8],
        "species_market_metrics": {"registry": species, "asset_counts": None, "insured_values": None,
                                   "sale_prices": None, "coverage": None, "reason": "identity_and_vendor_join_restricted"},
        "card_lifecycle_metrics": {"mint": state["mint"], "cycles": cycles, "paid_atoms": paid, "recovered_atoms": refund,
                                   "coverage": "partial", "entity": "single_core_nft", "archive_awards": archive_awards},
        "data_status": {"health": state["status"], "recent_valid_data_time": utc(latest), "recent_collection_time": last,
                        "last_attempt": state["last_attempt"], "observed_from": utc(oldest),
                        "poll_coverage_from": utc(state["poll_started"]) if state["poll_started"] else None,
                        "recent_publish_success_time": None, "scope": "one_mint", "requests": state["requests"],
                        "freshness": {"archive": "sample_only", "checked": "checked", "retained": "stale"}[status],
                        "reason": "source_check_failed" if status == "retained" else None,
                        "source_status": status, "tested_refresh_intervals_minutes": [5, 15, 30]},
    }
    for name, content in panels.items():
        reference = name == "species_market_metrics"
        atomic(destination / (name + ".json"), {
            "schema_version": "0.2.0", "producer_version": "0.3.0", "generated_at": generated,
            "observation_start": None if reference else utc(oldest),
            "observation_end": None if reference else utc(latest),
            "data_watermark": None if reference else utc(latest), "sample_size": len(species) if reference else len(cycles),
            "source": ["PokéAPI CSV / BSD-3-Clause"] if reference else [SOURCE],
            "completeness": "reference_only" if reference else "bounded_cohort",
            "availability": {"state": "reference_only" if reference else "observed", "reason": None},
            "calculation_method": CONTRACTS[name], "data": content,
        })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--verified-fixtures", type=Path)
    parser.add_argument("--simulate-failure", action="store_true")
    args = parser.parse_args()
    config = load(ROOT / "config/cohort.json")
    rpc = Rpc()
    had_state = args.state.exists()
    state = validate(load(args.state), config) if had_state else bootstrap(
        rpc, config, load(args.verified_fixtures) if args.verified_fixtures else None)
    if not args.verified_fixtures:
        try:
            if args.simulate_failure:
                raise SourceUnavailable("deliberate_recovery_test")
            state = update(rpc, state, int(datetime.now(timezone.utc).timestamp()))
        except SourceUnavailable as exc:
            print(f"Source check failed ({exc}); retaining the last verified data.")
            state = {**state, "last_attempt": utc(), "status": "retained", "requests": min(100, rpc.requests)}
    validate(state, config)
    export(state, args.out, load(ROOT / "config/species.json"))
    atomic(args.state, state)
    print(f"Cohort cycles={len(state['cycles'])} status={state['status']} requests={state['requests']} restored={had_state}")


if __name__ == "__main__":
    main()
