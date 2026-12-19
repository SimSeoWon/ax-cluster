"""선택 리뷰 일감의 미리보기, 중복 방지, 부분 실패와 기록 복구 경계."""
from __future__ import annotations

import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_search.paths import ProjectPaths  # noqa: E402
from master.context_synth import fix_index as FX  # noqa: E402
from master.context_synth import review_tickets as RT  # noqa: E402
from master.test_fix_index import review_text  # noqa: E402


class ReviewTicketsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="review-tickets-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = ProjectPaths("AX", self.root, clone_dir="snapshot")
        author = self.root / "reviews" / "sim"
        author.mkdir(parents=True)
        for time, commit in (("1101", "a" * 40), ("1102", "b" * 40)):
            name = f"2026-12-06_{time}_{commit[:8]}.md"
            (author / name).write_text(review_text(commit, "sim"), encoding="utf-8")
        FX.sweep(self.root)
        self.project = Mock(return_value="ax-tests")
        self.title = Mock(side_effect=lambda _repo, commit: f"제목 {commit[0]}")
        self.create = Mock(return_value={"id": 20})
        self.versions = Mock(return_value=[{"name": "마일스톤 9 — 개선·확장", "status": "open"},
                                           {"name": "마일스톤 8 - 버그/개선", "status": "closed"},
                                           {"name": "마일스톤 9 - 버그/개선", "status": "open"}])

    def run_tickets(self, items, *, confirm=False, milestone="마일스톤 9 - 버그/개선", subject=""):
        return RT.create_review_tickets(self.paths, items, confirm=confirm, by="tester",
                                        milestone=milestone, subject=subject, project_lookup=self.project,
                                        commit_title=self.title, create=self.create,
                                        versions=self.versions)

    def test_empty_items_keep_schema_without_dead_check_1305(self):
        """#1305 R923-1 — 빈·비정상 items 도 비-issue 경로의 반환 키(groups·redmine_project)를 지키고, 같은 검사는 한 번만."""
        import inspect
        for bad in ([], (), None, "R1-2"):
            got = RT.create_review_tickets(self.paths, bad, confirm=False, by="tester")
            self.assertFalse(got["ok"], bad)
            self.assertEqual((got["groups"], got["redmine_project"]), ([], ""), bad)
        src = inspect.getsource(RT.create_review_tickets)
        self.assertEqual(src.count("if not isinstance(items, (list, tuple)) or not items"), 1)

    def test_milestone_required_and_passed(self):
        """#1183 — 미리보기는 열린 버전·추천, 생성은 마일스톤 없음/열린 버전 아님 → 쓰기 0, 통과면 fixed_version."""
        before = FX.index_path(self.root).read_bytes()
        got = self.run_tickets(["R1-2"], milestone="")
        self.assertEqual(got["milestones"], ["마일스톤 9 — 개선·확장", "마일스톤 9 - 버그/개선"])
        self.assertEqual(got["milestone_recommended"], "마일스톤 9 - 버그/개선")
        self.versions.assert_called_with("ax-tests")
        for bad in ("", "  ", "마일스톤 8 - 버그/개선", "없는 버전"):
            got = self.run_tickets(["R1-2"], confirm=True, milestone=bad)
            self.assertFalse(got["ok"], bad)
            self.assertIn("reason", got)
            self.assertEqual(got["groups"], [])
        self.create.assert_not_called()
        self.assertEqual(FX.index_path(self.root).read_bytes(), before)
        self.versions.return_value = []
        got = self.run_tickets(["R1-2"], confirm=True)
        self.assertFalse(got["ok"])
        self.assertEqual(got["milestone_recommended"], "")
        self.create.assert_not_called()
        self.versions.side_effect = RuntimeError("down")
        self.assertFalse(self.run_tickets(["R1-2"], confirm=True)["ok"])
        self.create.assert_not_called()
        self.versions.side_effect = None
        self.versions.return_value = [{"name": "마일스톤 9 - 버그/개선", "status": "open"}]
        got = self.run_tickets(["R1-2"], confirm=True)
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["milestone"], "마일스톤 9 - 버그/개선")
        self.assertEqual(self.create.call_args.kwargs.get("fixed_version"), "마일스톤 9 - 버그/개선")

    def test_skipped_and_failure_cause_1264(self):
        """#1264 — create_issue 의 skipped 를 그룹·최상위에 싣고, 예외·비거절 error 원인을 pending 사유·기록에 남긴다."""
        self.create.return_value = {"id": 21, "skipped": ["마일스톤 해석 실패로 생략"]}
        got = self.run_tickets(["R1-2"], confirm=True)
        self.assertEqual(got["groups"][0]["status"], "created")
        self.assertEqual(got["groups"][0]["skipped"], ["마일스톤 해석 실패로 생략"])
        self.assertTrue(got["skipped"] and "#21" in got["skipped"][0], got)
        self.create.return_value = None
        self.create.side_effect = ConnectionError("refused")
        got = self.run_tickets(["R2-1"], confirm=True)
        self.assertEqual(got["groups"][0]["status"], "pending")
        self.assertIn("ConnectionError: refused", got["groups"][0]["reason"])
        self.assertIn("ConnectionError", FX.load(self.root)[RT._PENDING]["R2"]["cause"])

    def test_skipped_shape_1272(self):
        """#1272 — skipped 가 문자열·참값·정수여도 일감은 created 로 남고 글자 분해·TypeError 가 없다."""
        for raw, want in (("마일스톤 생략", ["마일스톤 생략"]), (True, None), (3, None)):
            self.create.return_value = {"id": 31, "skipped": raw}
            got = self.run_tickets(["R1-2"], confirm=True)
            group = got["groups"][0]
            self.assertEqual(group["status"], "created", got)
            if want is not None:
                self.assertEqual(group["skipped"], want)
            else:
                self.assertTrue(len(group["skipped"]) == 1 and "형식 오류" in group["skipped"][0], group)
            self.setUp()

    def test_non_rejected_error_cause_1264(self):
        """#1264 — HTTP 500 같은 비거절 error 도 pending 사유에 원인이 남는다."""
        self.create.return_value = {"error": "HTTP 500"}
        got = self.run_tickets(["R1-2"], confirm=True)
        self.assertEqual(got["groups"][0]["status"], "pending")
        self.assertIn("HTTP 500", got["groups"][0]["reason"])

    def test_preview_groups_and_does_not_write(self):
        before = FX.index_path(self.root).read_bytes()
        got = self.run_tickets(["r01-2", "R2-1", "R1-3", "R1-2"])
        self.assertTrue(got["ok"] and got["preview"])
        self.assertEqual([x["items"] for x in got["groups"]], [["R1-2", "R1-3"], ["R2-1"]])
        group = got["groups"][0]
        self.assertEqual(group["subject"], "[리뷰 대응] R1 — 제목 a")
        description = group["description"]
        self.assertIn("R1-2 `Source/NS/Hidden/Secret.cpp:10`", description)
        self.assertIn("비밀설명_널역참조0", description)
        self.assertIn("IsValid 추가", description)
        self.assertIn("`Fixes-Review:`", description)
        self.assertEqual(description.splitlines()[-1], "Review-Items: R1-2, R1-3")
        self.assertEqual(FX.index_path(self.root).read_bytes(), before)
        self.title.assert_any_call(self.root / "snapshot", "a" * 40)
        self.assertTrue(self.run_tickets(["R1-2"], confirm="true")["preview"])
        self.assertEqual(FX.index_path(self.root).read_bytes(), before)
        self.create.assert_not_called()

    def test_invalid_rows_and_project_do_not_create(self):
        got = self.run_tickets(["R1", "R1-99", "P1"], confirm=True)
        self.assertFalse(got["ok"])
        self.assertEqual({x["item"] for x in got["rejected"]}, {"R1", "R1-99", "P1"})
        self.project.return_value = ""
        self.assertFalse(self.run_tickets(["R1-1"], confirm=True)["ok"])
        self.create.assert_not_called()

    def test_range_fallback_and_untrusted_hash(self):
        range_dir = self.root / "reviews" / "_range"
        range_dir.mkdir()
        base, end = "c" * 40, "d" * 40
        body = (f"# 범위 검토\n\n- 범위: `{base}..{end}`\n- 일감: #42\n"
                + review_text(end, "sim", header=False))
        (range_dir / "review.md").write_text(body, encoding="utf-8")
        FX.sweep(self.root)
        self.title.side_effect = None
        self.title.return_value = ""
        group = self.run_tickets(["R3-1"])["groups"][0]
        self.assertEqual(group["subject"], "[리뷰 대응] R3 — 일감 #42 범위 cccccccccccc..dddddddddddd")
        self.title.assert_called_once_with(self.paths.repo, end)
        data = FX.load(self.root)
        data["docs"]["R1"]["commit"] = "--all"
        FX._save(self.root, data)
        self.title.reset_mock()
        self.assertFalse(self.run_tickets(["R1-1"], confirm=True)["ok"])
        self.title.assert_not_called()
        self.create.assert_not_called()

    def test_create_and_skip_later_rows_from_existing_review(self):
        first = self.run_tickets(["R1-1", "R1-2"], confirm=True)
        self.assertTrue(first["ok"])
        self.assertEqual(first["groups"][0]["issue"], 20)
        self.assertEqual(self.create.call_args.kwargs, {"project": "ax-tests", "fixed_version": "마일스톤 9 - 버그/개선"})
        state = FX.load(self.root)["status"]
        self.assertEqual({item: entry["issue"] for item, entry in state.items()}, {"R1-1": 20, "R1-2": 20})
        self.assertTrue(all(entry["state"] == "accepted" for entry in state.values()))
        later = self.run_tickets(["R1-2", "R1-3"], confirm=True)["groups"][0]
        self.assertEqual((later["status"], later["issue"], later["unlinked"]), ("existing", 20, ["R1-3"]))
        self.assertNotIn("R1-3", FX.load(self.root)["status"])
        self.assertEqual(self.create.call_count, 1)

    def test_rejected_group_preserves_state_and_can_retry(self):
        FX.set_status(self.root, "R2-1", "accepted", note="기존 기록")
        before = FX.load(self.root)["status"]["R2-1"]
        self.create.side_effect = [{"id": 20}, {"error": "HTTP 422"}, {"id": 21}]
        got = self.run_tickets(["R1-1", "R2-1", "R2-2"], confirm=True)
        self.assertFalse(got["ok"])
        self.assertEqual([x["status"] for x in got["groups"]], ["created", "failed"])
        self.assertIn("HTTP 422", got["groups"][1]["reason"])
        data = FX.load(self.root)
        self.assertEqual(data["status"]["R2-1"], before)
        self.assertNotIn("R2-2", data["status"])
        self.assertNotIn(RT._PENDING, data)
        retry = self.run_tickets(["R2-1", "R2-2"], confirm=True)["groups"][0]
        self.assertEqual((retry["status"], retry["issue"]), ("created", 21))

    def test_timeout_blocks_another_create(self):
        self.create.side_effect = TimeoutError
        result = self.run_tickets(["R1-1"], confirm=True)["groups"][0]
        self.assertEqual(result["status"], "pending")
        data = FX.load(self.root)
        self.assertIn("R1", data[RT._PENDING])
        self.assertEqual(data["status"], {})
        later = self.run_tickets(["R1-2"], confirm=True)["groups"][0]
        self.assertEqual(later["status"], "pending")
        self.assertEqual(self.create.call_count, 1)

    def test_save_failure_after_create_reports_id_and_blocks_retry(self):
        save = FX._save

        def fail_status_write(root, data):
            if data["status"]:
                raise OSError("index write failed")
            save(root, data)

        with patch.object(FX, "_save", side_effect=fail_status_write):
            result = self.run_tickets(["R1-1", "R1-2"], confirm=True)["groups"][0]
        self.assertEqual((result["status"], result["issue"]), ("pending", 20))
        data = FX.load(self.root)
        self.assertIn("R1", data[RT._PENDING])
        self.assertEqual(data["status"], {})
        self.assertEqual(self.run_tickets(["R1-2"], confirm=True)["groups"][0]["status"], "pending")
        self.assertEqual(self.create.call_count, 1)

    def test_two_confirmations_for_same_review_create_once(self):
        start, finish = Event(), Event()

        def creating(*_args, **_kwargs):
            start.set()
            if not finish.wait(5):
                raise TimeoutError
            return {"id": 20}

        self.create.side_effect = creating
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.run_tickets, ["R1-1"], confirm=True)
            self.assertTrue(start.wait(5))
            second = pool.submit(self.run_tickets, ["R1-2"], confirm=True)
            finish.set()
            a, b = first.result(5)["groups"][0], second.result(5)["groups"][0]
        self.assertEqual((a["status"], b["status"], b["issue"]), ("created", "existing", 20))
        self.assertEqual(self.create.call_count, 1)


    def test_bundle_and_link_1268(self):
        """#1268 — subject 는 여러 문서를 일감 하나로 묶고 항목 전부를 연결 · issue 는 새 일감 없이 연결만."""
        got = self.run_tickets(["R1-2", "R2-2"], subject="묶음 제목")
        self.assertEqual(len(got["groups"]), 1, got)
        group = got["groups"][0]
        self.assertEqual(group["status"], "preview", group)
        self.assertEqual(group["subject"], "[리뷰 대응] 묶음 제목")
        self.assertIn("Review-Items: R1-2, R2-2", group["description"])
        self.create.assert_not_called()
        got = self.run_tickets(["R1-2", "R2-2"], confirm=True, subject="묶음 제목")
        self.assertTrue(got["ok"], got)
        self.assertEqual(self.create.call_count, 1)
        status = FX.load(self.root)["status"]
        for item in ("R1-2", "R2-2"):
            self.assertEqual((status[item]["state"], status[item]["issue"]), ("accepted", 20), item)
        # 이미 연결된 항목은 다시 묶지 않는다
        again = self.run_tickets(["R1-2"], subject="또")
        self.assertFalse(again["ok"])
        self.assertIn("#20", again["rejected"][0]["reason"])
        # 연결 — 새 일감 0, 결론 난 항목·다른 일감 연결은 거절
        self.create.reset_mock()
        get = Mock(return_value={"id": 31})
        FX.set_status(self.root, "R1-3", "dismissed", note="기각")
        link = RT.create_review_tickets(self.paths, ["R2-3", "R1-3", "R1-2"], issue=31, by="t",
                                        issue_get=get, project_lookup=self.project)
        self.assertTrue(link["preview"])
        self.assertEqual(link["linked"], ["R2-3"])
        self.assertEqual({r["item"] for r in link["rejected"]}, {"R1-3", "R1-2"})
        self.assertNotIn("issue", FX.load(self.root)["status"].get("R2-3") or {})
        link = RT.create_review_tickets(self.paths, ["R2-3"], issue=31, confirm=True, by="t",
                                        issue_get=get, project_lookup=self.project)
        self.assertTrue(link["ok"], link)
        self.assertEqual(FX.load(self.root)["status"]["R2-3"]["issue"], 31)
        self.create.assert_not_called()
        missing = RT.create_review_tickets(self.paths, ["R2-3"], issue=99, confirm=True,
                                           issue_get=Mock(return_value={"error": "#99 없음 (404)"}),
                                           project_lookup=self.project)
        self.assertFalse(missing["ok"])
        self.assertIn("#99", missing["reason"])
        both = RT.create_review_tickets(self.paths, ["R2-3"], issue=31, subject="x", project_lookup=self.project)
        self.assertFalse(both["ok"])

    def test_bundle_rejects_concluded_1274(self):
        """#1274 R903-1·R906-2 — 묶음 발급은 결론 난 항목(applied·dismissed)을 덮지 않고 거절한다."""
        FX.set_status(self.root, "R1-2", "dismissed", note="사람 기각")
        FX.set_status(self.root, "R2-1", "applied", note="이미 반영")
        got = self.run_tickets(["R1-2", "R2-1", "R2-2"], subject="묶음")
        self.assertEqual(got["groups"][0]["items"], ["R2-2"], got)
        reasons = {r["item"]: r["reason"] for r in got["rejected"]}
        self.assertIn("결론 난 항목(dismissed)", reasons.get("R1-2", ""), got)
        self.assertIn("결론 난 항목(applied)", reasons.get("R2-1", ""), got)
        got = self.run_tickets(["R1-2", "R2-1", "R2-2"], confirm=True, subject="묶음")
        status = FX.load(self.root)["status"]
        self.assertEqual(status["R1-2"]["state"], "dismissed")
        self.assertNotIn("issue", status["R1-2"])
        self.assertEqual(status["R2-1"]["state"], "applied")
        self.assertEqual((status["R2-2"]["state"], status["R2-2"]["issue"]), ("accepted", 20))
        self.assertNotIn("R1-2", self.create.call_args.args[1])
        only = self.run_tickets(["R1-2"], confirm=True, subject="결론만")
        self.assertFalse(only["ok"])
        self.assertEqual(self.create.call_count, 1)

    def test_link_all_or_nothing_1274(self):
        """#1274 R903-2·R906-3 — 연결에 거절 항목이 섞이면 아무것도 저장하지 않는다(ok:false = 쓰기 0)."""
        FX.set_status(self.root, "R1-3", "dismissed", note="기각")
        before = FX.index_path(self.root).read_bytes()
        get = Mock(return_value={"id": 31})
        got = RT.create_review_tickets(self.paths, ["R2-3", "R1-3"], issue=31, confirm=True, by="t",
                                       issue_get=get, project_lookup=self.project)
        self.assertFalse(got["ok"], got)
        self.assertEqual(got["linked"], [])
        self.assertEqual(got["not_linked"], ["R2-3"])
        self.assertIn("reason", got)
        self.assertEqual(FX.index_path(self.root).read_bytes(), before)
        got = RT.create_review_tickets(self.paths, ["R2-3"], issue=31, confirm=True, by="t",
                                       issue_get=get, project_lookup=self.project)
        self.assertTrue(got["ok"], got)
        self.assertEqual(FX.load(self.root)["status"]["R2-3"]["issue"], 31)

    def test_pending_bundle_key_1274(self):
        """#1274 R903-3·R906-4 — 미확인 생성 기록이 묶음 키('R1+R2')여도 그 안 시리얼을 단일·묶음 모두 막는다."""
        with FX._locked(self.root):
            data = FX.load(self.root)
            data[RT._PENDING] = {"R1+R2": {"items": ["R1-1", "R2-1"], "project": "ax-tests", "subject": "x"}}
            FX._save(self.root, data)
        single = self.run_tickets(["R2-1"])
        self.assertEqual([g["status"] for g in single["groups"]], ["pending"], single)
        bundle = self.run_tickets(["R2-1"], subject="또 묶음")
        self.assertEqual([g["status"] for g in bundle["groups"]], ["pending"], bundle)
        self.run_tickets(["R2-1"], confirm=True)
        self.run_tickets(["R2-1"], confirm=True, subject="또 묶음")
        self.create.assert_not_called()

    def test_link_items_shape_1274(self):
        """#1274 R906-5 — issue 연결도 items 형식을 먼저 본다: None 은 예외 없이 거절, 문자열은 글자로 쪼개지 않는다."""
        get = Mock(return_value={"id": 31})
        for bad in (None, "R1-1", 5, []):
            got = RT.create_review_tickets(self.paths, bad, issue=31, confirm=True, issue_get=get,
                                           project_lookup=self.project)
            self.assertFalse(got["ok"], bad)
            self.assertIn("reason", got)
            self.assertFalse(got.get("rejected"), (bad, got))
        get.assert_not_called()


