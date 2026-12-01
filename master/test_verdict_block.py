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


def main() -> int:
    for fn in (test_parse, test_rejections):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_verdict_block: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
