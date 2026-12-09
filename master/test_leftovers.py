"""세션 시작 잔재 열거 (`#1193`) — `master/work/leftovers.py`.

임시 git 저장소(+ bare origin)와 임시 홈만 쓴다 — 운영 저장소·홈은 읽지 않는다.

    ① origin issue/* — main 에 닿으면 SAFE · 고유 커밋이면 REVIEW · 활성 일감은 뺀다
    ② stash — 늘 REVIEW, 메시지를 사유로
    ③ 홈 mktemp형 폴더 — git 밖 폴더 REVIEW · 병합·깨끗한 임시 worktree SAFE · 이름 안 맞으면 무시
    ④ 기계 단위 열거(RepoScan) 매핑 — 활성 일감 행 제외 · 병합된 로컬 issue/* 는 SAFE 로 승격
    ⑤ 전체 실패 → 고정 문구 error · 부분 실패 → errors 에 남기고 나머지는 연다
    ⑥ snapshot(leftovers=True) 만 leftovers 를 싣고 기본 호출은 기존 키 그대로
    ⑦ #1193 C4 — 마스터 /tmp 아래 「죽은 등록」(PrivateTmp 로 안 보임)은 CANDIDATE 가 아니라 REVIEW
       · 진짜 /tmp 의 worktree 를 가려 git 이 실제로 prunable 을 붙이는지까지 본다
    ⑧ #1193 C4 — 보류 일감의 로컬 issue/N 은 main 에 닿아도 승격하지 않는다 · 보류 목록 조회 실패면 승격 0
    ⑨ #1193 C4 — proposal: SAFE → CANDIDATE → REVIEW 순서 제안(번호·이유·대상)
    ⑩ #1196 — recheck: 스냅샷 뒤 사라진 worktree → 「이미 없음」 · 남은 것 → 「있음」+현재 판정(sha 가 바뀌어도 경로로 대조)
       · 그 기계 열거가 실패했으면 「확인 불가」 · 전체 실패는 error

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

    def test_unseen_temp_worktree_is_review(self):
        from master.work import cleanup
        base = Path(tempfile.mkdtemp(prefix="ax-pinned-", dir="/tmp"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(base), str(base) + ".hidden"]))
        tree = base / "tree"
        git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "origin/main")
        base.rename(str(base) + ".hidden")                                  # 서비스의 격리 /tmp 처럼 안 보이게
        try:
            porcelain = git(self.repo, "worktree", "list", "--porcelain")
            self.assertIn("prunable gitdir file points to non-existent location", porcelain)
            row = [w for w in cleanup.parse_worktrees(porcelain) if w["path"] == str(tree)][0]
            why = f"죽은 등록({row['prunable']}) · HEAD 가 origin/main 에 도달"
        finally:
            Path(str(base) + ".hidden").rename(base)
        scan = RepoScan(machine=L.MASTER, repo=str(self.repo), label="트윈 미러")
        scan.candidates = [(f"worktree {tree} @ 1234abcd", why),
                           ("worktree /home/x/gone @ 1", "죽은 등록(gitdir file points to non-existent location)")]
        rows, _ = L.from_scans([scan])
        hit = self.by_target(rows, str(tree))
        self.assertEqual(hit["verdict"], L.REVIEW)
        self.assertIn("경로 확인 불가", hit["reason"])
        self.assertEqual(self.by_target(rows, "/home/x/gone")["verdict"], L.CANDIDATE)   # /tmp 밖은 그대로
        worker = RepoScan(machine="워커(.43)", repo="/r", label="")
        worker.candidates = [(f"worktree {tree} @ 1", why)]
        self.assertEqual(L.from_scans([worker])[0][0]["verdict"], L.CANDIDATE)          # SSH 열거는 실제 파일시스템

    def test_live_temp_worktree_is_review_1194(self):
        scan = RepoScan(machine=L.MASTER, repo=str(self.repo), label="")
        tmp_tree = "/home/sim/ax-cluster/.ax-worktrees/ax-pinned-abc/tree"
        scan.candidates = [(f"worktree {tmp_tree} @ 1234abcd", "미추적 0 · 수정 0 · HEAD 가 origin/main 에 도달"),
                           ("worktree /home/sim/ax-cluster/.ax-issues/7 @ 1", "미추적 0 · 수정 0")]
        rows, _ = L.from_scans([scan])
        hit = self.by_target(rows, tmp_tree)
        self.assertEqual(hit["verdict"], L.REVIEW)
        self.assertIn("자동 제거되는 임시 트리", hit["reason"])
        self.assertEqual(self.by_target(rows, ".ax-issues/7")["verdict"], L.CANDIDATE)
        worker = RepoScan(machine="워커(.43)", repo="/r", label="")
        worker.candidates = [(f"worktree {tmp_tree} @ 1", "미추적 0")]
        self.assertEqual(L.from_scans([worker])[0][0]["verdict"], L.CANDIDATE)

    def test_paused_issue_branch_not_promoted(self):
        merged = git(self.repo, "rev-parse", "HEAD")
        rows = [{"kind": "branch", "machine": L.MASTER, "target": f"로컬 브랜치 issue/{n} @ {merged[:8]}",
                 "reason": "일감 브랜치", "verdict": L.REVIEW} for n in (11, 12)]
        L.promote_merged_issue_branches(rows, self.repo, paused={12})
        self.assertEqual(self.by_target(rows, "issue/11")["verdict"], L.SAFE)
        held = self.by_target(rows, "issue/12")
        self.assertEqual(held["verdict"], L.REVIEW)
        self.assertIn("보류 중", held["reason"])
        scan = RepoScan(machine=L.MASTER, repo=str(self.repo), label="")
        scan.review = [(f"로컬 브랜치 issue/13 @ {merged[:8]}", "일감 브랜치")]
        got = L.collect(scans=[scan], repo=self.repo, home=self.home, active_issue=0, paused=set(),
                        log=lambda m: None)
        self.assertEqual(self.by_target(got["items"], "issue/13")["verdict"], L.SAFE)
        L._paused_issues, saved = (lambda: None), L._paused_issues
        try:
            got = L.collect(scans=[scan], repo=self.repo, home=self.home, active_issue=0, log=lambda m: None)
        finally:
            L._paused_issues = saved
        self.assertEqual(self.by_target(got["items"], "issue/13")["verdict"], L.REVIEW)
        self.assertIn("보류 목록 조회 실패", " ".join(got["errors"]))

    def test_proposal_order(self):
        items = [{"target": "r1", "verdict": L.REVIEW}, {"target": "s1", "verdict": L.SAFE},
                 {"target": "c1", "verdict": L.CANDIDATE}, {"target": "s2", "verdict": L.SAFE}]
        got = L.proposal(items)
        self.assertEqual([p["step"] for p in got], [1, 2, 3])
        self.assertEqual(got[0]["targets"], ["s1", "s2"])
        self.assertTrue(got[0]["do"].startswith(L.SAFE) and got[0]["why"])
        self.assertEqual([p["targets"] for p in got[1:]], [["c1"], ["r1"]])
        self.assertEqual(L.proposal([]), [])
        full = L.collect(scans=[], repo=self.repo, home=self.home, active_issue=0, paused=set(),
                         log=lambda m: None)
        self.assertIn("proposal", full)

    def test_collect_partial_and_total_failure(self):
        logs = []
        got = L.collect(scans=[], repo=self.repo / "absent", home=self.home, active_issue=0, paused=set(),
                        log=logs.append)                           # #1195 T0 — 운영 잠금 장부를 읽지 않는다
        self.assertEqual(got["items"], [])
        self.assertEqual(len(got["errors"]), 2, got)                       # stash · 원격 — 임시 폴더는 빈 홈
        self.assertTrue(logs and logs[-1].startswith("[leftovers]"))
        dead = L.collect(scans=[], repo=self.repo, home=self.home / "absent-home", active_issue=0,
                         log=logs.append)
        self.assertIn("임시 폴더 열거 실패", " ".join(dead["errors"]))
        boom = L.collect(scans=[], repo=object(), home=self.home, active_issue=0, log=logs.append)
        self.assertEqual(boom, {"error": L.FAILED})

    def test_recheck_1196(self):
        """23:52 재현 — 고정 트리가 스냅샷에 「지울 것 후보」로 잡힌 뒤 지워졌다."""
        gone = self.repo.parent / "ax-pinned-demo" / "tree"
        stay = self.repo.parent / "ax-pinned-stay" / "tree"
        for t in (gone, stay):
            git(self.repo, "worktree", "add", "-q", "--detach", str(t), "HEAD")

        def run(path, args):
            p = subprocess.run(["git", "-C", path, *args.split()], capture_output=True, text=True)
            return p.returncode, p.stdout + p.stderr

        scan = lambda: L.from_scans([__import__("master.work.cleanup", fromlist=["scan_repo"])  # noqa: E731
                                     .scan_repo(run, str(self.repo), machine=L.MASTER)])[0]
        snap = scan()
        targets = [r["target"] for r in snap]
        self.assertEqual(len(targets), 2, snap)
        git(self.repo, "worktree", "remove", "--force", str(gone))
        sha = self.commit("b.txt", "b\n", "move")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        git(self.repo, "fetch", "-q", "origin")
        git(stay, "checkout", "-q", "--detach", sha)
        cur = {"items": scan(), "errors": []}
        got = {r["target"]: r for r in L.recheck(targets, current=cur)["items"]}
        g = got[[t for t in targets if str(gone) in t][0]]
        s = got[[t for t in targets if str(stay) in t][0]]
        self.assertEqual(g["now"], L.GONE)
        self.assertEqual((s["now"], s["verdict"]), (L.PRESENT, L.CANDIDATE))
        self.assertIn(sha[:8], s["current"])
        blind = L.recheck([{"target": targets[0], "machine": L.MASTER}],
                          current={"items": [], "errors": [f"{L.MASTER} x: worktree 목록 실패"]})
        self.assertEqual(blind["items"][0]["now"], L.UNKNOWN)
        other = L.recheck([{"target": targets[0], "machine": L.MASTER}],
                          current={"items": [], "errors": ["BC-250(.43) y: 실패"]})
        self.assertEqual(other["items"][0]["now"], L.GONE)
        self.assertEqual(L.recheck(targets, current={"error": L.FAILED}), {"error": L.FAILED})

    def test_snapshot_flag(self):
        plain = C.snapshot(issue=lambda: {"active": None})
        self.assertEqual(sorted(plain), ["issue", "master", "note", "ok", "worker"])
        got = C.snapshot(issue=lambda: {"active": None}, leftovers=lambda: {"items": []})
        self.assertEqual(got["leftovers"], {"items": []})
        for key in ("ok", "master", "worker", "issue", "note"):
            self.assertIn(key, got)


if __name__ == "__main__":
    unittest.main()
