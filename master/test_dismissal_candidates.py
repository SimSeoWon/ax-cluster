"""#823: 임시 main과 가짜 판정기로 수집/전달 계약을 검증한다. 실 LLM 호출 없음."""
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from master.context_synth import dismissal_candidates as D, fix_index as F
from master.batch import gates, run as B


class CandidatesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "twin"
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        (self.repo / "a.py").write_text("def f():\n    return 1\n")
        self.git("add", "a.py")
        self.git("commit", "-m", "fixture")
        review = self.root / "reviews" / "Tester" / "_archive" / "2026-W01" / "a.md"
        review.parent.mkdir(parents=True)
        review.write_text("# review\n- 커밋: `" + "a" * 40 + "`\n- 작성자: Tester\n"
                          "### a.py\n## 1. 변경분 코딩 컨벤션\n"
                          "| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n"
                          "| a.py | 타입 | 타입 표기 없음 | 1 | low |\n")
        plan = self.root / "plans" / "Tester" / "2026-W01" / "a.md"
        plan.parent.mkdir(parents=True)
        plan.write_text("---\ntype: improvement_plan\ntarget_file: a.py\nstatus: pending\n---\n타입 권고\n")
        F.sweep(self.root)
        self.paths = SimpleNamespace(root=self.root, repo=self.repo,
                                     usage_log=self.root / "usage.jsonl")
        self.index = F.index_path(self.root).read_bytes()
        self.plan = plan
        self.plan_before = plan.read_bytes()
        self.calls = []

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout

    def chat(self, prompt):
        self.calls.append(prompt)
        data = json.loads(prompt.split("DATA_JSON\n", 1)[1])
        # #825: 소스는 싣지 않는다 — 대상 경로와 고정 SHA 만 준다
        self.assertNotIn("source", data)
        self.assertEqual(data["item"]["file"], "a.py")
        self.assertIn(D.main_sha(self.repo), prompt)
        self.assertNotIn("return 1", prompt)
        return json.dumps({"verdict": "candidate", "reason": "타입 표기 권고",
                           "evidence": [{"file": "a.py", "line": 1, "text": "def f():"}]})

    def collect(self, **kwargs):
        return D.collect(self.paths, chat=self.chat,
                         now=datetime(2026, 10, 17, 10), **kwargs)

    def test_archived_review_old_plan_and_state_unchanged(self):
        (self.repo / "a.py").write_text("UNCOMMITTED\n")
        got = self.collect()
        self.assertTrue(got["complete"])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(F.index_path(self.root).read_bytes(), self.index)
        self.assertEqual(self.plan.read_bytes(), self.plan_before)
        self.assertEqual((self.repo / "a.py").read_text(), "UNCOMMITTED\n")
        self.collect()
        self.assertEqual(len(self.calls), 2)
        with patch.object(D, "collect", side_effect=AssertionError("목록 수집 금지")):
            public = F.list_docs(self.root, do_sweep=False)
            private = F.list_docs(self.root, do_sweep=False, candidate_details=True)
        self.assertEqual(public["dismissal_candidates"]["count"], 2)
        self.assertNotIn("타입 표기 권고", json.dumps(public, ensure_ascii=False))
        self.assertIn("타입 표기 권고", json.dumps(private, ensure_ascii=False))
        F.set_status(self.root, "P1", "dismissed", note="중복 플랜", by="human")
        self.assertEqual(D.read_results(self.root)["count"], 1)

    def test_completed_at_is_the_end_time_970(self):
        """`#970` D3 (R408-2·R414-2) — completed_at 은 끝난 시각이다(종전: 시작 시각을 그대로 썼다)."""
        ticks = iter([datetime(2026, 10, 17, 10, m) for m in range(0, 60)])

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return next(ticks)
        with patch.object(D, "datetime", Clock):
            D.collect(self.paths, chat=self.chat)
        data = D._load(self.root)
        self.assertTrue(data.get("complete"))
        self.assertGreater(data["completed_at"], data["started_at"], data)

    def test_main_change_stale_and_new_collection(self):
        self.collect()
        (self.repo / "a.py").write_text("def f():\n    return 2\n")
        self.git("add", "a.py")
        self.git("commit", "-m", "new main")
        self.assertTrue(all(r["stale"] for r in D.read_results(self.root)["candidates"]))
        self.collect()
        self.assertFalse(any(r["stale"] for r in D.read_results(self.root)["candidates"]))
        self.assertEqual(len(self.calls), 4)

    def test_unrelated_commit_reuses_current_and_legacy_entries(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                D._path(self.root).unlink(missing_ok=True)
                self.calls.clear()
                self.collect()
                data = D._load(self.root)
                original_sha = data["main_sha"]
                if legacy:
                    for entry in data["entries"].values():
                        entry.pop("source_blob")
                        entry.pop("file")
                    D._save(self.root, data)
                (self.repo / "other.txt").write_text(str(legacy))
                self.git("add", "other.txt")
                self.git("commit", "-m", "unrelated")
                self.assertFalse(any(r["stale"] for r in D.read_results(self.root)["candidates"]))
                self.collect()
                self.assertEqual(len(self.calls), 2, "무관한 커밋 뒤 추가 판정 0건")
                self.assertTrue(all(e["main_sha"] == original_sha
                                    for e in D._load(self.root)["entries"].values()))

    def test_changed_input_invalidates_only_its_entry(self):
        self.collect()
        self.plan.write_text(self.plan_before.decode() + "추가 근거\n")
        rows = {r["id"]: r for r in D.read_results(self.root)["candidates"]}
        self.assertTrue(rows["P1"]["stale"])
        self.assertEqual(sum(bool(r["stale"]) for r in rows.values()), 1)
        self.collect()
        self.assertEqual(len(self.calls), 3)

    def test_missing_target_is_stale_without_llm_call(self):
        self.collect()
        self.git("rm", "a.py")
        self.git("commit", "-m", "remove target")
        self.assertTrue(all(r["stale"] for r in D.read_results(self.root)["candidates"]))
        got = self.collect()
        self.assertEqual(len(got["unjudged"]), 2)
        self.assertEqual(len(self.calls), 2)

    def test_missing_legacy_revision_does_not_reuse_or_hide_rows(self):
        self.collect()
        data = D._load(self.root)
        for entry in data["entries"].values():
            entry.pop("source_blob")
            entry.pop("file")
            entry["main_sha"] = "f" * 40
        D._save(self.root, data)
        rows = D.read_results(self.root)
        self.assertEqual(rows["count"], 2)
        self.assertTrue(all(r["stale"] for r in rows["candidates"]))
        self.collect()
        self.assertEqual(len(self.calls), 4)

    def test_invalid_evidence_is_unjudged(self):
        def bad(_):
            return json.dumps({"verdict": "candidate", "reason": "wrong",
                               "evidence": [{"file": "a.py", "line": 99, "text": "x"}]})
        got = D.collect(self.paths, chat=bad)
        self.assertEqual(len(got["unjudged"]), 2)
        self.assertEqual(D.read_results(self.root)["count"], 0)

    def test_resolved_is_listed_separately_with_checked_evidence(self):
        good = {"verdict": "resolved", "reason": "이미 수정됨",
                "evidence": [{"file": "a.py", "line": 2, "text": "    return 1"}]}
        D.collect(self.paths, chat=lambda _: json.dumps(good))
        got = D.read_results(self.root, details=True)
        self.assertEqual((got["count"], got["resolved_count"]), (0, 2))
        self.assertTrue(all(r["verdict"] == "resolved" and r["reason"] == "이미 수정됨"
                            for r in got["candidates"]))
        from master.webui import fixes_page
        from master.test_fixes_surface import FakeRegistry
        _, body = fixes_page.render("T", registry=FakeRegistry({"T": self.root}, "T"))
        self.assertIn("주말 기각 후보 0건 · 이미 해소 후보 2건", body)
        self.assertNotIn("이미 수정됨", body)
        D._path(self.root).unlink()
        bad = {**good, "evidence": [{"file": "a.py", "line": 2, "text": "    return 9"}]}
        got = D.collect(self.paths, chat=lambda _: json.dumps(bad))
        self.assertEqual(len(got["unjudged"]), 2)
        self.assertEqual(D.read_results(self.root)["resolved_count"], 0)

    def test_unjudged_reason_is_kept_but_not_listed(self):
        got = D.collect(self.paths, chat=lambda _: json.dumps(
            {"verdict": "unjudged", "reason": "이미 수정됨", "evidence": []}))
        self.assertEqual(got["unjudged"], [])
        entries = json.loads(D._path(self.root).read_text())["entries"]
        self.assertTrue(all(e["reason"] == "이미 수정됨" for e in entries.values()))
        self.assertEqual(D.read_results(self.root)["count"], 0)

    def test_malformed_or_resolved_response_is_not_candidate(self):
        for answer in (None, "garbage", '{"verdict":"applied"}', '[]'):
            with self.subTest(answer=answer):
                D._path(self.root).unlink(missing_ok=True)
                got = D.collect(self.paths, chat=lambda _: answer)
                self.assertEqual(len(got["unjudged"]), 2)
                self.assertEqual(D.read_results(self.root)["count"], 0)

    def test_prompt_carries_no_source_regardless_of_size(self):
        # #825: 에이전트가 작업 디렉터리에서 직접 읽는다. 상용 판정엔 크기 한도도 없다(2026-10-17).
        big = "def f():\n" + "    x = '" + "가" * 30000 + "'\n    return 1\n"
        (self.repo / "a.py").write_text(big)
        self.git("add", "a.py")
        self.git("commit", "-m", "big")
        seen = []

        def judge(prompt):
            seen.append(prompt)
            return json.dumps({"verdict": "candidate", "reason": "r",
                               "evidence": [{"file": "a.py", "line": 1, "text": "def f():"}]})
        got = D.collect(self.paths, chat=judge)
        self.assertTrue(got["complete"])
        self.assertEqual(got["unjudged"], [])
        self.assertEqual(len(seen), 2)
        self.assertTrue(all("가" * 100 not in p and len(p) < 5000 for p in seen),
                        [len(p) for p in seen])
        self.assertEqual(D.read_results(self.root)["count"], 2)

    def test_real_chain_gets_pinned_worktree_at_main(self):
        sha = D.main_sha(self.repo)
        seen = []

        def fake_chat(prompt, *, workdir=None, **_):
            wd = Path(workdir)
            head = subprocess.run(["git", "-C", str(wd), "rev-parse", "HEAD"], check=True,
                                  capture_output=True, text=True).stdout.strip()
            seen.append((wd, head, (wd / "a.py").read_text(), wd.is_relative_to(self.repo)))
            return json.dumps({"verdict": "candidate", "reason": "r",
                               "evidence": [{"file": "a.py", "line": 1, "text": "def f():"}]})
        (self.repo / "a.py").write_text("UNCOMMITTED\n")
        with patch("master.context_synth.review_gen.commercial_chat", fake_chat):
            got = D.collect(self.paths, now=datetime(2026, 10, 17, 10))
        self.assertEqual(got["unjudged"], [])
        self.assertEqual(len(seen), 2)
        self.assertEqual(len({w for w, *_ in seen}), 1, "수집 한 번에 트리 하나")
        wd, head, text, inside = seen[0]
        self.assertEqual(head, sha)
        self.assertEqual(text, "def f():\n    return 1\n")
        self.assertFalse(inside, "트리는 저장소 밖에 있다")
        self.assertFalse(wd.exists(), "수집 뒤 트리를 지운다")
        listed = self.git("worktree", "list", "--porcelain")
        self.assertNotIn(str(wd), listed)
        self.assertEqual((self.repo / "a.py").read_text(), "UNCOMMITTED\n")

    def test_real_chain_worktree_failure_is_unjudged(self):
        calls = []
        with patch("master.context_synth.pinned_tree.pinned_worktree",
                   side_effect=RuntimeError("x")) as pw, \
                patch("master.context_synth.review_gen.commercial_chat",
                      lambda *a, **k: calls.append(1)):
            got = D.collect(self.paths, now=datetime(2026, 10, 17, 10))
        self.assertEqual(len(got["unjudged"]), 2)
        self.assertEqual(calls, [])
        self.assertEqual(pw.call_count, 1, "같은 수집에서 재시도하지 않는다")

    def test_incomplete_run_resumes_same_weekend_from_saved_entries(self):
        runs = []
        now = datetime(2026, 10, 17, 10)

        def interrupted_chat(prompt):
            if len(self.calls) == 1:
                raise KeyboardInterrupt("수집 중단")
            return self.chat(prompt)

        def execute(_):
            runs.append(1)
            try:
                return D.collect(self.paths, chat=interrupted_chat if len(runs) == 1 else self.chat,
                                 now=now)
            except KeyboardInterrupt:
                return {"ok": True, "complete": False}

        fake = B.BatchDef(gates.DISMISSAL_CANDIDATES, "test", lambda _: 1,
                          execute, gates.should_run_dismissal_candidates)
        with patch.object(B, "BATCHES", [fake]):
            first_run = B.run(self.paths, {}, now=now)
            # #964: 마커가 남아도 산출물이 미완료면 같은 주말에 저장된 항목부터 이어 간다.
            self.assertIsNotNone(gates.read_marker(self.root, "dismissal_candidates"))
            self.assertTrue(first_run[0].ran)
            self.assertEqual(D.week_state(self.root, now), "resume")
            self.assertEqual(len(runs), 1)
            self.assertEqual(len(self.calls), 1)
            now = datetime(2026, 10, 17, 11)
            resumed = B.run(self.paths, {}, now=now)
            self.assertTrue(resumed[0].ran)
            self.assertIn("이어서", resumed[0].verdict)
            self.assertEqual(len(runs), 2)
            self.assertEqual(len(self.calls), 2, "저장된 첫 항목은 다시 판정하지 않는다")
            self.assertEqual(D.week_state(self.root, now), "done")
            self.assertFalse(B.run(self.paths, {}, now=datetime(2026, 10, 17, 12))[0].ran)
            self.assertFalse(B.run(self.paths, {}, now=datetime(2026, 10, 18, 10))[0].ran)
            self.assertEqual(len(runs), 2)
            now = datetime(2026, 10, 24, 10)
            self.assertEqual(D.week_state(self.root, now), "new")
            self.assertTrue(B.run(self.paths, {}, now=now)[0].ran)
            self.assertEqual(len(runs), 3)

    def test_deadline_stops_before_next_item_and_resumes_1110(self):
        from master.context_synth.review_gen import REVIEW_TIMEOUT
        now = datetime(2026, 10, 17, 10)
        clock = [0.0]

        def slow_chat(prompt):
            clock[0] += 40
            return self.chat(prompt)

        with patch.object(D.time, "monotonic", lambda: clock[0]):
            # 첫 항목을 시작할 시간은 있고, 40초 뒤 둘째 항목의 호출 시간은 없다.
            first = D.collect(self.paths, chat=slow_chat, now=now, deadline=REVIEW_TIMEOUT + 10)
        self.assertEqual((first["ok"], first["complete"], first["judged"]), (True, False, 1))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(D.week_state(self.root, now), "resume")
        second = D.collect(self.paths, chat=self.chat, now=now)
        self.assertEqual((second["complete"], second["judged"]), (True, 1))
        self.assertEqual(len(self.calls), 2, "저장된 첫 항목은 다시 판정하지 않는다")
        self.assertEqual(D.week_state(self.root, now), "done")

    def test_deadline_removes_pinned_worktree_1110(self):
        from master.context_synth.review_gen import REVIEW_TIMEOUT
        clock = [0.0]
        trees = []

        def judge(prompt, workdir=None, **_):
            trees.append(workdir)
            clock[0] += 40
            return self.chat(prompt)

        from master import layer2_verify as l2
        chain = len(l2.WHY_BACKENDS)
        # #1264 — 실 체인의 여유는 쿨다운 아닌 백엔드 수 × REVIEW_TIMEOUT 이다. 기계의 쿨다운 파일과 무관하게 전부 활성
        with patch.object(D.time, "monotonic", lambda: clock[0]), \
                patch("master.llm_cooldown.remaining", lambda name, **k: 0), \
                patch("master.context_synth.review_gen.commercial_chat", judge):
            got = D.collect(self.paths, now=datetime(2026, 10, 17, 10), deadline=REVIEW_TIMEOUT * chain + 10)
        self.assertFalse(got["complete"])
        self.assertEqual(len(trees), 1)
        self.assertFalse(trees[0].exists())

    def test_real_chain_margin_counts_active_backends_1264(self):
        """#1264 R638-3 — 실 체인은 활성 백엔드 수만큼 여유를 잡아 폴백이 마감을 넘기기 전에 시작하지 않는다."""
        from master.context_synth.review_gen import REVIEW_TIMEOUT
        from master import layer2_verify as l2
        chain = len(l2.WHY_BACKENDS)
        with patch("master.llm_cooldown.remaining", lambda name, **k: 0):
            self.assertEqual(D._call_margin(None), REVIEW_TIMEOUT * chain)
        first = l2.WHY_BACKENDS[0][0]
        with patch("master.llm_cooldown.remaining", lambda name, **k: 0 if name == first else 99):
            self.assertEqual(D._call_margin(None), REVIEW_TIMEOUT)
        with patch("master.llm_cooldown.remaining", side_effect=OSError("x")):
            self.assertEqual(D._call_margin(None), REVIEW_TIMEOUT * chain)
        self.assertEqual(D._call_margin(self.chat), REVIEW_TIMEOUT)
        calls = []
        with patch.object(D.time, "monotonic", lambda: 0.0), \
                patch("master.llm_cooldown.remaining", lambda name, **k: 0), \
                patch("master.context_synth.review_gen.commercial_chat", lambda *a, **k: calls.append(1)):
            got = D.collect(self.paths, now=datetime(2026, 10, 17, 10), deadline=REVIEW_TIMEOUT + 10)
        self.assertEqual((got["complete"], got["judged"], calls), (False, 0, []))

    def test_margin_per_item_and_no_deadline_1272(self):
        """#1272 — 여유는 항목마다 다시 재고(쿨다운이 풀리면 늘어난다), 마감이 없으면 쿨다운을 읽지 않는다."""
        from master.context_synth.review_gen import REVIEW_TIMEOUT
        from master import layer2_verify as l2
        self.assertGreaterEqual(len(l2.WHY_BACKENDS), 2)
        first = l2.WHY_BACKENDS[0][0]
        clock, judged_calls, reads = [0.0], [], []

        def remaining(name, **_):
            reads.append(name)
            return 0 if (judged_calls or name == first) else 99    # 첫 판정 뒤 쿨다운이 풀린다

        def judge(prompt, workdir=None, **_):
            judged_calls.append(1)
            clock[0] += 40
            return self.chat(prompt)

        with patch.object(D.time, "monotonic", lambda: clock[0]), \
                patch("master.llm_cooldown.remaining", remaining), \
                patch("master.context_synth.review_gen.commercial_chat", judge):
            got = D.collect(self.paths, now=datetime(2026, 10, 17, 10), deadline=REVIEW_TIMEOUT + 50)
        self.assertEqual((got["complete"], got["judged"]), (False, 1), got)
        reads.clear()
        with patch("master.llm_cooldown.remaining", remaining), \
                patch("master.context_synth.review_gen.commercial_chat", judge):
            got = D.collect(self.paths, now=datetime(2026, 10, 18, 10))
        self.assertEqual((got["complete"], reads), (True, []), got)

    def test_failed_judgement_is_not_counted_1264(self):
        """#1264 R638-4 — 호출·검증에 실패한 항목은 unjudged 로만, judged 에 세지 않는다."""
        def boom(_):
            raise RuntimeError("down")
        got = D.collect(self.paths, chat=boom, now=datetime(2026, 10, 17, 10))
        self.assertEqual((len(got["unjudged"]), got["judged"]), (2, 0))
        got = D.collect(self.paths, chat=self.chat, now=datetime(2026, 10, 18, 10))
        self.assertEqual((got["unjudged"], got["judged"]), ([], 2))

    def test_public_list_only_displays_summary(self):
        from master.webui import fixes_page
        from master.test_fixes_surface import FakeRegistry
        self.collect()
        reg = FakeRegistry({"T": self.root}, "T")
        status, body = fixes_page.render("T", registry=reg)
        self.assertEqual(status, 200)
        self.assertIn("주말 기각 후보 2건", body)
        self.assertNotIn("타입 표기 권고", body)
        self.assertNotIn("a.py", body)

    def test_candidates_page_and_web_dismiss_968(self):
        """#968 — /reviews/candidates: 목록(사유·근거·stale)·이력 · 8103 쓰기 경로로 기각 → 이력에 web:8103."""
        import asyncio
        from master.webui import fixes_page
        from master.test_fixes_surface import FakeRegistry
        from master.projects.control_route import ControlApp
        from master.context_search import paths as CP
        self.collect()
        reg = FakeRegistry({"T": self.root}, "T")
        ids = sorted(r["id"] for r in D.read_results(self.root)["candidates"])
        st, body = fixes_page.render_candidates("T", registry=reg)
        self.assertEqual(st, 200)
        for key in ids:
            self.assertIn(f'value="{key}"', body)
        self.assertIn("타입 표기 권고", body)
        self.assertIn("a.py:1", body)
        self.assertIn('type="password"', body)
        self.assertIn("sessionStorage", body)
        self.assertIn("/control/fixes/candidates/dismiss", body)
        self.assertIn("requester-token", body)
        self.assertNotIn(str(self.root), body)
        self.assertNotIn(str(self.repo), body)
        _, lst = fixes_page.render("T", registry=reg)
        self.assertIn('href="/reviews/candidates?project=T"', lst)

        def post(items):
            out = []

            async def rcv():
                return {"type": "http.request", "body": json.dumps({"project": "T", "items": items}).encode(),
                        "more_body": False}

            async def snd(ev):
                out.append(ev)
            with patch.object(CP, "resolve_mounted_only", return_value=SimpleNamespace(root=self.root, name="T")):
                asyncio.run(ControlApp(None)({"type": "http", "method": "POST",
                                              "path": "/control/fixes/candidates/dismiss", "headers": []}, rcv, snd))
            return json.loads(out[-1]["body"])
        got = post([ids[0]])
        self.assertEqual((got["ok"], got["dismissed"]), (True, 1))
        entry = F.load(self.root)["status"][ids[0]]
        self.assertEqual((entry["state"], entry["by"], entry["note"]), ("dismissed", "web:8103", "타입 표기 권고"))
        _, body = fixes_page.render_candidates("T", registry=reg)
        self.assertNotIn(f'value="{ids[0]}"', body)
        hist = body.split("결정 이력", 1)[1]
        self.assertIn(ids[0], hist)
        self.assertIn("web:8103", hist)
        self.assertIn("기각 후보에서", hist)
        (self.repo / "a.py").write_text("def f():\n    return 2\n")
        self.git("commit", "-am", "change")
        _, body = fixes_page.render_candidates("T", registry=reg)
        self.assertIn("chip stale", body)
        got = post([ids[1]])
        self.assertEqual((got["ok"], got["dismissed"]), (True, 0))
        self.assertIn("stale", got["results"][0]["reason"])

    def test_candidates_page_read_error_hides_detail_968(self):
        """#968 — 읽기 실패는 고정 문구(경로·예외 문자열 없음)."""
        from master.webui import fixes_page
        from master.test_fixes_surface import FakeRegistry
        reg = FakeRegistry({"T": self.root}, "T")
        with patch.object(F, "load", side_effect=F.FixIndexError(f"{self.root}/fixes/index.json 권한 없음")):
            st, body = fixes_page.render_candidates("T", registry=reg)
        self.assertEqual(st, 500)
        self.assertNotIn(str(self.root), body)

    def test_dismiss_candidates_uses_reason_and_rejects_per_item(self):
        """#967 — 고른 후보만 판정 사유로 기각 · 항목별 거절 · 한 항목의 거절이 나머지를 막지 않는다."""
        logs = []
        self.assertFalse(D.dismiss_candidates(self.root, [])["ok"])
        self.collect()
        ids = sorted(r["id"] for r in D.read_results(self.root)["candidates"])
        self.assertEqual(len(ids), 2)
        got = D.dismiss_candidates(self.root, [ids[0], "R999-1", ids[0]], by="tester",
                                   logf=logs.append)
        self.assertEqual((got["requested"], got["dismissed"], got["rejected"]), (2, 1, 1))
        by_id = {r["id"]: r for r in got["results"]}
        self.assertTrue(by_id[ids[0]]["ok"])
        self.assertIn("목록에 없다", by_id["R999-1"]["reason"])
        st = F.load(self.root)["status"][ids[0]]
        self.assertEqual((st["state"], st["note"], st["by"]), ("dismissed", "타입 표기 권고", "tester"))
        self.assertEqual(D.read_results(self.root)["count"], 1)
        self.assertTrue(any("일괄 기각 끝" in m for m in logs))
        again = D.dismiss_candidates(self.root, [ids[0]])
        self.assertEqual(again["dismissed"], 0)            # 이미 기각 = open 아님
        (self.repo / "a.py").write_text("def f():\n    return 2\n")
        self.git("commit", "-am", "change")
        stale = D.dismiss_candidates(self.root, [ids[1]])
        self.assertEqual(stale["dismissed"], 0)
        self.assertIn("stale", stale["results"][0]["reason"])
        self.assertNotIn(ids[1], F.load(self.root)["status"])

    def test_dismiss_candidates_refuses_resolved(self):
        good = {"verdict": "resolved", "reason": "이미 수정됨",
                "evidence": [{"file": "a.py", "line": 2, "text": "    return 1"}]}
        D.collect(self.paths, chat=lambda _: json.dumps(good))
        ids = [r["id"] for r in D.read_results(self.root)["candidates"]]
        got = D.dismiss_candidates(self.root, ids)
        self.assertEqual(got["dismissed"], 0)
        self.assertTrue(all("판정 resolved" in r["reason"] for r in got["results"]))
        self.assertEqual(F.load(self.root)["status"], {})

    def test_weekend_gate_independent_and_failure_preserves_list(self):
        s = gates.DISMISSAL_CANDIDATES
        sat = datetime(2026, 10, 17, 10)
        self.assertTrue(gates.should_run_dismissal_candidates(s, {}, self.root, input_count=2, now=sat).run)
        self.assertFalse(gates.should_run_dismissal_candidates(s, {}, self.root, input_count=2,
                                                            now=datetime(2026, 10, 16, 10)).run)
        gates.write_marker(self.root, s.key, now=sat)
        self.assertTrue(gates.should_run_dismissal_candidates(s, {}, self.root, input_count=2, now=sat).run)
        self.collect()
        self.assertFalse(gates.should_run_dismissal_candidates(s, {}, self.root, input_count=2, now=sat).run)
        self.assertTrue(any(b.schedule.key == s.key for b in B.BATCHES))
        D._path(self.root).write_text("broken")
        got = F.list_docs(self.root, do_sweep=False)
        self.assertEqual(len(got["docs"]), 2)
        self.assertIn("error", got["dismissal_candidates"])



class CandidateKeysTest(unittest.TestCase):
    """R934-1·R935-1 (#1302) — 결정 이력의 「기각 후보에서」 는 verdict candidate 만, 공개 조회로."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        D._path(self.root).parent.mkdir(parents=True, exist_ok=True)
        D._save(self.root, {"schema": 1, "entries": {
            "R1-1": {"verdict": "candidate"}, "R1-2": {"verdict": "resolved"}, "R1-3": {"verdict": "unjudged"}}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_candidate_keys_only_candidate(self):
        self.assertEqual(D.candidate_keys(self.root), {"R1-1"})

    def test_history_chip_only_for_candidate_and_logs_failure(self):
        from master.webui import fixes_page as FP
        status = {k: {"state": "dismissed", "at": "2026-12-19"} for k in ("R1-1", "R1-2", "R1-3")}
        paths = SimpleNamespace(root=self.root, name="NS")
        logs = []
        with patch.object(FP, "_resolve", lambda p, r: (None, ["NS"], paths)), \
                patch.object(D, "read_results", lambda root, details=False: {"candidates": []}), \
                patch.object(F, "load", lambda root: {"status": status}):
            code, body = FP.render_candidates("NS")
            self.assertEqual((code, body.count("기각 후보에서</span>")), (200, 1))
            with patch.object(D, "candidate_keys", side_effect=ValueError("깨짐")), \
                    patch.object(FP, "_log", logs.append):
                code, body = FP.render_candidates("NS")
        self.assertEqual((code, body.count("기각 후보에서</span>")), (200, 0))
        self.assertTrue(any("기각 후보 출신 표시" in m and "ValueError" in m for m in logs), logs)


if __name__ == "__main__":
    unittest.main()
