import json
import unittest
from unittest.mock import create_autospec

from mje_patterns.classifier import ClassificationFailed, LLMClient, classify_journal

VALID = json.dumps({
    "category": "accrual", "confidence": 0.9,
    "rationale": "Monthly rent accrual reversed next period", "automatable": True,
})
INVALID = VALID.replace("0.9", "1.5")          # confidence out of range


class TestClassifyJournal(unittest.TestCase):
    def setUp(self):
        # A fake LLM client with the same interface as the real one
        self.client = create_autospec(LLMClient, instance=True)

    def test_returns_classification_on_first_valid_answer(self):
        self.client.complete.return_value = VALID

        result = classify_journal("Rent accrual December", self.client)

        self.assertEqual(result.category, "accrual")
        self.client.complete.assert_called_once()

    def test_repairs_after_invalid_answer(self):
        self.client.complete.side_effect = [INVALID, VALID]

        with self.assertLogs("mje_patterns.classifier", level="WARNING"):
            result = classify_journal("Rent accrual December", self.client)

        self.assertEqual(result.confidence, 0.9)
        self.assertEqual(self.client.complete.call_count, 2)
        second_prompt = self.client.complete.call_args_list[1].args[0]
        self.assertIn("- confidence:", second_prompt)

    def test_retries_after_timeout(self):
        self.client.complete.side_effect = [TimeoutError(), VALID]

        with self.assertLogs("mje_patterns.classifier", level="WARNING") as logs:
            result = classify_journal("Rent accrual December", self.client)

        self.assertEqual(result.category, "accrual")
        self.assertIn("timed out", logs.output[0])

    def test_gives_up_after_max_attempts(self):
        self.client.complete.return_value = INVALID

        with self.assertLogs("mje_patterns.classifier", level="WARNING"):
            with self.assertRaises(ClassificationFailed):
                classify_journal("Rent accrual December", self.client, max_attempts=3)

        self.assertEqual(self.client.complete.call_count, 3)

    def test_rejects_invalid_max_attempts(self):
        with self.assertRaises(ValueError):
            classify_journal("x", self.client, max_attempts=0)
        self.client.complete.assert_not_called()

    def test_autospec_catches_typos(self):
        with self.assertRaises(AttributeError):
            self.client.complet("prompt")       # Misspelled method name


if __name__ == "__main__":
    unittest.main()