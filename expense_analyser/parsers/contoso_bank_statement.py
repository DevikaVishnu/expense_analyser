import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber
from pydantic import ValidationError

from expense_analyser.models import Transaction
from expense_analyser.parsers.base import StatementParser


class ContosoBankStatementParser(StatementParser):
    """Contoso Bank checking account statement (the mailed/e-statement PDF).

    Transactions are listed in sections ("Deposits and other additions",
    "ATM and debit card subtractions", "Other subtractions", "Service fees"),
    one per line as `MM/DD/YY <description> <signed amount>`. The amount
    already carries its sign, so the section a line sits in doesn't matter.

    Some transactions spill one extra line underneath, e.g. a reference
    number, "RECURRING", or "... INTERNATIONAL TRANSACTION FEE". Only lines
    matching CONTINUATION are joined onto the transaction above. That's a
    whitelist on purpose: page footers and ads also follow transaction
    lines, and gluing those onto a description would quietly corrupt it.
    """

    account_id = "ContosoBank_checking"
    statement_type = "checking"
    currency = "USD"

    TRANSACTION_LINE = re.compile(
        r"^(?P<date>\d{2}/\d{2}/\d{2})\s+(?P<description>.+?)\s+(?P<amount>-?[\d,]+\.\d{2})$"
    )
    CONTINUATION = re.compile(
        r"^(ID:\S+ \w+"  # ACH trailer, e.g. "ID:1234567890 WEB"
        r"|RECURRING"
        r"|\d{10,}( .*)?"  # card reference number, maybe followed by a label
        r")$"
    )
    BEGINNING_BALANCE = re.compile(r"^Beginning balance on .+? \$?(?P<amount>-?[\d,]+\.\d{2})$")
    ENDING_BALANCE = re.compile(r"^Ending balance on .+? \$?(?P<amount>-?[\d,]+\.\d{2})$")

    def parse(self, pdf_path: Path) -> list[Transaction]:
        transactions, warnings = self.parse_with_warnings(pdf_path)
        for warning in warnings:
            print(f"Warning: {pdf_path.name}: {warning}")
        return transactions

    def parse_with_warnings(self, pdf_path: Path) -> tuple[list[Transaction], list[str]]:
        lines: list[str] = []
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                lines.extend(text.split("\n"))

        return self._parse_lines(lines, pdf_path.name)

    def _parse_lines(self, lines: list[str], source_file: str) -> tuple[list[Transaction], list[str]]:
        transactions: list[Transaction] = []
        warnings: list[str] = []
        beginning = ending = None

        i = 0
        while i < len(lines):
            line = lines[i].strip()

            if beginning is None and (m := self.BEGINNING_BALANCE.match(line)):
                beginning = self._to_cents(m.group("amount"))
            elif ending is None and (m := self.ENDING_BALANCE.match(line)):
                ending = self._to_cents(m.group("amount"))

            match = self.TRANSACTION_LINE.match(line)
            if not match:
                i += 1
                continue

            description = match.group("description")
            if i + 1 < len(lines) and self.CONTINUATION.match(lines[i + 1].strip()):
                description = f"{description} {lines[i + 1].strip()}"
                i += 1

            try:
                transactions.append(self._build_transaction(match, description, source_file))
            except (ValueError, ValidationError, InvalidOperation) as e:
                warnings.append(f"could not parse line {i}: {line!r} ({e})")
            i += 1

        warnings.extend(self._check_balance(transactions, beginning, ending))
        return transactions, warnings

    def _build_transaction(self, match: re.Match, description: str, source_file: str) -> Transaction:
        return Transaction(
            account_id=self.account_id,
            transaction_date=datetime.strptime(match.group("date"), "%m/%d/%y").date(),
            description=description,
            amount=self._to_cents(match.group("amount")),
            currency=self.currency,
            source_file=source_file,
        )

    @staticmethod
    def _check_balance(transactions: list[Transaction], beginning: int | None, ending: int | None) -> list[str]:
        """The statement's own summary is a free self-test: if the parsed
        amounts don't add up to the change in balance, a transaction was
        missed or misread."""
        if beginning is None or ending is None:
            return ["could not find beginning/ending balance, skipped reconciliation"]
        parsed_total = sum(txn.amount for txn in transactions)
        expected = ending - beginning
        if parsed_total != expected:
            return [
                f"parsed transactions sum to {parsed_total / 100:.2f}, "
                f"but balance changed by {expected / 100:.2f}; something was missed or misread"
            ]
        return []

    @staticmethod
    def _to_cents(raw: str) -> int:
        # Decimal, not float: "0.29" must become exactly 29 cents.
        return int(Decimal(raw.replace(",", "")) * 100)
