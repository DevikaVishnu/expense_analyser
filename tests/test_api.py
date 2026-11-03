from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from expense_analyser.api import app, get_repo
from expense_analyser.categorization import INCOME_CATEGORY
from expense_analyser.models import Transaction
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


def _client_with_repo(repo: TransactionRepository) -> TestClient:
    app.dependency_overrides[get_repo] = lambda: repo
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def test_list_months_returns_expenditure_and_separate_totals():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-1190069, category="University Payments"))

    response = _client_with_repo(repo).get("/api/months")

    assert response.status_code == 200
    assert response.json() == [
        {"month": "2026-01", "expenditure": -500, "separate_totals": {"University Payments": -1190069}}
    ]


def test_list_month_categories_returns_breakdown_for_that_month():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 2, 5), amount=-300, category="Eat Out"))

    response = _client_with_repo(repo).get("/api/months/2026-01/categories")

    assert response.status_code == 200
    assert response.json() == [{"category": "Groceries", "total": -500}]


def test_list_month_categories_labels_null_category_as_uncategorized():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category=None))

    response = _client_with_repo(repo).get("/api/months/2026-01/categories")

    assert response.status_code == 200
    assert response.json() == [{"category": "Uncategorized", "total": -500}]


def test_list_month_categories_rolls_up_train_group():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Subway"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-300, category="Amtrak"))

    response = _client_with_repo(repo).get("/api/months/2026-01/categories")

    assert response.status_code == 200
    assert response.json() == [{"category": "Train", "total": -800}]


def test_list_month_categories_excludes_income():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=265000, category=INCOME_CATEGORY))

    response = _client_with_repo(repo).get("/api/months/2026-01/categories")

    assert response.status_code == 200
    assert response.json() == [{"category": "Groceries", "total": -500}]


def test_list_month_categories_excludes_separate_categories():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-1190069, category="University Payments"))

    response = _client_with_repo(repo).get("/api/months/2026-01/categories")

    assert response.status_code == 200
    assert response.json() == [{"category": "Groceries", "total": -500}]


def test_list_group_members_returns_member_breakdown():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Subway"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-300, category="Amtrak"))

    response = _client_with_repo(repo).get("/api/months/2026-01/categories/Train")

    assert response.status_code == 200
    body = {row["category"]: row["total"] for row in response.json()}
    assert body == {"Subway": -500, "Amtrak": -300}


def test_list_group_members_empty_for_non_group_category():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))

    response = _client_with_repo(repo).get("/api/months/2026-01/categories/Groceries")

    assert response.status_code == 200
    assert response.json() == []


def test_list_month_transactions_returns_only_that_months_transactions():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), description="UBER *TRIP"))
    repo.insert(_make_transaction(transaction_date=date(2026, 2, 5), description="OTHER"))

    response = _client_with_repo(repo).get("/api/months/2026-01/transactions")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["description"] == "UBER *TRIP"


def test_update_transaction_category_updates_category_and_merchant_rule():
    repo = TransactionRepository(":memory:")
    txn = _make_transaction(description="UBER *TRIP 123")
    repo.insert(txn)

    response = _client_with_repo(repo).patch(f"/api/transactions/{txn.id}", json={"category": "Uber"})

    assert response.status_code == 200
    assert response.json()["category"] == "Uber"
    assert repo.get_merchant_rule("UBER *TRIP") == "Uber"


def test_update_transaction_category_404_for_unknown_id():
    repo = TransactionRepository(":memory:")

    response = _client_with_repo(repo).patch(f"/api/transactions/{uuid4()}", json={"category": "Uber"})

    assert response.status_code == 404

# --- review and import ---


def test_review_lists_groups_with_suggestions():
    repo = TransactionRepository(":memory:")
    repo.set_merchant_rule("STARBUCKS LIBRAR", "Eat Out")
    repo.insert(_make_transaction(description="CHECKCARD 0821 STARBUCKS COFFEE TOKYO", transaction_date=date(2026, 1, 1)))
    repo.insert(_make_transaction(description="CHECKCARD 0822 STARBUCKS COFFEE TOKYO", transaction_date=date(2026, 1, 2)))
    repo.insert(_make_transaction(description="MYSTERY SHOP 9", amount=-700))
    client = _client_with_repo(repo)

    groups = client.get("/api/review").json()

    assert [g["label"] for g in groups] == ["STARBUCKS COFFEE", "MYSTERY SHOP"]
    assert len(groups[0]["transactions"]) == 2
    assert groups[0]["suggestion"]["category"] == "Eat Out"
    assert groups[0]["suggestion"]["confidence"] == "high"
    assert groups[1]["suggestion"] is None
    assert groups[1]["total"] == -700


def test_confirm_sets_category_saves_rule_and_clears_review():
    repo = TransactionRepository(":memory:")
    txn = _make_transaction(description="MYSTERY SHOP 9")
    repo.insert(txn)
    client = _client_with_repo(repo)

    response = client.post(
        "/api/review/confirm", json={"decisions": [{"transaction_ids": [str(txn.id)], "category": "Gifts"}]}
    )

    assert response.json() == {"confirmed": 1}
    stored = repo.get_by_id(txn.id)
    assert (stored.category, stored.category_status) == ("Gifts", "confirmed")
    assert repo.get_merchant_rule("MYSTERY SHOP") == "Gifts"
    assert client.get("/api/review").json() == []


