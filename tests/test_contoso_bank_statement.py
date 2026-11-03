from datetime import date

from expense_analyser.parsers.contoso_bank_statement import ContosoBankStatementParser

# Fabricated statement text in the Contoso Bank layout, not real data.
STATEMENT_LINES = [
    "Your Everyday Checking",
    "for January 4, 2026 to February 3, 2026 Account number: 0000 0000 0000",
    "Account summary",
    "Beginning balance on January 4, 2026 $1,000.00",
    "Deposits and other additions 1,250.00",
    "ATM and debit card subtractions -61.46",
    "Ending balance on February 3, 2026 $2,188.54",
    "Deposits and other additions",
    "Date Description Amount",
    "01/05/26 OTHERBANK CK WEBXFR DES:P2P ID:JANE DOE INDN:JANE DOE CO 1,200.00",
    "ID:1234567890 WEB",
    "01/09/26 Zelle payment from ALEX SMITH for \"pizza\"; Conf# abc123 50.00",
    "Total deposits and other additions $1,250.00",
    "Withdrawals and other subtractions",
    "ATM and debit card subtractions",
    "Date Description Amount",
    "01/10/26 PURCHASE 0109 GROCERY MART ANYTOWN NY -40.25",
    "01/12/26 CHECKCARD 0111 STREAMING CO 800-555-0100 CA 24692160000000000000001 -15.99",
    "RECURRING",
    "continued on the next page",
    "Page 3 of 6",
    "Withdrawals and other subtractions - continued",
    "ATM and debit card subtractions - continued",
    "01/20/26 CHECKCARD 0118 CAFE TOKYO MINATOKU 74000000000000000000001 -5.00",
    "Total ATM and debit card subtractions -$61.24",
    "Service fees",
    "01/20/26 CHECKCARD 0118 CAFE TOKYO MINATOKU -0.22",
    "74000000000000000000001 INTERNATIONAL TRANSACTION FEE",
    "Total service fees -$0.22",
    "This page intentionally left blank",
]


def parse(lines=STATEMENT_LINES):
    return ContosoBankStatementParser()._parse_lines(lines, "test.pdf")


def test_parses_every_transaction_and_skips_boilerplate():
    transactions, warnings = parse()

    assert len(transactions) == 6
    assert warnings == []


def test_transaction_fields():
    transactions, _ = parse()
    grocery = transactions[2]

    assert grocery.transaction_date == date(2026, 1, 10)
    assert grocery.description == "PURCHASE 0109 GROCERY MART ANYTOWN NY"
    assert grocery.amount == -4025
    assert grocery.account_id == "ContosoBank_checking"
    assert grocery.source_file == "test.pdf"
    assert grocery.balance is None


def test_amount_with_thousands_separator():
    transactions, _ = parse()

    assert transactions[0].amount == 120000


def test_continuation_lines_are_joined_onto_the_description():
    transactions, _ = parse()

    assert transactions[0].description.endswith("CO ID:1234567890 WEB")
    assert transactions[3].description.endswith("RECURRING")
    assert transactions[5].description.endswith("INTERNATIONAL TRANSACTION FEE")


def test_foreign_fee_is_distinct_from_the_purchase_it_belongs_to():
    transactions, _ = parse()
    purchase, fee = transactions[4], transactions[5]

    assert purchase.dedup_hash != fee.dedup_hash
    assert "INTERNATIONAL TRANSACTION FEE" not in purchase.description


def test_page_footer_after_a_transaction_is_not_treated_as_continuation():
    lines = [
        "Beginning balance on January 4, 2026 $10.00",
        "Ending balance on February 3, 2026 $5.00",
        "01/10/26 PURCHASE 0109 GROCERY MART ANYTOWN NY -5.00",
        "Page 3 of 6",
    ]
    transactions, warnings = parse(lines)

    assert transactions[0].description == "PURCHASE 0109 GROCERY MART ANYTOWN NY"
    assert warnings == []


def test_warns_when_transactions_do_not_reconcile_with_balances():
    lines = [line for line in STATEMENT_LINES if "GROCERY MART" not in line]
    _, warnings = parse(lines)

    assert len(warnings) == 1
    assert "balance changed by 1188.54" in warnings[0]


def test_warns_when_balances_are_missing():
    lines = [line for line in STATEMENT_LINES if "balance on" not in line]
    _, warnings = parse(lines)

    assert len(warnings) == 1
    assert "skipped reconciliation" in warnings[0]
