import sqlite3
from datetime import date
from pathlib import Path

import pytest

from expense_analyser import taxonomy
from expense_analyser.models import Transaction
from expense_analyser.reporting import _monthly_breakdown, _monthly_outflows
from expense_analyser.storage import SUGGESTED, TransactionRepository
from expense_analyser.taxonomy_migration import MigrationError, Plan, Rename, apply_migration, run


def _txn(category, amount=-500, day=5, month=1, description=None):
    return Transaction(
        account_id="a", transaction_date=date(2026, month, day), description=description or f"{category} {amount} {day}",
        amount=amount, currency="USD", source_file="f.pdf", category=category,
    )


@pytest.fixture
def legacy_db(tmp_path) -> Path:
    """A database written before the taxonomy: legacy names, transit
    detail, a custom category, a trip, a suggestion and merchant rules."""
    db = tmp_path / "expenses.db"
    repo = TransactionRepository(str(db))
    rows = [
        _txn("Eat Out", -1200), _txn("Eat Out", -800, month=2), _txn("Uber", -1500), _txn("Subway", -290),
        _txn("LIRR", -1000), _txn("University Payments", -500000), _txn("Income", 300000),
        _txn("Account Transfer", -20000), _txn("Monthly Maintenance Fee", -500), _txn("Pottery", -4000),
        _txn("Travel", -30000, day=20), _txn("Groceries", -6000),
    ]
    for t in rows:
        repo.insert(t)
    repo.create_trip("Lisbon", date(2026, 1, 19), date(2026, 1, 22), [rows[10].id])
    suggested = _txn(None, -700, day=9, description="CVS PHARMACY")
    repo.insert(suggested)
    repo.suggest_category(suggested.id, "Medicines")
    repo.set_merchant_rule("CORNER CAFE", "Eat Out")
    repo.set_merchant_rule("UBER *TRIP", "Uber")
    repo.set_merchant_rule("MTA*NYCT", "Subway")
    repo.connection.execute("PRAGMA user_version = 0")  # written by an older version
    repo.close()
    return db


def _state(db: Path) -> dict:
    repo = TransactionRepository(str(db))
    expenditure, separate = _monthly_breakdown(repo)
    state = {
        "expenditure": expenditure,
        "separate_sums": {m: sum(v.values()) for m, v in separate.items()},
        "outflows": _monthly_outflows(repo),
        "categories": sorted((t.category or "", t.category_status or "", t.trip_id or 0) for t in repo.fetch_all()),
        "rules": repo.get_all_merchant_rules(),
    }
    repo.close()
    return state


def test_preview_changes_nothing(legacy_db):
    before = legacy_db.read_bytes()

    result = run(legacy_db, apply=False, merge_transit=False, maps=None)

    assert result["preview"] is True
    assert {(r["old"], r["new"]) for r in result["renames"]} == {
        ("Eat Out", "Restaurants"), ("Uber", "Rideshare & Taxis"), ("University Payments", "Tuition & Fees"),
        ("Monthly Maintenance Fee", "Bank Fees"), ("Travel", "Other Travel"), ("Medicines", "Pharmacy"),
    }
    assert {k["category"] for k in result["kept_transit"]} == {"Subway", "LIRR"}
    assert result["kept_custom"] == [{"category": "Pottery", "transactions": 1}]
    assert legacy_db.read_bytes() == before
    assert list(legacy_db.parent.glob("*.backup-*")) == []


def test_apply_renames_backs_up_and_keeps_totals_statuses_trips_and_transit(legacy_db):
    before = _state(legacy_db)

    result = run(legacy_db, apply=True, merge_transit=False, maps=None)

    after = _state(legacy_db)
    assert result["applied"] is True
    assert _state(Path(result["backup"])) == before  # the database as it was
    assert after["expenditure"] == before["expenditure"]
    assert after["separate_sums"] == before["separate_sums"]
    assert after["outflows"] == before["outflows"]
    cats = {c for c, _, _ in after["categories"]}
    assert {"Restaurants", "Rideshare & Taxis", "Tuition & Fees", "Bank Fees", "Other Travel", "Pharmacy"} <= cats
    assert {"Subway", "LIRR", "Pottery"} <= cats  # transit detail and custom categories kept
    assert not cats & set(taxonomy.LEGACY_RENAMES)
    # The suggestion is still only a suggestion, and the trip still holds its transaction.
    assert ("Pharmacy", SUGGESTED, 0) in after["categories"]
    assert ("Other Travel", "confirmed", 1) in after["categories"]
    assert after["rules"] == {"CORNER CAFE": "Restaurants", "UBER *TRIP": "Rideshare & Taxis", "MTA*NYCT": "Subway"}
    assert sqlite3.connect(legacy_db).execute("PRAGMA user_version").fetchone()[0] == taxonomy.TAXONOMY_VERSION