def test_confirm_with_unknown_id_changes_nothing():
    repo = TransactionRepository(":memory:")
    txn = _make_transaction(description="MYSTERY SHOP 9")
    repo.insert(txn)
    client = _client_with_repo(repo)

    response = client.post(
        "/api/review/confirm",
        json={
            "decisions": [
                {"transaction_ids": [str(txn.id)], "category": "Gifts"},
                {"transaction_ids": [str(uuid4())], "category": "Gifts"},
            ]
        },
    )

    assert response.status_code == 404
    assert repo.get_by_id(txn.id).category is None


def test_confirm_rejects_empty_category():
    repo = TransactionRepository(":memory:")
    txn = _make_transaction()
    repo.insert(txn)
    client = _client_with_repo(repo)

    response = client.post("/api/review/confirm", json={"decisions": [{"transaction_ids": [str(txn.id)], "category": ""}]})

    assert response.status_code == 422


def test_suggested_transactions_count_in_spending_before_confirmation():
    repo = TransactionRepository(":memory:")
    txn = _make_transaction(description="CHECKCARD 1010 CVS/PHARMACY #1", amount=-900)
    repo.insert(txn)
    repo.suggest_category(txn.id, "Medicines")
    client = _client_with_repo(repo)

    categories = client.get("/api/months/2026-01/categories").json()

    assert {"category": "Medicines", "total": -900} in categories
    assert client.get("/api/review").json()[0]["suggestion"]["category"] == "Medicines"


def test_import_ingests_and_auto_categorizes(tmp_path):
    from expense_analyser.api import get_expense_reports_dir, get_parser_registry
    from tests.test_ingest import FakeParser, _make_statement_folder

    _make_statement_folder(tmp_path, "FakeAccount", "fake_doctype", "statement.pdf")
    repo = TransactionRepository(":memory:")
    client = _client_with_repo(repo)
    app.dependency_overrides[get_expense_reports_dir] = lambda: tmp_path
    app.dependency_overrides[get_parser_registry] = lambda: {"FakeAccount/fake_doctype": FakeParser}

    result = client.post("/api/import").json()
    second = client.post("/api/import").json()

    assert result["added"] == 1
    assert second["added"] == 0
    assert result["needs_review"] == 1  # "Fake transaction" has no rule or suggestion


def test_import_reports_missing_folder(tmp_path):
    from expense_analyser.api import get_expense_reports_dir

    client = _client_with_repo(TransactionRepository(":memory:"))
    app.dependency_overrides[get_expense_reports_dir] = lambda: tmp_path / "nope"

    assert client.post("/api/import").status_code == 400


# --- trips ---


def _trip_repo():
    repo = TransactionRepository(":memory:")
    hotel = _make_transaction(description="CHECKCARD 0815 HOTEL TOKYO", transaction_date=date(2026, 8, 17), amount=-3000, category="Travel")
    sub = _make_transaction(description="LINKEDIN", transaction_date=date(2026, 8, 12), amount=-999, category="Subscriptions")
    home = _make_transaction(description="GROCER", transaction_date=date(2026, 8, 2), amount=-500, category="Groceries")
    for t in (hotel, sub, home):
        repo.insert(t)
    return repo, hotel, sub, home


def test_trip_proposal_then_create_then_view():
    repo, hotel, sub, _ = _trip_repo()
    client = _client_with_repo(repo)

    proposal = client.get("/api/trips/proposal", params={"start": "2026-08-10", "end": "2026-08-21"}).json()
    included = [c["transaction"]["id"] for c in proposal if c["include"]]
    assert included == [str(hotel.id)]
    assert {c["transaction"]["id"]: c["reason"] for c in proposal}[str(sub.id)] == "regular payment (Subscriptions)"

    created = client.post(
        "/api/trips",
        json={"name": "Japan", "start_date": "2026-08-10", "end_date": "2026-08-21", "transaction_ids": included},
    )
    assert created.status_code == 201
    trip = created.json()
    assert (trip["total"], trip["transaction_count"]) == (-3000, 1)

    detail = client.get(f"/api/trips/{trip['id']}").json()
    assert detail["categories"] == [{"category": "Travel", "total": -3000}]

    month = client.get("/api/months").json()
    assert month == [{"month": "2026-08", "expenditure": -1499, "separate_totals": {"Trip: Japan": -3000}}]


def test_trip_names_must_be_unique_and_dates_ordered():
    repo, hotel, _, _ = _trip_repo()
    client = _client_with_repo(repo)
    body = {"name": "Japan", "start_date": "2026-08-10", "end_date": "2026-08-21", "transaction_ids": [str(hotel.id)]}

    assert client.post("/api/trips", json=body).status_code == 201
    assert client.post("/api/trips", json=body | {"name": "japan"}).status_code == 409
    assert client.post("/api/trips", json=body | {"name": "Back", "end_date": "2026-08-01"}).status_code == 422


def test_remove_one_transaction_and_delete_trip():
    repo, hotel, _, _ = _trip_repo()
    client = _client_with_repo(repo)
    trip = client.post(
        "/api/trips",
        json={"name": "Japan", "start_date": "2026-08-10", "end_date": "2026-08-21", "transaction_ids": [str(hotel.id)]},
    ).json()

    assert client.delete(f"/api/trips/{trip['id']}/transactions/{hotel.id}").status_code == 204
    assert repo.get_by_id(hotel.id).trip_id is None
    assert client.delete(f"/api/trips/{trip['id']}/transactions/{hotel.id}").status_code == 404
    assert client.delete(f"/api/trips/{trip['id']}").status_code == 204
    assert client.get("/api/trips").json() == []
