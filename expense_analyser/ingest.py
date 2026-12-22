import argparse
import re
import sqlite3
import sys
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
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


def identical_transaction_warnings(transactions: list[Transaction]) -> list[tuple[str, str]]:
    """(message, detail) per group of identical transactions. message
    leaves out the transaction itself; detail names it."""
    warnings = []
    for group in find_identical_transactions(transactions):
        txn = group[0]
        message = (
            f"{len(group)} identical transactions; only 1 will be stored. Check the statement and add the "
            f"missing {len(group) - 1} by hand if they're real."
        )
        detail = f"{txn.transaction_date} | {format_amount(txn.amount)} | {txn.description}"
        warnings.append((message, detail))
    return warnings


def warn_about_identical_transactions(transactions: list[Transaction], source_file: str) -> None:
    for group in find_identical_transactions(transactions):
        txn = group[0]
        print(
            f"Warning: {source_file}: {len(group)} identical transactions "
            f"({txn.transaction_date} | {format_amount(txn.amount)} | {txn.description}); "
            f"only 1 will be stored. Check the statement and add the missing "
            f"{len(group) - 1} by hand if they're real."
        )


@dataclass
class FileFailure:
    """A statement that couldn't be read. Nothing from it was stored."""
    path: str
    error: str


@dataclass
class SkippedItem:
    """Something in the statements folder that wasn't read, and why."""
    path: str
    reason: str


@dataclass
class FileWarning:
    """A statement that was read, but with something to check: a line
    that couldn't be parsed, a balance that doesn't add up, or identical
    transactions. message never contains text from the statement;
    detail does (the raw line or transaction), or is None."""
    path: str
    message: str
    detail: str | None = None


@dataclass
class IngestResult:
    added: int = 0
    files_read: int = 0
    failed: list[FileFailure] = field(default_factory=list)
    skipped: list[SkippedItem] = field(default_factory=list)
    warnings: list[FileWarning] = field(default_factory=list)


# Quoted text in parser warnings and errors is statement content: the
# raw line, or a value pulled from it.
_QUOTED = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")


def hide_statement_text(text: str) -> str:
    return _QUOTED.sub("[statement text hidden]", text)


class StatementImportError(Exception):
    """Raised by ingest_all when some statements couldn't be read. The
    readable ones were still stored."""

    def __init__(self, result: IngestResult):
        self.result = result
        super().__init__(describe_failures(result.failed))


def describe_failures(failures: list[FileFailure]) -> str:
    names = "; ".join(f"{f.path} ({f.error})" for f in failures)
    return (
        f"{len(failures)} statement(s) couldn't be read, and nothing from them was stored: {names}. "
        "Fix or remove them and import again; statements already imported won't be duplicated."
    )


def _is_hidden(path: Path) -> bool:
    # .DS_Store, and the ._name.pdf files macOS leaves on external drives
    return path.name.startswith(".")


