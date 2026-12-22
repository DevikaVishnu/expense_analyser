"""expense-analyser: one non-interactive command line, for scripts and AI agents.

Every command prints exactly one JSON object on stdout and never waits
for input. Exit codes: 0 success, 1 error (nothing done, or nothing
more than the error says), 2 import finished but some statements
couldn't be read.

Data directory: every command needs one, from --data-dir or the
EXPENSE_ANALYSER_DATA_DIR environment variable. It holds the same files
the repo uses: expense_reports/ (statement PDFs), expenses.db and
reports/. Nothing is ever read or written outside it.

Privacy defaults: output contains counts, totals and category names,
never merchant names, transaction descriptions or statement text.
--details (import, review) adds those, for when the user has agreed to
show them. Suggested categories are never confirmed without an explicit
decision: confirm needs either a category per merchant, or a token from
the detailed review list the user was shown.

The dashboard and the older `python -m expense_analyser.<module>`
commands are unchanged; this is another way in, over the same code.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import socket
import sqlite3
import sys
import tomllib
from pathlib import Path

from expense_analyser import __version__, taxonomy
from expense_analyser.categorization import (
    INCOME_CATEGORY,
    MerchantGroup,
    _known_categories,
    _resolve_category,
    auto_categorize,
    confirm_category,
    review_groups,
)
from expense_analyser.ingest import ALIASES_FILE, hide_statement_text, ingest_statements, load_folder_aliases
from expense_analyser.parsers.registry import PARSER_REGISTRY
from expense_analyser.reporting import (
    _monthly_breakdown,
    _monthly_outflows,
    _regular_rows_by_month,
    _report_months,
    generate_reports,
)
from expense_analyser.storage import TransactionRepository
from expense_analyser.taxonomy_migration import MigrationError
from expense_analyser.taxonomy_migration import run as run_migration

DATA_DIR_ENV = "EXPENSE_ANALYSER_DATA_DIR"
STATEMENTS_DIR = "expense_reports"
DB_FILE = "expenses.db"
REPORTS_DIR = "reports"
DASHBOARD_HOST = "127.0.0.1"  # never exposed beyond this computer

EXIT_OK, EXIT_ERROR, EXIT_PARTIAL = 0, 1, 2

AMOUNTS_NOTE = "Amounts are integer cents (USD). Money out is negative, money in is positive."
DETAILS_NOTE = (
    "Merchant names and statement text were left out. Re-run with --details only if the user agrees to "
    "share them, or review in the local dashboard (expense-analyser dashboard)."
)
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class CliError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class JsonArgumentParser(argparse.ArgumentParser):
    """Usage errors become the same JSON error as everything else."""

    def error(self, message: str):
        raise CliError("usage", f"{message}. Run with --help for usage.")


@contextlib.contextmanager
def _quiet():
    """The shared code prints progress for the older commands, including
    transaction descriptions. Here everything goes through the JSON
    result instead, so that output is dropped."""
    with contextlib.redirect_stdout(io.StringIO()):
        yield


# --- the data directory ---


def _data_dir(args: argparse.Namespace) -> Path:
    raw = getattr(args, "data_dir", None) or os.environ.get(DATA_DIR_ENV)
    if not raw:
        raise CliError(
            "no_data_dir",
            f"No data directory. Pass --data-dir DIR or set {DATA_DIR_ENV}. "
            f"Run `expense-analyser --data-dir DIR init` to create one.",
        )
    return Path(raw).expanduser().resolve()


def _require_initialized(root: Path) -> None:
    if not root.is_dir():
        raise CliError("data_dir_not_found", f"Data directory not found: {root}. Run init to create it.")
    if not (root / STATEMENTS_DIR).is_dir():
        raise CliError(
            "not_initialized",
            f"{root} has no {STATEMENTS_DIR}/ folder. Run `expense-analyser --data-dir {root} init` first.",
        )


def _open_existing_db(root: Path) -> TransactionRepository:
    """Opens the database, refusing to create one: only import does that,
    so a mistyped path can't produce empty reports."""
    _require_initialized(root)
    db = root / DB_FILE
    if not db.is_file():
        raise CliError("no_database", f"No database at {db} yet. Run import first.")
    try:
        return TransactionRepository(str(db))
    except sqlite3.Error as e:
        raise CliError("database_error", f"Couldn't open {db}: {e}")


# --- commands ---


