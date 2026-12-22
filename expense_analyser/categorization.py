"""Interactive categorization CLI.

Walks through uncategorized transactions and remembers each merchant
choice as a rule, so the same merchant isn't asked about twice.
"""

import argparse
import re
import sys
from pathlib import Path
from dataclasses import dataclass

from expense_analyser import taxonomy
from expense_analyser.formatting import format_amount
from expense_analyser.models import Transaction
from expense_analyser.storage import SUGGESTED, TransactionRepository
from expense_analyser.suggestions import HIGH, MEDIUM, Suggestion, suggest

DEFAULT_DB_PATH = "expenses.db"

# Category names, groups and kinds live in taxonomy.py; these names are
# kept so existing callers keep working.
INCOME_CATEGORY = taxonomy.INCOME_CATEGORY
TRANSFER_CATEGORY = taxonomy.TRANSFER_CATEGORY
INVESTIGATE_CATEGORY = taxonomy.INVESTIGATE_CATEGORY

# Credits matching one of these get auto-labeled Income. Anything else
# falls through to the normal prompt — that's how refunds (no marker,
# same description as the original purchase) end up back in the right
# category instead of counted as income.
INCOME_MARKERS = ["DEPOSIT", "CHECK DEP"]

# Left out of every spending total (reports, dashboard, review_month).
NOT_SPENDING_CATEGORIES = set(taxonomy.names_of_kind(taxonomy.INCOME, taxonomy.TRANSFER))

# Real spending, but kept out of the monthly total and shown on its own
# line (tuition, taxes). Includes legacy names, e.g. University Payments.
SEPARATE_CATEGORIES = taxonomy.names_of_kind(taxonomy.SEPARATE)

# The pick-list, in taxonomy order.
CATEGORIES = taxonomy.pickable_categories()

# Group -> its taxonomy categories. Display rollup only: transactions
# keep their real category.
CATEGORY_GROUPS = {
    group: [c.name for c in taxonomy.TAXONOMY if c.group == group] for group in taxonomy.GROUPS
}


def _group_for_category(category: str) -> str:
    """Group name if category belongs to one, else category unchanged
    (categories the user created are their own line)."""
    return taxonomy.group_of(category) or category


def _known_categories(repo: TransactionRepository) -> list[str]:
    """The taxonomy's categories plus any the user created, minus Income.
    Legacy names (Eat Out...) are left out so new decisions use the
    current names; existing transactions keep theirs. Case-insensitive
    merge so "shopping" doesn't duplicate "Shopping"."""
    known = list(CATEGORIES)
    for category in repo.get_all_categories():
        if category == INCOME_CATEGORY or taxonomy.is_legacy(category) or taxonomy.is_group_only(category):
            continue
        if not any(existing.lower() == category.lower() for existing in known):
            known.append(category)
    return known


def _resolve_category(response: str, known_categories: list[str]) -> str:
    """Match response against known_categories case-insensitively,
    reusing the existing casing if found. Falls through to Income even
    though it's not in known_categories, so a manually-typed "income"
    (e.g. for a check deposit the auto-detect missed) still joins the
    same bucket instead of forking a new category."""
    if response.lower() == INCOME_CATEGORY.lower():
        return INCOME_CATEGORY
    for legacy, current in taxonomy.LEGACY_RENAMES.items():
        if legacy.lower() == response.lower():
            return current
    for existing in known_categories:
        if existing.lower() == response.lower():
            return existing
    return response


# Leading boilerplate that says *how* a payment was made, not *who* was
# paid. Stripped before taking the merchant key, otherwise every
# transaction with the same prefix shares one rule: all Northwind Federal
# EFTs (transfers AND tuition) were "EFT AUTOMATED", and Contoso
# Bank's "PURCHASE 1205 ..." would key on the purchase date.
NOISE_PREFIXES = re.compile(
    r"^(EFT AUTOMATED CLEARING|PURCHASE \d{4}|CHECKCARD \d{4})\s+"
)

