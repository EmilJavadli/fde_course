"""POST /v1/intake/scan with the real SQL stores (SQLite) and a local folder."""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from mje_patterns.api import app
from mje_patterns.config import Settings, get_settings
from mje_patterns.db import create_tables, make_engine
from mje_patterns.dependencies import get_file_storage, get_intake_store, get_store
from mje_patterns.file_storage import LocalFileStorage
from mje_patterns.intake_store import SqlIntakeStore
from mje_patterns.sql_stores import SqlResultStore

API_KEY = "test-key"
GOOD_CSV = (
    "Doc No;GL Account;Amount;Posting Date\n"
    "1;110000;1.234,56;01.12.2026\n"
    "1;310000;1.234,56-;01.12.2026\n"
).encode("utf-8")


class TestIntakeScanEndpoint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.storage = LocalFileStorage(Path(tmp.name))
        engine = make_engine("sqlite://")
        create_tables(engine)
        self.addCleanup(engine.dispose)
        self.results = SqlResultStore(engine)
        self.intake = SqlIntakeStore(engine)
        settings = Settings(_env_file=None, api_keys=API_KEY, webhook_secret="w", min_occurrences=2)

        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_file_storage] = lambda: self.storage
        app.dependency_overrides[get_intake_store] = lambda: self.intake
        app.dependency_overrides[get_store] = lambda: self.results
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app, headers={"X-API-Key": API_KEY})

    def drop(self, name, content):
        self.storage.write(f"inbox/{name}", content)
        self.storage.write(f"inbox/{name}.done", b"")

    def test_scan_processes_file_and_saves_one_analysis(self):
        self.drop("journals.csv", GOOD_CSV)

        response = self.client.post("/v1/intake/scan")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["handled"], 1)
        self.assertEqual(body["files"][0]["status"], "processed")
        self.assertEqual(len(self.results.list_ids(limit=100)), 1)

    def test_same_content_never_creates_a_second_analysis(self):
        self.drop("journals.csv", GOOD_CSV)
        self.client.post("/v1/intake/scan")
        self.drop("copy.csv", GOOD_CSV)

        body = self.client.post("/v1/intake/scan").json()

        self.assertEqual(body["files"][0]["status"], "duplicate")
        self.assertEqual(len(self.results.list_ids(limit=100)), 1)

    def test_empty_inbox(self):
        self.assertEqual(self.client.post("/v1/intake/scan").json(), {"handled": 0, "files": []})

    def test_requires_api_key(self):
        response = self.client.post("/v1/intake/scan", headers={"X-API-Key": "wrong"})
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()