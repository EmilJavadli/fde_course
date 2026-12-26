import os
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pandas as pd
from pydantic import ValidationError

from mje_patterns.practice import (
    JournalClassification,  # noqa: F401  (used indirectly via parse_llm_output)
    NormalizedLine,
    RefactorySettings,
    SapDocument,
    SapLine,
    VendorInvoice,
    build_repair_prompt,
    parse_llm_output,
    validate_rows,
)


class TestEx1VendorInvoice(unittest.TestCase):
    def setUp(self):
        self.valid = {"invoice_id": "INV-000123", "amount": "99.90",
                      "currency": "PLN", "due_date": "2027-01-15"}

    def test_valid_invoice(self):
        inv = VendorInvoice(**self.valid)
        self.assertEqual(inv.amount, Decimal("99.90"))
        self.assertEqual(inv.due_date, date(2027, 1, 15))

    def test_invalid_values(self):
        cases = [("invoice_id", "INV-12"), ("amount", "0"),
                 ("amount", "10.555"), ("currency", "GBP")]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValidationError):
                    VendorInvoice(**{**self.valid, field: value})


class TestEx3NormalizedLine(unittest.TestCase):
    def test_normalizes_to_sap_format(self):
        for raw in ["110000", "110000.0", " 110000 ", 110000, "0000110000"]:
            with self.subTest(raw=raw):
                self.assertEqual(NormalizedLine(gl_account=raw).gl_account, "0000110000")

    def test_rejects_invalid(self):
        for raw in ["11A000", "12345678901", ""]:
            with self.subTest(raw=raw):
                with self.assertRaises(ValidationError):
                    NormalizedLine(gl_account=raw)


class TestEx4SapLine(unittest.TestCase):
    def test_reads_sap_names_and_signs_amount(self):
        line = SapLine.model_validate({"HKONT": "110000", "WRBTR": "100.00", "SHKZG": "H"})
        self.assertEqual(line.signed_amount, Decimal("-100.00"))

    def test_python_names_also_work(self):
        line = SapLine(gl_account="110000", amount="50", dc_indicator="S")
        self.assertEqual(line.signed_amount, Decimal("50"))

    def test_dump_uses_sap_names_and_includes_computed(self):
        dumped = SapLine(gl_account="110000", amount="50",
                         dc_indicator="S").model_dump(by_alias=True)
        self.assertTrue({"HKONT", "WRBTR", "SHKZG", "signed_amount"} <= dumped.keys())

    def test_negative_amount_rejected(self):
        with self.assertRaises(ValidationError):
            SapLine.model_validate({"HKONT": "110000", "WRBTR": "-5", "SHKZG": "S"})


class TestEx5SapDocument(unittest.TestCase):
    BALANCED = [
        {"HKONT": "620000", "WRBTR": "1000.00", "SHKZG": "S"},
        {"HKONT": "210000", "WRBTR": "1000.00", "SHKZG": "H"},
    ]

    @staticmethod
    def make_doc(lines):
        return {"BUKRS": "PL01", "BLART": "SA", "BUDAT": "2026-12-17", "lines": lines}

    def test_balanced_document(self):
        doc = SapDocument.model_validate(self.make_doc(self.BALANCED))
        self.assertEqual(len(doc.lines), 2)

    def test_unbalanced_document(self):
        lines = [self.BALANCED[0], {**self.BALANCED[1], "WRBTR": "999.99"}]
        with self.assertRaisesRegex(ValidationError, "does not balance"):
            SapDocument.model_validate(self.make_doc(lines))

    def test_error_points_to_exact_nested_field(self):
        lines = [self.BALANCED[0], {**self.BALANCED[1], "SHKZG": "X"}]
        with self.assertRaises(ValidationError) as ctx:
            SapDocument.model_validate(self.make_doc(lines))
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("lines", 1, "SHKZG"))


class TestEx6LlmOutput(unittest.TestCase):
    GOOD = ('{"category": "accrual", "confidence": 0.9, '
            '"rationale": "Monthly rent accrual reversed next period", "automatable": true}')

    def test_parses_plain_and_fenced_json(self):
        self.assertEqual(parse_llm_output(self.GOOD).category, "accrual")
        self.assertEqual(parse_llm_output(f"```json\n{self.GOOD}\n```").confidence, 0.9)

    def test_rejects_extra_fields(self):
        with self.assertRaises(ValidationError):
            parse_llm_output(self.GOOD[:-1] + ', "notes": "extra"}')

    def test_repair_prompt_names_the_bad_fields(self):
        bad = self.GOOD.replace("0.9", "1.5").replace('"accrual"', '"Accrual"')
        with self.assertRaises(ValidationError) as ctx:
            parse_llm_output(bad)
        prompt = build_repair_prompt(ctx.exception)
        self.assertIn("- confidence:", prompt)
        self.assertIn("- category:", prompt)


class TestEx7RefactorySettings(unittest.TestCase):
    def setUp(self):
        # Replaces the pytest monkeypatch fixture; restored automatically after each test
        patcher = patch.dict(os.environ, {
            "REFACTORY_MODEL_ENDPOINT": "databricks-claude",
            "REFACTORY_API_TOKEN": "super-secret",
        })
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reads_env_and_hides_secret(self):
        s = RefactorySettings(_env_file=None)
        self.assertEqual(s.timeout_seconds, 30)
        self.assertNotIn("super-secret", str(s))
        self.assertEqual(s.api_token.get_secret_value(), "super-secret")

    def test_missing_required_value_fails(self):
        del os.environ["REFACTORY_MODEL_ENDPOINT"]   # Restored by patch.dict cleanup
        with self.assertRaises(ValidationError):
            RefactorySettings(_env_file=None)

    def test_out_of_range_timeout_fails(self):
        os.environ["REFACTORY_TIMEOUT_SECONDS"] = "0"
        with self.assertRaises(ValidationError):
            RefactorySettings(_env_file=None)


class TestEx8ValidateRows(unittest.TestCase):
    def test_splits_valid_and_invalid_rows(self):
        df = pd.DataFrame({
            "doc_id": ["1", "1", "2"],
            "gl_account": ["110000", "310000", "ABC"],
            "amount": ["10", "-10", "5"],
            "posting_date": ["2026-12-01"] * 3,
        })
        valid, report = validate_rows(df)
        self.assertEqual(len(valid), 2)
        self.assertEqual(report.iloc[0]["row"], 2)
        self.assertEqual(report.iloc[0]["field"], "gl_account")


if __name__ == "__main__":
    unittest.main()