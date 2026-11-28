"""Run the dashboard or manage a local ledger from the command line."""

import argparse
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .demo import SAMPLE_CSV, sample_statement, seed
from .ledger import Capture, Ledger
from .reconcile import MAX_CSV_BYTES, parse_statement, reconcile
from .server import serve


def read_statement(path):
    with path.open("rb") as source:
        raw = source.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise ValueError("Choose a UTF-8 CSV of at most 128 KiB.")
    return parse_statement(raw.decode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description="Simulate capture retries and reconcile settlement lines.")
    commands = parser.add_subparsers(dest="command", required=True)
    web = commands.add_parser("serve", help="Run the local dashboard.")
    web.add_argument("--port", type=int, default=8151)
    commands.add_parser("demo", help="Show a synthetic reconciliation as JSON.")
    commands.add_parser("sample-csv", help="Print the sample settlement CSV.")
    capture = commands.add_parser("capture", help="Record a capture in a local SQLite database.")
    capture.add_argument("--db", type=Path, required=True)
    capture.add_argument("--ref", required=True)
    capture.add_argument("--key", required=True)
    capture.add_argument("--amount-minor", type=int, required=True)
    compare = commands.add_parser("reconcile", help="Compare a local journal and a settlement CSV.")
    compare.add_argument("--db", type=Path, required=True)
    compare.add_argument("statement", type=Path)
    balance = commands.add_parser("balance", help="Check debit and credit totals.")
    balance.add_argument("--db", type=Path, required=True)
    options = parser.parse_args()

    try:
        if options.command == "serve":
            if not 1 <= options.port <= 65_535:
                raise ValueError("Port must be from 1 to 65535.")
            serve(options.port)
            return
        if options.command == "sample-csv":
            print(SAMPLE_CSV, end="")
            return
        if options.command == "demo":
            with TemporaryDirectory(prefix="ledgerguard-cli-") as folder:
                database = Ledger(Path(folder) / "demo.sqlite3")
                seed(database)
                report = reconcile(database.captures(), sample_statement())
        elif options.command == "capture":
            request = Capture(options.ref, options.key, options.amount_minor)
            report = Ledger(options.db).capture(request)
        else:
            if not options.db.is_file():
                raise ValueError("Choose an existing SQLite ledger.")
            database = Ledger(options.db)
            report = database.balance() if options.command == "balance" else reconcile(
                database.captures(), read_statement(options.statement)
            )
        print(json.dumps(report, indent=2))
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
