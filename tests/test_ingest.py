from datetime import date
from pathlib import Path

from expense_analyser.ingest import find_identical_transactions, ingest_all
from expense_analyser.models import Transaction
from expense_analyser.parsers.base import StatementParser
from expense_analyser.storage import TransactionRepository


class FakeParser(StatementParser):
    account_id = "FakeAccount"
    statement_type = "checking"

    def parse(self, pdf_path: Path) -> list[Transaction]:
        return [
            Transaction(
                account_id=self.account_id,
                transaction_date=date(2025, 1, 1),
                description="Fake transaction",
                amount=-500,
                currency="USD",
                source_file=pdf_path.name,
            )
        ]


def _make_statement_folder(tmp_path: Path, account: str, doctype: str, filename: str) -> Path:
    folder = tmp_path / account / doctype
    folder.mkdir(parents=True)
    pdf_path = folder / filename
    pdf_path.touch()
    return pdf_path


def test_ingest_all_routes_to_correct_parser_and_inserts(tmp_path):
    _make_statement_folder(tmp_path, "FakeAccount", "fake_doctype", "statement.pdf")
    registry = {"FakeAccount/fake_doctype": FakeParser}
    repo = TransactionRepository(":memory:")

    ingest_all(tmp_path, repo, registry=registry)

    transactions = repo.fetch_all()
    assert len(transactions) == 1
    assert transactions[0].description == "Fake transaction"


def test_ingest_all_skips_unregistered_folder_without_crashing(tmp_path):
    _make_statement_folder(tmp_path, "UnknownAccount", "unknown_doctype", "statement.pdf")
    registry = {"FakeAccount/fake_doctype": FakeParser}
    repo = TransactionRepository(":memory:")

    ingest_all(tmp_path, repo, registry=registry)

    assert repo.fetch_all() == []


def test_ingest_all_is_idempotent(tmp_path):
    _make_statement_folder(tmp_path, "FakeAccount", "fake_doctype", "statement.pdf")
    registry = {"FakeAccount/fake_doctype": FakeParser}
    repo = TransactionRepository(":memory:")

    ingest_all(tmp_path, repo, registry=registry)
    ingest_all(tmp_path, repo, registry=registry)

    assert len(repo.fetch_all()) == 1


def test_ingest_all_handles_uppercase_pdf_extension(tmp_path):
    _make_statement_folder(tmp_path, "FakeAccount", "fake_doctype", "statement.PDF")
    registry = {"FakeAccount/fake_doctype": FakeParser}
    repo = TransactionRepository(":memory:")

    ingest_all(tmp_path, repo, registry=registry)

    assert len(repo.fetch_all()) == 1

def _txn(description: str, amount: int = -250) -> Transaction:
    return Transaction(
        account_id="FakeAccount",
        transaction_date=date(2025, 1, 1),
        description=description,
        amount=amount,
        currency="USD",
        source_file="statement.pdf",
    )


def test_find_identical_transactions_flags_same_hash_within_a_statement():
    fare = _txn("SUBWAY FARE")
    groups = find_identical_transactions([fare, _txn("SUBWAY FARE"), _txn("COFFEE")])

    assert len(groups) == 1
    assert len(groups[0]) == 2
    assert groups[0][0].description == "SUBWAY FARE"


def test_find_identical_transactions_ignores_different_amounts():
    assert find_identical_transactions([_txn("SUBWAY FARE", -250), _txn("SUBWAY FARE", -290)]) == []


class DuplicatingParser(FakeParser):
    def parse(self, pdf_path: Path) -> list[Transaction]:
        return super().parse(pdf_path) * 2


def test_ingest_all_warns_about_identical_transactions(tmp_path, capsys):
    _make_statement_folder(tmp_path, "FakeAccount", "fake_doctype", "statement.pdf")
    repo = TransactionRepository(":memory:")

    ingest_all(tmp_path, repo, registry={"FakeAccount/fake_doctype": DuplicatingParser})

    assert "2 identical transactions" in capsys.readouterr().out
    assert len(repo.fetch_all()) == 1


def test_ingest_all_uses_folder_aliases_to_find_the_parser(tmp_path):
    _make_statement_folder(tmp_path, "MyRealBank_checking", "fake_doctype", "statement.pdf")
    (tmp_path / "folder_aliases.toml").write_text('MyRealBank_checking = "FakeAccount"\n')
    repo = TransactionRepository(":memory:")

    ingest_all(tmp_path, repo, registry={"FakeAccount/fake_doctype": FakeParser})

    assert len(repo.fetch_all()) == 1


# --- partial failures ---


import sqlite3  # noqa: E402

import pytest  # noqa: E402

from expense_analyser.ingest import StatementImportError, ingest_statements, run  # noqa: E402

