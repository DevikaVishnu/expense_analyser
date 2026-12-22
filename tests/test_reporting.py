from datetime import date

from expense_analyser.categorization import INCOME_CATEGORY, TRANSFER_CATEGORY
from expense_analyser.models import Transaction
from expense_analyser.reporting import (
    _apply_category_groups,
    _monthly_breakdown,
    generate_reports,
    print_spend_by_category,
    print_spend_by_month,
    print_spend_by_month_and_category,
    write_csv,
    write_month_category_csv,
)
from expense_analyser.storage import TransactionRepository


def _make_transaction(**overrides) -> Transaction:
    defaults = dict(
        account_id="test",
        transaction_date=date(2026, 1, 15),
        description="Test",
        amount=-500,
        currency="USD",
        source_file="test.pdf",
    )
    defaults.update(overrides)
    return Transaction(**defaults)


def test_print_spend_by_category_shows_uncategorized_label(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(amount=-500, category=None))

    print_spend_by_category(repo)

    out = capsys.readouterr().out
    assert "Uncategorized" in out
    assert "-$5.00" in out


def test_print_spend_by_category_shows_real_category(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(amount=-500, category="Groceries"))

    print_spend_by_category(repo)

    out = capsys.readouterr().out
    assert "Groceries" in out
    assert "-$5.00" in out


# --- category groups ---


def test_apply_category_groups_combines_members_into_group_total():
    rows = [("Subway", -500), ("Amtrak", -300), ("LIRR", -200), ("Groceries", -100)]

    grouped = _apply_category_groups(rows)

    assert dict(grouped) == {"Transportation": -1000, "Groceries": -100}


def test_apply_category_groups_leaves_ungrouped_and_uncategorized_alone():
    rows = [("Groceries", -500), (None, -300)]

    grouped = _apply_category_groups(rows)

    assert dict(grouped) == {"Groceries": -500, None: -300}


def test_print_spend_by_category_shows_train_rollup(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(amount=-500, category="Subway"))
    repo.insert(_make_transaction(amount=-300, category="Amtrak"))
    repo.insert(_make_transaction(amount=-200, category="LIRR"))

    print_spend_by_category(repo)

    out = capsys.readouterr().out
    assert "Transportation" in out
    assert "-$10.00" in out
    assert "Subway" not in out
    assert "Amtrak" not in out
    assert "LIRR" not in out


def test_print_spend_by_month_groups_by_month(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500))
    repo.insert(_make_transaction(transaction_date=date(2026, 2, 5), amount=-300))

    print_spend_by_month(repo)

    out = capsys.readouterr().out
    assert "2026-01" in out
    assert "2026-02" in out


def test_monthly_breakdown_excludes_income_from_expenditure():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=214000, category=INCOME_CATEGORY))

    expenditure, separate = _monthly_breakdown(repo)

    assert expenditure["2026-01"] == -500
    assert separate == {}


def test_monthly_breakdown_moves_separate_categories_out_of_expenditure():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-842315, category="University Payments"))

    expenditure, separate = _monthly_breakdown(repo)

    assert expenditure["2026-01"] == -500
    assert separate["2026-01"] == {"University Payments": -842315}


def test_monthly_breakdown_includes_regular_categories():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-300, category="Restaurants"))

    expenditure, _ = _monthly_breakdown(repo)

    assert expenditure["2026-01"] == -800


def test_print_spend_by_month_shows_separate_category_total(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-842315, category="University Payments"))

    print_spend_by_month(repo)

    out = capsys.readouterr().out
    assert "-$5.00" in out
    assert "University Payments: -$8423.15" in out


def test_print_spend_by_category_still_shows_income_and_separate_categories(capsys):
    # The per-category breakdown is unaffected by the expenditure
    # exclusion — Income and University Payments still appear as their own
    # rows there, just not folded into the monthly headline total.
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=214000, category=INCOME_CATEGORY))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-842315, category="University Payments"))

    print_spend_by_category(repo)

    out = capsys.readouterr().out
    assert INCOME_CATEGORY in out
    assert "University Payments" in out