def cmd_init(args: argparse.Namespace, root: Path) -> dict:
    statements = root / STATEMENTS_DIR
    statements.mkdir(parents=True, exist_ok=True)
    for folder in PARSER_REGISTRY:
        (statements / folder).mkdir(parents=True, exist_ok=True)
    return {
        "statements_dir": str(statements),
        "statement_folders": [str(statements / folder) for folder in PARSER_REGISTRY],
        "database": str(root / DB_FILE),
        "database_exists": (root / DB_FILE).is_file(),
        "next_step": "Put statement PDFs in the matching statement folder, then run import.",
    }


def cmd_status(args: argparse.Namespace, root: Path) -> dict:
    if not root.is_dir():
        raise CliError("data_dir_not_found", f"Data directory not found: {root}. Run init to create it.")
    statements = root / STATEMENTS_DIR
    result: dict = {
        "initialized": statements.is_dir(),
        "database_exists": (root / DB_FILE).is_file(),
        "supported_formats": [
            {"folder": folder, "parser": parser.__name__} for folder, parser in PARSER_REGISTRY.items()
        ],
    }

    if statements.is_dir():
        try:
            aliases = load_folder_aliases(statements)
        except tomllib.TOMLDecodeError as e:
            raise CliError("bad_aliases_file", f"{statements / ALIASES_FILE} isn't valid TOML: {e}")
        folders = []
        for account in sorted(p for p in statements.iterdir() if p.is_dir() and not p.name.startswith(".")):
            for doctype in sorted(p for p in account.iterdir() if p.is_dir() and not p.name.startswith(".")):
                key = f"{aliases.get(account.name, account.name)}/{doctype.name}"
                folders.append(
                    {
                        "folder": f"{account.name}/{doctype.name}",
                        "pdf_count": sum(1 for f in doctype.iterdir() if f.suffix.lower() == ".pdf"),
                        "parser": PARSER_REGISTRY[key].__name__ if key in PARSER_REGISTRY else None,
                    }
                )
        result["statement_folders"] = folders

    if result["database_exists"]:
        repo = _open_existing_db(root)
        transactions = repo.fetch_all()
        dates = sorted(t.transaction_date for t in transactions)
        legacy: dict[str, int] = {}
        for t in transactions:
            if t.category and taxonomy.is_legacy(t.category):
                legacy[t.category] = legacy.get(t.category, 0) + 1
        result.update(
            transactions=len(transactions),
            first_date=dates[0].isoformat() if dates else None,
            last_date=dates[-1].isoformat() if dates else None,
            needs_review=len(repo.fetch_needs_review()),
            taxonomy_version=repo.connection.execute("PRAGMA user_version").fetchone()[0],
        )
        if legacy:
            result["legacy_categories"] = [
                {"category": name, "transactions": n, "becomes": taxonomy.canonical(name)} for name, n in sorted(legacy.items())
            ]
            result["legacy_note"] = (
                "These older category names still report correctly. To rename them, preview "
                "`migrate-categories`, then run it with --apply if the user agrees."
            )
    return result


def cmd_import(args: argparse.Namespace, root: Path) -> dict:
    _require_initialized(root)
    db = root / DB_FILE
    try:
        with _quiet():
            repo = TransactionRepository(str(db))
            ingested = ingest_statements(root / STATEMENTS_DIR, repo, PARSER_REGISTRY)
            categorized = auto_categorize(repo)
    except tomllib.TOMLDecodeError as e:
        raise CliError("bad_aliases_file", f"{root / STATEMENTS_DIR / ALIASES_FILE} isn't valid TOML: {e}. Nothing was imported.")
    except sqlite3.Error as e:
        raise CliError(
            "database_error",
            f"Database problem with {db}: {e}. The statement being imported was rolled back; statements "
            "imported before it were kept, and re-running import is safe.",
        )

    def text(value: str) -> str:
        return value if args.details else hide_statement_text(value)

    warnings = []
    for w in ingested.warnings:
        entry = {"path": w.path, "message": w.message}
        if args.details and w.detail is not None:
            entry["detail"] = w.detail
        warnings.append(entry)

    result = {
        "ok": not ingested.failed,
        "status": "partial" if ingested.failed else "complete",
        "added": ingested.added,
        "statements_read": ingested.files_read,
        "failed": [{"path": f.path, "error": text(f.error)} for f in ingested.failed],
        "skipped": [{"path": s.path, "reason": s.reason} for s in ingested.skipped],
        "warnings": warnings,
        "categorized": {
            "income": categorized.income,
            "from_rules": categorized.from_rules,
            "suggested": categorized.suggested,
        },
        "needs_review": categorized.needs_review,
    }
    if ingested.failed:
        result["message"] = (
            "Some statements couldn't be read, and nothing from them was stored. The others were imported. "
            "Fix or remove the failed files and run import again; nothing will be duplicated."
        )
    if not args.details and any(w.detail for w in ingested.warnings):
        result["details_note"] = DETAILS_NOTE
    return result


