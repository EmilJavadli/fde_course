"""Tests for the mapping layer: messy customer files → our standard table."""
import io
import unittest
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pandas as pd

from mje_patterns.formats import SAP_PL_FORMAT, CustomerFormat
from mje_patterns.normalize import (
    MappingError,
    normalize,
    normalize_gl,
    parse_amount,
    parse_date,
    read_excel_rows,
)

PL = SAP_PL_FORMAT


def make_xlsx(rows, sheet="Export") -> bytes:
    """Build a real .xlsx file in memory, exactly as given (rows of Python values)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# A typical finance export: title, blank row, header on row 3, mixed cell types, totals row
MESSY_EXPORT = [
    ["Manual journal export – December 2026"],                       # Excel row 1
    [],                                                                # row 2
    ["Doc No", "GL Account", "Amount", "Posting Date"],               # row 3: header
    ["1", 110000, "1.234,56", datetime(2026, 12, 1)],                 # row 4: GL as NUMBER
    ["1", "0000310000", "-1.234,56", "01.12.2026"],                   # row 5: date as TEXT
    [2, 110000, 50, datetime(2026, 12, 2)],                           # row 6: amount as NUMBER
    [2, 620000, -50.0, 46358],                                         # row 7: date as SERIAL
    ["Total", None, "0,00", None],                                     # row 8: totals row
]


# ---------------------------------------------------------------- single values
class TestParseAmount(unittest.TestCase):
    def test_text_with_polish_separators(self):
        for text, expected in [("1.234,56", "1234.56"), ("-1.234,56", "-1234.56"), ("0,5", "0.5")]:
            with self.subTest(text=text):
                self.assertEqual(parse_amount(text, PL), Decimal(expected))

    def test_real_numbers_are_not_reparsed(self):
        # A NUMBER cell 1234.5 must NOT be treated as text "1234.5" with "." as thousands
        self.assertEqual(parse_amount(1234.5, PL), Decimal("1234.5"))
        self.assertEqual(parse_amount(50, PL), Decimal("50"))

    def test_rejects_garbage(self):
        for value in ["", None, "abc", "12,34,56", True, float("nan")]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_amount(value, PL)

    def test_task1_sap_trailing_minus_and_brackets(self):
        self.assertEqual(parse_amount("1.234,56-", PL), Decimal("-1234.56"))
        self.assertEqual(parse_amount("(1.234,56)", PL), Decimal("-1234.56"))


class TestOtherParsers(unittest.TestCase):
    def test_gl_padding_and_excel_numbers(self):
        for value in [110000, 110000.0, "110000", " 0000110000 "]:
            with self.subTest(value=value):
                self.assertEqual(normalize_gl(value, PL), "0000110000")
        for bad in ["11A000", "12345678901", None]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize_gl(bad, PL)

    def test_dates_in_all_excel_shapes(self):
        expected = date(2026, 12, 1)
        for value in [datetime(2026, 12, 1), date(2026, 12, 1), "01.12.2026", 46357]:
            with self.subTest(value=value):
                self.assertEqual(parse_date(value, PL), expected)
        with self.assertRaisesRegex(ValueError, "date format"):
            parse_date("2026-12-01", PL)                    # Wrong format for this customer


# ---------------------------------------------------------------- whole files
class TestExcelFile(unittest.TestCase):
    def setUp(self):
        self.raw = read_excel_rows(make_xlsx(MESSY_EXPORT), PL)

    def test_finds_header_and_keeps_excel_row_numbers(self):
        self.assertEqual(list(self.raw["_source_row"])[:2], [4, 5])

    def test_normalizes_to_standard_table(self):
        result = normalize(self.raw, PL)

        df = result.df
        self.assertEqual(list(df.columns), ["doc_id", "gl_account", "amount", "posting_date"])
        self.assertEqual(df["gl_account"].tolist(),
                         ["0000110000", "0000310000", "0000110000", "0000620000"])
        self.assertEqual(df["amount"].tolist(),
                         [Decimal("1234.56"), Decimal("-1234.56"), Decimal("50"), Decimal("-50.0")])
        self.assertEqual(df["posting_date"].tolist(),
                         [date(2026, 12, 1), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 2)])
        self.assertEqual(sum(df["amount"]), 0)             # Still balances after conversion

    def test_task2_summary_rows_are_skipped_not_errors(self):
        result = normalize(self.raw, PL)
        self.assertEqual(result.issues, [])
        self.assertEqual(result.skipped_rows, 1)

    def test_bad_cells_reported_with_excel_row(self):
        rows = MESSY_EXPORT[:4] + [["3", "11A000", "abc", "31.02.2026"]]
        result = normalize(read_excel_rows(make_xlsx(rows), PL), PL)

        self.assertEqual(len(result.df), 1)                # The good row survives
        self.assertEqual({(i.row, i.column) for i in result.issues},
                         {(5, "gl_account"), (5, "amount"), (5, "posting_date")})

    def test_structural_problems_raise_mapping_error(self):
        cases = {
            "no header": make_xlsx([["just", "some", "text"]]),
            "wrong sheet": make_xlsx(MESSY_EXPORT, sheet="Sheet1"),
            "not excel": b"this is not an xlsx file",
        }
        for name, content in cases.items():
            with self.subTest(name):
                with self.assertRaises(MappingError):
                    read_excel_rows(content, PL)

    def test_missing_column_names_the_accepted_headers(self):
        raw = pd.DataFrame({"Doc No": ["1"], "Amount": ["1,00"], "Posting Date": ["01.12.2026"]})
        with self.assertRaisesRegex(MappingError, "gl_account"):
            normalize(raw, PL)


class TestCustomerFormat(unittest.TestCase):
    def test_same_separators_rejected(self):
        with self.assertRaises(ValueError):
            CustomerFormat(name="x", columns=dict(PL.columns),
                           decimal_separator=",", thousands_separator=",")


class TestTask3UsFormat(unittest.TestCase):
    def test_same_logic_handles_a_us_export(self):
        from mje_patterns.formats import FORMATS
        us = FORMATS["us_erp"]
        raw = pd.read_csv(io.StringIO(
            "Document Number,Account,Amount (USD),Date\n"
            '7,110000,"1,234.56",12/01/2026\n'
            '7,310000,"(1,234.56)",12/01/2026\n'), dtype=str)

        result = normalize(raw, us)

        self.assertEqual(result.issues, [])
        self.assertEqual(result.df["amount"].tolist(), [Decimal("1234.56"), Decimal("-1234.56")])
        self.assertEqual(result.df["posting_date"].iloc[0], date(2026, 12, 1))


if __name__ == "__main__":
    unittest.main()