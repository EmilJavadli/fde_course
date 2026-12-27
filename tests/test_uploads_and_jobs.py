"""Tests for CSV uploads and background jobs."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from mje_patterns.api import app
from mje_patterns.config import Settings, get_settings
from mje_patterns.csv_input import InvalidUpload, parse_journal_csv
from mje_patterns.dependencies import get_job_store, get_store
from mje_patterns.jobs import run_analysis_job
from mje_patterns.storage import JobStore, ResultStore

API_KEY = "test-key"
WEBHOOK_SECRET = "test-secret"

CSV_COMMA = (
    "doc_id,gl_account,amount\n"
    "1,0000110000,100.00\n1,0000310000,-100.00\n"
    "2,0000110000,50.00\n2,0000310000,-50.00\n"
    "3,0000400000,10.00\n3,0000500000,-10.00\n"
).encode("utf-8")


CSV_SEMICOLON = (                                  # European Excel export: ; and decimal commas
    "doc_id;gl_account;amount\n"
    "1;0000110000;100,00\n1;0000310000;-100,00\n"
    "2;0000110000;50,00\n2;0000310000;-50,00\n"
).encode("utf-8")


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.store = ResultStore()
        self.jobs = JobStore()
        self.settings = Settings(_env_file=None, min_occurrences=2, api_keys=API_KEY, webhook_secret=WEBHOOK_SECRET,
                                 max_upload_bytes=1_000)

        app.dependency_overrides[get_store] = lambda: self.store
        app.dependency_overrides[get_job_store] = lambda: self.jobs
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.addCleanup(app.dependency_overrides.clear)

        self.client = TestClient(app, raise_server_exceptions=False,
                                 headers={"X-API-Key": API_KEY})

    def upload(self, path, content=CSV_COMMA, filename="journals.csv", **form):
        return self.client.post(path, files={"file": (filename, content, "text/csv")}, data=form)


# ---------------------------------------------------------------- parsing (no HTTP)
class TestParseJournalCsv(unittest.TestCase):
    def test_keeps_leading_zeros(self):
        df = parse_journal_csv(CSV_COMMA)
        self.assertEqual(df["gl_account"].iloc[0], "0000110000")

    def test_removes_excel_bom(self):
        df = parse_journal_csv(b"\xef\xbb\xbf" + CSV_COMMA)
        self.assertIn("doc_id", df.columns)

    def test_missing_columns(self):
        with self.assertRaisesRegex(InvalidUpload, "gl_account"):
            parse_journal_csv(b"doc_id,amount\n1,5\n")

    def test_not_utf8(self):
        with self.assertRaisesRegex(InvalidUpload, "UTF-8"):
            parse_journal_csv("doc_id,gl_account\n1,Opłata\n".encode("cp1250"))

    def test_task1_semicolon_file(self):
        df = parse_journal_csv(CSV_SEMICOLON)
        self.assertEqual(list(df.columns), ["doc_id", "gl_account", "amount"])
        self.assertEqual(df["amount"].iloc[0], "100,00")

    def test_task2_empty_file(self):
        for content in [b"", b"   \n"]:
            with self.subTest(content=content):
                with self.assertRaisesRegex(InvalidUpload, "empty"):
                    parse_journal_csv(content)


# ---------------------------------------------------------------- upload endpoint
class TestUploadEndpoint(ApiTestCase):
    def test_upload_returns_201_and_result(self):
        response = self.upload("/v1/analyses/upload")

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["result"]["total_documents"], 3)
        self.assertEqual(body["result"]["recurring_documents"], 2)
        self.assertIsNotNone(self.store.get(body["analysis_id"]))

    def test_form_field_overrides_default(self):
        body = self.upload("/v1/analyses/upload", min_occurrences="3").json()
        self.assertEqual(body["result"]["min_occurrences"], 3)

    def test_wrong_file_type_returns_415(self):
        response = self.upload("/v1/analyses/upload", filename="journals.xlsx")
        self.assertEqual(response.status_code, 415)

    def test_too_large_returns_413(self):
        big = CSV_COMMA + b"9,0000110000,1.00\n" * 100          # > 1,000 bytes
        response = self.upload("/v1/analyses/upload", content=big)
        self.assertEqual(response.status_code, 413)

    def test_bad_content_returns_422_with_reason(self):
        response = self.upload("/v1/analyses/upload", content=b"doc_id,amount\n1,5\n")
        self.assertEqual(response.status_code, 422)
        self.assertIn("gl_account", response.json()["error"]["message"])

    def test_missing_file_returns_422(self):
        response = self.client.post("/v1/analyses/upload")
        self.assertEqual(response.status_code, 422)


# ---------------------------------------------------------------- jobs
class TestJobs(ApiTestCase):
    def test_submit_returns_202_and_job_finishes(self):
        response = self.upload("/v1/jobs")

        self.assertEqual(response.status_code, 202)
        job_id = response.json()["job_id"]

        # TestClient runs background tasks before returning, so the job is already done
        job = self.client.get(f"/v1/jobs/{job_id}").json()
        self.assertEqual(job["status"], "done")
        self.assertIsNotNone(self.store.get(job["analysis_id"]))

    def test_bad_file_is_rejected_before_a_job_exists(self):
        response = self.upload("/v1/jobs", content=b"doc_id\n1\n")
        self.assertEqual(response.status_code, 422)

    def test_failed_job_reports_safe_error(self):
        with patch("mje_patterns.jobs.analyze", side_effect=RuntimeError("secret detail")):
            with self.assertLogs("mje_patterns.jobs", level="ERROR"):
                job_id = self.upload("/v1/jobs").json()["job_id"]

        job = self.client.get(f"/v1/jobs/{job_id}").json()
        self.assertEqual(job["status"], "failed")
        self.assertNotIn("secret detail", str(job))

    def test_task3_location_header(self):
        response = self.upload("/v1/jobs")
        job_id = response.json()["job_id"]
        self.assertEqual(response.headers["Location"], f"/v1/jobs/{job_id}")

    def test_task3_unknown_job_returns_404(self):
        self.assertEqual(self.client.get("/v1/jobs/nope").status_code, 404)


class TestRunAnalysisJob(unittest.TestCase):
    """The job function is plain Python, so we can test its steps directly."""

    def test_status_goes_pending_running_done(self):
        jobs, store = JobStore(), ResultStore()
        job = jobs.create()
        self.assertEqual(jobs.get(job.job_id).status, "pending")

        run_analysis_job(job.job_id, parse_journal_csv(CSV_COMMA), 2, jobs, store)

        self.assertEqual(jobs.get(job.job_id).status, "done")


if __name__ == "__main__":
    unittest.main()