# Person-to-person payments: the category depends on what the payment
# was for, not who it went to, so no merchant rule can be right.
NO_RULE_PREFIXES = ("ZELLE ",)


# Per-order and per-store ids inside a token: "AMAZON MKTPL*NM4EW9IV0",
# "LYFT *1", "CVS/PHARMACY #11". Left in, every order would be a "new
# merchant" and need its own rule. Replaced (not removed) so the token
# count, and therefore which two tokens form the key, doesn't shift.
ORDER_ID = re.compile(r"\*[A-Z0-9]*\d[A-Z0-9]*$")
STORE_NUMBER = re.compile(r"^#\d+$")


def normalize_description(description: str) -> str | None:
    """Merchant key: first two tokens after stripping NOISE_PREFIXES,
    uppercased, with order/store ids blanked out. Two tokens because
    processor prefixes like "TST*" collide on the first token alone.

    None means "never use a merchant rule for this", e.g. Zelle."""
    upper = description.upper().strip()
    if upper.startswith(NO_RULE_PREFIXES):
        return None
    tokens = NOISE_PREFIXES.sub("", upper).split()
    return clean_merchant_key(" ".join(tokens[:2]))


def clean_merchant_key(key: str) -> str:
    """Blank out order/store ids in an already-built key. Idempotent, so
    it can also re-key rules saved before ids were stripped."""
    return " ".join(STORE_NUMBER.sub("#", ORDER_ID.sub("*", token)) for token in key.split())


def save_merchant_rule(repo: TransactionRepository, description: str, category: str) -> None:
    """Remember category for future transactions from this merchant,
    unless there's no meaningful merchant (Zelle) or the category only
    means "look at this one later"."""
    key = normalize_description(description)
    if key is None or category == INVESTIGATE_CATEGORY:
        return
    repo.set_merchant_rule(key, category)


@dataclass
class MerchantGroup:
    """Uncategorized transactions that share a merchant key, so one
    answer covers all of them. Zelle payments have no merchant key, so
    each is its own group."""

    key: str | None
    transactions: list[Transaction]
    suggestion: Suggestion | None = None

    @property
    def label(self) -> str:
        return self.key if self.key is not None else self.transactions[0].description

    @property
    def total(self) -> int:
        return sum(txn.amount for txn in self.transactions)


def group_by_merchant(transactions: list[Transaction]) -> list[MerchantGroup]:
    groups: dict[str, MerchantGroup] = {}
    ungrouped: list[MerchantGroup] = []
    for txn in transactions:
        key = normalize_description(txn.description)
        if key is None:
            ungrouped.append(MerchantGroup(key=None, transactions=[txn]))
        else:
            groups.setdefault(key, MerchantGroup(key=key, transactions=[])).transactions.append(txn)
    # Biggest groups first: one answer there saves the most work.
    return sorted([*groups.values(), *ungrouped], key=lambda g: -len(g.transactions))


def categorize_interactively(repo: TransactionRepository) -> None:
    """Categorize everything new with as few decisions as possible.

    1. Income and merchants with a saved rule are labeled automatically.
       Refunds ride along, since they share the original's description.
    2. Everything else is grouped by merchant, so each merchant is one
       decision however many transactions it has.
    3. Merchants with a suggested category are listed together and can
       all be accepted with a single Enter.
    4. Only the rest are asked about one merchant at a time.

    Every answer saves a merchant rule (except for Zelle and To
    Investigate), so the same merchant isn't asked about again.
    """
    uncategorized = repo.fetch_needs_review()

    if not uncategorized:
        print("No uncategorized transactions.")
        return

    known_categories = _known_categories(repo)
    income_count, auto_applied_count, remaining = _apply_automatic(repo, uncategorized)
    groups = _groups_with_suggestions(repo, remaining, known_categories)

    accepted, to_ask = _review_suggestions(groups)
    accepted_count = sum(_apply_to_group(repo, g, g.suggestion.category) for g in accepted)

    asked_count = 0
    for position, group in enumerate(to_ask, start=1):
        asked_count += _ask_about_group(repo, group, known_categories, position, len(to_ask))

    print(
        f"\nDone. Auto-labeled {income_count} income and {auto_applied_count} known-merchant "
        f"transaction(s), accepted {accepted_count} suggested, categorized {asked_count} by hand, "
        f"out of {len(uncategorized)} total."
    )