def _group_id(group: MerchantGroup) -> str:
    """Stable for as long as the group holds the same transactions, so a
    decision can't land on a different set than the one reviewed."""
    ids = "\n".join(sorted(str(t.id) for t in group.transactions))
    return hashlib.sha256(ids.encode()).hexdigest()[:12]


def _review_token(groups: list[MerchantGroup]) -> str:
    """Fingerprint of every suggestion in the review list. Accepting all
    suggestions needs it, so it only works for the exact list shown."""
    pairs = sorted(f"{_group_id(g)}={g.suggestion.category}" for g in groups if g.suggestion is not None)
    return hashlib.sha256("\n".join(pairs).encode()).hexdigest()[:16]


def _pickable_categories(repo: TransactionRepository) -> list[str]:
    return [c for c in _known_categories(repo) if not taxonomy.is_group_only(c)]


def cmd_review(args: argparse.Namespace, root: Path) -> dict:
    repo = _open_existing_db(root)
    groups = review_groups(repo)
    suggested = [g for g in groups if g.suggestion is not None]
    by_category: dict[str, int] = {}
    for g in suggested:
        by_category[g.suggestion.category] = by_category.get(g.suggestion.category, 0) + 1

    result: dict = {
        "merchants_waiting": len(groups),
        "transactions_waiting": sum(len(g.transactions) for g in groups),
        "with_suggestion": len(suggested),
        "without_suggestion": len(groups) - len(suggested),
        "suggested_categories": dict(sorted(by_category.items())),
        "categories": _pickable_categories(repo),
        "details_included": args.details,
    }
    if not args.details:
        if groups:
            result["details_note"] = DETAILS_NOTE
        return result

    result["merchants"] = [
        {
            "id": _group_id(g),
            "merchant": g.label,
            "transactions": len(g.transactions),
            "total_cents": g.total,
            "suggestion": (
                {"category": g.suggestion.category, "confidence": g.suggestion.confidence, "reason": g.suggestion.reason}
                if g.suggestion
                else None
            ),
        }
        for g in groups
    ]
    result["review_token"] = _review_token(groups)
    result["amounts"] = AMOUNTS_NOTE
    return result


def cmd_confirm(args: argparse.Namespace, root: Path) -> dict:
    if not args.set and not args.accept_all_suggested:
        raise CliError("usage", "Nothing to confirm. Use --set ID=CATEGORY, or --accept-all-suggested --review-token TOKEN.")
    if args.accept_all_suggested and not args.review_token:
        raise CliError(
            "review_token_required",
            "--accept-all-suggested needs the --review-token from `review --details`, the list the user approved.",
        )

    repo = _open_existing_db(root)
    groups = review_groups(repo)
    by_id = {_group_id(g): g for g in groups}
    known = _pickable_categories(repo)

    # Check every decision before writing anything.
    decisions: dict[str, str] = {}
    for item in args.set or []:
        group_id, sep, category = item.partition("=")
        group_id, category = group_id.strip(), category.strip()
        if not sep or not group_id or not category:
            raise CliError("usage", f"--set needs ID=CATEGORY, got {item!r}.")
        if group_id in decisions:
            raise CliError("usage", f"Merchant {group_id} appears more than once.")
        if group_id not in by_id:
            raise CliError(
                "unknown_merchant",
                f"No merchant {group_id} in the current review list; it may have changed. Run review --details again.",
            )
        if taxonomy.is_group_only(category):
            members = [c.name for c in taxonomy.TAXONOMY if c.group == category]
            raise CliError("not_a_category", f"{category!r} is a group of categories ({', '.join(members)}), not a category.")
        resolved = _resolve_category(category, known)
        if resolved not in known and resolved != INCOME_CATEGORY and not args.allow_new_category:
            raise CliError(
                "unknown_category",
                f"{category!r} isn't an existing category. Pass --allow-new-category if the user wants to create it.",
            )
        decisions[group_id] = resolved

    if args.accept_all_suggested:
        if args.review_token != _review_token(groups):
            raise CliError(
                "review_changed",
                "The suggestions changed since that review list was shown. Run review --details again and "
                "get the user's approval for the new list.",
            )
        for group_id, group in by_id.items():
            if group.suggestion is not None and group_id not in decisions:
                decisions[group_id] = group.suggestion.category

    confirmed = sum(confirm_category(repo, by_id[gid].transactions, category) for gid, category in decisions.items())
    return {
        "confirmed_merchants": len(decisions),
        "confirmed_transactions": confirmed,
        "decisions": [{"id": gid, "category": category} for gid, category in decisions.items()],
        "needs_review": len(repo.fetch_needs_review()),
    }


