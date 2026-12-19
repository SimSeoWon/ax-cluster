"""세션 원본 수집기 검사 — 임시 디렉토리 + 가짜 원격 목록·스트림. 실 SSH·실 저장소 0.

본다: ① 원본 바이트 그대로 복사·레이아웃 ② cwd → 등록 작업장 프로젝트 귀속(미일치 `_unassigned`,
활성 프로젝트로 떨어뜨리지 않음) ③ `.ax/work/<task>` → task_id·work_id ④ 크기+mtime 증분
⑤ 자란 파일은 통째 재복사 ⑥ 색인 필드 ⑦ 스냅샷(프로젝트 포함) ⑧ 원격 쓰기 경로 없음
⑨ 화면 열기 트리거의 간격·잠금·비차단.
"""
import hashlib
import inspect
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.work import session_usage as su


def _claude_lines(cwd, mid="m1"):
    return [
        {"type": "user", "cwd": cwd, "sessionId": "s1", "message": {"content": "본문은 그대로"}},
        {"type": "assistant", "cwd": cwd, "sessionId": "s1", "timestamp": "2026-10-04T01:00:00Z",
         "message": {"id": mid, "model": "claude-opus-5-5",
                     "usage": {"input_tokens": 3, "output_tokens": 4,
                               "cache_read_input_tokens": 5, "cache_creation_input_tokens": 6}}},
    ]


def _codex_lines(cwd):
    return [
        {"type": "session_meta", "payload": {"id": "c1", "cwd": cwd}},
        {"type": "turn_context", "payload": {"model": "gpt-5-codex"}},
        {"type": "event_msg", "timestamp": "2026-10-04T01:00:00Z",
         "payload": {"type": "token_count", "info": {
             "total_token_usage": {"input_tokens": 10}, "last_token_usage": {
                 "input_tokens": 10, "output_tokens": 2, "cached_input_tokens": 4}}}},
    ]


def _agy_lines(cwd=""):
    """agy `transcript.jsonl` 실측 모양(2026-10-05) — 모델 키·cwd 키가 없다."""
    rows = [
        {"type": "USER_INPUT", "created_at": "2026-10-05T07:48:06Z",
         "content": "<USER_REQUEST>\n질문\n</USER_REQUEST>\n<USER_SETTINGS_CHANGE>\nThe user changed "
                    "setting `Model Selection` from None to Gemini 3.6 Flash (High). No need to comment"},
        {"type": "PLANNER_RESPONSE", "created_at": "2026-10-05T07:48:07Z",
         "input_tokens": 5083, "cache_read_tokens": 16284, "output_tokens": 194,
         "tool_calls": [{"name": "view_file", "args": {"AbsolutePath": '"/home/sim/.gemini/x.md"'}}]},
        {"type": "GENERIC", "created_at": "2026-10-05T07:48:08Z"},
        {"type": "PLANNER_RESPONSE", "created_at": "2026-10-05T07:48:09Z"},          # 사용량 없는 옛 형식
    ]
    if cwd:
        rows.append({"type": "PLANNER_RESPONSE", "created_at": "2026-10-05T07:48:10Z",
                     "input_tokens": 10, "cache_read_tokens": 0, "output_tokens": 2,
                     "tool_calls": [{"name": "run_command", "args": {"Cwd": f'"{cwd}"'}}]})
    return rows


