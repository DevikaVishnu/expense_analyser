from datetime import date

from expense_analyser.models import Transaction
from expense_analyser.reporting import _monthly_breakdown
from expense_analyser.storage import TransactionRepository
from expense_analyser.trips import propose_trip_transactions, purchase_date

START, END = date(2026, 10, 10), date(2026, 10, 21)


def _txn(description="CAFE LISBOA", posted=date(2026, 10, 15), amount=-1000, category=None, **kw) -> Transaction:
    return Transaction(
        account_id="test",
        transaction_date=posted,
        description=description,
        amount=amount,
        currency="USD",
        source_file="t.pdf",
        category=category,
        **kw,
    )


def test_purchase_date_reads_the_date_printed_in_the_description():
    assert purchase_date(_txn("CHECKCARD 1021 AIRPORT DUTY FREE LISBOA", posted=date(2026, 10, 24))) == date(2026, 10, 21)
    assert purchase_date(_txn("PURCHASE 1019 UBER *TRIP", posted=date(2026, 10, 20))) == date(2026, 10, 19)


def test_purchase_date_handles_a_december_purchase_posted_in_january():
    assert purchase_date(_txn("CHECKCARD 1230 SHOP", posted=date(2027, 1, 3))) == date(2026, 12, 30)


def test_purchase_date_falls_back_to_posting_date():
    assert purchase_date(_txn("MTA*NYCT PAYGO", posted=date(2026, 10, 22))) == date(2026, 10, 22)
    assert purchase_date(_txn("CHECKCARD 1399 BAD DATE", posted=date(2026, 10, 22))) == date(2026, 10, 22)


def test_proposal_uses_purchase_date_not_posting_date():
    repo = TransactionRepository(":memory:")
    repo.insert(_txn("CHECKCARD 1021 AIRPORT DUTY FREE LISBOA", posted=date(2026, 10, 24)))  # bought on the trip
    repo.insert(_txn("MTA*NYCT PAYGO", posted=date(2026, 10, 22)))  # back home

    proposed = propose_trip_transactions(repo, START, END)

    assert [c.transaction.description for c in proposed] == ["CHECKCARD 1021 AIRPORT DUTY FREE LISBOA"]
    assert proposed[0].include


def test_proposal_leaves_out_regular_payments_income_and_refunds():
    repo = TransactionRepository(":memory:")
    repo.insert(_txn("LINKEDIN", category="Subscriptions"))
    repo.insert(_txn("TRANSFER", category="Account Transfer"))
    repo.insert(_txn("TUITION", category="University Payments", amount=-100000))
    repo.insert(_txn("STUBHUB PAYOUT", amount=8100, category="Miscellaneous"))
    repo.insert(_txn("HOTEL", category="Travel"))
    repo.insert(_txn("MYSTERY"))

    proposed = {c.transaction.description: (c.include, c.reason) for c in propose_trip_transactions(repo, START, END)}

    assert proposed["HOTEL"] == (True, "bought during the trip")
    assert proposed["MYSTERY"][0] is True
    assert proposed["LINKEDIN"] == (False, "regular payment (Subscriptions)")
    assert proposed["TRANSFER"][0] is False
    assert proposed["TUITION"][0] is False
    assert proposed["STUBHUB PAYOUT"] == (False, "money coming in")


def test_trip_spending_is_reported_apart_from_regular_spending():
    repo = TransactionRepository(":memory:")
    hotel = _txn("HOTEL", category="Travel", amount=-3000)
    dinner = _txn("DINNER", category="Eat Out", amount=-2000)
    groceries = _txn("GROCER", category="Groceries", amount=-500, posted=date(2026, 10, 2))
    for t in (hotel, dinner, groceries):
        repo.insert(t)
    repo.create_trip("Lisbon", START, END, [hotel.id, dinner.id])

    expenditure, separate = _monthly_breakdown(repo)

    assert expenditure["2026-10"] == -500
    assert separate["2026-10"] == {"Trip: Lisbon": -5000}
    # The trip keeps its categories: still Eat Out, just not regular Eat Out.
    assert {c for c, _ in repo.spend_by_category_for_month("2026-10")} == {"Groceries"}


def test_deleting_a_trip_returns_its_transactions_to_regular_spending():
    repo = TransactionRepository(":memory:")
    hotel = _txn("HOTEL", category="Travel", amount=-3000)
    repo.insert(hotel)
    trip_id = repo.create_trip("Lisbon", START, END, [hotel.id])

    repo.delete_trip(trip_id)

    assert repo.get_by_id(hotel.id).trip_id is None
    assert repo.list_trips() == []
    assert _monthly_breakdown(repo)[0]["2026-10"] == -3000
