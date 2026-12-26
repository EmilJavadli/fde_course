"""Tests for webhook verification and the webhook endpoint."""
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from mje_patterns.api import app
from mje_patterns.config import Settings, get_settings
from mje_patterns.dependencies import get_event_store, get_now
from mje_patterns.webhooks import EventStore, WebhookVerificationError, sign, verify

SECRET = "whsec-test-123"
NOW = 1_798_000_000                                  # A fixed "current time" (Unix seconds)

EVENT = {"event_id": "evt-001", "file_name": "journals_2026-12.xlsx",
         "created_at": "2026-12-22T09:00:00Z"}


def signed_headers(body: bytes, secret: str = SECRET, timestamp: int = NOW) -> dict[str, str]:
    """What a genuine sender would attach to the request."""
    ts = str(timestamp)
    return {"X-Timestamp": ts, "X-Signature": sign(secret, ts, body),
            "Content-Type": "application/json"}


# ---------------------------------------------------------------- pure verification
class TestVerify(unittest.TestCase):
    def test_valid_signature_passes(self):
        body = b'{"a": 1}'
        verify(SECRET, str(NOW), sign(SECRET, str(NOW), body), body, now=NOW)   # No exception

    def test_any_change_breaks_the_signature(self):
        body = b'{"amount": "100.00"}'
        signature = sign(SECRET, str(NOW), body)
        cases = {
            "body changed": (SECRET, str(NOW), b'{"amount": "900.00"}'),
            "wrong secret": ("other-secret", str(NOW), body),
            "timestamp changed": (SECRET, str(NOW + 1), body),
        }
        for name, (secret, ts, b) in cases.items():
            with self.subTest(name):
                with self.assertRaises(WebhookVerificationError):
                    verify(secret, ts, signature, b, now=NOW)

    def test_missing_headers(self):
        with self.assertRaises(WebhookVerificationError):
            verify(SECRET, None, None, b"{}", now=NOW)

    def test_task2_old_timestamp_is_rejected_even_if_signed(self):
        old = str(NOW - 3600)                                  # Captured an hour ago
        body = b'{"a": 1}'
        with self.assertRaisesRegex(WebhookVerificationError, "tolerance"):
            verify(SECRET, old, sign(SECRET, old, body), body, now=NOW)


# ---------------------------------------------------------------- endpoint
class WebhookTestCase(unittest.TestCase):
    def setUp(self):
        self.events = EventStore()
        self.settings = Settings(_env_file=None, webhook_secret=SECRET)
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_event_store] = lambda: self.events
        app.dependency_overrides[get_now] = lambda: NOW
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app, raise_server_exceptions=False)

    def send(self, event=EVENT, headers=None):
        body = json.dumps(event).encode()
        return self.client.post("/v1/webhooks/exports", content=body,
                                headers=headers if headers is not None else signed_headers(body))


class TestWebhookEndpoint(WebhookTestCase):
    def test_genuine_event_is_accepted_and_processed(self):
        response = self.send()

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"status": "accepted"})
        self.assertEqual(self.events.status("evt-001"), "processed")    # Background task ran

    def test_forged_or_unsigned_calls_are_rejected(self):
        body = json.dumps(EVENT).encode()
        cases = {
            "no headers": {},
            "wrong secret": signed_headers(body, secret="guessed"),
        }
        for name, headers in cases.items():
            with self.subTest(name):
                with self.assertLogs("mje_patterns.routers.webhooks", level="WARNING"):
                    response = self.send(headers=headers)
                self.assertEqual(response.status_code, 401)
        self.assertFalse(self.events.is_known("evt-001"))

    def test_tampered_body_is_rejected(self):
        original = json.dumps(EVENT).encode()
        headers = signed_headers(original)
        tampered = dict(EVENT, file_name="evil.xlsx")

        with self.assertLogs("mje_patterns.routers.webhooks", level="WARNING"):
            response = self.send(event=tampered, headers=headers)

        self.assertEqual(response.status_code, 401)

    def test_signed_but_invalid_body_returns_422(self):
        response = self.send(event={"event_id": "evt-002"})               # Missing fields
        self.assertEqual(response.status_code, 422)

    def test_unconfigured_secret_rejects_everything(self):
        self.settings = Settings(_env_file=None, webhook_secret=None)
        with self.assertLogs("mje_patterns.routers.webhooks", level="ERROR"):
            self.assertEqual(self.send().status_code, 401)

    def test_task3_redelivery_is_processed_once(self):
        with patch("mje_patterns.routers.webhooks.handle_export_ready") as handler:
            first = self.send()
            second = self.send()                                          # Sender retries

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json(), {"status": "duplicate"})
        handler.assert_called_once()


if __name__ == "__main__":
    unittest.main()