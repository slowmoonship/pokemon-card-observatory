"""Synthetic fixtures for the private card analysis. No provider calls."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from binance_analysis import experiment
from bw_cards import CHECKOUT, TRANSFER, USDT, WEI, book, check_snapshot, face, payment_index, record_history, title_species


class PrivateCardTests(unittest.TestCase):
    def test_aliases_require_exact_title_and_registry(self):
        registry = {25: ["Pikachu"]}
        self.assertEqual(title_species("#190 Pikachu in Batik Shirt", registry), {25})
        for title in (None, "#190 Pikachu in", "#190 Pikachu in Batik Shirt Trainer"):
            self.assertFalse(title_species(title, registry))
        with self.assertRaises(ValueError):
            title_species("#190 Pikachu in Batik Shirt", {25: ["other"]})

    def test_book_uses_slot_denominator_and_observed_batch_price(self):
        values = [10000, 12800, 15600]
        costs = [128*WEI] * 3
        exp = experiment(values, 0, 3, 42, trials=100, threshold=12800)
        result = book(values, costs, {3: exp})
        self.assertEqual(result["probabilities"], {1: 2/3, 3: 1})
        self.assertEqual(result["ratio"], 1)
        for bad in (costs[:-1], [1]*3):
            with self.assertRaises(ValueError):
                book(values, bad, {3: exp})

    def test_payment_requires_exact_transfer_and_no_duplicate_proof(self):
        data = [int(USDT, 16), 96, 256 * WEI, 2, 800, 801]
        checkout = dict(topics=[CHECKOUT, "buyer", "pack", "0x0"], address="0x01", transactionHash="x",
                        data="0x" + "".join(f"{v:064x}" for v in data))
        debit = dict(topics=[TRANSFER, "buyer", "0x01"], address=USDT, transactionHash="x", data=hex(256*WEI))
        block = dict(header={"hash": "b", "timestamp": 1}, transactions=[{"hash": "x", "status": 1}],
                     logs=[checkout, debit])
        self.assertEqual(payment_index([block], "pack", "0x01")[801], ("b", "x", 1, 128*WEI))
        with self.assertRaises(ValueError):
            payment_index([block, block], "pack", "0x01")
        debit["data"] = hex(128*WEI)
        with self.assertRaises(ValueError):
            payment_index([block], "pack", "0x01")

    def test_image_scope_and_identity(self):
        fields = dict(language="en", name="card", year=2000, series="S", number="2/100")
        card = dict(fields, printing="id", grade="grade")
        row = dict(fields, id="id", type="catalogue face", apiStatus=200, decoded=True,
                   historicalGrades=["grade"], catalogueChecks=dict(name=True, language=True, number=True, set=True),
                   api="https://api.tcgdex.net/v2/en/cards/series-002",
                   originalImage="https://assets.tcgdex.net/en/series/series/002/high.webp")
        self.assertEqual(face(card, row), row["originalImage"])
        for change in (dict(type="slab"), dict(series="other"), dict(language="ja"), dict(number="2/101"),
                       dict(historicalGrades=[]), dict(catalogueChecks={}), dict(api="wrong"),
                       dict(originalImage=row["originalImage"].replace(".net", ".net.invalid"))):
            self.assertIsNone(face(card, dict(row, **change)))

    def test_two_holder_snapshots_need_full_token_coverage(self):
        tokens = {"1", "2"}
        snap = dict(number="0xa", hash="0x" + "a"*64, owners={"1":"0xa", "2":"0xb"})
        self.assertEqual(check_snapshot(snap, tokens, 9), (10, tokens))
        for change in (dict(number="0x9"), dict(owners={"1":"0xa"}), dict(hash="")):
            with self.assertRaises(ValueError):
                check_snapshot(dict(snap, **change), tokens, 9)

    def test_history_keeps_physical_variants_and_grades_separate(self):
        point = dict(kind="comparable_sale", printing_id="id", language="ja", issuer="PSA",
                     grade=10, effective="2026-01-01", currency="USD", variant="first")
        samples = [point, dict(point, language="en"), dict(point, grade=9),
                   dict(point, variant="other"), dict(point, variant=None), dict(point, effective=None)]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "history.sqlite"
            record_history(path, samples)
            self.assertEqual(record_history(path, samples), {"comparable_sale": 6})
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT count(distinct series),count(series) FROM history").fetchone(),
                                 (4, 4))
