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


def _diag(*units):
    return lambda *_: {"summary": "대상", "files": [{"path": "a.py", "findings": [
        {"unit": u, "say": f"{u or 'a.py'} 의심 [0.7]"} for u in units]}]}


def _diag_h(*pairs):
    """`#1283` — (unit, label) 쌍의 의심 진단."""
    return lambda *_: {"summary": "대상", "files": [{"path": "a.py", "findings": [
        {"unit": u, "label": h, "say": f"{u} 의심 [0.7]"} for u, h in pairs]}]}


def test_linked_h_not_strategy_1283():
    """`#1283` — 이 일감에 연결된 H 는 전략 질문에서 빠지고, 진단에는 표시로 남는다. 읽기 실패면 지금처럼 묻는다."""
    def run(diag, linked):
        iss = TK.FakeIssue(TK.spec_body())
        out = PP.propose(1, TASKS, ["c"], "근거", getter=iss.get, noter=iss.note, diagnose=diag, linked=linked)
        return out, iss
    seen = []

    def own(project, issue_id):
        seen.append(issue_id)
        return ["H8"]
    out, iss = run(_diag_h(("Big", "H8")), own)
    d = out["diagnostics"]
    check("#1283 연결 H 만 → 전략 질문 없음", "strategy_ask" not in d and seen == [1], str(d))
    f = d["files"][0]["findings"][0]
    check("#1283 진단에 own 표시·안내", f.get("own") is True and "이 일감이 고치는 H" in f.get("note", ""), str(f))
    check("#1283 연결 H 만이면 전략 없이 등록", _set(iss)["ok"])
    out, _ = run(_diag_h(("Big", "H8"), ("Other", "H9")), own)
    ask = out["diagnostics"].get("strategy_ask", "")
    check("#1283 다른 H 는 그대로 묻는다", "Other 의심" in ask and "Big 의심" not in ask, ask)
    out, _ = run(_diag_h(("Big", "H8")), lambda *_: 1 / 0)
    d = out["diagnostics"]
    check("#1283 연결 읽기 실패 → 지금처럼 묻고 사유", "Big 의심" in d.get("strategy_ask", "")
          and "연결 H 를 읽지 못해" in d.get("linked_error", ""), str(d))
    out, _ = run(_diag_h(("Big", "H8")), None)
    check("#1283 대역에서 linked 없으면 묻는다", "Big 의심" in out["diagnostics"].get("strategy_ask", ""))


def test_strategy_required_for_suspects():
    """#1107·#1111 — 의심 기록이 있으면 고른 전략이 있어야 등록되고, 체크리스트에 남는다."""
    iss = TK.FakeIssue(TK.spec_body())
    bad = _diag("", "Big")

    def propose(strategy=None, tasks=TASKS, diagnose=bad, checklist=("c",)):
        return PP.propose(1, tasks, list(checklist), "근거", getter=iss.get, noter=iss.note, diagnose=diagnose,
                          strategy=strategy)

    def pick(choice, **kw):
        return {"choice": choice, "why": "이유 | 하나", "how": "반영", **kw}

    for name, fn in (("의심 없음", _diag()), ("조회 실패", lambda *_: 1 / 0), ("규칙 없음", lambda *_: None)):
        one = TK.FakeIssue(TK.spec_body())
        out = PP.propose(1, TASKS, [], "근거", getter=one.get, noter=one.note, diagnose=fn)
        check(f"{name}이면 전략 없이 등록", "strategy_ask" not in out.get("diagnostics", {}) and _set(one)["ok"], str(out))

    out = propose()
    check("의심이면 전략을 묻는다", "a.py 의심 [0.7]" in out["diagnostics"]["strategy_ask"]
          and all(s in out["diagnostics"]["strategy_ask"] for s in PP.STRATEGIES), str(out))
    check("전략 없는 등록 거절", "전략이 없다" in _err(lambda: _set(iss)))
    before = len(iss.journals)
    check("모르는 전략 거절", "모르는 전략" in _err(lambda: propose(pick("전면 재작성"))))
    check("이유 없는 전략 거절", "why" in _err(lambda: propose({"choice": "국소 개선", "how": "x"})))
    check("반영 내용 없는 전략 거절", "how" in _err(lambda: propose({"choice": "국소 개선", "why": "x"})))
    first = PP.FIRST
    check("선행 개선은 태스크를 적는다", "strategy.tasks" in _err(lambda: propose(pick(first))))
    check("선행 개선만 있는 플랜 거절", "strategy.tasks" in _err(lambda: propose(pick(first, tasks=["T1", "T2"]))))
    check("원래 작업이 앞서면 거절", "선행이 맞지" in _err(lambda: propose(pick(first, tasks=["T2"]))))
    loose = [TASKS[0], {"id": "T2", "goal": "쓰기"}]
    check("순서가 없으면 거절", "선행이 맞지" in _err(lambda: propose(pick(first, tasks=["T1"]), loose)))
    chain = TASKS + [{"id": "T3", "goal": "끝", "deps": ["T2"]}]
    check("거절은 노트를 안 쓴다", len(iss.journals) == before)
    check("간접 선행도 인정", propose(pick(first, tasks=["T1"]), chain)["ok"])

    for choice in PP.STRATEGIES:
        one = TK.FakeIssue(TK.spec_body())
        PP.propose(1, TASKS, ["c"], "근거", getter=one.get, noter=one.note, diagnose=bad,
                   strategy=pick(choice, tasks=["T1"]))
        _set(one)
        c = PB.parse(one.body).checklist
        check(f"{choice} — 본문 체크리스트에 남는다", [x.id for x in c] == ["C0", "C1"] and choice in c[0].item
              and "이유 | 하나" in c[0].item, str(c))


