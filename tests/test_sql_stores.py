"""Tests for the database-backed stores.

By default they run against SQLite (fast, no network).
Set MJE_TEST_DATABASE_URL to run the SAME tests against Postgres (e.g. Supabase).
"""
import os
import tempfile
import threading
import unittest
from pathlib import Path

from sqlalchemy import text

from mje_patterns.db import create_tables, make_engine
from mje_patterns.sql_stores import SqlEventStore, SqlResultStore

POSTGRES_URL = os.environ.get("MJE_TEST_DATABASE_URL")


class StoreTestBase(unittest.TestCase):
    """Fresh, empty database for every test."""

    def make_url(self) -> str:
        return "sqlite://"  # in-memory

    def setUp(self):
        self.engine = make_engine(self.make_url())
        create_tables(self.engine)
        with self.engine.begin() as conn:  # empty tables (matters for a shared Postgres)
            conn.execute(text("DELETE FROM analyses"))
            conn.execute(text("DELETE FROM webhook_events"))
        self.addCleanup(self.engine.dispose)
        self.results = SqlResultStore(self.engine)
        self.events = SqlEventStore(self.engine)


class ResultStoreTests:
    def test_save_and_get(self):
        analysis_id = self.results.save({"patterns": 3})
        self.assertEqual(self.results.get(analysis_id), {"analysis_id": analysis_id, "result": {"patterns": 3}})

    def test_missing_returns_none(self):
        self.assertIsNone(self.results.get("nope"))

    def test_same_idempotency_key_returns_same_id(self):
        first = self.results.save({"patterns": 3}, idempotency_key="key-1")
        second = self.results.save({"patterns": 999}, idempotency_key="key-1")
        self.assertEqual(first, second)
        self.assertEqual(self.results.get(first)["result"], {"patterns": 3})  # first result kept
        self.assertEqual(len(self.results.list_ids(limit=100)), 1)

    def test_many_requests_without_key_are_all_saved(self):
        for _ in range(3):
            self.results.save({"patterns": 1})
        self.assertEqual(len(self.results.list_ids(limit=100)), 3)

    def test_list_limit_offset(self):
        ids = [self.results.save({"n": n}) for n in range(5)]
        self.assertEqual(len(self.results.list_ids(limit=2, offset=1)), 2)
        self.assertEqual(set(self.results.list_ids(limit=100)), set(ids))

    def test_delete(self):
        analysis_id = self.results.save({"n": 1})
        self.assertTrue(self.results.delete(analysis_id))
        self.assertIsNone(self.results.get(analysis_id))
        self.assertFalse(self.results.delete(analysis_id))


class EventStoreTests:
    def test_first_claim_wins_second_is_duplicate(self):
        self.assertTrue(self.events.try_claim("evt-1"))
        self.assertFalse(self.events.try_claim("evt-1"))

    def test_status_lifecycle(self):
        self.assertIsNone(self.events.status("evt-1"))
        self.events.try_claim("evt-1")
        self.assertEqual(self.events.status("evt-1"), "received")
        self.events.mark("evt-1", "processed")
        self.assertEqual(self.events.status("evt-1"), "processed")
        self.assertTrue(self.events.is_known("evt-1"))


class TestSqliteStores(StoreTestBase, ResultStoreTests, EventStoreTests):
    pass


class TestDataSurvivesRestart(unittest.TestCase):
    """The whole point of this lesson: a new process sees the old data."""

    def test_new_engine_sees_previous_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            url = f"sqlite:///{Path(tmp) / 'mje.db'}"

            first_engine = make_engine(url)
            try:
                create_tables(first_engine)
                analysis_id = SqlResultStore(first_engine).save({"n": 1})
                SqlEventStore(first_engine).try_claim("evt-1")
            finally:
                first_engine.dispose()  # "container restarted"

            second_engine = make_engine(url)
            try:
                self.assertIsNotNone(SqlResultStore(second_engine).get(analysis_id))
                self.assertFalse(SqlEventStore(second_engine).try_claim("evt-1"))
            finally:
                second_engine.dispose()  # close the file BEFORE the folder is deleted


class TestConcurrentClaims(unittest.TestCase):
    """Two replicas receive the same webhook at the same moment: only one may win."""

    def test_only_one_thread_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = make_engine(f"sqlite:///{Path(tmp) / 'mje.db'}")
            try:
                create_tables(engine)
                store = SqlEventStore(engine)
                wins = []
                start = threading.Barrier(8)

                def worker():
                    start.wait()
                    wins.append(store.try_claim("evt-race"))

                threads = [threading.Thread(target=worker) for _ in range(8)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                self.assertEqual(wins.count(True), 1)
                self.assertEqual(wins.count(False), 7)
            finally:
                engine.dispose()  # close the file BEFORE the folder is deleted


@unittest.skipUnless(POSTGRES_URL, "set MJE_TEST_DATABASE_URL to run against Postgres")
class TestPostgresStores(StoreTestBase, ResultStoreTests, EventStoreTests):
    def make_url(self) -> str:
        return POSTGRES_URL


if __name__ == "__main__":
    unittest.main()
