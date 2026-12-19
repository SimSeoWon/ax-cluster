"""`#1269` — 리뷰 항목 직접 닫기 관문: 원 일감 노트 → 상태, 노트 실패·원 일감 없음·근거 없음은 쓰기 0."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_synth import fix_index as FX  # noqa: E402
from master.context_synth import issue_track as IT  # noqa: E402
from master.test_fix_index import review_text  # noqa: E402
from master.test_issue_review import range_review  # noqa: E402

try:
    from master.context_synth import review_close as RC  # noqa: E402
except ImportError:                                      # 수정 전 — 검사가 실패로 보인다
    RC = None

A, B = "a" * 40, "b" * 40


class ReviewCloseTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(RC, "review_close 모듈이 없다 (#1269)")
        temp = tempfile.TemporaryDirectory(prefix="review-close-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        author = self.root / "reviews" / "sim"
        author.mkdir(parents=True)
        # R1 = 커밋 A 리뷰(원 일감 #272) · R2 = 커밋 B 리뷰(추적 밖 → 원 일감 없음) · R3 = 범위 리뷰(#1103)
        (author / "2026-12-06_1101_aaaaaaaa.md").write_text(review_text(A, "sim"), encoding="utf-8")
        (author / "2026-12-06_1102_bbbbbbbb.md").write_text(review_text(B, "sim"), encoding="utf-8")
        # R3 = 범위 리뷰(문서 머리 「일감: #1103」) · R4 = 일감 줄 없는 범위 리뷰(라운드 summary.serial → #1110)
        rng = self.root / "reviews" / "_range"
        rng.mkdir(parents=True)
        C, D, E = "c" * 40, "d" * 40, "e" * 40
        (rng / "2026-12-06_1103_issue1103.md").write_text(
            range_review(C, D, 1103, [("high", 4)]), encoding="utf-8")
        (rng / "2026-12-06_1104_old.md").write_text(
            range_review(D, E, 1110, [("high", 5)]).replace("- 일감: #1110\n", ""), encoding="utf-8")
        FX.sweep(self.root)
        docs = FX.load(self.root)["docs"]
        self.range_serial = next(s for s, d in docs.items() if d.get("range") == f"{C}..{D}")
        self.old_range = next(s for s, d in docs.items() if d.get("range") == f"{D}..{E}")
        self.assertEqual(docs[self.old_range].get("issue_id"), 0)
        self.assertTrue(IT.register(self.root, 272, project="AX", base=C, end=A, hashes=[A])["ok"])
        self.assertTrue(IT.register(self.root, 1110, project="AX", base=D, end=E, hashes=[E])["ok"])
        IT.set_hash(self.root, 1110, E, state="done", serial="R9")
        got = IT.set_summary(self.root, 1110, state="done", serial=self.old_range, item_id=f"range:{D}..{E}")
        self.assertTrue(got.get("ok"), got)
        self.notes = []

    def noter(self, issue_id, text):
        self.notes.append((issue_id, text))
        return f"레드마인 #{issue_id} 갱신 (notes)"

    def close(self, item, state, **kw):
        kw.setdefault("by", "tester")
        kw.setdefault("noter", self.noter)
        return RC.close_item(self.root, item, state, **kw)

    def state(self, item):
        return FX.load(self.root)["status"].get(item) or {}

    def test_commit_review_notes_original_then_writes(self):
        """① 커밋 리뷰 — 원 일감(#272)에 노트 뒤 상태."""
        got = self.close("R1-1", "stale", note="이미 고쳐짐")
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["noted_issue"], 272)
        self.assertEqual([n[0] for n in self.notes], [272])
        self.assertIn("R1-1", self.notes[0][1])
        self.assertIn("stale", self.notes[0][1])
        self.assertIn("이미 고쳐짐", self.notes[0][1])
        self.assertEqual(self.state("R1-1").get("state"), "stale")

    def test_range_review_notes_original(self):
        """① 범위 리뷰 — 라운드 summary.serial 로 원 일감(#1103)을 찾는다."""
        got = self.close(f"{self.range_serial}-1", "dismissed", note="의도된 동작")
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["noted_issue"], 1103)
        self.assertEqual(self.state(f"{self.range_serial}-1").get("state"), "dismissed")
        got = self.close(f"{self.old_range}-1", "stale", note="이미 고쳐짐")
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["noted_issue"], 1110)

    def test_note_failure_refuses_without_write(self):
        """② 노트 실패([주의]·예외)면 거절 · 상태 무변경."""
        before = FX.index_path(self.root).read_bytes()
        for bad in (lambda i, t: "[주의] 레드마인 갱신 실패 — 500", lambda i, t: (_ for _ in ()).throw(OSError("down"))):
            got = self.close("R1-1", "stale", note="x", noter=bad)
            self.assertFalse(got["ok"], got)
            self.assertIn("reason", got)
        self.assertEqual(FX.index_path(self.root).read_bytes(), before)

    def test_no_original_requires_note_issue(self):
        """③ 원 일감 없음 — note_issue 없으면 거절(쓰기 0), 있으면 그 일감에 노트."""
        before = FX.index_path(self.root).read_bytes()
        got = self.close("R2-1", "dismissed", note="기각")
        self.assertFalse(got["ok"], got)
        self.assertIn("note_issue", got["reason"])
        self.assertEqual(self.notes, [])
        self.assertEqual(FX.index_path(self.root).read_bytes(), before)
        for bad in (True, -3, "12"):
            self.assertFalse(self.close("R2-1", "dismissed", note="기각", note_issue=bad)["ok"], bad)
        got = self.close("R2-1", "dismissed", note="기각", note_issue=1269)
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["noted_issue"], 1269)
        self.assertEqual(self.state("R2-1").get("state"), "dismissed")

    def test_original_and_other_note_issue_refused(self):
        """원 일감이 있는데 다른 note_issue 를 주면 거절 — 노트 자리를 바꾸지 않는다."""
        got = self.close("R1-2", "stale", note="x", note_issue=999)
        self.assertFalse(got["ok"], got)
        self.assertIn("#272", got["reason"])
        self.assertEqual(self.notes, [])

    def test_applied_needs_commit_or_linked_issue(self):
        """④ applied — commit 도 연결 일감도 없으면 거절 · 있으면 통과."""
        got = self.close("R1-1", "applied")
        self.assertFalse(got["ok"], got)
        self.assertEqual(self.notes, [])
        self.assertTrue(self.close("R1-1", "applied", commit="f" * 40)["ok"])
        FX.set_status(self.root, "R1-2", "accepted", issue=55)
        got = self.close("R1-2", "applied")
        self.assertTrue(got["ok"], got)

    def test_dismissed_still_needs_note_and_bad_item(self):
        """#883 T3 사유 필수 · 없는 항목은 노트 전에 거절."""
        self.assertFalse(self.close("R1-1", "dismissed")["ok"])
        self.assertFalse(self.close("R1-99", "stale", note="x")["ok"])
        self.assertFalse(self.close("R77-1", "stale", note="x")["ok"])
        self.assertEqual(self.notes, [])

    def test_other_states_and_kinds_not_handled(self):
        """⑤ accepted·open·failed 와 P·H 는 관문 밖 — handles 가 거짓."""
        for item, state in (("R1-1", "accepted"), ("R1-1", "open"), ("R1-1", "failed"),
                            ("P3", "applied"), ("H2", "applied")):
            self.assertFalse(RC.handles(item, state), (item, state))
        for state in ("applied", "dismissed", "stale"):
            self.assertTrue(RC.handles("r1-1", state))