def test_strategy_ask_carries_notes_1132():
    """#1132 — 묻는 글은 「say — note」, 전략 비교 키는 say 그대로(같은 의심이면 다시 묻지 않는다)."""
    iss = TK.FakeIssue(TK.spec_body())

    def propose(*, note="모델의 예측 — 확정 아님, 확정은 사람만", strategy=None):
        def diagnose(*_):
            accepted = {"unit": "", "say": "H1 a.py 의 코드베이스가 망가졌다 [0.8]",
                        "note": "확정 오염 코드 — 패턴을 따라 쓰지 말 것"}
            suspected = {"unit": "Big", "say": "Big 의 코드베이스가 망가진 것으로 의심 [0.7]"}
            if note is not None:
                suspected["note"] = note
            return {"summary": "대상", "files": [{"path": "a.py", "findings": [accepted, suspected]}]}

        return PP.propose(1, TASKS, [], "근거", getter=iss.get, noter=iss.note, diagnose=diagnose, strategy=strategy)

    out = propose()
    ask = out["diagnostics"]["strategy_ask"]
    check("확정 항목에 모방 금지", "망가졌다 [0.8] — 확정 오염 코드 — 패턴을 따라 쓰지 말 것" in ask, ask)
    check("의심 항목에 예측 표지", "의심 [0.7] — 모델의 예측 — 확정 아님, 확정은 사람만" in ask, ask)
    pick = {"choice": "국소 개선", "why": "이유", "how": "반영"}
    propose(strategy=pick)
    for label, note in (("note 변경", "변경한 안내 문구"), ("note 생략", None)):
        again = propose(note=note)
        check(f"같은 의심이면 다시 묻지 않는다({label})", "strategy_ask" not in again["diagnostics"], str(again))
        check(f"고른 전략을 유지한다({label})", PP.latest(iss.journals).get("strategy") == pick)
    check("전략 있으면 등록", _set(iss)["ok"])


def test_strategy_carries_over():
    iss = TK.FakeIssue(TK.spec_body())
    bad = _diag("")

    def propose(diagnose=bad, **kw):
        return PP.propose(1, TASKS, ["c"], "근거", getter=iss.get, noter=iss.note, diagnose=diagnose, **kw)

    propose(strategy={"choice": "국소 개선", "why": "w", "how": "h"})
    _set(iss)
    check("같은 의심이면 다시 묻지 않는다", "strategy_ask" not in propose()["diagnostics"])
    PP.change_autonomy(1, 0.8, "더 크게", getter=iss.get, noter=iss.note)
    prop = PP.latest(iss.journals)
    check("자율성 재플랜도 전략을 지킨다", prop["strategy"]["choice"] == "국소 개선" and prop["suspected"]
          and [c["id"] for c in prop["checklist"]] == ["C0", "C1"], str(prop))
    out = propose(_diag("", "Big"))
    check("새 의심이 생기면 다시 묻는다", "Big" in out["diagnostics"]["strategy_ask"])
    PP.change_autonomy(1, 0.6, "다시", getter=iss.get, noter=iss.note)
    check("자율성 변경으로 전략 선택을 건너뛰지 못한다", "전략이 없다" in _err(lambda: _set(iss)))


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


