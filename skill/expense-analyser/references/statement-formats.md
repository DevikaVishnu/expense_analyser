# Statement formats

expense-analyser reads statements with one parser per statement layout. A PDF is read only if it sits in a folder whose name matches a supported layout:

```
DIR/expense_reports/<account folder>/<statement type folder>/<any name>.pdf
```

## Supported layouts

| Folder | Layout |
|---|---|
| `NorthwindFederal_checking/bank_statement` | US credit-union checking statement. Transactions start with a date like `JAN05`; debit card purchases take two lines. The year comes from the statement period line (`... THRU 01-31-26`). |
| `ContosoBank_checking/bank_statement` | US bank checking statement. One transaction per line, `MM/DD/YY description amount`. Each statement is checked against its beginning and ending balances. |

The bank names are placeholders for the two real layouts the project was built on. A statement from another bank will not match either layout, even if it is placed in one of these folders: import then fails for that file, or reports warnings.

`expense-analyser status` lists the supported folders (`supported_formats`) and, for each folder found, its PDF count and which parser reads it (`parser: null` means none).

## Using the bank's real name as the folder name

The folder name selects the parser. To name a folder after the user's real bank, map it in `DIR/expense_reports/folder_aliases.toml`:

```toml
MyBank_checking = "NorthwindFederal_checking"
```

This only changes the name; the statements must still be in that layout.

## Limitations

- **Two layouts only.** Credit card statements, savings statements, CSV or OFX exports and other banks are not supported. Supporting another layout means writing a new parser in the project's source (a `StatementParser` subclass plus one registry line). That is development work in the repository, beyond this skill.
- **Text PDFs only.** Statements downloaded from online banking work. Scanned or photographed statements have no text layer: a Northwind Federal one fails to import, and a Contoso Bank one imports no transactions and warns that it found no balances.
- **US dollars only.**
- **Checking accounts only.** A credit card payment shows up as one amount, not the purchases it paid for; an ATM withdrawal shows as cash, not what the cash bought. Both are reported as `outflows`, outside `spending_cents`, so spending made by card or in cash isn't in the spending total or its categories.
- **Northwind Federal, year boundaries:** one-line transactions get their year from the statement's end date. In a statement that runs from December into January, December's one-line transactions are dated in the new year. Debit card purchases carry their own full date and are not affected.
- **Contoso Bank, reconciliation:** if the parsed transactions don't add up to the change in balance, import reports a warning saying so. Transactions may be missing or misread; the user should compare against the statement.
- **Identical transactions:** two transactions in one statement with the same date, description and amount are stored as one, and import warns about it. The app has no way to add the missing one yet, so that month's total is short by its amount.
- **Unparsed lines:** a line that looks like a transaction but can't be read is reported as a warning and skipped.
