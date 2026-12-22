"""Fabricated statement PDFs for end-to-end tests. Not real data.

write_pdf() draws text lines into a minimal one-page PDF (built by hand,
so no PDF-writing dependency), which pdfplumber reads back line for line.
The two layouts below match what the real parsers expect.
"""

from pathlib import Path


def write_pdf(path: Path, lines: list[str]) -> Path:
    def escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    body = ["BT", "/F1 8 Tf", "11 TL", "30 760 Td"]
    for line in lines:
        body.append(f"({escape(line)}) Tj T*")
    body.append("ET")
    stream = "\n".join(body).encode("latin-1")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return path


# Northwind Federal layout: statement period line, then one-line
# transactions (MMMDD description amount balance) and two-line debit
# card transactions.
NORTHWIND_JANUARY = [
    "NORTHWIND FEDERAL CREDIT UNION (fabricated)",
    "NON-DIVIDEND CHECK. ACCT ACCT# 2 01-01-26 THRU 01-31-26 PREVIOUS $1,000.00",
    "JAN02 DEPOSIT Payroll ACME CORP 2,000.00 3,000.00",
    "JAN05E DEBIT CARD DEBIT 45.10- 2,954.90",
    "000111222333 GREEN GROCER 12 MAIN ST ANYTOWN NY 01-04-26",
    "JAN09E DEBIT CARD DEBIT 12.50- 2,942.40",
    "000111222334 CORNER CAFE ANYTOWN NY 01-08-26",
    "JAN15 EFT AUTOMATED CLEARING STATE UNIVERSITY TUITION 1,500.00- 1,442.40",
    "JAN20 SOMETHING WEIRD WITH NO AMOUNT",
    "JAN31 NEW BALANCE 1,442.40",
]

# Contoso Bank layout: MM/DD/YY description signed-amount, with
# beginning and ending balances that the parser reconciles.
CONTOSO_FEBRUARY = [
    "Contoso Bank Everyday Checking (fabricated)",
    "Beginning balance on February 1, 2026 $500.00",
    "Ending balance on February 28, 2026 $434.01",
    "Date Description Amount",
    "02/03/26 PURCHASE 0202 GREEN GROCER ANYTOWN NY -40.25",
    "02/10/26 CHECKCARD 0209 STREAMING CO 800-555-0100 CA 24000000000000000000001 -15.99",
    "RECURRING",
    "02/14/26 CHECKCARD 0213 CORNER CAFE ANYTOWN NY -9.75",
]
