"""Diagnostic store tests using real SQLite connections in isolated project twins."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import fcntl
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master import diagnostic_store as store
from master.context_search.paths import ProjectPaths


class DiagnosticStoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paths = ProjectPaths("AX", self.root)
        self.success = store.Attempt("first", "rev1", "rules1", 1, "success",
                                     checked={"a": [], "b": [{"rule": "coupling", "line": 8}]})

    def test_lazy_creation_and_project_isolation(self):
        other_root = self.root / "other"
        other_root.mkdir()
        other = ProjectPaths("Other", other_root)
        self.assertEqual(store.latest_checked(self.paths, "rules1"), {})
        self.assertIsNone(store.latest_success(self.paths, "rules1"))
        self.assertEqual(store.history(self.paths, "first"), [])
        self.assertEqual(list(self.root.iterdir()), [other_root])
        self.assertTrue(store.record(self.paths, self.success))
        self.assertTrue(self.paths.diagnostic_db.is_file())
        self.assertEqual(store.latest_checked(other, "rules1"), {})
        self.assertEqual(list(other_root.iterdir()), [])

    def test_latest_checked_is_per_rule_version(self):
        store.record(self.paths, self.success)
        store.record(self.paths, store.Attempt("second", "rev2", "rules2", 1, "partial",
                                               checked={"b": [], "c": []}, failed={"a": "boom"}))
        store.record(self.paths, store.Attempt("third", "rev3", "rules1", 1, "success", checked={"a": [{"line": 1}]}))
        got = store.latest_checked(self.paths, "rules1")
        self.assertEqual({t: r["run_id"] for t, r in got.items()}, {"a": "third", "b": "first"})
        self.assertEqual((got["a"]["revision"], got["a"]["findings"]), ("rev3", [{"line": 1}]))
        self.assertEqual(set(store.latest_checked(self.paths, "rules2")), {"b", "c"})

    def test_partial_and_failed_attempts_preserve_success(self):
        store.record(self.paths, self.success)
        partial = store.Attempt("second", "rev2", "rules1", 1, "partial",
                                checked={"a": []}, failed={"b": "timeout"}, excluded={"c": "outside scope"})
        store.record(self.paths, partial)
        self.assertEqual({t: r["run_id"] for t, r in store.latest_checked(self.paths, "rules1").items()},
                         {"a": "second", "b": "first"})
        self.assertEqual(store.history(self.paths, "second")[0]["failed"], {"b": "timeout"})
        store.record(self.paths, replace(partial, number=2, status="failed",
                                         checked={}, failed={"a": "interrupted"}))
        self.assertEqual(store.latest_checked(self.paths, "rules1")["a"]["run_id"], "second")
        self.assertEqual(store.latest_success(self.paths, "rules1")["run_id"], "first")

    def test_replay_and_late_retry(self):
        store.record(self.paths, self.success)
        store.record(self.paths, replace(self.success, run_id="newer", revision="rev2"))
        retry = replace(self.success, number=2)
        self.assertTrue(store.record(self.paths, retry))
        self.assertFalse(store.record(self.paths, retry))
        with self.assertRaises(ValueError):
            store.record(self.paths, replace(retry, checked={"a": []}))
        self.assertEqual([row["number"] for row in store.history(self.paths, "first")], [1, 2])
        self.assertEqual(store.latest_success(self.paths, "rules1")["revision"], "rev2")

    def _record_concurrently(self, attempts):
        start = Barrier(len(attempts), timeout=10)

        def record(attempt):
            start.wait()
            return store.record(self.paths, attempt)

        with ThreadPoolExecutor(max_workers=len(attempts)) as pool:
            return list(pool.map(record, attempts))

    def test_concurrent_first_write_replay(self):
        results = self._record_concurrently([self.success] * 3)
        self.assertEqual(sorted(results), [False, False, True])
        self.assertEqual(len(store.history(self.paths, "first")), 1)

    def test_concurrent_first_write_distinct_attempts_use_wal(self):
        attempts = [replace(self.success, run_id=f"run-{number}") for number in range(3)]
        self.assertEqual(self._record_concurrently(attempts), [True, True, True])
        for attempt in attempts:
            records = store.history(self.paths, attempt.run_id)
            self.assertEqual([row["run_id"] for row in records], [attempt.run_id])
        with closing(sqlite3.connect(self.paths.diagnostic_db)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone(), ("wal",))

    def test_wal_setup_failure_releases_lock_and_connection(self):
        path = self.paths.diagnostic_db
        lock_path = path.with_name(f".{path.name}.wal.lock")
        connections = []

        def fail_setup(conn):
            connections.append(conn)
            with lock_path.open("ab") as lock:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            raise RuntimeError("WAL setup failed")

        with patch.object(store.sqlite_util, "apply", fail_setup):
            with self.assertRaisesRegex(RuntimeError, "WAL setup failed"):
                store.record(self.paths, self.success)
        with self.assertRaises(sqlite3.ProgrammingError):
            connections[0].execute("SELECT 1")
        with lock_path.open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertTrue(store.record(self.paths, self.success))


if __name__ == "__main__":
    unittest.main()
