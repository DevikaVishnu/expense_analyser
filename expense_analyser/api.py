"""FastAPI backend + static frontend for the dashboard.

Run with: uvicorn expense_analyser.api:app --reload
Point at a non-default database with the EXPENSE_DB_PATH env var.
"""

import os
from datetime import date
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager

from expense_analyser.categorization import (
    CATEGORY_GROUPS,
    NOT_SPENDING_CATEGORIES,
    SEPARATE_CATEGORIES,
    _known_categories,
    auto_categorize,
    confirm_category,
    review_groups,
    save_merchant_rule,
)
from expense_analyser.ingest import ingest_all
from expense_analyser.parsers.base import StatementParser
from expense_analyser.parsers.registry import PARSER_REGISTRY
from expense_analyser.models import Transaction
from expense_analyser.reporting import _apply_category_groups, _monthly_breakdown
from expense_analyser.storage import TransactionRepository
from expense_analyser.trips import propose_trip_transactions

DB_PATH = os.environ.get("EXPENSE_DB_PATH", "expenses.db")
EXPENSE_REPORTS_DIR = os.environ.get("EXPENSE_REPORTS_DIR", "expense_reports")
STATIC_DIR = Path(__file__).parent / "static"

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.repo = TransactionRepository(DB_PATH)
    yield
    app.state.repo.connection.close()

app = FastAPI(title="Expense Analyser API", lifespan=lifespan)

def get_repo(request: Request) -> TransactionRepository:
    return request.app.state.repo


class MonthSummary(BaseModel):
    month: str
    expenditure: int
    separate_totals: dict[str, int]


class CategoryTotal(BaseModel):
    category: str
    total: int


class UpdateCategoryRequest(BaseModel):
    category: str


class ReviewTransaction(BaseModel):
    id: UUID
    transaction_date: date
    description: str
    amount: int


class SuggestionOut(BaseModel):
    category: str
    confidence: str  # "high" or "medium"
    reason: str


class ReviewGroup(BaseModel):
    key: str | None
    label: str
    total: int
    transactions: list[ReviewTransaction]
    suggestion: SuggestionOut | None


class Decision(BaseModel):
    transaction_ids: list[UUID] = Field(min_length=1)
    category: str = Field(min_length=1)


class ConfirmRequest(BaseModel):
    decisions: list[Decision] = Field(min_length=1)


class ConfirmResult(BaseModel):
    confirmed: int


class ImportResult(BaseModel):
    added: int
    income: int
    from_rules: int
    suggested: int
    needs_review: int


class Trip(BaseModel):
    id: int
    name: str
    start_date: date
    end_date: date
    total: int
    transaction_count: int


class TripDetail(Trip):
    categories: list[CategoryTotal]
    transactions: list[Transaction]


class TripCandidateOut(BaseModel):
    transaction: Transaction
    purchased: date
    include: bool
    reason: str


class CreateTripRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    start_date: date
    end_date: date
    transaction_ids: list[UUID]


def get_expense_reports_dir() -> Path:
    return Path(EXPENSE_REPORTS_DIR)


def get_parser_registry() -> dict[str, type[StatementParser]]:
    return PARSER_REGISTRY


@app.get("/api/months", response_model=list[MonthSummary])
def list_months(repo: TransactionRepository = Depends(get_repo)) -> list[MonthSummary]:
    expenditure, separate = _monthly_breakdown(repo)
    return [
        MonthSummary(month=month, expenditure=total, separate_totals=separate.get(month, {}))
        for month, total in sorted(expenditure.items())
    ]


@app.get("/api/categories", response_model=list[str])
def list_known_categories(repo: TransactionRepository = Depends(get_repo)) -> list[str]:
    # _known_categories never includes group labels like "Train" in
    # practice (nothing is ever stored with that literal category —
    # see CATEGORY_GROUPS), but filter defensively anyway since a group
    # name is never a valid reassignment target.
    return [c for c in _known_categories(repo) if c not in CATEGORY_GROUPS]


@app.get("/api/months/{month}/categories", response_model=list[CategoryTotal])
def list_month_categories(
    month: str, repo: TransactionRepository = Depends(get_repo)
) -> list[CategoryTotal]:
    # Chart-only: excludes Income (not spend) and SEPARATE_CATEGORIES
    # (University Payments etc — real spend, but skews the chart). Still shown
    # everywhere else (hero figure, CLI reports, review_category).
    excluded = {*NOT_SPENDING_CATEGORIES, *SEPARATE_CATEGORIES}
    return [
        CategoryTotal(category=category or "Uncategorized", total=total)
        for category, total in _apply_category_groups(repo.spend_by_category_for_month(month))
        if category not in excluded
    ]


@app.get("/api/months/{month}/categories/{group}", response_model=list[CategoryTotal])
def list_group_members(
    month: str, group: str, repo: TransactionRepository = Depends(get_repo)
) -> list[CategoryTotal]:
    # Empty list, not 404, when it's not a real group — frontend treats
    # "nothing back" as "no sub-breakdown for this bar".
    members = set(CATEGORY_GROUPS.get(group, []))
    if not members:
        return []
    return [
        CategoryTotal(category=category or "Uncategorized", total=total)
        for category, total in repo.spend_by_category_for_month(month)
        if category in members
    ]


@app.get("/api/months/{month}/transactions", response_model=list[Transaction])
def list_month_transactions(
    month: str, repo: TransactionRepository = Depends(get_repo)
) -> list[Transaction]:
    return repo.fetch_by_month(month)


