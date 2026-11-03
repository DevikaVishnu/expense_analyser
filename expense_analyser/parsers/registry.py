from expense_analyser.parsers.contoso_bank_statement import ContosoBankStatementParser
from expense_analyser.parsers.base import StatementParser
from expense_analyser.parsers.northwind_federal_statement import NorthwindFederalStatementParser

PARSER_REGISTRY: dict[str, type[StatementParser]] = {
    "NorthwindFederal_checking/bank_statement": NorthwindFederalStatementParser,
    "ContosoBank_checking/bank_statement": ContosoBankStatementParser,
}
