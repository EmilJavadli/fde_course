"""Tests for the cloud-ready intake: files in FileStorage, claims and register in the database."""
import io
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import openpyxl

from mje_patterns.db import create_tables, make_engine
from mje_patterns.file_storage import LocalFileStorage
from mje_patterns.formats import SAP_PL_FORMAT
from mje_patterns.intake import scan_inbox
from mje_patterns.intake_store import SqlIntakeStore

GOOD_CSV = (
    "Doc No;GL Account;Amount;Posting Date\n"
    "1;110000;1.234,56;01.12.2026\n"
    "1;310000;1.234,56-;01.12.2026\n"
).encode("utf-8")

BAD_ROWS_CSV = (
    "Doc No;GL Account;Amount;Posting Date\n"
    "1;11A000;abc;01.12.2026\n"
).encode("utf-8")

FIXED_NOW = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)


class IntakeTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.storage = LocalFileStorage(Path(tmp.name))
        self.engine = make_engine("sqlite://")
        create_tables(self.engine)
        self.addCleanup(self.engine.dispose)
        self.store = SqlIntakeStore(self.engine, clock=lambda: FIXED_NOW)
        self.handler = Mock()

    def drop(self, name: str, content: bytes, done: bool = True) -> None:
        """Simulate the sender: write the file, then (optionally) the .done marker."""
        self.storage.write(f"inbox/{name}", content)
        if done:
            self.storage.write(f"inbox/{name}.done", b"")

    def scan(self, **kwargs):
        return scan_inbox(self.storage, self.store, SAP_PL_FORMAT, self.handler, **kwargs)

    def names(self, prefix: str) -> list:
        return sorted(n.split("/", 1)[1] for n in self.storage.list_names(prefix))


