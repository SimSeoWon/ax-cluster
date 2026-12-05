"""Diagnostic store tests using real SQLite connections in isolated project twins."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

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
        self.assertFalse(self.paths.diagnostic_db.exists())
        self.assertTrue(store.record(self.paths, self.success))
        self.assertTrue(self.paths.diagnostic_db.is_file())
        self.assertEqual(store.latest_checked(other, "rules1"), {})
        self.assertFalse(other.diagnostic_db.exists())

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

    def test_concurrent_first_write_replay(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: store.record(self.paths, self.success), range(3)))
        self.assertEqual(sorted(results), [False, False, True])
        self.assertEqual(len(store.history(self.paths, "first")), 1)


if __name__ == "__main__":
    unittest.main()
