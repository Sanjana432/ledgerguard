# LedgerGuard

LedgerGuard is a local demo for a common shop-closing problem. Did every payment in the local ledger appear in the processor statement at the same amount? If a capture request timed out, can the shop retry it without double-recording the payment?

## Run the demo

Use Python 3.11 or newer. No extra packages or accounts are needed. From this repository, run:

```bash
python -m ledgerguard serve
```

Open [the local dashboard](http://127.0.0.1:8151/). The synthetic statement starts with four confirmed matches and four payments to review. Select a payment reference to inspect the statement line IDs and amounts. Record the prefilled capture for **PAY-2408** to resolve the payment missing from the ledger. Submit it again and the original journal entry is returned. Change the amount and reuse the same key to see a conflict. The two accounting legs are visible after a successful request.

The dashboard only calls a loopback server. It opens a temporary SQLite database and seeds fictional payments on startup. It never contacts a real processor or charges a card. Close the server to discard the demo session.

## Try the persistent CLI

```bash
python -m ledgerguard demo
python -m ledgerguard sample-csv > statement.csv
python -m ledgerguard capture --db shop.sqlite3 --ref PAY-2408 --key shop-retry-2408 --amount-minor 24900
python -m ledgerguard capture --db shop.sqlite3 --ref PAY-2408 --key shop-retry-2408 --amount-minor 24900
python -m ledgerguard balance --db shop.sqlite3
python -m ledgerguard reconcile --db shop.sqlite3 statement.csv
python -m unittest discover -s tests -v
```

All stored amounts are whole paise. The CLI reports a JSON object. The journal persists at the provided path. The sample statement can be used to test the file import in the dashboard as well. Use this header with one line per processor payment settlement:

```csv
settlement_id,payment_ref,amount_minor
SET-3817,PAY-2408,24900
```

Here, `settlement_id` identifies the individual statement line and `payment_ref` is the stable reference shared with the merchant ledger. This one-currency model expects at most one statement line per payment reference. It retains duplicates for review and includes them in the raw statement gross. The model omits grouped payouts, fees, refunds, taxes, and partial captures.

## Engineering choices

- **Atomic capture.** A SQLite write transaction takes the writer slot before reading the retry key. The operation then returns the existing result, rejects a changed request, or inserts exactly one new journal row. Unique key and payment-reference constraints guard against concurrent duplicates. A separate reference constraint also blocks duplicate recording under a fresh retry key.
- **Balanced journal.** Each immutable record stores the amount and both account names. The `postings` view projects two accounting legs by construction. A capture debits processor clearing and credits sales revenue by the same integer amount. The CLI checks debit, credit, and posting count from that view.
- **Deterministic matching.** Group statement lines by payment reference. An exact amount match requires exactly one row and a unique settlement line ID. Duplicate lines, amount mismatches, or a reference missing on either side remain separate review states.
- **Interview discussion.** A SQLite transaction can make local effects atomic. For an external processor call, use the processor's idempotency key and treat a timeout as an unknown outcome until you query or reconcile it. Test that strategy with injected timeouts and process restarts using a synthetic external adapter.

[SQLite transaction behavior](https://www.sqlite.org/lang_transaction.html)

[Engineering walkthrough](ENGINEERING.md) covers a reproducible comparison, the expected evidence, and the model boundary.
