# ADR 0001: Two-level category taxonomy with a "kind"

- **Status:** Accepted; its category list is superseded by [ADR 0002](0002-default-taxonomy-and-migration.md), which implements the model
- **Date:** 2026-11-03

## Context

Categories were added by hand, one at a time, as new merchants appeared during interactive categorization. After several hundred transactions, this caused the following problems:

- **Categories were at different levels.** Some were types of spending (`Groceries`), some were merchants (`Uber`, the university's name, `Contoso Bank Expenses`), and some were modes of transport (`Subway`, `LIRR`). Every new merchant was tempted to become a new category.
- **Some categories duplicated each other.** `Courses` / `Upskill` and `Shopping` / `Online purchases` meant the same thing. `NJT` was public transport but wasn't in the `Train` group.
- **`Miscellaneous` was one of the largest categories**, so it was hiding real information.
- **Transfers were counted as spending.** `Contoso Bank Expenses` is money moved to the user's own Contoso Bank account. That isn't spending, and once both accounts are ingested it would be counted on both sides.
- **Special cases were hardcoded in three places.** `INCOME_CATEGORY`, `SEPARATE_CATEGORIES` and `CATEGORY_GROUPS` were three separate rules for one question: *what kind of money movement is this?*

The planned category-suggestion feature (suggest a category for an unseen merchant, then the user verifies it) needs a fixed, well-defined set of labels to choose from. Fixing the taxonomy has to come first.

## Decision

Every category has three attributes:

| Attribute | Meaning |
|---|---|
| `kind` | `spending`, `separate`, `income` or `transfer`. Decides how reports treat the money. |
| `group` | Top-level rollup shown in reports and the dashboard. |
| `category` | The label stored on each transaction and merchant rule. |

Starting taxonomy, a cut-down version of Plaid's *Personal Finance Categories* (two levels: primary and detailed):

| kind | group | category |
|---|---|---|
| spending | Food | Groceries |
| spending | Food | Restaurants |
| spending | Rideshare | Rideshare |
| spending | Public Transit | Subway |
| spending | Public Transit | LIRR |
| spending | Public Transit | NJT |
| spending | Public Transit | Amtrak |
| spending | Shopping | Online |
| spending | Shopping | In-store |
| spending | Shopping | Gifts |
| spending | Health | Pharmacy |
| spending | Personal Care | Salon |
| spending | Personal Care | Laundry |
| spending | Bills | Subscriptions |
| spending | Education | Courses |
| spending | Other | Miscellaneous |
| spending | Other | To Investigate |
| separate | Education | University Payments |
| income | Income | Income |
| transfer | Transfers | Account Transfer |

Rules:

- **Categories describe what the money was for, never who was paid.** The merchant is already in the transaction description.
- **Only `kind = spending` counts toward the headline monthly total.** `separate` is shown on its own line (this replaces `SEPARATE_CATEGORIES`). `income` and `transfer` are left out of spending entirely.
- **Refunds keep the category of the original purchase**, as before. They are not income.
- **Miscellaneous is a temporary holding place, not a permanent home.** The review flow should prompt the user to move anything left in it.
- **To Investigate is for transactions you don't recognize yet.** It counts as spending, so totals aren't understated while a transaction waits. Choosing it never saves a merchant rule, so one odd transaction doesn't send every future one from that merchant there too.
- **Zelle payments never get a merchant rule.** What a person-to-person payment is for depends on its memo, not on who received it, so they are always asked about.
- **The taxonomy is data, not Python constants.** It lives in one place (a `categories` table or a config file) that the CLI, the API and the dashboard all read, so categories can be renamed or merged without changing code.

## Migration of existing categories

A one-off migration script rewrites both `transactions.category` and `merchant_rules.category`, so the user's past answers carry over:

| Old | New |
|---|---|
| Eat Out | Restaurants |
| Groceries | Groceries |
| Uber | Rideshare |
| Subway, LIRR, NJT, Amtrak | Unchanged (they now sit in the `Public Transit` group) |
| Subscriptions | Subscriptions |
| Medicines | Pharmacy |
| Laundry | Laundry |
| Salon | Salon |
| Upskill, Courses | Courses |
| Online purchases | Online |
| Shopping | In-store (check these transactions by hand) |
| Gifts | Gifts |
| Miscellaneous | Miscellaneous (then review each of them) |
| (university name) | University Payments |
| Income | Income |
| Contoso Bank Expenses | Account Transfer, but only once Contoso Bank statements are ingested for every month (see below) |

The script should be idempotent: running it twice must change nothing the second time, the same as ingest.

## Consequences

- Reports get simpler: they filter on `kind` instead of checking three hardcoded lists.
- The `Train` group becomes `Public Transit` and now includes NJT, which had been left out. The drill-down still shows Subway / LIRR / NJT / Amtrak separately. Rideshare is its own group, so there is no combined "all transport" total. That would need a third level, which isn't worth it yet.
- Uber transactions should be checked for Uber Eats, which belongs in Restaurants, not Rideshare.
- **Contoso Bank transfers.** The money moved to the Contoso Bank account is spent from there, but the transfer itself isn't the spending: the purchases made from that account are. The accurate model:
  1. Add a parser for the Contoso Bank statement layout, under `expense_reports/<Contoso account_id>/bank_statement/`.
  2. Backfill Contoso Bank statements for every month already ingested from NorthwindFederal.
  3. Only then relabel `Contoso Bank Expenses` as `Account Transfer` on both sides (outgoing from NorthwindFederal, incoming into Contoso Bank) and categorize the Contoso Bank purchases individually.

  Until step 2 is done, the transfers stay counted as spending. If they were excluded before the purchases were ingested, those months would understate spending by the transferred amount. If they were counted *and* the purchases were ingested, the same money would be counted twice. Switching all months at once avoids both problems.
- The suggestion engine can now choose from a closed, well-defined set of labels.
