from datetime import date
from unittest.mock import patch

from expense_analyser.categorization import (
    CATEGORIES,
    INCOME_CATEGORY,
    INVESTIGATE_CATEGORY,
    _group_for_category,
    _known_categories,
    _resolve_category,
    categorize_interactively,
    group_by_merchant,
    clean_merchant_key,
    normalize_description,
    recategorize,
    review_category,
    review_month,
)
from expense_analyser.models import Transaction
from expense_analyser.storage import TransactionRepository


def _make_transaction(**overrides) -> Transaction:
    defaults = dict(
        account_id="test",
        transaction_date=date(2025, 1, 1),
        description="UBER *TRIP 100 MAIN ST",
        amount=-500,
        currency="USD",
        source_file="test.pdf",
    )
    defaults.update(overrides)
    return Transaction(**defaults)


def _no_input_expected(prompt=""):
    raise AssertionError(f"input() should not have been called, but was called with prompt: {prompt!r}")


# --- normalize_description ---


def test_normalize_description_takes_first_two_tokens():
    assert normalize_description("UBER *TRIP 100 MAIN ST") == "UBER *TRIP"


def test_normalize_description_distinguishes_shared_prefix_merchants():
    magnolia = normalize_description("TST*MAGNOLIA BAK 383 W 31st St Space New")
    thai = normalize_description("TST*THAI TANIUM 657 Ctr Point Way Gaithe")
    assert magnolia != thai


def test_normalize_description_is_case_insensitive():
    assert normalize_description("uber *trip 706 mission st") == "UBER *TRIP"


def test_normalize_description_handles_single_token():
    assert normalize_description("STARBUCKS") == "STARBUCKS"


# --- _resolve_category ---


def test_resolve_category_matches_existing_case_insensitively():
    assert _resolve_category("pottery", ["Pottery", "Groceries"]) == "Pottery"


def test_resolve_category_returns_unchanged_when_no_match():
    assert _resolve_category("Rideshare", ["Groceries"]) == "Rideshare"


def test_resolve_category_matches_income_category_despite_exclusion_from_known():
    # INCOME_CATEGORY is deliberately excluded from known_categories, but
    # typing any case variant of it should still resolve to the canonical
    # form rather than creating a separate near-duplicate category.
    assert _resolve_category("income", ["Groceries"]) == INCOME_CATEGORY
    assert _resolve_category("INCOME", ["Groceries"]) == INCOME_CATEGORY


# --- _known_categories ---


def test_known_categories_includes_fixed_categories():
    repo = TransactionRepository(":memory:")
    known = _known_categories(repo)
    assert set(CATEGORIES).issubset(set(known))


def test_known_categories_includes_previously_used_free_text_categories():
    repo = TransactionRepository(":memory:")
    txn = _make_transaction(category="Pottery")
    repo.insert(txn)

    assert "Pottery" in _known_categories(repo)


def test_known_categories_excludes_income_category():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="DEPOSIT Incoming Wire", amount=100, category=INCOME_CATEGORY))

    assert INCOME_CATEGORY not in _known_categories(repo)


def test_known_categories_deduplicates_case_insensitively():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(category="shopping"))

    known = _known_categories(repo)
    assert known.count("shopping") + known.count("Pottery") == 1


# --- category groups ---


def test_group_for_category_returns_group_name_for_a_member():
    assert _group_for_category("Subway") == "Transportation"
    assert _group_for_category("Amtrak") == "Transportation"
    assert _group_for_category("LIRR") == "Transportation"


def test_group_for_category_returns_unchanged_for_ungrouped_category():
    assert _group_for_category("Groceries") == "Groceries"


def test_train_is_not_in_categories_since_it_became_a_group_name():
    assert "Transportation" not in CATEGORIES


# --- categorize_interactively ---


def test_categorize_interactively_with_no_uncategorized_transactions(capsys):
    repo = TransactionRepository(":memory:")

    categorize_interactively(repo)

    assert "No uncategorized transactions." in capsys.readouterr().out


def test_categorize_interactively_assigns_category_by_number():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction())

    uber_number = str(CATEGORIES.index("Rideshare & Taxis") + 1)
    with patch("builtins.input", lambda prompt="": uber_number):
        categorize_interactively(repo)

    result = repo.fetch_all()[0]
    assert result.category == "Rideshare & Taxis"
    assert repo.get_merchant_rule("UBER *TRIP") == "Rideshare & Taxis"