class TicketPairsTest(unittest.TestCase):
    """`#1297` — 생성·연결 미리보기와 결과에 고르지 않은 짝 후보 · 선택·생성 대상·ok 불변."""

    def setUp(self):
        from master.context_synth import issue_track as IT
        from master.test_review_pairs import commit_review, range_review
        temp = tempfile.TemporaryDirectory(prefix="review-tickets-pairs-")
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        self.paths = ProjectPaths("AX", root, clone_dir="snapshot")
        a, c = "a" * 40, "c" * 40
        au, rg = root / "reviews" / "sim", root / "reviews" / "_range"
        au.mkdir(parents=True)
        rg.mkdir(parents=True)
        (au / "2026-12-18_2251_aaaaaaaa.md").write_text(
            commit_review(a, [("m/t.py", "423-454"), ("m/u.py", "7")]), encoding="utf-8")
        FX.sweep(root)
        (rg / "2026-12-18_2314_issue1281_cccccccc-aaaaaaaa.md").write_text(
            range_review(c, a, 1281, [("m/t.py", "423-454")]), encoding="utf-8")
        FX.sweep(root)
        docs = FX.load(root)["docs"]
        self.ra = next(s for s, d in docs.items() if d.get("commit") == a)
        self.rs = next(s for s, d in docs.items() if d.get("range"))
        self.assertTrue(IT.register(root, 1281, project="AX", base=c, end=a, hashes=[a])["ok"])
        IT.set_hash(root, 1281, a, state="done", serial=self.ra)
        self.create = Mock(return_value={"id": 30})

    def run_tickets(self, items, **kw):
        kw.setdefault("milestone", "M")
        return RT.create_review_tickets(self.paths, items, by="t", project_lookup=lambda _n: "ax-tests",
                                        commit_title=lambda _r, _c: "제목", create=self.create,
                                        versions=lambda _p: [{"name": "M", "status": "open"}],
                                        issue_get=lambda n: {"id": n}, **kw)

    def cand(self, got):
        return [c["id"] for p in got.get("pairs") or () for c in p["candidates"]]

    def test_preview_and_create_show_unpicked_pair(self):
        got = self.run_tickets([f"{self.ra}-1"])
        self.assertEqual(self.cand(got), [f"{self.rs}-1"])
        self.assertIn(f"{self.rs}-1 ← {self.ra}-1", got["pairs_line"])
        self.assertEqual(got["groups"][0]["items"], [f"{self.ra}-1"])
        got = self.run_tickets([f"{self.ra}-1"], confirm=True)
        self.assertTrue(got["ok"], got)
        self.assertEqual(self.cand(got), [f"{self.rs}-1"])
        self.assertEqual(self.create.call_count, 1)
        self.assertNotIn(f"{self.rs}-1", FX.load(self.root)["status"])

    def test_picked_pair_is_not_repeated(self):
        got = self.run_tickets([f"{self.ra}-1", f"{self.rs}-1"], subject="묶음")
        self.assertNotIn("pairs", got)

    def test_link_shows_pair_and_no_pair_keeps_shape(self):
        got = self.run_tickets([f"{self.ra}-1"], issue=77)
        self.assertEqual(self.cand(got), [f"{self.rs}-1"])
        got = self.run_tickets([f"{self.ra}-2"], issue=77)
        self.assertNotIn("pairs", got)
        self.assertNotIn("pairs_line", got)