def test_diag_mismatch_stops_proposal_1167():
    """#1167 R663-2·R663-3 — 진단 오입력은 부분 상태를 남기지 않고 제안을 멈춘다(쓰기 0). 정상·조회 실패는 그대로."""
    def run(findings, files=None):
        iss = TK.FakeIssue(TK.spec_body())
        before = len(iss.journals)
        diag = {"summary": "s", "files": files if files is not None else [{"path": "a.py", "findings": findings}]}
        msg = _err(lambda: PP.propose(1, TASKS, [], "근거", getter=iss.get, noter=iss.note, diagnose=lambda *_: diag))
        return msg, len(iss.journals) - before

    ok = {"unit": "U", "say": "U 의심 [0.7]"}
    for name, findings, files, want in (
            ("note 비문자열", [{**ok, "note": 3}], None, "note 칸"),
            ("say 비문자열", [{"unit": "U", "say": None}], None, "say 칸"),
            ("unit 비문자열", [{"unit": 1, "say": "x"}], None, "unit 칸"),
            ("항목이 사전 아님", ["U 의심"], None, "사전이 아니다"),
            ("같은 파일·단위 중복", [ok, dict(ok)], None, "중복"),
            ("files 가 목록 아님", None, "a.py", "files 가 목록이 아니다"),
            ("파일 항목 형식", None, [{"path": "a.py"}], "findings")):
        msg, wrote = run(findings, files)
        check(f"#1167 {name} → 제안 거절·쓰기 0", want in msg and "#1167" in msg and wrote == 0, f"{msg!r} wrote={wrote}")
    msg, _ = run([{**ok, "note": 3}])
    check("#1167 사유에 파일·단위가 실린다", "a.py U" in msg, msg)
    iss = TK.FakeIssue(TK.spec_body())
    out = PP.propose(1, TASKS, [], "근거", getter=iss.get, noter=iss.note,
                     diagnose=lambda *_: {"summary": "s", "files": [{"path": "a.py", "findings": [
                         {**ok, "note": None}, {"unit": "V", "say": "V 의심 [0.6]", "note": "예측"}]}]})
    ask = out["diagnostics"]["strategy_ask"]
    check("#1167 정상(note None·문자열)은 그대로 묻는다", ask.startswith("U 의심 [0.7] · V 의심 [0.6] — 예측"), ask)


def test_static_notice_does_not_ask_strategy_1211():
    """#1211 — 정적 의심(static)만 있는 진단은 보이되 전략을 묻지 않고 등록을 막지 않는다."""
    iss = TK.FakeIssue(TK.spec_body())
    static = {"summary": "정적 1차 의심 1개 (대상 1개 중)", "note": "LLM 없는 1차 선별 — 확정 아님, 상세 검사 권함",
              "files": [{"path": "a.py", "score": 6.0, "revision": "abc", "stale": False,
                         "signals": [{"signal": "S2", "label": "불필요 주석", "score": 1.0, "detail": "x"}]}]}

    def fn(*_):
        return {"summary": "대상 1개 중 0개 검사 기록 있음 · 의심 0", "files": [], "need_check": ["a.py"],
                "static": static, "ask": "검사 기록이 없거나 검사 뒤 바뀐 파일 1개: a.py (정적 의심) — 검사할까요?"}

    out = PP.propose(1, TASKS, [], "근거", getter=iss.get, noter=iss.note, diagnose=fn)
    diag = out.get("diagnostics", {})
    check("정적 의심은 진단에 실린다", diag.get("static") == static, str(out))
    check("정적 의심만으로 전략을 묻지 않는다", "strategy_ask" not in diag, str(out))
    check("정적 의심만으로 등록이 막히지 않는다", _set(iss)["ok"])


