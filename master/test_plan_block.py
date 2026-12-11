"""플랜 영역(`#826` T1) 계약 테스트 — [중요] **영역 밖을 건드리지 않는가, 어긋난 형식을 거절하는가.**

실 Redmine 을 두드리지 않는다. 실제 #826 본문 왕복은 따로 잰다(되읽기만, 쓰기 없음).

실행: python3 master/test_plan_block.py   (순수 로직이라 venv 불필요)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import plan_block as PB    # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


HEAD = "## 목적\n\n사람이 쓴 스펙 *그대로*\n\n## 플랜\n\n범위: 파일럿\n\n"
TABLE = ("| ID | 상태 | 목표 | 대상 | 선행 | 검증 | 근거 |\n"
         "|---|---|---|---|---|---|---|\n"
         "| T1 | 완료 | 읽기 함수 | master/plan_block.py | — | 단위 검사 | abc1234 |\n"
         "| T2 | 대기 | 상태 전이 | 새 모듈 | T1 | 거절 검사 | |\n"
         "| T3 | 대기 | 진입점 | 새 모듈 | T1·T2 | 경우별 | |\n")
BODY = (HEAD + "<!-- ax:plan:begin v=1 -->\n" + TABLE + "<!-- ax:plan:end -->\n"
        + "\n## 꼬리\n\n뒤에 붙은 사람 글\n")


def _err(fn) -> str:
    try:
        fn()
    except PB.PlanError as e:
        return str(e)
    return ""


def test_parse_reads_tasks():
    plan = PB.parse(BODY)
    check("영역을 찾는다", plan is not None)
    check("태스크 셋", [t.id for t in plan.tasks] == ["T1", "T2", "T3"], str(plan))
    t3 = plan.task("T3")
    check("선행을 목록으로 읽는다", t3.deps == ["T1", "T2"], str(t3))
    check("선행 없음 표기는 빈 목록", plan.task("T1").deps == [])
    check("근거 칸", plan.task("T1").evidence == "abc1234")
    check("없는 ID 는 None", plan.task("T9") is None)


def test_no_region_is_none():
    check("영역이 없으면 None — 오류가 아니다", PB.parse("## 스펙만 있다\n") is None)
    check("빈 본문도 None", PB.parse("") is None)


def test_roundtrip_is_byte_identical():
    for nl in ("\n", "\r\n"):
        body = BODY.replace("\n", nl)
        out = PB.replace(body, PB.parse(body).tasks)
        check(f"읽고 그대로 쓰면 바이트가 같다 ({nl!r})", out == body, repr(out[-200:]))


def test_replace_keeps_outside_bytes():
    for nl in ("\n", "\r\n"):
        body = BODY.replace("\n", nl)
        plan = PB.parse(body)
        plan.task("T2").state = "작업중"
        out = PB.replace(body, plan.tasks)
        before, after = body.split("<!-- ax:plan:end -->")
        o_before, o_after = out.split("<!-- ax:plan:end -->")
        check(f"영역 앞은 그대로 ({nl!r})",
              o_before.split("<!-- ax:plan:begin v=1 -->")[0]
              == before.split("<!-- ax:plan:begin v=1 -->")[0])
        check(f"영역 뒤는 그대로 ({nl!r})", o_after == after)
        check(f"바뀐 상태가 들어간다 ({nl!r})", PB.parse(out).task("T2").state == "작업중")
        if nl == "\r\n":
            check("CRLF 본문에 LF 단독 줄을 섞지 않는다",
                  "\n" not in out.replace("\r\n", ""), repr(out))


def test_pipe_in_cell_roundtrips():
    plan = PB.parse(BODY)
    plan.task("T2").goal = "a | b 를 나눈다"
    out = PB.replace(BODY, plan.tasks)
    check("칸 안 | 는 이스케이프되어 왕복한다",
          PB.parse(out).task("T2").goal == "a | b 를 나눈다", out)


def test_newline_in_cell_is_refused():
    plan = PB.parse(BODY)
    plan.task("T2").goal = "두\n줄"
    check("칸 안 줄바꿈은 거절", "줄바꿈" in _err(lambda: PB.replace(BODY, plan.tasks)))


def test_bad_formats_are_refused():
    begin, end = "<!-- ax:plan:begin v=1 -->", "<!-- ax:plan:end -->"
    cases = {
        "시작 태그 둘": BODY + begin + "\n",
        "끝 태그만": "x\n" + end + "\n",
        "시작 태그만": "x\n" + begin + "\n" + TABLE,
        "끝이 앞": end + "\n" + begin + "\n" + TABLE,
        "모르는 버전": BODY.replace("v=1", "v=9"),
        "v2 태그에 v1 머리줄": BODY.replace("v=1", "v=2"),
        "머리줄 다름": BODY.replace("| 근거 |\n|---", "| 메모 |\n|---"),
        "구분줄 없음": BODY.replace("|---|---|---|---|---|---|---|\n", ""),
        "칸 수 다름": BODY.replace("| 거절 검사 | |", "| 거절 검사 |"),
        "모르는 상태": BODY.replace("| T2 | 대기 |", "| T2 | 진행 |"),
        "ID 중복": BODY.replace("| T3 | 대기 |", "| T2 | 대기 |"),
        "없는 선행": BODY.replace("| T1·T2 |", "| T1·T7 |"),
        "빈 ID": BODY.replace("| T3 | 대기 |", "|  | 대기 |"),
    }
    for name, body in cases.items():
        msg = _err(lambda b=body: PB.parse(b))
        check(f"{name} → 거절", bool(msg), "통과해 버렸다")


def test_replace_needs_region_append_needs_none():
    tasks = PB.parse(BODY).tasks
    check("영역 없는 본문의 replace 는 거절", "append" in _err(lambda: PB.replace("## 스펙\n", tasks)))
    check("영역 있는 본문의 append 는 거절", "replace" in _err(lambda: PB.append(BODY, tasks)))


def test_append_creates_region():
    for nl in ("\n", "\r\n"):
        spec = "## 스펙\n\n요구 한 줄\n".replace("\n", nl)
        out = PB.append(spec, PB.parse(BODY).tasks)
        check(f"앞 본문 보존 ({nl!r})", out.startswith(spec.rstrip("\r\n")))
        plan = PB.parse(out)
        check(f"붙인 영역을 다시 읽는다 ({nl!r})",
              plan is not None and [t.id for t in plan.tasks] == ["T1", "T2", "T3"])
        if nl == "\r\n":
            check("CRLF 본문에 붙여도 LF 단독 줄이 없다", "\n" not in out.replace("\r\n", ""))
    out = PB.append("", [PB.IssuePlanTask("T1", "대기", "목표")])
    check("빈 본문에도 붙인다", PB.parse(out).task("T1").goal == "목표", out)


TABLE_V2 = ("| ID | 상태 | 목표 | 대상 | 단계 | 선행 | 검증 | 근거 |\n"
            "|---|---|---|---|---|---|---|---|\n"
            "| T1 | 완료 | 클래스 추가 | Source/A.h | 4 | — | 빌드 | abc |\n"
            "| T2 | 대기 | 어셋 | — | 2·6 | T1 | 에디터 | |\n")
BODY_V2 = HEAD + "<!-- ax:plan:begin v=2 -->\n" + TABLE_V2 + "<!-- ax:plan:end -->\n"


def test_v2_reads_steps():
    plan = PB.parse(BODY_V2)
    check("v2 를 읽는다", plan is not None and plan.version == 2)
    check("단계를 숫자 목록으로", plan.task("T2").steps == [2, 6], str(plan.task("T2")))
    swapped = PB.parse(BODY_V2.replace("| 2·6 |", "| 6·2 |"))
    check("순서가 달라도 같은 집합 — 정렬해 읽는다", swapped.task("T2").steps == [2, 6])
    check("쓸 때는 정렬된 기준 형식", "| 2·6 |" in PB.replace(BODY_V2, swapped.tasks))
    check("단계 — 는 빈 목록", PB.parse(BODY_V2.replace("| 4 |", "| — |")).task("T1").steps == [])
    for bad in ("8", "0", "x", "4·9"):
        check(f"단계 {bad!r} 거절", bool(_err(lambda b=bad: PB.parse(BODY_V2.replace("| 4 |", f"| {b} |")))))


def test_v2_roundtrip_and_v1_untouched():
    for nl in ("\n", "\r\n"):
        body = BODY_V2.replace("\n", nl)
        check(f"v2 왕복 바이트 같음 ({nl!r})", PB.replace(body, PB.parse(body).tasks) == body)
    v1 = PB.parse(BODY)
    check("[중요] v1 본문은 단계 없이 고치면 v1 그대로", "v=1" in PB.replace(BODY, v1.tasks))
    v1.task("T2").steps = [4]
    out = PB.replace(BODY, v1.tasks)
    check("단계를 선언하면 v2 로 올린다", "<!-- ax:plan:begin v=2 -->" in out and "v=1" not in out, out)
    plan = PB.parse(out)
    check("올린 뒤 다시 읽힌다", plan.version == 2 and plan.task("T2").steps == [4])
    check("올려도 영역 밖은 그대로", out.split("<!-- ax:plan:begin")[0] == BODY.split("<!-- ax:plan:begin")[0]
          and out.split(PB.END_TAG)[1] == BODY.split(PB.END_TAG)[1])
    check("새 플랜은 v2 로 붙인다", "v=2" in PB.append("## 스펙\n", [PB.IssuePlanTask("T1", "대기", "x")]))


def test_render_v1_refuses_steps():
    check("v1 표에 단계를 쓰려 하면 거절",
          bool(_err(lambda: PB.render([PB.IssuePlanTask("T1", "대기", "x", steps=[4])], version=1))))
    check("1~7 밖 단계는 렌더 거절",
          bool(_err(lambda: PB.render([PB.IssuePlanTask("T1", "대기", "x", steps=[9])]))))


def test_render_refuses_unknown_state():
    check("모르는 상태는 쓰지 않는다",
          bool(_err(lambda: PB.render([PB.IssuePlanTask("T1", "진행", "x")]))))


def _raises(fn, needle: str) -> bool:
    try:
        fn()
    except PB.PlanError as e:
        return needle in str(e)
    return False


def test_v3_checklist_and_autonomy():
    """#963 T1 — 표지 autonomy 속성 · 체크리스트 표 · v2 호환."""
    spec = "## 스펙\r\n\r\n본문\r\n"
    tasks = [PB.IssuePlanTask("T1", "대기", "목표")]
    v2 = PB.append(spec, tasks)
    p2 = PB.parse(v2)
    check("v2 는 autonomy 기본 0.5 · 체크리스트 없음", p2.version == 2 and p2.autonomy == 0.5
          and p2.autonomy_raw is None and p2.checklist == [])
    check("v2 갱신은 v2 그대로(바이트)", PB.replace(v2, p2.tasks) == v2)
    cl = [PB.IssuePlanCheck("C1", "미확인", "제안 없는 plan_set 거절"), PB.IssuePlanCheck("C2", "충족", "회귀", "검사 rc 0")]
    v3 = PB.replace(v2, tasks, checklist=cl, autonomy=0.5)
    p3 = PB.parse(v3)
    check("체크리스트가 실리면 v3", p3.version == 3 and "<!-- ax:plan:begin v=3 autonomy=0.5 -->" in v3, v3)
    check("체크리스트 왕복", [(c.id, c.state, c.item, c.evidence) for c in p3.checklist]
          == [("C1", "미확인", "제안 없는 plan_set 거절", ""), ("C2", "충족", "회귀", "검사 rc 0")])
    check("CRLF 유지", "\n" not in v3.replace("\r\n", ""))
    check("v3 왕복 바이트", PB.replace(v3, p3.tasks) == v3)
    check("태스크만 바꿔도 체크리스트·자율성 유지", PB.parse(PB.replace(v3, [PB.IssuePlanTask("T1", "작업중", "목표")])).checklist == p3.checklist)
    v3b = PB.replace(v3, p3.tasks, autonomy=0.8)
    check("자율성만 바꾸면 표지만 바뀐다", PB.parse(v3b).autonomy == 0.8 and "autonomy=0.8" in v3b
          and v3b.split("-->", 1)[1] == v3.split("-->", 1)[1])
    fresh = PB.append(spec, tasks, checklist=cl[:1], autonomy=0.25)
    check("append 로 v3 생성", PB.parse(fresh).version == 3 and PB.parse(fresh).autonomy == 0.25)
    check("체크리스트 없이 autonomy 만 있어도 v3", PB.parse(PB.append(spec, tasks, autonomy=0.5)).version == 3)
    check("플랜 시작 위치 판정은 속성이 있어도 그대로", PB.BEGIN_RE.search(v3).group(1) == "3")
    for label, val in (("1 초과", 1.5), ("음수", -0.1), ("문자", "high")):
        check(f"autonomy {label} 거절", _raises(lambda v=val: PB.replace(v3, tasks, autonomy=v), "autonomy"))
    bad = v3.replace("autonomy=0.5", "speed=1")
    check("모르는 표지 속성 거절", _raises(lambda: PB.parse(bad), "모르는 플랜 표지 속성"))
    check("v2 에 속성 거절", _raises(lambda: PB.parse(v2.replace("v=2 -->", "v=2 autonomy=0.5 -->")), "v3 부터"))
    check("체크리스트 상태 오류 거절", _raises(lambda: PB.parse(v3.replace("| C1 | 미확인 |", "| C1 | 끝 |")), "체크리스트 상태"))
    check("체크리스트 ID 형식 거절", _raises(lambda: PB.parse(v3.replace("| C2 |", "| X2 |")), "C<숫자>"))
    check("체크리스트 ID 중복 거절", _raises(lambda: PB.parse(v3.replace("| C2 |", "| C1 |")), "겹친다"))
    check("빈 항목 거절", _raises(lambda: PB.replace(v3, tasks, checklist=[PB.IssuePlanCheck("C1", "미확인", " ")]), "항목이 비었다"))
    check("태스크 ID 에 C<숫자> 거절", _raises(lambda: PB.append(spec, [PB.IssuePlanTask("C1", "대기", "x")]), "체크리스트 ID"))


