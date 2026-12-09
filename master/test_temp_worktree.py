"""#1194: 임시 worktree 부모 디렉터리 — 위치·덮어쓰기·격리 /tmp prune 재현. 실 LLM 호출 없음."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from master import temp_worktree as TW


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


def _unshare_ok() -> bool:
    if not shutil.which("unshare"):
        return False
    p = subprocess.run(["unshare", "-rm", "true"], capture_output=True)
    return p.returncode == 0


class BaseDirTest(unittest.TestCase):
    def test_default_is_code_root_not_tmp(self):
        with mock.patch.dict(os.environ, {TW.ENV: ""}):
            with mock.patch.object(TW, "_CODE_ROOT", Path(tempfile.mkdtemp())) as root:
                self.addCleanup(shutil.rmtree, root, True)
                base = TW.base_dir()
                self.assertEqual(base, root / ".ax-worktrees")
                self.assertTrue(base.is_dir())
                made = TW.mkdtemp("ax-x-")
                self.assertEqual(made.parent, base)
                self.assertTrue(made.name.startswith("ax-x-"))
                self.assertTrue(TW.is_temp_worktree(made / "tree"))

    def test_env_override(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {TW.ENV: td}):
                self.assertEqual(TW.base_dir(), Path(td))
                self.assertEqual(TW.mkdtemp("ax-y-").parent, Path(td))

    def test_is_temp_worktree(self):
        self.assertTrue(TW.is_temp_worktree("/home/sim/ax-cluster/.ax-worktrees/ax-pinned-1/tree"))
        self.assertFalse(TW.is_temp_worktree("/home/sim/ax-cluster/.ax-issues/1194"))
        self.assertFalse(TW.is_temp_worktree("/tmp/ax-pinned-1/tree"))


@unittest.skipUnless(_unshare_ok(), "unshare -rm 불가 — 격리 /tmp 재현을 건너뛴다")
class IsolatedTmpPruneTest(unittest.TestCase):
    """C1: 격리 /tmp 네임스페이스의 prune 은 진짜 /tmp 트리 등록을 지우고, 헬퍼 경로 트리는 남긴다."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="ax-1194-test-", dir=TW._CODE_ROOT))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.repo = self.home / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid",
             "commit", "-q", "--allow-empty", "-m", "1")

    def test_prune_in_private_tmp(self):
        sys_tmp = Path(tempfile.mkdtemp(prefix="ax-1194-sys-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, sys_tmp, True)
        with mock.patch.dict(os.environ, {TW.ENV: str(self.home / ".ax-worktrees")}):
            shared = TW.mkdtemp("ax-pinned-") / "tree"
        _git(self.repo, "worktree", "add", "-q", "--detach", str(sys_tmp / "tree"), "HEAD")
        _git(self.repo, "worktree", "add", "-q", "--detach", str(shared), "HEAD")
        p = subprocess.run(["unshare", "-rm", "sh", "-c",
                            f"mount -t tmpfs none /tmp && git -C '{self.repo}' worktree prune -v"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        listed = _git(self.repo, "worktree", "list", "--porcelain")
        self.assertNotIn(str(sys_tmp / "tree"), listed, "대조군: /tmp 트리 등록은 지워져야 재현이다")
        self.assertIn(str(shared), listed, "헬퍼 경로 트리의 등록은 남아야 한다")
        ok = subprocess.run(["git", "-C", str(shared), "rev-parse", "HEAD"], capture_output=True)
        self.assertEqual(ok.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