REGISTRY = {"FakeAccount/fake_doctype": FakeParser}


class SometimesBrokenParser(StatementParser):
    """Reads any file except one whose name starts with "bad", which it
    fails on the way a damaged or unexpected PDF would. Each file yields
    two transactions, so a half-imported file would be visible."""

    def parse(self, pdf_path: Path) -> list[Transaction]:
        if pdf_path.name.startswith("bad"):
            raise ValueError(f"Could not find statement period in {pdf_path.name}")
        return [
            Transaction(
                account_id="FakeAccount",
                transaction_date=date(2025, 1, day),
                description=f"{pdf_path.stem} purchase {day}",
                amount=-500,
                currency="USD",
                source_file=pdf_path.name,
            )
            for day in (1, 2)
        ]


BROKEN_REGISTRY = {"FakeAccount/fake_doctype": SometimesBrokenParser}


def _statements(tmp_path: Path, *names: str) -> Path:
    folder = tmp_path / "FakeAccount" / "fake_doctype"
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).touch()
    return folder


def test_one_unreadable_statement_does_not_stop_the_others(tmp_path):
    _statements(tmp_path, "a_jan.pdf", "bad_feb.pdf", "c_mar.pdf")
    repo = TransactionRepository(":memory:")

    result = ingest_statements(tmp_path, repo, BROKEN_REGISTRY)

    assert result.added == 4
    assert result.files_read == 2
    assert [f.path for f in result.failed] == [str(Path("FakeAccount/fake_doctype/bad_feb.pdf"))]
    assert "Could not find statement period" in result.failed[0].error
    assert {t.source_file for t in repo.fetch_all()} == {"a_jan.pdf", "c_mar.pdf"}


def test_reimporting_after_a_failure_adds_the_fixed_file_once_and_duplicates_nothing(tmp_path):
    folder = _statements(tmp_path, "a_jan.pdf", "bad_feb.pdf")
    repo = TransactionRepository(":memory:")
    ingest_statements(tmp_path, repo, BROKEN_REGISTRY)

    (folder / "bad_feb.pdf").rename(folder / "b_feb.pdf")  # the user replaces the damaged file
    second = ingest_statements(tmp_path, repo, BROKEN_REGISTRY)
    third = ingest_statements(tmp_path, repo, BROKEN_REGISTRY)

    assert (second.added, second.failed) == (2, [])
    assert third.added == 0
    assert len(repo.fetch_all()) == 4


def test_ingest_all_still_raises_on_failure_after_storing_the_readable_statements(tmp_path):
    _statements(tmp_path, "a_jan.pdf", "bad_feb.pdf")
    repo = TransactionRepository(":memory:")

    with pytest.raises(StatementImportError, match="bad_feb.pdf"):
        ingest_all(tmp_path, repo, BROKEN_REGISTRY)

    assert len(repo.fetch_all()) == 2


def test_insert_many_keeps_nothing_from_a_statement_if_one_row_fails(monkeypatch):
    repo = TransactionRepository(":memory:")
    real_insert_row = repo._insert_row
    calls = []

    def fail_on_second_row(txn):
        calls.append(txn)
        if len(calls) == 2:
            raise sqlite3.OperationalError("disk I/O error")
        return real_insert_row(txn)

    monkeypatch.setattr(repo, "_insert_row", fail_on_second_row)

    with pytest.raises(sqlite3.OperationalError):
        repo.insert_many([_txn("ONE"), _txn("TWO"), _txn("THREE")])

    assert repo.fetch_all() == []


def test_a_database_error_stops_the_import_and_keeps_earlier_statements(tmp_path, monkeypatch):
    _statements(tmp_path, "a_jan.pdf", "b_feb.pdf")
    repo = TransactionRepository(":memory:")
    real_insert_many = repo.insert_many

    def fail_on_feb(transactions):
        if transactions[0].source_file == "b_feb.pdf":
            raise sqlite3.OperationalError("database is locked")
        return real_insert_many(transactions)

    monkeypatch.setattr(repo, "insert_many", fail_on_feb)

    with pytest.raises(sqlite3.OperationalError):
        ingest_statements(tmp_path, repo, BROKEN_REGISTRY)

    assert {t.source_file for t in repo.fetch_all()} == {"a_jan.pdf"}


def test_misplaced_and_unparseable_items_are_reported_not_silently_ignored(tmp_path):
    folder = _statements(tmp_path, "jan.pdf")
    (tmp_path / "loose.pdf").touch()
    (tmp_path / "FakeAccount" / "in_account_folder.pdf").touch()
    (folder / "archive").mkdir()
    (tmp_path / "OtherBank" / "bank_statement").mkdir(parents=True)

    result = ingest_statements(tmp_path, TransactionRepository(":memory:"), REGISTRY)

    assert sorted(s.path for s in result.skipped) == sorted(
        str(Path(p))
        for p in ["loose.pdf", "FakeAccount/in_account_folder.pdf", "FakeAccount/fake_doctype/archive", "OtherBank/bank_statement"]
    )
    assert result.files_read == 1


