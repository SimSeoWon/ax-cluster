"""문서 수정안 대조 패스 — 교차 계열 선택·fail-closed·제외 기록 (#1186)."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master.doc_sync import DocSyncError, digest
from master.doc_sync import verify as V

AGY_EXPIRED = "Error: Please sign in to view available models."


def artifact(*decisions):
    docs = []
    for number, decision in enumerate(decisions):
        after = "old\n" if decision == "unchanged" else f"new {number}\n"
        docs.append(dict(id=f"doc{number}", path=f"doc{number}.md", role="guide",
                         decision=decision, after=after, after_sha256=digest(after),
                         reason="refresh", citations=["source.py:1"], diff="-old\n+new\n",
                         evidence=[dict(path="source.py", text="VALUE = 1\n")]))
    return dict(schema_version=1, documents=docs, failures=[])


class Recorder:
    """리뷰어별 응답을 차례로 돌려주는 대역. 부른 리뷰어를 기록한다."""

    def __init__(self, **answers):
        self.answers = {name: list(values) for name, values in answers.items()}
        self.calls = []

    def __call__(self, reviewer, prompt, timeout):
        self.calls.append((reviewer, prompt))
        return self.answers[reviewer].pop(0)


def run(art, caller, lane="codex"):
    with contextlib.redirect_stderr(io.StringIO()) as err:
        result = V.check(art, lane=lane, caller=caller)
    return result, err.getvalue()


class VerifyTests(unittest.TestCase):
    def test_reviewer_is_other_family(self):
        self.assertEqual(V.reviewers_for("codex"), ("agy", ""))
        self.assertEqual(V.reviewers_for("claude"), ("agy", "codex"))
        self.assertEqual(V.reviewers_for("agy"), ("codex", ""))

    def test_approve_keeps_document_with_hash(self):
        caller = Recorder(agy=[("- \nVERDICT: APPROVE", "")])
        result, log = run(artifact("update"), caller)
        doc = result["documents"][0]
        self.assertEqual(doc["verification"]["verdict"], "APPROVE")
        self.assertEqual(doc["verification"]["after_sha256"], doc["after_sha256"])
        self.assertEqual(result["failures"], [])
        self.assertIn("대조 통과: doc0 (agy", log)
        self.assertIn("source.py:1 VALUE = 1", caller.calls[0][1])
        self.assertIn("+new", caller.calls[0][1])

    def test_conflict_and_unsupported_are_excluded_with_reason(self):
        caller = Recorder(agy=[
            ("- 충돌: 퇴고는 언제나 Antigravity — source.py:1\nVERDICT: REQUEST_CHANGES", ""),
            ("- 근거 없음: 새 단계 서술\nVERDICT: REQUEST_CHANGES", "")])
        result, log = run(artifact("update", "update"), caller)
        self.assertEqual(result["documents"], [])
        reasons = [f["reason"] for f in result["failures"]]
        self.assertIn("대조 차단 (doc0, agy): 충돌: 퇴고는 언제나 Antigravity — source.py:1", reasons[0])
        self.assertIn("대조 차단 (doc1, agy): 근거 없음: 새 단계 서술", reasons[1])
        self.assertIn("대조 차단: doc0", log)

    def test_malformed_and_missing_output_fail_closed(self):
        caller = Recorder(agy=[("looks fine to me", ""), (None, "timeout")])
        result, _ = run(artifact("update", "update"), caller)
        self.assertEqual(result["documents"], [])
        self.assertIn("판정 계약 위반(malformed)", result["failures"][0]["reason"])
        self.assertIn("판정 계약 위반(no_output): timeout", result["failures"][1]["reason"])
        self.assertIsNone(result["failures"][1]["raw_response"])

    def test_unchanged_is_not_sent(self):
        caller = Recorder()
        result, _ = run(artifact("unchanged"), caller)
        self.assertEqual(caller.calls, [])
        self.assertEqual(len(result["documents"]), 1)

    def test_auth_expiry_falls_back_once_to_other_family(self):
        caller = Recorder(agy=[(None, AGY_EXPIRED)], codex=[("VERDICT: APPROVE", "")])
        result, log = run(artifact("update"), caller, lane="claude")
        self.assertEqual([c[0] for c in caller.calls], ["agy", "codex"])
        self.assertEqual(result["documents"][0]["verification"]["reviewer"], "codex")
        self.assertIn("대체 리뷰어 codex", log)

    def test_auth_expiry_without_alternate_blocks(self):
        caller = Recorder(agy=[(None, AGY_EXPIRED)])
        result, log = run(artifact("update"), caller, lane="codex")
        self.assertEqual([c[0] for c in caller.calls], ["agy"])
        self.assertEqual(result["documents"], [])
        self.assertIn("대체 리뷰어 없음", log)

    def test_other_failure_does_not_fall_back(self):
        caller = Recorder(agy=[(None, "rc=1 crashed")])
        result, _ = run(artifact("update"), caller, lane="claude")
        self.assertEqual([c[0] for c in caller.calls], ["agy"])
        self.assertEqual(result["documents"], [])

    def test_real_call_requires_usage_log(self):
        with self.assertRaisesRegex(DocSyncError, "usage_log"):
            V.check(artifact("update"), lane="codex")


if __name__ == "__main__":
    unittest.main()
