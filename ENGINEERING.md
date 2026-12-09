# Engineering walkthrough

## Reproduce the comparison

Use the [README setup](README.md) to start the bundled demo and run the checks.

Replay a duplicate capture and reconcile the resulting ledger against the processor statement. Open a statement row that disagrees with internal records.

## Verify the result

The replay must preserve the balanced accounting entry and expose the mismatch with source references. Retrying the same capture must not book it twice.

## Explain the tradeoff

A payment lifecycle and a statement are separate sources of truth. Reconciliation needs an explicit matching policy for late, split, and missing records.