@dataclass
class AutoCategorizeResult:
    income: int
    from_rules: int
    suggested: int
    needs_review: int


def auto_categorize(repo: TransactionRepository) -> AutoCategorizeResult:
    """Categorize new transactions without asking anything. Runs after
    every import.

    Income and merchants with a rule are decided outright (confirmed).
    Anything with a suggestion gets that category straight away, so it
    counts in reports immediately, but stays marked as suggested until
    the user confirms it on the review screen. The rest stays
    uncategorized, also waiting for review.
    """
    income, from_rules, remaining = _apply_automatic(repo, repo.fetch_uncategorized(), verbose=False)
    suggested = 0
    for group in _groups_with_suggestions(repo, remaining, _known_categories(repo)):
        if group.suggestion is None:
            continue
        for txn in group.transactions:
            repo.suggest_category(txn.id, group.suggestion.category)
            suggested += 1
    return AutoCategorizeResult(income, from_rules, suggested, len(repo.fetch_needs_review()))


def review_groups(repo: TransactionRepository) -> list[MerchantGroup]:
    """Everything waiting for review, grouped by merchant, each with
    its suggestion (if any). Read-only."""
    return _groups_with_suggestions(repo, repo.fetch_needs_review(), _known_categories(repo))


def confirm_category(repo: TransactionRepository, transactions: list[Transaction], category: str) -> int:
    """The user's decision for a set of transactions (normally one
    merchant group): confirm the category and remember it as a rule."""
    if not transactions:
        return 0
    return _apply_to_group(repo, MerchantGroup(normalize_description(transactions[0].description), transactions), category)


def _groups_with_suggestions(
    repo: TransactionRepository, transactions: list[Transaction], known_categories: list[str]
) -> list[MerchantGroup]:
    rules = repo.get_all_merchant_rules()
    groups = group_by_merchant(transactions)
    for group in groups:
        first = group.transactions[0]
        fresh = suggest(first.description, group.key, rules, set(known_categories))
        if first.category_status == SUGGESTED and first.category:
            # Already suggested at import time, and that's what reports
            # count, so show the same category, with a fresh reason if
            # the reasoning still holds.
            if fresh is not None and fresh.category == first.category:
                group.suggestion = fresh
            else:
                group.suggestion = Suggestion(first.category, MEDIUM, "suggested when imported")
        else:
            group.suggestion = fresh
    return groups


def _apply_automatic(
    repo: TransactionRepository, transactions: list[Transaction], verbose: bool = True
) -> tuple[int, int, list[Transaction]]:
    """Label income and known merchants. Returns (income_count,
    auto_applied_count, transactions still needing a decision)."""
    income_count = auto_applied_count = 0
    remaining: list[Transaction] = []

    for txn in transactions:
        is_income = txn.amount >= 0 and any(marker in txn.description.upper() for marker in INCOME_MARKERS)
        if is_income:
            repo.update_category(txn.id, INCOME_CATEGORY)
            income_count += 1
            continue

        key = normalize_description(txn.description)
        rule = repo.get_merchant_rule(key) if key is not None else None
        if rule:
            repo.update_category(txn.id, rule)
            auto_applied_count += 1
            if verbose:
                print(f"{txn.transaction_date} | {format_amount(txn.amount)} | {txn.description} -> {rule} (auto)")
            continue

        remaining.append(txn)

    return income_count, auto_applied_count, remaining


