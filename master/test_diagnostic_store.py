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
        self.assertEqual(store.lookup(self.paths, "rev1", "rules1", ["a"])["status"], "missing")
        self.assertIsNone(store.latest_success(self.paths, "rules1"))
        self.assertEqual(store.history(self.paths, "first"), [])
        self.assertFalse(self.paths.diagnostic_db.exists())
        self.assertTrue(store.record(self.paths, self.success))
        self.assertTrue(self.paths.diagnostic_db.is_file())
        self.assertEqual(store.lookup(other, "rev1", "rules1", ["a"])["status"], "missing")
        self.assertFalse(other.diagnostic_db.exists())

    def test_applicability_and_findings(self):
        store.record(self.paths, self.success)
        result = store.lookup(self.paths, "rev1", "rules1", ["b", "a"])
        self.assertEqual(result["status"], "applicable")
        self.assertEqual(result["results"]["a"]["findings"], [])
        self.assertEqual(result["results"]["b"]["findings"], [{"rule": "coupling", "line": 8}])
        for revision, rules in [("rev2", "rules1"), ("rev1", "rules2")]:
            result = store.lookup(self.paths, revision, rules, ["a", "c"])
            self.assertEqual((result["status"], result["stale"], result["missing"]), ("stale", ["a"], ["c"]))
        result = store.lookup(self.paths, "rev1", "rules1", ["a", "c"])
        self.assertEqual((result["status"], result["missing"]), ("partial", ["c"]))

    def test_latest_checked_prefers_current_rules(self):
        self.assertEqual(store.latest_checked(self.paths, "rules1"), {})
        store.record(self.paths, self.success)
        store.record(self.paths, store.Attempt("second", "rev2", "rules2", 1, "partial",
                                               checked={"b": [], "c": []}, failed={"a": "boom"}))
        got = store.latest_checked(self.paths, "rules1")
        self.assertEqual({t: r["run_id"] for t, r in got.items()}, {"a": "first", "b": "first", "c": "second"})
        got = store.latest_checked(self.paths, "other")
        self.assertEqual({t: r["run_id"] for t, r in got.items()}, {"a": "first", "b": "second", "c": "second"})

    def test_same_content_reuses_older_revision(self):
        store.record(self.paths, self.success)
        asked = []

        def same(target, rev):
            asked.append((target, rev))
            return target == "b"

        result = store.lookup(self.paths, "rev2", "rules1", ["a", "b", "c"], same_content=same)
        self.assertEqual(result["status"], "partial")
        self.assertEqual((list(result["results"]), result["stale"], result["missing"]), (["b"], ["a"], ["c"]))
        self.assertEqual(result["results"]["b"]["revision"], "rev1")
        self.assertEqual(sorted(asked), [("a", "rev1"), ("b", "rev1")])
        result = store.lookup(self.paths, "rev1", "rules2", ["b"], same_content=lambda *_: True)
        self.assertEqual((result["status"], result["stale"]), ("stale", ["b"]))

    def test_partial_and_failed_attempts_preserve_success(self):
        store.record(self.paths, self.success)
        partial = store.Attempt("second", "rev2", "rules1", 1, "partial",
                                checked={"a": []}, failed={"b": "timeout"}, excluded={"c": "outside scope"})
        store.record(self.paths, partial)
        result = store.lookup(self.paths, "rev2", "rules1", ["a", "b", "c"])
        self.assertEqual((result["status"], result["unverified"]), ("partial", ["b", "c"]))
        self.assertEqual(store.history(self.paths, "second")[0]["failed"], {"b": "timeout"})
        store.record(self.paths, replace(partial, number=2, status="failed",
                                         checked={}, failed={"a": "interrupted"}))
        self.assertEqual(store.lookup(self.paths, "rev2", "rules1", ["a"])["status"], "applicable")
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
