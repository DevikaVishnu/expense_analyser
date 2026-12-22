import json
import socket
from pathlib import Path

import pytest

from expense_analyser import cli
from tests.fabricated_statements import CONTOSO_FEBRUARY, NORTHWIND_JANUARY, write_pdf

NORTHWIND_FOLDER = "NorthwindFederal_checking/bank_statement"
CONTOSO_FOLDER = "ContosoBank_checking/bank_statement"
MERCHANT_TEXT = ["GREEN GROCER", "CORNER CAFE", "STREAMING", "ACME", "UNIVERSITY", "SOMETHING WEIRD"]


def run(capsys, *argv: str) -> tuple[int, dict, str]:
    """Runs the CLI; returns (exit code, parsed JSON, raw stdout)."""
    code = cli.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out), out  # exactly one JSON object, nothing else


@pytest.fixture
def data_dir(tmp_path, capsys) -> Path:
    root = tmp_path / "data"
    assert run(capsys, "--data-dir", str(root), "init")[0] == 0
    return root


def add_statements(root: Path) -> None:
    write_pdf(root / "expense_reports" / NORTHWIND_FOLDER / "2026_01.pdf", NORTHWIND_JANUARY)
    write_pdf(root / "expense_reports" / CONTOSO_FOLDER / "2026_02.pdf", CONTOSO_FEBRUARY)


# --- data directory ---


def test_every_command_needs_a_data_directory(capsys, monkeypatch):
    monkeypatch.delenv(cli.DATA_DIR_ENV, raising=False)
    for command in ("init", "status", "import", "review", "report", "dashboard"):
        code, result, _ = run(capsys, command)
        assert code == 1
        assert result["error"]["code"] == "no_data_dir"


