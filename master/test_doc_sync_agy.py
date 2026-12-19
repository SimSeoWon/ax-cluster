"""doc_sync agy 레인 — 허용 파일 1개 고정 · 작업 뒤 변경 대조 · 계측 (#1178).

실제 임시 git 저장소(원격 bare + 클론)에서 돈다. agy 호출만 대역(`agy_lane._call_agy`)이다.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master.doc_sync import digest
from master.doc_sync.draft import generate
from master.work import usage as U

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example"}
BEFORE = "# 문서\n옛 줄\n"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env=ENV).stdout


def reply(decision="update", citations=("src.py:1",), **extra):
    return json.dumps({"decision": decision, "reason": "근거", "citations": list(citations), **extra})


class AgyLaneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.origin = base / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.root = base / "repo"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.root)], check=True,
                       capture_output=True)
        git(self.root, "checkout", "-q", "-b", "main")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "guide.md").write_text(BEFORE, encoding="utf-8")
        (self.root / "src.py").write_text("x = 1\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "init")
        git(self.root, "push", "-q", "origin", "main")
        self.log = base / "usage.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, target="docs/guide.md"):
        return {"schema_version": 1, "root": str(self.root), "documents": [
            {"id": "guide", "path": target, "target": target, "before": BEFORE,
             "before_sha256": digest(BEFORE), "role": "guide", "protected": False,
             "instructions": "", "evidence": [{"path": "src.py", "sha256": "x", "text": "x = 1\n"}]}]}

    def run_lane(self, action, plan=None):
        """`action(workdir, allowed)` 가 사본에서 agy 대신 일하고 응답을 돌려준다."""
        seen = {}

        def fake(prompt, *, workdir, allowed, timeout):
            seen.update(prompt=prompt, workdir=Path(workdir), allowed=Path(allowed))
            U.emit_cli("agy", U.Usage(lane="agy", input_tokens=5, output_tokens=2), rc=0,
                       model="gemini-4-neon-medium")
            return action(Path(workdir), Path(allowed)), ""

        with patch("master.doc_sync.agy_lane._call_agy", side_effect=fake):
            artifact = generate(plan or self.plan(), lane="agy", usage_log=self.log)
        return artifact, seen

    def edit_allowed(self, text="# 문서\n새 줄\n", **reply_kw):
        def action(workdir, allowed):
            allowed.write_text(text, encoding="utf-8")
            return reply(**reply_kw)
        return action

    def assert_failed(self, artifact, pattern):
        self.assertEqual(artifact["documents"], [])
        self.assertEqual(len(artifact["failures"]), 1)
        self.assertRegex(artifact["failures"][0]["reason"], pattern)

    def assert_clean(self, seen):
        self.assertFalse(seen["workdir"].exists(), "사본이 남았다")
        self.assertEqual(git(self.root, "worktree", "list").count("\n"), 1)
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_absent_worktree_base_is_not_operational_change_1267(self):
        """`#1267` R764-4·R762-1 — 대상 저장소 안 `.ax-worktrees/` 가 처음엔 없어도 정상 실행은 제안이 된다."""
        (self.root / ".gitignore").write_text("/.ax-worktrees/\n", encoding="utf-8")
        git(self.root, "add", ".gitignore")
        git(self.root, "commit", "-qm", "ignore worktrees")
        git(self.root, "push", "-q", "origin", "main")
        base = self.root / ".ax-worktrees"
        self.assertFalse(base.exists())
        with patch.dict(os.environ, {"AX_WORKTREE_BASE": str(base)}):
            artifact, _seen = self.run_lane(self.edit_allowed())
        self.assertEqual(artifact["failures"], [])
        self.assertEqual(len(artifact["documents"]), 1)

    def test_allowed_file_change_becomes_proposal(self):
        artifact, seen = self.run_lane(self.edit_allowed())
        doc = artifact["documents"][0]
        self.assertEqual((doc["decision"], doc["after"]), ("update", "# 문서\n새 줄\n"))
        self.assertIn("+새 줄", doc["diff"])
        self.assertEqual(seen["allowed"], seen["workdir"] / "docs" / "guide.md")
        self.assertIn('"allowed_file": "docs/guide.md"', seen["prompt"])     # #1262 — 사본 작업 폴더 기준 상대 경로
        self.assertNotIn(str(self.root.resolve()), seen["prompt"])          # 운영 저장소 경로를 알리지 않는다
        self.assertIn("src.py:1 x = 1", seen["prompt"])
        self.assertEqual((self.root / "docs" / "guide.md").read_text(encoding="utf-8"), BEFORE)
        self.assert_clean(seen)
        records = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(len(records), 1)
        self.assertEqual((records[0]["lane"], records[0]["source"], records[0]["rc"]),
                         ("agy", "doc-sync", 0))
        self.assertEqual((records[0]["input_tokens"], records[0]["model"]),
                         (5, "gemini-4-neon-medium"))

    def test_symlinked_allowed_file_fails_1305(self):
        """#1305 R743-4·R745-4 — 허용 파일을 사본 밖을 가리키는 링크로 바꾸면 밖의 본문을 회수하지 않는다."""
        outside = Path(self.tmp.name) / "outside.md"
        outside.write_text("# 밖\n", encoding="utf-8")

        def action(workdir, allowed):
            allowed.unlink()
            allowed.symlink_to(outside)
            return reply()
        artifact, seen = self.run_lane(action)
        self.assert_failed(artifact, "심볼릭 링크")
        self.assert_clean(seen)

    def test_non_utf8_allowed_file_fails_with_usage_1305(self):
        """#1305 R743-4·R745-4 — UTF-8 이 아닌 본문은 사유로 실패하고 사용량 기록은 남는다."""
        def action(workdir, allowed):
            allowed.write_bytes(b"\xff\xfe")
            return reply()
        artifact, seen = self.run_lane(action)
        self.assert_failed(artifact, "UTF-8")
        records = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual([(r["lane"], r["input_tokens"]) for r in records], [("agy", 5)])
        self.assert_clean(seen)

    def test_no_change_is_unchanged(self):
        artifact, seen = self.run_lane(lambda workdir, allowed: reply("unchanged", citations=()))
        doc = artifact["documents"][0]
        self.assertEqual((doc["decision"], doc["after"], doc["diff"]), ("unchanged", BEFORE, ""))
        self.assert_clean(seen)

    def test_outside_file_change_fails(self):
        def action(workdir, allowed):
            allowed.write_text("# 문서\n새 줄\n", encoding="utf-8")
            (workdir / "src.py").write_text("x = 2\n", encoding="utf-8")
            (workdir / "new.txt").write_text("n", encoding="utf-8")
            return reply()
        artifact, seen = self.run_lane(action)
        self.assert_failed(artifact, "허용 밖 경로 변경 new.txt, src.py")
        self.assert_clean(seen)
        record = json.loads(self.log.read_text())
        self.assertEqual((record["rc"], record["input_tokens"]), (1, 5))   # 쓴 사용량은 남는다

    def test_commit_in_copy_fails(self):
        def action(workdir, allowed):
            allowed.write_text("# 문서\n새 줄\n", encoding="utf-8")
            git(workdir, "commit", "-qam", "agy")
            return reply()
        artifact, seen = self.run_lane(action)
        self.assert_failed(artifact, "사본 HEAD 이동")
        self.assert_clean(seen)

    def test_push_fails(self):
        def action(workdir, allowed):
            allowed.write_text("# 문서\n새 줄\n", encoding="utf-8")
            git(workdir, "commit", "-qam", "agy")
            git(workdir, "push", "-q", "origin", "HEAD:refs/heads/agy")
            return reply()
        artifact, seen = self.run_lane(action)
        self.assert_failed(artifact, "원격 origin ref")
        self.assertIn("사본 HEAD 이동", artifact["failures"][0]["reason"])

    def test_branch_or_operational_tree_change_fails(self):
        def action(workdir, allowed):
            git(workdir, "branch", "agy-side")
            (self.root / "stray.txt").write_text("s", encoding="utf-8")
            return reply("unchanged", citations=())
        artifact, _ = self.run_lane(action)
        self.assert_failed(artifact, "운영 저장소 ref 변경")
        self.assertIn("운영 저장소 작업 트리 변경", artifact["failures"][0]["reason"])

    def test_target_outside_repository_refused(self):
        artifact, _ = self.run_lane(self.edit_allowed(), plan=self.plan("../outside.md"))
        self.assert_failed(artifact, "저장소 안 정본만")

    def test_decision_must_match_file(self):
        cases = [(lambda w, a: reply(), "update 인데 허용 파일이 바뀌지 않았다"),
                 (self.edit_allowed(decision="unchanged", citations=()), "unchanged 인데"),
                 (self.edit_allowed(content="x"), "본문\\(content/edits\\)을 싣지 않는다")]
        for action, pattern in cases:
            with self.subTest(pattern=pattern):
                artifact, seen = self.run_lane(action)
                self.assert_failed(artifact, pattern)
                self.assert_clean(seen)

    def test_reply_check_failure_keeps_usage_and_raw_1300(self):
        """#1300 R743-3·R745-3 — 응답 검증 실패도 쓴 사용량(측정값)과 응답 원문을 남긴다."""
        artifact, seen = self.run_lane(self.edit_allowed(content="x"))
        self.assert_failed(artifact, "본문\\(content/edits\\)을 싣지 않는다")
        self.assertIn('"content"', artifact["failures"][0]["raw_response"] or "")
        record = json.loads(self.log.read_text().splitlines()[-1])
        self.assertEqual((record["rc"], record["input_tokens"]), (1, 5))
        self.assert_clean(seen)

    def test_fenced_reply_gets_same_checks(self):
        """#1262 — 펜스로 감싼 응답도 본문 합치기·본문 금지·decision 대조를 똑같이 거친다."""
        def fenced(action):
            def wrapped(workdir, allowed):
                return "```json\n" + action(workdir, allowed) + "\n```"
            return wrapped
        artifact, seen = self.run_lane(fenced(self.edit_allowed()))
        self.assertEqual(artifact["failures"], [])
        doc = artifact["documents"][0]
        self.assertEqual((doc["decision"], doc["after"]), ("update", "# 문서\n새 줄\n"))
        self.assert_clean(seen)
        cases = [(self.edit_allowed(content="# 다른 본문\n"), "본문\\(content/edits\\)을 싣지 않는다"),
                 (self.edit_allowed(decision="unchanged", citations=()), "unchanged 인데")]
        for action, pattern in cases:
            with self.subTest(pattern=pattern):
                artifact, seen = self.run_lane(fenced(action))
                self.assert_failed(artifact, pattern)
                self.assert_clean(seen)

    def test_citation_contract_still_applies(self):
        artifact, _ = self.run_lane(self.edit_allowed(citations=("other.py:1",)))
        self.assert_failed(artifact, "인용")

    def test_agy_failure_recorded_without_fallback(self):
        with patch("master.doc_sync.agy_lane._call_agy", return_value=(None, "agy 인증 만료")), \
                patch("master.doc_sync.draft.L2.call_codex_why") as codex:
            artifact = generate(self.plan(), lane="agy", usage_log=self.log)
        codex.assert_not_called()
        self.assert_failed(artifact, "agy 인증 만료")
        self.assertEqual(json.loads(self.log.read_text())["rc"], 1)


