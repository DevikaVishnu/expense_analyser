from datetime import date

import pytest

from expense_analyser import taxonomy
from expense_analyser.models import Transaction
from expense_analyser.storage import TransactionRepository
from expense_analyser.suggestions import KEYWORD_RULES, ZELLE_MEMO_RULES, suggest


def test_fifteen_groups_and_every_category_in_one_of_them():
    assert len(taxonomy.GROUPS) == 15
    for c in taxonomy.TAXONOMY:
        assert c.kind in taxonomy.KINDS
        assert (c.group is None) == (c.kind in (taxonomy.INCOME, taxonomy.TRANSFER)), c.name
        assert c.group is None or c.group in taxonomy.GROUPS
        assert c.definition
    assert len(taxonomy.BY_NAME) == len(taxonomy.TAXONOMY)  # names are unique
    assert all(any(c.group == g for c in taxonomy.TAXONOMY) for g in taxonomy.GROUPS)


def test_special_kinds():
    kind = taxonomy.kind_of
    assert kind("Tuition & Fees") == kind("Taxes") == taxonomy.SEPARATE
    assert kind("Credit Card Payments") == kind("Cash Withdrawal") == taxonomy.OUTFLOW
    assert kind("Income") == taxonomy.INCOME
    assert kind("Account Transfer") == taxonomy.TRANSFER
    assert kind(None) == kind("Pottery") == kind("To Investigate") == taxonomy.SPENDING


def test_legacy_names_keep_how_they_were_counted():
    # Before the taxonomy, only University Payments was kept separate and
    # only Income and Account Transfer weren't spending.
    for old, new in taxonomy.LEGACY_RENAMES.items():
        assert new in taxonomy.BY_NAME
        expected = taxonomy.SEPARATE if old == "University Payments" else taxonomy.SPENDING
        assert taxonomy.kind_of(old) == taxonomy.kind_of(new) == expected, old
    for old in taxonomy.TRANSIT_DETAIL:
        assert (taxonomy.group_of(old), taxonomy.kind_of(old)) == ("Transportation", taxonomy.SPENDING)
        assert taxonomy.canonical(old) == old  # kept until merged


def test_legacy_names_take_their_new_categorys_group():
    assert taxonomy.group_of("Eat Out") == taxonomy.group_of("Restaurants") == "Dining"
    assert taxonomy.canonical("Eat Out") == "Restaurants"
    assert taxonomy.group_of("Pottery") is None


def test_group_only_names():
    assert taxonomy.is_group_only("Dining")
    assert not taxonomy.is_group_only("Groceries")  # both a group and a category
    assert not taxonomy.is_group_only("Restaurants")


def test_pick_list_is_the_taxonomy_without_income():
    picks = taxonomy.pickable_categories()
    assert "Income" not in picks and "Account Transfer" in picks
    assert len(picks) == len(taxonomy.TAXONOMY) - 1


def test_every_suggestion_rule_targets_a_taxonomy_category():
    for _, category in KEYWORD_RULES + ZELLE_MEMO_RULES:
        assert category in taxonomy.BY_NAME


KNOWN = set(taxonomy.pickable_categories())


@pytest.mark.parametrize(
    "description, expected",
    [
        ("SHELL OIL 57444 ANYTOWN", "Gas & EV Charging"),
        ("E-ZPASS REPLENISH", "Parking & Tolls"),
        ("CON ED OF NY BILL PAYMENT", "Utilities"),
        ("VERIZON WIRELESS PAYMENT", "Internet & Phone"),
        ("GEICO AUTO PAYMENT", "Insurance"),
        ("PLANET FITNESS CLUB FEE", "Fitness"),
        ("PETSMART 1234", "Pets"),
        ("HOME DEPOT 6123", "Home Maintenance"),
        ("IKEA BROOKLYN", "Home Goods"),
        ("ATM WITHDRAWAL 123 MAIN ST", "Cash Withdrawal"),
        ("ATM FEE", "Bank Fees"),  # fee, not a withdrawal
        ("CREDIT CARD PAYMENT AUTOPAY", "Credit Card Payments"),
        ("IRS USATAXPYMT 2026", "Taxes"),
        ("STATE UNIVERSITY TUITION", "Tuition & Fees"),
        ("STARBUCKS STORE 123", "Coffee Shops"),
        ("UBER EATS PENDING", "Restaurants"),
        ("UBER *TRIP", "Rideshare & Taxis"),
        ("DELTA AIR LINES", None),  # "AIR LINES" is two words; left alone rather than guessed
        ("JETBLUE AIRWAYS", "Flights"),
    ],
)
def test_new_keyword_rules(description, expected):
    result = suggest(description, description[:12], {}, KNOWN)
    assert (result.category if result else None) == expected


@pytest.mark.parametrize(
    "description",
    ["SHELLFISH SHACK", "BP MINI MART", "CHEWY CANDY CO", "SPECTRUM HEALTH CLINIC", "TARGETED ADS LLC"],
)
def test_ambiguous_names_get_no_new_category_suggestion(description):
    result = suggest(description, description[:12], {}, KNOWN)
    assert result is None or result.category not in {"Gas & EV Charging", "Pets", "Internet & Phone", "General Merchandise"}


def test_history_under_a_legacy_name_suggests_the_current_name():
    rules = {"STARBUCKS LIBRAR": "Eat Out"}

    result = suggest("STARBUCKS COFFEE 99", "STARBUCKS COFFEE", rules, KNOWN)

    assert (result.category, result.confidence) == ("Restaurants", "high")


def test_trip_proposals_use_groups_and_kinds():
    from expense_analyser.trips import _proposal

    def proposal(category):
        txn = Transaction(
            account_id="a", transaction_date=date(2026, 10, 12), description="X", amount=-100,
            currency="USD", source_file="f.pdf", category=category,
        )
        return _proposal(txn)

    assert proposal("Credit Card Payments")[0] is False  # Fees & Finance: regular
    assert proposal("Monthly Maintenance Fee")[0] is False  # legacy name for Bank Fees
    assert proposal("Internet & Phone")[0] is False
    assert proposal("Tuition & Fees") == (False, "kept separate already (Tuition & Fees)")
    assert proposal("Cash Withdrawal")[0] is True  # cash taken out on a trip is trip money
    assert proposal("Restaurants")[0] is True
    assert proposal("Eat Out")[0] is True


def test_review_category_for_a_group_includes_legacy_names(capsys):
    from unittest.mock import patch

    from expense_analyser.categorization import review_category

    repo = TransactionRepository(":memory:")
    for category, amount in [("Subway", -300), ("Uber", -700), ("Rideshare & Taxis", -100), ("Tuition & Fees", -9000)]:
        repo.insert(Transaction(
            account_id="a", transaction_date=date(2026, 1, 5), description=category, amount=amount,
            currency="USD", source_file="f.pdf", category=category,
        ))

    with patch("builtins.input", lambda prompt="": ""):
        review_category(repo, "Transportation")

    assert "Transportation total: -$11.00" in capsys.readouterr().out


def test_taxonomy_endpoint():
    from fastapi.testclient import TestClient

    from expense_analyser.api import app

    body = TestClient(app).get("/api/taxonomy").json()

    assert [g["name"] for g in body["groups"]] == taxonomy.GROUPS
    assert body["group_of"]["Eat Out"] == "Dining"
    assert body["kind_of"]["University Payments"] == "separate"
    assert body["kind_of"]["Cash Withdrawal"] == "outflow"
