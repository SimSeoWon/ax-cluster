"""웨이파인더 이전 작업 대조 영역·이전 골 기준 절(`#1350` T7) 형식 계약.

실행: .venv/bin/python master/test_compare_block.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import compare_block as CB           # noqa: E402
from master import plan_block as PB              # noqa: E402
from master import spec_block as SB              # noqa: E402
from master import verdict_block as VB           # noqa: E402

PASS = FAIL = 0
G1, G2 = CB.goal_key("옛 골"), CB.goal_key("새 골")
DATE = "2026-12-20"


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
    except CB.CompareError as e:
        return needle in str(e)
    return False


ROWS = [CB.Row("완료 조건 K1", CB.SAME, "f807e9a 노트 T1 계약"),
        CB.Row("master/profile.py areas", CB.UNNEEDED, "db6b12d — 경로 단위")]


def test_rows():
    check("골 표지 8자", len(G1) == 8 and G1 != G2)
    out = CB.put("노드 설명\n", ROWS, G1, date=DATE)
    check("put → parse 왕복", CB.parse(out) == ROWS and CB.goal_of(out) == G1, out)
    check("제목", CB.HEADING in out)
    check("전부 맞음 아님", not CB.all_same(ROWS) and CB.has_unneeded(ROWS))
    check("전부 맞음", CB.all_same([ROWS[0]]) and not CB.has_unneeded([ROWS[0]]))
    check("빈 목록은 맞음 아님", not CB.all_same([]) and not CB.all_same(None))
    again = CB.put(out, [ROWS[0]], G1, date=DATE)
    check("같은 골은 교체", CB.parse(again) == [ROWS[0]] and again.count("ax:compare:begin") == 1, again)
    check("없으면 None", CB.parse("글") is None and CB.goal_of("글") is None)
    other = CB.put(out, [ROWS[0]], G2, date=DATE)
    check("다른 골은 옛 영역을 이전 기준 절로", CB.goal_of(other) == G2 and CB.parse(other) == [ROWS[0]]
          and "ax:prev-compare:begin" in other and CB.prev_sections(other) == [CB.PREV_HEADING.format(date=DATE)],
          other)
    crlf = CB.put("앞\r\n", ROWS, G1, date=DATE)
    check("CRLF 유지", "\n" not in crlf.replace("\r\n", "") and CB.parse(crlf) == ROWS)


def test_rejections():
    t = lambda rows: (f"<!-- ax:compare:begin v=1 goal={G1} -->\n| 대상 | 판정 | 근거 |\n|---|---|---|\n"
                      f"{rows}\n<!-- ax:compare:end -->")
    check("모르는 판정", _raises(lambda: CB.parse(t("| a | 틀림 | x |")), "모르는 판정"))
    check("근거 빈칸", _raises(lambda: CB.parse(t("| a | 맞음 |  |")), "근거"))
    check("대상 중복", _raises(lambda: CB.parse(t("| a | 맞음 | x |\n| a | 다름 | y |")), "겹친다"))
    check("항목 없음", _raises(lambda: CB.parse(t("")), "항목이 없다"))
    check("태그 한 쌍 아님", _raises(lambda: CB.parse(t("| a | 맞음 | x |") + "\n<!-- ax:compare:end -->"), "한 쌍"))
    check("골 표지 형식", _raises(lambda: CB.render(ROWS, "xyz"), "16진"))
    check("칸에 |", _raises(lambda: CB.render([CB.Row("a|b", CB.SAME, "x")], G1), "'|'"))
    broken = f"<!-- ax:compare:begin v=1 goal={G1} -->\n| 대상 |"
    check("깨진 영역은 덮지 않는다", _raises(lambda: CB.put(broken, ROWS, G1, date=DATE), "한 쌍"))


def _node_body(nl="\n") -> str:
    spec = SB.put("노드 설명\n\n<!-- ax:node v=1 root=7 type=작업 -->\n", "## 문제·맥락\n- 옛 골")
    plan = spec + (
        "\n## 플랜\n\n<!-- ax:plan:begin v=3 autonomy=0.5 -->\n| ID | 상태 | 목표 | 대상 | 단계 | 선행 | 검증 | 근거 |\n"
        "|---|---|---|---|---|---|---|---|\n| T1 | 완료 | 옛 목표 | a.py | — | — | 검사 | 커밋 abc |\n"
        "<!-- ax:plan:end -->\n")
    body = VB.put(plan, [VB.Verdict("a.py", "맞음", "rag:x")])
    return body.replace("\n", nl)


def test_archive():
    body = _node_body()
    out = CB.archive(body, date=DATE)
    check("옮긴 뒤 지금 영역 없음", SB.parse(out) is None and PB._region(out) is None and VB.parse(out) is None, out)
    check("이전 기준 절 하나", CB.prev_sections(out) == [CB.PREV_HEADING.format(date=DATE)])
    check("표지 ax:prev-*", all(f"ax:prev-{k}:begin" in out for k in ("spec", "plan", "verdict")))
    check("영역 밖 글 보존", out.startswith("노드 설명\n\n<!-- ax:node v=1 root=7 type=작업 -->"))
    back = CB._unprev(out[out.index(CB.PREV_HEADING.format(date=DATE)):])
    check("글자 그대로(표지만 되돌리면 원문 조각)", SB.HEADING in back and "옛 목표" in back and "rag:x" in back)
    check("제목 줄도 함께 옮김", out.count(SB.HEADING) == 1 and out.index(SB.HEADING) > out.index("## 이전 골 기준"))
    twice = CB.archive(SB.put(out, "## 문제·맥락\n- 새 골"), date="2026-12-21")
    check("두 번이면 절이 쌓임", CB.prev_sections(twice) == [CB.PREV_HEADING.format(date=DATE),
                                                    CB.PREV_HEADING.format(date="2026-12-21")], twice)
    check("두 번째도 지금 영역 없음", SB.parse(twice) is None)
    check("옮길 것 없으면 그대로", CB.archive("글만\n", date=DATE) == "글만\n")
    crlf = CB.archive(_node_body("\r\n"), date=DATE)
    check("CRLF 유지", "\n" not in crlf.replace("\r\n", "") and SB.parse(crlf) is None)
    check("#1351 CRLF 본문도 절 제목을 읽는다(\\r 없이)", CB.prev_sections(crlf) == [CB.PREV_HEADING.format(date=DATE)],
          CB.prev_sections(crlf))
    crlf2 = CB.archive(SB.put(crlf, "## 문제·맥락\r\n- 새 골"), date="2026-12-21")
    check("#1351 CRLF 두 번이면 절이 쌓임", CB.prev_sections(crlf2) == [CB.PREV_HEADING.format(date=DATE),
                                                              CB.PREV_HEADING.format(date="2026-12-21")],
          CB.prev_sections(crlf2))
    check("날짜 형식", _raises(lambda: CB.archive(body, date="12/20"), "YYYY-MM-DD"))
    bad = body + "\n<!-- ax:spec:end -->\n"
    check("표지 한 쌍 아니면 옮기지 않는다", _raises(lambda: CB.archive(bad, date=DATE), "한 쌍"))
    only = CB.archive(body, date=DATE, kinds=("verdict",))
    check("종류 골라 옮기기", VB.parse(only) is None and SB.parse(only) is not None)


def test_detach_1352():
    """`#1352` — 옛 영역을 첨부 내용으로 떼고 본문에는 한 줄."""
    for nl in ("\n", "\r\n"):
        tag = "CRLF" if nl == "\r\n" else "LF"
        body = _node_body(nl)
        regions = [body[s:e] for _, s, e in CB._regions(body, ("spec", "plan", "verdict"))]
        out, name, content = CB.detach(body, date=DATE)
        line = CB.ATTACH_LINE.format(date=DATE, name=name)
        check(f"{tag} 이름", name == f"이전골-{DATE}.md", name)
        check(f"{tag} 첨부 내용 = 원문 조각 그대로(표지 원래 이름)",
              content == (nl + nl).join(regions) + nl and "ax:prev-" not in content)
        check(f"{tag} 본문 지금 영역 없음",
              SB.parse(out) is None and PB._region(out) is None and VB.parse(out) is None, out)
        check(f"{tag} 본문 끝 한 줄", out.endswith(line + nl) and out.count(line) == 1, out[-120:])
        check(f"{tag} 본문에 prev 표지 0", "ax:prev-" not in out)
        check(f"{tag} 줄바꿈 유지", nl == "\n" or "\n" not in out.replace("\r\n", ""))
        check(f"{tag} 영역 밖 글 보존", out.startswith("노드 설명" + nl + nl + "<!-- ax:node v=1 root=7 type=작업 -->"))
        check(f"{tag} prev_sections 가 한 줄을 읽는다", CB.prev_sections(out) == [line], CB.prev_sections(out))
    check("옮길 것 없으면 빈 값", CB.detach("글만\n", date=DATE) == ("", "", ""))
    check("이름 겹치면 -2", CB.detach(_node_body(), date=DATE, taken=[f"이전골-{DATE}.md"])[1]
          == f"이전골-{DATE}-2.md")
    check("날짜 형식", _raises(lambda: CB.detach(_node_body(), date="12/20"), "YYYY-MM-DD"))


def test_detach_prev_1352():
    """`#1352` — 본문에 이미 옮겨진 「이전 골 기준」 절을 첨부 모양으로 바꾼다(#1346 일회 적용)."""
    for nl in ("\n", "\r\n"):
        tag = "CRLF" if nl == "\r\n" else "LF"
        body = _node_body(nl)
        regions = [body[s:e] for _, s, e in CB._regions(body, ("spec", "plan", "verdict"))]
        arch = CB.archive(body, date=DATE)
        out, name, content, date = CB.detach_prev(arch)
        line = CB.ATTACH_LINE.format(date=DATE, name=name)
        check(f"{tag} 날짜", date == DATE)
        check(f"{tag} 첨부 내용 = 옮기기 전 원문 조각", content == (nl + nl).join(regions) + nl,
              repr(content[:200]))
        check(f"{tag} 본문 prev 표지 0 · 옛 제목 0", "ax:prev-" not in out and "## 이전 골 기준" not in out)
        check(f"{tag} 한 줄", out.count(line) == 1 and CB.prev_sections(out) == [line])
        check(f"{tag} detach 와 같은 결과", (out, name, content) == CB.detach(body, date=DATE))
        after = arch + nl + "## 새 스펙" + nl
        out2, _, content2, _ = CB.detach_prev(after)
        check(f"{tag} 절 뒤 글 보존", "## 새 스펙" in out2 and content2 == content)
    check("절 없으면 빈 값", CB.detach_prev("글만\n") == ("", "", "", ""))
    two = CB.archive(SB.put(CB.archive(_node_body(), date=DATE), "## 문제·맥락\n- 새 골"), date="2026-12-21")
    first, n1, _, d1 = CB.detach_prev(two)
    check("두 절이면 맨 앞부터", d1 == DATE and "## 이전 골 기준 (골 재지정 2026-12-21)" in first)
    second, n2, _, d2 = CB.detach_prev(first, taken=[n1])
    check("이어서 두 번째", d2 == "2026-12-21" and "ax:prev-" not in second and len(CB.prev_sections(second)) == 2,
          CB.prev_sections(second))
    broken = "## 이전 골 기준 (골 재지정 2026-12-20)\n\n글만\n"
    check("표지 없는 절은 거절", _raises(lambda: CB.detach_prev(broken), "표지가 없다"))


def main() -> int:
    for fn in (test_rows, test_rejections, test_archive, test_detach_1352, test_detach_prev_1352):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_compare_block: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