class ClosePairsTest(unittest.TestCase):
    """`#1297` — 닫기 성공 응답에 짝 후보(같은 일감 종합 리뷰의 같은 지적) · 짝 쓰기 0 · 거절엔 없음."""

    def setUp(self):
        from master.test_review_pairs import commit_review, range_review
        temp = tempfile.TemporaryDirectory(prefix="review-close-pairs-")
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        au, rg = root / "reviews" / "sim", root / "reviews" / "_range"
        au.mkdir(parents=True)
        rg.mkdir(parents=True)
        (au / "2026-12-18_2251_aaaaaaaa.md").write_text(
            commit_review(A, [("m/t.py", "423-454"), ("m/u.py", "7")]), encoding="utf-8")
        FX.sweep(root)
        (rg / "2026-12-18_2314_issue1281_cccccccc-aaaaaaaa.md").write_text(
            range_review("c" * 40, A, 1281, [("m/t.py", "420-450")]), encoding="utf-8")
        FX.sweep(root)
        docs = FX.load(root)["docs"]
        self.ra = next(s for s, d in docs.items() if d.get("commit") == A)
        self.rs = next(s for s, d in docs.items() if d.get("range"))
        self.assertTrue(IT.register(root, 1281, project="AX", base="c" * 40, end=A, hashes=[A])["ok"])
        IT.set_hash(root, 1281, A, state="done", serial=self.ra)
        self.notes = []

    def close(self, item, state, **kw):
        return RC.close_item(self.root, item, state, by="t",
                             noter=lambda i, t: (self.notes.append((i, t)), "ok")[1], **kw)

    def test_close_shows_pairs_without_writing_them(self):
        got = self.close(f"{self.ra}-1", "dismissed", note="의도")
        self.assertTrue(got["ok"], got)
        self.assertEqual([c["id"] for p in got["pairs"] for c in p["candidates"]], [f"{self.rs}-1"])
        self.assertIn(f"{self.rs}-1 ← {self.ra}-1", got["pairs_line"])
        self.assertNotIn(f"{self.rs}-1", FX.load(self.root)["status"])
        self.assertEqual(len(self.notes), 1)

    def test_no_pair_keeps_response(self):
        got = self.close(f"{self.ra}-2", "stale", note="이미")
        self.assertTrue(got["ok"], got)
        self.assertNotIn("pairs", got)
        self.assertNotIn("pairs_line", got)

    def test_refused_has_no_pairs(self):
        got = self.close(f"{self.ra}-1", "dismissed")
        self.assertFalse(got["ok"])
        self.assertNotIn("pairs", got)


if __name__ == "__main__":
    unittest.main()