class FakeHealth:
    """`#1281` — 건강도 저장소 대역: H 번호 → 상태·연결 일감."""

    def __init__(self, **marks):
        self.marks = {k: dict(v) for k, v in marks.items()}
        self.calls = []

    def linkable(self, _paths, serial, issue=None):
        m = self.marks.get(serial)
        if m is None:
            return {"ok": False, "reason": f"{serial} 는 없는 번호다"}
        out = {"id": serial, "path": m["path"], "unit": "", "issue": m.get("issue"), "description": "섞였다", "line": 1}
        if m["state"] != "accepted":
            return {**out, "ok": False, "reason": f"{serial} 는 확정이 아니다 — 확정한 것만 일감으로 만든다"}
        if m.get("issue") and m["issue"] != issue:
            return {**out, "ok": False, "reason": f"{serial} 는 다른 일감 #{m['issue']} 에 연결돼 있다"}
        return {**out, "ok": True, "already": bool(m.get("issue") and m["issue"] == issue)}

    def link_issue(self, _paths, serial, issue, *, by):
        self.calls.append((serial, issue, by))
        self.marks[serial]["issue"] = issue
        return {"ok": True, "id": serial, "issue": issue}


class HealthTicketsTest(unittest.TestCase):
    """`#1281` — 확정 H 의 대응 일감 생성·연결. R 쪽 색인(fix_index)은 건드리지 않는다."""

    def setUp(self):
        ReviewTicketsTest.setUp(self)
        self.health = FakeHealth(H4={"path": "master/a.py", "state": "accepted"},
                                 H5={"path": "master/b.py", "state": "open"},
                                 H6={"path": "master/c.py", "state": "accepted", "issue": 77})

    def run_tickets(self, items, *, confirm=False, milestone="마일스톤 9 - 버그/개선", subject=""):
        return RT.create_review_tickets(self.paths, items, confirm=confirm, by="tester",
                                        milestone=milestone, subject=subject, project_lookup=self.project,
                                        commit_title=self.title, create=self.create,
                                        versions=self.versions, health=self.health)

    def test_health_preview_create_and_reject(self):
        before = FX.load(self.root)["status"]
        got = self.run_tickets(["H4", "h4", "H5", "H6"])
        self.assertEqual([(g["review"], g["status"]) for g in got["groups"]],
                         [("H4", "preview"), ("H5", "failed"), ("H6", "failed")], got)
        group = got["groups"][0]
        self.assertIn("트레일러 대상이 아니다", group["description"])
        self.assertNotIn("행 번호까지", group["description"])
        self.assertEqual((group["status"], group["subject"]), ("preview", "[건강도 대응] H4 — master/a.py"))
        self.assertIn("Review-Items: H4", group["description"])
        self.assertEqual({r["item"] for r in got["rejected"]}, {"H5", "H6"})
        self.assertFalse(got["ok"])
        self.create.assert_not_called()
        got = self.run_tickets(["H4"], confirm=True)
        self.assertTrue(got["ok"], got)
        self.assertEqual((got["groups"][0]["status"], got["groups"][0]["issue"]), ("created", 20))
        self.assertEqual(self.health.calls, [("H4", 20, "tester")])
        self.assertEqual(FX.load(self.root)["status"], before)        # H 는 fix_index 에 쓰지 않는다
        self.assertIsNone(FX.load(self.root).get(RT._PENDING))
        again = self.run_tickets(["H4"], confirm=True)
        self.assertFalse(again["ok"])
        self.assertEqual(self.create.call_count, 1)

    def test_health_rejected_writes_nothing(self):
        got = self.run_tickets(["H5"], confirm=True)
        self.assertFalse(got["ok"])
        self.create.assert_not_called()
        self.assertEqual(self.health.calls, [])

    def test_health_bundle_with_review(self):
        got = self.run_tickets(["R1-2", "H4"], confirm=True, subject="섞음")
        self.assertTrue(got["ok"], got)
        self.assertEqual(self.create.call_count, 1)
        self.assertIn("Review-Items: R1-2, H4", self.create.call_args.args[1])
        status = FX.load(self.root)["status"]
        self.assertEqual(status["R1-2"]["issue"], 20)
        self.assertNotIn("H4", status)
        self.assertEqual(self.health.calls, [("H4", 20, "tester")])

    def test_health_link_existing_issue_all_or_nothing(self):
        get = Mock(return_value={"id": 31})
        link = lambda items, confirm: RT.create_review_tickets(
            self.paths, items, issue=31, confirm=confirm, by="t", issue_get=get,
            project_lookup=self.project, health=self.health)
        got = link(["H4", "H5"], True)
        self.assertFalse(got["ok"])
        self.assertEqual(got["not_linked"], ["H4"])
        self.assertEqual(self.health.calls, [])
        got = link(["H4", "R2-3"], False)
        self.assertEqual(sorted(got["linked"]), ["H4", "R2-3"])
        self.assertEqual(self.health.calls, [])
        got = link(["H4", "R2-3"], True)
        self.assertTrue(got["ok"], got)
        self.assertEqual(self.health.calls, [("H4", 31, "t")])
        self.assertNotIn("H4", FX.load(self.root)["status"])
        self.assertEqual(FX.load(self.root)["status"]["R2-3"]["issue"], 31)
        self.assertEqual(link(["H4"], True)["already"], ["H4"])

    def test_health_link_failure_writes_no_review_1289(self):
        """#1289 — H 연결이 실패하면 R 은 저장하지 않는다(전부 아니면 무). 실패 H 는 linked 에 남기지 않는다."""
        def fail(_paths, serial, issue, *, by):
            self.health.calls.append((serial, issue, by))
            return {"ok": False, "reason": "상태가 바뀌었다"}
        self.health.link_issue = fail
        before = FX.load(self.root)["status"].get("R2-3")
        got = RT.create_review_tickets(self.paths, ["H4", "R2-3"], issue=31, confirm=True, by="t",
                                       issue_get=Mock(return_value={"id": 31}),
                                       project_lookup=self.project, health=self.health)
        self.assertFalse(got["ok"], got)
        self.assertEqual(FX.load(self.root)["status"].get("R2-3"), before)
        self.assertEqual(got["linked"], [], got)
        self.assertEqual(got["not_linked"], ["R2-3"], got)
        self.assertEqual([row["item"] for row in got["health_failed"]], ["H4"], got)
        self.assertIn("저장하지 않았다", got["reason"])


if __name__ == "__main__":
    unittest.main()