def test_hidden_files_are_ignored_rather_than_failing(tmp_path):
    # macOS leaves ._name.pdf files on external drives; they aren't PDFs.
    _statements(tmp_path, "jan.pdf", "._jan.pdf", ".DS_Store")

    result = ingest_statements(tmp_path, TransactionRepository(":memory:"), BROKEN_REGISTRY)

    assert (result.files_read, result.failed, result.skipped) == (1, [], [])


# --- the import command's exit codes ---


@pytest.fixture
def broken_registry(monkeypatch):
    monkeypatch.setattr("expense_analyser.ingest.PARSER_REGISTRY", BROKEN_REGISTRY)
    # ingest_statements binds its default registry at definition time, so patch that too.
    monkeypatch.setattr(ingest_statements, "__defaults__", (BROKEN_REGISTRY,))


def test_run_returns_0_when_every_statement_is_read(tmp_path, broken_registry):
    _statements(tmp_path / "reports", "a_jan.pdf")

    assert run(tmp_path / "reports", tmp_path / "expenses.db") == 0


def test_run_returns_2_on_partial_failure_and_keeps_what_it_read(tmp_path, broken_registry, capsys):
    _statements(tmp_path / "reports", "a_jan.pdf", "bad_feb.pdf")
    db_path = tmp_path / "expenses.db"

    assert run(tmp_path / "reports", db_path) == 2

    err = capsys.readouterr().err
    assert "1 statement(s) couldn't be read" in err and "bad_feb.pdf" in err
    assert len(TransactionRepository(str(db_path)).fetch_all()) == 2


def test_run_returns_1_for_a_missing_statements_folder(tmp_path, capsys):
    assert run(tmp_path / "nope", tmp_path / "expenses.db") == 1
    assert "statements folder not found" in capsys.readouterr().err
    assert not (tmp_path / "expenses.db").exists()


def test_run_returns_1_when_the_database_folder_is_missing(tmp_path, capsys):
    (tmp_path / "reports").mkdir()

    assert run(tmp_path / "reports", tmp_path / "missing" / "expenses.db") == 1
    assert "database's folder doesn't exist" in capsys.readouterr().err


def test_run_returns_1_for_a_file_that_is_not_a_database(tmp_path, capsys):
    (tmp_path / "reports").mkdir()
    not_a_db = tmp_path / "expenses.db"
    not_a_db.write_text("not sqlite")

    assert run(tmp_path / "reports", not_a_db) == 1
    assert "database problem" in capsys.readouterr().err


def test_run_returns_1_for_an_invalid_aliases_file(tmp_path, capsys):
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "folder_aliases.toml").write_text("this is = not = toml")

    assert run(tmp_path / "reports", tmp_path / "expenses.db") == 1
    assert "isn't valid TOML" in capsys.readouterr().err


# --- warnings in the result ---


class WarningParser(FakeParser):
    def parse_with_warnings(self, pdf_path: Path) -> tuple[list[Transaction], list[str]]:
        return self.parse(pdf_path), ["line 7: 'JAN20 MYSTERY SHOP 5.00' (unrecognized shape)"]


def test_parser_warnings_are_in_the_result_with_statement_text_hidden_from_the_message(tmp_path, capsys):
    _make_statement_folder(tmp_path, "FakeAccount", "fake_doctype", "statement.pdf")

    result = ingest_statements(tmp_path, TransactionRepository(":memory:"), {"FakeAccount/fake_doctype": WarningParser})

    [warning] = result.warnings
    assert warning.path == str(Path("FakeAccount/fake_doctype/statement.pdf"))
    assert warning.message == "line 7: [statement text hidden] (unrecognized shape)"
    assert warning.detail == "line 7: 'JAN20 MYSTERY SHOP 5.00' (unrecognized shape)"
    # The older commands still print it in full.
    assert "MYSTERY SHOP" in capsys.readouterr().out


def test_identical_transaction_warnings_name_the_transaction_only_in_the_detail(tmp_path):
    _make_statement_folder(tmp_path, "FakeAccount", "fake_doctype", "statement.pdf")

    result = ingest_statements(tmp_path, TransactionRepository(":memory:"), {"FakeAccount/fake_doctype": DuplicatingParser})

    [warning] = result.warnings
    assert warning.message.startswith("2 identical transactions; only 1 will be stored.")
    assert "Fake transaction" not in warning.message
    assert "Fake transaction" in warning.detail
