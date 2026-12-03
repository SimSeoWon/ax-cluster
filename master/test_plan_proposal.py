"""플랜 제안 → 동의 → 등록(`#963` T2) 계약 테스트 — [중요] **제안하지 않은 표는 등록되지 않는가.**

실행: .venv/bin/python master/test_plan_proposal.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import plan_block as PB            # noqa: E402
from master import plan_proposal as PP         # noqa: E402
from master import plan_tools as PT            # noqa: E402
from master import testkit_issue as TK         # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


TASKS = [{"id": "T1", "goal": "읽기", "target": "a.py", "check": "단위"},
         {"id": "T2", "goal": "쓰기", "deps": "T1", "check": "왕복"}]


def _err(fn) -> str:
    try:
        fn()
    except PB.PlanError as e:
        return str(e)
    return ""


def _set(iss, tasks=TASKS, answer="동의"):
    return PT.set_plan(1, tasks, "등록", user_answer=answer, getter=iss.get, updater=iss.update)


def test_propose_records_note():
    iss = TK.FakeIssue(TK.spec_body())
    out = TK.propose(iss, 1, TASKS, checklist=["제안 없는 등록 거절", {"item": "마감 경로 멈춤"}])
    check("응답", out["ok"] and out["tasks"] == ["T1", "T2"] and out["checklist"] == ["C1", "C2"]
          and out["autonomy"] == 0.5, str(out))
    note = iss.notes[-1]
    check("표지·요약", note.startswith(PP.MARK) and "태스크 2 · 체크리스트 2 · 자율성 0.5" in note, note[:120])
    prop = PP.latest(iss.journals)
    check("JSON 왕복 — 선행 문자열도 목록으로", prop["tasks"][1]["deps"] == ["T1"]
          and prop["checklist"][1] == {"id": "C2", "item": "마감 경로 멈춤"}, str(prop))
    check("본문은 안 바꾼다(제안은 노트뿐)", PB.parse(iss.body) is None)


def test_propose_refusals():
    bare = TK.FakeIssue(TK.BARE)
    check("스펙 영역 없음 거절", "스펙 영역이 없다" in _err(lambda: TK.propose(bare, 1, TASKS)))
    iss = TK.FakeIssue(TK.spec_body())
    check("why 빈칸 거절", "why" in _err(lambda: PP.propose(1, TASKS, [], " ", getter=iss.get, noter=iss.note)))
    check("상태 실음 거절", "전이 도구로만" in _err(lambda: TK.propose(iss, 1, [{"id": "T1", "goal": "g", "state": "완료"}])))
    check("없는 선행 거절(형식 판정)", "선행" in _err(lambda: TK.propose(iss, 1, [{"id": "T1", "goal": "g", "deps": ["T9"]}])))
    check("빈 체크리스트 항목 거절", "비었다" in _err(lambda: TK.propose(iss, 1, TASKS, checklist=["  "])))
    check("자율성 범위 밖 거절", "autonomy" in _err(lambda: TK.propose(iss, 1, TASKS, autonomy=2)))
    check("거절은 노트를 안 쓴다", iss.journals == [])


def test_propose_carries_diagnostics():
    iss = TK.FakeIssue(TK.spec_body())
    asked = []

    def diagnose(project, targets):
        asked.append((project, targets))
        return {"summary": "대상 1개 중 0개", "ask": "검사할까요?"}

    def propose(fn):
        return PP.propose(1, TASKS, [], "근거", getter=iss.get, noter=iss.note, project="AX", diagnose=fn)

    out = propose(diagnose)
    check("진단을 응답에 싣는다", out["diagnostics"]["ask"] == "검사할까요?", str(out))
    check("프로젝트·대상 칸을 넘긴다", asked == [("AX", ["a.py", ""])], str(asked))
    check("물을 것이 없으면 키가 없다", "diagnostics" not in propose(lambda *_: None))

    def boom(*_):
        raise ValueError("깨진 DB")

    before = len(iss.journals)
    out = propose(boom)
    check("조회 실패해도 제안은 된다", out["ok"] and len(iss.journals) == before + 1, str(out))
    check("실패 사유가 보인다", "깨진 DB" in out["diagnostics"]["error"], str(out))
    out = PP.propose(1, TASKS, [], "근거", getter=iss.get, noter=iss.note)
    check("대역 호출은 운영 진단을 읽지 않는다", "diagnostics" not in out and len(out["log"]) == 1, str(out))


def test_set_requires_proposal_and_consent():
    iss = TK.FakeIssue(TK.spec_body())
    check("제안 없음 거절", "플랜 제안이 없다" in _err(lambda: _set(iss)))
    TK.propose(iss, 1, TASKS, checklist=["c"])
    check("사용자 답 빈칸 거절", "사용자 답이 비었다" in _err(lambda: _set(iss, answer=" ")))
    other = TASKS[:1]
    check("제안과 다른 목록 거절", "최신 제안과 다른 목록" in _err(lambda: _set(iss, tasks=other)))
    changed = [dict(TASKS[0], goal="읽기(바꿈)"), TASKS[1]]
    msg = _err(lambda: _set(iss, tasks=changed))
    check("내용이 다른 태스크를 짚는다", "처음 다른 태스크 T1" in msg, msg)
    check("거절은 본문을 안 바꾼다", PB.parse(iss.body) is None)
    out = _set(iss)
    plan = PB.parse(iss.body)
    check("제안대로 등록", out["ok"] and out["created"] and plan.version == 3
          and [c.item for c in plan.checklist] == ["c"] and plan.autonomy == 0.5, str(plan))
    check("노트에 동의 원문", "사용자 동의: 동의" in iss.notes[-1])


def test_latest_proposal_wins():
    iss = TK.FakeIssue(TK.spec_body())
    TK.propose(iss, 1, TASKS)
    TK.propose(iss, 1, TASKS[:1], checklist=["두 번째"], autonomy=0.8)
    check("옛 제안 목록은 거절", "최신 제안과 다른 목록" in _err(lambda: _set(iss)))
    _set(iss, tasks=TASKS[:1])
    plan = PB.parse(iss.body)
    check("최신 제안 기준 등록", [t.id for t in plan.tasks] == ["T1"] and plan.autonomy == 0.8
          and plan.checklist[0].item == "두 번째", str(plan))


def test_edit_after_flow_needs_new_proposal_and_keeps_states():
    iss = TK.issue_with_plan(TASKS, checklist=["c1"])
    PT.transition(1, "T1", "작업중", getter=iss.get, updater=iss.update)
    more = TASKS + [{"id": "T3", "goal": "더"}]
    check("제안 흐름 일감의 편집도 제안 필요", "최신 제안과 다른 목록" in _err(lambda: _set(iss, tasks=more)))
    TK.register(iss, 1, more, checklist=["c1", "c2"])
    plan = PB.parse(iss.body)
    check("편집 뒤 상태 보존", plan.task("T1").state == "작업중" and plan.task("T3").state == "대기")
    check("체크리스트 갱신(C2 추가 · C1 유지)", [(c.id, c.state) for c in plan.checklist]
          == [("C1", "미확인"), ("C2", "미확인")], str(plan.checklist))


def test_legacy_plan_edit_unchanged():
    legacy = TK.FakeIssue(PB.append(TK.BARE, [PB.IssuePlanTask("T1", "대기", "옛 목표")]))
    out = PT.set_plan(1, [{"id": "T1", "goal": "옛 목표(고침)"}], "옛 편집", getter=legacy.get, updater=legacy.update)
    plan = PB.parse(legacy.body)
    check("제안 노트 없는 옛 플랜 편집은 지금처럼", out["ok"] and plan.version == 2 and plan.task("T1").goal
          == "옛 목표(고침)", str(out))


def test_broken_latest_proposal():
    iss = TK.FakeIssue(TK.spec_body(), notes=[PP.MARK + "\n깨진 제안\n```json\n{oops\n```"])
    check("깨진 최신 제안 거절", "JSON 이 깨졌다" in _err(lambda: _set(iss)))


def test_proposal_missing_keys_is_broken():
    """`#969` ③ (R398-3) — JSON 은 객체인데 필수 키가 빠진 제안은 깨진 제안이다(종전: KeyError)."""
    import json
    for missing in ("tasks", "checklist", "autonomy"):
        data = {"tasks": [], "checklist": [], "autonomy": 0.5}
        del data[missing]
        iss = TK.FakeIssue(TK.spec_body(), notes=[PP.MARK + "\n키 빠진 제안\n```json\n" + json.dumps(data) + "\n```"])
        try:
            msg = _err(lambda: _set(iss))
        except Exception as e:                               # noqa: BLE001
            msg = f"예외 {type(e).__name__}: {e}"
        check(f"③ {missing} 누락 → 깨진 제안으로 거절", "깨졌다" in msg, msg)


def test_blank_checklist_id_falls_back_970():
    """`#970` D10 (R407-5·R398-4) — 공백 id 의 체크리스트 항목은 기본 id(C<n>)를 받는다(종전: 빈 id)."""
    got = PP.normalize_checklist([{"id": "   ", "item": "검사"}, {"item": "둘째"}])
    check("D10 공백 id → C1", got[0]["id"] == "C1" and got[1]["id"] == "C2", str(got))


def test_change_autonomy_replans_waiting_only():
    """#963 T5 — 값 변경 이력 노트 + 대기 태스크만 재제안 · 시작된 태스크·체크리스트 보존 · 등록은 동의 뒤."""
    three = TASKS + [{"id": "T3", "goal": "마무리", "deps": ["T2"]}]
    iss = TK.issue_with_plan(three, checklist=["c1"])
    PT.transition(1, "T1", "작업중", getter=iss.get, updater=iss.update)
    PT.transition(1, "T1", "완료", "커밋 abc1234", getter=iss.get, updater=iss.update)
    PT.transition(1, "C1", "충족", "검사 rc 0 통과", getter=iss.get, updater=iss.update)
    chg = lambda v, tasks=None, why="더 큰 단위로": PP.change_autonomy(  # noqa: E731
        1, v, why, tasks=tasks, getter=iss.get, noter=iss.note)
    regroup = [{"id": "T4", "goal": "쓰기와 마무리를 한 번에", "deps": ["T1"], "check": "왕복"}]
    out = chg(0.8, regroup)
    check("응답", out["ok"] and out["autonomy"] == {"from": 0.5, "to": 0.8} and out["kept"] == ["T1"]
          and out["replanned"] == ["T4"], str(out))
    check("이력 노트", iss.notes[-2].startswith(PP.AUTONOMY_MARK) and "0.5 → 0.8" in iss.notes[-2], iss.notes[-2][:120])
    prop = PP.latest(iss.journals)
    check("재제안 = 시작된 T1 + 새 대기 T4 · 체크리스트 그대로 · 0.8", [t["id"] for t in prop["tasks"]] == ["T1", "T4"]
          and prop["checklist"] == [{"id": "C1", "item": "c1"}] and prop["autonomy"] == 0.8, str(prop))
    plan = PB.parse(iss.body)
    check("등록 전 본문은 그대로(0.5 · T2·T3 대기)", plan.autonomy == 0.5 and [t.id for t in plan.tasks] == ["T1", "T2", "T3"])
    check("동의 없이 등록 거절", "사용자 답이 비었다" in _err(lambda: _set(iss, tasks=prop["tasks"], answer="")))
    _set(iss, tasks=prop["tasks"])
    plan = PB.parse(iss.body)
    check("동의 뒤 등록 — 0.8 · T1 완료·근거 보존 · C1 충족 보존", plan.autonomy == 0.8
          and [(t.id, t.state) for t in plan.tasks] == [("T1", "완료"), ("T4", "대기")]
          and plan.task("T1").evidence == "커밋 abc1234" and plan.check("C1").state == "충족", str(plan))
    out = chg(0.3)
    check("tasks 생략 → 지금 대기 태스크 그대로 재제안", out["replanned"] == ["T4"] and PP.latest(iss.journals)["autonomy"] == 0.3)
    check("범위 밖 값 거절", "autonomy" in _err(lambda: chg(1.2)))
    check("시작된 ID 재사용 거절", "시작된 태스크 ID" in _err(lambda: chg(0.5, [{"id": "T1", "goal": "x"}])))
    check("why 빈칸 거절", "why" in _err(lambda: chg(0.5, why=" ")))
    check("플랜 없는 일감 거절", "플랜 영역이 없다" in _err(lambda: PP.change_autonomy(
        1, 0.5, "x", getter=TK.FakeIssue(TK.spec_body()).get, noter=iss.note)))


def main() -> int:
    for fn in (test_propose_records_note, test_propose_refusals, test_propose_carries_diagnostics,
               test_set_requires_proposal_and_consent,
               test_latest_proposal_wins, test_edit_after_flow_needs_new_proposal_and_keeps_states,
               test_legacy_plan_edit_unchanged, test_broken_latest_proposal, test_proposal_missing_keys_is_broken, test_blank_checklist_id_falls_back_970,
               test_change_autonomy_replans_waiting_only):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_plan_proposal: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