def test_categorize_interactively_auto_applies_known_merchant_rule_without_prompting():
    repo = TransactionRepository(":memory:")
    repo.set_merchant_rule("UBER *TRIP", "Rideshare & Taxis")
    repo.insert(_make_transaction())

    with patch("builtins.input", _no_input_expected):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category == "Rideshare & Taxis"


def test_categorize_interactively_accepts_free_text_category():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction())

    with patch("builtins.input", lambda prompt="": "Rideshare"):
        categorize_interactively(repo)

    result = repo.fetch_all()[0]
    assert result.category == "Rideshare"
    assert repo.get_merchant_rule("UBER *TRIP") == "Rideshare"


def test_categorize_interactively_skips_blank_response_with_no_suggestion():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="ACME WIDGETS 42"))

    with patch("builtins.input", lambda prompt="": ""):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category is None


def test_categorize_interactively_explicit_skip_command():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction())

    with patch("builtins.input", lambda prompt="": "skip"):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category is None


def test_categorize_interactively_auto_labels_deposit_as_income():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="DEPOSIT Incoming Wire Transfer-123", amount=214000))

    with patch("builtins.input", _no_input_expected):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category == INCOME_CATEGORY


def test_categorize_interactively_auto_labels_check_deposit_as_income():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="EFT FISERVIP CHECK DEP Remote Chk Dep 260115", amount=10000))

    with patch("builtins.input", _no_input_expected):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category == INCOME_CATEGORY


def test_categorize_interactively_refund_is_not_auto_labeled_income():
    repo = TransactionRepository(":memory:")
    # Positive amount, but no INCOME_MARKERS text — same shape as a
    # "DEBIT CARD CREDIT" refund, which should NOT be treated as income.
    repo.insert(_make_transaction(description="IC* INSTACART 50 Beale Street", amount=400))

    with patch("builtins.input", lambda prompt="": "2"):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category != INCOME_CATEGORY


def test_categorize_interactively_refund_auto_applies_original_purchase_category():
    repo = TransactionRepository(":memory:")
    repo.set_merchant_rule("IC* INSTACART", "Groceries")
    refund = _make_transaction(description="IC* INSTACART 50 Beale Street", amount=400)
    repo.insert(refund)

    with patch("builtins.input", _no_input_expected):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category == "Groceries"


def test_categorize_interactively_newly_typed_category_available_for_next_transaction():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="DECKERS RETAIL", amount=-9540))
    repo.insert(_make_transaction(description="SOME OTHER SHOP", amount=-1200))

    responses = iter(["Pottery", str(len(CATEGORIES) + 1)])
    with patch("builtins.input", lambda prompt="": next(responses)):
        categorize_interactively(repo)

    categories = {t.description: t.category for t in repo.fetch_all()}
    assert categories["DECKERS RETAIL"] == "Pottery"
    assert categories["SOME OTHER SHOP"] == "Pottery"


def test_categorize_interactively_typing_income_resolves_to_canonical_category():
    repo = TransactionRepository(":memory:")
    # No INCOME_MARKERS text, so this isn't auto-labeled — but the user
    # can still manually type "income" and have it resolve correctly.
    repo.insert(_make_transaction(description="SOME CHECK NO MARKER", amount=10000))

    with patch("builtins.input", lambda prompt="": "income"):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category == INCOME_CATEGORY


# --- recategorize ---


def test_recategorize_no_matches(capsys):
    repo = TransactionRepository(":memory:")

    recategorize(repo, "nonexistent")

    assert "No transactions found" in capsys.readouterr().out


def test_recategorize_bulk_applies_to_all_matches_by_number():
    repo = TransactionRepository(":memory:")
    txn1 = _make_transaction(description="STARBUCKS LIBRAR", amount=-450, category="Restaurants")
    txn2 = _make_transaction(description="STARBUCKS DOWNTOWN", amount=-500, category="Restaurants")
    repo.insert(txn1)
    repo.insert(txn2)

    groceries_number = str(CATEGORIES.index("Groceries") + 1)
    with patch("builtins.input", lambda prompt="": groceries_number):
        recategorize(repo, "starbucks")

    assert all(t.category == "Groceries" for t in repo.fetch_all())


