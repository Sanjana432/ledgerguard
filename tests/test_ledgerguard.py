"""Check transaction invariants, retry races, and reconciliation exceptions."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from ledgerguard.demo import sample_statement, seed
from ledgerguard.ledger import Capture, CaptureConflict, Ledger
from ledgerguard.reconcile import Settlement, parse_statement, reconcile


class JournalTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / "test.sqlite3"
        self.ledger = Ledger(self.path)

    def test_retry_returns_original_entry_even_after_reopen(self):
        request = Capture("PAY-01", "retry-a", 29900)
        first = self.ledger.capture(request)
        second = Ledger(self.path).capture(request)
        self.assertEqual((first["status"], second["status"]), ("posted", "replayed"))
        self.assertEqual(first["capture"], second["capture"])
        self.assertEqual(self.ledger.balance(), {"postings": 2, "debit_minor": 29900, "credit_minor": 29900})

    def test_conflicting_key_and_reference_do_not_post(self):
        request = Capture("PAY-01", "retry-a", 29900)
        self.ledger.capture(request)
        for conflicting in (
            Capture("PAY-01", "retry-a", 30900),
            Capture("PAY-02", "retry-a", 29900),
            Capture("PAY-01", "retry-b", 29900),
        ):
            with self.subTest(conflicting=conflicting), self.assertRaises(CaptureConflict):
                self.ledger.capture(conflicting)
        self.assertEqual(len(self.ledger.captures()), 1)
        self.assertEqual(self.ledger.balance()["postings"], 2)

    def test_concurrent_retries_have_one_writer_and_one_pair(self):
        workers = 8
        start = Barrier(workers, timeout=8)
        request = Capture("PAY-01", "retry-a", 503)

        def retry(_):
            start.wait()
            return self.ledger.capture(request)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(retry, range(workers)))
        self.assertEqual(sum(result["status"] == "posted" for result in results), 1)
        self.assertEqual({result["capture"]["id"] for result in results}, {1})
        self.assertEqual(self.ledger.balance(), {"postings": 2, "debit_minor": 503, "credit_minor": 503})

    def test_posting_projection_and_append_only_journal(self):
        self.ledger.capture(Capture("PAY-01", "retry-a", 1000))
        self.ledger.capture(Capture("PAY-02", "retry-b", 2020))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute(
                "SELECT capture_id, COUNT(*), SUM(debit_minor), SUM(credit_minor) FROM postings GROUP BY capture_id"
            ).fetchall(), [(1, 2, 1000, 1000), (2, 2, 2020, 2020)])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE capture_journal SET amount_minor = 1 WHERE id = 1")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM capture_journal WHERE id = 1")

    def test_simulated_capture_resolves_missing_ledger_without_double_post(self):
        seed(self.ledger)
        before = reconcile(self.ledger.captures(), sample_statement())
        self.assertEqual(before["counts"], {
            "duplicate_statement": 1, "amount_mismatch": 1,
            "missing_statement": 1, "missing_ledger": 1, "matched": 4,
        })
        self.assertEqual(before["totals"]["ledger_minor"], 497300)
        self.assertEqual(before["totals"]["statement_gross_minor"], 541200)
        self.assertEqual(before["totals"]["matched_minor"], 341600)
        request = Capture("PAY-2408", "shop-retry-2408", 24900)
        self.ledger.capture(request)
        self.ledger.capture(request)
        after = reconcile(self.ledger.captures(), sample_statement())
        self.assertEqual(after["counts"]["matched"], 5)
        self.assertEqual(after["totals"]["review"], 3)
        self.assertEqual(self.ledger.balance()["postings"], 16)


class StatementTests(unittest.TestCase):
    def test_duplicate_settlement_id_across_two_payments_matches_neither(self):
        captures = [{"payment_ref": ref, "amount_minor": 700} for ref in ("A", "B")]
        report = reconcile(captures, [Settlement("SET-1", "A", 700), Settlement("SET-1", "B", 700)])
        self.assertEqual(report["counts"]["duplicate_statement"], 2)
        self.assertEqual(report["totals"]["matched_minor"], 0)
        self.assertEqual(report["totals"]["statement_gross_minor"], 1400)
        self.assertTrue(all(row["duplicate_ids"] == ["SET-1"] for row in report["rows"]))

    def test_identical_duplicate_rows_are_kept_in_gross_total(self):
        statement = parse_statement(
            "settlement_id,payment_ref,amount_minor\nSET-1,A,250\nSET-1,A,250\n"
        )
        report = reconcile([{"payment_ref": "A", "amount_minor": 250}], statement)
        self.assertEqual(report["counts"]["duplicate_statement"], 1)
        self.assertEqual(report["rows"][0]["statement_minor"], 500)
        self.assertEqual(report["totals"]["statement_lines"], 2)

    def test_rejects_ambiguous_statement_inputs(self):
        invalid = (
            "settlement_id,payment_ref,rupees\nSET-1,PAY-2,350\n",
            "settlement_id,payment_ref,amount_minor\nSET-1,PAY-2,35.00\n",
            "settlement_id,payment_ref,amount_minor\nSET-1,PAY-2,0\n",
            "settlement_id,payment_ref,amount_minor\nSET-1,,100\n",
            "settlement_id,payment_ref,amount_minor\nSET-1,PAY-2,100,extra\n",
        )
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_statement(raw)

    def test_rejects_noninteger_capture_amounts(self):
        for amount in (True, 6.5, "599", 0, 1_000_000_001):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                Capture("PAY-01", "retry-1", amount)


if __name__ == "__main__":
    unittest.main()
