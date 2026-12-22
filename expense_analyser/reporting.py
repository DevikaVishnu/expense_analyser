"""Spend-by-category / spend-by-month reports, printed and exported to CSV."""

import argparse
import csv
import sys
from pathlib import Path

from expense_analyser import taxonomy
from expense_analyser.categorization import _group_for_category
from expense_analyser.formatting import format_amount
from expense_analyser.storage import TransactionRepository

DEFAULT_DB_PATH = "expenses.db"
DEFAULT_REPORTS_DIR = "reports"


# How a transaction counts in monthly reports. One rule, used by every
# monthly report and the dashboard, so their numbers always agree.
REGULAR = "regular"  # counted in the month's spending total
SEPARATE = "separate"  # real spending, reported apart (tuition, taxes)
TRIP = "trip"  # spending on a trip, reported apart
OUTFLOW = "outflow"  # card payments and cash: money out, purchases not itemized
NOT_SPENDING = "not_spending"  # Income and transfers between own accounts


def spending_kind(category: str | None, trip: str | None) -> str:
    """How a transaction counts, from its category's kind in the
    taxonomy and whether it's on a trip."""
    kind = taxonomy.kind_of(category)
    # Order matters: income received during a trip is still income.
    if kind in (taxonomy.INCOME, taxonomy.TRANSFER):
        return NOT_SPENDING
    if trip is not None:
        return TRIP
    if kind == taxonomy.SEPARATE:
        return SEPARATE
    if kind == taxonomy.OUTFLOW:
        return OUTFLOW
    return REGULAR


def _monthly_breakdown(repo: TransactionRepository) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """Returns (expenditure_by_month, separate_by_month) — routine
    spend vs SEPARATE_CATEGORIES totals, each month -> total (or
    month -> {category: total} for separate). Income dropped from
    both, it isn't spending."""
    expenditure: dict[str, int] = {}
    separate: dict[str, dict[str, int]] = {}

    for month, category, trip, total in repo.spend_by_month_category_and_trip():
        kind = spending_kind(category, trip)
        if kind in (NOT_SPENDING, OUTFLOW):
            continue
        if kind == REGULAR:
            expenditure[month] = expenditure.get(month, 0) + total
        else:
            label = f"Trip: {trip}" if kind == TRIP else category
            separate.setdefault(month, {})[label] = separate.get(month, {}).get(label, 0) + total

    return expenditure, separate


def _monthly_outflows(repo: TransactionRepository) -> dict[str, dict[str, int]]:
    """month -> {category: total} for card payments and cash withdrawals:
    money that left the account without itemized purchases. Kept apart
    from both regular and kept-separate spending."""
    outflows: dict[str, dict[str, int]] = {}
    for month, category, trip, total in repo.spend_by_month_category_and_trip():
        if spending_kind(category, trip) == OUTFLOW:
            outflows.setdefault(month, {})[category] = outflows.get(month, {}).get(category, 0) + total
    return outflows


def _report_months(
    expenditure: dict[str, int],
    separate: dict[str, dict[str, int]],
    outflows: dict[str, dict[str, int]] | None = None,
) -> list[str]:
    """Every month with any money going out, including months whose only
    spending was kept separate or an outflow (their regular total is $0.00)."""
    return sorted(set(expenditure) | set(separate) | set(outflows or {}))


def _regular_rows_by_month(repo: TransactionRepository) -> dict[str, list[tuple[str | None, int]]]:
    """(category, total) rows of regular spending per month — the rows
    that add up to that month's expenditure."""
    rows: dict[str, list[tuple[str | None, int]]] = {}
    for month, category, trip, total in repo.spend_by_month_category_and_trip():
        if spending_kind(category, trip) == REGULAR:
            rows.setdefault(month, []).append((category, total))
    return rows


def _format_separate_totals(separate_for_month: dict[str, int] | None) -> str:
    if not separate_for_month:
        return ""
    parts = ", ".join(f"{category}: {format_amount(total)}" for category, total in separate_for_month.items())
    return f"  ({parts})"


def _format_outflows(outflows_for_month: dict[str, int] | None) -> str:
    if not outflows_for_month:
        return ""
    parts = ", ".join(f"{category}: {format_amount(total)}" for category, total in outflows_for_month.items())
    return f"  [cash outflows, not itemized: {parts}]"


def _apply_category_groups(rows: list[tuple[str | None, int]]) -> list[tuple[str | None, int]]:
    """Collapses regular-spending categories into their taxonomy group
    (Restaurants + Coffee Shops -> one "Dining" row) for display; storage
    keeps the real category. Other kinds (tuition, card payments, income,
    transfers) keep their own row, so a group never mixes money that's
    counted differently."""
    grouped: dict[str | None, int] = {}
    for category, total in rows:
        if category is not None and taxonomy.kind_of(category) == taxonomy.SPENDING:
            display_category = _group_for_category(category)
        else:
            display_category = category
        grouped[display_category] = grouped.get(display_category, 0) + total
    return sorted(grouped.items(), key=lambda item: item[1])


def print_spend_by_category(repo: TransactionRepository) -> None:
    print("\nSpend by category:")
    for category, total in _apply_category_groups(repo.spend_by_category()):
        label = category or "Uncategorized"
        print(f"  {label:<25} {format_amount(total):>12}")


