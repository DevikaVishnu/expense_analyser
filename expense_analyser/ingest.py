import argparse
import tomllib
from collections import defaultdict
from pathlib import Path

from expense_analyser.categorization import auto_categorize
from expense_analyser.formatting import format_amount
from expense_analyser.models import Transaction
from expense_analyser.parsers.base import StatementParser
from expense_analyser.parsers.registry import PARSER_REGISTRY
from expense_analyser.storage import TransactionRepository

DEFAULT_DB_PATH = "expenses.db"
DEFAULT_EXPENSE_REPORTS_DIR = "expense_reports"

# Optional, lives inside the (gitignored) statements folder, so folders
# can keep the real bank's name locally while code and anything public
# only ever use the placeholder account ids. One line per account:
#     MyRealBank_checking = "NorthwindFederal_checking"
ALIASES_FILE = "folder_aliases.toml"


def load_folder_aliases(expense_reports_dir: Path) -> dict[str, str]:
    path = expense_reports_dir / ALIASES_FILE
    if not path.exists():
        return {}
    with path.open("rb") as f:
        return {str(k): str(v) for k, v in tomllib.load(f).items()}


def find_identical_transactions(transactions: list[Transaction]) -> list[list[Transaction]]:
    """Groups of transactions within one statement that share a dedup
    hash. Only the first of each group can be stored (dedup_hash is
    UNIQUE), so the rest would be silently dropped. Usually this means
    two genuinely separate purchases, same place, day and amount, on a
    statement with no running balance to tell them apart."""
    by_hash: dict[str, list[Transaction]] = defaultdict(list)
    for txn in transactions:
        by_hash[txn.dedup_hash].append(txn)
    return [group for group in by_hash.values() if len(group) > 1]


def warn_about_identical_transactions(transactions: list[Transaction], source_file: str) -> None:
    for group in find_identical_transactions(transactions):
        txn = group[0]
        print(
            f"Warning: {source_file}: {len(group)} identical transactions "
            f"({txn.transaction_date} | {format_amount(txn.amount)} | {txn.description}); "
            f"only 1 will be stored. Check the statement and add the missing "
            f"{len(group) - 1} by hand if they're real."
        )


def ingest_all(
    expense_reports_dir: Path,
    repo: TransactionRepository,
    registry: dict[str, type[StatementParser]] = PARSER_REGISTRY,
) -> int:
    """Parse every statement under expense_reports_dir and store new
    transactions. Returns how many were new."""
    total_new = 0
    aliases = load_folder_aliases(expense_reports_dir)

    for account_dir in sorted(expense_reports_dir.iterdir()):
        if not account_dir.is_dir():
            continue

        for doctype_dir in sorted(account_dir.iterdir()):
            if not doctype_dir.is_dir():
                continue

            account_id = aliases.get(account_dir.name, account_dir.name)
            registry_key = f"{account_id}/{doctype_dir.name}"
            parser_cls = registry.get(registry_key)

            if parser_cls is None:
                print(f"Warning: no parser registered for {registry_key!r}, skipping")
                continue

            parser = parser_cls()

            for pdf_path in sorted(doctype_dir.iterdir()):
                if pdf_path.suffix.lower() != ".pdf":
                    continue

                transactions = parser.parse(pdf_path)
                warn_about_identical_transactions(transactions, pdf_path.name)
                new_count = sum(1 for txn in transactions if repo.insert(txn))
                total_new += new_count
                print(f"{pdf_path.name}: {len(transactions)} parsed, {new_count} new")

    return total_new


def main() -> None:
    arg_parser = argparse.ArgumentParser(
        description="Ingest bank/card statement PDFs into the transaction database."
    )
    arg_parser.add_argument(
        "--db-path",
        default=DEFAULT_DB_PATH,
        help=f"Path to the SQLite database file (default: {DEFAULT_DB_PATH})",
    )
    arg_parser.add_argument(
        "--expense-reports-dir",
        default=DEFAULT_EXPENSE_REPORTS_DIR,
        help=f"Path to the folder containing statement PDFs (default: {DEFAULT_EXPENSE_REPORTS_DIR})",
    )
    args = arg_parser.parse_args()

    repo = TransactionRepository(args.db_path)
    added = ingest_all(Path(args.expense_reports_dir), repo)
    result = auto_categorize(repo)
    print(
        f"\n{added} new transaction(s). Categorized {result.income} income and "
        f"{result.from_rules} from your merchant rules; suggested a category for {result.suggested}."
    )
    if result.needs_review:
        print(
            f"{result.needs_review} transaction(s) waiting for review: open the dashboard's Review "
            f"screen, or run python3 -m expense_analyser.categorization"
        )


if __name__ == "__main__":
    main()