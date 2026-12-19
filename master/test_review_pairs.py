"""`#1297` — 같은 일감의 해시별 ↔ 종합 리뷰 짝 후보(같은 파일 · 줄 겹침 또는 ±5줄 · 미결만)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_synth import fix_index as FX  # noqa: E402
from master.context_synth import issue_track as IT  # noqa: E402
from master.context_synth import review_pairs as RP  # noqa: E402

A, B, C, D, E = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40)
_TABLES = ("### m\n\n## 1. 변경분 코딩 컨벤션\n| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n\n"
           "## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n|---|---|---|---|---|\n")


def _rows(rows) -> str:
    return "\n".join(f"| {f} | 높음 | {line} | 설명 {f}:{line} | 고친다 |" for f, line in rows) + "\n"


def commit_review(commit, rows) -> str:
    return (f"# 자동 코드 리뷰 — {commit[:12]}\n\n- 커밋: `{commit}`\n- 작성자: sim\n- 파일: 1개\n"
            f"- 생성: 2026-12-18 22:51\n\n" + _TABLES + _rows(rows))


def range_review(base, end, issue, rows, verdicts=()) -> str:
    out = (f"# 자동 범위 리뷰 — 일감 #{issue}\n\n- 범위: `{base}..{end}`\n- 일감: #{issue}\n- 작성자: sim\n"
           f"- 파일: 1개\n- 생성: 2026-12-18 23:14\n\n" + _TABLES + _rows(rows))
    if verdicts:
        out += ("\n### 해시별 지적 판정\n| 원 지적 | 판정(남음/해소) | 근거(파일:라인) |\n|---|---|---|\n"
                + "".join(f"| {k} | 남음 | {v} |\n" for k, v in verdicts))
    return out


class PairsTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="review-pairs-")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.au = self.root / "reviews" / "sim"
        self.rg = self.root / "reviews" / "_range"
        self.au.mkdir(parents=True)
        self.rg.mkdir(parents=True)

    def build(self, *, hash_rows, range_rows, verdicts=(), other=None):
        """일감 #1281: 해시 A·B 리뷰 + 범위 리뷰. other = 다른 일감(#7) 해시 E 리뷰 행."""
        (self.au / "2026-12-18_2251_aaaaaaaa.md").write_text(commit_review(A, hash_rows[0]), encoding="utf-8")
        (self.au / "2026-12-18_2253_bbbbbbbb.md").write_text(commit_review(B, hash_rows[1]), encoding="utf-8")
        if other:
            (self.au / "2026-12-18_2255_eeeeeeee.md").write_text(commit_review(E, other), encoding="utf-8")
        FX.sweep(self.root)
        docs = FX.load(self.root)["docs"]
        self.ser = {d.get("commit"): s for s, d in docs.items() if d.get("commit")}
        vt = [(k.format(**self.names()), v) for k, v in verdicts]
        (self.rg / "2026-12-18_2314_issue1281_cccccccc-bbbbbbbb.md").write_text(
            range_review(C, B, 1281, range_rows, vt), encoding="utf-8")
        FX.sweep(self.root)
        docs = FX.load(self.root)["docs"]
        self.rs = next(s for s, d in docs.items() if d.get("range"))
        self.assertTrue(IT.register(self.root, 1281, project="AX", base=C, end=B, hashes=[A, B])["ok"])
        IT.set_hash(self.root, 1281, A, state="done", serial=self.ser[A])
        IT.set_hash(self.root, 1281, B, state="done", serial=self.ser[B])
        if other:
            self.assertTrue(IT.register(self.root, 7, project="AX", base=D, end=E, hashes=[E])["ok"])
            IT.set_hash(self.root, 7, E, state="done", serial=self.ser[E])

    def names(self):
        return {"ra": self.ser.get(A, ""), "rb": self.ser.get(B, "")}

    def ids(self, out, item):
        p = next((p for p in out["pairs"] if p["item"] == item), None)
        return [c["id"] for c in p["candidates"]] if p else []

    def test_1281_hash_to_summary(self):
        """#1281 재현 — R951-1(423-454) ↔ 종합 같은 줄 · R952-1(289-290) ↔ 종합 289-291."""
        self.build(hash_rows=[[("m/t.py", "423-454")], [("m/i.py", "289-290")]],
                   range_rows=[("m/t.py", "423-454"), ("m/i.py", "289-291"), ("m/h.py", "1107-1124")])
        ra, rb, rs = self.ser[A], self.ser[B], self.rs
        out = RP.pairs_for(self.root, [f"{ra}-1", f"{rb}-1"])
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.ids(out, f"{ra}-1"), [f"{rs}-1"])
        self.assertEqual(self.ids(out, f"{rb}-1"), [f"{rs}-2"])
        c = out["pairs"][0]["candidates"][0]
        self.assertEqual((c["kind"], c["state"], c["file"]), ("summary", "open", "m/t.py"))

    def test_summary_to_hash(self):
        self.build(hash_rows=[[("m/t.py", "10-20")], [("m/i.py", "5")]],
                   range_rows=[("m/t.py", "12-18")])
        out = RP.pairs_for(self.root, [f"{self.rs}-1"])
        self.assertEqual(self.ids(out, f"{self.rs}-1"), [f"{self.ser[A]}-1"])
        self.assertEqual(out["pairs"][0]["candidates"][0]["kind"], "hash")

    def test_near_five_lines_and_other_file(self):
        """D1 — ±5줄은 짝, 6줄 떨어지면 아니다 · 다른 파일은 아니다."""
        self.build(hash_rows=[[("m/t.py", "30"), ("m/t.py", "100"), ("m/u.py", "30")], [("m/i.py", "5")]],
                   range_rows=[("m/t.py", "35"), ("m/t.py", "106")])
        ra, rs = self.ser[A], self.rs
        out = RP.pairs_for(self.root, [f"{ra}-1", f"{ra}-2", f"{ra}-3"])
        self.assertEqual(self.ids(out, f"{ra}-1"), [f"{rs}-1"])
        self.assertEqual(self.ids(out, f"{ra}-2"), [])
        self.assertEqual(self.ids(out, f"{ra}-3"), [])

    def test_verdict_table_location(self):
        """종합 리뷰 판정 표가 원 지적을 최종 코드 줄(200)로 가리키면 그 자리도 본다."""
        self.build(hash_rows=[[("m/t.py", "50")], [("m/i.py", "5")]],
                   range_rows=[("m/t.py", "198-202")],
                   verdicts=[("{ra}-1", "m/t.py:200")])
        ra, rs = self.ser[A], self.rs
        self.assertEqual(self.ids(RP.pairs_for(self.root, [f"{ra}-1"]), f"{ra}-1"), [f"{rs}-1"])
        self.assertEqual(self.ids(RP.pairs_for(self.root, [f"{rs}-1"]), f"{rs}-1"), [f"{ra}-1"])

    def test_only_open_states_and_exclude(self):
        """결론 난 항목은 후보가 아니다 · accepted 는 후보 · exclude·함께 처리하는 번호는 뺀다."""
        self.build(hash_rows=[[("m/t.py", "10")], [("m/t.py", "10")]],
                   range_rows=[("m/t.py", "10"), ("m/t.py", "11")])
        ra, rb, rs = self.ser[A], self.ser[B], self.rs
        self.assertTrue(FX.set_status(self.root, f"{rs}-1", "dismissed", note="의도", by="t")["ok"])
        self.assertTrue(FX.set_status(self.root, f"{rs}-2", "accepted", by="t")["ok"])
        out = RP.pairs_for(self.root, [f"{ra}-1"])
        self.assertEqual(self.ids(out, f"{ra}-1"), [f"{rs}-2"])
        self.assertEqual(out["pairs"][0]["candidates"][0]["state"], "accepted")
        self.assertEqual(RP.pairs_for(self.root, [f"{ra}-1"], exclude=[f"{rs}-2"])["pairs"], [])
        # 해시끼리는 짝이 아니다(같은 종류) — rb-1 은 ra-1 의 후보가 아니다
        out = RP.pairs_for(self.root, [f"{ra}-1", f"{rs}-2"])
        self.assertNotIn(f"{rb}-1", self.ids(out, f"{ra}-1"))

    def test_other_issue_and_untracked(self):
        """다른 일감의 리뷰는 후보가 아니다 · 추적 밖 커밋 리뷰는 짝 없음."""
        self.build(hash_rows=[[("m/t.py", "10")], [("m/i.py", "5")]],
                   range_rows=[("m/i.py", "500")], other=[("m/t.py", "10")])
        out = RP.pairs_for(self.root, [f"{self.ser[E]}-1", f"{self.ser[A]}-1"])
        self.assertEqual(out, {"ok": True, "pairs": [], "error": ""})

    def test_no_pairs_and_bad_ids(self):
        self.build(hash_rows=[[("m/t.py", "10")], [("m/i.py", "5")]], range_rows=[("m/x.py", "1")])
        out = RP.pairs_for(self.root, [f"{self.ser[A]}-1", "R999-1", "P3", "R1", "", None])
        self.assertEqual(out, {"ok": True, "pairs": [], "error": ""})
        self.assertEqual(RP.summary_line(out), "")

    def test_read_failure_is_reported_not_raised(self):
        (self.root / FX.FIXES_DIRNAME).mkdir(parents=True)
        FX.index_path(self.root).write_text("{깨짐", encoding="utf-8")
        logs = []
        out = RP.pairs_for(self.root, ["R1-1"], logf=logs.append)
        self.assertFalse(out["ok"])
        self.assertEqual(out["pairs"], [])
        self.assertIn("FixIndexError", out["error"])
        self.assertNotIn(str(self.root), json.dumps(out, ensure_ascii=False))
        self.assertIn("짝 후보 확인 못 함", RP.summary_line(out))
        self.assertTrue(any("읽기 실패" in m for m in logs))

    def test_summary_line_and_helpers(self):
        out = {"ok": True, "pairs": [{"item": "R951-1", "candidates": [{"id": "R956-1"}]},
                                     {"item": "R952-1", "candidates": [{"id": "R956-4"}]}]}
        line = RP.summary_line(out)
        self.assertIn("짝 후보 미결 2건", line)
        self.assertIn("R956-1 ← R951-1", line)
        self.assertIn("자동으로 닫지 않는다", line)
        self.assertEqual(RP.line_ranges("91-99, 242-243"), [(91, 99), (242, 243)])
        self.assertEqual(RP.line_ranges("990, 1010"), [(990, 990), (1010, 1010)])
        self.assertEqual(RP.line_ranges(""), [])
        self.assertTrue(RP.near((289, 290), (289, 291)))
        self.assertTrue(RP.near((10, 10), (15, 15)))
        self.assertFalse(RP.near((10, 10), (16, 16)))

    def test_reads_only(self):
        """짝 조회는 색인·추적 파일을 바꾸지 않는다."""
        self.build(hash_rows=[[("m/t.py", "10")], [("m/i.py", "5")]], range_rows=[("m/t.py", "10")])
        before = FX.index_path(self.root).read_bytes(), IT.state_path(self.root).read_bytes()
        RP.pairs_for(self.root, [f"{self.ser[A]}-1"])
        self.assertEqual(before, (FX.index_path(self.root).read_bytes(), IT.state_path(self.root).read_bytes()))


if __name__ == "__main__":
    unittest.main()