def test_second_run_changes_nothing_and_makes_no_backup(legacy_db):
    run(legacy_db, apply=True, merge_transit=False, maps=None)
    once = legacy_db.read_bytes()

    again = run(legacy_db, apply=True, merge_transit=False, maps=None)

    assert (again["applied"], again["backup"], again["renames"]) == (False, None, [])
    assert legacy_db.read_bytes() == once
    assert len(list(legacy_db.parent.glob("*.backup-*"))) == 1


def test_transit_is_merged_only_with_its_own_flag(legacy_db):
    run(legacy_db, apply=True, merge_transit=False, maps=None)
    before = _state(legacy_db)

    result = run(legacy_db, apply=True, merge_transit=True, maps=None)

    after = _state(legacy_db)
    assert {(r["old"], r["new"]) for r in result["renames"]} == {("Subway", "Public Transit"), ("LIRR", "Public Transit")}
    assert after["expenditure"] == before["expenditure"]
    assert after["rules"]["MTA*NYCT"] == "Public Transit"
    assert len(list(legacy_db.parent.glob("*.backup-*"))) == 2  # one per applied run


def test_map_renames_a_custom_category(legacy_db):
    result = run(legacy_db, apply=True, merge_transit=False, maps=["Pottery=Entertainment"])

    assert ("Pottery", "Entertainment") in {(r["old"], r["new"]) for r in result["renames"]}


@pytest.mark.parametrize(
    "mapping, code",
    [
        ("Pottery=Taxes", "kind_change"),  # spending -> kept separate would change totals
        ("Pottery=Cash Withdrawal", "kind_change"),
        ("Pottery=Not A Category", "unknown_category"),
        ("Nothing Uses This=Groceries", "unknown_category"),
        ("Pottery", "usage"),
    ],
)
def test_maps_that_would_change_totals_or_dont_resolve_are_refused(legacy_db, mapping, code):
    before = legacy_db.read_bytes()

    with pytest.raises(MigrationError) as e:
        run(legacy_db, apply=True, merge_transit=False, maps=[mapping])

    assert e.value.code == code
    assert legacy_db.read_bytes() == before


def test_a_failed_verification_rolls_everything_back(legacy_db):
    # A plan that slips past validation and would move regular spending
    # into a kept-separate category: the totals check must catch it.
    repo = TransactionRepository(str(legacy_db))
    bad = Plan(renames=[Rename("Eat Out", "Restaurants", 2, 1, "x"), Rename("Pottery", "Taxes", 1, 0, "x")])
    before = _state(legacy_db)

    with pytest.raises(MigrationError) as e:
        apply_migration(repo, legacy_db, bad)
    repo.close()

    assert e.value.code == "verification_failed"
    assert _state(legacy_db) == before  # the Eat Out rename was rolled back too
    assert sqlite3.connect(legacy_db).execute("PRAGMA user_version").fetchone()[0] == 0


def test_a_new_database_starts_on_the_current_taxonomy(tmp_path):
    TransactionRepository(str(tmp_path / "new.db")).close()

    assert sqlite3.connect(tmp_path / "new.db").execute("PRAGMA user_version").fetchone()[0] == taxonomy.TAXONOMY_VERSION


def test_missing_database(tmp_path):
    with pytest.raises(MigrationError) as e:
        run(tmp_path / "nope.db", apply=False, merge_transit=False, maps=None)
    assert e.value.code == "no_database"
    assert not (tmp_path / "nope.db").exists()


def test_cli_preview_and_apply(tmp_path, legacy_db, capsys):
    import json

    from expense_analyser import cli

    (legacy_db.parent / "expense_reports").mkdir()
    root = str(legacy_db.parent)

    assert cli.main(["--data-dir", root, "migrate-categories"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["preview"] is True and "transit_note" in preview

    assert cli.main(["--data-dir", root, "status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert {"category": "Eat Out", "transactions": 2, "becomes": "Restaurants"} in status["legacy_categories"]

    assert cli.main(["--data-dir", root, "migrate-categories", "--apply"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["applied"] is True and applied["verified"]["transactions"] == 13

    assert cli.main(["--data-dir", root, "migrate-categories", "--map", "Pottery=Taxes"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "kind_change"
