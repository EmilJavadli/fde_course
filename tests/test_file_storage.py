"""Contract tests: every FileStorage backend must behave the same way.

Local folder: always runs.
Azure Blob: runs when MJE_TEST_BLOB_CONNECTION_STRING is set (e.g. Azurite in Docker).
"""
import os
import tempfile
import unittest
import uuid
from pathlib import Path

from mje_patterns.file_storage import (INBOX, PROCESSED, BlobFileStorage, LocalFileStorage,
                                       ready_files)

BLOB_URL = os.environ.get("MJE_TEST_BLOB_CONNECTION_STRING")


class StorageContract:
    """Mixin with the shared tests. Subclasses provide self.storage."""

    def test_write_read_size(self):
        self.storage.write("inbox/a.csv", b"hello")
        self.assertEqual(self.storage.read("inbox/a.csv"), b"hello")
        self.assertEqual(self.storage.size("inbox/a.csv"), 5)

    def test_write_never_overwrites(self):
        self.storage.write("inbox/a.csv", b"first")
        with self.assertRaises(FileExistsError):
            self.storage.write("inbox/a.csv", b"second")
        self.assertEqual(self.storage.read("inbox/a.csv"), b"first")

    def test_missing_file_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            self.storage.read("inbox/nope.csv")
        with self.assertRaises(FileNotFoundError):
            self.storage.size("inbox/nope.csv")

    def test_list_only_direct_children(self):
        self.storage.write("inbox/a.csv", b"1")
        self.storage.write("processed/b.csv", b"2")
        self.assertEqual(self.storage.list_names(INBOX), ["inbox/a.csv"])
        self.assertEqual(self.storage.list_names("failed/"), [])

    def test_ready_files_need_a_marker(self):
        self.storage.write("inbox/a.csv", b"1")
        self.storage.write("inbox/b.csv", b"2")
        self.storage.write("inbox/b.csv.done", b"")
        self.storage.write("inbox/notes.txt", b"3")
        self.storage.write("inbox/notes.txt.done", b"")
        self.assertEqual(ready_files(self.storage), ["inbox/b.csv"])

    def test_move_never_overwrites(self):
        for content in (b"first", b"second"):
            self.storage.write("inbox/a.csv", content)
            self.storage.move("inbox/a.csv", PROCESSED)
        self.assertEqual(sorted(self.storage.list_names(PROCESSED)),
                         ["processed/a.csv", "processed/a_1.csv"])
        self.assertEqual(self.storage.read("processed/a.csv"), b"first")
        self.assertEqual(self.storage.list_names(INBOX), [])

    def test_move_of_missing_file_returns_none(self):
        self.assertIsNone(self.storage.move("inbox/gone.csv", PROCESSED))

    def test_delete_is_safe_to_repeat(self):
        self.storage.write("inbox/a.csv", b"1")
        self.storage.delete("inbox/a.csv")
        self.storage.delete("inbox/a.csv")  # no error the second time
        self.assertEqual(self.storage.list_names(INBOX), [])


class TestLocalFileStorage(StorageContract, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.storage = LocalFileStorage(Path(tmp.name))

    def test_rejects_path_traversal(self):
        with self.assertRaises(ValueError):
            self.storage.read("../secrets.txt")


@unittest.skipUnless(BLOB_URL, "set MJE_TEST_BLOB_CONNECTION_STRING to run against Blob Storage")
class TestBlobFileStorage(StorageContract, unittest.TestCase):
    def setUp(self):
        container_name = f"test-{uuid.uuid4().hex[:12]}"  # fresh container for every test
        self.storage = BlobFileStorage.from_connection_string(BLOB_URL, container_name)
        self.addCleanup(self.storage._container.delete_container)


if __name__ == "__main__":
    unittest.main()