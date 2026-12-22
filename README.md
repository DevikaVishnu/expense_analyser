# Expense Analyser

[![Tests](https://github.com/DevikaVishnu/expense_analyser/actions/workflows/tests.yml/badge.svg)](https://github.com/DevikaVishnu/expense_analyser/actions/workflows/tests.yml)
![Python 3.11 | 3.12 | 3.13](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**See where your money goes, without giving your bank login to anyone.**

Expense Analyser reads the PDF statements you download from your bank, puts every transaction from every account into one place, sorts them into categories, and shows your spending month by month in a dashboard that runs on your own computer. Your statements and data never leave your machine.

![Demo, using made-up data: opening the Dining group to see Restaurants and Coffee Shops, filing an uncategorized purchase under Home Maintenance as the Housing total updates, viewing a month with taxes and a trip kept separate and a credit card payment listed as a cash outflow, opening the Lisbon trip, and switching to dark mode](docs/demo.gif)

*(Demo uses fabricated data, not real statements.)*

## What it does

- **Reads bank statement PDFs.** No bank login, no third-party aggregator. Download your monthly statements, drop them in a folder, click Import.
- **Categorizes for you, and learns.** Merchants you've categorized before are filed automatically. New ones get a suggested category based on your own history, so most months you only confirm a short list.
- **Shows your real spending.** Transfers between your own accounts, income, and big one-off payments (like tuition and taxes) are kept out of your monthly total, so months compare fairly. They're still shown, in a separate tile.
- **Keeps trips separate.** Mark a holiday, and its spending is reported on its own instead of inflating that month's food and transport.
- **Combines accounts.** Several bank accounts end up in one history, and money moved between them isn't counted as spending.

## Getting started

You need **Python 3.11 or newer**.

**1. Install**

```bash
git clone https://github.com/DevikaVishnu/expense_analyser.git
cd expense_analyser
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

**2. Add your statements**

Download your monthly statement PDFs from your bank's website and put them in `expense_reports/`, one folder per account and one sub-folder per statement type:

```
expense_reports/
├── NorthwindFederal_checking/
│   └── bank_statement/
│       ├── 2026_01_jan.pdf
│       └── 2026_02_feb.pdf
└── ContosoBank_checking/
    └── bank_statement/
        └── 2026_01_jan.pdf
```

The folder names tell the app which parser reads the files (see [Supported statements](#supported-statements)). File names can be anything.

**3. Start the dashboard**

```bash
uvicorn expense_analyser.api:app --reload
```

Open <http://127.0.0.1:8000/> and click **Import statements**.

**4. Review**

Click **Needs review** in the sidebar. Each row is one merchant, with a suggested category already picked. Check the list, click **Confirm all suggestions**, and choose a category for anything the app couldn't guess. Every answer is remembered, so your next import needs far fewer.

## Your monthly routine

1. Download last month's statements into the same folders.
2. Click **Import statements**. Re-importing old files is safe: duplicates are skipped.
3. Confirm what's in **Needs review** (usually a handful of new merchants).
4. Pick the month in the sidebar to see where the money went.

## Using the dashboard

| Where | What it's for |
|---|---|
| **Import statements** (top right) | Loads any new PDFs and categorizes them straight away. |
| **Needs review** (sidebar, with a count) | Everything that's uncategorized or has an unconfirmed suggestion, one row per merchant. Uncertain suggestions say **Worth a check**. Use **+ New category…** in the picker to create a category. |
| **Months** (sidebar) | A month's **Total spend**, transaction count, top category, and a breakdown by category. Click a category to see its transactions. |
| **Kept separate** tile | That month's big one-off payments and trips. Shown, but not counted in Total spend or the comparison with last month. |
| **Trips** (sidebar) | Click **+ New trip**, enter a name and dates, and click **Find transactions**. The app proposes what was bought on the trip; tick or untick, then save. Each trip has its own page. |

**Fixing a category:** open the month, click the category, then click the transaction's category pill and pick the right one. The merchant's rule is updated too, so future imports get it right. To fix *every* past transaction from a merchant at once, use `--recategorize` (see [Command line](#command-line)).

Categories that are only a suggestion show a **dashed outline** until you confirm them. They already count in your totals, so the dashboard is useful before you've reviewed anything.

## How it decides

**Merchant rules.** When you categorize a merchant, that becomes a rule: every future transaction from it is filed the same way, including refunds. Order numbers and store numbers are ignored, so all your Amazon orders count as one merchant.

**Suggestions.** For a merchant with no rule yet, the app suggests a category from, in order:
1. how you've categorized other merchants of the same brand (a new Starbucks location gets your Starbucks category),
2. a built-in list of well-known merchants,
3. the memo on a Zelle payment (`for "groceries"` suggests Groceries).

Suggestions never invent new categories and never become rules until you confirm them.

**What counts as spending.**

| Kind | Examples | In Total spend? |
|---|---|---|
| Regular spending | Groceries, Restaurants, Subscriptions | Yes |
| Kept separate | Tuition & Fees, Taxes, trips | No, shown in the **Kept separate** tile |
| Cash outflows | Credit Card Payments, Cash Withdrawal | No, listed on their own: see below |
| Transfers between your accounts | `Account Transfer` | No. The spending happens later, from the other account. |
| Income | Salary, deposits | No |

**Cash outflows.** A checking statement shows a credit card payment or an ATM withdrawal as one amount, not what it bought. These are listed apart from spending so nothing is counted twice, which means your Total spend leaves out anything you bought by card or with cash. Card statements aren't supported yet.

**Categories.** 41 categories in 15 groups, plus Income and Account Transfer (groups: Groceries, Dining, Transportation, Travel, Shopping, Housing, Bills & Utilities, Health & Wellness, Personal Care, Entertainment, Education, Gifts & Donations, Family & Pets, Fees & Finance, Other). A month shows groups; click one to see its categories. `expense-analyser categories` lists them all with definitions. You can still create your own.

**Upgrading from older category names.** Names from earlier versions (Eat Out, Uber, University Payments, Subway, …) keep working and report the same totals. To rename them, run `expense-analyser --data-dir DIR migrate-categories` to preview, then add `--apply`. It backs up the database first, checks every month's totals are unchanged, and undoes everything if they aren't. Subway, LIRR and other transit lines stay as they are unless you add `--merge-transit`. See [ADR 0002](docs/adr/0002-default-taxonomy-and-migration.md).

Two special categories: **To Investigate**, for anything you don't recognize yet (it counts as spending, but never becomes a rule), and **Miscellaneous**, for small things with no better home.

## Supported statements

Each statement layout has its own small parser. The repo ships with two, for US checking-account statements (limitations are listed in [`statement-formats.md`](skill/expense-analyser/references/statement-formats.md)):

| Folder | Parser |
|---|---|
| `NorthwindFederal_checking/bank_statement` | [`NorthwindFederalStatementParser`](expense_analyser/parsers/northwind_federal_statement.py) |
| `ContosoBank_checking/bank_statement` | [`ContosoBankStatementParser`](expense_analyser/parsers/contoso_bank_statement.py), which also checks every statement adds up to its opening and closing balances |

The bank names are fictitious placeholders; the layouts are real.

**Using your own folder names.** To name folders after your actual bank, map them in `expense_reports/folder_aliases.toml`. The file stays on your machine, because `expense_reports/` is never committed:

```toml
MyBank_checking = "NorthwindFederal_checking"
```

**Adding your bank.** Write one subclass of [`StatementParser`](expense_analyser/parsers/base.py) whose `parse()` turns a PDF into a list of `Transaction`s, and add one line to [`PARSER_REGISTRY`](expense_analyser/parsers/registry.py). Nothing else changes. The two existing parsers and their tests are good templates.

## Command line

Everything in the dashboard also works from the terminal:

```bash
python3 -m expense_analyser.ingest           # import new PDFs and auto-categorize them
python3 -m expense_analyser.categorization   # review suggestions and anything uncategorized
python3 -m expense_analyser.reporting        # spending reports in the terminal, plus CSVs in reports/
```

`categorization` shows every suggestion in one list (press Enter to accept them all, or type the numbers you want to decide yourself), then asks about the rest one merchant at a time. Type `each` to split a merchant into one question per transaction.

Run each as `python3 -m expense_analyser.<command> <options>`:

| Command | What it does |
|---|---|
| `categorization --recategorize "STARBUCKS"` | Change every transaction whose description contains the term, and its merchant rule. Use it to fix a rule that was set wrong. |
| `categorization --review-month 2026-01` | Show a month's total and every transaction in it, and fix categories on the spot. |
| `categorization --review-category "Groceries"` | Show every transaction in a category with a running total, and move outliers elsewhere. |
| `ingest --expense-reports-dir <folder> --db-path <folder>/expenses.db` | Use a different statements folder or database. The database's folder must already exist. |

## For scripts and AI agents

`expense-analyser` is a second command line over the same code, made for scripts and AI agents. It never asks questions, and every command prints one JSON object. Install it with pip (Python 3.11+):

```bash
pip install "https://github.com/DevikaVishnu/expense_analyser/archive/refs/tags/v0.1.0.tar.gz"
# or, from a checkout: pip install .
```

Every command needs a data directory, from `--data-dir` or `EXPENSE_ANALYSER_DATA_DIR`. It uses the same layout as this repo (`expense_reports/`, `expenses.db`, `reports/`), so pointing it at your checkout uses your existing data.

```bash
expense-analyser --data-dir ~/expense-analyser-data init       # create the folders
expense-analyser --data-dir ~/expense-analyser-data import     # exit 2 if some statements couldn't be read
expense-analyser --data-dir ~/expense-analyser-data review     # counts; --details lists merchants and ids
expense-analyser --data-dir ~/expense-analyser-data confirm --set ID=Groceries
expense-analyser --data-dir ~/expense-analyser-data report --month 2026-01
expense-analyser --data-dir ~/expense-analyser-data dashboard  # the dashboard, on 127.0.0.1
```

Its output is private by default: counts, totals and category names only. Merchant names and statement text appear only with `--details`. It never confirms a suggested category on its own: `confirm` takes a category per merchant, or accepts all suggestions only with the `review_token` of the list that was shown. Only `import` creates a database, so a mistyped path can't produce empty reports.

The [`skill/`](skill/) folder packages this as an agent skill for Claude Code, Codex and other agents that read `SKILL.md`. `python3 skill/build_zip.py` checks it against Agensi's packaging rules and builds the upload ZIP.

## Privacy

- Everything runs locally. No bank credentials, no external services, no telemetry.
- Your data is one SQLite file, `expenses.db`, in the project folder.
- `expense_reports/` and `*.db` are gitignored, so statements and transactions can't be committed by accident.
- When an AI agent runs `expense-analyser`, it sees only the command output: totals by default, merchant names only with `--details`. The dashboard never passes through the agent.

## For developers

**Stack:** Python · pdfplumber · Pydantic · SQLite · FastAPI · vanilla JS · pytest + GitHub Actions

```bash
pytest                                       # run the tests
```

Design notes and lessons learned are in [`LEARNINGS.md`](LEARNINGS.md); decisions are recorded in [`docs/adr/`](docs/adr/).

### Design highlights

- **Money is integer cents, never float.** No rounding drift when summing thousands of transactions. Formatting to dollars happens only at the display edge; the API returns raw cents.
- **Re-importing is safe.** Each transaction has a content hash with a `UNIQUE` constraint, and inserts use `INSERT OR IGNORE`, so overlapping statements never create duplicates. Import also warns if one statement contains two identical transactions, since only one could be stored.
- **New banks don't touch shared code.** One `StatementParser` subclass and one registry entry.
- **Suggest, then confirm.** Import fills in suggested categories (`category_status = "suggested"`) so totals are complete immediately; only a confirmation creates a merchant rule.
- **Accessible UI.** Category badges are colorblind-safe, and color is never the only way a value is shown.
- **Tested in CI** on Python 3.11–3.13.

### Architecture

```
PDF statement --(parser)--> Transaction --(repository)--> SQLite --> CLI reports / FastAPI + web UI
```

**→ [Interactive architecture diagram](https://devikavishnu.github.io/expense_analyser/architecture.html)**: click any component to open its source file.

| Module | Responsibility |
|---|---|
| [`models.py`](expense_analyser/models.py) | `Transaction`, the schema every statement format is normalized into. Amounts are integer cents. |
| [`parsers/`](expense_analyser/parsers) | `StatementParser` base class, one subclass per layout, and `PARSER_REGISTRY` mapping folder keys to parsers. |
| [`storage.py`](expense_analyser/storage.py) | `TransactionRepository`, a thin SQLite wrapper. Upgrades older databases on open. |
| [`ingest.py`](expense_analyser/ingest.py) | Walks `expense_reports/`, picks parsers, stores results, then auto-categorizes. |
| [`categorization.py`](expense_analyser/categorization.py) | Merchant keys and rules, auto-categorization, the review flow, and the categorization CLI. |
| [`suggestions.py`](expense_analyser/suggestions.py) | Suggests a category from your history, a keyword table, or a Zelle memo. Proposes only; never writes. |
| [`trips.py`](expense_analyser/trips.py) | Trip proposals: purchase-date parsing and which transactions belong to a trip. |
| [`reporting.py`](expense_analyser/reporting.py) | Spending reports for the terminal and CSV. |
| [`api.py`](expense_analyser/api.py) + [`static/`](expense_analyser/static) | FastAPI backend and a vanilla JS frontend with no framework or charting library. |
| [`cli.py`](expense_analyser/cli.py) | `expense-analyser`, the JSON command line for scripts and agents. |

### Reporting rules

- Amounts are summed **net of refunds** within each category and month.
- Categories, groups and kinds are defined once, in [`taxonomy.py`](expense_analyser/taxonomy.py).
- The monthly total is **regular spending, not cash flow**: `income` and `transfer` kinds are left out; `separate` kinds (Tuition & Fees, Taxes), trips and `outflow` kinds (Credit Card Payments, Cash Withdrawal) are left out and reported on their own lines.
- **Groups** roll regular-spending categories into one line (Restaurants and Coffee Shops show as `Dining`) while each transaction keeps its real category. A group's drill-down shows each member's **net** total, so a refund larger than its charge stays visible.

### API

All amounts are integer cents. Interactive docs are at <http://127.0.0.1:8000/docs> while the server is running.

| Endpoint | Returns |
|---|---|
| `GET /api/months` | Regular spending, kept-separate and cash outflow totals per month |
| `GET /api/taxonomy` | Groups, categories, kinds and legacy names |
| `GET /api/categories` | Every category you can pick |
| `GET /api/months/{month}/categories` | A month's regular spending by group |
| `GET /api/months/{month}/categories/{group}` | A group's categories for that month |
| `GET /api/months/{month}/transactions` | That month's transactions |
| `PATCH /api/transactions/{transaction_id}` | Updates a transaction's category and its merchant rule |
| `POST /api/import` | Ingests new PDFs from `EXPENSE_REPORTS_DIR` (default `expense_reports`), then auto-categorizes |
| `GET /api/review` | Transactions waiting for review, grouped by merchant, with suggestions and reasons |
| `POST /api/review/confirm` | Confirms `{transaction_ids, category}` decisions and saves merchant rules. Checks every id before writing. |
| `GET /api/trips`, `GET /api/trips/{id}` | Trips with totals; one trip's breakdown and transactions |
| `GET /api/trips/proposal?start=&end=` | Proposed trip transactions with reasons. Saves nothing. |
| `POST /api/trips` | Creates a trip from a name, dates and transaction ids |
| `DELETE /api/trips/{id}/transactions/{transaction_id}`, `DELETE /api/trips/{id}` | Moves one transaction, or a whole trip, back to regular spending |

Set `EXPENSE_DB_PATH` to use a database other than `expenses.db`.

## Roadmap

- **Merchants screen:** every merchant and its category on one page, to spot and fix mistakes across all past transactions at once
- **Undo** for "Confirm all suggestions"
- Parser for the Northwind Federal transaction-history export (a second layout for an account already supported)
- Docker Compose packaging for one-command startup and phone access

## License

[MIT](LICENSE)