def test_data_directory_from_the_environment(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv(cli.DATA_DIR_ENV, str(tmp_path / "env-data"))

    code, result, _ = run(capsys, "init")

    assert code == 0
    assert result["data_dir"] == str((tmp_path / "env-data").resolve())


def test_data_dir_flag_works_after_the_command_and_wins_over_the_environment(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv(cli.DATA_DIR_ENV, str(tmp_path / "env-data"))

    _, result, _ = run(capsys, "init", "--data-dir", str(tmp_path / "flag-data"))

    assert result["data_dir"] == str((tmp_path / "flag-data").resolve())


def test_init_creates_a_folder_for_each_supported_statement_format(data_dir):
    assert (data_dir / "expense_reports" / NORTHWIND_FOLDER).is_dir()
    assert (data_dir / "expense_reports" / CONTOSO_FOLDER).is_dir()
    assert not (data_dir / "expenses.db").exists()


def test_commands_refuse_an_uninitialized_directory(capsys, tmp_path):
    (tmp_path / "empty").mkdir()
    for command in ("import", "review", "report", "dashboard"):
        code, result, _ = run(capsys, "--data-dir", str(tmp_path / "empty"), command)
        assert (code, result["error"]["code"]) == (1, "not_initialized")


def test_review_and_report_never_create_a_database(capsys, data_dir):
    for command in ("review", "report", "confirm"):
        code, result, _ = run(capsys, "--data-dir", str(data_dir), command, *(["--set", "x=y"] if command == "confirm" else []))
        assert (code, result["error"]["code"]) == (1, "no_database")
    assert not (data_dir / "expenses.db").exists()


def test_a_file_that_is_not_a_database_is_an_error(capsys, data_dir):
    (data_dir / "expenses.db").write_text("not sqlite")

    code, result, _ = run(capsys, "--data-dir", str(data_dir), "report")

    assert (code, result["error"]["code"]) == (1, "database_error")


def test_usage_errors_are_json_too(capsys, data_dir):
    code, result, _ = run(capsys, "--data-dir", str(data_dir), "report", "--month", "January")
    assert (code, result["error"]["code"]) == (1, "usage")

    code, result, _ = run(capsys, "--data-dir", str(data_dir), "no-such-command")
    assert (code, result["error"]["code"]) == (1, "usage")


def test_status_lists_folders_formats_and_database(capsys, data_dir):
    add_statements(data_dir)
    (data_dir / "expense_reports" / "OtherBank" / "bank_statement").mkdir(parents=True)

    _, before, _ = run(capsys, "--data-dir", str(data_dir), "status")
    run(capsys, "--data-dir", str(data_dir), "import")
    _, after, _ = run(capsys, "--data-dir", str(data_dir), "status")

    assert before["database_exists"] is False
    assert {f["folder"]: (f["pdf_count"], f["parser"]) for f in before["statement_folders"]} == {
        CONTOSO_FOLDER: (1, "ContosoBankStatementParser"),
        NORTHWIND_FOLDER: (1, "NorthwindFederalStatementParser"),
        "OtherBank/bank_statement": (0, None),
    }
    assert {f["folder"] for f in before["supported_formats"]} == {NORTHWIND_FOLDER, CONTOSO_FOLDER}
    assert (after["transactions"], after["first_date"], after["last_date"]) == (7, "2026-01-02", "2026-02-14")


# --- import ---


def test_import_reports_counts_without_statement_text_by_default(capsys, data_dir):
    add_statements(data_dir)

    code, result, out = run(capsys, "--data-dir", str(data_dir), "import")

    assert code == 0
    assert (result["ok"], result["status"], result["added"], result["statements_read"]) == (True, "complete", 7, 2)
    assert result["categorized"]["income"] == 1
    # The unreadable Northwind line is reported, without its text.
    assert result["warnings"] == [
        {"path": f"{NORTHWIND_FOLDER}/2026_01.pdf", "message": "line 8: [statement text hidden] (unrecognized shape)"}
    ]
    assert "details_note" in result
    for text in MERCHANT_TEXT:
        assert text not in out


def test_import_details_include_the_raw_warning_text(capsys, data_dir):
    add_statements(data_dir)

    _, result, _ = run(capsys, "--data-dir", str(data_dir), "import", "--details")

    assert "SOMETHING WEIRD" in result["warnings"][0]["detail"]


def test_import_with_an_unreadable_pdf_is_partial_and_keeps_the_rest(capsys, data_dir):
    add_statements(data_dir)
    (data_dir / "expense_reports" / CONTOSO_FOLDER / "2026_03.pdf").write_bytes(b"not a pdf at all")

    code, result, _ = run(capsys, "--data-dir", str(data_dir), "import")
    code_again, again, _ = run(capsys, "--data-dir", str(data_dir), "import")

    assert code == 2
    assert (result["ok"], result["status"], result["added"]) == (False, "partial", 7)
    assert [f["path"] for f in result["failed"]] == [f"{CONTOSO_FOLDER}/2026_03.pdf"]
    assert "message" in result
    # Re-running is safe: nothing duplicated, the bad file still reported.
    assert (code_again, again["added"], len(again["failed"])) == (2, 0, 1)


def test_import_reports_an_invalid_aliases_file(capsys, data_dir):
    (data_dir / "expense_reports" / "folder_aliases.toml").write_text("not = valid = toml")

    code, result, _ = run(capsys, "--data-dir", str(data_dir), "import")

    assert (code, result["error"]["code"]) == (1, "bad_aliases_file")


# --- review and confirm ---


@pytest.fixture
def imported(capsys, data_dir) -> Path:
    add_statements(data_dir)
    run(capsys, "--data-dir", str(data_dir), "import")
    return data_dir


def review_details(capsys, root: Path) -> dict:
    return run(capsys, "--data-dir", str(root), "review", "--details")[1]


def merchant_id(review: dict, text: str) -> str:
    return next(m["id"] for m in review["merchants"] if text in m["merchant"])


def test_review_summary_has_counts_but_no_merchants(capsys, imported):
    code, result, out = run(capsys, "--data-dir", str(imported), "review")

    assert code == 0
    assert result["details_included"] is False
    assert result["merchants_waiting"] == result["with_suggestion"] + result["without_suggestion"] > 0
    assert result["transactions_waiting"] == 6  # everything but the payroll deposit
    assert "merchants" not in result and "review_token" not in result
    for text in MERCHANT_TEXT:
        assert text not in out


def test_review_details_list_each_merchant_once_with_an_id(capsys, imported):
    review = review_details(capsys, imported)

    grocer = next(m for m in review["merchants"] if m["merchant"] == "GREEN GROCER")
    # One merchant across both banks' statements.
    assert (grocer["transactions"], grocer["total_cents"]) == (2, -4510 - 4025)
    assert len({m["id"] for m in review["merchants"]}) == len(review["merchants"])
    assert review["review_token"]


def test_confirm_needs_a_decision(capsys, imported):
    code, result, _ = run(capsys, "--data-dir", str(imported), "confirm")
    assert (code, result["error"]["code"]) == (1, "usage")


def test_accepting_all_suggestions_needs_the_token_of_the_list_shown(capsys, imported):
    code, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--accept-all-suggested")
    assert (code, result["error"]["code"]) == (1, "review_token_required")

    code, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--accept-all-suggested", "--review-token", "stale")
    assert (code, result["error"]["code"]) == (1, "review_changed")


def test_a_token_goes_stale_when_new_transactions_join_a_suggested_merchant(capsys, imported):
    shown = review_details(capsys, imported)
    # CORNER CAFE, STREAMING CO (RECURRING) and STATE UNIVERSITY TUITION.
    assert shown["suggested_categories"] == {"Restaurants": 1, "Subscriptions": 1, "Tuition & Fees": 1}
    # A new statement adds a CORNER CAFE purchase the user hasn't seen.
    write_pdf(imported / "expense_reports" / CONTOSO_FOLDER / "2026_03.pdf", [
        "Beginning balance on March 1, 2026 $434.01",
        "Ending balance on March 31, 2026 $424.26",
        "03/14/26 CHECKCARD 0313 CORNER CAFE ANYTOWN NY -9.75",
    ])
    run(capsys, "--data-dir", str(imported), "import")

    code, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--accept-all-suggested", "--review-token", shown["review_token"])

    assert (code, result["error"]["code"]) == (1, "review_changed")
    assert review_details(capsys, imported)["with_suggestion"] == 3  # still waiting


def test_accepting_all_suggestions_with_the_right_token(capsys, imported):
    shown = review_details(capsys, imported)

    code, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--accept-all-suggested", "--review-token", shown["review_token"])

    assert code == 0
    assert sorted(result["decisions"], key=lambda d: d["category"]) == [
        {"id": merchant_id(shown, "CORNER CAFE"), "category": "Restaurants"},
        {"id": merchant_id(shown, "STREAMING"), "category": "Subscriptions"},
        {"id": merchant_id(shown, "UNIVERSITY"), "category": "Tuition & Fees"},
    ]
    assert result["confirmed_transactions"] == 4
    # Merchants without a suggestion (GREEN GROCER) are untouched.
    assert review_details(capsys, imported)["merchants_waiting"] == shown["merchants_waiting"] - 3


def test_set_rejects_unknown_merchants_unknown_categories_and_group_names(capsys, imported):
    review = review_details(capsys, imported)
    grocer = merchant_id(review, "GREEN GROCER")

    for setting, error in [
        ("nope=Groceries", "unknown_merchant"),
        (f"{grocer}=Pottery", "unknown_category"),
        (f"{grocer}=Dining", "not_a_category"),
        (grocer, "usage"),
    ]:
        code, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--set", setting)
        assert (code, result["error"]["code"]) == (1, error), setting
    # Nothing was written by any of those.
    assert review_details(capsys, imported)["merchants_waiting"] == review["merchants_waiting"]


def test_one_bad_decision_means_none_are_written(capsys, imported):
    review = review_details(capsys, imported)

    code, _, _ = run(
        capsys, "--data-dir", str(imported), "confirm",
        "--set", f"{merchant_id(review, 'GREEN GROCER')}=Groceries", "--set", "nope=Groceries",
    )

    assert code == 1
    assert review_details(capsys, imported)["merchants_waiting"] == review["merchants_waiting"]


def test_set_matches_existing_category_case_and_can_create_new_ones_when_allowed(capsys, imported):
    review = review_details(capsys, imported)

    code, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--set", f"{merchant_id(review, 'GREEN GROCER')}=groceries")
    assert (code, result["decisions"][0]["category"], result["confirmed_transactions"]) == (0, "Groceries", 2)

    code, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--set", f"{merchant_id(review, 'STREAMING')}=Pottery")
    assert (code, result["error"]["code"]) == (1, "unknown_category")
    code, result, _ = run(
        capsys, "--data-dir", str(imported), "confirm",
        "--set", f"{merchant_id(review, 'STREAMING')}=Pottery", "--allow-new-category",
    )
    assert (code, result["decisions"][0]["category"]) == (0, "Pottery")


def test_set_with_a_legacy_name_uses_its_current_name(capsys, imported):
    review = review_details(capsys, imported)

    _, result, _ = run(capsys, "--data-dir", str(imported), "confirm", "--set", f"{merchant_id(review, 'UNIVERSITY')}=University Payments")

    assert result["decisions"][0]["category"] == "Tuition & Fees"


# --- the whole workflow, through the real parsers ---


def test_full_workflow_with_fabricated_statements(capsys, imported):
    root = str(imported)
    review = review_details(capsys, imported)

    # The user decides two merchants, then approves the remaining suggestions as listed.
    run(capsys, "--data-dir", root, "confirm", "--set", f"{merchant_id(review, 'GREEN GROCER')}=Groceries")
    review = review_details(capsys, imported)
    code, result, _ = run(capsys, "--data-dir", root, "confirm", "--accept-all-suggested", "--review-token", review["review_token"])
    assert (code, result["confirmed_merchants"]) == (0, review["with_suggestion"])
    for m in review_details(capsys, imported)["merchants"]:
        run(capsys, "--data-dir", root, "confirm", "--set", f"{m['id']}=Miscellaneous")
    assert review_details(capsys, imported)["merchants_waiting"] == 0

    code, report, out = run(capsys, "--data-dir", root, "report", "--csv")

    assert code == 0
    months = {m["month"]: m for m in report["months"]}
    # January: grocer + cafe. Payroll is income; tuition is kept separate.
    assert months["2026-01"]["spending_cents"] == -4510 - 1250
    assert months["2026-01"]["kept_separate"] == [{"label": "Tuition & Fees", "total_cents": -150000}]
    assert months["2026-02"]["spending_cents"] == -4025 - 1599 - 975
    for month in months.values():
        assert sum(g["total_cents"] for g in month["groups"]) == month["spending_cents"]
        for group in month["groups"]:
            assert sum(c["total_cents"] for c in group["categories"]) == group["total_cents"]
    dining = next(g for g in months["2026-01"]["groups"] if g["group"] == "Dining")
    assert dining["categories"] == [{"category": "Restaurants", "total_cents": -1250}]
    assert report["needs_review"] == 0
    assert all(Path(f).is_file() for f in report["csv_files"])
    for text in MERCHANT_TEXT:
        assert text not in out

    _, february, _ = run(capsys, "--data-dir", root, "report", "--month", "2026-02")
    assert [m["month"] for m in february["months"]] == ["2026-02"]

    # Importing the same statements again changes nothing.
    _, again, _ = run(capsys, "--data-dir", root, "import")
    assert (again["added"], again["needs_review"]) == (0, 0)


# --- dashboard ---


def test_dashboard_runs_on_localhost_against_the_data_directory(capsys, data_dir, monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    monkeypatch.delenv("EXPENSE_DB_PATH", raising=False)
    monkeypatch.delenv("EXPENSE_REPORTS_DIR", raising=False)

    code, result, _ = run(capsys, "--data-dir", str(data_dir), "dashboard", "--port", "8765")

    assert code == 0
    assert result["url"] == "http://127.0.0.1:8765/"
    assert calls == [("expense_analyser.api:app", {"host": "127.0.0.1", "port": 8765, "log_level": "warning"})]
    import os

    assert os.environ["EXPENSE_DB_PATH"] == str(data_dir / "expenses.db")
    assert os.environ["EXPENSE_REPORTS_DIR"] == str(data_dir / "expense_reports")


def test_dashboard_reports_a_port_in_use(capsys, data_dir):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]

        code, result, _ = run(capsys, "--data-dir", str(data_dir), "dashboard", "--port", str(port))

    assert (code, result["error"]["code"]) == (1, "port_in_use")


# --- cash outflows ---


def test_card_payments_and_cash_withdrawals_are_outflows_not_spending(capsys, data_dir):
    write_pdf(data_dir / "expense_reports" / CONTOSO_FOLDER / "2026_03.pdf", [
        "Beginning balance on March 1, 2026 $1,000.00",
        "Ending balance on March 31, 2026 $480.00",
        "03/05/26 CREDIT CARD PAYMENT AUTOPAY -400.00",
        "03/09/26 ATM WITHDRAWAL 123 MAIN ST -100.00",
        "03/12/26 PURCHASE 0311 GREEN GROCER ANYTOWN NY -20.00",
    ])
    root = str(data_dir)
    run(capsys, "--data-dir", root, "import")
    review = review_details(capsys, data_dir)
    suggestions = {m["merchant"]: (m["suggestion"] or {}).get("category") for m in review["merchants"]}
    assert "Credit Card Payments" in suggestions.values() and "Cash Withdrawal" in suggestions.values()

    run(capsys, "--data-dir", root, "confirm", "--accept-all-suggested", "--review-token", review["review_token"])
    run(capsys, "--data-dir", root, "confirm", "--set", f"{merchant_id(review, 'GREEN GROCER')}=Groceries")
    _, report, _ = run(capsys, "--data-dir", root, "report")

    [march] = report["months"]
    assert march["spending_cents"] == -2000  # groceries only
    assert sorted(march["outflows"], key=lambda o: o["category"]) == [
        {"category": "Cash Withdrawal", "total_cents": -10000},
        {"category": "Credit Card Payments", "total_cents": -40000},
    ]
    assert march["kept_separate"] == []


def test_categories_lists_the_taxonomy_without_a_data_directory(capsys, monkeypatch):
    monkeypatch.delenv(cli.DATA_DIR_ENV, raising=False)

    code, result, _ = run(capsys, "categories")

    assert code == 0
    assert len(result["groups"]) == 15
    assert {c["name"] for g in result["groups"] for c in g["categories"]} >= {"Public Transit", "Tuition & Fees", "Cash Withdrawal"}
