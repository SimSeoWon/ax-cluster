"""문서 수정안의 근거 검증·원문 보존·CLI 계측 계약."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master.doc_sync import DocSyncError, digest
from master.doc_sync.draft import generate


def plan():
    before = "old\r\n"
    return {"schema_version": 1, "root": "/example", "documents": [
        {"id": "readme", "path": "README.md", "target": "README.md",
         "before": before, "before_sha256": digest(before), "role": "overview",
         "protected": True, "instructions": "지침 보존",
         "evidence": [{"path": "src.py", "sha256": "example", "text": "a\nb\n"}]}]}


def response(**changes):
    return json.dumps({"decision": "update", "content": "new\n", "reason": "변경 근거",
                       "citations": ["src.py:2"], **changes})


def rejected(case, artifact, pattern=None):
    """문서 단위 실패는 raise 가 아니라 failures 로 남는다 (#1042) — 성공 문서 0 · 실패 1."""
    case.assertEqual(artifact["documents"], [])
    case.assertEqual(len(artifact["failures"]), 1)
    failure = artifact["failures"][0]
    case.assertEqual(failure["id"], "readme")
    case.assertIn("문서 수정안 실패 (readme)", failure["reason"])
    if pattern:
        case.assertRegex(failure["reason"], pattern)
    return failure


class DraftTests(unittest.TestCase):
    def test_edits_assemble_full_content_in_order(self):
        data = {"decision": "update", "reason": "근거", "citations": ["src.py:1"],
                "edits": [{"before": "old", "after": "new"},
                          {"before": "new", "after": "final"}]}
        artifact = generate(plan(), generator=lambda *args: json.dumps(data))
        self.assertEqual(artifact["documents"][0]["after"], "final\r\n")

    def test_reject_ambiguous_or_mixed_edits(self):
        invalid = [[{"before": "", "after": "a"}],
                   [{"before": "missing", "after": "a"}],
                   [{"before": "old", "after": "old"}, {"before": "old", "after": "x"}]]
        for edits in invalid:
            value = {"decision": "update", "reason": "근거", "citations": ["src.py:1"],
                     "edits": edits}
            with self.subTest(edits=edits):
                rejected(self, generate(plan(), generator=lambda *args: json.dumps(value)))
        rejected(self, generate(plan(), generator=lambda *args: response(edits=[])))
        data = plan()
        data["documents"][0]["before"] = "old old"
        value = {"decision": "update", "reason": "근거", "citations": ["src.py:1"],
                 "edits": [{"before": "old", "after": "new"}]}
        rejected(self, generate(data, generator=lambda *args: json.dumps(value)), "정확히 한 번")

    def test_update_prompt_and_no_input_mutation(self):
        original = plan()
        saved = copy.deepcopy(original)
        seen = []

        def generator(prompt, lane, timeout):
            seen.append((prompt, lane, timeout))
            return response()

        result = generate(original, generator=generator)
        self.assertEqual(original, saved)
        self.assertEqual(result["documents"][0]["after"], "new\n")
        self.assertIn("-old", result["documents"][0]["diff"])
        self.assertIn("src.py:2 b", seen[0][0])
        self.assertIn("AX-ENTRY-MARK", seen[0][0])
        self.assertEqual(seen[0][1:], ("codex", 180))

    def test_unchanged_preserves_original_bytes(self):
        result = generate(plan(), generator=lambda *args: response(
            decision="unchanged", content="ignored", citations=[]))
        self.assertEqual(result["documents"][0]["after"], "old\r\n")
        self.assertEqual(result["documents"][0]["diff"], "")

    def test_reject_invalid_responses(self):
        values = ["not json", "[]", response(decision="write"), response(content=" "),
                  response(reason=""), response(citations=[]), response(citations=["src.py:3"]),
                  response(citations=["other.py:1"]), response(citations="src.py:1"),
                  response(content="\ud800")]
        for value in values:
            with self.subTest(value=value):
                failure = rejected(self, generate(plan(), generator=lambda *args: value))
                self.assertEqual(failure["raw_response"], value)

    def test_multiple_documents_and_failure_isolated(self):
        data = plan()
        data["documents"].append(copy.deepcopy(data["documents"][0]))
        generator = unittest.mock.Mock(side_effect=[response(), response(decision="unchanged")])
        artifact = generate(data, generator=generator)
        self.assertEqual((len(artifact["documents"]), artifact["failures"]), (2, []))
        generator = unittest.mock.Mock(side_effect=RuntimeError("fail"))
        artifact = generate(data, generator=generator)
        # 🔴 #1042 — 실패가 배치를 끝내지 않는다: 두 문서 모두 시도하고 둘 다 failures 에 남는다
        self.assertEqual(generator.call_count, 2)
        self.assertEqual(artifact["documents"], [])
        self.assertEqual([f["raw_response"] for f in artifact["failures"]], [None, None])
        self.assertTrue(all("fail" in f["reason"] for f in artifact["failures"]))

    def test_middle_failure_keeps_neighbours(self):
        """#1042 재현: a·b·c 중 b 만 실패하면 a·c 수정안이 남고 b 는 사유·원문과 failures 에."""
        data = plan()
        for ident in ("a", "b", "c"):
            doc = copy.deepcopy(plan()["documents"][0])
            doc.update(id=ident, path=f"{ident}.md", target=f"{ident}.md")
            data["documents"].append(doc)
        data["documents"] = data["documents"][1:]
        answers = iter([response(), "not json", response(decision="unchanged")])
        calls = []
        artifact = generate(data, generator=lambda *args: calls.append(1) or next(answers))
        self.assertEqual(len(calls), 3)
        self.assertEqual([d["id"] for d in artifact["documents"]], ["a", "c"])
        self.assertEqual([(f["id"], f["raw_response"]) for f in artifact["failures"]], [("b", "not json")])
        self.assertIn("JSON", artifact["failures"][0]["reason"])

    def test_real_usage_success_and_parse_failure_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            logfile = Path(directory) / "usage.jsonl"
            events = json.dumps({"type": "turn.completed", "usage": {"input_tokens": 7}})
            with patch("master.doc_sync.draft.L2.call_codex_why",
                       return_value=(response(), events, "")) as call:
                generate(plan(), usage_log=logfile)
                self.assertEqual(call.call_count, 1)
                workdir = call.call_args.kwargs["workdir"]
                self.assertIn("ax-doc-sync-llm-", workdir)
                self.assertNotEqual(Path(workdir), Path.cwd())
            with patch("master.doc_sync.draft.L2.call_codex_why",
                       return_value=("bad json", events, "")):
                rejected(self, generate(plan(), usage_log=logfile))
            records = [json.loads(line) for line in logfile.read_text().splitlines()]
            self.assertEqual([item["rc"] for item in records], [0, 1])
            self.assertTrue(all(item["source"] == "doc-sync" for item in records))
            self.assertEqual(records[1]["input_tokens"], 7)

    def test_usage_call_error_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            logfile = Path(directory) / "usage.jsonl"
            with patch("master.doc_sync.draft.L2.call_codex_why",
                       return_value=(None, "", "timeout")):
                rejected(self, generate(plan(), usage_log=logfile), "timeout")
            self.assertEqual(json.loads(logfile.read_text())["rc"], 1)

    def test_metering_failure_still_raises(self):
        """#1042 — 문서 실패는 failures 지만 계측 기록 실패는 그대로 막는다(계측 없는 실제 호출 금지)."""
        with tempfile.TemporaryDirectory() as directory, \
                patch("master.doc_sync.draft.usage.record", return_value={"error": "disk"}):
            with self.assertRaisesRegex(DocSyncError, "계측 기록 실패"):
                generate(plan(), generator=lambda *args: response(),
                         usage_log=Path(directory) / "usage.jsonl")

    def test_no_unmetered_real_call_or_lane_fallback(self):
        with patch("master.doc_sync.draft.L2.call_codex_why") as call:
            with self.assertRaises(DocSyncError):
                generate(plan())
            with self.assertRaises(DocSyncError):
                generate(plan(), lane="unknown", generator=lambda *args: response())
            with self.assertRaisesRegex(DocSyncError, "codex, claude, agy"):
                generate(plan(), lane="gemini", generator=lambda *args: response())
            call.assert_not_called()

    def test_claude_lane_isolated_and_metered_once(self):
        from master.work import usage as U

        def fake(prompt, *, timeout, workdir):
            # 실제 call_claude_why 처럼 공용 진입으로만 사용량을 낸다
            U.emit_cli("claude", U.Usage(lane="claude", input_tokens=11, output_tokens=3,
                                         cache_read=2, cost_usd=0.5), rc=0, model="opus")
            return response(), ""

        with tempfile.TemporaryDirectory() as directory:
            logfile = Path(directory) / "usage.jsonl"
            with patch("master.doc_sync.draft.L2.call_codex_why") as codex, \
                    patch("master.doc_sync.draft.L2.call_claude_why", side_effect=fake) as call:
                artifact = generate(plan(), lane="claude", usage_log=logfile)
            codex.assert_not_called()
            self.assertEqual(call.call_count, 1)
            self.assertIn("ax-doc-sync-llm-", call.call_args.kwargs["workdir"])
            self.assertEqual(artifact["lane"], "claude")
            self.assertEqual(artifact["documents"][0]["decision"], "update")
            records = [json.loads(line) for line in logfile.read_text().splitlines()]
            self.assertEqual(len(records), 1)
            self.assertEqual((records[0]["lane"], records[0]["source"], records[0]["rc"]),
                             ("claude", "doc-sync", 0))
            self.assertEqual((records[0]["input_tokens"], records[0]["output_tokens"],
                              records[0]["cache_read"]), (11, 3, 2))
            self.assertEqual(records[0]["model"], "opus")

    def test_metered_sums_every_attempt_1305(self):
        """#1305 R745-6 — 재시도로 사용량 줄이 여럿이면 앞선 시도도 합산한다(모델은 마지막)."""
        from master.work import usage as U

        def fake(prompt, *, timeout, workdir):
            U.emit_cli("claude", U.Usage(lane="claude", input_tokens=11, output_tokens=3,
                                         cache_read=2, cost_usd=0.5), rc=1, model="first")
            U.emit_cli("claude", U.Usage(lane="claude", input_tokens=7, output_tokens=2,
                                         cache_read=1, cost_usd=0.25), rc=0, model="opus")
            return response(), ""

        with tempfile.TemporaryDirectory() as directory:
            logfile = Path(directory) / "usage.jsonl"
            with patch("master.doc_sync.draft.L2.call_claude_why", side_effect=fake):
                generate(plan(), lane="claude", usage_log=logfile)
            record = json.loads(logfile.read_text().splitlines()[-1])
            self.assertEqual((record["input_tokens"], record["output_tokens"], record["cache_read"]), (18, 5, 3))
            self.assertAlmostEqual(record["cost_usd"], 0.75)
            self.assertEqual(record["model"], "opus")

    def test_single_code_fence_unwrapped_only(self):
        fenced = "```json\n" + response() + "\n```\n"
        artifact = generate(plan(), generator=lambda *args: fenced)
        self.assertEqual(artifact["documents"][0]["after"], "new\n")
        for bad in ("설명\n```json\n" + response() + "\n```",
                    "```python\n" + response() + "\n```"):
            failure = rejected(self, generate(plan(), generator=lambda *args, text=bad: text), "JSON")
            self.assertEqual(failure["raw_response"], bad)

    def test_claude_lane_failure_recorded_without_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            logfile = Path(directory) / "usage.jsonl"
            with patch("master.doc_sync.draft.L2.call_codex_why") as codex, \
                    patch("master.doc_sync.draft.L2.call_claude_why",
                          return_value=(None, "rc=1: limit")):
                rejected(self, generate(plan(), lane="claude", usage_log=logfile), "limit")
            codex.assert_not_called()
            record = json.loads(logfile.read_text())
            self.assertEqual((record["rc"], record["lane"], record["measured"]), (1, "claude", False))


class InventoryDraftTests(unittest.TestCase):
    """inventory 근거·미언급 목록이 프롬프트와 인용 집합에 실린다 (#1016)."""

    def inventory_plan(self):
        data = plan()
        doc = data["documents"][0]
        doc["inventory"] = True
        doc["undocumented"] = ["master/gamma.py"]
        doc["evidence"].append({"path": "inventory:master", "sha256": "x",
                                "text": "# 운영 모듈\nmaster/alpha.py — 알파.\n"})
        return data

    def test_prompt_carries_inventory_lines_and_undocumented_section(self):
        seen = []

        def generator(prompt, lane, timeout):
            seen.append(prompt)
            return response(citations=["inventory:master:2"])

        result = generate(self.inventory_plan(), generator=generator)
        self.assertIn("inventory:master:2 master/alpha.py — 알파.", seen[0])
        self.assertIn("문서에 언급되지 않은 운영 모듈(정보)", seen[0])
        self.assertIn("- master/gamma.py", seen[0])
        doc = result["documents"][0]
        self.assertEqual(doc["citations"], ["inventory:master:2"])
        self.assertEqual(doc["undocumented"], ["master/gamma.py"])

    def test_unchanged_allowed_and_out_of_range_inventory_citation_rejected(self):
        result = generate(self.inventory_plan(), generator=lambda *args: response(
            decision="unchanged", citations=[]))
        self.assertEqual(result["documents"][0]["decision"], "unchanged")
        rejected(self, generate(self.inventory_plan(), generator=lambda *args: response(
            citations=["inventory:master:3"])))

    def test_plain_document_prompt_has_no_section(self):
        seen = []
        generate(plan(), generator=lambda prompt, *args: seen.append(prompt) or response())
        self.assertNotIn("문서에 언급되지 않은 운영 모듈", seen[0])
        data = self.inventory_plan()
        data["documents"][0]["undocumented"] = []
        generate(data, generator=lambda prompt, *args: seen.append(prompt) or response())
        self.assertIn("문서에 언급되지 않은 운영 모듈(정보)", seen[1])
        self.assertIn("(없음)", seen[1])


if __name__ == "__main__":
    unittest.main()