def test_print_spend_by_month_and_category_prints_month_header_once_per_month(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-300, category="Restaurants"))

    print_spend_by_month_and_category(repo)

    out = capsys.readouterr().out
    assert out.count("2026-01 (expenditure:") == 1
    assert "Groceries" in out
    assert "Dining" in out  # Restaurants, shown under its group


def test_print_spend_by_month_and_category_shows_month_total(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-300, category="Restaurants"))

    print_spend_by_month_and_category(repo)

    out = capsys.readouterr().out
    assert "2026-01 (expenditure: -$8.00):" in out


def test_print_spend_by_month_and_category_separates_multiple_months(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 2, 5), amount=-300, category="Groceries"))

    print_spend_by_month_and_category(repo)

    out = capsys.readouterr().out
    assert out.count("2026-01 (expenditure:") == 1
    assert out.count("2026-02 (expenditure:") == 1


def test_print_spend_by_month_and_category_shows_train_rollup(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Subway"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-300, category="Amtrak"))

    print_spend_by_month_and_category(repo)

    out = capsys.readouterr().out
    assert "Transportation" in out
    assert "-$8.00" in out
    assert "Subway" not in out
    assert "Amtrak" not in out


def test_write_csv_creates_directory_and_file(tmp_path):
    path = tmp_path / "nested" / "spend_by_category.csv"

    write_csv([("Groceries", -500), (None, -300)], ["category", "total"], path)

    content = path.read_text()
    assert "category,total" in content
    assert "Groceries,-5.00" in content
    assert "Uncategorized,-3.00" in content


def test_write_month_category_csv(tmp_path):
    path = tmp_path / "spend_by_month_and_category.csv"

    write_month_category_csv([("2026-01", "Groceries", -500), ("2026-01", None, -300)], path)

    content = path.read_text()
    assert "month,category,total" in content
    assert "2026-01,Groceries,-5.00" in content
    assert "2026-01,Uncategorized,-3.00" in content


def test_generate_reports_writes_all_three_csv_files(tmp_path):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(amount=-500, category="Groceries"))

    generate_reports(repo, tmp_path)

    assert (tmp_path / "spend_by_category.csv").exists()
    assert (tmp_path / "spend_by_month.csv").exists()
    assert (tmp_path / "spend_by_month_and_category.csv").exists()

def test_monthly_breakdown_excludes_account_transfers_from_expenditure():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 6), amount=-30000, category=TRANSFER_CATEGORY))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 7), amount=30000, category=TRANSFER_CATEGORY, account_id="other"))

    expenditure, _ = _monthly_breakdown(repo)

    assert expenditure["2026-01"] == -500


# --- monthly reports follow the same spending rules as the monthly total ---


from expense_analyser.reporting import (  # noqa: E402
    NOT_SPENDING,
    REGULAR,
    SEPARATE,
    TRIP,
    _month_category_rows,
    _regular_rows_by_month,
    spending_kind,
)


def _mixed_month_repo() -> TransactionRepository:
    """One month with every kind of transaction: regular spending, a
    trip, a kept-separate payment, income and a transfer."""
    repo = TransactionRepository(":memory:")
    groceries = _make_transaction(transaction_date=date(2026, 1, 5), description="GROCER", amount=-500, category="Groceries")
    dinner = _make_transaction(transaction_date=date(2026, 1, 6), description="DINNER", amount=-300, category="Restaurants")
    trip_dinner = _make_transaction(transaction_date=date(2026, 1, 20), description="TRIP DINNER", amount=-2000, category="Restaurants")
    for txn in (
        groceries,
        dinner,
        trip_dinner,
        _make_transaction(transaction_date=date(2026, 1, 8), description="UNIVERSITY", amount=-100000, category="University Payments"),
        _make_transaction(transaction_date=date(2026, 1, 9), description="SALARY DEPOSIT", amount=214000, category=INCOME_CATEGORY),
        _make_transaction(transaction_date=date(2026, 1, 10), description="TO SAVINGS", amount=-30000, category=TRANSFER_CATEGORY),
    ):
        repo.insert(txn)
    repo.create_trip("Lisbon", date(2026, 1, 19), date(2026, 1, 22), [trip_dinner.id])
    return repo