class AgyCommandTests(unittest.TestCase):
    def test_command_keeps_shared_shape_and_replaces_instruction(self):
        from master.doc_sync import agy_lane
        captured = {}

        def execute(exe, build, runner, *, timeout):
            captured["cmd"] = build("gemini-4-neon-medium", "/tmp/log")
            from master import agy_models
            return agy_models.AgyResult(why="stop")

        with tempfile.TemporaryDirectory() as work, \
                patch("master.doc_sync.agy_lane.shutil.which", return_value="/usr/bin/agy"), \
                patch("master.agy_models.execute", side_effect=execute):
            text, why = agy_lane._call_agy("브리프", workdir=work, allowed=Path(work) / "a.md",
                                           timeout=5)
        cmd = captured["cmd"]
        self.assertEqual((text, why), (None, "stop"))
        self.assertEqual(cmd[:4], ["/usr/bin/agy", "--dangerously-skip-permissions",
                                   "--output-format", "json"])
        self.assertIn("--model", cmd)
        self.assertEqual(cmd[-2], "-p")
        self.assertIn("You may edit only this file:", cmd[-1])
        self.assertIn("Do not run git commit or git push", cmd[-1])
        self.assertNotIn("Do not create or modify files", cmd[-1])


if __name__ == "__main__":
    unittest.main()