@app.patch("/api/transactions/{transaction_id}", response_model=Transaction)
def update_transaction_category(
    transaction_id: UUID,
    body: UpdateCategoryRequest,
    repo: TransactionRepository = Depends(get_repo),
) -> Transaction:
    txn = repo.get_by_id(transaction_id)
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")

    repo.update_category(transaction_id, body.category)
    save_merchant_rule(repo, txn.description, body.category)

    return repo.get_by_id(transaction_id)


@app.get("/api/review", response_model=list[ReviewGroup])
def list_review(repo: TransactionRepository = Depends(get_repo)) -> list[ReviewGroup]:
    """Transactions waiting for review (uncategorized, or suggested but
    not yet confirmed), one entry per merchant."""
    return [
        ReviewGroup(
            key=group.key,
            label=group.label,
            total=group.total,
            transactions=[
                ReviewTransaction(
                    id=t.id, transaction_date=t.transaction_date, description=t.description, amount=t.amount
                )
                for t in group.transactions
            ],
            suggestion=SuggestionOut(**vars(group.suggestion)) if group.suggestion else None,
        )
        for group in review_groups(repo)
    ]


@app.post("/api/review/confirm", response_model=ConfirmResult)
def confirm_review(body: ConfirmRequest, repo: TransactionRepository = Depends(get_repo)) -> ConfirmResult:
    """Confirm one or more decisions, each a category for a set of
    transactions (normally one merchant). Also saves merchant rules, so
    future imports apply them automatically. All ids are checked before
    anything is written."""
    resolved = []
    for decision in body.decisions:
        transactions = [repo.get_by_id(tid) for tid in decision.transaction_ids]
        if any(t is None for t in transactions):
            raise HTTPException(status_code=404, detail="Transaction not found")
        resolved.append((transactions, decision.category.strip()))

    confirmed = sum(confirm_category(repo, transactions, category) for transactions, category in resolved)
    return ConfirmResult(confirmed=confirmed)


@app.post("/api/import", response_model=ImportResult)
def import_statements(
    repo: TransactionRepository = Depends(get_repo),
    expense_reports_dir: Path = Depends(get_expense_reports_dir),
    registry: dict[str, type[StatementParser]] = Depends(get_parser_registry),
) -> ImportResult:
    """Ingest any new statement PDFs, then categorize what it can."""
    if not expense_reports_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"Statements folder not found: {expense_reports_dir}")
    added = ingest_all(expense_reports_dir, repo, registry=registry)
    result = auto_categorize(repo)
    return ImportResult(added=added, **vars(result))


@app.get("/api/trips", response_model=list[Trip])
def list_trips(repo: TransactionRepository = Depends(get_repo)) -> list[Trip]:
    return [Trip(**t) for t in repo.list_trips()]


@app.get("/api/trips/proposal", response_model=list[TripCandidateOut])
def propose_trip(start: date, end: date, repo: TransactionRepository = Depends(get_repo)) -> list[TripCandidateOut]:
    """Transactions bought between start and end, each with a proposed
    include/exclude and the reason. Nothing is saved."""
    if end < start:
        raise HTTPException(status_code=422, detail="The trip can't end before it starts")
    return [
        TripCandidateOut(transaction=c.transaction, purchased=c.purchased, include=c.include, reason=c.reason)
        for c in propose_trip_transactions(repo, start, end)
    ]


@app.post("/api/trips", response_model=Trip, status_code=201)
def create_trip(body: CreateTripRequest, repo: TransactionRepository = Depends(get_repo)) -> Trip:
    name = body.name.strip()
    if body.end_date < body.start_date:
        raise HTTPException(status_code=422, detail="The trip can't end before it starts")
    if any(t["name"].lower() == name.lower() for t in repo.list_trips()):
        raise HTTPException(status_code=409, detail=f"There's already a trip called {name!r}")
    if any(repo.get_by_id(tid) is None for tid in body.transaction_ids):
        raise HTTPException(status_code=404, detail="Transaction not found")
    trip_id = repo.create_trip(name, body.start_date, body.end_date, body.transaction_ids)
    return Trip(**repo.get_trip(trip_id))


@app.get("/api/trips/{trip_id}", response_model=TripDetail)
def get_trip(trip_id: int, repo: TransactionRepository = Depends(get_repo)) -> TripDetail:
    trip = repo.get_trip(trip_id)
    if trip is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    transactions = repo.fetch_by_trip(trip_id)
    totals: dict[str, int] = {}
    for txn in transactions:
        label = txn.category or "Uncategorized"
        totals[label] = totals.get(label, 0) + txn.amount
    categories = [CategoryTotal(category=c, total=t) for c, t in sorted(totals.items(), key=lambda kv: kv[1])]
    return TripDetail(**trip, categories=categories, transactions=transactions)


@app.delete("/api/trips/{trip_id}/transactions/{transaction_id}", status_code=204)
def remove_from_trip(trip_id: int, transaction_id: UUID, repo: TransactionRepository = Depends(get_repo)) -> None:
    """Move one transaction back to regular spending."""
    txn = repo.get_by_id(transaction_id)
    if txn is None or txn.trip_id != trip_id:
        raise HTTPException(status_code=404, detail="Transaction is not part of this trip")
    repo.set_trip([transaction_id], None)


@app.delete("/api/trips/{trip_id}", status_code=204)
def delete_trip(trip_id: int, repo: TransactionRepository = Depends(get_repo)) -> None:
    """Delete the trip. Its transactions go back to regular spending."""
    if repo.get_trip(trip_id) is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    repo.delete_trip(trip_id)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")