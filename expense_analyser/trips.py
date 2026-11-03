"""Trips: spending that belongs to a holiday, kept apart from regular
spending without losing its category.

A trip is a name and a date range. Which transactions belong to it is
proposed by propose_trip_transactions() and then confirmed by the user,
the same suggest-then-confirm pattern as categorization. A date range
alone gets it wrong in both directions:

- Card charges can post days after the purchase. A meal bought on the
  last day of the trip may post after the trip's end date, so
  membership uses the purchase date printed in the description
  ("CHECKCARD 0821 ...") when there is one.
- Regular payments keep happening during a trip (subscriptions, a
  course, transfers, income). Those stay in regular spending.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from expense_analyser.categorization import INCOME_CATEGORY, SEPARATE_CATEGORIES, TRANSFER_CATEGORY
from expense_analyser.models import Transaction
from expense_analyser.storage import TransactionRepository

# Card purchases print the purchase date (MMDD) after the transaction
# type: "CHECKCARD 0821 HANEDAKUUKOU TOKYO", "PURCHASE 0819 UBER *TRIP".
PURCHASE_DATE = re.compile(r"^(?:CHECKCARD|PURCHASE)\s+(?P<month>\d{2})(?P<day>\d{2})\b")

# How long after a trip a charge from it can still post.
POSTING_LAG = timedelta(days=10)

# Categories that keep running whether or not you're travelling.
REGULAR_CATEGORIES = {"Subscriptions", "Courses", "Upskill", "Bank Fees", INCOME_CATEGORY, TRANSFER_CATEGORY}


def purchase_date(txn: Transaction) -> date:
    """The day the purchase was made: the date in the description if the
    bank prints one, otherwise the posting date."""
    match = PURCHASE_DATE.match(txn.description.upper())
    if not match:
        return txn.transaction_date
    month, day = int(match.group("month")), int(match.group("day"))
    posted = txn.transaction_date
    # Bought in December, posted in January: the purchase was last year.
    year = posted.year - 1 if month > posted.month else posted.year
    try:
        return date(year, month, day)
    except ValueError:
        return posted


@dataclass
class TripCandidate:
    transaction: Transaction
    purchased: date
    include: bool
    reason: str


def propose_trip_transactions(repo: TransactionRepository, start: date, end: date) -> list[TripCandidate]:
    """Every transaction bought during [start, end], each with a proposed
    include/exclude and the reason, for the user to adjust."""
    candidates = []
    for txn in repo.fetch_posted_between(start, end + POSTING_LAG):
        bought = purchase_date(txn)
        if not start <= bought <= end:
            continue
        include, reason = _proposal(txn)
        candidates.append(TripCandidate(txn, bought, include, reason))
    return sorted(candidates, key=lambda c: (c.purchased, c.transaction.transaction_date))


def _proposal(txn: Transaction) -> tuple[bool, str]:
    if txn.trip_id is not None:
        return False, "already part of another trip"
    if txn.category in REGULAR_CATEGORIES:
        return False, f"regular payment ({txn.category})"
    if txn.category in SEPARATE_CATEGORIES:
        return False, f"kept separate already ({txn.category})"
    if txn.amount > 0:
        return False, "money coming in"
    return True, "bought during the trip"