def print_spend_by_month(repo: TransactionRepository) -> None:
    expenditure, separate = _monthly_breakdown(repo)
    outflows = _monthly_outflows(repo)

    print("\nTotal expenditure by month:")
    for month in _report_months(expenditure, separate, outflows):
        total = expenditure.get(month, 0)
        extra = _format_separate_totals(separate.get(month)) + _format_outflows(outflows.get(month))
        print(f"  {month:<25} {format_amount(total):>12}{extra}")


def print_spend_by_month_and_category(repo: TransactionRepository) -> None:
    """Each month's regular spending by group. The rows add up to the
    month's expenditure; kept-separate spending (tuition, taxes, trips)
    and cash outflows (card payments, cash withdrawals) are shown in the
    month's heading, and income and transfers are left out, as in the
    monthly total and the dashboard."""
    expenditure, separate = _monthly_breakdown(repo)
    outflows = _monthly_outflows(repo)
    rows_by_month = _regular_rows_by_month(repo)

    print("\nSpend by month and category:")
    for month in _report_months(expenditure, separate, outflows):
        extra = _format_separate_totals(separate.get(month)) + _format_outflows(outflows.get(month))
        print(f"\n  {month} (expenditure: {format_amount(expenditure.get(month, 0))}{extra}):")
        for category, total in _apply_category_groups(rows_by_month.get(month, [])):
            label = category or "Uncategorized"
            print(f"    {label:<25} {format_amount(total):>12}")


def write_csv(rows: list[tuple], headers: list[str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for label, total_cents in rows:
            # Fixed 2-decimal string, not a raw float — no binary
            # floating-point noise in the CSV.
            writer.writerow([label or "Uncategorized", f"{total_cents / 100:.2f}"])


def write_month_category_csv(rows: list[tuple], path: Path) -> None:
    """rows are (month, category, total_cents, kind). kind is one of
    regular, separate, trip, outflow or not_spending: only regular rows add up to
    the month's total in spend_by_month.csv. Rows without a kind (the
    older 3-value shape) get an empty kind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["month", "category", "total", "kind"])
        for month, category, total_cents, *kind in rows:
            writer.writerow([month, category or "Uncategorized", f"{total_cents / 100:.2f}", kind[0] if kind else ""])


def _month_category_rows(repo: TransactionRepository) -> list[tuple[str, str | None, int, str]]:
    """Every transaction, summed per month into (month, category, total,
    kind) rows: regular spending by group, then kept-separate items and
    trips, then cash outflows, then income and transfers.
    Nothing is left out, so all of a month's rows still add up to all of
    its transactions; filter on kind for the spending total."""
    by_month: dict[str, dict[str, dict[str | None, int]]] = {}
    for month, category, trip, total in repo.spend_by_month_category_and_trip():
        kind = spending_kind(category, trip)
        label = f"Trip: {trip}" if kind == TRIP else category
        bucket = by_month.setdefault(month, {}).setdefault(kind, {})
        bucket[label] = bucket.get(label, 0) + total

    rows: list[tuple[str, str | None, int, str]] = []
    for month in sorted(by_month):
        kinds = by_month[month]
        regular = _apply_category_groups(list(kinds.get(REGULAR, {}).items()))
        rows.extend((month, category, total, REGULAR) for category, total in regular)
        for kind in (SEPARATE, TRIP, OUTFLOW, NOT_SPENDING):
            for label, total in sorted(kinds.get(kind, {}).items(), key=lambda item: item[1]):
                rows.append((month, label, total, kind))
    return rows


def generate_reports(repo: TransactionRepository, reports_dir: Path) -> None:
    print_spend_by_category(repo)
    print_spend_by_month(repo)
    print_spend_by_month_and_category(repo)

    expenditure, separate = _monthly_breakdown(repo)
    outflows = _monthly_outflows(repo)
    monthly_totals = [(month, expenditure.get(month, 0)) for month in _report_months(expenditure, separate, outflows)]

    write_csv(_apply_category_groups(repo.spend_by_category()), ["category", "total"], reports_dir / "spend_by_category.csv")
    write_csv(monthly_totals, ["month", "total"], reports_dir / "spend_by_month.csv")
    write_month_category_csv(_month_category_rows(repo), reports_dir / "spend_by_month_and_category.csv")

    print(f"\nCSV reports written to {reports_dir}/")


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Generate spend reports from the transaction database.")
    arg_parser.add_argument(
        "--db-path",
        default=DEFAULT_DB_PATH,
        help=f"Path to the SQLite database file (default: {DEFAULT_DB_PATH})",
    )
    arg_parser.add_argument(
        "--reports-dir",
        default=DEFAULT_REPORTS_DIR,
        help=f"Directory to write CSV reports to (default: {DEFAULT_REPORTS_DIR})",
    )
    args = arg_parser.parse_args()

    # Opening a missing file would create an empty database and report
    # nothing; only import creates one.
    if not Path(args.db_path).is_file():
        sys.exit(f"Error: no database at {args.db_path}. Import statements first: python3 -m expense_analyser.ingest")
    repo = TransactionRepository(args.db_path)
    generate_reports(repo, Path(args.reports_dir))


if __name__ == "__main__":
    main()