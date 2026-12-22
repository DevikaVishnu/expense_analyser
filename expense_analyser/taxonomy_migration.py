"""Move an existing database's category names to the current taxonomy.

Opt-in, and a preview unless applied:

    expense-analyser --data-dir DIR migrate-categories            # preview
    expense-analyser --data-dir DIR migrate-categories --apply    # back up, then migrate
    python -m expense_analyser.taxonomy_migration --db-path expenses.db [--apply]

What it changes: transactions.category and merchant_rules.category, from
legacy names (taxonomy.LEGACY_RENAMES) to their current names. The older
transit categories (Subway, LIRR...) are merged into Public Transit only
with --merge-transit, since that loses the breakdown by mode. --map
OLD=NEW adds or overrides a rename, e.g. for a category the user made up.

What it never changes: whether a category is confirmed or only
suggested, trip associations, amounts, dates, or categories it has no
mapping for.

Safeguards, in order: a mapping that would change how a category counts
(its kind) is refused; the database is copied to
expenses.backup-<date>-before-taxonomy.db; every change runs in one
SQLite transaction; each month's totals per kind (regular, kept
separate, trips, outflows, income, transfers), the number of
transactions, trip links and merchant rules are compared before and
after, and any difference rolls the whole migration back. Running it
again finds nothing to change and does nothing, without another backup.
"""

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from expense_analyser import taxonomy
from expense_analyser.reporting import NOT_SPENDING, spending_kind
from expense_analyser.storage import TransactionRepository


class MigrationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Rename:
    old: str
    new: str
    transactions: int
    merchant_rules: int
    reason: str


@dataclass
class Plan:
    renames: list[Rename] = field(default_factory=list)
    # Transit detail left as it is (no --merge-transit): (name, transactions).
    kept_transit: list[dict] = field(default_factory=list)
    # Categories outside the taxonomy with no mapping: left as they are.
    kept_custom: list[dict] = field(default_factory=list)
    taxonomy_version: int = taxonomy.TAXONOMY_VERSION
    database_version: int = 0

    @property
    def changes_transactions(self) -> int:
        return sum(r.transactions for r in self.renames)

    @property
    def changes_rules(self) -> int:
        return sum(r.merchant_rules for r in self.renames)


def parse_maps(items: list[str] | None) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for item in items or []:
        old, sep, new = item.partition("=")
        old, new = old.strip(), new.strip()
        if not sep or not old or not new:
            raise MigrationError("usage", f"--map needs OLD=NEW, got {item!r}.")
        mapping[old] = new
    return mapping


def _counts(conn: sqlite3.Connection, table: str) -> dict[str, int]:
    return dict(conn.execute(f"SELECT category, COUNT(*) FROM {table} WHERE category IS NOT NULL GROUP BY category"))


def plan_migration(conn: sqlite3.Connection, merge_transit: bool = False, extra: dict[str, str] | None = None) -> Plan:
    txn_counts = _counts(conn, "transactions")
    rule_counts = _counts(conn, "merchant_rules")
    in_use = sorted(set(txn_counts) | set(rule_counts))

    mapping: dict[str, tuple[str, str]] = {old: (new, "renamed in the taxonomy") for old, new in taxonomy.LEGACY_RENAMES.items()}
    if merge_transit:
        mapping.update({old: (new, "transit detail merged (--merge-transit)") for old, new in taxonomy.TRANSIT_DETAIL.items()})
    for old, new in (extra or {}).items():
        if new not in taxonomy.BY_NAME:
            raise MigrationError("unknown_category", f"--map {old}={new}: {new!r} isn't a taxonomy category.")
        if old not in in_use:
            raise MigrationError("unknown_category", f"--map {old}={new}: no transactions or rules use {old!r}.")
        mapping[old] = (new, "your mapping (--map)")

    plan = Plan(database_version=conn.execute("PRAGMA user_version").fetchone()[0])
    for name in in_use:
        if name in mapping and mapping[name][0] != name:
            new, reason = mapping[name]
            if taxonomy.kind_of(name) != taxonomy.kind_of(new):
                raise MigrationError(
                    "kind_change",
                    f"{name!r} counts as {taxonomy.kind_of(name)} but {new!r} counts as {taxonomy.kind_of(new)}; "
                    "renaming it would change your totals, so it's refused. Recategorize those transactions instead.",
                )
            plan.renames.append(Rename(name, new, txn_counts.get(name, 0), rule_counts.get(name, 0), reason))
        elif name in taxonomy.TRANSIT_DETAIL:
            plan.kept_transit.append({"category": name, "transactions": txn_counts.get(name, 0)})
        elif name not in taxonomy.BY_NAME:
            plan.kept_custom.append({"category": name, "transactions": txn_counts.get(name, 0)})
    return plan


