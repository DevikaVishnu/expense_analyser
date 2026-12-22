import sqlite3
from datetime import date, datetime
from uuid import UUID

from expense_analyser.models import Transaction
from expense_analyser.taxonomy import TAXONOMY_VERSION

SUGGESTED = "suggested"
CONFIRMED = "confirmed"


class TransactionRepository:
    def __init__(self, db_path: str):
        # check_same_thread=False since TestClient hits this from a
        # different thread than the one that created the repo. Fine —
        # each CLI run gets its own repo instance, and the API's repo
        # (one shared instance for the app's lifetime, see api.py's
        # lifespan) only ever gets used from FastAPI's request-handling
        # thread(s), never concurrently with the thread that created it.
        self.connection = sqlite3.connect(db_path, check_same_thread=False)
        is_new = self.connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'transactions'").fetchone() is None
        self._create_tables()
        if is_new:
            # A new database starts on the current category taxonomy, so
            # it never needs `migrate-categories`.
            self.connection.execute(f"PRAGMA user_version = {TAXONOMY_VERSION}")

    def _create_tables(self) -> None:
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                transaction_date TEXT NOT NULL,
                description TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                category TEXT,
                balance INTEGER,
                source_file TEXT NOT NULL,
                dedup_hash TEXT NOT NULL UNIQUE,
                ingested_at TEXT NOT NULL
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS merchant_rules (
                normalized_description TEXT PRIMARY KEY,
                category TEXT NOT NULL
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL
            )
            """
        )
        self._add_category_status_column()
        self._add_trip_id_column()
        self.connection.commit()

    def _add_trip_id_column(self) -> None:
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(transactions)")}
        if "trip_id" not in columns:
            self.connection.execute("ALTER TABLE transactions ADD COLUMN trip_id INTEGER REFERENCES trips(id)")

    def _add_category_status_column(self) -> None:
        """Upgrade databases created before category_status existed.
        Everything categorized back then was decided by a person, so it
        counts as confirmed."""
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(transactions)")}
        if "category_status" in columns:
            return
        self.connection.execute("ALTER TABLE transactions ADD COLUMN category_status TEXT")
        self.connection.execute(
            "UPDATE transactions SET category_status = ? WHERE category IS NOT NULL", (CONFIRMED,)
        )

    def insert(self, txn: Transaction) -> bool:
        inserted = self._insert_row(txn)
        self.connection.commit()
        return inserted

    def insert_many(self, transactions: list[Transaction]) -> int:
        """Insert one statement's transactions all-or-nothing: if any row
        fails, none of them are kept, so a statement is never half
        imported. Returns how many were new (duplicates are skipped, as
        with insert)."""
        with self.connection:  # commits on success, rolls back on any exception
            return sum(self._insert_row(txn) for txn in transactions)

    def _insert_row(self, txn: Transaction) -> bool:
        cursor = self.connection.execute(
            """
            INSERT OR IGNORE INTO transactions (
                id, account_id, transaction_date, description, amount,
                currency, category, category_status, balance, source_file,
                dedup_hash, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(txn.id),
                txn.account_id,
                txn.transaction_date.isoformat(),
                txn.description,
                txn.amount,
                txn.currency,
                txn.category,
                txn.category_status or (CONFIRMED if txn.category else None),
                txn.balance,
                txn.source_file,
                txn.dedup_hash,
                txn.ingested_at.isoformat(),
            ),
        )
        return cursor.rowcount > 0

    def fetch_all(self) -> list[Transaction]:
        return self._fetch("SELECT * FROM transactions")

    def fetch_uncategorized(self) -> list[Transaction]:
        return self._fetch("SELECT * FROM transactions WHERE category IS NULL")

    def fetch_needs_review(self) -> list[Transaction]:
        """Uncategorized, or categorized by a suggestion nobody has
        checked yet."""
        return self._fetch(
            "SELECT * FROM transactions WHERE category IS NULL OR category_status = ? ORDER BY transaction_date",
            (SUGGESTED,),
        )

    def search_by_description(self, search_term: str) -> list[Transaction]:
        return self._fetch(
            "SELECT * FROM transactions WHERE description LIKE ?",
            (f"%{search_term}%",),
        )

    def fetch_by_month(self, month: str) -> list[Transaction]:
        return self._fetch(
            "SELECT * FROM transactions WHERE strftime('%Y-%m', transaction_date) = ? ORDER BY transaction_date",
            (month,),
        )

    def get_by_id(self, transaction_id: UUID) -> Transaction | None:
        results = self._fetch("SELECT * FROM transactions WHERE id = ?", (str(transaction_id),))
        return results[0] if results else None

    def fetch_by_category(self, category: str) -> list[Transaction]:
        # COLLATE NOCASE so "contoso bank" still matches rows stored
        # as "Contoso Bank".
        return self._fetch(
            "SELECT * FROM transactions WHERE category = ? COLLATE NOCASE ORDER BY transaction_date",
            (category,),
        )

    def get_all_categories(self) -> list[str]:
        cursor = self.connection.execute(
            "SELECT DISTINCT category FROM transactions WHERE category IS NOT NULL ORDER BY category"
        )
        return [row[0] for row in cursor.fetchall()]

    def _fetch(self, query: str, params: tuple = ()) -> list[Transaction]:
        cursor = self.connection.execute(query, params)
        columns = [col[0] for col in cursor.description]
        return [self._row_to_transaction(dict(zip(columns, row))) for row in cursor.fetchall()]

    def update_category(self, transaction_id: UUID, category: str) -> None:
        """A decided category: by the user, or by one of their rules."""
        self.connection.execute(
            "UPDATE transactions SET category = ?, category_status = ? WHERE id = ?",
            (category, CONFIRMED, str(transaction_id)),
        )
        self.connection.commit()

    def suggest_category(self, transaction_id: UUID, category: str) -> None:
        """A guess: counted in reports right away, but listed for review
        until confirmed."""
        self.connection.execute(
            "UPDATE transactions SET category = ?, category_status = ? WHERE id = ?",
            (category, SUGGESTED, str(transaction_id)),
        )
        self.connection.commit()

    def spend_by_category(self) -> list[tuple[str | None, int]]:
        cursor = self.connection.execute(
            "SELECT category, SUM(amount) FROM transactions GROUP BY category ORDER BY SUM(amount) ASC"
        )
        return cursor.fetchall()

    def spend_by_month(self) -> list[tuple[str, int]]:
        cursor = self.connection.execute(
            """
            SELECT strftime('%Y-%m', transaction_date) AS month, SUM(amount)
            FROM transactions
            GROUP BY month
            ORDER BY month
            """
        )
        return cursor.fetchall()

    def spend_by_month_and_category(self) -> list[tuple[str, str | None, int]]:
        cursor = self.connection.execute(
            """
            SELECT strftime('%Y-%m', transaction_date) AS month, category, SUM(amount)
            FROM transactions
            GROUP BY month, category
            ORDER BY month, SUM(amount) ASC
            """
        )
        return cursor.fetchall()

    def spend_by_month_category_and_trip(self) -> list[tuple[str, str | None, str | None, int]]:
        """(month, category, trip name or None, total). Trip spending is
        split out so reports can keep it apart from regular spending."""
        cursor = self.connection.execute(
            """
            SELECT strftime('%Y-%m', t.transaction_date) AS month, t.category, trips.name, SUM(t.amount)
            FROM transactions t LEFT JOIN trips ON trips.id = t.trip_id
            GROUP BY month, t.category, trips.name
            ORDER BY month, SUM(t.amount) ASC
            """
        )
        return cursor.fetchall()

    def spend_by_category_for_month(self, month: str) -> list[tuple[str | None, int]]:
        """Regular spending only: trip transactions are left out."""
        cursor = self.connection.execute(
            """
            SELECT category, SUM(amount)
            FROM transactions
            WHERE strftime('%Y-%m', transaction_date) = ? AND trip_id IS NULL
            GROUP BY category
            ORDER BY SUM(amount) ASC
            """,
            (month,),
        )
        return cursor.fetchall()

    def get_merchant_rule(self, normalized_description: str) -> str | None:
        cursor = self.connection.execute(
            "SELECT category FROM merchant_rules WHERE normalized_description = ?",
            (normalized_description,),
        )
        row = cursor.fetchone()
        return row[0] if row else None

    def get_all_merchant_rules(self) -> dict[str, str]:
        cursor = self.connection.execute("SELECT normalized_description, category FROM merchant_rules")
        return dict(cursor.fetchall())

    def set_merchant_rule(self, normalized_description: str, category: str) -> None:
        self.connection.execute(
            """
            INSERT INTO merchant_rules (normalized_description, category)
            VALUES (?, ?)
            ON CONFLICT(normalized_description) DO UPDATE SET category = excluded.category
            """,
            (normalized_description, category),
        )
        self.connection.commit()

    @staticmethod
    def _row_to_transaction(row: dict) -> Transaction:
        return Transaction(
            id=UUID(row["id"]),
            account_id=row["account_id"],
            transaction_date=date.fromisoformat(row["transaction_date"]),
            description=row["description"],
            amount=row["amount"],
            currency=row["currency"],
            category=row["category"],
            category_status=row.get("category_status"),
            trip_id=row.get("trip_id"),
            balance=row["balance"],
            source_file=row["source_file"],
            dedup_hash=row["dedup_hash"],
            ingested_at=datetime.fromisoformat(row["ingested_at"]),
        )

    # ---- trips ----

    def create_trip(self, name: str, start_date: date, end_date: date, transaction_ids: list[UUID]) -> int:
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO trips (name, start_date, end_date) VALUES (?, ?, ?)",
                (name, start_date.isoformat(), end_date.isoformat()),
            )
            trip_id = cursor.lastrowid
            self.connection.executemany(
                "UPDATE transactions SET trip_id = ? WHERE id = ?",
                [(trip_id, str(tid)) for tid in transaction_ids],
            )
        return trip_id

    def list_trips(self) -> list[dict]:
        cursor = self.connection.execute(
            """
            SELECT trips.id, trips.name, trips.start_date, trips.end_date,
                   COALESCE(SUM(t.amount), 0), COUNT(t.id)
            FROM trips LEFT JOIN transactions t ON t.trip_id = trips.id
            GROUP BY trips.id ORDER BY trips.start_date DESC
            """
        )
        return [
            dict(id=r[0], name=r[1], start_date=r[2], end_date=r[3], total=r[4], transaction_count=r[5])
            for r in cursor.fetchall()
        ]

    def get_trip(self, trip_id: int) -> dict | None:
        return next((t for t in self.list_trips() if t["id"] == trip_id), None)

    def fetch_by_trip(self, trip_id: int) -> list[Transaction]:
        return self._fetch("SELECT * FROM transactions WHERE trip_id = ? ORDER BY transaction_date", (trip_id,))

    def fetch_posted_between(self, start: date, end: date) -> list[Transaction]:
        return self._fetch(
            "SELECT * FROM transactions WHERE transaction_date BETWEEN ? AND ? ORDER BY transaction_date",
            (start.isoformat(), end.isoformat()),
        )

    def set_trip(self, transaction_ids: list[UUID], trip_id: int | None) -> None:
        with self.connection:
            self.connection.executemany(
                "UPDATE transactions SET trip_id = ? WHERE id = ?", [(trip_id, str(tid)) for tid in transaction_ids]
            )

    def delete_trip(self, trip_id: int) -> None:
        """Deletes the trip; its transactions go back to regular spending."""
        with self.connection:
            self.connection.execute("UPDATE transactions SET trip_id = NULL WHERE trip_id = ?", (trip_id,))
            self.connection.execute("DELETE FROM trips WHERE id = ?", (trip_id,))

    def close(self) -> None:
        self.connection.close()
