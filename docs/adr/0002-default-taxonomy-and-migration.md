# ADR 0002: Default category taxonomy and opt-in migration

- **Status:** Accepted
- **Date:** 2026-12-21
- **Supersedes:** the category list in [ADR 0001](0001-category-taxonomy.md). Its two-level model (every category has a group and a kind) stands.

## Context

The app is being published for people other than its author. Its categories had grown from one person's spending (`Eat Out`, `Uber`, `LIRR`, `University Payments`) and were defined in four places: the backend list, a hard-coded group map in the dashboard, the trip rules, and the reporting rules. They also had no place for money that leaves a checking account without being itemized: credit card payments and cash withdrawals were either spending (counted twice once the card's purchases are known) or nothing.

## Decision

**One definition.** [`taxonomy.py`](../../expense_analyser/taxonomy.py) is the single source of truth for categories, groups, kinds and legacy names. The backend, the `expense-analyser` CLI (`categories`) and the dashboard (`GET /api/taxonomy`) all read it.

**Fifteen groups, 41 categories.** Groups are what a monthly report shows; each one expands into its categories. The shape follows Plaid's personal finance category taxonomy (primary and detailed levels; we used its v2 list as a reference, not a dependency), trimmed to what a checking-account statement can tell apart, and matches what consumer bank spending tools show.

| Group | Categories |
|---|---|
| Groceries | Groceries |
| Dining | Restaurants, Coffee Shops |
| Transportation | Public Transit, Rideshare & Taxis, Gas & EV Charging, Parking & Tolls, Vehicle Maintenance |
| Travel | Flights, Lodging, Other Travel |
| Shopping | General Merchandise, Clothing & Accessories, Electronics, Home Goods |
| Housing | Rent & Mortgage, Home Maintenance |
| Bills & Utilities | Utilities, Internet & Phone, Subscriptions, Insurance |
| Health & Wellness | Pharmacy, Medical & Dental, Fitness |
| Personal Care | Hair & Beauty, Laundry & Dry Cleaning |
| Entertainment | Entertainment |
| Education | Courses & Books, Tuition & Fees |
| Gifts & Donations | Gifts, Charity |
| Family & Pets | Childcare, Pets |
| Fees & Finance | Bank Fees, Loan Payments, Credit Card Payments, Taxes |
| Other | Cash Withdrawal, Professional Services, Miscellaneous, To Investigate |

`Income` and `Account Transfer` have no group.

**Kinds decide what counts.** `spending` is in the monthly total. `separate` (Tuition & Fees, Taxes) is real spending reported on its own line, so a large payment doesn't swamp the month. `outflow` (Credit Card Payments, Cash Withdrawal) is a new kind: money that left the account whose purchases the statement doesn't itemize; it is reported as *cash outflows*, never as spending. `income` and `transfer` are left out. Taxes stay visible as a separately tracked expense rather than vanishing into "not spending".

**Public Transit is the default; detail is kept.** New users get one Public Transit category. Existing `Subway`, `LIRR`, `NJT`, `Bus` and `Amtrak` categories keep their names and roll up under Transportation until the user merges them.

**Legacy names keep working unmigrated.** Each old name maps to a new category (`Eat Out` → Restaurants, `University Payments` → Tuition & Fees, and so on) and takes that category's group and kind, which for every old name is the kind it already had. So an unmigrated database reports exactly the same totals, and typing an old name when categorizing files it under the new one.

**Migration is opt-in, backed up, verified and idempotent.** `expense-analyser migrate-categories` previews; `--apply` changes the database:

1. If nothing needs renaming, it changes nothing and makes no backup.
2. Otherwise it writes a full copy, `expenses.backup-<date>-before-taxonomy.db`, next to the database.
3. In one transaction it renames categories on transactions and merchant rules, leaving each transaction's status (confirmed or suggested) and trip untouched.
4. It compares a snapshot from before and after: per month, the totals of regular spending, each kept-separate category, outflows, income, transfers and each trip, plus the transaction count, trip links, merchant rule count and status counts. Any difference rolls the whole transaction back.
5. It records the taxonomy version in `PRAGMA user_version`.

`--merge-transit` also merges transit detail into Public Transit. `--map OLD=NEW` renames a custom category; a mapping that would change a category's kind (and so the totals) is refused. Custom categories are never renamed without `--map`.

**Keyword suggestions are conservative.** New rules match only names that are unambiguous on a bank statement (`SHELL OIL`, not `SHELL`; `CHEWY.COM`, not `CHEWY`; `TARGET` only as a whole word; `BP` and `SPECTRUM` not at all, since they turn up in unrelated names). An unmatched merchant gets no suggestion rather than a wrong one.

## Consequences

- Checking statements alone can't say what a credit card payment or cash withdrawal bought. Those amounts are shown as outflows, so the monthly spending total understates spending made by card or in cash. Importing the card statements themselves would fix this and isn't supported yet.
- A trip's cash withdrawals still count toward the trip, since cash taken out abroad is trip money.
- Old names stay in `LEGACY_RENAMES` indefinitely; they cost a dictionary entry and keep old databases and habits working.
- Changing a category's kind later needs a new migration with its own verification, not an edit to `taxonomy.py` alone.
