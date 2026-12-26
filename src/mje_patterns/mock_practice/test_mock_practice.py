import unittest
from unittest.mock import MagicMock, create_autospec, patch

from converter import to_eur, to_eur_global, to_eur_with_retry
from rates import RateClient


class TestReturnValue(unittest.TestCase):
    def setUp(self):
        self.client = create_autospec(RateClient, instance=True)
        # self.client = MagicMock()

    def test_task1_converts_with_scripted_rate(self):
        # TODO: make get_rate return 0.9, then check that 100 USD → 90.0
        self.client.get_rate.return_value = 0.9
        result = to_eur(100, "USD", self.client)
        self.assertEqual(result, 90.0)
        

    def test_task2_asks_for_the_right_currency(self):
        # TODO: return 0.9, call to_eur for USD, then check get_rate was called once with "USD"
        self.client.get_rate.return_value = 0.9
        to_eur(100, "USD", self.client)
        self.client.get_rate.assert_called_once_with("USD")

    def test_task3_eur_needs_no_rate(self):
        # TODO: convert 100 EUR; check the result is 100 AND get_rate was never called
        result = to_eur(100, "EUR", self.client)
        self.assertEqual(result, 100)
        self.client.get_rate.assert_not_called()

    def test_task4_zero_rate_is_rejected(self):
        # TODO: make get_rate return 0; check that to_eur raises ValueError
        self.client.get_rate.return_value = 0
        with self.assertRaises(ValueError):
            to_eur(100, "USD", self.client)


class TestSideEffect(unittest.TestCase):
    def setUp(self):
        self.client = create_autospec(RateClient, instance=True)

    def test_task5_timeout_propagates(self):
        # TODO: make get_rate raise TimeoutError; check that to_eur raises it too
        self.client.get_rate.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            to_eur(100, "USD", self.client)

    def test_task6_retry_succeeds_on_second_call(self):
        # TODO: first call times out, second returns 0.9
        #       check to_eur_with_retry returns 90.0 and get_rate was called 2 times
        self.client.get_rate.side_effect = [TimeoutError(), 0.9]
        result = to_eur_with_retry(100, "USD", self.client)
        self.assertEqual(result, 90.0)
        self.assertEqual(self.client.get_rate.call_count, 2)

    def test_task7_retry_gives_up(self):
        # TODO: every call times out; check to_eur_with_retry(..., attempts=3)
        #       raises TimeoutError and get_rate was called exactly 3 times
        self.client.get_rate.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            to_eur_with_retry(100, "USD", self.client, attempts=3)
        self.assertEqual(self.client.get_rate.call_count, 3)

    def test_task8_rate_table(self):
        rates = {"USD": 0.9, "PLN": 0.25, "GBP": 1.2}
        # TODO: use side_effect with a function so each currency gets its own rate
        #       check 100 → USD 90.0, PLN 25.0, GBP 120.0 (use subTest)
        def side_effect(currency):
            return rates[currency]
        self.client.get_rate.side_effect = side_effect
        for currency, expected in [("USD", 90.0), ("PLN", 25.0), ("GBP", 120.0)]:
            with self.subTest(currency=currency):
                result = to_eur(100, currency, self.client)
                self.assertEqual(result, expected)


class TestPatch(unittest.TestCase):
    def test_task10_patch_where_used(self):
        # TODO: patch fetch_rate (in the RIGHT module) to return 0.9
        #       check to_eur_global(100, "USD") == 90.0 and fetch_rate was called with "USD"
        with patch("converter.fetch_rate", return_value=0.9) as mock_fetch:
            result = to_eur_global(100, "USD")
            self.assertEqual(result, 90.0)
            mock_fetch.assert_called_with("USD")

    @patch("converter.fetch_rate", return_value=0.25)
    def test_task11_patch_as_decorator(self, mock_fetch):
        # TODO: rewrite this test using @patch as a decorator, returning 0.25 for PLN
        #       (you'll need to add a parameter to the method)
        result = to_eur_global(100, "PLN")
        self.assertEqual(result, 25.0)
        
        


if __name__ == "__main__":
    unittest.main()