class TestHappyPath(IntakeTestCase):
    def test_good_file_is_processed_and_moved(self):
        self.drop("journals.csv", GOOD_CSV)

        [record] = self.scan()

        self.assertEqual(record.status, "processed")
        self.assertEqual(record.rows, 2)
        self.assertEqual(self.names("processed/"), ["journals.csv"])
        self.assertEqual(self.names("inbox/"), [])  # marker removed too
        self.handler.assert_called_once()

    def test_handler_gets_data_name_and_hash(self):
        self.drop("journals.csv", GOOD_CSV)
        self.scan()
        data, file_name, sha = self.handler.call_args.args
        self.assertEqual(len(data.df), 2)
        self.assertEqual(file_name, "journals.csv")
        self.assertEqual(len(sha), 64)

    def test_excel_file_works_too(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Export"
        ws.append(["Doc No", "GL Account", "Amount", "Posting Date"])
        ws.append(["1", 110000, 10, "01.12.2026"])
        buffer = io.BytesIO()
        wb.save(buffer)
        self.drop("journals.xlsx", buffer.getvalue())

        [record] = self.scan()

        self.assertEqual(record.status, "processed")

    def test_register_is_an_audit_trail_in_the_database(self):
        self.drop("journals.csv", GOOD_CSV)
        self.scan()

        [entry] = self.store.records()
        self.assertEqual(entry.file_name, "journals.csv")
        self.assertEqual(entry.status, "processed")
        self.assertEqual(len(entry.sha256), 64)
        self.assertEqual(entry.handled_at.replace(tzinfo=timezone.utc), FIXED_NOW)


class TestReadiness(IntakeTestCase):
    def test_file_without_marker_is_left_alone(self):
        self.drop("journals.csv", GOOD_CSV, done=False)

        self.assertEqual(self.scan(), [])
        self.assertEqual(self.names("inbox/"), ["journals.csv"])
        self.handler.assert_not_called()

    def test_unsupported_files_are_ignored(self):
        self.drop("notes.txt", b"hello")
        self.assertEqual(self.scan(), [])


class TestExactlyOnce(IntakeTestCase):
    def test_same_content_again_is_a_duplicate_even_if_renamed(self):
        self.drop("journals.csv", GOOD_CSV)
        self.scan()
        self.drop("journals_copy.csv", GOOD_CSV)

        [record] = self.scan()

        self.assertEqual(record.status, "duplicate")
        self.assertEqual(self.names("duplicates/"), ["journals_copy.csv"])
        self.handler.assert_called_once()

    def test_running_twice_does_nothing_new(self):
        self.drop("journals.csv", GOOD_CSV)
        self.scan()
        self.assertEqual(self.scan(), [])

    def test_same_name_never_overwrites(self):
        for content in [GOOD_CSV, GOOD_CSV.replace(b"1.234,56", b"9,99")]:
            self.drop("journals.csv", content)
            self.scan()
        self.assertEqual(self.names("processed/"), ["journals.csv", "journals_1.csv"])


class TestFailures(IntakeTestCase):
    def test_row_issues_fail_the_whole_file(self):
        self.drop("bad.csv", BAD_ROWS_CSV)

        [record] = self.scan()

        self.assertEqual(record.status, "failed")
        self.assertIn("row 2", record.message)
        self.assertEqual(self.names("failed/"), ["bad.csv"])
        self.handler.assert_not_called()

    def test_failed_file_can_be_fixed_and_resubmitted(self):
        self.drop("bad.csv", BAD_ROWS_CSV)
        self.scan()
        self.drop("fixed.csv", GOOD_CSV)
        [record] = self.scan()
        self.assertEqual(record.status, "processed")

    def test_handler_crash_is_recorded_and_same_content_can_be_retried(self):
        self.handler.side_effect = RuntimeError("database down")
        self.drop("journals.csv", GOOD_CSV)
        with self.assertLogs("mje_patterns.intake", level="ERROR"):
            [record] = self.scan()
        self.assertEqual(record.status, "failed")
        self.assertNotIn("database down", record.message)

        self.handler.side_effect = None  # problem fixed: send the SAME file again
        self.drop("journals.csv", GOOD_CSV)
        [retry] = self.scan()
        self.assertEqual(retry.status, "processed")

    def test_oversized_file_fails_without_reading(self):
        self.drop("huge.csv", GOOD_CSV)

        [record] = self.scan(max_bytes=10)

        self.assertEqual(record.status, "failed")
        self.assertIn("larger than", record.message)
        self.assertEqual(self.names("failed/"), ["huge.csv"])


class TestSeveralReplicas(IntakeTestCase):
    """Two workers (replicas) share one inbox and one database."""

    def test_second_worker_skips_a_file_the_first_is_processing(self):
        other_worker = SqlIntakeStore(self.engine, clock=lambda: FIXED_NOW)
        seen_by_other = []

        def slow_handler(data, file_name, sha):
            # While worker A is still busy, worker B scans the same inbox
            seen_by_other.extend(scan_inbox(self.storage, other_worker, SAP_PL_FORMAT, Mock()))

        self.handler.side_effect = slow_handler
        self.drop("journals.csv", GOOD_CSV)

        [record] = self.scan()

        self.assertEqual(record.status, "processed")
        self.assertEqual(seen_by_other, [])  # B left the file alone
        self.assertEqual(len(self.store.records()), 1)

    def test_stale_claim_is_taken_over(self):
        self.store.claim("a" * 64, "inbox/x.csv")  # a worker claimed it, then crashed
        five_min_later = SqlIntakeStore(self.engine, clock=lambda: FIXED_NOW + timedelta(minutes=5))
        sixteen_min_later = SqlIntakeStore(self.engine, clock=lambda: FIXED_NOW + timedelta(minutes=16))

        self.assertEqual(five_min_later.claim("a" * 64, "inbox/x.csv"), "processing")
        self.assertEqual(sixteen_min_later.claim("a" * 64, "inbox/x.csv"), "claimed")


class TestConcurrentClaims(unittest.TestCase):
    def test_only_one_worker_wins_a_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = make_engine(f"sqlite:///{Path(tmp) / 'mje.db'}")
            try:
                create_tables(engine)
                store = SqlIntakeStore(engine)
                results = []
                start = threading.Barrier(8)

                def worker():
                    start.wait()
                    results.append(store.claim("b" * 64, "inbox/x.csv"))

                threads = [threading.Thread(target=worker) for _ in range(8)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                self.assertEqual(results.count("claimed"), 1)
                self.assertEqual(results.count("processing"), 7)
            finally:
                engine.dispose()  # close the file BEFORE the folder is deleted (Windows)