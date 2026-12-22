from datetime import date

from expense_analyser.parsers.northwind_federal_statement import NorthwindFederalStatementParser


def test_normalize_amount():
    assert NorthwindFederalStatementParser._normalize_amount("300.00-") == "-300.00"
    assert NorthwindFederalStatementParser._normalize_amount("2,140.00") == "2140.00"
    assert NorthwindFederalStatementParser._normalize_amount("4.00") == "4.00"


def test_is_money_token():
    assert NorthwindFederalStatementParser._is_money_token("10.01-") is True
    assert NorthwindFederalStatementParser._is_money_token("1,862.40") is True
    assert NorthwindFederalStatementParser._is_money_token("4.00") is True
    assert NorthwindFederalStatementParser._is_money_token("DEBIT") is False
    assert NorthwindFederalStatementParser._is_money_token("NEW") is False


def test_build_one_line_transaction():
    parser = NorthwindFederalStatementParser()
    line = "OCT06 DEPOSIT Incoming Wire Transfer-100200300 2,140.00 2,871.15"
    match = NorthwindFederalStatementParser.DATE_TOKEN.match(line)
    rest_tokens = match.group("rest").split()

    txn = parser._build_one_line_transaction(match, rest_tokens, "test.pdf", 2025)

    assert txn.transaction_date == date(2025, 10, 6)
    assert txn.amount == 214000
    assert txn.balance == 287115
    assert txn.description == "DEPOSIT Incoming Wire Transfer-100200300"
    assert txn.account_id == "NorthwindFederal_checking"
    assert txn.source_file == "test.pdf"


def test_build_two_line_transaction():
    parser = NorthwindFederalStatementParser()
    line = "DEC31E DEBIT CARD DEBIT 10.01- 1,862.40"
    next_line = "000123456789 UBER *TRIP 100 MAIN ST 8005550199 C 12-31-25"
    match = NorthwindFederalStatementParser.DATE_TOKEN.match(line)
    rest_tokens = match.group("rest").split()

    txn = parser._build_two_line_transaction(match, rest_tokens, next_line, "test.pdf")

    assert txn.transaction_date == date(2025, 12, 31)
    assert txn.amount == -1001
    assert txn.balance == 186240
    assert txn.description == "UBER *TRIP 100 MAIN ST 8005550199 C"


def test_parse_lines_handles_all_known_shapes():
    parser = NorthwindFederalStatementParser()
    lines = [
        "NON-DIVIDEND CHECK. ACCT ACCT# 2 10-01-25 THRU 10-31-25 PREVIOUS $1,000.00",
        "DEC31E DEBIT CARD DEBIT 10.01- 1,862.40",
        "000123456789 UBER *TRIP 100 MAIN ST 8005550199 C 12-31-25",
        "OCT06 DEPOSIT Incoming Wire Transfer-100200300 2,140.00 2,871.15",
        "OCT31 NEW BALANCE 2,871.15",
        "OCT31 SOMETHING WEIRD WITH NO AMOUNT",
    ]

    transactions, unparsed = parser._parse_lines(lines, "test.pdf")

    assert len(transactions) == 2
    assert len(unparsed) == 1
    assert "SOMETHING WEIRD" in unparsed[0]