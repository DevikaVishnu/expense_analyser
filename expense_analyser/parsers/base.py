from abc import ABC, abstractmethod
from pathlib import Path
from expense_analyser.models import Transaction


class StatementParser(ABC):
    account_id: str
    statement_type: str

    @abstractmethod
    def parse(self, pdf_path: Path) -> list[Transaction]:
        pass

    def parse_with_warnings(self, pdf_path: Path) -> tuple[list[Transaction], list[str]]:
        """Transactions plus any warnings about lines that couldn't be
        read. Parsers that can report warnings override this; the
        default has none to report."""
        return self.parse(pdf_path), []
