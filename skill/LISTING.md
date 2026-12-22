# Agensi listing (for the upload form; not part of the ZIP)

- **Name:** expense-analyser (shown as "Expense Analyser")
- **Price:** free
- **Version:** 0.1.0
- **Summary:** Turn your bank statement PDFs into categorized monthly spending, entirely on your own computer.
- **Tags:** finance, personal-finance, budgeting, privacy, local-first
- **Keywords:** bank statements, expense tracking, spending report, categorize transactions, PDF
- **Use cases:**
  - Import monthly bank statement PDFs and see spending by category
  - Review and confirm transaction categories, with rules remembered for next month
  - Keep big one-off payments and trips out of the monthly total
  - Open a local dashboard to browse spending

**Requirements:** Python 3.11+, and statements in one of the two supported US checking-account layouts (see references/statement-formats.md). Installs the open-source expense-analyser package from a pinned GitHub release.

**Checking accounts only:** a credit card payment or ATM withdrawal shows on a checking statement as one amount, not what it bought. These are reported separately as cash outflows and left out of spending, so purchases made by card or in cash aren't in the spending totals.

**Privacy:** statements are parsed and stored on the user's computer; nothing is uploaded by the app. The agent sees only command output: totals and counts by default, merchant names only when the user agrees. The dashboard runs on 127.0.0.1 only.