def test_recategorize_updates_merchant_rule():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="STARBUCKS LIBRAR", amount=-450, category="Restaurants"))

    with patch("builtins.input", lambda prompt="": "Groceries"):
        recategorize(repo, "starbucks")

    assert repo.get_merchant_rule("STARBUCKS LIBRAR") == "Groceries"


def test_recategorize_blank_response_makes_no_changes():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="STARBUCKS LIBRAR", amount=-450, category="Restaurants"))

    with patch("builtins.input", lambda prompt="": ""):
        recategorize(repo, "starbucks")

    assert repo.fetch_all()[0].category == "Restaurants"


# --- review_month ---


def test_review_month_no_transactions(capsys):
    repo = TransactionRepository(":memory:")

    review_month(repo, "2026-01")

    assert "No transactions found for 2026-01" in capsys.readouterr().out


def test_review_month_prints_total_and_transaction_list(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Rideshare & Taxis"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=-2000, category="Groceries"))

    with patch("builtins.input", lambda prompt="": ""):
        review_month(repo, "2026-01")

    out = capsys.readouterr().out
    assert "2026-01 total: -$25.00" in out
    assert "Rideshare & Taxis" in out
    assert "Groceries" in out


def test_review_month_total_excludes_income_and_separate_categories_but_still_lists_them(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Groceries"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), amount=214000, category=INCOME_CATEGORY))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 15), amount=-842315, category="University Payments"))

    with patch("builtins.input", lambda prompt="": ""):
        review_month(repo, "2026-01")

    out = capsys.readouterr().out
    assert "2026-01 total: -$5.00  (University Payments: -$8423.15)" in out
    assert INCOME_CATEGORY in out
    assert "University Payments" in out


def test_review_month_changes_category_by_number():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), description="UBER *TRIP", amount=-500, category="Rideshare & Taxis"))

    eat_out_number = str(CATEGORIES.index("Restaurants") + 1)
    responses = iter(["1", eat_out_number, ""])
    with patch("builtins.input", lambda prompt="": next(responses)):
        review_month(repo, "2026-01")

    assert repo.fetch_all()[0].category == "Restaurants"
    assert repo.get_merchant_rule("UBER *TRIP") == "Restaurants"


def test_review_month_reprints_list_with_updated_category(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), description="UBER *TRIP", amount=-500, category="Rideshare & Taxis"))

    eat_out_number = str(CATEGORIES.index("Restaurants") + 1)
    responses = iter(["1", eat_out_number, ""])
    with patch("builtins.input", lambda prompt="": next(responses)):
        review_month(repo, "2026-01")

    out = capsys.readouterr().out
    # The transaction list should be printed twice — once initially
    # showing "Rideshare & Taxis", once again after the change showing "Restaurants".
    assert out.count("Transactions for 2026-01:") == 2
    assert "| Rideshare & Taxis" in out
    assert "| Restaurants" in out


def test_review_month_invalid_transaction_number_does_not_crash():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Rideshare & Taxis"))

    responses = iter(["99", ""])
    with patch("builtins.input", lambda prompt="": next(responses)):
        review_month(repo, "2026-01")

    assert repo.fetch_all()[0].category == "Rideshare & Taxis"


def test_review_month_blank_response_finishes_without_changes():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), amount=-500, category="Rideshare & Taxis"))

    with patch("builtins.input", lambda prompt="": ""):
        review_month(repo, "2026-01")

    assert repo.fetch_all()[0].category == "Rideshare & Taxis"


# --- review_category ---


def test_review_category_no_transactions(capsys):
    repo = TransactionRepository(":memory:")

    review_category(repo, "Contoso Bank Expenses")

    assert "No transactions found for Contoso Bank Expenses" in capsys.readouterr().out


def test_review_category_shows_total_and_list(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="EFT A", amount=-300, category="Contoso Bank Expenses"))
    repo.insert(_make_transaction(description="EFT B", amount=-11900, category="Contoso Bank Expenses"))

    with patch("builtins.input", lambda prompt="": ""):
        review_category(repo, "Contoso Bank Expenses")

    out = capsys.readouterr().out
    assert "Contoso Bank Expenses total: -$122.00" in out
    assert "EFT A" in out
    assert "EFT B" in out