def _review_suggestions(groups: list[MerchantGroup]) -> tuple[list[MerchantGroup], list[MerchantGroup]]:
    """Show every suggestion in one numbered list and let the user accept
    them all at once, or pick out the ones to decide themselves.
    Returns (accepted, still_to_ask)."""
    suggested = [g for g in groups if g.suggestion is not None]
    unsuggested = [g for g in groups if g.suggestion is None]
    if not suggested:
        return [], groups

    # High-confidence first, so the ones worth a closer look sit together.
    suggested.sort(key=lambda g: (g.suggestion.confidence != HIGH, -len(g.transactions)))
    count = sum(len(g.transactions) for g in suggested)
    print(f"\nSuggested categories for {len(suggested)} merchant(s), {count} transaction(s):")
    print("('?' = less certain, worth a glance)\n")
    for i, group in enumerate(suggested, start=1):
        mark = " " if group.suggestion.confidence == HIGH else "?"
        print(
            f"  {i:>3}. {mark} {_truncate(group.label, 38):<38} {len(group.transactions):>3} txn "
            f"{format_amount(group.total):>11}  -> {group.suggestion.category:<17} ({group.suggestion.reason})"
        )

    response = input(
        "\nPress Enter to accept all, type numbers to decide those yourself (e.g. 2,5,9), "
        "or 'none' to decide all yourself: "
    ).strip().lower()

    if not response:
        return suggested, unsuggested
    if response == "none":
        return [], suggested + unsuggested

    picked = _parse_numbers(response, len(suggested))
    if picked is None:
        print("Couldn't read that list, so you'll decide each of them yourself.")
        return [], suggested + unsuggested

    accepted = [g for i, g in enumerate(suggested, start=1) if i not in picked]
    rejected = [g for i, g in enumerate(suggested, start=1) if i in picked]
    return accepted, rejected + unsuggested


def _parse_numbers(response: str, upper_bound: int) -> set[int] | None:
    numbers: set[int] = set()
    for part in re.split(r"[,\s]+", response):
        if not part:
            continue
        if not part.isdigit() or not 1 <= int(part) <= upper_bound:
            return None
        numbers.add(int(part))
    return numbers or None


def _ask_about_group(
    repo: TransactionRepository,
    group: MerchantGroup,
    known_categories: list[str],
    position: int,
    total_groups: int,
) -> int:
    """Ask for one merchant's category. Returns how many transactions
    were categorized."""
    count = len(group.transactions)
    print(f"\n[{position}/{total_groups}] {group.label}: {count} transaction(s), {format_amount(group.total)}")
    for txn in group.transactions[:3]:
        print(f"    {txn.transaction_date} | {format_amount(txn.amount):>10} | {txn.description}")
    if count > 3:
        print(f"    ... and {count - 3} more")

    options = ", ".join(f"{i + 1}) {c}" for i, c in enumerate(known_categories))
    print(f"Categories: {options}")

    hints = ["number or new name"]
    if group.suggestion:
        hints.append(f"Enter = {group.suggestion.category}")
    if count > 1:
        hints.append("'each' = one at a time")
    hints.append("'skip'")
    response = input(f"Category ({', '.join(hints)}): ").strip()

    if response.lower() == "each" and count > 1:
        return sum(
            _ask_about_group(
                repo, MerchantGroup(group.key, [txn], group.suggestion), known_categories, position, total_groups
            )
            for txn in group.transactions
        )

    if not response and group.suggestion:
        category = group.suggestion.category
    elif response.lower() == "skip" or not response:
        print("Skipped, left uncategorized.")
        return 0
    elif response.isdigit() and 1 <= int(response) <= len(known_categories):
        category = known_categories[int(response) - 1]
    else:
        # Match existing casing if this is a dupe, else it's new.
        # Remember it either way so it's numbered going forward.
        category = _resolve_category(response, known_categories)
        if category not in known_categories:
            known_categories.append(category)

    return _apply_to_group(repo, group, category)