def ingest_statements(
    expense_reports_dir: Path,
    repo: TransactionRepository,
    registry: dict[str, type[StatementParser]] = PARSER_REGISTRY,
) -> IngestResult:
    """Parse every statement under expense_reports_dir and store new
    transactions.

    Each statement is all-or-nothing: if it can't be parsed, nothing
    from it is stored and it's listed in result.failed, and the import
    carries on with the next one. Re-running after fixing it is safe,
    since duplicates are skipped. A database error stops the import
    (after rolling back the statement in progress), since it would
    likely fail the same way for every remaining file.
    """
    result = IngestResult()
    aliases = load_folder_aliases(expense_reports_dir)

    def relative(path: Path) -> str:
        return str(path.relative_to(expense_reports_dir))

    def skip(path: Path, reason: str) -> None:
        result.skipped.append(SkippedItem(relative(path), reason))
        print(f"Warning: skipped {relative(path)}: {reason}")

    for account_dir in sorted(expense_reports_dir.iterdir()):
        if _is_hidden(account_dir):
            continue
        if not account_dir.is_dir():
            if account_dir.suffix.lower() == ".pdf":
                skip(account_dir, "not inside an <account>/<statement type> folder")
            continue

        for doctype_dir in sorted(account_dir.iterdir()):
            if _is_hidden(doctype_dir):
                continue
            if not doctype_dir.is_dir():
                if doctype_dir.suffix.lower() == ".pdf":
                    skip(doctype_dir, "not inside a statement type folder")
                continue

            account_id = aliases.get(account_dir.name, account_dir.name)
            registry_key = f"{account_id}/{doctype_dir.name}"
            parser_cls = registry.get(registry_key)

            if parser_cls is None:
                skip(doctype_dir, f"no parser registered for {registry_key!r}")
                continue

            parser = parser_cls()

            for pdf_path in sorted(doctype_dir.iterdir()):
                if _is_hidden(pdf_path):
                    continue
                if pdf_path.is_dir():
                    skip(pdf_path, "folders inside a statement type folder aren't read")
                    continue
                if pdf_path.suffix.lower() != ".pdf":
                    continue

                try:
                    transactions, parser_warnings = parser.parse_with_warnings(pdf_path)
                except Exception as e:  # any parser or PDF-library failure: skip this file, keep going
                    failure = FileFailure(relative(pdf_path), f"{type(e).__name__}: {e}")
                    result.failed.append(failure)
                    print(f"Error: {failure.path}: couldn't read it ({failure.error}). Nothing from it was stored.")
                    continue

                for warning in parser_warnings:
                    print(f"Warning: {pdf_path.name}: {warning}")
                    result.warnings.append(FileWarning(relative(pdf_path), hide_statement_text(warning), warning))
                warn_about_identical_transactions(transactions, pdf_path.name)
                for message, detail in identical_transaction_warnings(transactions):
                    result.warnings.append(FileWarning(relative(pdf_path), message, detail))
                new_count = repo.insert_many(transactions)
                result.added += new_count
                result.files_read += 1
                print(f"{pdf_path.name}: {len(transactions)} parsed, {new_count} new")

    return result


def ingest_all(
    expense_reports_dir: Path,
    repo: TransactionRepository,
    registry: dict[str, type[StatementParser]] = PARSER_REGISTRY,
) -> int:
    """Parse every statement under expense_reports_dir and store new
    transactions. Returns how many were new.

    Kept for existing callers. Readable statements are stored even when
    others fail, but failures still raise (StatementImportError, after
    every file has been tried) so they can't be missed. Use
    ingest_statements for the full result instead."""
    result = ingest_statements(expense_reports_dir, repo, registry)
    if result.failed:
        raise StatementImportError(result)
    return result.added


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
    sys.exit(run(Path(args.expense_reports_dir), Path(args.db_path)))


def run(expense_reports_dir: Path, db_path: Path) -> int:
    """The import command. Returns the exit code: 0 when every statement
    was read, 1 when nothing could be imported (bad folder or database),
    2 when some statements were read but others failed."""
    if not expense_reports_dir.is_dir():
        print(f"Error: statements folder not found: {expense_reports_dir}", file=sys.stderr)
        return 1
    if not db_path.parent.is_dir():
        print(f"Error: the database's folder doesn't exist: {db_path.parent}", file=sys.stderr)
        return 1

    try:
        repo = TransactionRepository(str(db_path))
        result = ingest_statements(expense_reports_dir, repo)
        categorized = auto_categorize(repo)
    except tomllib.TOMLDecodeError as e:
        print(f"Error: {expense_reports_dir / ALIASES_FILE} isn't valid TOML: {e}. Nothing was imported.", file=sys.stderr)
        return 1
    except sqlite3.Error as e:
        print(
            f"Error: database problem with {db_path}: {e}. The statement being imported was rolled back; "
            "statements imported before it were kept, and re-running is safe.",
            file=sys.stderr,
        )
        return 1

    print(
        f"\n{result.added} new transaction(s) from {result.files_read} statement(s). Categorized {categorized.income} "
        f"income and {categorized.from_rules} from your merchant rules; suggested a category for {categorized.suggested}."
    )
    if categorized.needs_review:
        print(
            f"{categorized.needs_review} transaction(s) waiting for review: open the dashboard's Review "
            f"screen, or run python3 -m expense_analyser.categorization"
        )
    if result.failed:
        print(f"\n{describe_failures(result.failed)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    main()