DEFER_SPEC = ("### 문제\n\n맥락 — 플랜에서 볼 것(문제 절이라 대상 아님)\n\n### 열린 결정\n\n"
              "- 워커 도구 입출력과 재시도 계약은 구현 플랜에서 확인한다.\n"
              "- 없음. 구현 세부는 플랜에서 구체화한다.\n"
              "- 받아들인 트레이드오프: 속도를 받고 플랜에서 단순함을 얻는다.\n"
              "- 결과를 보고 사용자가 정한다.\n"
              "- 정확한 문구는 구현 태스크에서 보이고 동의받는다.\n")


def test_deferred_lines_1056():
    """#1056 — 열린 결정 절의 미룬 줄만 센다: 「없음」 시작·트레이드오프·결과 뒤 결정·다른 절은 빠진다."""
    from master import spec_block as SB
    got = SB.deferred_decisions(DEFER_SPEC)
    check("미룬 줄 둘(플랜으로 미룸 · 묻는 자리 적힘)", got == ["워커 도구 입출력과 재시도 계약은 구현 플랜에서 확인한다.",
                                               "정확한 문구는 구현 태스크에서 보이고 동의받는다."], str(got))
    check("열린 결정 절이 없으면 빈 목록", SB.deferred_decisions("### 문제\n\n플랜에서 정한다") == [])
    check("「없음」만 있으면 빈 목록", SB.deferred_decisions("### 열린 결정\n\n없음") == [])
    check("CRLF 본문에서도 같다", PP.deferred(TK.spec_body(content=DEFER_SPEC).replace("\n", "\r\n")) == got)


def test_open_decisions_gate_1056():
    """#1056 — 미룬 줄마다 처리 지정이 없으면 새 플랜 등록을 거절(쓰기 0), 지정하면 등록된다."""
    iss = TK.FakeIssue(TK.spec_body(content=DEFER_SPEC))
    prop = lambda **kw: PP.propose(1, TASKS, ["c"], "근거", getter=iss.get, noter=iss.note, **kw)  # noqa: E731
    out = prop()
    ask = out.get("open_decisions_ask") or {}
    check("지정 없이 제안 → 묻기 목록 D1·D2", [i["id"] for i in ask.get("items", [])] == ["D1", "D2"], str(out))
    check("제안 노트는 남고 미지정 표시", "처리 미지정(등록 거절 대상)" in iss.notes[-1])
    before = iss.body
    msg = _err(lambda: _set(iss))
    check("등록 거절 — D1·D2 를 짚는다", "처리 지정 없는 미룬 결정 2건(D1, D2)" in msg, msg)
    check("거절은 본문을 안 바꾼다", iss.body == before)
    prop(open_decisions=[{"id": "D1", "how": "plan", "answer": "파일 입출력 · 재시도 1회"}])
    msg = _err(lambda: _set(iss))
    check("일부만 지정하면 남은 D2 로 거절", "1건(D2)" in msg, msg)
    for bad, want in ((["x"], "객체"), ([{"id": "D9", "how": "plan", "answer": "a"}], "모르는 미룬 결정 D9"),
                      ([{"id": "D1", "how": "plan"}], "answer"), ([{"id": "D1", "how": "task", "task": "T7"}], "T7"),
                      ([{"id": "D1", "how": "later"}], "how 는"), ("D1", "목록"),
                      ([{"id": "D1", "how": "plan", "answer": "a"}, {"id": "d1", "how": "task", "task": "T1"}], "두 번")):
        check(f"오입력 거절 — {want}", want in _err(lambda bad=bad: prop(open_decisions=bad)))
    out = prop(open_decisions=[{"id": "d1", "how": "plan", "answer": "파일 입출력 · 재시도 1회"},
                               {"id": "D2", "how": "task", "task": "t2"}])
    check("다 지정하면 묻지 않는다", "open_decisions_ask" not in out and any("지정 2 · 미지정 0" in x for x in out["log"]),
          str(out))
    check("노트에 처리가 남는다", "이 플랜에서 정함 — 파일 입출력 · 재시도 1회" in iss.notes[-1]
          and "T2 에서 묻고 정함" in iss.notes[-1])
    check("재제안은 직전 지정을 이어받는다", "open_decisions_ask" not in prop())
    check("지정 뒤 등록", _set(iss)["ok"] and PB.parse(iss.body) is not None)


