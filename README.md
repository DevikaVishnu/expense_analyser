# Expense Analyser

[![Tests](https://github.com/DevikaVishnu/expense_analyser/actions/workflows/tests.yml/badge.svg)](https://github.com/DevikaVishnu/expense_analyser/actions/workflows/tests.yml)
![Python 3.11 | 3.12 | 3.13](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A self-hosted personal finance analyser. It reads bank and credit-card statement PDFs, normalizes them into one transaction history, learns your categories as you go, and shows where your money went. Your financial data never goes to a third-party service.

![Demo: browsing a category breakdown, opening the Train sub-category breakdown, reassigning a transaction's category live, switching months, and toggling dark mode](docs/demo.gif)

*(Demo uses fabricated data, not real statements.)*

**Stack:** Python · pdfplumber · Pydantic · SQLite · FastAPI · vanilla JS · pytest + GitHub Actions

## Why this exists

Most personal finance tools (Mint, Copilot, Monarch) ask you to hand your bank credentials to a third-party company. This project is **self-hosted**: your statements and data stay on infrastructure you control.

It's also built to be **generic**, not hardcoded to one bank. Statement layouts vary a lot between banks, cards, and even export formats for the same account, so each layout is handled by its own small parser behind a common interface.

## Design highlights

- **Money is stored as integer cents, never float.** This avoids rounding drift when summing thousands of transactions. Formatting to dollars happens only at the display edge; the API returns raw cents.
- **Re-ingesting is safe.** Each transaction has a content hash with a `UNIQUE` constraint, and inserts use `INSERT OR IGNORE`, so overlapping or repeated statements never create duplicates.
- **New banks don't touch shared code.** Supporting a new statement layout takes one `StatementParser` subclass and one registry entry.
- **Categorization learns from you.** The first time a merchant appears you're asked once. After that, a merchant rule auto-applies to every future transaction from that merchant, including refunds.
- **Reports measure spending, not cash flow.** Income and large irregular payments (e.g. tuition) are kept out of the headline monthly total but still shown on their own lines.
- **Accessible UI.** Category badges are colorblind-safe, and color is never the only way a value is shown.
- **Tested in CI** on Python 3.11–3.13. Design notes and lessons learned are written up in [`LEARNINGS.md`](LEARNINGS.md).

## Quick start

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pytest
```

Put statement PDFs under `expense_reports/` (see [Folder convention](#folder-convention-for-statements)), then start the dashboard:

```bash
uvicorn expense_analyser.api:app --reload
```

Open <http://127.0.0.1:8000/> and click **Import statements**. New transactions are categorized straight away: by your merchant rules where you have them, and with a suggested category where the app can make a good guess. Your spending is visible immediately. **Needs review** lists what the app guessed or couldn't place, one row per merchant; confirm the suggestions with one click, or pick a category yourself. Each answer becomes a rule, so the next import needs fewer.

Everything also works from the terminal:

```bash
python3 -m expense_analyser.ingest           # 1. parse new PDFs and auto-categorize them
python3 -m expense_analyser.categorization   # 2. review suggestions and anything uncategorized
python3 -m expense_analyser.reporting        # 3. terminal + CSV reports
```

The dashboard runs at <http://127.0.0.1:8000/>, and interactive API docs are at <http://127.0.0.1:8000/docs>.

## Usage

### Ingest

```bash
python3 -m expense_analyser.ingest
```

This walks `expense_reports/`, picks the right parser for each folder, and writes to `expenses.db` in the project root. Folders with no matching parser are skipped with a warning instead of stopping the run. You only need flags to use different locations. Replace the `<...>` placeholders with real paths; the database's parent folder must already exist, since SQLite creates the file but not missing folders:

```bash
python3 -m expense_analyser.ingest --expense-reports-dir <statements-folder> --db-path <folder>/expenses.db
```

### Categorize

```bash
python3 -m expense_analyser.categorization
```

It keeps the number of decisions small:

1. **Automatic:** deposits and merchants you've categorized before are labeled without asking. Refunds follow their original purchase.
2. **Grouped by merchant:** everything else is grouped, so ten Instacart orders are one decision, not ten. Order and store numbers are ignored when matching merchants.
3. **Suggested:** each group gets a suggested category where possible, based on how you've categorized other merchants of the same brand, a table of well-known merchants, or, for Zelle, the payment's memo. All suggestions are shown in one list. Press Enter to accept them all, or type the numbers of the ones you want to decide yourself.
4. **Asked:** only what's left is asked about, one merchant at a time. Type `each` to split a merchant into one question per transaction.

Every answer is saved as a merchant rule, so a merchant is only ever asked about once. Two exceptions: Zelle payments (the right category depends on the memo, not the person), and `To Investigate`, a holding category for transactions you don't recognize yet.

Other modes:

| Command | What it does |
|---|---|
| `--recategorize "search term"` | Change the category of every transaction whose description contains the term. Use it to fix a merchant rule that was set wrong. |
| `--review-month 2026-01` | Show a month's total spend and every transaction in it, and fix any categories on the spot. |
| `--review-category "Groceries"` | Show every transaction in a category and its running total, and move outliers elsewhere. Use it when a category's total looks wrong. |

`--review-category` is the tool for merchant-key collisions, where two different real merchants normalize to the same key and one ends up in the wrong category. It also understands category groups: `--review-category "Train"` shows the combined Subway/Amtrak/LIRR transactions, each labeled with its real sub-category.

### Report

```bash
python3 -m expense_analyser.reporting
```

This prints spend-by-category, spend-by-month, and spend-by-month-and-category to the terminal, and writes matching CSVs to `reports/`. `--db-path` and `--reports-dir` can be overridden.

### Web dashboard

```bash
uvicorn expense_analyser.api:app --reload
```

The dashboard has a month sidebar, KPI tiles (total spend, transaction count, top category), a category breakdown with percentage bars, a drill-down into grouped categories, and a transaction table. Clicking a transaction's category pill reassigns it live, and the change updates the merchant rule the same way the CLI does.

**Import statements** (top right) loads any new PDFs from the statements folder and categorizes them. **Needs review** (top of the sidebar, with a count) lists every merchant whose transactions are uncategorized or carry an unconfirmed suggestion. Each row shows a few sample transactions, the suggested category with the reason for it (less certain ones are flagged "Worth a check"), a category picker, and a Confirm button. **Confirm all suggestions** accepts every pre-filled row at once. Choose **+ New category…** in the picker to create one.

### Trips

Holiday spending can be kept apart from regular spending without losing its categories: a dinner abroad is still Eat Out, it just doesn't inflate your regular Eat Out. Click **+ New trip** in the sidebar, give it a name and dates, and click **Find transactions**. The app proposes everything bought in that window, with a reason for each:

- It goes by the **purchase date** printed in card descriptions (`CHECKCARD 0821 ...`), not the posting date, because charges can post days after you bought something.
- **Regular payments** that carry on while you're away (subscriptions, courses, transfers, income, refunds) are proposed as *not* part of the trip.

Tick or untick anything, then save. Trip spending is left out of the monthly total and the category chart, and shows as its own line (`Trip: <name>`) instead. Each trip has its own page with a category breakdown, a **Remove** button per transaction, and **Delete trip**, which puts everything back into regular spending.

## Architecture

```
PDF statement  --(parser)-->  Transaction  --(repository)-->  SQLite  -->  CLI reports / FastAPI + web UI
```

**→ [Interactive architecture diagram](https://devikavishnu.github.io/expense_analyser/architecture.html)**: click any component to open its source file.

| Module | Responsibility |
|---|---|
| [`models.py`](expense_analyser/models.py) | `Transaction`, the schema every statement format is normalized into. Amounts are integer cents. |
| [`parsers/base.py`](expense_analyser/parsers/base.py) | `StatementParser`, the abstract base class. Each layout gets a subclass that turns its PDF into a list of `Transaction`s. Nothing else needs to know how any layout looks. |
| [`parsers/registry.py`](expense_analyser/parsers/registry.py) | `PARSER_REGISTRY`, which maps a folder key (e.g. `"NorthwindFederal_checking/bank_statement"`) to its parser class. |
| [`storage.py`](expense_analyser/storage.py) | `TransactionRepository`, a thin SQLite wrapper with idempotent inserts. |
| [`ingest.py`](expense_analyser/ingest.py) | Ingestion CLI: walks `expense_reports/`, looks up parsers, stores results. |
| [`categorization.py`](expense_analyser/categorization.py) | Categorization CLI and merchant rules. Also defines `CATEGORY_GROUPS` and `SEPARATE_CATEGORIES`. |
| [`trips.py`](expense_analyser/trips.py) | Trip proposals: purchase-date parsing and which transactions belong to a trip |
| [`suggestions.py`](expense_analyser/suggestions.py) | Suggests a category for a merchant with no rule yet, from your own history, a keyword table, or a Zelle memo. Proposes only; never writes. |
| [`reporting.py`](expense_analyser/reporting.py) | Spend reports for the terminal and CSV. |
| [`formatting.py`](expense_analyser/formatting.py) | `format_amount`, the shared cents → dollar-string helper. |
| [`api.py`](expense_analyser/api.py) + [`static/`](expense_analyser/static) | FastAPI backend and a vanilla JS frontend with no framework or charting library. |

### Reporting rules

- Amounts are summed **net of refunds** within each category and month.
- The monthly total is **expenditure, not net cash flow**. `Income` and anything in `SEPARATE_CATEGORIES` (large, irregular payments like tuition) are left out of the headline number but still appear as their own lines in the category breakdown.
- **Category groups** roll related categories into one line. Subway, Amtrak and LIRR transactions keep their real category in storage, but reports show them combined as `Train`. No transaction is ever stored as `Train` itself.
- In the dashboard, a group's drill-down shows each sub-category's **net** total, so a refund larger than its original charge stays visible instead of quietly shrinking the group total.

### API

All amounts are returned as integer cents. Formatting is left to the client.

| Endpoint | Returns |
|---|---|
| `GET /api/months` | Expenditure and separate-category totals per month |
| `GET /api/categories` | Every known category (the fixed list plus any ever assigned) |
| `GET /api/months/{month}/categories` | Chart breakdown for a month. Excludes `Income` and `SEPARATE_CATEGORIES`, since one huge payment would make the chart unreadable; both still appear in the KPI tiles and CLI reports. |
| `GET /api/months/{month}/categories/{group}` | A group's real sub-categories for that month (empty for an ordinary category) |
| `GET /api/months/{month}/transactions` | That month's transactions |
| `PATCH /api/transactions/{transaction_id}` | Updates a transaction's category and its merchant rule |
| `GET /api/review` | Transactions waiting for review, grouped by merchant, each with its suggested category (if any) and the reason for it |
| `POST /api/review/confirm` | Confirms one or more `{transaction_ids, category}` decisions and saves them as merchant rules. Checks every id before writing anything. |
| `GET /api/trips`, `GET /api/trips/{id}` | Trips with totals; one trip's category breakdown and transactions |
| `GET /api/trips/proposal?start=&end=` | Transactions bought in that window, each with a proposed include/exclude and the reason. Saves nothing. |
| `POST /api/trips` | Creates a trip from a name, dates and the chosen transaction ids |
| `DELETE /api/trips/{id}/transactions/{transaction_id}`, `DELETE /api/trips/{id}` | Moves one transaction, or the whole trip, back to regular spending |
| `POST /api/import` | Ingests new statement PDFs from the statements folder (`EXPENSE_REPORTS_DIR`, default `expense_reports`), then auto-categorizes |

### Folder convention for statements

```
expense_reports/<account_id>/<document_type>/*.pdf
```

For example, `expense_reports/NorthwindFederal_checking/bank_statement/` and `expense_reports/NorthwindFederal_checking/transaction_history/`. (Bank names in this repo, like Northwind Federal and Contoso Bank, are fictitious placeholders.)

Your own folders don't have to use these account ids. To keep your real bank's name locally, add `expense_reports/folder_aliases.toml` mapping your folder name to the account id the parser expects, one line per account:

```toml
MyBank_checking = "NorthwindFederal_checking"
```

The file sits inside `expense_reports/`, which is gitignored, so it's never committed.

One real account can have PDFs in more than one layout, such as a mailed statement and a web transaction-history export. So `account_id` (which account the money moved through) is kept separate from `document_type` (which layout the file uses). Every parser for the same account tags its output with the same `account_id`, so analysis groups correctly whichever format a transaction came from.

`expense_reports/` and the SQLite database (`*.db`) are both gitignored, so real statements and parsed transactions are never committed.

## Features

- Pluggable statement parsers through `StatementParser` and a registry
- `NorthwindFederalStatementParser` for the official bank statement format
- `ContosoBankStatementParser` for Contoso Bank checking statements. It checks that the parsed transactions add up to the statement's beginning and ending balances.
- SQLite storage with idempotent inserts
- Ingestion CLI
- Categorization CLI with learned merchant rules, suggested categories, merchant grouping, one-step bulk accept, and review modes
- Spend reports (terminal and CSV)
- FastAPI backend: months, categories, group breakdowns, transactions, live category updates
- Web dashboard: statement import, a Needs review screen with one-click confirmation, KPI tiles, category breakdown, group drill-down, live category reassignment, dark mode
- Trips: holiday spending reported apart from regular spending, proposed by purchase date and confirmed by you
- Suggested categories are counted in totals right away and marked (dashed outline) until confirmed
- Interactive architecture diagram linked to the source

## Roadmap

- Parser for the NorthwindFederal checking transaction-history export (a second layout for an account already supported)
- Self-hostable packaging (Docker Compose) for one-command startup and phone access

## License

[MIT](LICENSE)
