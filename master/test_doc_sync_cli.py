"""등록 문서 CLI의 읽기·수정안 저장·명시 적용 연결 검사 (#838)."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master.doc_sync import digest
from master.doc_sync.__main__ import main
from master.doc_sync.registry import collect


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "README.md").write_text("old\n", encoding="utf-8")
        (self.root / "source.py").write_text("VALUE = 2\n", encoding="utf-8")
        self.registry = self.root / "registry.json"
        self.registry.write_text(json.dumps({"version": 1, "documents": [
            {"id": "readme", "path": "README.md", "role": "overview", "protected": False,
             "instructions": "근거만 사용", "evidence": ["source.py"]}]}), encoding="utf-8")
        self.args = ["--root", str(self.root), "--registry", str(self.registry)]
        # 대조 패스는 test_doc_sync_verify 가 본다 — 여기서는 승인 대역으로 통과시킨다 (#1186)
        verify = patch("master.doc_sync.verify.check", side_effect=self.approve_all)
        self.verify = verify.start()
        self.addCleanup(verify.stop)
        # 쓰기 전 관문·커밋·푸시는 test_doc_sync_publish 가 실제 git 으로 본다 (#1186)
        preflight = patch("master.doc_sync.publish.preflight")
        self.preflight = preflight.start()
        self.addCleanup(preflight.stop)
        publish = patch("master.doc_sync.publish.publish", return_value={
            "ok": True, "commit": "c0ffee", "branch": "main", "pushed": True, "push": "", "error": ""})
        self.publish = publish.start()
        self.addCleanup(publish.stop)

    @staticmethod
    def approve_all(artifact, **kwargs):
        for doc in artifact["documents"]:
            if doc.get("decision") == "update":
                doc["verification"] = {"reviewer": "agy", "verdict": "APPROVE", "findings": [],
                                       "after_sha256": doc["after_sha256"]}
        return artifact

    def run_cli(self, command, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = main([command, *self.args, *args])
        return rc, stdout.getvalue(), stderr.getvalue()

    def artifact(self):
        plan = collect(self.root, self.registry)
        doc = plan["documents"][0]
        doc.update(decision="update", after="new\n", after_sha256=digest("new\n"),
                   reason="현재 소스 반영", citations=["source.py:1"], diff="old -> new")
        doc["verification"] = {"reviewer": "agy", "verdict": "APPROVE", "findings": [],
                               "after_sha256": doc["after_sha256"]}
        return plan

    def test_plan_is_read_only_and_summarizes_registered_targets(self):
        before = sorted(p.name for p in self.root.iterdir())
        rc, output, error = self.run_cli("plan")
        self.assertEqual((rc, error), (0, ""))
        data = json.loads(output)
        self.assertEqual(data["documents"][0]["id"], "readme")
        self.assertNotIn("before", data["documents"][0])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

    def test_range_options_and_selection_survive_plan_and_draft(self):
        artifact = self.artifact()
        artifact['selection'] = {'included': [{'id': 'readme', 'reason': 'registry-changed'}],
                                 'excluded': [], 'content_source': 'current-working-tree'}
        with patch('master.doc_sync.__main__.collect', return_value=artifact) as collect_mock:
            rc, output, error = self.run_cli('plan', '--since', 'start', '--until', 'end',
                                             '--id', 'readme')
        self.assertEqual((rc, error), (0, ''))
        self.assertEqual(json.loads(output)['selection'], artifact['selection'])
        self.assertEqual(collect_mock.call_args.kwargs,
                         dict(ids=['readme'], since='start', until='end'))
        destination = self.root / 'selected.json'
        from master.doc_sync.draft import generate as actual_generate
        def generate(plan, **kwargs):
            return actual_generate(plan, generator=lambda *args: json.dumps({
                'decision': 'unchanged', 'reason': '현재 내용이 근거와 일치', 'citations': []}))
        with patch('master.doc_sync.__main__.collect', return_value=artifact), \
                patch('master.context_search.paths.resolve_mounted_only',
                      return_value=SimpleNamespace(usage_log=self.root / 'usage.jsonl')), \
                patch('master.doc_sync.draft.generate', side_effect=generate):
            rc, output, _ = self.run_cli('draft', '--since', 'start', '--project', 'T',
                                          '--out', str(destination))
        self.assertEqual(rc, 0)
        saved = json.loads(destination.read_text())
        self.assertEqual(saved['selection'], artifact['selection'])
        self.assertEqual(json.loads(output)['selection'], artifact['selection'])
        self.assertEqual(saved['documents'][0]['decision'], 'unchanged')

    def test_until_requires_since_before_model_call(self):
        with patch('master.doc_sync.draft.generate') as generate:
            rc, _, error = self.run_cli('draft', '--until', 'HEAD', '--project', 'T',
                                          '--out', str(self.root / 'never.json'))
        self.assertEqual(rc, 1)
        self.assertIn('since', error)
        generate.assert_not_called()

    def test_draft_saves_artifact_but_does_not_apply(self):
        output_path = self.root / "proposal.json"
        with patch("master.context_search.paths.resolve_mounted_only", return_value=SimpleNamespace(
                usage_log=self.root / "usage.jsonl")), \
                patch("master.doc_sync.draft.generate", return_value=self.artifact()) as generate:
            rc, output, error = self.run_cli("draft", "--project", "T", "--out", str(output_path))
        self.assertEqual((rc, error), (0, ""))
        self.assertTrue(json.loads(output)["ok"])
        self.assertEqual(generate.call_args.kwargs["lane"], "codex")
        self.assertEqual(json.loads(output_path.read_text())["documents"][0]["after"], "new\n")
        self.assertEqual((self.root / "README.md").read_text(), "old\n")

    def test_draft_verification_rejection_is_a_failure_1186(self):
        output_path = self.root / "draft.json"

        def reject(artifact, **kwargs):
            doc = artifact["documents"].pop()
            artifact["failures"].append({"id": doc["id"], "reason": "대조 차단 (readme, agy): 충돌: x",
                                         "raw_response": "- 충돌: x\nVERDICT: REQUEST_CHANGES"})
            return artifact

        self.verify.side_effect = reject
        artifact = self.artifact()
        artifact["failures"] = []
        with patch("master.context_search.paths.resolve_mounted_only", return_value=SimpleNamespace(
                usage_log=self.root / "usage.jsonl")), \
                patch("master.doc_sync.draft.generate", return_value=artifact):
            rc, output, error = self.run_cli("draft", "--project", "T", "--out", str(output_path))
        self.assertEqual(rc, 1)
        self.assertEqual(self.verify.call_args.kwargs["lane"], "codex")
        self.assertEqual(self.verify.call_args.kwargs["timeout"], 300)
        result = json.loads(output)
        self.assertEqual(result["documents"], [])
        self.assertIn("대조 차단 (readme, agy)", result["failures"][0]["reason"])
        self.assertTrue(Path(f"{output_path}.readme.raw.txt").exists())

    def test_draft_passes_claude_lane(self):
        output_path = self.root / "proposal-claude.json"
        with patch("master.context_search.paths.resolve_mounted_only", return_value=SimpleNamespace(
                usage_log=self.root / "usage.jsonl")), \
                patch("master.doc_sync.draft.generate", return_value=self.artifact()) as generate:
            rc, _, error = self.run_cli("draft", "--project", "T", "--lane", "claude",
                                        "--out", str(output_path))
        self.assertEqual((rc, error), (0, ""))
        self.assertEqual(generate.call_args.kwargs["lane"], "claude")

    def test_draft_passes_agy_lane_1178(self):
        output_path = self.root / "proposal-agy.json"
        with patch("master.context_search.paths.resolve_mounted_only", return_value=SimpleNamespace(
                usage_log=self.root / "usage.jsonl")), \
                patch("master.doc_sync.draft.generate", return_value=self.artifact()) as generate:
            rc, _, error = self.run_cli("draft", "--project", "T", "--lane", "agy",
                                        "--out", str(output_path))
        self.assertEqual((rc, error), (0, ""))
        self.assertEqual(generate.call_args.kwargs["lane"], "agy")
        self.assertEqual(self.verify.call_args.kwargs["lane"], "agy")

    def test_draft_parse_failure_saves_raw_response(self):
        from master.doc_sync import DocSyncError
        output_path = self.root / "proposal-bad.json"
        failure = DocSyncError("LLM 응답은 JSON 객체여야 한다")
        failure.raw_response = "not json"
        with patch("master.context_search.paths.resolve_mounted_only", return_value=SimpleNamespace(
                usage_log=self.root / "usage.jsonl")), \
                patch("master.doc_sync.draft.generate", side_effect=failure):
            rc, _, error = self.run_cli("draft", "--project", "T", "--out", str(output_path))
        self.assertEqual(rc, 1)
        self.assertFalse(output_path.exists())
        raw = Path(f"{output_path}.raw.txt")
        self.assertEqual(raw.read_text(), "not json")
        self.assertIn("응답 원문 저장", error)

    def test_draft_middle_failure_keeps_successes(self):
        """#1042 — 셋 중 가운데가 실패해도 성공 2 · 실패 1(사유)이 결과 파일에 남고 rc 1,
        실패 문서 원문은 <out>.<id>.raw.txt, apply --approve <실패 id> 는 거절."""
        readme_before = (self.root / "README.md").read_text(encoding="utf-8")
        for name in ("guide", "notes"):
            (self.root / f"{name}.md").write_text("old\n", encoding="utf-8")
        self.registry.write_text(json.dumps({"version": 1, "documents": [
            {"id": doc_id, "path": path, "role": "r", "protected": False,
             "instructions": "근거만 사용", "evidence": ["source.py"]}
            for doc_id, path in (("readme", "README.md"), ("guide", "guide.md"), ("notes", "notes.md"))]}),
            encoding="utf-8")
        from master.doc_sync.draft import generate as actual_generate
        answers = iter([json.dumps({"decision": "update", "content": "new\n", "reason": "근거",
                                    "citations": ["source.py:1"]}),
                        "not json",
                        json.dumps({"decision": "unchanged", "reason": "일치", "citations": []})])

        def generate(plan, **kwargs):
            return actual_generate(plan, generator=lambda *args: next(answers))

        output_path = self.root / "partial.json"
        with patch("master.context_search.paths.resolve_mounted_only", return_value=SimpleNamespace(
                usage_log=self.root / "usage.jsonl")), \
                patch("master.doc_sync.draft.generate", side_effect=generate):
            rc, output, error = self.run_cli("draft", "--project", "T", "--out", str(output_path))
        self.assertEqual(rc, 1)
        result = json.loads(output)
        self.assertFalse(result["ok"])
        self.assertEqual([d["id"] for d in result["documents"]], ["readme", "notes"])
        self.assertEqual([f["id"] for f in result["failures"]], ["guide"])
        saved = json.loads(output_path.read_text())
        self.assertEqual([d["id"] for d in saved["documents"]], ["readme", "notes"])
        self.assertEqual(len(saved["failures"]), 1)
        self.assertIn("JSON", saved["failures"][0]["reason"])
        self.assertEqual(Path(f"{output_path}.guide.raw.txt").read_text(), "not json")
        self.assertIn("실패 문서 1건 · 성공 2건", error)
        # 실패 문서는 documents 에 없으므로 승인할 수 없다 — 쓰기 0
        rc, _, error = self.run_cli("apply", "--artifact", str(output_path), "--confirm",
                                    "--approve", "guide")
        self.assertEqual(rc, 1)
        self.assertIn("승인 ID가 수정안에 없음", error)
        self.assertEqual((self.root / "guide.md").read_text(), "old\n")
        self.assertEqual((self.root / "README.md").read_text(), readme_before)
        # 성공분은 그대로 적용된다
        rc, output, _ = self.run_cli("apply", "--artifact", str(output_path), "--confirm",
                                     "--approve", "readme")
        self.assertEqual((rc, json.loads(output)["changed"]), (0, ["readme"]))
        self.assertEqual((self.root / "README.md").read_text(), "new\n")

    def test_apply_requires_explicit_ids_and_is_repeatable(self):
        output_path = self.root / "proposal.json"
        output_path.write_text(json.dumps(self.artifact()), encoding="utf-8")
        rc, output, _ = self.run_cli("apply", "--artifact", str(output_path))
        self.assertEqual(rc, 0)
        self.assertFalse(json.loads(output)["confirm"])
        self.assertEqual((self.root / "README.md").read_text(), "old\n")
        rc, output, _ = self.run_cli("apply", "--artifact", str(output_path), "--confirm", "--approve", "readme")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(output)["changed"], ["readme"])
        rc, output, _ = self.run_cli("apply", "--artifact", str(output_path), "--confirm", "--approve", "readme")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(output)["unchanged"], ["readme"])

    def test_apply_confirm_preflight_refusal_writes_nothing_1186(self):
        output_path = self.root / "proposal.json"
        output_path.write_text(json.dumps(self.artifact()), encoding="utf-8")
        self.run_cli("apply", "--artifact", str(output_path))
        self.preflight.assert_not_called()
        from master.doc_sync import DocSyncError
        self.preflight.side_effect = DocSyncError("일감 #1 작업 중")
        rc, _, error = self.run_cli("apply", "--artifact", str(output_path), "--confirm",
                                    "--approve", "readme")
        self.assertEqual(rc, 1)
        self.assertIn("일감 #1 작업 중", error)
        self.assertEqual(self.preflight.call_args.args[1], ["README.md"])
        self.assertEqual((self.root / "README.md").read_text(), "old\n")

    def test_apply_confirm_publish_failure_is_rc1_1186(self):
        output_path = self.root / "proposal.json"
        output_path.write_text(json.dumps(self.artifact()), encoding="utf-8")
        self.publish.return_value = {"ok": False, "commit": "c0ffee", "branch": "main",
                                     "pushed": False, "push": "", "error": "push 실패"}
        rc, output, _ = self.run_cli("apply", "--artifact", str(output_path), "--confirm",
                                     "--approve", "readme")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(output)["publish"]["pushed"], False)
        self.assertEqual(self.publish.call_args.args[1], ["README.md"])
        self.assertIn("readme: README.md", self.publish.call_args.args[2])

    def test_existing_output_is_refused_before_model_call(self):
        output_path = self.root / "README.md"
        with patch("master.context_search.paths.resolve_mounted_only", return_value=SimpleNamespace(
                usage_log=self.root / "usage.jsonl")), patch("master.doc_sync.draft.generate") as generate:
            rc, _, error = self.run_cli("draft", "--project", "T", "--out", str(output_path))
        self.assertEqual(rc, 1)
        self.assertIn("출력", error)
        generate.assert_not_called()

    def test_invalid_artifact_does_not_write(self):
        plan = copy.deepcopy(self.artifact())
        plan["documents"][0]["after_sha256"] = "bad"
        output_path = self.root / "proposal.json"
        output_path.write_text(json.dumps(plan))
        rc, _, error = self.run_cli("apply", "--artifact", str(output_path), "--confirm", "--approve", "readme")
        self.assertEqual(rc, 1)
        self.assertIn("해시", error)
        self.assertEqual((self.root / "README.md").read_text(), "old\n")


class InventoryCliTests(CliTests):
    """plan 출력의 inventory·undocumented 필드 (#1016)."""

    def setUp(self):
        super().setUp()
        (self.root / "master").mkdir()
        (self.root / "master" / "alpha.py").write_text('"""알파."""\n', encoding="utf-8")
        (self.root / "master" / "beta.py").write_text('"""베타."""\n', encoding="utf-8")
        (self.root / "README.md").write_text("alpha 설명\n", encoding="utf-8")
        (self.root / "plain.md").write_text("plain\n", encoding="utf-8")
        self.registry.write_text(json.dumps({"version": 1, "documents": [
            {"id": "readme", "path": "README.md", "role": "overview", "protected": False,
             "inventory": True, "instructions": "근거만 사용", "evidence": ["source.py"]},
            {"id": "plain", "path": "plain.md", "role": "plain", "protected": False,
             "instructions": "근거만 사용", "evidence": ["source.py"]}]}), encoding="utf-8")

    def test_plan_shows_inventory_fields_only_for_inventory_documents(self):
        rc, output, error = self.run_cli("plan")
        self.assertEqual(rc, 0)
        self.assertIn("[doc-sync] 인벤토리", error)
        readme, plain = json.loads(output)["documents"]
        self.assertEqual((readme["inventory"], readme["undocumented_count"], readme["undocumented"]),
                         (True, 1, ["master/beta.py"]))
        self.assertEqual(sorted(plain), ["id", "path", "protected", "role", "target"])

    # 부모의 단일 문서 전제 검사는 이 등록부에서 다시 돌리지 않는다.
    test_plan_is_read_only_and_summarizes_registered_targets = None
    test_range_options_and_selection_survive_plan_and_draft = None
    test_until_requires_since_before_model_call = None
    test_draft_saves_artifact_but_does_not_apply = None
    test_draft_passes_claude_lane = None
    test_draft_passes_agy_lane_1178 = None
    test_draft_verification_rejection_is_a_failure_1186 = None
    test_draft_parse_failure_saves_raw_response = None
    test_apply_requires_explicit_ids_and_is_repeatable = None
    test_apply_confirm_preflight_refusal_writes_nothing_1186 = None
    test_apply_confirm_publish_failure_is_rc1_1186 = None
    test_existing_output_is_refused_before_model_call = None
    test_invalid_artifact_does_not_write = None


if __name__ == "__main__":
    unittest.main()