def cmd_report(args: argparse.Namespace, root: Path) -> dict:
    if args.month and not MONTH.match(args.month):
        raise CliError("usage", f"--month must look like 2026-01, got {args.month!r}.")
    repo = _open_existing_db(root)
    expenditure, separate = _monthly_breakdown(repo)
    outflows = _monthly_outflows(repo)
    rows = _regular_rows_by_month(repo)
    months = _report_months(expenditure, separate, outflows)
    if args.month:
        months = [m for m in months if m == args.month]

    result: dict = {
        "amounts": AMOUNTS_NOTE,
        "rules": (
            "spending_cents is regular spending, broken down by group and then category. Left out of it: income, "
            "transfers between your own accounts, kept_separate (tuition, taxes, trips) and outflows (credit card "
            "payments and cash withdrawals, whose purchases aren't itemized in checking statements)."
        ),
        "months": [
            {
                "month": month,
                "spending_cents": expenditure.get(month, 0),
                "groups": _groups(rows.get(month, [])),
                "kept_separate": [
                    {"label": label, "total_cents": total} for label, total in separate.get(month, {}).items()
                ],
                "outflows": [
                    {"category": category, "total_cents": total} for category, total in outflows.get(month, {}).items()
                ],
            }
            for month in months
        ],
    }
    waiting = len(repo.fetch_needs_review())
    result["needs_review"] = waiting
    if waiting:
        result["review_note"] = (
            f"{waiting} transaction(s) are uncategorized or only suggested; totals include them as they stand."
        )
    if args.month and not months:
        result["message"] = f"No spending recorded for {args.month}."
    if args.csv:
        reports = root / REPORTS_DIR
        with _quiet():
            generate_reports(repo, reports)
        result["csv_files"] = [
            str(reports / name)
            for name in ("spend_by_category.csv", "spend_by_month.csv", "spend_by_month_and_category.csv")
        ]
    return result


def _groups(rows: list[tuple[str | None, int]]) -> list[dict]:
    """Regular spending rows as groups, each with its categories, largest
    spending first. A category outside the taxonomy (or Uncategorized) is
    a group of its own."""
    groups: dict[str, dict] = {}
    for category, total in rows:
        name = category or "Uncategorized"
        group = taxonomy.group_of(category) or name
        entry = groups.setdefault(group, {"group": group, "total_cents": 0, "categories": {}})
        entry["total_cents"] += total
        entry["categories"][name] = entry["categories"].get(name, 0) + total
    return [
        {
            "group": g["group"],
            "total_cents": g["total_cents"],
            "categories": [
                {"category": c, "total_cents": t} for c, t in sorted(g["categories"].items(), key=lambda item: item[1])
            ],
        }
        for g in sorted(groups.values(), key=lambda g: g["total_cents"])
    ]


def cmd_categories(args: argparse.Namespace, root: Path) -> dict:
    return taxonomy.as_dict() | {"note": "Categories describe what the money was for, not who was paid."}


def cmd_migrate_categories(args: argparse.Namespace, root: Path) -> dict:
    _require_initialized(root)
    try:
        return run_migration(root / DB_FILE, args.apply, args.merge_transit, args.map)
    except MigrationError as e:
        raise CliError(e.code, e.message)


def cmd_dashboard(args: argparse.Namespace, root: Path) -> dict | None:
    _require_initialized(root)
    with socket.socket() as probe:
        try:
            probe.bind((DASHBOARD_HOST, args.port))
        except OSError:
            raise CliError("port_in_use", f"Port {args.port} is in use. Pass --port with another number.")

    # api.py reads these when it's first imported, which uvicorn does below.
    os.environ["EXPENSE_DB_PATH"] = str(root / DB_FILE)
    os.environ["EXPENSE_REPORTS_DIR"] = str(root / STATEMENTS_DIR)
    import uvicorn

    _emit(
        {
            "ok": True,
            "command": "dashboard",
            "data_dir": str(root),
            "url": f"http://{DASHBOARD_HOST}:{args.port}/",
            "message": "Dashboard running on this computer only. It keeps running until stopped (Ctrl+C).",
        }
    )
    uvicorn.run("expense_analyser.api:app", host=DASHBOARD_HOST, port=args.port, log_level="warning")
    return None