def _blob(rows):
    return ("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)).encode("utf-8")


class FakeRemote:
    """원격 파일 표 — 목록과 tar 스트림을 흉내 낸다. 쓰기 메서드는 없다."""

    def __init__(self):
        self.files = {}          # (tool, origin) -> (bytes, mtime)
        self.fetched = []

    def put(self, tool, origin, data, mtime):
        self.files[(tool, origin)] = (data, mtime)

    def lister(self, host):
        return [(t, o, len(d), m) for (t, o), (d, m) in sorted(self.files.items())]

    def fetcher(self, host, tool, origins):
        self.fetched.append((host, tool, list(origins)))
        for o in origins:
            if (tool, o) in self.files:
                data, mtime = self.files[(tool, o)]
                yield o, io.BytesIO(data), mtime


SHOPS = {
    "192.168.0.33": [("C:\\trunk\\AXCluster", "AXCluster"),
                     ("C:\\Users\\USER\\Documents\\ModularStage", "ModularStage")],
    "192.168.0.43": [("/home/sim/trunk/NS", "NS")],
}


class CollectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = self.root / "raw"
        self.store = self.root / "sessions"
        self.queue = self.root / "queue"
        task = self.queue / ".claude" / "tasks" / "20261004_work_x" / "abcd1234_piece.md"
        task.parent.mkdir(parents=True)
        task.write_text("---\ntask_id: abcd1234\nwork_id: 20261004_work_x\n---\n", encoding="utf-8")
        self.remote = FakeRemote()

    def run_collect(self, host="192.168.0.33"):
        return su.collect(host, raw_root=self.raw, store=self.store, queue_root=self.queue,
                          shops=SHOPS, lister=self.remote.lister, fetcher=self.remote.fetcher)

    def test_copy_attribution_index_and_snapshot(self):
        a = _blob(_claude_lines("c:\\Trunk\\AXCluster\\master"))       # 대소문자·하위 경로
        b = _blob(_codex_lines("C:\\Users\\USER\\Documents\\ModularStage\\.ax\\work\\abcd1234"))
        c = _blob(_codex_lines("D:\\elsewhere"))
        self.remote.put("claude", "projects/C--trunk-AXCluster/s1.jsonl", a, 1000)
        self.remote.put("codex", "sessions/2026/10/04/r-b.jsonl", b, 1001)
        self.remote.put("codex", "sessions/2026/10/04/r-c.jsonl", c, 1002)
        res = self.run_collect()
        self.assertEqual((res["claude"]["copied"], res["codex"]["copied"]), (1, 2))
        self.assertEqual(res["codex"]["bytes"], len(b) + len(c))
        pa = self.raw / "AXCluster/192.168.0.33/claude/projects/C--trunk-AXCluster/s1.jsonl"
        pb = self.raw / "ModularStage/192.168.0.33/codex/sessions/2026/10/04/r-b.jsonl"
        pc = self.raw / "_unassigned/192.168.0.33/codex/sessions/2026/10/04/r-c.jsonl"
        self.assertEqual(pa.read_bytes(), a)                         # 바이트 그대로(마스킹 없음)
        self.assertEqual(pb.read_bytes(), b)
        self.assertEqual(pc.read_bytes(), c)
        index = su.load_index(self.raw)
        eb = index[su._key("192.168.0.33", "codex", "sessions/2026/10/04/r-b.jsonl")]
        self.assertEqual((eb["project"], eb["task_id"], eb["work_id"]),
                         ("ModularStage", "abcd1234", "20261004_work_x"))
        self.assertEqual(eb["sha256"], hashlib.sha256(b).hexdigest())
        self.assertEqual((eb["size"], eb["mtime"]), (len(b), 1001))
        for key in ("host", "tool", "origin", "collected_at", "raw"):
            self.assertIn(key, eb)
        ec = index[su._key("192.168.0.33", "codex", "sessions/2026/10/04/r-c.jsonl")]
        self.assertIsNone(ec["project"])
        self.assertIsNone(ec["work_id"])
        snap = json.loads((self.store / "192.168.0.33/claude/"
                           "projects__C--trunk-AXCluster__s1.json").read_text(encoding="utf-8"))
        self.assertEqual(snap["project"], "AXCluster")
        self.assertEqual(snap["records"][0]["cache_create"], 6)
        self.assertFalse(list(self.raw.rglob("*.part")))
        self.assertFalse((self.raw / ".staging" / "192.168.0.33").exists())

    def test_incremental_skip_and_regrow(self):
        o = "sessions/2026/10/04/r.jsonl"
        self.remote.put("codex", o, _blob(_codex_lines("/nowhere")), 1000)
        self.run_collect("192.168.0.43")
        self.remote.fetched.clear()
        second = self.run_collect("192.168.0.43")
        self.assertEqual((second["codex"]["skipped"], second["codex"]["copied"]), (1, 0))
        self.assertEqual(self.remote.fetched, [])                    # 받을 것이 없으면 전송 0
        grown = _blob(_codex_lines("/nowhere") + _codex_lines("/nowhere"))
        self.remote.put("codex", o, grown, 1005)
        third = self.run_collect("192.168.0.43")
        self.assertEqual(third["codex"]["copied"], 1)
        self.assertEqual(self.remote.fetched, [("192.168.0.43", "codex", [o])])
        self.assertEqual((self.raw / "_unassigned/192.168.0.43/codex" / o).read_bytes(), grown)
        # 원격에서 사라져도(30일 정리) 사본과 색인은 남는다
        self.remote.files.clear()
        self.run_collect("192.168.0.43")
        self.assertTrue((self.raw / "_unassigned/192.168.0.43/codex" / o).is_file())
        self.assertIn(su._key("192.168.0.43", "codex", o), su.load_index(self.raw))

    def test_missing_local_copy_is_refetched_and_listing_errors_reported(self):
        o = "projects/-home-sim-trunk-NS/s.jsonl"
        self.remote.put("claude", o, _blob(_claude_lines("/home/sim/trunk/NS")), 7)
        self.run_collect("192.168.0.43")
        (self.raw / "NS/192.168.0.43/claude" / o).unlink()
        again = self.run_collect("192.168.0.43")
        self.assertEqual(again["claude"]["copied"], 1)

        def boom(host):
            raise RuntimeError("목록 rc=255: down")
        res = su.collect("192.168.0.2", raw_root=self.raw, store=self.store, shops=SHOPS,
                         lister=boom, fetcher=self.remote.fetcher)
        self.assertTrue(res["claude"]["error"] and res["codex"]["error"])

    def test_vanished_and_unsafe_names_counted_as_errors(self):
        self.remote.put("codex", "sessions/a.jsonl", b"{}\n", 1)
        self.remote.put("codex", "sessions/../evil.jsonl", b"{}\n", 1)

        def lossy(host, tool, origins):
            return iter(())                                           # 목록 뒤 사라졌다
        res = su.collect("192.168.0.43", raw_root=self.raw, store=self.store, shops=SHOPS,
                         lister=self.remote.lister, fetcher=lossy)
        self.assertEqual(res["codex"]["errors"], 2)
        self.assertFalse((self.root / "evil.jsonl").exists())

    def test_names_are_batched_under_stdin_budget(self):
        for i in range(100):
            self.remote.put("codex", f"sessions/2026/10/04/{'r' * 90}-{i:03d}.jsonl", b"{}\n", i)
        res = self.run_collect("192.168.0.43")
        self.assertEqual(res["codex"]["copied"], 100)
        self.assertGreaterEqual(len(self.remote.fetched), 2)
        for _, _, names in self.remote.fetched:
            self.assertLessEqual(sum(len(n.encode()) + 1 for n in names), su.STDIN_BUDGET)
        self.assertEqual(list(su.batches(["aaaa", "bbbb", "cc"], budget=10)),
                         [["aaaa", "bbbb"], ["cc"]])

    def test_attribute_rules(self):
        self.assertEqual(su.attribute("/home/sim/trunk/NS/.ax/work/ff00ee11/x", "192.168.0.43",
                                      SHOPS), ("NS", "ff00ee11"))
        self.assertEqual(su.attribute("/home/sim/trunk/NSX", "192.168.0.43", SHOPS), (None, None))
        self.assertEqual(su.attribute("/home/sim/trunk/ns", "192.168.0.43", SHOPS), (None, None))
        self.assertEqual(su.attribute("/home/sim/ax-cluster", "local", SHOPS), (None, None))
        self.assertEqual(su.attribute("", "192.168.0.33", SHOPS), (None, None))

    def test_issue_of_rules_1020(self):
        # #1020: 등록 체크아웃 안의 .ax-issues/<N> 만 번호를 낸다 — 추정 없음
        self.assertEqual(su.issue_of("/home/sim/trunk/NS/.ax-issues/982", "192.168.0.43", SHOPS), 982)
        self.assertEqual(su.issue_of("/home/sim/trunk/NS/.ax-issues/982/master/x", "192.168.0.43",
                                     SHOPS), 982)
        self.assertEqual(su.issue_of("C:\\Trunk\\AXCluster\\.AX-ISSUES\\42\\src", "192.168.0.33",
                                     SHOPS), 42)                     # 윈도우: 대소문자·역슬래시
        self.assertIsNone(su.issue_of("/home/sim/trunk/NS/.ax/work/ff00ee11", "192.168.0.43", SHOPS))
        self.assertIsNone(su.issue_of("/home/sim/trunk/NS/.ax-issues/abc", "192.168.0.43", SHOPS))
        self.assertIsNone(su.issue_of("/home/sim/trunk/NS/.ax-issues-old/7", "192.168.0.43", SHOPS))
        self.assertIsNone(su.issue_of("/tmp/x/.ax-issues/5", "192.168.0.43", SHOPS))  # 체크아웃 밖
        self.assertIsNone(su.issue_of("/home/sim/trunk/NS/.ax-issues/5", "192.168.0.33", SHOPS))
        self.assertIsNone(su.issue_of("", "192.168.0.43", SHOPS))
        # attribute 반환은 그대로 (project, task)
        self.assertEqual(su.attribute("/home/sim/trunk/NS/.ax-issues/982", "192.168.0.43", SHOPS),
                         ("NS", None))

    def test_norm_collapses_repeated_separators_1020(self):
        self.assertEqual(su._norm("C:\\\\trunk\\\\AXCluster\\\\", True), "c:/trunk/axcluster")
        self.assertEqual(su._norm("/home//sim///x/", False), "/home/sim/x")
        self.assertEqual(su.attribute("C:\\\\trunk\\\\AXCluster\\\\.ax\\\\work\\\\abcd1234",
                                      "192.168.0.33", SHOPS), ("AXCluster", "abcd1234"))
        self.assertEqual(su.issue_of("C:\\\\trunk\\\\AXCluster\\\\.ax-issues\\\\9", "192.168.0.33",
                                     SHOPS), 9)

    def test_master_checkout_maps_to_axcluster(self):
        # 사용자 결정 2026-10-04: 마스터 세션은 cwd 가 ~/ax-cluster 면 AXCluster
        home = str(Path.home())
        shop = Mock(path="/home/sim/trunk/AXCluster")
        reg = Mock(names=["AXCluster", "NS"])
        reg.config_of.side_effect = lambda n: Mock(
            workshops={"192.168.0.43": shop} if n == "AXCluster" else {})
        with patch("master.projects.config.Registry.load", return_value=reg):
            shops = su.workshop_paths()
        self.assertEqual(shops["local"], [(home + "/ax-cluster", "AXCluster")])
        self.assertEqual(su.attribute(home + "/ax-cluster/master", "local", shops),
                         ("AXCluster", None))
        self.assertEqual(su.attribute(home, "local", shops), (None, None))
        self.assertEqual(su.attribute(home + "/ax-cluster-old", "local", shops), (None, None))
        reg.names = ["NS"]
        with patch("master.projects.config.Registry.load", return_value=reg):
            self.assertNotIn("local", su.workshop_paths())

    def test_agy_parse_cwd_and_attribution(self):
        # #748: PLANNER_RESPONSE 만 센다 · 모델은 Model Selection 문구에서 · cwd 는 첫 run_command 의 Cwd
        s = su.parse_antigravity([json.dumps(r) for r in _agy_lines("/home/sim/trunk/NS/x")])
        self.assertEqual(s.tool, "agy")
        self.assertEqual([(r["input"], r["cache_read"], r["output"]) for r in s.records],
                         [(5083, 16284, 194), (10, 0, 2)])
        self.assertEqual({r["model"] for r in s.records}, {"Gemini 3.6 Flash (High)"})
        self.assertIsNone(su.parse_antigravity([json.dumps(_agy_lines()[0])]))
        o = "brain/c1/.system_generated/logs/transcript.jsonl"
        self.remote.put("agy", o, _blob(_agy_lines("/home/sim/trunk/NS/x")), 1000)
        self.remote.put("agy", "brain/c2/.system_generated/logs/transcript.jsonl",
                        _blob(_agy_lines()), 1001)                   # 명령을 안 돌린 대화 — cwd 없음
        res = self.run_collect("192.168.0.43")
        self.assertEqual(res["agy"]["copied"], 2)
        self.assertTrue((self.raw / "NS/192.168.0.43/agy" / o).is_file())
        self.assertTrue((self.raw / "_unassigned/192.168.0.43/agy/brain/c2/.system_generated/logs/"
                         "transcript.jsonl").is_file())
        snap = json.loads((self.store / "192.168.0.43/agy/"
                           "brain__c1__.system_generated__logs__transcript.json").read_text(encoding="utf-8"))
        self.assertEqual((snap["tool"], snap["project"], len(snap["records"])), ("agy", "NS", 2))

    def test_agy_malformed_lines_do_not_crash(self):
        # R56-1: args 가 dict 가 아니어도 cwd 판정이 죽지 않는다 · R56-2: 숫자가 아닌 토큰은 그 줄만 버린다
        rows = [{"type": "PLANNER_RESPONSE", "input_tokens": "많이", "output_tokens": 1},
                {"type": "PLANNER_RESPONSE", "input_tokens": {"x": 1}, "output_tokens": 1},
                {"type": "PLANNER_RESPONSE", "input_tokens": 7, "output_tokens": 3,
                 "tool_calls": ["문자열", {"name": "run_command", "args": ["/x"]},
                                {"name": "run_command", "args": {"Cwd": '"/home/sim/trunk/NS"'}}]}]
        s = su.parse_antigravity([json.dumps(r, ensure_ascii=False) for r in rows])
        self.assertEqual([(r["input"], r["output"]) for r in s.records], [(7, 3)])
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "transcript.jsonl"
            f.write_bytes(_blob(rows))
            self.assertEqual(su.session_cwd(f, "agy"), "/home/sim/trunk/NS")

    def test_agy_lists_only_transcript(self):
        # 같은 대화 폴더의 transcript_full.jsonl·chunks 는 중복 — 받지 않는다
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            logs = home / ".gemini/antigravity-cli/brain/c1/.system_generated/logs"
            (logs / "chunks").mkdir(parents=True)
            for name in ("transcript.jsonl", "transcript_full.jsonl", "chunks/0.jsonl"):
                (logs / name).write_text("{}\n", encoding="utf-8")
            got = [(t, o) for t, o, _, _ in su.list_local(home)]
            self.assertEqual(got, [("agy", "brain/c1/.system_generated/logs/transcript.jsonl")])
        self.assertIn("transcript.jsonl", su._PS_LIST)
        self.assertIn("transcript.jsonl", su._SH_LIST)

    def test_parse_listing_both_formats(self):
        text = ("claude\t12\t1791037097.5\tprojects/a/b.jsonl\r\n"
                "codex\t3\t1791037097\tsessions/2026/x.jsonl\n"
                "garbage line\n")
        self.assertEqual(su.parse_listing(text), [
            ("claude", "projects/a/b.jsonl", 12, 1791037097),
            ("codex", "sessions/2026/x.jsonl", 3, 1791037097)])

    def test_reparse_moves_on_registry_change(self):
        o = "sessions/r.jsonl"
        self.remote.put("codex", o, _blob(_codex_lines("/home/sim/trunk/New")), 1)
        self.run_collect("192.168.0.43")
        self.assertTrue((self.raw / "_unassigned/192.168.0.43/codex" / o).is_file())
        shops = {**SHOPS, "192.168.0.43": [("/home/sim/trunk/New", "New")]}
        out = su.reparse(raw_root=self.raw, store=self.store, queue_root=self.queue, shops=shops)
        self.assertEqual(out["moved"], 1)
        self.assertTrue((self.raw / "New/192.168.0.43/codex" / o).is_file())
        self.assertFalse((self.raw / "_unassigned/192.168.0.43/codex" / o).exists())

    UUID = "01a14890-1340-7000-8000-00000000abcd"

    def _ledger(self, *rows):
        return {self.UUID: [dict(zip(("project", "source", "work_id", "task_id"), r)) for r in rows]}

    def _collect_ledger(self, cwd, ledger, host="local", shops=None):
        o = f"sessions/2026/11/25/rollout-2026-11-25T00-00-00-{self.UUID}.jsonl"
        self.remote.put("codex", o, _blob(_codex_lines(cwd)), 1)
        su.collect(host, raw_root=self.raw, store=self.store, queue_root=self.queue,
                   shops=shops or SHOPS, lister=self.remote.lister, fetcher=self.remote.fetcher,
                   ledger=ledger)
        return o, su.load_index(self.raw)[su._key(host, "codex", o)]

    def test_ledger_beats_cwd_non_dispatch_1019(self):
        # #1019: /tmp/ax-* 레인 호출 — cwd 로는 미귀속, 장부가 프로젝트를 준다 · task 칸(P10)은 버린다(결정 A)
        o, e = self._collect_ledger("/tmp/ax-lane-x", self._ledger(("AXCluster", "synth", "", "P10")))
        self.assertEqual((e["project"], e["work_id"], e["task_id"]), ("AXCluster", None, None))
        self.assertEqual((e["attributed_by"], e["ledger_source"]), ("ledger", "synth"))
        self.assertTrue((self.raw / "AXCluster/local/codex" / o).is_file())
        snap = next(self.store.rglob("*.json"))
        self.assertEqual(json.loads(snap.read_text(encoding="utf-8"))["project"], "AXCluster")

    def test_ledger_dispatch_fills_work_and_task_1019(self):
        _, e = self._collect_ledger("/home/sim/trunk/NS", self._ledger(
            ("NS", "dispatch", "20261009_w", "21a0637d"), ("NS", "synth", "", "readme")),
            host="192.168.0.43")
        self.assertEqual((e["project"], e["work_id"], e["task_id"]), ("NS", "20261009_w", "21a0637d"))
        self.assertEqual((e["attributed_by"], e["ledger_source"]), ("ledger", "dispatch,synth"))

    def test_ledger_hit_clears_cwd_task_1302(self):
        # R477-2·R483-2: 장부 귀속이면 cwd 의 .ax/work/<task> 가 남지 않는다 — work·task 는 dispatch 행에서만(#1019 A)
        _, e = self._collect_ledger("/home/sim/trunk/NS/.ax/work/ff00ee11/x",
                                    self._ledger(("NS", "synth", "", "P10")), host="192.168.0.43")
        self.assertEqual((e["attributed_by"], e["project"], e["work_id"], e["task_id"]),
                         ("ledger", "NS", None, None))

    def test_ledger_conflict_falls_back_to_cwd_1019(self):
        _, e = self._collect_ledger("/home/sim/trunk/NS/.ax/work/abcd1234", self._ledger(
            ("NS", "dispatch", "w1", "t1"), ("AXCluster", "synth", "", "P1")), host="192.168.0.43")
        self.assertEqual((e["project"], e["task_id"], e["attributed_by"]), ("NS", "abcd1234", "cwd"))
        self.assertIsNone(e["ledger_source"])
        # dispatch work/task 가 둘로 갈리면 프로젝트만
        self.assertEqual(su.ledger_attribution({self.UUID}, self._ledger(
            ("NS", "dispatch", "w1", "t1"), ("NS", "dispatch", "w2", "t2"))),
            {"project": "NS", "work_id": None, "task_id": None, "source": "dispatch"})

    def test_no_ledger_keeps_cwd_rules_1019(self):
        _, e = self._collect_ledger("/tmp/ax-lane-x", {})
        self.assertEqual((e["project"], e["attributed_by"], e["ledger_source"]), (None, "cwd", None))
        self.assertIsNone(su.ledger_attribution({"", "other"}, self._ledger(("NS", "synth", "", ""))))

    def test_origin_sid_and_load_ledger_1019(self):
        self.assertEqual(su.origin_sid("codex", f"sessions/2026/x/rollout-a-{self.UUID}.jsonl"), self.UUID)
        self.assertEqual(su.origin_sid("claude", "projects/-home-sim/abc.jsonl"), "abc")
        self.assertEqual(su.origin_sid("agy", "brain/conv1/.system_generated/logs/transcript.jsonl"),
                         "conv1")
        self.assertEqual(su.origin_sid("codex", "sessions/no-uuid.jsonl"), "")
        root = self.root / "projects"
        (root / "NS").mkdir(parents=True)
        (root / "NS" / "usage_log.jsonl").write_text(
            json.dumps({"session_id": " s1 ", "source": "dispatch", "work_id": "w", "task_id": "t"})
            + "\n{broken\n" + json.dumps({"source": "synth"}) + "\n", encoding="utf-8")
        reg = Mock(names=["NS", "AXCluster"], root=root)       # AXCluster 는 장부 파일 없음
        with patch("master.projects.config.Registry.load", return_value=reg):
            led = su.load_ledger()
        self.assertEqual(led, {"s1": [{"project": "NS", "source": "dispatch", "work_id": "w",
                                       "task_id": "t"}]})

    def test_load_ledger_non_utf8_1307(self):
        """R477-4·R483-4 — 비 UTF-8 바이트가 섞인 장부는 그 줄만 버리고 나머지를 읽는다."""
        root = self.root / "projects"
        (root / "Demo").mkdir(parents=True)
        (root / "Demo" / "usage_log.jsonl").write_bytes(
            json.dumps({"session_id": "s1", "source": "dispatch"}).encode() + b"\n\xff\xfe bad\n")
        reg = Mock(names=["Demo"], root=root)
        with patch("master.projects.config.Registry.load", return_value=reg):
            led = su.load_ledger()
        self.assertEqual(list(led), ["s1"])

    def test_unassigned_cause_recorded_1022(self):
        # #1022: 미분류면 원인(session_provenance.classify 한 벌), 귀속이면 null — 색인·스냅샷 둘 다
        o, e = self._collect_ledger("/tmp/ax-lane-x", {})
        self.assertEqual((e["project"], e["unassigned_cause"]), (None, "tmp_ax"))
        snap = json.loads(next(self.store.rglob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(snap["unassigned_cause"], "tmp_ax")
        self.assertNotIn("/tmp", json.dumps({k: v for k, v in snap.items() if k != "records"}
                                            ).replace('"origin"', ""))     # 원인 이름만, 경로 없음
        # 같은 세션이 장부로 귀속되면 원인은 null
        su.reparse(raw_root=self.raw, store=self.store, queue_root=self.queue, shops=SHOPS,
                   ledger=self._ledger(("AXCluster", "synth", "", "")))
        e = su.load_index(self.raw)[su._key("local", "codex", o)]
        self.assertEqual((e["project"], e["unassigned_cause"]), ("AXCluster", None))
        _, e2 = self._collect_ledger("", {}, host="192.168.0.43")
        self.assertEqual(e2["unassigned_cause"], "empty_cwd")
        _, e3 = self._collect_ledger("/home/sim/trunk/NS/x", {}, host="192.168.0.43")
        self.assertIsNone(e3["unassigned_cause"])

    def test_reparse_applies_ledger_1019(self):
        o, e = self._collect_ledger("/tmp/ax-lane-x", {})
        self.assertEqual(e["attributed_by"], "cwd")
        out = su.reparse(raw_root=self.raw, store=self.store, queue_root=self.queue, shops=SHOPS,
                         ledger=self._ledger(("AXCluster", "doc-sync", "", "readme")))
        self.assertEqual((out["moved"], out["by_ledger"]), (1, 1))
        e = su.load_index(self.raw)[su._key("local", "codex", o)]
        self.assertEqual((e["project"], e["ledger_source"]), ("AXCluster", "doc-sync"))
        self.assertFalse((self.raw / "_unassigned/local/codex" / o).exists())

    def test_issue_id_in_index_snapshot_and_reparse_1020(self):
        o = "sessions/i.jsonl"
        self.remote.put("codex", o, _blob(_codex_lines("/home/sim/trunk/NS/.ax-issues/982/m")), 1)
        self.run_collect("192.168.0.43")
        e = su.load_index(self.raw)[su._key("192.168.0.43", "codex", o)]
        self.assertEqual((e["project"], e["task_id"], e["issue_id"]), ("NS", None, 982))
        snap = json.loads((self.store / "192.168.0.43/codex/sessions__i.json").read_text(encoding="utf-8"))
        self.assertEqual(snap["issue_id"], 982)
        # 옛 색인 줄(issue_id 키 없음)을 reparse 가 채운다
        index = su.load_index(self.raw)
        del index[su._key("192.168.0.43", "codex", o)]["issue_id"]
        su.save_index(self.raw, index)
        su.reparse(raw_root=self.raw, store=self.store, queue_root=self.queue, shops=SHOPS)
        e = su.load_index(self.raw)[su._key("192.168.0.43", "codex", o)]
        self.assertEqual(e["issue_id"], 982)

    def test_remote_commands_are_read_only(self):
        remote = su._PS_LIST + "\n" + su._SH_LIST + "\n" + inspect.getsource(su.fetch_remote)
        for bad in ("Remove-Item", "rm -", " del ", "Move-Item", " mv ", "Set-Content",
                    "Out-File", "New-Item", "tar -x", "-delete"):
            self.assertNotIn(bad, remote, bad)
        self.assertNotIn(">", su._PS_LIST + su._SH_LIST)          # 원격 리디렉션 없음
        self.assertIn("tar -cf - -C", remote)


class RetentionTests(unittest.TestCase):
    """보존 기간 (사용자 결정 2026-10-04) — 마스터 사본·색인만 지우고 스냅샷·워커는 그대로."""

    NOW = 2_000_000_000.0                        # 고정 시계
    OLD = int(NOW - 31 * 86400)
    NEW = int(NOW - 2 * 86400)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = self.root / "raw"
        self.store = self.root / "sessions"
        self.remote = FakeRemote()
        self.old_o = "sessions/2026/09/01/old.jsonl"
        self.new_o = "sessions/2026/10/03/new.jsonl"
        self.remote.put("codex", self.old_o, _blob(_codex_lines("/home/sim/trunk/NS")), self.OLD)
        self.remote.put("codex", self.new_o, _blob(_codex_lines("/home/sim/trunk/NS")), self.NEW)

    def collect(self, cutoff=None):
        return su.collect("192.168.0.43", raw_root=self.raw, store=self.store, shops=SHOPS,
                          lister=self.remote.lister, fetcher=self.remote.fetcher, cutoff=cutoff)

    def collect_all(self, retention):
        return su.collect_all(["192.168.0.43"], raw_root=self.raw, store=self.store, shops=SHOPS,
                              lister=self.remote.lister, fetcher=self.remote.fetcher,
                              retention=retention, now=self.NOW)

    def snap(self, origin):
        return self.store / "192.168.0.43/codex" / (origin.removesuffix(".jsonl").replace("/", "__")
                                                    + ".json")

    def test_prune_removes_old_copy_and_index_line_but_keeps_snapshot(self):
        self.collect()                                          # 기준 없이 둘 다 받아 둔다
        old_raw = self.raw / "NS/192.168.0.43/codex" / self.old_o
        self.assertTrue(old_raw.is_file())
        size = old_raw.stat().st_size
        dry = su.prune_raw(self.raw, 30, now=self.NOW, dry_run=True)
        self.assertEqual((dry["pruned"], dry["bytes"]), (1, size))
        self.assertTrue(old_raw.is_file())                     # 시험은 지우지 않는다
        st = su.prune_raw(self.raw, 30, now=self.NOW)
        self.assertEqual((st["pruned"], st["bytes"], st["errors"]), (1, size, 0))
        self.assertFalse(old_raw.exists())
        self.assertFalse(old_raw.parent.exists())              # 빈 디렉토리도 치운다
        index = su.load_index(self.raw)
        self.assertNotIn(su._key("192.168.0.43", "codex", self.old_o), index)
        self.assertIn(su._key("192.168.0.43", "codex", self.new_o), index)
        self.assertTrue((self.raw / "NS/192.168.0.43/codex" / self.new_o).is_file())
        self.assertTrue(self.snap(self.old_o).is_file())       # 숫자 스냅샷은 남는다
        self.assertTrue(self.snap(self.new_o).is_file())
        self.assertEqual(self.remote.files.keys(), {("codex", self.old_o), ("codex", self.new_o)})
        self.assertEqual(su.prune_raw(self.raw, 30, now=self.NOW)["pruned"], 0)   # 멱등

    def test_old_remote_files_are_not_refetched_and_snapshot_not_rebuilt(self):
        self.collect()
        before = '{"sentinel": "다시 만들면 사라진다"}'            # 다시 만들었는지 보이게
        self.snap(self.old_o).write_text(before, encoding="utf-8")
        self.remote.fetched.clear()
        res = self.collect_all(30)["192.168.0.43"]["codex"]
        self.assertEqual((res["old"], res["skipped"], res["copied"]), (1, 1, 0))
        self.assertEqual(self.remote.fetched, [])              # 지운 사본을 다시 받지 않는다
        self.assertFalse((self.raw / "NS/192.168.0.43/codex" / self.old_o).exists())
        self.assertEqual(self.snap(self.old_o).read_text(encoding="utf-8"), before)
        # 원격의 오래된 파일이 자라서(재개된 세션) mtime 이 기준 안으로 들어오면 다시 받는다
        self.remote.put("codex", self.old_o, _blob(_codex_lines("/x") * 2), self.NEW + 5)
        again = self.collect_all(30)["192.168.0.43"]["codex"]
        self.assertEqual((again["old"], again["copied"]), (0, 1))

    def test_retention_none_disables_prune_and_filter(self):
        self.collect()
        res = self.collect_all(None)["192.168.0.43"]["codex"]
        self.assertEqual((res["old"], res["skipped"]), (0, 2))
        self.assertTrue((self.raw / "NS/192.168.0.43/codex" / self.old_o).is_file())

    def test_unknown_mtime_and_escaping_raw_are_kept(self):
        self.collect()
        index = su.load_index(self.raw)
        k = su._key("192.168.0.43", "codex", self.old_o)
        index[k]["mtime"] = "x"
        outside = self.root / "outside.jsonl"
        outside.write_text("keep", encoding="utf-8")
        index["evil"] = {"host": "h", "tool": "codex", "origin": "o", "raw": "../outside.jsonl",
                         "mtime": 1}
        su.save_index(self.raw, index)
        st = su.prune_raw(self.raw, 30, now=self.NOW)
        self.assertEqual((st["pruned"], st["errors"]), (0, 1))
        self.assertTrue(outside.is_file())
        self.assertTrue((self.raw / "NS/192.168.0.43/codex" / self.old_o).is_file())
        with self.assertRaises(ValueError):
            su.prune_raw(self.raw, 0)

    def test_retention_days_reads_registry_and_fails_closed(self):
        reg = self.root / "reg"
        reg.mkdir()
        cfg = reg / "projects.yaml"
        cfg.write_text("version: 1\nactive: ''\nprojects: []\n", encoding="utf-8")
        self.assertEqual(su.retention_days(reg), 30)             # 없으면 30
        cfg.write_text("version: 1\nprojects: []\nusage:\n  raw_retention_days: 7\n",
                       encoding="utf-8")
        self.assertEqual(su.retention_days(reg), 7)
        for bad in ("0", "-3", "abc", "true", "1.5"):
            cfg.write_text(f"projects: []\nusage:\n  raw_retention_days: {bad}\n", encoding="utf-8")
            self.assertIsNone(su.retention_days(reg), bad)      # 잘못되면 지우지 않는다(None)
        self.assertIsNone(su.retention_days(self.root / "nope"))
        # 잘못된 설정에서도 수집은 돌고 오래된 사본은 남는다
        self.collect()
        res = su.collect_all(["192.168.0.43"], raw_root=self.raw, store=self.store, shops=SHOPS,
                             projects_root=reg, lister=self.remote.lister,
                             fetcher=self.remote.fetcher, now=self.NOW)
        self.assertEqual(res["192.168.0.43"]["codex"]["old"], 0)
        self.assertTrue((self.raw / "NS/192.168.0.43/codex" / self.old_o).is_file())

    def test_cli_prune_dry_run(self):
        self.collect()
        old_raw = self.raw / "NS/192.168.0.43/codex" / self.old_o
        with patch.object(su, "retention_days", return_value=30), \
                patch.object(su, "_cutoff_of", return_value=self.NOW - 30 * 86400):
            self.assertEqual(su.main(["--prune", "--dry-run", "--raw-root", str(self.raw)]), 0)
            self.assertTrue(old_raw.is_file())
            self.assertEqual(su.main(["--prune", "--raw-root", str(self.raw)]), 0)
            self.assertFalse(old_raw.exists())
        with patch.object(su, "retention_days", return_value=None):
            self.assertEqual(su.main(["--prune", "--raw-root", str(self.raw)]), 2)
        with self.assertRaises(SystemExit):
            su.main(["--dry-run"])


class LockAndTriggerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = Path(tmp.name) / "raw"
        self.store = Path(tmp.name) / "sessions"

    def test_collect_all_lock_is_exclusive(self):
        fd = su._acquire(self.raw)
        try:
            with self.assertRaises(su.Busy):
                su.collect_all(["local"], raw_root=self.raw, store=self.store, shops={})
        finally:
            os.close(fd)

    def test_trigger_interval_busy_and_nonblocking(self):
        started = threading.Event()
        release = threading.Event()

        def slow(hosts, **kw):
            started.set()
            release.wait(5)
            return {}

        with patch.object(su, "collect_all", side_effect=slow) as run:
            self.assertEqual(su.refresh_in_background(raw_root=self.raw, store=self.store,
                                                      min_interval=0), "started")
            self.assertTrue(started.wait(5))                 # 배경에서 돌고, 호출은 이미 돌아왔다
            self.assertEqual(su.refresh_in_background(raw_root=self.raw, store=self.store,
                                                      min_interval=0), "busy")
            release.set()
            for _ in range(100):
                if not su._BG_LOCK.locked():
                    break
                threading.Event().wait(0.05)
            self.assertFalse(su._BG_LOCK.locked())
            self.assertEqual(su.refresh_in_background(raw_root=self.raw, store=self.store,
                                                      min_interval=300), "interval")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0], ["local", *su.HOSTS])

    def test_trigger_never_raises(self):
        with patch.object(su, "collect_all", side_effect=RuntimeError("x")):
            self.assertEqual(su.refresh_in_background(raw_root=self.raw, store=self.store,
                                                      min_interval=0, _thread=False), "started")
        self.assertFalse(su._BG_LOCK.locked())
        with patch.object(Path, "mkdir", side_effect=OSError("ro")):
            self.assertEqual(su.refresh_in_background(raw_root=self.raw / "new", store=self.store,
                                                      min_interval=0), "error")
        self.assertFalse(su._BG_LOCK.locked())


if __name__ == "__main__":
    unittest.main()