def test_open_decisions_spec_changed_1056():
    """#1056 — 제안 뒤 스펙의 미룬 줄이 바뀌면 다시 제안해야 한다."""
    from master import spec_block as SB
    iss = TK.FakeIssue(TK.spec_body(content=DEFER_SPEC))
    PP.propose(1, TASKS, [], "근거", getter=iss.get, noter=iss.note,
               open_decisions=[{"id": "D1", "how": "plan", "answer": "a"}, {"id": "D2", "how": "task", "task": "T1"}])
    iss.body = SB.put(iss.body, DEFER_SPEC + "- 헬퍼 위치 — 플랜에서 정한다.\n")
    check("미룬 줄이 늘면 거절", "최신 제안과 다르다" in _err(lambda: _set(iss)))
    nodefer = TK.FakeIssue(TK.spec_body())
    check("미룬 줄 없는 스펙에 지정을 실으면 알린다", "모르는 미룬 결정 D1" in _err(lambda: PP.propose(
        1, TASKS, [], "근거", getter=nodefer.get, noter=nodefer.note,
        open_decisions=[{"id": "D1", "how": "plan", "answer": "a"}])))


def test_open_decisions_existing_plan_and_autonomy_1056():
    """#1056 — 이미 플랜이 있는 일감은 소급하지 않고, 자율성 재제안은 지정을 이어받는다(빠진 태스크 지정은 버린다)."""
    from master import spec_block as SB
    legacy = TK.FakeIssue(SB.put(PB.append(TK.BARE, [PB.IssuePlanTask("T1", "대기", "옛 목표")]), DEFER_SPEC))
    out = PT.set_plan(1, [{"id": "T1", "goal": "옛 목표(고침)"}], "옛 편집", getter=legacy.get, updater=legacy.update)
    check("제안 노트 없는 옛 플랜 편집은 지금처럼", out["ok"])
    flowed = TK.FakeIssue(SB.put(PB.append(TK.BARE, [PB.IssuePlanTask("T1", "대기", "목표")]), DEFER_SPEC))
    more = [{"id": "T1", "goal": "목표"}, {"id": "T2", "goal": "더"}]
    got = PP.propose(1, more, [], "편집", getter=flowed.get, noter=flowed.note)
    check("기존 플랜 재제안은 묻지 않고 기록만", "open_decisions_ask" not in got
          and any("기존 플랜 재제안 — 기록만" in x for x in got["log"]), str(got))
    check("기존 플랜 편집은 지정 없이 등록", PT.set_plan(1, more, "편집", user_answer="동의", getter=flowed.get,
                                                 updater=flowed.update)["ok"])
    iss = TK.FakeIssue(TK.spec_body(content=DEFER_SPEC))
    PP.propose(1, TASKS, ["c"], "근거", getter=iss.get, noter=iss.note,
               open_decisions=[{"id": "D1", "how": "plan", "answer": "a"}, {"id": "D2", "how": "task", "task": "T2"}])
    _set(iss)
    PP.change_autonomy(1, 0.8, "더 크게", getter=iss.get, noter=iss.note)
    check("자율성 재제안이 지정을 이어받는다", [d["id"] for d in PP.latest(iss.journals)["open_decisions"]] == ["D1", "D2"])
    PP.change_autonomy(1, 0.6, "다시 묶기", tasks=[TASKS[0], {"id": "T4", "goal": "합침", "deps": ["T1"]}],
                       getter=iss.get, noter=iss.note)
    left = PP.latest(iss.journals)
    check("빠진 태스크(T2)에 건 지정은 버린다", [d["id"] for d in left["open_decisions"]] == ["D1"]
          and PP.missing_decisions(left) == ["D2"], str(left.get("open_decisions")))


