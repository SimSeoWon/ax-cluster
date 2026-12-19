"""doc_sync 적용의 쓰기 전 관문과 커밋·푸시 — 실제 git 임시 저장소로 본다 (#1186)."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master.doc_sync import DocSyncError, digest
from master.doc_sync import publish as P
from master.doc_sync.apply import apply_draft
from master.doc_sync.registry import collect


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def no_lock(_root):
    return None


class Repo(unittest.TestCase):
    """bare origin + main 클론. 문서 guide.md·근거 source.py·등록부를 커밋해 둔다."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.origin = base / "origin.git"
        git(base, "init", "--quiet", "--bare", "-b", "main", str(self.origin))
        self.root = base / "work"
        git(base, "clone", "--quiet", str(self.origin), str(self.root))
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid")):
            git(self.root, "config", key, value)
        git(self.root, "checkout", "--quiet", "-b", "main")
        (self.root / "guide.md").write_text("old\n", encoding="utf-8")
        (self.root / "other.md").write_text("keep\n", encoding="utf-8")
        (self.root / "source.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.registry = self.root / "registry.json"
        self.registry.write_text(json.dumps(dict(version=1, documents=[dict(
            id="guide", path="guide.md", role="guide", protected=False, instructions="",
            evidence=["source.py"])])), encoding="utf-8")
        git(self.root, "add", ".")
        git(self.root, "commit", "--quiet", "-m", "init")
        git(self.root, "push", "--quiet", "origin", "main")
        self.base_head = git(self.root, "rev-parse", "HEAD")

    def draft(self, after="new\n"):
        plan = collect(self.root, self.registry)
        doc = plan["documents"][0]
        doc.update(decision="update", after=after, after_sha256=digest(after), reason="refresh",
                   citations=["source.py:1"], diff="",
                   verification=dict(reviewer="agy", verdict="APPROVE", findings=[],
                                     after_sha256=digest(after)))
        return plan

    def apply(self, lock_reader=no_lock):
        hook = lambda paths: P.preflight(self.root, paths, lock_reader=lock_reader)
        with contextlib.redirect_stderr(io.StringIO()):
            return apply_draft(self.root, self.registry, self.draft(), confirm=True,
                               approved_ids=["guide"], before_write=hook)


class PreflightTests(Repo):
    def assert_refused(self, pattern, **kwargs):
        with self.assertRaisesRegex(DocSyncError, pattern):
            self.apply(**kwargs)
        self.assertEqual((self.root / "guide.md").read_text(encoding="utf-8"), "old\n")

    def test_passes_on_clean_main(self):
        result = self.apply()
        self.assertEqual(result["written"], ["guide.md"])
        self.assertEqual((self.root / "guide.md").read_text(encoding="utf-8"), "new\n")

    def test_active_issue_lock_refused(self):
        self.assert_refused("일감 #1186 작업 중", lock_reader=lambda _r: {"issue_id": 1186})

    def test_not_main_refused(self):
        git(self.root, "checkout", "--quiet", "-b", "issue/9")
        self.assert_refused("현재 브랜치가 main 이 아니다: issue/9")

    def test_main_ahead_of_origin_refused(self):
        (self.root / "other.md").write_text("ahead\n", encoding="utf-8")
        git(self.root, "commit", "--quiet", "-am", "local only")
        self.assert_refused("가 origin/main")

    def test_dirty_target_refused(self):
        # 대상 문서를 커밋과 다르게 두되 수정안의 before 는 그 본문으로 만든다
        (self.root / "guide.md").write_text("edited\n", encoding="utf-8")
        plan = self.draft()
        hook = lambda paths: P.preflight(self.root, paths, lock_reader=no_lock)
        with self.assertRaisesRegex(DocSyncError, "미커밋 변경"):
            apply_draft(self.root, self.registry, plan, confirm=True, approved_ids=["guide"],
                        before_write=hook)
        self.assertEqual((self.root / "guide.md").read_text(encoding="utf-8"), "edited\n")

    def test_rev_parse_failure_refused_1300(self):
        """#1300 R729-1·R733-1 — rev-parse 가 같은 오류로 둘 다 실패해도 관문을 열지 않는다."""
        def fake(root, *args):
            if args[:1] == ("rev-parse",) and args[1] != "--abbrev-ref":
                return 1, "TimeoutExpired: git timed out"
            return (0, "main") if args[:2] == ("rev-parse", "--abbrev-ref") else (0, "")
        with self.assertRaises(DocSyncError) as e:
            P.preflight(self.root, ["README.md"], lock_reader=no_lock, git=fake)
        self.assertIn("rev-parse", str(e.exception))
        self.assertIn("TimeoutExpired", str(e.exception))

        def one_side(root, *args):
            if args[:2] == ("rev-parse", "origin/main"):
                return 128, "fatal: bad revision"
            return real(root, *args)
        real = P._git
        with self.assertRaises(DocSyncError) as e:
            P.preflight(self.root, ["README.md"], lock_reader=no_lock, git=one_side)
        self.assertIn("origin/main", str(e.exception))
        self.assertIn("fatal: bad revision", str(e.exception))

    def test_preview_does_not_run_preflight(self):
        calls = []
        apply_draft(self.root, self.registry, self.draft(), confirm=False,
                    before_write=calls.append)
        self.assertEqual(calls, [])



class PublishTests(Repo):
    def run_cli(self, *args):
        from unittest.mock import patch
        from master.doc_sync.__main__ import main
        out, err = io.StringIO(), io.StringIO()
        with patch("master.doc_sync.publish._active_lock", return_value=None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["apply", "--root", str(self.root), "--registry", str(self.registry), *args])
        return rc, out.getvalue(), err.getvalue()

    def save(self, after="new\n"):
        path = self.root.parent / "proposal.json"
        path.write_text(json.dumps(self.draft(after)), encoding="utf-8")
        return str(path)

    def test_commits_only_written_paths_and_pushes(self):
        (self.root / "other.md").write_text("unrelated edit\n", encoding="utf-8")
        rc, out, err = self.run_cli("--artifact", self.save(), "--confirm", "--approve", "guide")
        self.assertEqual(rc, 0, err)
        published = json.loads(out)["publish"]
        head = git(self.root, "rev-parse", "HEAD")
        self.assertEqual((published["ok"], published["pushed"], published["commit"],
                          published["branch"]), (True, True, head, "main"))
        self.assertEqual(git(self.origin, "rev-parse", "main"), head)
        self.assertEqual(git(self.root, "show", "--name-only", "--format=", "HEAD"), "guide.md")
        self.assertIn("근거 대조 agy APPROVE", git(self.root, "log", "-1", "--format=%B"))
        self.assertIn("M other.md", git(self.root, "status", "--porcelain"))
        self.assertIn("push 완료", err)

    def test_push_failure_is_rc1_with_local_hash(self):
        real = P._git

        def fail_push(root, *args, **kwargs):
            if args[0] == "push":
                return 1, "rejected: remote hook"
            return real(root, *args, **kwargs)

        from unittest.mock import patch
        with patch("master.doc_sync.publish._git", side_effect=fail_push):
            rc, out, err = self.run_cli("--artifact", self.save(), "--confirm", "--approve", "guide")
        self.assertEqual(rc, 1)
        published = json.loads(out)["publish"]
        head = git(self.root, "rev-parse", "HEAD")
        self.assertEqual((published["ok"], published["pushed"], published["commit"]),
                         (False, False, head))
        self.assertIn(f"로컬 커밋 {head[:10]} 미푸시", published["error"])
        self.assertEqual(git(self.origin, "rev-parse", "main"), self.base_head)

    def test_nothing_written_means_no_commit(self):
        rc, out, _ = self.run_cli("--artifact", self.save("old\n"), "--confirm", "--approve", "guide")
        self.assertEqual(rc, 0)
        self.assertNotIn("publish", json.loads(out))
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.base_head)

    def test_preview_does_not_commit(self):
        rc, out, _ = self.run_cli("--artifact", self.save())
        self.assertEqual(rc, 0)
        self.assertNotIn("publish", json.loads(out))
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.base_head)


if __name__ == "__main__":
    unittest.main()
