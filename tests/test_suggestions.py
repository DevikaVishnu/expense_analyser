from expense_analyser.suggestions import HIGH, MEDIUM, brand_of, suggest, zelle_memo

KNOWN = {"Eat Out", "Groceries", "Uber", "Online purchases", "Subscriptions", "Medicines", "Miscellaneous"}


def test_brand_of_strips_processors_order_numbers_and_locations():
    assert brand_of("AMAZON.COM*7Z0Z7 440") == "AMAZON"
    assert brand_of("IC* INSTACART*ALDI") == "INSTACART"
    assert brand_of("TST*MAGNOLIA BAK") == "MAGNOLIA"
    assert brand_of("STARBUCKS LIBRAR") == "STARBUCKS"
    assert brand_of("CLAUDE.AI SUBSCRIPTION") == "CLAUDE"


def test_brand_of_ignores_too_short_or_generic_brands():
    assert brand_of("MTA*NYCT PAYGO") == "MTA"
    assert brand_of("SP WITHMUU") == "WITHMUU"
    assert brand_of("G U") is None
    assert brand_of("THE UPS") is None
    assert brand_of("NEW YORK") is None


def test_unanimous_history_gives_high_confidence():
    rules = {"STARBUCKS LIBRAR": "Eat Out", "STARBUCKS ANYTOWN": "Eat Out"}

    result = suggest("STARBUCKS COFFEE JAPAN TOKYO", "STARBUCKS COFFEE", rules, KNOWN)

    assert result.category == "Eat Out"
    assert result.confidence == HIGH


def test_mostly_consistent_history_gives_medium_confidence():
    rules = {f"AMAZON.COM*{i} 440": "Groceries" for i in range(4)} | {"AMAZON.COM*X AMAZON.COM": "Miscellaneous"}

    result = suggest("AMAZON MKTPL*NM4EW9IV0 Amzn.com", "AMAZON MKTPL*NM4EW9IV0 AMZN.COM/BILLWA", rules, KNOWN)

    assert result.category == "Groceries"
    assert result.confidence == MEDIUM


def test_mixed_history_falls_back_to_keyword_table():
    rules = {"UBER *TRIP": "Uber", "UBER *EATS": "Eat Out"}

    result = suggest("UBER * PENDI San FranciscoCA", "UBER *", rules, KNOWN)

    assert result.category == "Uber"
    assert result.reason == "known merchant name"


def test_keyword_table_checks_uber_eats_before_uber():
    assert suggest("UBER *EATS PENDING", "UBER *EATS", {}, KNOWN).category == "Eat Out"
    assert suggest("UBER *TRIP HELP.UBER.COM", "UBER *TRIP", {}, KNOWN).category == "Uber"


def test_never_suggests_a_category_the_user_does_not_have():
    assert suggest("CVS/PHARMACY #123", "CVS/PHARMACY #123", {}, {"Groceries"}) is None


def test_unknown_merchant_gets_no_suggestion():
    assert suggest("PRINCE HOTELS MINATOKU", "PRINCE HOTELS", {}, KNOWN) is None


def test_zelle_suggestion_comes_from_the_memo():
    result = suggest('Zelle payment to Sam for "Uber shortbread"; Conf# x', None, {}, KNOWN)

    assert result.category == "Uber"
    assert result.reason == 'Zelle memo "Uber shortbread"'


def test_zelle_without_a_memo_gets_no_suggestion():
    assert suggest("Zelle payment to Sam Conf# x", None, {}, KNOWN) is None


def test_zelle_memo_extraction():
    assert zelle_memo('Zelle payment from AL for "wee order"; Conf# 9') == "wee order"
    assert zelle_memo("Zelle payment to AL Conf# 9") is None


def test_travel_and_bank_fee_keywords():
    known = KNOWN | {"Travel", "Bank Fees"}
    assert suggest("CHECKCARD 0817 PRINCE HOTELS MINATOKU", "PRINCE HOTELS", {}, known).category == "Travel"
    assert suggest("CHECKCARD 0821 HANEDAKUUKOU TOKYO", "HANEDAKUUKOU TOKYO", {}, known).category == "Travel"
    assert suggest("Monthly Maintenance Fee", "MONTHLY MAINTENANCE", {}, known).category == "Bank Fees"