def test_review_category_moving_outlier_removes_it_from_list_and_updates_total():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(
        transaction_date=date(2025, 1, 1), description="EFT CKTRANSFER", amount=-300, category="Contoso Bank Expenses"
    ))
    repo.insert(_make_transaction(
        transaction_date=date(2025, 1, 2), description="EFT UNIVFEESDEPOSIT", amount=-842300, category="Contoso Bank Expenses"
    ))

    misc_number = str(CATEGORIES.index("Miscellaneous") + 1)
    # fetch_by_category orders by transaction_date, so transaction 2 is
    # the later-dated outlier — move it to Miscellaneous, then finish.
    responses = iter(["2", misc_number, ""])
    with patch("builtins.input", lambda prompt="": next(responses)):
        review_category(repo, "Contoso Bank Expenses")

    remaining = repo.fetch_by_category("Contoso Bank Expenses")
    assert len(remaining) == 1
    assert remaining[0].description == "EFT CKTRANSFER"
    assert repo.fetch_by_category("Miscellaneous")[0].description == "EFT UNIVFEESDEPOSIT"


def test_review_category_reselecting_same_category_keeps_it_in_list():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="EFT CKTRANSFER", amount=-300, category="Contoso Bank Expenses"))

    responses = iter(["1", "Contoso Bank Expenses", ""])
    with patch("builtins.input", lambda prompt="": next(responses)):
        review_category(repo, "Contoso Bank Expenses")

    assert len(repo.fetch_by_category("Contoso Bank Expenses")) == 1


def test_review_category_with_group_name_shows_combined_members(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 5), description="MTA*NYCT", amount=-300, category="Subway"))
    repo.insert(_make_transaction(transaction_date=date(2026, 1, 10), description="AMTRAK.COM", amount=-10000, category="Amtrak"))

    with patch("builtins.input", lambda prompt="": ""):
        review_category(repo, "Transportation")

    out = capsys.readouterr().out
    assert "Transportation total: -$103.00" in out
    assert "MTA*NYCT" in out
    assert "AMTRAK.COM" in out


def test_review_category_group_moving_within_group_stays_in_list(capsys):
    # Both the message printed and the fact a second iteration of the
    # loop happens (rather than the function returning) distinguish
    # "stayed in list" from "removed" — the final category alone would
    # be the same either way.
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="MTA*NYCT", amount=-300, category="Subway"))

    responses = iter(["1", "Amtrak", ""])
    with patch("builtins.input", lambda prompt="": next(responses)):
        review_category(repo, "Transportation")

    out = capsys.readouterr().out
    assert "Updated to 'Amtrak'." in out
    assert "removed from this list" not in out
    assert repo.fetch_all()[0].category == "Amtrak"


def test_review_category_group_moving_out_of_group_removes_from_list(capsys):
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="MTA*NYCT", amount=-300, category="Subway"))

    # No trailing "" needed: removing the only transaction empties the
    # list, which the loop detects and breaks out of on its own.
    responses = iter(["1", "Groceries"])
    with patch("builtins.input", lambda prompt="": next(responses)):
        review_category(repo, "Transportation")

    out = capsys.readouterr().out
    assert "Moved to 'Groceries' — removed from this list." in out
    assert repo.fetch_all()[0].category == "Groceries"

# --- merchant keys: noise prefixes, Zelle, To Investigate ---


def test_normalize_description_skips_eft_prefix_so_transfers_and_tuition_differ():
    transfer = normalize_description("EFT AUTOMATED CLEARING JANE DOE CKTRANSFER 250101")
    tuition = normalize_description("EFT AUTOMATED CLEARING UNIVFEESDEPOSIT PURCHASE 260201")
    assert transfer == "JANE DOE"
    assert tuition == "UNIVFEESDEPOSIT PURCHASE"


def test_normalize_description_skips_contoso_bank_card_prefixes():
    assert normalize_description("PURCHASE 1205 IC* INSTACART*ALDI INSTACART.COMCA") == "IC* INSTACART*ALDI"
    assert normalize_description("CHECKCARD 1028 STARBUCKS LIBRARY ANYTOWN NY 2494") == "STARBUCKS LIBRARY"


def test_normalize_description_same_merchant_across_banks_shares_a_key():
    northwind = normalize_description("UBER *TRIP 100 MAIN ST 8005550199 C")
    contoso = normalize_description("PURCHASE 1019 UBER *TRIP INTERNET")
    assert northwind == contoso