COMMANDS = {
    "init": cmd_init,
    "status": cmd_status,
    "import": cmd_import,
    "review": cmd_review,
    "confirm": cmd_confirm,
    "report": cmd_report,
    "categories": cmd_categories,
    "migrate-categories": cmd_migrate_categories,
    "dashboard": cmd_dashboard,
}


def build_parser() -> JsonArgumentParser:
    parser = JsonArgumentParser(
        prog="expense-analyser",
        description="Analyse bank statement PDFs locally. Every command prints one JSON object.",
    )
    parser.add_argument("--version", action="version", version=f"expense-analyser {__version__}")
    data_dir_help = f"Data directory (or set {DATA_DIR_ENV})"
    parser.add_argument("--data-dir", help=data_dir_help)
    # Also accepted after the command name; SUPPRESS keeps it from
    # overwriting a value given before it.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", default=argparse.SUPPRESS, help=data_dir_help)

    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    sub.add_parser("init", parents=[common], help="Create the data directory and its statement folders")
    sub.add_parser("status", parents=[common], help="What's in the data directory; supported statement formats")

    p = sub.add_parser("import", parents=[common], help="Import new statement PDFs and categorize what it can")
    p.add_argument("--details", action="store_true", help="Include raw statement text in warnings and errors")

    p = sub.add_parser("review", parents=[common], help="What's waiting for review (counts only by default)")
    p.add_argument("--details", action="store_true", help="List merchants, totals and suggestions, with ids for confirm")

    p = sub.add_parser("confirm", parents=[common], help="Confirm categories the user decided on")
    p.add_argument("--set", action="append", metavar="ID=CATEGORY", help="Category for one merchant from review --details; repeatable")
    p.add_argument("--accept-all-suggested", action="store_true", help="Accept every suggestion in the reviewed list")
    p.add_argument("--review-token", help="The review_token of the list the user approved (needed with --accept-all-suggested)")
    p.add_argument("--allow-new-category", action="store_true", help="Allow categories that don't exist yet")

    p = sub.add_parser("report", parents=[common], help="Spending by month and category")
    p.add_argument("--month", help="Only this month, e.g. 2026-01")
    p.add_argument("--csv", action="store_true", help=f"Also write CSV files to {REPORTS_DIR}/ in the data directory")

    sub.add_parser("categories", parents=[common], help="The category taxonomy: groups, categories, definitions")

    p = sub.add_parser("migrate-categories", parents=[common], help="Rename older category names to the taxonomy (preview unless --apply)")
    p.add_argument("--apply", action="store_true", help="Back up the database, then migrate")
    p.add_argument("--merge-transit", action="store_true", help="Also merge Subway, LIRR, NJT, Bus and Amtrak into Public Transit")
    p.add_argument("--map", action="append", metavar="OLD=NEW", help="Add or override a rename; repeatable")

    p = sub.add_parser("dashboard", parents=[common], help="Start the local web dashboard (keeps running)")
    p.add_argument("--port", type=int, default=8000, help="Port on 127.0.0.1 (default: 8000)")
    return parser


def _emit(payload: dict) -> None:
    print(json.dumps(payload, indent=2), flush=True)


def main(argv: list[str] | None = None) -> int:
    command = None
    try:
        args = build_parser().parse_args(argv)
        command = args.command
        # The taxonomy is built in, so listing it needs no data directory.
        root = None if command == "categories" else _data_dir(args)
        result = COMMANDS[command](args, root)
        if result is None:  # dashboard already reported
            return EXIT_OK
        ok = result.pop("ok", True)
        where = {"data_dir": str(root)} if root else {}
        _emit({"ok": ok, "command": command, **where, **result})
        return EXIT_OK if ok else EXIT_PARTIAL
    except CliError as e:
        _emit({"ok": False, "command": command, "error": {"code": e.code, "message": e.message}})
        return EXIT_ERROR
    except Exception as e:  # never a bare traceback; statement text hidden
        message = f"{type(e).__name__}: {hide_statement_text(str(e))}"
        _emit({"ok": False, "command": command, "error": {"code": "internal_error", "message": message}})
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