def _snapshot(conn: sqlite3.Connection) -> dict:
    """What must not change: per month, the total of each way money is
    counted, plus row counts and trip links."""
    totals: dict[str, int] = {}
    rows = conn.execute(
        """
        SELECT strftime('%Y-%m', transaction_date), category, trip_id, SUM(amount)
        FROM transactions GROUP BY 1, 2, 3
        """
    )
    for month, category, trip_id, amount in rows:
        bucket = spending_kind(category, trip_id)
        if bucket == NOT_SPENDING:
            bucket = taxonomy.kind_of(category)  # income or transfer
        if bucket == "trip":
            bucket = f"trip:{trip_id}"
        key = f"{month} {bucket}"
        totals[key] = totals.get(key, 0) + amount
    return {
        "totals": totals,
        "transactions": conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0],
        "trip_links": conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(trip_id), 0) FROM transactions WHERE trip_id IS NOT NULL"
        ).fetchone(),
        "merchant_rules": conn.execute("SELECT COUNT(*) FROM merchant_rules").fetchone()[0],
        "statuses": dict(conn.execute("SELECT COALESCE(category_status, ''), COUNT(*) FROM transactions GROUP BY 1")),
    }


def _backup_path(db_path: Path) -> Path:
    stem = f"{db_path.stem}.backup-{date.today().isoformat()}-before-taxonomy"
    candidate = db_path.with_name(f"{stem}.db")
    n = 2
    while candidate.exists():
        candidate = db_path.with_name(f"{stem}-{n}.db")
        n += 1
    return candidate


def apply_migration(repo: TransactionRepository, db_path: Path, plan: Plan) -> dict:
    conn = repo.connection
    if not plan.renames:
        if plan.database_version < taxonomy.TAXONOMY_VERSION:
            with conn:
                conn.execute(f"PRAGMA user_version = {taxonomy.TAXONOMY_VERSION}")
        return {"applied": False, "message": "Nothing to change; already on the current taxonomy.", "backup": None}

    conn.commit()  # nothing pending from opening the database
    backup = _backup_path(db_path)
    target = sqlite3.connect(backup)
    try:
        conn.backup(target)  # consistent copy, even of a database in use
    finally:
        target.close()

    conn.execute("BEGIN IMMEDIATE")
    try:
        before = _snapshot(conn)
        for rename in plan.renames:
            conn.execute("UPDATE transactions SET category = ? WHERE category = ?", (rename.new, rename.old))
            conn.execute("UPDATE merchant_rules SET category = ? WHERE category = ?", (rename.new, rename.old))
        after = _snapshot(conn)
        if before != after:
            differing = sorted(k for k in set(before["totals"]) | set(after["totals"]) if before["totals"].get(k) != after["totals"].get(k))
            raise MigrationError(
                "verification_failed",
                "Totals would change ("
                + (", ".join(differing[:5]) or "row counts")
                + "), so nothing was changed. The backup is at "
                + str(backup),
            )
        conn.execute(f"PRAGMA user_version = {taxonomy.TAXONOMY_VERSION}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise

    return {
        "applied": True,
        "backup": str(backup),
        "changed_transactions": plan.changes_transactions,
        "changed_merchant_rules": plan.changes_rules,
        "verified": {
            "month_totals_compared": len(before["totals"]),
            "transactions": before["transactions"],
            "trip_links": before["trip_links"][0],
            "merchant_rules": before["merchant_rules"],
        },
    }


def describe(plan: Plan) -> dict:
    return {
        "renames": [asdict(r) for r in plan.renames],
        "changes": {"transactions": plan.changes_transactions, "merchant_rules": plan.changes_rules},
        "kept_transit": plan.kept_transit,
        "kept_custom": plan.kept_custom,
        "database_taxonomy_version": plan.database_version,
        "taxonomy_version": plan.taxonomy_version,
        "safeguards": (
            "Applying backs up the database first, runs in one transaction, and rolls back if any month's totals, "
            "transaction count, trip links or merchant rules would change. Confirmed/suggested status is kept."
        ),
    }


def run(db_path: Path, apply: bool, merge_transit: bool, maps: list[str] | None) -> dict:
    """Shared by the CLI and this module's own command line."""
    if not db_path.is_file():
        raise MigrationError("no_database", f"No database at {db_path}.")
    try:
        repo = TransactionRepository(str(db_path))
    except sqlite3.Error as e:
        raise MigrationError("database_error", f"Couldn't open {db_path}: {e}")
    try:
        plan = plan_migration(repo.connection, merge_transit, parse_maps(maps))
        result = {"preview": not apply, **describe(plan)}
        if apply:
            result.update(apply_migration(repo, db_path, plan))
        elif plan.kept_transit and not merge_transit:
            result["transit_note"] = "Transit detail is kept. Add --merge-transit to merge it into Public Transit."
        return result
    finally:
        repo.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Move category names to the current taxonomy (preview unless --apply).")
    parser.add_argument("--db-path", default="expenses.db")
    parser.add_argument("--apply", action="store_true", help="Back up, then migrate")
    parser.add_argument("--merge-transit", action="store_true", help="Also merge Subway, LIRR, NJT, Bus and Amtrak into Public Transit")
    parser.add_argument("--map", action="append", metavar="OLD=NEW", help="Add or override a rename; repeatable")
    args = parser.parse_args()
    try:
        result = {"ok": True, **run(Path(args.db_path), args.apply, args.merge_transit, args.map)}
        code = 0
    except MigrationError as e:
        result, code = {"ok": False, "error": {"code": e.code, "message": e.message}}, 1
    print(json.dumps(result, indent=2))
    sys.exit(code)


if __name__ == "__main__":
    main()
