"""Synthetic captures and settlement lines for a fictional shop."""

from .ledger import Capture
from .reconcile import parse_statement


SAMPLE_CSV = """settlement_id,payment_ref,amount_minor
SET-3810,PAY-2401,129900
SET-3811,PAY-2402,45900
SET-3812,PAY-2403,89900
SET-3813,PAY-2404,62900
SET-3814,PAY-2406,55900
SET-3815,PAY-2406,55900
SET-3816,PAY-2407,75900
SET-3817,PAY-2408,24900
"""


def seed(ledger):
    amounts = (129900, 45900, 89900, 64900, 34900, 55900, 75900)
    for suffix, amount in enumerate(amounts, start=2401):
        ledger.capture(Capture(f"PAY-{suffix}", f"shop-retry-{suffix}", amount))


def sample_statement():
    return parse_statement(SAMPLE_CSV)
