"""세션 시작 잔재 열거 (`#1193`) — `master/work/leftovers.py`.

임시 git 저장소(+ bare origin)와 임시 홈만 쓴다 — 운영 저장소·홈은 읽지 않는다.

    ① origin issue/* — main 에 닿으면 SAFE · 고유 커밋이면 REVIEW · 활성 일감은 뺀다
    ② stash — 늘 REVIEW, 메시지를 사유로
    ③ 홈 mktemp형 폴더 — git 밖 폴더 REVIEW · 병합·깨끗한 임시 worktree SAFE · 이름 안 맞으면 무시
    ④ 기계 단위 열거(RepoScan) 매핑 — 활성 일감 행 제외 · 병합된 로컬 issue/* 는 SAFE 로 승격
    ⑤ 전체 실패 → 고정 문구 error · 부분 실패 → errors 에 남기고 나머지는 연다
    ⑥ snapshot(leftovers=True) 만 leftovers 를 싣고 기본 호출은 기존 키 그대로

`.venv/bin/python master/test_leftovers.py`
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.work import conductor as C                            # noqa: E402
from master.work import leftovers as L                            # noqa: E402
from master.work.cleanup import RepoScan                          # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


class LeftoversTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.origin, self.repo, self.home = base / "origin.git", base / "repo", base / "home"
        self.home.mkdir()
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.repo)], check=True,
                       capture_output=True)
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "user.name", "t")
        self.commit("a.txt", "a\n", "base")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        git(self.repo, "fetch", "-q", "origin")

    def commit(self, path, text, message):
        (self.repo / path).write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def by_target(self, rows, needle):
        hits = [r for r in rows if needle in r["target"]]
        self.assertEqual(len(hits), 1, rows)
        return hits[0]

    def test_remote_issue_branches(self):
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/issue/5")       # main 과 같은 끝
        git(self.repo, "checkout", "-q", "-b", "issue/6")
        self.commit("b.txt", "b\n", "unique")
        git(self.repo, "push", "-q", "origin", "issue/6")
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/issue/7")
        git(self.repo, "fetch", "-q", "origin")
        rows = L.remote_issue_branches(self.repo, active_issue=7)
        self.assertEqual(self.by_target(rows, "origin/issue/5")["verdict"], L.SAFE)
        self.assertEqual(self.by_target(rows, "origin/issue/6")["verdict"], L.REVIEW)
        self.assertFalse([r for r in rows if "issue/7" in r["target"]])

    def test_stash_is_review(self):
        (self.repo / "a.txt").write_text("changed\n", encoding="utf-8")
        git(self.repo, "stash", "push", "-q", "-m", "test-1193")
        rows = L.stashes(self.repo)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["kind"], rows[0]["verdict"]), ("stash", L.REVIEW))
        self.assertIn("test-1193", rows[0]["reason"])

    def test_temp_dirs(self):
        plain = self.home / "ax-report.DozwTcVu"
        plain.mkdir()
        (plain / "r.md").write_text("x", encoding="utf-8")
        (self.home / "notes").mkdir()                                        # 이름이 안 맞는다
        tree = self.home / "ax-handoff-1.047Svq0i"
        git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "origin/main")
        rows = L.temp_dirs(self.home)
        self.assertEqual(len(rows), 2, rows)
        self.assertEqual(self.by_target(rows, "DozwTcVu")["verdict"], L.REVIEW)
        self.assertIn("파일 1개", self.by_target(rows, "DozwTcVu")["reason"])
        self.assertEqual(self.by_target(rows, "047Svq0i")["verdict"], L.SAFE)
        (tree / "a.txt").write_text("dirty\n", encoding="utf-8")
        self.assertEqual(self.by_target(L.temp_dirs(self.home), "047Svq0i")["verdict"], L.REVIEW)
        self.assertEqual(L.temp_dirs(self.home, known=[f"worktree {tree} @ x"])[0]["target"], str(plain))

    def test_from_scans_and_promotion(self):
        merged = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "branch", "issue/8")
        scan = RepoScan(machine=L.MASTER, repo=str(self.repo), label="마스터 개발 클론")
        scan.review = [(f"로컬 브랜치 issue/8 @ {merged[:8]}", "일감 브랜치"),
                       (f"로컬 브랜치 issue/9 @ {merged[:8]}", "일감 브랜치")]
        scan.candidates = [("worktree /x @ 1", "취소 work")]
        scan.errors = ["기준 ref 없음"]
        rows, errors = L.from_scans([scan], active_issue=9)
        self.assertEqual(errors, [f"{L.MASTER} {self.repo} (마스터 개발 클론): 기준 ref 없음"])
        self.assertEqual(len(rows), 2, rows)                               # issue/9 = 활성 일감 → 뺌
        self.assertEqual(self.by_target(rows, "worktree /x")["verdict"], L.CANDIDATE)
        L.promote_merged_issue_branches(rows, self.repo)
        self.assertEqual(self.by_target(rows, "issue/8")["verdict"], L.SAFE)

    def test_collect_partial_and_total_failure(self):
        logs = []
        got = L.collect(scans=[], repo=self.repo / "absent", home=self.home, active_issue=0,
                        log=logs.append)
        self.assertEqual(got["items"], [])
        self.assertEqual(len(got["errors"]), 2, got)                       # stash · 원격 — 임시 폴더는 빈 홈
        self.assertTrue(logs and logs[-1].startswith("[leftovers]"))
        dead = L.collect(scans=[], repo=self.repo, home=self.home / "absent-home", active_issue=0,
                         log=logs.append)
        self.assertIn("임시 폴더 열거 실패", " ".join(dead["errors"]))
        boom = L.collect(scans=[], repo=object(), home=self.home, active_issue=0, log=logs.append)
        self.assertEqual(boom, {"error": L.FAILED})

    def test_snapshot_flag(self):
        plain = C.snapshot(issue=lambda: {"active": None})
        self.assertEqual(sorted(plain), ["issue", "master", "note", "ok", "worker"])
        got = C.snapshot(issue=lambda: {"active": None}, leftovers=lambda: {"items": []})
        self.assertEqual(got["leftovers"], {"items": []})
        for key in ("ok", "master", "worker", "issue", "note"):
            self.assertIn(key, got)


if __name__ == "__main__":
    unittest.main()
