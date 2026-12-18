"""Unit tests for the isolated on-chain wallet holdings snapshot module."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/multi_pack"))
import wallet_holdings as wh
import update_core

CFG_PATH = ROOT / "config/gate-data.json"
CFG = json.loads(CFG_PATH.read_text())
PIDS = [p["pack_id"].lower() for p in CFG["core_packs"]]
BINANCE = wh.BINANCE_CHANNEL
OTHER_CHANNEL = "0x" + "9" * 64
INVENTORY = "0x" + "1" * 40
CONFIG_EXCLUDED = "0x" + "2" * 40
CONTRACT_HOLDER = "0x" + "3" * 40
ACTIVE_HOLDER = "0x" + "4" * 40
NEW_HOLDER = "0x" + "6" * 40
NEW_TOKEN_HOLDER = "0x" + "7" * 40
BURN = wh.BURN_ADDRESSES[0]


def W(n):
    return f"{int(n) & ((1 << 256) - 1):064x}"


def topic_addr(addr):
    return "0x" + "0" * 24 + addr[2:]


def token_topic(token):
    return "0x" + W(int(token))


def encode_aggregate_results(results):
    n = len(results)
    items = []
    for owner in results:
        if owner is None:
            items.append(bytes.fromhex(W(0) + W(64) + W(0)))
        else:
            items.append(bytes.fromhex(W(1) + W(64) + W(32) + W(int(owner, 16))))
    offsets = []
    cursor = 32 * n
    for item in items:
        offsets.append(cursor)
        cursor += len(item)
    raw = bytes.fromhex(W(32) + W(n) + "".join(W(o) for o in offsets)) + b"".join(items)
    return "0x" + raw.hex()


class FakeChain:
    def __init__(self, height=100, block_hash="0x" + "a" * 64, owners=None, codes=None, logs=None):
        self.height = height
        self.hashes = {height: block_hash}
        self.default_hash = block_hash
        self.inventory = INVENTORY
        self.owners = owners or {}
        self.codes = codes or {}
        self.logs = logs or []
        self.requests = 0
        self.pages = []

    def call(self, method, params, attempts=5, timeout=None):
        self.requests += 1
        if method == "eth_getBlockByNumber":
            tag = params[0]
            h = self.height if tag == "finalized" else int(tag, 16)
            return {"number": hex(h), "hash": self.hashes.get(h, self.default_hash)}
        if method == "eth_call":
            to = params[0]["to"].lower()
            data = params[0]["data"]
            if to == wh.PROXY and data.lower() == wh.INVENTORY_SELECTOR:
                return "0x" + "0" * 24 + self.inventory[2:]
            if to == wh.MULTI:
                body = data[10:]
                n = int(body[64:128], 16)
                self.pages.append(n)
                start = 128 + 64 * n
                tokens = []
                for i in range(n):
                    tokens.append(int(body[start + i * 384 + 264:start + i * 384 + 328], 16))
                return encode_aggregate_results([self.owners.get(str(t)) for t in tokens])
            raise AssertionError(f"unexpected eth_call {to} {data[:20]}")
        if method == "eth_getCode":
            address = params[0].lower()
            return self.codes.get(address, "0x")
        if method == "eth_getLogs":
            return self.logs
        raise AssertionError(f"unexpected method {method}")

    def get_logs(self, from_block, to_block, address, topics):
        self.requests += 1
        return [log for log in self.logs if int(log["blockNumber"], 16) >= from_block
                and int(log["blockNumber"], 16) <= to_block]


def make_fixture(base, extra_token=False):
    obs_path = base / "observatory.sqlite"
    ch_path = base / "checkout.sqlite"
    holdings = base / "holdings"
    obs = sqlite3.connect(obs_path)
    obs.execute("CREATE TABLE sets(pack_id TEXT,set_id INTEGER,collected_at TEXT,genesis_block INTEGER)")
    obs.execute("""CREATE TABLE slots(pack_id TEXT,set_id INTEGER,slot_index INTEGER,token_id TEXT,
        value_minor INTEGER,checkout_id INTEGER,card_name TEXT,name TEXT,issuer TEXT,grade REAL,
        grade_label TEXT,series_name TEXT,card_number TEXT)""")
    obs.execute("INSERT INTO sets VALUES (?,?,?,?)", (PIDS[0], 1, "2026-12-17T00:00:00+00:00", 100))
    count = 7 if extra_token else 6
    for token in range(1, count + 1):
        obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (PIDS[0], 1, token - 1, str(token), 1000 * token, token, f"Card {token}",
                     f"PSA 10 GEM MT Card {token}", "PSA", 10.0, "GEM MT", "Series", f"#{token}"))
    obs.commit()
    obs.close()
    ch = sqlite3.connect(ch_path)
    ch.execute("CREATE TABLE checkout_raw(pack_id TEXT, channel TEXT, buyer TEXT, count INTEGER, cost_wei TEXT, ids_json TEXT)")
    ch.execute("INSERT INTO checkout_raw VALUES (?,?,?,?,?,?)",
               (PIDS[0], BINANCE, ACTIVE_HOLDER, 1, str(10 ** 18), "[1]"))
    ch.execute("INSERT INTO checkout_raw VALUES (?,?,?,?,?,?)",
               (PIDS[0], BINANCE, CONTRACT_HOLDER, 1, str(10 ** 18), "[2]"))
    ch.commit()
    ch.close()
    holdings.mkdir()
    (holdings / "excluded_contracts.json").write_text(json.dumps([CONFIG_EXCLUDED]))
    return obs_path, ch_path, holdings


class WalletHoldingsTest(unittest.TestCase):
    def test_owner_batch_encoding_and_burned_failure_decode(self):
        data = wh.owner_of_batch_data([1, 2])
        self.assertTrue(data.startswith("0x82ad56cb"))
        self.assertEqual(len(data) % 2, 0)
        raw = encode_aggregate_results(["0x" + "a" * 40, None])
        self.assertEqual(wh.decode_owner_results(raw, 2), ["0x" + "a" * 40, None])
        with self.assertRaises(ValueError):
            wh.decode_owner_results(raw, 3)
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            obs_path, ch_path, holdings = make_fixture(base)
            owners = {str(i): ACTIVE_HOLDER for i in range(1, 7)}
            client = FakeChain(owners=owners)
            with self.assertRaises(ValueError):
                wh.query_owners(client, list(range(1, 7)), hex(100), page_size=101)
            pages = wh.query_owners(client, [1, 2, 3], hex(100))
            self.assertEqual(len(pages), 3)
            self.assertLessEqual(max(client.pages), 100)

    def test_full_snapshot_locks_block_filters_inventory_zero_burn_and_checks_code(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            obs_path, ch_path, holdings = make_fixture(base)
            owners = {"1": INVENTORY, "2": BURN, "3": CONFIG_EXCLUDED,
                      "4": CONTRACT_HOLDER, "5": ACTIVE_HOLDER, "6": ACTIVE_HOLDER}
            client = FakeChain(owners=owners, codes={CONTRACT_HOLDER: "0x608060"})
            tokens = [str(i) for i in range(1, 7)]
            summary = wh.run_full(client, tokens, obs_path, ch_path, CFG_PATH, holdings,
                                  [CONFIG_EXCLUDED])
            self.assertEqual(summary["mode"], "full")
            self.assertEqual(summary["block_number"], 100)
            self.assertEqual(summary["total_independent_tokens"], 6)
            self.assertEqual(summary["inventory_tokens"], 1)
            self.assertEqual(summary["zero_burn_tokens"], 1)
            self.assertEqual(summary["active_tokens"], 3)
            self.assertEqual(summary["active_non_system_holders"], 2)
            self.assertEqual(summary["binance_buyer_intersection"], 2)
            self.assertGreater(client.requests, 0)
            snapshot, checkpoint, _ = wh.load_verified_snapshot(holdings)
            self.assertEqual(snapshot["block"]["number"], 100)
            self.assertEqual(snapshot["latest_inventory_contract"], INVENTORY)
            self.assertEqual(snapshot["owners"]["1"], INVENTORY)
            self.assertEqual(snapshot["contract_checks"][CONTRACT_HOLDER]["code_size"], 3)
            self.assertTrue(snapshot["contract_checks"][CONTRACT_HOLDER]["is_contract"])
            self.assertFalse(snapshot["contract_checks"][ACTIVE_HOLDER]["is_contract"])
            self.assertEqual(checkpoint["last_full_reconcile_at"], snapshot["generated_at"])
            # Corrupt snapshot bytes must be rejected by the verifier (fail-closed).
            snapshot_path = holdings / "snapshot.json"
            before = snapshot_path.read_bytes()
            snapshot_path.write_bytes(before + b" ")
            with self.assertRaises(ValueError):
                wh.load_verified_snapshot(holdings)
            snapshot_path.write_bytes(before)
            self.assertTrue(wh.load_verified_snapshot(holdings)[0]["block"]["number"] == 100)

    def test_incremental_refreshes_changed_and_new_tokens_and_keeps_full_reconcile_time(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            obs_path, ch_path, holdings = make_fixture(base, extra_token=True)
            tokens = [str(i) for i in range(1, 7)]
            owners = {"1": INVENTORY, "2": BURN, "3": CONFIG_EXCLUDED,
                      "4": CONTRACT_HOLDER, "5": ACTIVE_HOLDER, "6": ACTIVE_HOLDER}
            client = FakeChain(owners=dict(owners))
            full = wh.run_full(client, tokens, obs_path, ch_path, CFG_PATH, holdings, [CONFIG_EXCLUDED])
            checkpoint_before = json.loads((holdings / "checkpoint.json").read_text())
            # New block: token 5 moves to NEW_HOLDER, token 4 moves to inventory, new token 7 appears.
            client.height = 105
            client.hashes[105] = "0x" + "b" * 64
            client.owners.update({"4": INVENTORY, "5": NEW_HOLDER, "7": NEW_TOKEN_HOLDER})
            client.logs = [
                {"address": wh.NFT, "removed": False, "blockNumber": hex(103),
                 "topics": [wh.TRANSFER, topic_addr(ACTIVE_HOLDER), topic_addr(NEW_HOLDER), token_topic(5)]},
                {"address": wh.NFT, "removed": False, "blockNumber": hex(104),
                 "topics": [wh.TRANSFER, topic_addr(CONTRACT_HOLDER), topic_addr(INVENTORY), token_topic(4)]},
                {"address": wh.NFT, "removed": False, "blockNumber": hex(104),
                 "topics": [wh.TRANSFER, topic_addr(ACTIVE_HOLDER), topic_addr("0x" + "8" * 40), token_topic(999)]},
            ]
            tokens2 = tokens + ["7"]
            summary = wh.run_incremental(client, tokens2, obs_path, ch_path, CFG_PATH, holdings,
                                         [CONFIG_EXCLUDED])
            self.assertEqual(summary["mode"], "incremental")
            self.assertEqual(summary["block_number"], 105)
            self.assertEqual(summary["previous_block_number"], 100)
            self.assertEqual(summary["changed_tokens"], 2)
            self.assertEqual(summary["new_tokens"], 1)
            self.assertEqual(summary["refreshed_tokens"], 3)
            snapshot, checkpoint, _ = wh.load_verified_snapshot(holdings)
            self.assertEqual(snapshot["owners"]["5"], NEW_HOLDER)
            self.assertEqual(snapshot["owners"]["4"], INVENTORY)
            self.assertEqual(snapshot["owners"]["7"], NEW_TOKEN_HOLDER)
            self.assertEqual(snapshot["owners"]["6"], ACTIVE_HOLDER)
            self.assertEqual(checkpoint["last_full_reconcile_at"], checkpoint_before["last_full_reconcile_at"])
            self.assertEqual(checkpoint["block_number"], 105)
            self.assertEqual(full["block_number"], 100)

    def test_incremental_falls_back_to_full_on_reorg_expiry_missing_and_errors_on_corruption(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            obs_path, ch_path, holdings = make_fixture(base)
            tokens = [str(i) for i in range(1, 7)]
            owners = {"1": INVENTORY, "2": BURN, "3": CONFIG_EXCLUDED,
                      "4": CONTRACT_HOLDER, "5": ACTIVE_HOLDER, "6": ACTIVE_HOLDER}
            client = FakeChain(owners=dict(owners))
            wh.run_full(client, tokens, obs_path, ch_path, CFG_PATH, holdings, [CONFIG_EXCLUDED])
            # 1) Reorg: checkpoint block hash no longer matches chain.
            client.height = 110
            client.hashes[110] = "0x" + "c" * 64
            client.hashes[100] = "0x" + "d" * 64
            summary = wh.run_incremental(client, tokens, obs_path, ch_path, CFG_PATH, holdings,
                                         [CONFIG_EXCLUDED])
            self.assertEqual(summary["mode"], "full")
            self.assertEqual(summary["fallback_reason"], "reorg_hash_mismatch")
            self.assertEqual(summary["block_number"], 110)
            # 2) Missing checkpoint => full baseline.
            (holdings / "checkpoint.json").unlink()
            client.height = 111
            client.hashes[111] = "0x" + "e" * 64
            summary = wh.run_incremental(client, tokens, obs_path, ch_path, CFG_PATH, holdings,
                                         [CONFIG_EXCLUDED])
            self.assertEqual(summary["mode"], "full")
            self.assertEqual(summary["fallback_reason"], "missing_checkpoint")
            # 3) Full reconcile older than 7 days => full baseline.
            cp_path = holdings / "checkpoint.json"
            cp = json.loads(cp_path.read_text())
            cp["last_full_reconcile_at"] = "2026-01-01T00:00:00+00:00"
            cp_path.write_text(json.dumps(cp))
            client.height = 112
            client.hashes[112] = "0x" + "f" * 64
            summary = wh.run_incremental(client, tokens, obs_path, ch_path, CFG_PATH, holdings,
                                         [CONFIG_EXCLUDED])
            self.assertEqual(summary["mode"], "full")
            self.assertEqual(summary["fallback_reason"], "full_reconcile_expired")
            # 4) Corrupt snapshot raises and leaves the files untouched.
            snap_path = holdings / "snapshot.json"
            cp_before = cp_path.read_bytes()
            snap_path.write_text("{not json")
            before_text = snap_path.read_bytes()
            with self.assertRaises(ValueError):
                wh.run_incremental(client, tokens, obs_path, ch_path, CFG_PATH, holdings,
                                   [CONFIG_EXCLUDED])
            self.assertEqual(snap_path.read_bytes(), before_text)
            self.assertEqual(cp_path.read_bytes(), cp_before)

    def test_load_excluded_config_supports_annotated_objects_and_repo_policy(self):
        repo_excluded = wh.load_excluded_config(ROOT / "config/excluded_contracts.json")
        self.assertIn("0x432eb193e6e6c19e1324466082698f77275e7ba4", repo_excluded)
        for safe_wallet in (
            "0x0d02acb4904f8b9ddf87db892e848d9e09be0a10",
            "0x4a4c673e79e49cde873248380da923be9c5f506b",
            "0xc6fa9f00503d3eab1451663c327728775ad85bf1",
        ):
            self.assertNotIn(safe_wallet, repo_excluded)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "excluded_contracts.json"
            p.write_text(json.dumps({
                "excluded_contracts": [
                    {"address": "0x" + "Ab" * 20, "note": "custody proxy"},
                    "0x" + "5" * 40,
                ]
            }))
            self.assertEqual(wh.load_excluded_config(p), sorted(["0x" + "ab" * 20, "0x" + "5" * 40]))


class UpdateCoreWalletIntegrationTest(unittest.TestCase):
    def test_db_fingerprint_includes_holdings_and_promote_copies_core_wallets(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            evidence = base / "evidence"
            (evidence / "db").mkdir(parents=True)
            (evidence / "reports").mkdir()
            holdings = evidence / "wallet-holdings"
            holdings.mkdir()
            obs = sqlite3.connect(evidence / "db/observatory.sqlite")
            obs.execute("CREATE TABLE sets(pack_id TEXT)")
            obs.execute("CREATE TABLE slots(value_minor INTEGER)")
            obs.execute("CREATE TABLE active_sets(pack_id TEXT)")
            obs.execute("INSERT INTO sets VALUES ('x')")
            obs.execute("INSERT INTO slots VALUES (100)")
            obs.execute("INSERT INTO active_sets VALUES ('x')")
            obs.commit(); obs.close()
            ch = sqlite3.connect(evidence / "db/checkout.sqlite")
            ch.execute("CREATE TABLE checkout_raw(count INTEGER)")
            ch.execute("CREATE TABLE checkout(count INTEGER)")
            ch.execute("CREATE TABLE day_boundaries(day TEXT)")
            ch.execute("INSERT INTO checkout_raw VALUES (1)")
            ch.execute("INSERT INTO checkout VALUES (1)")
            ch.execute("INSERT INTO day_boundaries VALUES ('2026-12-17')")
            ch.commit(); ch.close()
            cfg = base / "gate-data.json"
            cfg.write_text(json.dumps({"core_packs": [{"key": "bronze", "official_snapshot": {}}]}))
            cp = {"block_number": 100, "block_hash": "0x" + "a" * 64,
                  "snapshot_sha256": "1" * 64, "last_full_reconcile_at": "2026-12-18T00:00:00+00:00"}
            (holdings / "checkpoint.json").write_text(json.dumps(cp))
            digest1, payload1 = update_core.db_fingerprint(evidence, cfg)
            self.assertEqual(payload1["wallet_holdings"]["block_number"], 100)
            cp["block_number"] = 101
            cp["snapshot_sha256"] = "2" * 64
            (holdings / "checkpoint.json").write_text(json.dumps(cp))
            digest2, payload2 = update_core.db_fingerprint(evidence, cfg)
            self.assertNotEqual(digest1, digest2)
            self.assertEqual(payload2["wallet_holdings"]["snapshot_sha256"], "2" * 64)
            stage = base / "stage"
            repo = base / "repo"
            for folder in ("config", "web/assets/cards", "web/assets/packs", "reports/multi-pack"):
                (stage / folder).mkdir(parents=True)
                (repo / folder).mkdir(parents=True, exist_ok=True)
            (stage / "config/gate-data.json").write_text("{}")
            (stage / "web/core-packs.json").write_text("{}")
            (stage / "web/core-species.json").write_text("{}")
            (stage / "web/core-global.json").write_text("{}")
            (stage / "web/core-wallets.json").write_text('{"ok":true}')
            (stage / "reports/multi-pack/r.json").write_text("{}")
            (stage / "web/assets/cards/a.jpg").write_bytes(b"x")
            (stage / "web/assets/packs/p.webp").write_bytes(b"y")
            update_core.promote_stage(repo, stage)
            self.assertEqual((repo / "web/core-wallets.json").read_text(), '{"ok":true}')
            self.assertTrue((repo / "web/core-packs.json").is_file())

    def test_update_core_runs_wallet_holdings_after_build_observatory(self):
        src = (ROOT / "scripts/multi_pack/update_core.py").read_text()
        idx_obs = src.index('step("build_observatory"')
        idx_wh = src.index('step("wallet_holdings"')
        idx_fp = src.index("= db_fingerprint(evidence,")
        self.assertLess(idx_obs, idx_wh, "wallet_holdings must run after build_observatory")
        self.assertLess(idx_wh, idx_fp, "wallet_holdings must run before db_fingerprint")

    def test_pnl_board_contract_wallet_with_zero_holdings_is_checked_and_flagged(self):
        import build_product_data as bpd
        pnl_contract = "0x" + "5" * 40
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = base / "repo"
            evidence = base / "evidence"
            (repo / "config").mkdir(parents=True)
            (repo / "web").mkdir(parents=True)
            (evidence / "db").mkdir(parents=True)
            holdings = evidence / "wallet-holdings"
            holdings.mkdir()
            (repo / "config/gate-data.json").write_text(CFG_PATH.read_text())
            obs_path = evidence / "db/observatory.sqlite"
            ch_path = evidence / "db/checkout.sqlite"
            obs = sqlite3.connect(obs_path)
            obs.execute("CREATE TABLE sets(pack_id TEXT,set_id INTEGER,collected_at TEXT,genesis_block INTEGER)")
            obs.execute("""CREATE TABLE slots(pack_id TEXT,set_id INTEGER,slot_index INTEGER,token_id TEXT,
                value_minor INTEGER,checkout_id INTEGER,card_name TEXT,name TEXT,issuer TEXT,grade REAL,
                grade_label TEXT,series_name TEXT,card_number TEXT)""")
            obs.execute("INSERT INTO sets VALUES (?,?,?,?)", (PIDS[0], 1, "2026-12-18T00:00:00+00:00", 100))
            for cid in range(1, 7):
                obs.execute("INSERT INTO slots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (PIDS[0], 1, cid - 1, str(cid), 5000, cid, f"Card {cid}",
                             f"PSA 10 GEM MT Card {cid}", "PSA", 10.0, "GEM MT", "Series", f"#{cid}"))
            obs.commit(); obs.close()
            ch = sqlite3.connect(ch_path)
            ch.execute("CREATE TABLE checkout_raw(pack_id TEXT, channel TEXT, buyer TEXT, count INTEGER, cost_wei TEXT, ids_json TEXT)")
            # pnl_contract has 5 archived draws with big paper profit, and holds ZERO tokens on-chain.
            ch.execute("INSERT INTO checkout_raw VALUES (?,?,?,?,?,?)",
                       (PIDS[0], OTHER_CHANNEL, pnl_contract, 5, str(50 * 10 ** 18), json.dumps([1, 2, 3, 4, 5])))
            ch.commit(); ch.close()
            # All 6 tokens held by ACTIVE_HOLDER or INVENTORY; pnl_contract holds 0 tokens.
            owners = {"1": INVENTORY, "2": INVENTORY, "3": INVENTORY, "4": INVENTORY, "5": INVENTORY, "6": ACTIVE_HOLDER}
            client = FakeChain(owners=owners, codes={pnl_contract: "0x608060405273"})
            wh.run_full(client, [str(i) for i in range(1, 7)], obs_path, ch_path, repo / "config/gate-data.json",
                        holdings, [CONFIG_EXCLUDED])
            snap, _, _ = wh.load_verified_snapshot(holdings)
            self.assertIn(pnl_contract, snap["contract_checks"])
            self.assertTrue(snap["contract_checks"][pnl_contract]["is_contract"])
            self.assertEqual(snap["contract_checks"][pnl_contract]["code_size"], 6)
            dates = {
                "chain_event_covered_through_block": 100,
                "chain_event_covered_through_day": "2026-12-18",
                "completed_sets_archived_at": "2026-12-18T00:00:00+00:00",
                "official_config_observed_on": "2026-12-18",
                "aggregate_generated_at": "2026-12-18T01:00:00+00:00",
                "valuation_date": "unknown",
                "data_observed_on": "2026-12-18",
            }
            wallets = bpd.build_wallets(repo, evidence, CFG, dates, holdings)
            top_profit = wallets["views"]["all"]["boards"]["profit"]["with_lucky"][0]
            self.assertEqual(top_profit["address"], pnl_contract)
            self.assertTrue(top_profit["is_contract"])
            self.assertIn("智能钱包 / 合约地址", " ".join(top_profit["reasons"]["zh"]["lines"]))
            self.assertIn("smart wallet / contract address", " ".join(top_profit["reasons"]["en"]["lines"]))


if __name__ == "__main__":
    unittest.main()