def test_normalize_description_returns_none_for_zelle():
    assert normalize_description('Zelle payment to Alex for "Cabs"; Conf# abc') is None
    assert normalize_description('Zelle payment from ALEX for "pizza"; Conf# abc') is None


def test_zelle_gets_a_suggestion_from_its_memo_but_never_a_rule():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description='Zelle payment to Alex for "Cabs"; Conf# a1'))
    repo.insert(_make_transaction(description='Zelle payment to Alex for "Dinner"; Conf# b2'))

    with patch("builtins.input", lambda prompt="": ""):  # accept all suggestions
        categorize_interactively(repo)

    assert sorted(t.category for t in repo.fetch_all()) == ["Restaurants", "Rideshare & Taxis"]
    assert repo.get_all_merchant_rules() == {}


def test_to_investigate_does_not_create_a_merchant_rule():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="MYSTERY CO 123", transaction_date=date(2025, 1, 1)))
    repo.insert(_make_transaction(description="MYSTERY CO 123", transaction_date=date(2025, 2, 1)))
    investigate_number = str(CATEGORIES.index(INVESTIGATE_CATEGORY) + 1)

    with patch("builtins.input", lambda prompt="": investigate_number):
        categorize_interactively(repo)

    assert repo.get_merchant_rule("MYSTERY CO") is None
    assert [t.category for t in repo.fetch_all()] == [INVESTIGATE_CATEGORY, INVESTIGATE_CATEGORY]


# --- grouping and reviewing suggestions ---


def test_group_by_merchant_groups_same_key_and_keeps_zelle_separate():
    transactions = [
        _make_transaction(description="PURCHASE 1205 IC* INSTACART*ALDI X", transaction_date=date(2025, 1, 1)),
        _make_transaction(description="PURCHASE 1219 IC* INSTACART*ALDI X", transaction_date=date(2025, 1, 2)),
        _make_transaction(description='Zelle payment to A for "x"; Conf# 1'),
        _make_transaction(description='Zelle payment to A for "y"; Conf# 2'),
    ]

    groups = group_by_merchant(transactions)

    assert [len(g.transactions) for g in groups] == [2, 1, 1]
    assert groups[0].key == "IC* INSTACART*ALDI"


def test_one_answer_categorizes_every_transaction_from_a_merchant():
    repo = TransactionRepository(":memory:")
    for day in (1, 2, 3):
        repo.insert(_make_transaction(description="ACME WIDGETS 42", transaction_date=date(2025, 1, day)))
    prompts = []

    def answer(prompt=""):
        prompts.append(prompt)
        return "Pottery"

    with patch("builtins.input", answer):
        categorize_interactively(repo)

    assert len(prompts) == 1
    assert [t.category for t in repo.fetch_all()] == ["Pottery"] * 3


def test_enter_accepts_every_suggestion_in_one_go():
    repo = TransactionRepository(":memory:")
    repo.set_merchant_rule("STARBUCKS LIBRAR", "Restaurants")
    repo.insert(_make_transaction(description="CHECKCARD 1021 STARBUCKS COFFEE LISBOA PT"))
    repo.insert(_make_transaction(description="CHECKCARD 1010 CVS/PHARMACY #123 ANYTOWN NY"))
    prompts = []

    def answer(prompt=""):
        prompts.append(prompt)
        return ""

    with patch("builtins.input", answer):
        categorize_interactively(repo)

    assert len(prompts) == 1
    categories = {t.description.split()[2]: t.category for t in repo.fetch_all()}
    assert categories == {"STARBUCKS": "Restaurants", "CVS/PHARMACY": "Pharmacy"}
    assert repo.get_merchant_rule("STARBUCKS COFFEE") == "Restaurants"


def test_numbers_pull_suggestions_out_to_decide_by_hand():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="PURCHASE 0205 CVS/PHARMACY #123", transaction_date=date(2025, 1, 1)))
    repo.insert(_make_transaction(description="PURCHASE 0105 AMAZON MKTPL*X1 Amzn.com", transaction_date=date(2025, 1, 2)))
    # Both suggestions are MEDIUM, so the list keeps insertion order
    # (biggest group first, ties stable): 1 = CVS, 2 = AMAZON.
    responses = iter(["2", "Groceries"])

    with patch("builtins.input", lambda prompt="": next(responses)):
        categorize_interactively(repo)

    categories = {t.transaction_date.day: t.category for t in repo.fetch_all()}
    assert categories == {1: "Pharmacy", 2: "Groceries"}


