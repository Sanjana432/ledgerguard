"""Match a payment ledger to settlement lines without hiding duplicates."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from io import StringIO
import csv
import re

from .ledger import parse_amount, parse_ref


MAX_CSV_BYTES = 128 * 1024
MAX_STATEMENTS = 1000
STATUS = ("duplicate_statement", "amount_mismatch", "missing_statement", "missing_ledger", "matched")


@dataclass(frozen=True)
class Settlement:
    settlement_id: str
    payment_ref: str
    amount_minor: int


def parse_statement(raw):
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_CSV_BYTES:
        raise ValueError("Choose a UTF-8 CSV of at most 128 KiB.")
    reader = csv.DictReader(StringIO(raw.removeprefix("\ufeff"), newline=""), strict=True)
    statements = []
    try:
        if reader.fieldnames != ["settlement_id", "payment_ref", "amount_minor"]:
            raise ValueError("Use the header settlement_id,payment_ref,amount_minor.")
        for row in reader:
            if len(statements) >= MAX_STATEMENTS:
                raise ValueError("The statement can hold up to 1,000 lines.")
            try:
                amount = row["amount_minor"]
                if None in row or not isinstance(amount, str) or not re.fullmatch("[0-9]{1,10}", amount):
                    raise ValueError("Amount must be a positive whole number of paise.")
                statements.append(Settlement(
                    parse_ref(row["settlement_id"], "Settlement ID"),
                    parse_ref(row["payment_ref"], "Payment reference"),
                    parse_amount(int(amount)),
                ))
            except ValueError as exc:
                raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV near line {reader.line_num}.") from exc
    return statements


def reconcile(captures, statement):
    by_ref = {capture["payment_ref"]: capture for capture in captures}
    lines_by_ref = defaultdict(list)
    line_ids = Counter(line.settlement_id for line in statement)
    for line in statement:
        lines_by_ref[line.payment_ref].append(line)

    rows = []
    for reference in sorted(by_ref.keys() | lines_by_ref.keys()):
        capture = by_ref.get(reference)
        lines = lines_by_ref[reference]
        ledger_minor = capture["amount_minor"] if capture is not None else None
        statement_minor = sum(line.amount_minor for line in lines) if lines else None
        duplicated_ids = sorted({line.settlement_id for line in lines if line_ids[line.settlement_id] > 1})
        if duplicated_ids or len(lines) > 1:
            status = "duplicate_statement"
        elif capture is None:
            status = "missing_ledger"
        elif not lines:
            status = "missing_statement"
        elif ledger_minor != statement_minor:
            status = "amount_mismatch"
        else:
            status = "matched"
        rows.append({
            "payment_ref": reference,
            "status": status,
            "ledger_minor": ledger_minor,
            "statement_minor": statement_minor,
            "statement_lines": [{"id": line.settlement_id, "amount_minor": line.amount_minor} for line in lines],
            "duplicate_ids": duplicated_ids,
        })

    counts = Counter(row["status"] for row in rows)
    rows.sort(key=lambda row: STATUS.index(row["status"]))
    matched = sum(row["ledger_minor"] for row in rows if row["status"] == "matched")
    ledger_gross = sum(capture["amount_minor"] for capture in captures)
    statement_gross = sum(line.amount_minor for line in statement)
    return {
        "rows": rows,
        "counts": {status: counts[status] for status in STATUS},
        "totals": {
            "captures": len(captures),
            "statement_lines": len(statement),
            "review": len(rows) - counts["matched"],
            "ledger_minor": ledger_gross,
            "statement_gross_minor": statement_gross,
            "matched_minor": matched,
            "unresolved_ledger_minor": ledger_gross - matched,
            "unresolved_statement_gross_minor": statement_gross - matched,
        },
    }
