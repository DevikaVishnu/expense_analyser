---
name: expense-analyser
description: Analyse the user's bank statement PDFs on their own computer with the expense-analyser command line. Use when the user wants to import bank statements, categorize transactions, see monthly spending by category, or open a local spending dashboard. Supports two US checking-account statement layouts (see references/statement-formats.md).
---

# Expense Analyser

expense-analyser reads bank statement PDFs, stores transactions in a local SQLite file, categorizes them, and reports monthly spending. All processing happens on the user's computer. Every command prints one JSON object and never waits for input.

## Privacy

Statement data reaches the model only through the command output you read. So:

- Read the user's data only through `expense-analyser` commands. Statement PDFs, `expenses.db` and the CSV files stay unopened.
- Default output is counts, totals and category names. `--details` (on `import` and `review`) adds merchant names and statement text: run it only after the user agrees to share those in this conversation.
- The dashboard is the fully local alternative: its pages never pass through you.

## Steps

### 1. Install

Run `expense-analyser --version`. If it prints `expense-analyser 0.1.0`, go to step 2.

Otherwise check `python3 --version` is 3.11 or newer, then install the pinned release:

```bash
pipx install "https://github.com/DevikaVishnu/expense_analyser/archive/refs/tags/v0.1.0.tar.gz"
```

Without pipx, use a virtual environment and call its executable by full path from then on:

```bash
python3 -m venv ~/.expense-analyser-venv
~/.expense-analyser-venv/bin/pip install "https://github.com/DevikaVishnu/expense_analyser/archive/refs/tags/v0.1.0.tar.gz"
~/.expense-analyser-venv/bin/expense-analyser --version
```

(On Windows the executable is `%USERPROFILE%\.expense-analyser-venv\Scripts\expense-analyser.exe`.)

Done when `--version` prints `expense-analyser 0.1.0`.

### 2. Choose the data directory

Ask the user where to keep their data; suggest `~/expense-analyser-data`. An existing expense_analyser checkout works too: it already has this layout.

Pass `--data-dir DIR` on every command. Shell state often doesn't carry between your commands, so an exported `EXPENSE_ANALYSER_DATA_DIR` can silently vanish.

Run `expense-analyser --data-dir DIR status`. If `initialized` is false or the directory doesn't exist, run `init`, which creates `DIR/expense_reports/` with one folder per supported statement format.

If `status` lists `legacy_categories`, the database uses older category names. They report correctly as they are. Mention it once; if the user wants them renamed, run `migrate-categories` and show the preview, then run it again with `--apply` only after they agree. It backs up the database first.

Done when `status` shows `"initialized": true`.

### 3. Add statements

Tell the user which folder each statement goes in: `statement_folders` from `init`, or `supported_formats` from `status`. The user copies their PDFs there; file names don't matter. If their bank isn't one of the supported formats, or they want to keep their real bank's name as the folder name, read [references/statement-formats.md](references/statement-formats.md) before going further.

Done when `status` lists a `pdf_count` above 0 for a folder whose `parser` isn't null.

### 4. Import

Run `expense-analyser --data-dir DIR import`. Re-running is always safe: duplicates are skipped.

- Exit 0: report `added`, `statements_read`, and `needs_review` to the user.
- Exit 2 (`"status": "partial"`): the files in `failed` were not imported, and nothing from them was stored; everything else was. Tell the user which files failed and why.
- Exit 1: an error; act on `error.code` (see [references/commands.md](references/commands.md)).

Also report every entry in `skipped` (folders with no parser, PDFs in the wrong place) and `warnings` (lines the parser couldn't read, balances that don't add up). These mean transactions may be missing.

Done when every failed, skipped and warning entry has been reported to the user.

### 5. Review categories

Run `expense-analyser --data-dir DIR review` for the counts. If `merchants_waiting` is 0, go to step 6.

Offer the user two ways to review:

- **Dashboard** (fully local): step 7, then the **Needs review** screen.
- **Here in the conversation**: ask first, since merchant names will be shared. With consent, run `review --details` and show the user every merchant: name, transaction count, total, and suggestion if any.

Confirm only what the user decided:

- One merchant: `confirm --set ID=CATEGORY` (repeat `--set` for several). IDs come from `review --details`.
- Every suggestion in the list the user saw, only when they say to accept them all: `confirm --accept-all-suggested --review-token TOKEN`, with the `review_token` from that same list. If it fails with `review_changed`, show the new list and ask again.
- To choose a category, `expense-analyser categories` lists every category with a definition. Categories say what the money was for, not who was paid.
- A category that doesn't exist yet needs `--allow-new-category`; use it only when the user asked for a new category, never to get past a typo.

Done when `review` shows `merchants_waiting` of 0, or the user chooses to stop.

### 6. Report

Run `expense-analyser --data-dir DIR report`, or `report --month YYYY-MM`. Amounts are integer cents; money out is negative. Show them as dollars.

- `spending_cents` is regular spending; it leaves out income, transfers between the user's own accounts, kept-separate categories (Tuition & Fees, Taxes) and trips.
- `groups` breaks `spending_cents` down by group (Dining, Transportation, …), each with its `categories`. Lead with groups; give categories when the user asks about one.
- `kept_separate` lists those kept-separate items and trips for the month.
- `outflows` lists credit card payments and cash withdrawals. They're not in `spending_cents`, because a checking statement doesn't say what they bought: when they're large, tell the user the spending total leaves out purchases made by card or in cash.
- If `needs_review` is above 0, say the totals still include uncategorized or only suggested transactions.

`report --csv` also writes CSV files to `DIR/reports/` for spreadsheets.

### 7. Dashboard

Run `expense-analyser --data-dir DIR dashboard` as a background process: it keeps running. Its first output line is JSON with the `url` (`http://127.0.0.1:8000/` unless you pass `--port`). Give the user the URL. It is reachable only from this computer. Stop the process when the user is finished.
