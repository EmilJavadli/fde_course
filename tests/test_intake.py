"""Tests for the folder intake: real files in a temporary folder."""
import io
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import openpyxl

from mje_patterns.formats import SAP_PL_FORMAT
from mje_patterns.intake import IntakeFolders, Register, scan_inbox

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
        self.folders = IntakeFolders(Path(tmp.name))
        self.folders.create()
        self.handler = Mock()

    def drop(self, name: str, content: bytes, done: bool = True) -> Path:
        """Simulate the sender: write the file, then (optionally) the .done marker."""
        path = self.folders.inbox / name
        path.write_bytes(content)
        if done:
            (self.folders.inbox / f"{name}.done").write_text("")
        return path

    def scan(self, **kwargs):
        return scan_inbox(self.folders, SAP_PL_FORMAT, self.handler,
                          now=lambda: FIXED_NOW, **kwargs)

    def names(self, folder: Path) -> list[str]:
        return sorted(p.name for p in folder.iterdir())


class TestHappyPath(IntakeTestCase):
    def test_good_file_is_processed_and_moved(self):
        self.drop("journals.csv", GOOD_CSV)

        [record] = self.scan()

        self.assertEqual(record.status, "processed")
        self.assertEqual(record.rows, 2)
        self.assertEqual(self.names(self.folders.processed), ["journals.csv"])
        self.assertEqual(self.names(self.folders.inbox), [])            # Marker removed too
        self.handler.assert_called_once()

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

    def test_register_is_an_audit_trail(self):
        self.drop("journals.csv", GOOD_CSV)
        self.scan()

        [entry] = Register(self.folders.register_file).records()
        self.assertEqual(entry.file_name, "journals.csv")
        self.assertEqual(entry.handled_at, "2026-12-22T09:00:00+00:00")
        self.assertEqual(len(entry.sha256), 64)


class TestReadiness(IntakeTestCase):
    def test_file_without_marker_is_left_alone(self):
        self.drop("journals.csv", GOOD_CSV, done=False)               # Still being written

        self.assertEqual(self.scan(), [])
        self.assertEqual(self.names(self.folders.inbox), ["journals.csv"])
        self.handler.assert_not_called()

    def test_unsupported_files_are_ignored(self):
        self.drop("notes.txt", b"hello")
        self.assertEqual(self.scan(), [])


class TestExactlyOnce(IntakeTestCase):
    def test_same_content_again_is_a_duplicate_even_if_renamed(self):
        self.drop("journals.csv", GOOD_CSV)
        self.scan()
        self.drop("journals_copy.csv", GOOD_CSV)                       # Same bytes, new name

        [record] = self.scan()

        self.assertEqual(record.status, "duplicate")
        self.assertEqual(self.names(self.folders.duplicates), ["journals_copy.csv"])
        self.handler.assert_called_once()                               # Not processed twice

    def test_running_twice_does_nothing_new(self):
        self.drop("journals.csv", GOOD_CSV)
        self.scan()
        self.assertEqual(self.scan(), [])

    def test_same_name_never_overwrites(self):
        for content in [GOOD_CSV, GOOD_CSV.replace(b"1.234,56", b"9,99")]:
            self.drop("journals.csv", content)
            self.scan()
        self.assertEqual(self.names(self.folders.processed), ["journals.csv", "journals_1.csv"])


class TestFailures(IntakeTestCase):
    def test_row_issues_fail_the_whole_file(self):
        self.drop("bad.csv", BAD_ROWS_CSV)

        [record] = self.scan()

        self.assertEqual(record.status, "failed")
        self.assertIn("row 2", record.message)
        self.assertEqual(self.names(self.folders.failed), ["bad.csv"])
        self.handler.assert_not_called()

    def test_failed_file_can_be_fixed_and_resubmitted(self):
        self.drop("bad.csv", BAD_ROWS_CSV)
        self.scan()
        self.drop("fixed.csv", GOOD_CSV)
        [record] = self.scan()
        self.assertEqual(record.status, "processed")

    def test_handler_crash_is_recorded_not_lost(self):
        self.handler.side_effect = RuntimeError("database down")
        self.drop("journals.csv", GOOD_CSV)

        with self.assertLogs("mje_patterns.intake", level="ERROR"):
            [record] = self.scan()

        self.assertEqual(record.status, "failed")
        self.assertNotIn("database down", record.message)

    def test_task1_oversized_file_fails_without_reading(self):
        self.drop("huge.csv", GOOD_CSV)

        [record] = self.scan(max_bytes=10)

        self.assertEqual(record.status, "failed")
        self.assertIn("larger than", record.message)


if __name__ == "__main__":
    unittest.main()