def _apply_to_group(repo: TransactionRepository, group: MerchantGroup, category: str) -> int:
    for txn in group.transactions:
        repo.update_category(txn.id, category)
    save_merchant_rule(repo, group.transactions[0].description, category)
    return len(group.transactions)


def _truncate(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def recategorize(repo: TransactionRepository, search_term: str) -> None:
    """Bulk-reassign every transaction matching search_term (substring,
    case-insensitive), categorized or not, and refresh the merchant
    rule so future transactions get the fix too."""
    matches = repo.search_by_description(search_term)

    if not matches:
        print(f"No transactions found matching {search_term!r}.")
        return

    print(f"\nFound {len(matches)} transaction(s) matching {search_term!r}:")
    for txn in matches:
        current = txn.category or "Uncategorized"
        print(f"  {txn.transaction_date} | {format_amount(txn.amount)} | {txn.description} | currently: {current}")

    known_categories = _known_categories(repo)
    options = ", ".join(f"{i + 1}) {c}" for i, c in enumerate(known_categories))
    print(f"\nCategories: {options}")
    response = input("New category for all of these (number or new name): ").strip()

    if response.isdigit() and 1 <= int(response) <= len(known_categories):
        new_category = known_categories[int(response) - 1]
    elif response:
        new_category = _resolve_category(response, known_categories)
    else:
        print("No category entered, nothing changed.")
        return

    for txn in matches:
        repo.update_category(txn.id, new_category)
        save_merchant_rule(repo, txn.description, new_category)

    print(f"\nUpdated {len(matches)} transaction(s) to {new_category!r}.")


def _review_transactions(
    repo: TransactionRepository,
    transactions: list[Transaction],
    label: str,
    category_filter: str | None = None,
    exclude_from_total: set[str] | None = None,
    separate_totals_for: set[str] | None = None,
) -> None:
    """Print a running total + numbered list, then let the user fix
    categories by number until they hit Enter. Shared by review_month
    and review_category.

    category_filter (review_category's case) drops a transaction from
    the list once it's moved elsewhere, since it no longer belongs;
    review_month just relabels in place since the month never changes.

    exclude_from_total (e.g. Income) drops out of the total silently;
    separate_totals_for (e.g. University Payments) drops out too but gets its
    own printed value. Nothing disappears from the list either way —
    only from the headline number.
    """
    if not transactions:
        print(f"No transactions found for {label}.")
        return

    def print_state() -> None:
        excluded = (exclude_from_total or set()) | (separate_totals_for or set())
        total = sum(txn.amount for txn in transactions if txn.category not in excluded)

        extra = ""
        if separate_totals_for:
            separate_amounts = {}
            for txn in transactions:
                if txn.category in separate_totals_for:
                    separate_amounts[txn.category] = separate_amounts.get(txn.category, 0) + txn.amount
            if separate_amounts:
                parts = ", ".join(f"{cat}: {format_amount(amt)}" for cat, amt in separate_amounts.items())
                extra = f"  ({parts})"

        print(f"\n{label} total: {format_amount(total)}{extra}")
        print(f"Transactions for {label}:")
        for i, txn in enumerate(transactions, start=1):
            category = txn.category or "Uncategorized"
            print(f"  {i}. {txn.transaction_date} | {format_amount(txn.amount):>10} | {txn.description} | {category}")

    print_state()

    known_categories = _known_categories(repo)

    while True:
        choice = input("\nEnter a number to change its category (or press Enter to finish): ").strip()
        if not choice:
            break

        if not choice.isdigit() or not (1 <= int(choice) <= len(transactions)):
            print("Not a valid transaction number.")
            continue

        txn = transactions[int(choice) - 1]
        options = ", ".join(f"{i + 1}) {c}" for i, c in enumerate(known_categories))
        print(f"Categories: {options}")
        response = input(f"New category for {txn.description!r} (number or new name): ").strip()

        if response.isdigit() and 1 <= int(response) <= len(known_categories):
            new_category = known_categories[int(response) - 1]
        elif response:
            new_category = _resolve_category(response, known_categories)
            if new_category not in known_categories:
                known_categories.append(new_category)
        else:
            print("No category entered, unchanged.")
            continue

        repo.update_category(txn.id, new_category)
        save_merchant_rule(repo, txn.description, new_category)

        if category_filter is not None:
            # Reviewing a group, moving Subway -> Amtrak keeps it in
            # Transportation; reviewing a category, only that category stays.
            still_belongs = category_filter.lower() in (new_category.lower(), _group_for_category(new_category).lower())
        else:
            still_belongs = True

        if category_filter is not None and not still_belongs:
            transactions.remove(txn)
            print(f"Moved to {new_category!r} — removed from this list.")
        else:
            txn.category = new_category
            print(f"Updated to {new_category!r}.")

        if not transactions:
            print(f"\nNo transactions left for {label}.")
            break

        print_state()


def review_month(repo: TransactionRepository, month: str) -> None:
    """Show the total expenditure and every individual transaction for
    month ("YYYY-MM"), same expenditure definition as the reports —
    Income excluded, kept-separate categories (tuition, taxes) and cash
    outflows (card payments, cash) called out separately but still
    visible in the list.
    """
    _review_transactions(
        repo,
        repo.fetch_by_month(month),
        label=month,
        exclude_from_total=NOT_SPENDING_CATEGORIES,
        separate_totals_for=set(taxonomy.names_of_kind(taxonomy.SEPARATE, taxonomy.OUTFLOW)),
    )


def review_category(repo: TransactionRepository, category: str) -> None:
    """Everything currently in category + running total — for tracking
    down why a category's report total looks wrong. A group name (e.g.
    "Transportation") pulls in the regular spending of every category in
    it, legacy names included (Subway, Uber), as the reports do.
    """
    if category in taxonomy.GROUPS:
        members = [
            stored
            for stored in repo.get_all_categories()
            if taxonomy.group_of(stored) == category and taxonomy.kind_of(stored) == taxonomy.SPENDING
        ]
        transactions = [txn for member in members for txn in repo.fetch_by_category(member)]
        transactions.sort(key=lambda txn: txn.transaction_date)
    else:
        transactions = repo.fetch_by_category(category)

    _review_transactions(repo, transactions, label=category, category_filter=category)


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Interactively categorize uncategorized transactions.")
    arg_parser.add_argument(
        "--db-path",
        default=DEFAULT_DB_PATH,
        help=f"Path to the SQLite database file (default: {DEFAULT_DB_PATH})",
    )
    arg_parser.add_argument(
        "--recategorize",
        metavar="SEARCH_TERM",
        help=(
            "Bulk-reassign category for every transaction (categorized or not) "
            "whose description contains SEARCH_TERM, instead of the normal "
            "uncategorized-only flow."
        ),
    )
    arg_parser.add_argument(
        "--review-month",
        metavar="MONTH",
        help=(
            "Show the total spend and every transaction for MONTH (YYYY-MM), "
            "and optionally change any of their categories, instead of the "
            "normal uncategorized-only flow."
        ),
    )
    arg_parser.add_argument(
        "--review-category",
        metavar="CATEGORY",
        help=(
            "Show every transaction currently in CATEGORY and its running "
            "total, and optionally move any outliers to a different "
            "category — for tracking down why a category's report total "
            "looks wrong."
        ),
    )
    args = arg_parser.parse_args()

    # Opening a missing file would create an empty database and report
    # nothing; only import creates one.
    if not Path(args.db_path).is_file():
        sys.exit(f"Error: no database at {args.db_path}. Import statements first: python3 -m expense_analyser.ingest")
    repo = TransactionRepository(args.db_path)

    if args.recategorize:
        recategorize(repo, args.recategorize)
    elif args.review_month:
        review_month(repo, args.review_month)
    elif args.review_category:
        review_category(repo, args.review_category)
    else:
        categorize_interactively(repo)


if __name__ == "__main__":
    main()
