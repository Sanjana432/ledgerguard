"""A durable capture journal with an immutable double-entry projection."""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3


MAX_AMOUNT = 1_000_000_000  # Paise.
MAX_CAPTURES = 1000
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS capture_journal (
    id INTEGER PRIMARY KEY,
    payment_ref TEXT NOT NULL UNIQUE,
    idempotency_key TEXT NOT NULL UNIQUE,
    amount_minor INTEGER NOT NULL CHECK (typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 1000000000),
    debit_account TEXT NOT NULL DEFAULT 'Processor clearing' CHECK (debit_account = 'Processor clearing'),
    credit_account TEXT NOT NULL DEFAULT 'Sales revenue' CHECK (credit_account = 'Sales revenue'),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE VIEW IF NOT EXISTS postings AS
    SELECT id AS capture_id, debit_account AS account, amount_minor AS debit_minor, 0 AS credit_minor
    FROM capture_journal
    UNION ALL
    SELECT id AS capture_id, credit_account AS account, 0 AS debit_minor, amount_minor AS credit_minor
    FROM capture_journal;
CREATE TRIGGER IF NOT EXISTS journal_no_update
    BEFORE UPDATE ON capture_journal
    BEGIN SELECT RAISE(ABORT, 'Capture journal is immutable'); END;
CREATE TRIGGER IF NOT EXISTS journal_no_delete
    BEFORE DELETE ON capture_journal
    BEGIN SELECT RAISE(ABORT, 'Capture journal is immutable'); END;
"""


@dataclass(frozen=True)
class Capture:
    payment_ref: str
    idempotency_key: str
    amount_minor: int

    def __post_init__(self):
        parse_ref(self.payment_ref, "Payment reference")
        parse_ref(self.idempotency_key, "Retry key")
        parse_amount(self.amount_minor)

    @classmethod
    def parse(cls, payload):
        if not isinstance(payload, dict) or set(payload) != {"payment_ref", "idempotency_key", "amount_minor"}:
            raise ValueError("Supply a payment reference, retry key and amount in paise.")
        return cls(**payload)


class CaptureConflict(ValueError):
    """The key or payment reference already represents another command."""


def parse_ref(value, label):
    if not isinstance(value, str) or not REFERENCE.fullmatch(value):
        raise ValueError(f"{label} must use 1–64 letters, numbers, dots, dashes or underscores.")
    return value


def parse_amount(value):
    if type(value) is not int or not 1 <= value <= MAX_AMOUNT:
        raise ValueError("Amount must be a whole number from 1 to 1,000,000,000 paise.")
    return value


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        with closing(self._connect()) as db:
            db.executescript(SCHEMA)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def capture(self, request: Capture):
        """Serialize lookup and insert so only one concurrent writer can post."""
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                result = self._capture(db, request)
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return result

    @staticmethod
    def _capture(db, request):
        row = db.execute(
            "SELECT * FROM capture_journal WHERE idempotency_key = ?",
            (request.idempotency_key,),
        ).fetchone()
        if row is not None:
            if (row["payment_ref"], row["amount_minor"]) != (request.payment_ref, request.amount_minor):
                raise CaptureConflict("This retry key already belongs to a different payment or amount.")
            return {"status": "replayed", "capture": dict(row)}
        if db.execute("SELECT 1 FROM capture_journal WHERE payment_ref = ?", (request.payment_ref,)).fetchone():
            raise CaptureConflict("This payment reference was already recorded under another retry key.")
        count = db.execute("SELECT COUNT(*) FROM capture_journal").fetchone()[0]
        if count >= MAX_CAPTURES:
            raise ValueError("This local ledger holds up to 1,000 captures.")
        insert = db.execute(
            "INSERT INTO capture_journal (payment_ref, idempotency_key, amount_minor) VALUES (?, ?, ?)",
            (request.payment_ref, request.idempotency_key, request.amount_minor),
        )
        row = db.execute("SELECT * FROM capture_journal WHERE id = ?", (insert.lastrowid,)).fetchone()
        return {"status": "posted", "capture": dict(row)}

    def captures(self):
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute("SELECT * FROM capture_journal ORDER BY id")]

    def balance(self):
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT COUNT(*) AS postings,
                       COALESCE(SUM(debit_minor), 0) AS debit_minor,
                       COALESCE(SUM(credit_minor), 0) AS credit_minor
                FROM postings
            """).fetchone()
        return dict(row)