def test_unreadable_review_list_falls_back_to_asking_each():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="PURCHASE 0205 CVS/PHARMACY #123"))
    responses = iter(["banana", "Courses & Books"])

    with patch("builtins.input", lambda prompt="": next(responses)):
        categorize_interactively(repo)

    assert repo.fetch_all()[0].category == "Courses & Books"


def test_each_splits_a_merchant_into_one_question_per_transaction():
    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="ACME WIDGETS 42", transaction_date=date(2025, 1, 1)))
    repo.insert(_make_transaction(description="ACME WIDGETS 42", transaction_date=date(2025, 1, 2)))
    responses = iter(["each", "Pottery", "Gifts"])

    with patch("builtins.input", lambda prompt="": next(responses)):
        categorize_interactively(repo)

    categories = {t.transaction_date.day: t.category for t in repo.fetch_all()}
    assert categories == {1: "Pottery", 2: "Gifts"}


def test_normalize_description_blanks_order_ids_so_one_rule_covers_every_order():
    first = normalize_description("PURCHASE 1016 AMAZON MKTPL*NM4EW9IV0 Amzn.com/billWA")
    second = normalize_description("PURCHASE 1207 AMAZON MKTPL*BI8YD85X0 Amzn.com/billWA")
    assert first == second == "AMAZON MKTPL*"


def test_normalize_description_blanks_store_numbers():
    assert normalize_description("CVS/PHARMACY #11 NEW YORK") == normalize_description("CVS/PHARMACY #02 BROOKLYN")


def test_normalize_description_keeps_letter_only_suffixes():
    assert normalize_description("TST*THAI TANIUM 657 Ctr Point") == "TST*THAI TANIUM"
    assert normalize_description("IC* INSTACART*ALDI INSTACART.COMCA") == "IC* INSTACART*ALDI"


def test_clean_merchant_key_matches_normalizing_the_full_description():
    old_rule_key = "LYFT *1"  # saved before ids were stripped
    assert clean_merchant_key(old_rule_key) == normalize_description("LYFT *1 RIDE SAT 4PM")
    assert clean_merchant_key(clean_merchant_key(old_rule_key)) == clean_merchant_key(old_rule_key)


# --- auto_categorize (runs after every import) ---


def test_auto_categorize_confirms_rules_and_income_and_suggests_the_rest():
    from expense_analyser.categorization import auto_categorize

    repo = TransactionRepository(":memory:")
    repo.set_merchant_rule("UBER *TRIP", "Rideshare & Taxis")
    repo.insert(_make_transaction(description="UBER *TRIP 100 MAIN ST"))
    repo.insert(_make_transaction(description="DEPOSIT Incoming Wire", amount=1000))
    repo.insert(_make_transaction(description="CHECKCARD 1010 CVS/PHARMACY #1"))
    repo.insert(_make_transaction(description="MYSTERY SHOP 9"))

    result = auto_categorize(repo)

    assert (result.income, result.from_rules, result.suggested, result.needs_review) == (1, 1, 1, 2)
    by_desc = {t.description.split()[0]: (t.category, t.category_status) for t in repo.fetch_all()}
    assert by_desc["UBER"] == ("Rideshare & Taxis", "confirmed")
    assert by_desc["DEPOSIT"] == (INCOME_CATEGORY, "confirmed")
    assert by_desc["CHECKCARD"] == ("Pharmacy", "suggested")
    assert by_desc["MYSTERY"] == (None, None)
    assert repo.get_all_merchant_rules() == {"UBER *TRIP": "Rideshare & Taxis"}  # suggestions save no rules


def test_cli_lists_import_time_suggestions_for_confirmation():
    from expense_analyser.categorization import auto_categorize

    repo = TransactionRepository(":memory:")
    repo.insert(_make_transaction(description="CHECKCARD 1010 CVS/PHARMACY #1"))
    auto_categorize(repo)

    with patch("builtins.input", lambda prompt="": ""):
        categorize_interactively(repo)

    txn = repo.fetch_all()[0]
    assert (txn.category, txn.category_status) == ("Pharmacy", "confirmed")
    assert repo.get_merchant_rule("CVS/PHARMACY #") == "Pharmacy"
