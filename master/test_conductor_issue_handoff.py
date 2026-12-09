"""지휘 상태 조회의 활성 일감 인계 위치 (`#1055`).

일감 도중 인계서가 작업 브랜치에만 커밋되면 main 인계서가 낡는다 — `conductor.snapshot()["issue"]` 가
활성 잠금·worktree·인계서 변경 커밋을 알린다. 임시 git 저장소와 임시 잠금 장부만 쓴다(운영 장부 무변경).

    ① 잠금 없음 → {"active": None}
    ② 잠금 + 작업 브랜치에서 인계서 변경 → newer_handoff True · handoff_commits 에 그 커밋
    ③ 잠금 + 인계서 아닌 파일만 변경 → newer_handoff False · 목록 비어 있음
    ④ 잠금 읽기 실패 → issue.error 고정 문구(경로 없음) · snapshot 의 master·worker 는 그대로

`.venv/bin/python master/test_conductor_issue_handoff.py`
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import issue_lock                                     # noqa: E402
from master.work import conductor as C                            # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


class IssueHandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo, self.lock, self.wt_root = base / "repo", base / "lock", base / "issues"
        self.repo.mkdir()
        self.lock.mkdir()
        (self.wt_root / "77").mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "user.name", "t")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/orchestrator-handoff.md").write_text("main 인계\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.start = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "-b", "issue/77")
        self.workspace = lambda: (self.repo, self.wt_root, "")

    def commit(self, path, text, message):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def lock_issue(self):
        result = issue_lock.acquire(self.lock, 77, branch="issue/77", start_rev=self.start, by="test")
        self.assertTrue(result.get("ok"), result)

    def test_no_lock(self):
        self.assertEqual(C.issue_handoff(lock_root=self.lock, workspace=self.workspace),
                         {"active": None, "verify": []})

    def test_verify_hold_1195(self):
        """`#1195` — 실측 점유는 활성 잠금이 없어도 issue.verify 에 남은 항목과 함께 뜬다."""
        self.lock_issue()
        issue_lock.hold_verify(self.lock, 77, [{"id": "C4", "item": "새 세션 실측", "when": "마감 뒤"}], by="test")
        got = C.issue_handoff(lock_root=self.lock, workspace=self.workspace)
        self.assertIsNone(got["active"])
        self.assertEqual([(v["issue_id"], [i["id"] for i in v["items"]]) for v in got["verify"]], [(77, ["C4"])])
        self.assertEqual(got["verify"][0]["items"][0]["item"], "새 세션 실측")

    def test_handoff_changed_on_branch(self):
        self.commit("master/x.py", "X = 1\n", "code")
        sha = self.commit("docs/orchestrator-handoff.md", "도중 인계\n", "중간 인계서")
        self.lock_issue()
        got = C.issue_handoff(lock_root=self.lock, workspace=self.workspace)
        self.assertEqual(got["active"], 77)
        self.assertEqual(got["branch"], "issue/77")
        self.assertEqual(got["start_rev"], self.start[:12])
        self.assertEqual(got["worktree"], str(self.wt_root / "77"))
        self.assertTrue(got["newer_handoff"])
        self.assertEqual(got["handoff_commits"], [{"sha": sha[:12], "subject": "중간 인계서"}])

    def test_no_handoff_change(self):
        self.commit("master/x.py", "X = 1\n", "code")
        self.lock_issue()
        got = C.issue_handoff(lock_root=self.lock, workspace=self.workspace)
        self.assertEqual((got["active"], got["newer_handoff"], got["handoff_commits"]), (77, False, []))

    def test_worktree_missing_is_null(self):
        self.lock_issue()
        got = C.issue_handoff(lock_root=self.lock, workspace=lambda: (self.repo, self.wt_root / "absent", ""))
        self.assertIsNone(got["worktree"])

    def test_read_failure_is_fixed_text(self):
        self.lock_issue()
        broken = lambda: (self.repo / "not-a-repo", self.wt_root, "")   # noqa: E731
        got = C.issue_handoff(lock_root=self.lock, workspace=broken)
        self.assertEqual(got, {"error": C.ISSUE_READ_FAILED})
        self.assertNotIn(str(self.repo), got["error"])

    def test_snapshot_carries_issue_and_keeps_existing_keys(self):
        snap = C.snapshot(issue=lambda: {"error": C.ISSUE_READ_FAILED})
        self.assertEqual(snap["issue"], {"error": C.ISSUE_READ_FAILED})
        for key in ("ok", "master", "worker", "note"):
            self.assertIn(key, snap)


if __name__ == "__main__":
    unittest.main()