def test_region_doc_names_real_helper_970():
    """`#970` D7 (R407-1·R396-1) — `_region` 독스트링이 가리키는 속성 함수가 실제로 있다."""
    import re as _re
    names = _re.findall(r"`(_\w+)`", PB._region.__doc__ or "")
    check("D7 독스트링이 가리키는 함수가 모두 있다", names and all(hasattr(PB, n) for n in names), str(names))


def test_lightweight_plan_1198():
    """#1198 T1 — 경량 표지는 승인 질문 ID 이고, 표는 구현·검증·마감 순서와 JSON 범위를 지켜야 읽힌다."""
    import json
    paths, checks = ["master/a.py"], [["python3", "-c", "print('a|b')"]]
    tasks = [PB.IssuePlanTask("T1", "대기", "구현", json.dumps(paths), [], ""),
             PB.IssuePlanTask("T2", "대기", "검증", "", ["T1"], json.dumps(checks)),
             PB.IssuePlanTask("T3", "대기", "마감", "", ["T2"], "")]
    body = PB.append(HEAD, tasks, lightweight="0123456789ab")
    plan = PB.parse(body)
    check("경량 표지 v3", "v=3 lightweight=0123456789ab" in body and plan.lightweight_approval == "0123456789ab", body)
    check("범위 왕복(파이프 포함)", PB.lightweight_scope(plan) == {"paths": paths, "checks": checks})
    moved = PB.replace(body, [tasks[0], tasks[1], PB.IssuePlanTask("T3", "대기", "마감 정리", "", ["T2"], "")])
    check("replace 가 표지를 지킨다", PB.parse(moved).lightweight_approval == "0123456789ab")
    check("ID 아닌 표지 거절", "승인 질문 ID" in _err(lambda: PB.append(HEAD, tasks, lightweight="xyz")))
    check("순서 어긋난 경량 표 거절", "구현·검증·마감" in _err(lambda: PB.parse(PB.append(HEAD, tasks[:2],
                                                                                lightweight="0123456789ab"))))
    bad = [PB.IssuePlanTask("T1", "대기", "구현", "master/a.py", [], "")] + tasks[1:]
    check("JSON 아닌 범위 거절", "읽을 수 없다" in _err(lambda: PB.parse(PB.append(HEAD, bad, lightweight="0123456789ab"))))
    for name, p, c in (("상위 경로", ["../x"], checks), ("절대 경로", ["/etc/x"], checks), ("중복", ["a", "a"], checks),
                       ("빈 검사", paths, []), ("문자열 검사", paths, ["python3 x"])):
        check(f"범위 형식 거절: {name}", _err(lambda: PB.validate_lightweight_scope(p, c)) != "")


def main() -> int:
    for fn in (test_parse_reads_tasks, test_region_doc_names_real_helper_970,
               test_no_region_is_none,
               test_roundtrip_is_byte_identical,
               test_replace_keeps_outside_bytes,
               test_pipe_in_cell_roundtrips,
               test_newline_in_cell_is_refused,
               test_bad_formats_are_refused,
               test_replace_needs_region_append_needs_none,
               test_append_creates_region,
               test_v2_reads_steps,
               test_v2_roundtrip_and_v1_untouched,
               test_render_v1_refuses_steps,
               test_render_refuses_unknown_state,
               test_v3_checklist_and_autonomy,
               test_lightweight_plan_1198):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_plan_block: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