def test_spending_kind_classifies_each_kind_of_transaction():
    assert spending_kind("Groceries", None) == REGULAR
    assert spending_kind(None, None) == REGULAR  # uncategorized still counts, so totals aren't understated
    assert spending_kind("University Payments", None) == SEPARATE
    assert spending_kind("Restaurants", "Lisbon") == TRIP
    assert spending_kind(INCOME_CATEGORY, None) == NOT_SPENDING
    assert spending_kind(TRANSFER_CATEGORY, None) == NOT_SPENDING
    # Income received during a trip is still income, not trip spending.
    assert spending_kind(INCOME_CATEGORY, "Lisbon") == NOT_SPENDING


def test_month_and_category_does_not_crash_on_a_month_with_only_kept_separate_spending(capsys):
    # Regression: this used to raise KeyError, since the month had no
    # regular spending and so no expenditure entry.
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 2, 10), amount=-100000, category="University Payments"))

    print_spend_by_month_and_category(repo)

    out = capsys.readouterr().out
    assert "2026-02 (expenditure: $0.00  (University Payments: -$1000.00)):" in out


def test_month_and_category_does_not_crash_on_a_month_with_only_income(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 2, 10), amount=214000, category=INCOME_CATEGORY))

    print_spend_by_month_and_category(repo)

    out = capsys.readouterr().out
    assert "2026-01 (expenditure: -$5.00):" in out
    assert "2026-02" not in out  # no spending at all that month


def test_month_and_category_rows_add_up_to_the_month_total(capsys):
    repo = _mixed_month_repo()

    print_spend_by_month_and_category(repo)

    out = capsys.readouterr().out
    heading = "  2026-01 (expenditure: -$8.00  (University Payments: -$1000.00, Trip: Lisbon: -$20.00)):"
    assert heading in out
    # Only regular spending is listed, and it adds up to the heading's
    # -$8.00: the trip dinner isn't regular Dining, and income,
    # transfers and University Payments aren't rows.
    rows = [line.split() for line in out.split(heading)[1].strip().splitlines()]
    assert rows == [["Groceries", "-$5.00"], ["Dining", "-$3.00"]]


def test_regular_rows_match_the_monthly_total_the_dashboard_uses():
    repo = _mixed_month_repo()

    expenditure, _ = _monthly_breakdown(repo)
    rows = _regular_rows_by_month(repo)

    assert sum(total for _, total in rows["2026-01"]) == expenditure["2026-01"] == -800


def test_spend_by_month_lists_a_month_with_only_kept_separate_spending(capsys, tmp_path):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 2, 10), amount=-100000, category="University Payments"))

    print_spend_by_month(repo)
    generate_reports(repo, tmp_path)

    assert "University Payments: -$1000.00" in capsys.readouterr().out
    assert "2026-02,0.00" in (tmp_path / "spend_by_month.csv").read_text()


def test_month_category_csv_labels_every_row_and_leaves_nothing_out(tmp_path):
    repo = _mixed_month_repo()

    generate_reports(repo, tmp_path)

    lines = (tmp_path / "spend_by_month_and_category.csv").read_text().splitlines()
    assert lines[0] == "month,category,total,kind"
    rows = {(line.split(",")[1], line.split(",")[3]): line.split(",")[2] for line in lines[1:]}
    assert rows == {
        ("Groceries", REGULAR): "-5.00",
        ("Dining", REGULAR): "-3.00",
        ("University Payments", SEPARATE): "-1000.00",
        ("Trip: Lisbon", TRIP): "-20.00",
        (INCOME_CATEGORY, NOT_SPENDING): "2140.00",
        (TRANSFER_CATEGORY, NOT_SPENDING): "-300.00",
    }
    # Regular rows add up to spend_by_month.csv's total for the month.
    assert "2026-01,-8.00" in (tmp_path / "spend_by_month.csv").read_text()


def test_month_category_rows_still_add_up_to_every_transaction():
    repo = _mixed_month_repo()

    rows = _month_category_rows(repo)

    assert sum(total for _, _, total, _ in rows) == sum(t.amount for t in repo.fetch_all())


def test_month_category_rows_roll_up_category_groups_for_regular_spending_only():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), description="SUBWAY", amount=-500, category="Subway"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 6), description="AMTRAK", amount=-300, category="Amtrak"))

    assert _month_category_rows(repo) == [("2026-01", "Transportation", -800, REGULAR)]
