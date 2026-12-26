"""Tests for ExchangeRateClient: no network, no real waiting."""
import unittest
from datetime import date
from decimal import Decimal

import httpx

from mje_patterns.rates_client import (
    ExchangeRateClient,
    RateRequestError,
    RateResponseError,
    RateServiceUnavailable,
    RetryPolicy,
    backoff_delay,
    parse_retry_after,
)

OK = httpx.Response(200, json={"currency": "PLN", "rate": "0.2345"})
DAY = date(2026, 12, 17)


class FakeServer:
    """Plays a scripted list of responses (or exceptions), one per request, and records requests."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ClientTestCase(unittest.TestCase):
    def make_client(self, *script, policy=RetryPolicy(max_attempts=4)):
        self.server = FakeServer(*script)
        self.sleeps: list[float] = []
        http = httpx.Client(transport=httpx.MockTransport(self.server))
        return ExchangeRateClient(
            "https://rates.example.com", "secret-token",
            http=http, policy=policy,
            sleep=self.sleeps.append,         # Record waits instead of sleeping
            rand=lambda: 1.0,                 # No randomness: always the full cap
        )


# ---------------------------------------------------------------- pure functions
class TestBackoff(unittest.TestCase):
    def test_doubles_each_attempt_up_to_max(self):
        policy = RetryPolicy(base_delay=0.5, max_delay=3.0)
        delays = [backoff_delay(a, policy, rand=lambda: 1.0) for a in range(1, 6)]
        self.assertEqual(delays, [0.5, 1.0, 2.0, 3.0, 3.0])

    def test_jitter_scales_delay(self):
        policy = RetryPolicy(base_delay=0.5, max_delay=8.0)
        self.assertEqual(backoff_delay(3, policy, rand=lambda: 0.25), 0.5)

    def test_parse_retry_after(self):
        cases = {"5": 5.0, "0": 0.0, "-3": 0.0, None: None,
                 "Wed, 21 Oct 2026 07:28:00 GMT": None}
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(parse_retry_after(value), expected)


# ---------------------------------------------------------------- behavior
class TestHappyPath(ClientTestCase):
    def test_returns_decimal_rate(self):
        client = self.make_client(OK)

        self.assertEqual(client.get_rate("PLN", DAY), Decimal("0.2345"))
        self.assertEqual(self.sleeps, [])

    def test_sends_url_date_and_auth_header(self):
        client = self.make_client(OK)
        client.get_rate("PLN", DAY)

        request = self.server.requests[0]
        self.assertEqual(request.url.path, "/rates/PLN")
        self.assertEqual(request.url.params["date"], "2026-12-17")
        self.assertEqual(request.headers["Authorization"], "Bearer secret-token")


class TestRetries(ClientTestCase):
    def test_retries_5xx_then_succeeds(self):
        client = self.make_client(httpx.Response(503), httpx.Response(500), OK)

        with self.assertLogs("mje_patterns.rates_client", level="WARNING"):
            rate = client.get_rate("PLN", DAY)

        self.assertEqual(rate, Decimal("0.2345"))
        self.assertEqual(len(self.server.requests), 3)
        self.assertEqual(self.sleeps, [0.5, 1.0])            # Backoff: 0.5, then 1.0

    def test_retries_timeouts_and_connection_errors(self):
        client = self.make_client(httpx.ReadTimeout("slow"), httpx.ConnectError("down"), OK)

        with self.assertLogs("mje_patterns.rates_client", level="WARNING"):
            self.assertEqual(client.get_rate("PLN", DAY), Decimal("0.2345"))

    def test_respects_retry_after_on_429(self):
        client = self.make_client(httpx.Response(429, headers={"Retry-After": "3"}), OK)

        with self.assertLogs("mje_patterns.rates_client", level="WARNING"):
            client.get_rate("PLN", DAY)

        self.assertEqual(self.sleeps, [3.0])

    def test_gives_up_after_max_attempts(self):
        client = self.make_client(*[httpx.Response(503)] * 4)

        with self.assertLogs("mje_patterns.rates_client", level="WARNING"):
            with self.assertRaisesRegex(RateServiceUnavailable, "4 attempts"):
                client.get_rate("PLN", DAY)

        self.assertEqual(len(self.server.requests), 4)
        self.assertEqual(len(self.sleeps), 3)                # No wait after the final attempt

    def test_never_retries_client_errors(self):
        for status in [400, 401, 404, 422]:
            with self.subTest(status=status):
                client = self.make_client(httpx.Response(status))
                with self.assertRaises(RateRequestError):
                    client.get_rate("PLN", DAY)
                self.assertEqual(len(self.server.requests), 1)
                self.assertEqual(self.sleeps, [])


class TestTask1RetryAfterCap(ClientTestCase):
    def test_gives_up_when_told_to_wait_too_long(self):
        client = self.make_client(httpx.Response(429, headers={"Retry-After": "3600"}), OK,
                                  policy=RetryPolicy(max_delay=8.0))

        with self.assertRaisesRegex(RateServiceUnavailable, "3600"):
            client.get_rate("PLN", DAY)

        self.assertEqual(self.sleeps, [])                    # Did NOT sleep for an hour


class TestTask2BadBody(ClientTestCase):
    def test_unusable_200_is_not_retried(self):
        bodies = [httpx.Response(200, text="<html>Maintenance</html>"),
                  httpx.Response(200, json={"currency": "PLN", "rate": "0"}),
                  httpx.Response(200, json={"currency": "PLN"})]
        for body in bodies:
            with self.subTest(body=body.text):
                client = self.make_client(body)
                with self.assertRaises(RateResponseError):
                    client.get_rate("PLN", DAY)
                self.assertEqual(len(self.server.requests), 1)


if __name__ == "__main__":
    unittest.main()