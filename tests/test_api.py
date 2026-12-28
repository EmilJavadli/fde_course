"""Tests for the MJE Patterns HTTP API (v1, with dependencies)."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from mje_patterns.api import app
from mje_patterns.config import Settings, get_settings
from mje_patterns.dependencies import get_store
from mje_patterns.storage import ResultStore

from mje_patterns.db import create_tables, make_engine
from mje_patterns.dependencies import get_store
from mje_patterns.sql_stores import SqlResultStore

API_KEY = "test-key"
WEBHOOK_SECRET = "test-secret"

LINES = [
    {"doc_id": "1", "gl_account": "110000", "amount": "100.00", "posting_date": "2026-12-01"},
    {"doc_id": "1", "gl_account": "310000", "amount": "-100.00", "posting_date": "2026-12-01"},
    {"doc_id": "2", "gl_account": "110000", "amount": "50.00", "posting_date": "2026-12-02"},
    {"doc_id": "2", "gl_account": "310000", "amount": "-50.00", "posting_date": "2026-12-02"},
    {"doc_id": "3", "gl_account": "400000", "amount": "10.00", "posting_date": "2026-12-03"},
    {"doc_id": "3", "gl_account": "500000", "amount": "-10.00", "posting_date": "2026-12-03"},
]


class TestStartupLog(unittest.TestCase):
    def test_startup_logs_safe_summary_without_secrets(self):
        settings = Settings(_env_file=None, api_keys=API_KEY, webhook_secret=WEBHOOK_SECRET)

        with patch("mje_patterns.api.get_settings", return_value=settings), \
             self.assertLogs("mje_patterns.api", level="INFO") as logs:
            with TestClient(app):  # "with" runs the lifespan (startup and shutdown)
                pass

        text = "\n".join(logs.output)
        self.assertIn("1 key(s) configured", text)
        self.assertNotIn("test-key", text)
        self.assertNotIn("test-secret", text)

class ApiTestCase(unittest.TestCase):
    """Every test gets its OWN store and settings, injected via dependency overrides."""

    def setUp(self):
        self.store = ResultStore()
        self.settings = Settings(_env_file=None, min_occurrences=2, api_keys=API_KEY, webhook_secret=WEBHOOK_SECRET)

        app.dependency_overrides[get_store] = lambda: self.store
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.addCleanup(app.dependency_overrides.clear)

        self.client = TestClient(app, raise_server_exceptions=False,
                                 headers={"X-API-Key": API_KEY})

    def create_analysis(self, lines=None, **extra):
        body = {"lines": LINES if lines is None else lines, **extra}
        return self.client.post("/v1/analyses", json=body)

class TestApiWithSqlStore(ApiTestCase):
    def setUp(self):
        super().setUp()
        engine = make_engine("sqlite://")
        create_tables(engine)
        self.addCleanup(engine.dispose)
        self.store = SqlResultStore(engine)
        app.dependency_overrides[get_store] = lambda: self.store

    def test_create_get_and_idempotent_replay(self):
        headers = {"Idempotency-Key": "abc-123"}
        first = self.client.post("/v1/analyses", json={"lines": LINES}, headers=headers)
        second = self.client.post("/v1/analyses", json={"lines": LINES}, headers=headers)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json()["analysis_id"], second.json()["analysis_id"])
        got = self.client.get(f"/v1/analyses/{first.json()['analysis_id']}")
        self.assertEqual(got.status_code, 200)

class TestHealth(ApiTestCase):
    def test_health_needs_no_key(self):
        response = self.client.get("/health", headers={"X-API-Key": ""})
        self.assertEqual(response.status_code, 200)


class TestCreateAnalysis(ApiTestCase):
    def test_returns_201_and_stores_result(self):
        response = self.create_analysis()

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["result"]["recurring_documents"], 2)
        self.assertIsNotNone(self.store.get(body["analysis_id"]))   # Saved in OUR store

    def test_uses_configured_default_when_not_given(self):
        self.settings = Settings(_env_file=None, min_occurrences=3, api_keys=API_KEY, webhook_secret=WEBHOOK_SECRET)

        body = self.create_analysis().json()

        self.assertEqual(body["result"]["min_occurrences"], 3)
        self.assertEqual(body["result"]["recurring_documents"], 0)

    def test_request_value_overrides_default(self):
        body = self.create_analysis(min_occurrences=5).json()
        self.assertEqual(body["result"]["min_occurrences"], 5)

    def test_invalid_input_returns_422(self):
        bad = [dict(LINES[0], gl_account="11A000"), LINES[1]]
        response = self.create_analysis(lines=bad)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["details"][0]["field"], "lines.0.gl_account")


class TestReadAnalyses(ApiTestCase):
    def test_get_existing_and_missing(self):
        analysis_id = self.create_analysis().json()["analysis_id"]
        self.assertEqual(self.client.get(f"/v1/analyses/{analysis_id}").status_code, 200)
        self.assertEqual(self.client.get("/v1/analyses/nope").status_code, 404)

    def test_old_unversioned_path_is_gone(self):
        self.assertEqual(self.client.get("/analyses").status_code, 404)


class TestTask1Pagination(ApiTestCase):
    def test_limit_and_offset(self):
        ids = [self.create_analysis().json()["analysis_id"] for _ in range(5)]

        page = self.client.get("/v1/analyses?limit=2&offset=1").json()

        self.assertEqual(page, ids[1:3])

    def test_invalid_values(self):
        for query in ["limit=0", "limit=101", "offset=-1"]:
            with self.subTest(query=query):
                self.assertEqual(self.client.get(f"/v1/analyses?{query}").status_code, 422)


class TestTask2Delete(ApiTestCase):
    def test_delete_then_404(self):
        analysis_id = self.create_analysis().json()["analysis_id"]

        self.assertEqual(self.client.delete(f"/v1/analyses/{analysis_id}").status_code, 204)
        self.assertEqual(self.client.delete(f"/v1/analyses/{analysis_id}").status_code, 404)
        self.assertIsNone(self.store.get(analysis_id))


class TestTask3ApiKey(ApiTestCase):
    def test_missing_or_wrong_key_returns_401(self):
        for headers in [{"X-API-Key": ""}, {"X-API-Key": "wrong"}]:
            with self.subTest(headers=headers):
                response = self.client.get("/v1/analyses", headers=headers)
                self.assertEqual(response.status_code, 401)

    def test_no_header_at_all_returns_401(self):
        bare = TestClient(app, raise_server_exceptions=False)
        self.assertEqual(bare.get("/v1/analyses").status_code, 401)


class TestUnexpectedErrors(ApiTestCase):
    def test_bug_returns_500_and_saves_nothing(self):
        with patch("mje_patterns.routers.analyses.analyze", side_effect=RuntimeError("secret")):
            with self.assertLogs("mje_patterns.api", level="ERROR"):
                response = self.create_analysis()

        self.assertEqual(response.status_code, 500)
        self.assertNotIn("secret", response.text)
        self.assertEqual(self.store.list_ids(limit=100), [])

class TestTask3Idempotency(ApiTestCase):
    def test_same_key_returns_same_analysis(self):
        headers = {"Idempotency-Key": "abc-123"}

        first = self.client.post("/v1/analyses", json={"lines": LINES}, headers=headers)
        second = self.client.post("/v1/analyses", json={"lines": LINES}, headers=headers)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(first.json()["analysis_id"], second.json()["analysis_id"])
        self.assertEqual(len(self.store.list_ids(limit=100)), 1)      # Only ONE stored

    def test_different_keys_create_separate_analyses(self):
        for key in ["key-1", "key-2"]:
            self.client.post("/v1/analyses", json={"lines": LINES}, headers={"Idempotency-Key": key})
        self.assertEqual(len(self.store.list_ids(limit=100)), 2)

    def test_without_key_every_request_creates_one(self):
        for _ in range(2):
            self.create_analysis()
        self.assertEqual(len(self.store.list_ids(limit=100)), 2)

    def test_overlong_key_is_rejected(self):
        response = self.client.post("/v1/analyses", json={"lines": LINES},
                                    headers={"Idempotency-Key": "x" * 101})
        self.assertEqual(response.status_code, 422)

if __name__ == "__main__":
    unittest.main()