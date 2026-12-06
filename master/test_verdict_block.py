"""웨이파인더 판정표(`#1091` T3) 형식 계약 — 형식·근거 유무만 보고 판정 내용은 보지 않는다.

실행: .venv/bin/python master/test_verdict_block.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import verdict_block as VB           # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def _raises(fn, needle: str = "") -> bool:
    try:
        fn()
    except VB.VerdictError as e:
        return needle in str(e)
    return False


def _table(rows: str, head: str = "| 대상 | 판정 | 근거 |") -> str:
    return f"앞 글\n\n<!-- ax:verdict:begin v=1 -->\n{head}\n|---|---|---|\n{rows}\n<!-- ax:verdict:end -->\n뒤 글"


def test_parse():
    got = VB.parse(_table("| master/a.py | 맞음 | rag:abc |\n| master/b.py | 틀림 | 온톨로지:MapBlock |\n"
                          "| 저장 형식 | 모름 | ontology:Save |"))
    check("세 판정 읽기", [(v.target, v.verdict) for v in got] ==
          [("master/a.py", "맞음"), ("master/b.py", "틀림"), ("저장 형식", "모름")], str(got))
    check("영역 없음 → None", VB.parse("그냥 본문") is None)
    check("왕복", VB.parse(VB.render(got)) == got)


def test_rejections():
    check("모르는 판정", _raises(lambda: VB.parse(_table("| a | 아마 | rag:x |")), "모르는 판정"))
    check("근거 없음", _raises(lambda: VB.parse(_table("| a | 맞음 |  |")), "근거"))
    check("근거 형식(출처 없는 글)", _raises(lambda: VB.parse(_table("| a | 맞음 | 내가 봤다 |")), "근거"))
    check("빈 표", _raises(lambda: VB.parse(_table("")), "항목이 없다"))
    check("대상 중복", _raises(lambda: VB.parse(_table("| a | 맞음 | rag:x |\n| a | 틀림 | rag:y |")), "겹친다"))
    check("머리줄 다름", _raises(lambda: VB.parse(_table("| a | 맞음 | rag:x |", head="| 대상 | 결과 | 근거 |")),
                                "머리줄"))
    check("칸 수", _raises(lambda: VB.parse(_table("| a | 맞음 |")), "칸 수"))
    check("태그 한 쌍 아님", _raises(lambda: VB.parse("<!-- ax:verdict:begin v=1 -->\n| 대상 |"), "한 쌍"))
    check("모르는 형식 버전", _raises(lambda: VB.parse(_table("| a | 맞음 | rag:x |").replace("v=1", "v=2")), "v=2"))
    check("쓰기: 칸에 |", _raises(lambda: VB.render([VB.Verdict("a|b", "맞음", "rag:x")]), "'|'"))


def test_put_1174():
    rows = [VB.Verdict("master/a.py", "맞음", "rag:abc"), VB.Verdict("저장 형식", "모름", "온톨로지:Save")]
    body = "노드 설명\n\n<!-- ax:node v=1 root=7 type=프리필 -->\n"
    out = VB.put(body, rows)
    check("#1174 없는 영역 → 끝에 더함", out.startswith(body.rstrip("\n")) and VB.parse(out) == rows, out)
    check("#1174 제목 줄", VB.HEADING in out)
    again = VB.put(out, rows[:1])
    check("#1174 기존 영역 교체", VB.parse(again) == rows[:1] and again.count("ax:verdict:begin") == 1, again)
    check("#1174 교체 때 영역 밖 보존", again.replace(VB.render(rows[:1]), "") == out.replace(VB.render(rows), ""))
    mid = _table("| a | 맞음 | rag:x |")
    got = VB.put(mid, rows)
    check("#1174 앞·뒤 글 보존", got.startswith("앞 글\n\n") and got.endswith("\n뒤 글") and VB.parse(got) == rows, got)
    crlf = VB.put(mid.replace("\n", "\r\n"), rows)
    check("#1174 CRLF 유지", "\r\n" in crlf and "\n" not in crlf.replace("\r\n", "") and VB.parse(crlf) == rows)
    check("#1174 빈 본문", VB.parse(VB.put("", rows)) == rows)
    check("#1174 빈 목록 거절", _raises(lambda: VB.put(body, []), "항목이 없다"))
    check("#1174 잘못된 판정 거절", _raises(lambda: VB.put(body, [VB.Verdict("a", "아마", "rag:x")]), "모르는 판정"))
    broken = "<!-- ax:verdict:begin v=1 -->\n| 대상 |"
    check("#1174 깨진 기존 영역은 덮지 않는다", _raises(lambda: VB.put(broken, rows), "한 쌍"))


def main() -> int:
    for fn in (test_parse, test_rejections, test_put_1174):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_verdict_block: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