def test_strategy_unknown_dep_refused_1302():
    """R624-1·R631-1 — 선행 구조 개선 검증이 tasks 에 없는 선행 ID 에서 KeyError 로 죽지 않고 거절한다."""
    tasks = [{"id": "T1", "deps": []}, {"id": "T2", "deps": ["T9"]}]
    pick = {"choice": PP.FIRST, "why": "w", "how": "h", "tasks": ["T1"]}
    try:
        PP.normalize_strategy(pick, tasks)
        got = "통과"
    except PP.ProposalError as e:
        got = str(e)
    except Exception as e:                                   # noqa: BLE001 — 고치기 전 모양
        got = f"{type(e).__name__}: {e}"
    check("#1302 없는 선행 → ProposalError 로 거절(T9 명시)", "T9" in got and not got.startswith("KeyError"), got)


def test_entrypoints_pass_project_1308():
    """R622-6·R629-5 — 두 진입점이 `plan_proposal.propose` 에 프로젝트를 기대대로 넘긴다.

    8101 `/api/v1/plan/propose` 는 마운트 관문을 지난 프로젝트 이름을, MCP `plan_propose_tool` 은 빈 값(=마운트
    프로젝트 — `resolve_mounted_only("")`)을 넘긴다.
    """
    import os
    import shutil
    import tempfile
    from unittest.mock import patch
    from master.projects.mcp_tools import plan as MP
    from master.test_tagging import _live_queue
    seen = []

    def fake(*a, **k):
        seen.append(k.get("project", None))
        return {"ok": True, "issue_id": a[0]}
    with patch.object(PP, "propose", fake):
        MP.plan_propose_tool(1, TASKS, [], "근거")
    check("#1308 MCP plan_propose_tool → project 빈 값(마운트 프로젝트)", seen == [None] or seen == [""], str(seen))

    tmp = Path(tempfile.mkdtemp(prefix="ax-1308-"))
    old = os.environ.get("AX_PROJECTS_ROOT")
    try:
        proots = tmp / "projects"
        (proots / "AXCluster").mkdir(parents=True)
        (proots / "projects.yaml").write_text("version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n",
                                              encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, _w = _live_queue(tmp)
        seen.clear()
        with patch.object(PP, "propose", fake):
            r = c.post("/api/v1/plan/propose", json={"project": "AXCluster", "issue_id": 1, "tasks": TASKS,
                                                     "checklist": [], "why": "근거"},
                       headers={"Authorization": f"Bearer {req_t}"})
        check("#1308 8101 /api/v1/plan/propose → 관문을 지난 project 를 넘긴다",
              r.status_code == 200 and seen == ["AXCluster"], f"{r.status_code} {r.text[:200]} {seen}")
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_review_fixes_1306():
    """#1306 — B 재제안 미지정 실제 수·거절 표기 · C falsy 오입력 · D 깨진 스펙 · J own 순서 · K label 타입·빈 own."""
    from master import spec_block as SB

    def err_any(fn):
        try:
            fn()
        except PB.PlanError as e:
            return "PlanError:" + str(e)
        except Exception as e:                                  # noqa: BLE001 — 고치기 전 모양
            return f"{type(e).__name__}:{e}"
        return ""

    # B — 기존 플랜 재제안: 미지정은 실제 수, 「(등록 거절 대상)」 은 새 플랜에만
    flowed = TK.FakeIssue(SB.put(PB.append(TK.BARE, [PB.IssuePlanTask("T1", "대기", "목표")]), DEFER_SPEC))
    got = PP.propose(1, [{"id": "T1", "goal": "목표"}], [], "편집", getter=flowed.get, noter=flowed.note)
    check("#1306 B 재제안 로그 미지정 실제 2", any("지정 0 · 미지정 2" in x and "(등록 거절 대상)" not in x
                                                   for x in got["log"]), str(got["log"]))
    check("#1306 B 재제안 노트에 거절 표기 없음", "처리 미지정" in flowed.notes[-1]
          and "(등록 거절 대상)" not in flowed.notes[-1], flowed.notes[-1][-300:])
    PP.change_autonomy(1, 0.8, "크게", getter=flowed.get, noter=flowed.note)
    check("#1306 B 자율성 재제안 노트에 거절 표기 없음", "(등록 거절 대상)" not in flowed.notes[-1])
    fresh = TK.FakeIssue(TK.spec_body(content=DEFER_SPEC))
    PP.propose(1, TASKS, [], "근거", getter=fresh.get, noter=fresh.note)
    check("#1306 B 새 플랜은 거절 표기 유지", "처리 미지정(등록 거절 대상)" in fresh.notes[-1])

    # C — 미룬 줄이 없을 때 falsy 비목록 오입력도 거절, [] 는 통과
    norm = PP.normalize_tasks(TASKS)
    for bad in ({}, "", 0):
        check(f"#1306 C open_decisions={bad!r} 거절", "목록" in err_any(lambda bad=bad: PP._proposal(
            norm, [], 0.5, open_decisions=bad)))
    check("#1306 C [] 통과", err_any(lambda: PP._proposal(norm, [], 0.5, open_decisions=[])) == "")

    # D — 깨진 스펙 태그: 기존 플랜 재제안·자율성 변경은 진행, 새 플랜 등록은 ProposalError
    broken = PB.append(TK.BARE, [PB.IssuePlanTask("T1", "대기", "목표")]) + "\n<!-- ax:spec:begin v=1 -->\n"
    old = TK.FakeIssue(broken)
    check("#1306 D 기존 플랜 재제안 진행", err_any(lambda: PP.propose(
        1, [{"id": "T1", "goal": "목표"}], [], "편집", getter=old.get, noter=old.note)) == "")
    check("#1306 D 자율성 변경 진행", err_any(lambda: PP.change_autonomy(
        1, 0.7, "x", getter=old.get, noter=old.note)) == "")
    new = TK.FakeIssue(TK.spec_body(content=DEFER_SPEC))
    PP.propose(1, TASKS, [], "근거", getter=new.get, noter=new.note,
               open_decisions=[{"id": "D1", "how": "plan", "answer": "a"}, {"id": "D2", "how": "task", "task": "T1"}])
    new.body += "\n<!-- ax:spec:begin v=1 -->\n"
    msg = err_any(lambda: _set(new))
    check("#1306 D 새 플랜 등록은 ProposalError", msg.startswith("PlanError:") and "스펙" in msg, msg)

    # J — own 항목 순서와 무관하게 같은 파일·단위 중복은 거절
    a = {"unit": "U", "say": "s", "label": "H1"}
    b = {"unit": "U", "say": "s2", "label": "H2"}
    for order in ([a, b], [b, a], [a, dict(a)]):
        got = err_any(lambda order=order: PP._diag_findings(
            {"files": [{"path": "a.py", "findings": [dict(x) for x in order]}]}, frozenset({"H1"})))
        check(f"#1306 J 순서 {[x['label'] for x in order]} → 중복 거절", got.startswith("PlanError:") and "중복" in got, got)

    # K — label 타입 검증 · 빈 own 정규화
    got = err_any(lambda: PP._diag_findings({"files": [{"path": "a.py", "findings": [
        {"unit": "U", "say": "s", "label": ["x"]}]}]}, frozenset({"H1"})))
    check("#1306 K label 목록 → ProposalError", got.startswith("PlanError:") and "label" in got, got)
    sus, _ = PP._diag_findings({"files": [{"path": "a.py", "findings": [{"unit": "U", "say": "s"}]}]},
                               frozenset({None, ""}))
    check("#1306 K label 없는 의심은 빈 own 으로 빠지지 않는다", list(sus) == ["a.py U"], str(sus))


def main() -> int:
    for fn in (test_entrypoints_pass_project_1308, test_review_fixes_1306, test_strategy_unknown_dep_refused_1302, test_propose_records_note, test_propose_refusals, test_propose_carries_diagnostics,
               test_strategy_required_for_suspects, test_static_notice_does_not_ask_strategy_1211, test_strategy_ask_carries_notes_1132, test_strategy_carries_over, test_linked_h_not_strategy_1283,
               test_set_requires_proposal_and_consent,
               test_latest_proposal_wins, test_edit_after_flow_needs_new_proposal_and_keeps_states,
               test_legacy_plan_edit_unchanged, test_broken_latest_proposal, test_proposal_missing_keys_is_broken, test_blank_checklist_id_falls_back_970,
               test_change_autonomy_replans_waiting_only, test_diag_mismatch_stops_proposal_1167,
               test_deferred_lines_1056, test_open_decisions_gate_1056, test_open_decisions_spec_changed_1056,
               test_open_decisions_existing_plan_and_autonomy_1056):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_plan_proposal: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
