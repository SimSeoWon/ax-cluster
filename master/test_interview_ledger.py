"""대화 장부(`#1040`·`#1051`) 계약 테스트 — 실제 문답의 원문·세션과 LLM의 해석을 대조하고,
확정·후속 질문·중단을 구분하는지 확인한다.

임시 디렉토리만 쓴다 — 실 트윈 루트·Redmine 을 건드리지 않는다.
실행: .venv/bin/python master/test_interview_ledger.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import interview_ledger as L    # noqa: E402

PASS = FAIL = 0
ANS_2215 = "진행을 해야 고친 버그 실증 테스트를 하던지 뭘 하던지 하지 씨발 죄송하다 안했습니다 듣고 싶은게 아니라고"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def refused(fn, *a, **kw) -> str:
    try:
        fn(*a, **kw)
    except L.LedgerError as e:
        return str(e)
    return ""


def prompt(root, text):
    return L.record_prompt(root, text, session="codex", source="test")["id"]


def t_ask_rules(root):
    ok = L.ask(root, 7, "classify", "버그인가?", "버그", ["수정", "둘로"], 60, "재현 여부")
    check("질문 등록", ok["ok"] and ok["confidence"] == 60 and ok["alternatives"] == ["수정", "둘로"], str(ok))
    check("추천 누락 거절", "추천" in refused(L.ask, root, 7, "classify", "q", " ", [], 50, "g"))
    check("대안 4개 거절", "3개" in refused(L.ask, root, 7, "classify", "q", "r", ["a", "b", "c", "d"], 90))
    check("확신도 범위 거절", "0~100" in refused(L.ask, root, 7, "classify", "q", "r", [], 101))
    check("확신도 bool 거절", "0~100" in refused(L.ask, root, 7, "classify", "q", "r", [], True))
    check("낮은 확신도 빈 것 필수", "gaps" in refused(L.ask, root, 7, "classify", "q", "r", [], 30))
    check("모르는 단계 거절", "모르는 단계" in refused(L.ask, root, 7, "nope", "q", "r", [], 90))
    L.ask(root, 7, "classify", "다시 묻기", "버그", [], 80)
    qs = L.open_questions(root, 7)
    check("앞 질문은 대체된다", len(qs) == 1 and qs[0]["question"] == "다시 묻기", str(qs))


def t_no_question(root):
    answer = "1번"
    why = refused(L.assess_answer, root, 8, "classify", answer, prompt_id=prompt(root, answer),
                  action=L.CONFIRM, divergence=L.NONE, divergence_reason="추천 선택", option=1)
    check("질문 미등록 거절", "등록된 질문이 없다" in why, why)


def t_session_answers(root):
    for issue, text in ((1050, "응 신규 기능이야"), (1051, "1")):
        start = L.record_prompt(root, "P4 진행해", session="codex")["id"]
        question = L.ask(root, issue, "classify", "어느 분류로 진행할까요?", "신규 기능",
                         ["기존 기능 수정"], 90, prompt_id=start, require_prompt=True)
        other = L.record_prompt(root, text, session="claude")["id"]
        decision = dict(action=L.CONFIRM, divergence=L.NONE, divergence_reason="신규 기능 선택", option=1)
        why = refused(L.assess_answer, root, issue, "classify", text, prompt_id=other, **decision)
        check("다른 세션의 동일 원문 거절", "같은 세션" in why, why)
        current = L.record_prompt(root, text, session="codex")["id"]
        why = refused(L.assess_answer, root, issue, "classify", text + " ", prompt_id=current, **decision)
        check("호출 원문 불일치 거절", "원문" in why, why)
        got = L.assess_answer(root, issue, "classify", text, prompt_id=current, **decision)
        check("질문 맥락으로 내린 동의 판정을 기록", got["status"] == "answered"
              and got["user_answer"] == text and got["question_id"] == question["id"], str(got))
    why = refused(L.ask, root, 1050, "classify", "q", "r", confidence=90, require_prompt=True)
    check("질문 등록에 현재 턴 입력 ID를 요구", "prompt_id" in why, why)
    why = refused(L.ask, root, 1050, "classify", "q", "r", confidence=90, prompt_id=start)
    check("지나간 턴 입력 ID는 재사용할 수 없다", "현재 사용자 입력" in why, why)


def t_fabricated_answer(root):
    asked_by = prompt(root, "응")
    L.ask(root, 9, "classify", "q", "버그", ["수정"], 80, prompt_id=asked_by)
    decision = dict(action=L.CONFIRM, divergence=L.NONE, divergence_reason="추천 선택", option=1)
    why = refused(L.assess_answer, root, 9, "classify", "응", prompt_id=asked_by, **decision)
    check("질문 전 입력은 답변으로 쓸 수 없다", "답변보다 먼저 등록된 질문" in why, why)
    answer_id = prompt(root, "1번으로 가자")
    why = refused(L.assess_answer, root, 9, "classify", "1번으로 가자요", prompt_id=answer_id, **decision)
    check("원문이 다르면 거절", "원문" in why, why)


def t_unrelated_answer(root):
    """기준선 재현 R1 — #1037 22:15 답 원문은 승인으로 기록되지 않는다."""
    L.ask(root, 1037, "classify", "신규 기능으로 볼까?", "신규 기능", ["수정"], 60, "분류 근거",
          prompt_id=prompt(root, "1037 진행"))
    decision = dict(prompt_id=prompt(root, ANS_2215), action=L.FOLLOWUP, divergence=L.FLIP,
                    divergence_reason="분류 질문에 답하지 않고 다른 작업을 지시")
    got = L.assess_answer(root, 1037, "classify", ANS_2215, **decision)
    check("22:15 원문 → 후속 질문 필요, 원문 보존", got["ok"] and got["status"] == "followup_required"
          and got["user_answer"] == ANS_2215 and "60 → 0" in got["note_line"], str(got))
    why = refused(L.assess_answer, root, 1037, "classify", ANS_2215, **decision)
    check("후속 질문 필요로 기록한 답을 확정에 재사용할 수 없다", "등록된 질문이 없다" in why, why)


def t_choices_and_confidence(root):
    L.ask(root, 10, "specify", "이대로?", "확정", ["입력 장부 제외", "①④만"], 60, "범위",
          prompt_id=prompt(root, "이어서"))
    answer = "그대로 확정하자"
    got = L.assess_answer(root, 10, "specify", answer, prompt_id=prompt(root, answer), action=L.CONFIRM,
                          divergence=L.NONE, divergence_reason="공개된 추천 내용에 동의", option=1)
    check("추천 선택 → 확신도 상승 및 판단 근거", got["status"] == "answered" and got["pick"] == 1
          and "60 → 80" in got["note_line"] and "공개된 추천 내용에 동의" in got["note_line"], str(got))

    L.ask(root, 10, "impact", "어느 방안?", "등록 워커 전부", ["마스터만", "마스터와 .33"], 70,
          prompt_id=prompt(root, "범위 정하자"))
    answer = "마스터로만 가자"
    choice = dict(prompt_id=prompt(root, answer), action=L.CONFIRM, divergence_reason="대안의 마스터만 선택")
    why = refused(L.assess_answer, root, 10, "impact", answer, **choice, divergence=L.REVISE, option=4)
    check("등록된 보기를 벗어난 선택 번호 거절", "보기 범위" in why, why)
    why = refused(L.assess_answer, root, 10, "impact", answer, **choice, divergence=L.NONE, option=2)
    check("다른 보기에 어긋남 없음 → 거절", "차이를 기록" in why, why)
    got = L.assess_answer(root, 10, "impact", answer, **choice, divergence=L.REVISE, option=2)
    check("자연어 대안 선택은 확인 상태로 기록", got["status"] == "answered" and got["pick"] == 2
          and got["user_answer"] == answer and "70 → 35" in got["note_line"], str(got))

    L.ask(root, 10, "plan", "q", "r", [], 90, prompt_id=prompt(root, "플랜 보자"))
    answer = "그걸로 가자. 근데 로그도 남겨"
    decision = dict(prompt_id=prompt(root, answer), action=L.FOLLOWUP, divergence_reason="로그 요구 추가", option=1)
    why = refused(L.assess_answer, root, 10, "plan", answer, **decision, divergence="")
    check("등급 누락 거절", "divergence" in why, why)
    got = L.assess_answer(root, 10, "plan", answer, **decision, divergence=L.ADD)
    check("추천 + 보탬 → 후속 질문 필요 및 확신도 감소", got["status"] == "followup_required"
          and "90 → 80" in got["note_line"] and "보강" in got["note_line"], str(got))


def t_open_questions(root):
    L.ask(root, 11, "decision", "어떻게?", "A", [], 90)
    check("답 대기 질문", [q["issue_id"] for q in L.open_questions(root, 11)] == [11])
    L.record_prompt(root, "A로")
    check("입력이 들어오면 대기 아님", L.open_questions(root, 11) == [])


def t_gate_switch():
    class R:
        active = "AXCluster"

        def __init__(self, raw):
            self.raw = raw

        active = "NS"

        def config_of(self, name):
            self.asked = name
            return self

    check("관문 기본 꺼짐", L.gate_enabled(registry=R({})) is False)
    check("관문 enforce", L.gate_enabled(registry=R({"interview_gate": "enforce"})) is True)
    reg = R({})
    L.gate_enabled(registry=reg)
    check("[중요] #1493 빈 프로젝트는 마운트가 아니라 장부와 같은 AXCluster", reg.asked == L.HOME_PROJECT, reg.asked)


def t_record_gate(root):
    """T3 — 실 `interview.record` 가 관문을 거친다(가짜 Redmine · 임시 장부)."""
    from master import interview as IV
    notes = []

    def getter(_):
        return {"description": "## 문제·맥락\n시험", "journals": [{"notes": n} for n in notes]}

    def noter(_, text):
        notes.append(text)
        return "ok"

    kw = dict(category="bug", getter=getter, noter=noter, ledger_root=root, gate=True)

    def refused_iv(*a, **k):
        try:
            IV.record(*a, **k)
        except IV.InterviewError as e:
            return str(e)
        return ""

    answer = "응"
    why = refused_iv(1037, "classify", "버그로 예측", answer, divergence=L.NONE,
                     divergence_reason="추천에 동의", **kw,
                     answer_context={"prompt_id": prompt(root, answer), "action": L.CONFIRM, "option": 1})
    check("[중요] 관문 켬 — 질문 없이 분류 기록 거절", "등록된 질문이 없다" in why and not notes, why)
    L.ask(root, 1037, "classify", "버그인가?", "버그", ["수정"], 60, "재현 여부",
          prompt_id=prompt(root, "1037 진행"))
    answer_id = prompt(root, ANS_2215)
    got = IV.record(1037, "classify", "버그로 예측", ANS_2215, divergence=L.FLIP, divergence_reason="딴 지시", **kw,
                    answer_context={"prompt_id": answer_id, "action": L.FOLLOWUP})
    check("[중요] 관문 켬 — 22:15 원문은 후속 질문 필요·노트 0", got["ok"]
          and got["status"] == "followup_required" and got["next"] == "classify" and got["written"] == []
          and got["user_answer"] == ANS_2215 and not notes, str(got))
    L.ask(root, 1037, "classify", "실증은 다음 단계에 넣고 지금은 버그로 분류할까요?", "버그", ["수정"],
          50, "재현 여부", prompt_id=answer_id)
    answer = "실증도 하고 버그로 가자"
    got = IV.record(1037, "classify", "버그로 예측", answer, divergence=L.NONE, **kw,
                    divergence_reason="분류 질문에서 버그를 선택",
                    answer_context={"prompt_id": prompt(root, answer), "action": L.CONFIRM, "option": 1})
    check("관문 켬 — 실제 답이면 기록 + 노트에 확신도", got["ok"] and "## 확신도" in notes[-1]
          and "50 → 70" in notes[-1] and answer in notes[-1], notes[-1][-120:])

    got = IV.record(1038, "classify", "버그", "응", category="bug", getter=getter, noter=noter, ledger_root=root)
    check("[중요] 가짜 getter + gate 미지정 → 관문 꺼짐(실 설정을 읽지 않는다)", got["ok"], str(got)[:200])


def t_set_plan_gate(root):
    """T3 — 실 `set_plan`(제안 흐름) 이 동의 답을 판정한다."""
    from master import plan_tools as PT
    from master import testkit_issue as TK
    tasks = [{"id": "T1", "goal": "g"}]
    iss = TK.FakeIssue(TK.spec_body())
    TK.propose(iss, 5, tasks)
    kw = dict(getter=iss.get, updater=iss.update, ledger_root=root, gate=True)
    answer = "1번으로 등록하자"
    try:
        PT.set_plan(5, tasks, "등록", user_answer=answer, divergence=L.NONE, divergence_reason="플랜 동의", **kw,
                    answer_context={"prompt_id": prompt(root, answer), "action": L.CONFIRM, "option": 1})
        why = ""
    except PT.PlanToolError as e:
        why = str(e)
    check("[중요] 플랜 등록 — 질문 없으면 거절", "등록된 질문이 없다" in why, why)
    L.ask(root, 5, "plan", "이 플랜 등록?", "등록", ["자율성 변경"], 80, prompt_id=prompt(root, "플랜 확인"))
    writes = len(iss.writes)
    answer = "검증도 같이 적어줘"
    answer_id = prompt(root, answer)
    got = PT.set_plan(5, tasks, "등록", user_answer=answer, divergence=L.ADD, divergence_reason="검증 계획 보강", **kw,
                      answer_context={"prompt_id": answer_id, "action": L.FOLLOWUP})
    check("플랜 보강 의견 — 후속 질문 필요, 본문과 노트 무변경", got["ok"] and got["status"] == "followup_required"
          and got["next"] == "plan" and len(iss.writes) == writes, str(got))
    L.ask(root, 5, "plan", "검증 내용을 함께 적은 플랜을 등록할까요?", "등록", [], 80, prompt_id=answer_id)
    answer = "그렇게 등록하자"
    got = PT.set_plan(5, tasks, "등록", user_answer=answer, divergence=L.NONE, divergence_reason="보강안 동의", **kw,
                      answer_context={"prompt_id": prompt(root, answer), "action": L.CONFIRM, "option": 1})
    check("플랜 등록 — 실제 동의면 통과 + 노트에 확신도", got["ok"] and "확신도: 확신도 80 → 100"
          in iss.writes[-1][1] and answer in iss.writes[-1][1], iss.writes[-1][1][-160:])


def t_failures(root):
    """T4 — 실패 장부와 plan_start 판정 갈림(00:35 재현)."""
    from master import plan_tools as PT
    skill = "master/skills/ax-wayfinder/SKILL.md"
    L.record_check(root, 1039, "integration", 1, paths=[skill], summary="test_skill_conventions 53/54")
    fails = L.open_failures(root, 1039)
    check("실패 장부 — 열린 실패 1", len(fails) == 1 and fails[0]["paths"] == [skill], str(fails))

    def verdict(changed, failures=None):
        out = {"verdict": "resume", "ok": True, "tasks": ["T4"], "detail": []}
        PT._apply_failures(out, 1039, "AXCluster", L.open_failures(root, 1039) if failures is None else failures,
                           changed)
        return out

    out = verdict([skill, "master/wayfinder_dispatch.py"])
    check("[중요] 00:35 — 실패 경로가 이번 일감 변경(커밋분 포함) 안 → resume 유지",
          out["verdict"] == "resume" and out["ok"] and "record_check" in out["detail"][-1], str(out))
    out = verdict(["master/wayfinder_dispatch.py"])
    check("[중요] 변경 밖 실패 → stop · ok False · §1.1 안내",
          out["verdict"] == "stop" and out["ok"] is False and "§1.1" in out["next_action"], str(out))
    out = PT._apply_failures(o := {"verdict": "resume", "ok": True}, 1039, "AXCluster", L.open_failures(root, 1039),
                             lambda *_: None) or o
    check("변경 목록 모름 → stop", out["verdict"] == "stop" and "모름" in out["detail"][0], str(out))
    L.record_check(root, 1039, "noroute", 2, summary="경로 없음")
    out = verdict([skill])
    check("경로 없는 실패 → stop", out["verdict"] == "stop", str(out))
    L.record_check(root, 1039, "integration", 0)
    L.record_check(root, 1039, "noroute", 0)
    check("rc 0 이 같은 검사의 실패를 닫는다", L.open_failures(root, 1039) == [])
    out = verdict([skill])
    check("열린 실패 없음 → 판정 그대로", out == {"verdict": "resume", "ok": True, "tasks": ["T4"], "detail": []},
          str(out))
    out = {"verdict": "plan_needed", "ok": False}
    PT._apply_failures(out, 1039, "AXCluster", [{"check": "x", "rc": 1, "paths": []}], [])
    check("resume·next 가 아니면 손대지 않는다", out == {"verdict": "plan_needed", "ok": False}, str(out))
    check("rc bool 거절", "정수" in refused(L.record_check, root, 1, "c", True))
    L.record_check(root, 1503, "outside", 1, paths=["/srv/x/k.py", "../up.py", "./master/a.py", ".agents/b.md"])
    fails = L.open_failures(root, 1503)
    check("[중요] #1503 경로는 앞의 ./ 만 뗀다",
          fails[0]["paths"] == ["../up.py", ".agents/b.md", "/srv/x/k.py", "master/a.py"], str(fails))
    check("#1503 ../ 경로를 저장소 파일로 읽지 않는다", L.split_failures([{"paths": ["../up.py"]}], ["up.py"])[0] == [])


def t_stop_check(root):
    """T5 — 멈춤 판정. 00:27 재현: resume 인데 사유 없이 끝내면 막는다."""
    res = {"verdict": "resume", "tasks": ["T3"]}
    got = L.stop_check(root, active_issue=1039, verdict=res, session="s")
    check("[중요] 00:27 — 잠금 활성 + resume + 사유 없음 → block", got["block"] and "resume" in got["reason"]
          and "T3" in got["reason"], str(got))
    check("[중요] 사유 문장에 명령형이 없다(사실만)", not any(w in got["reason"] for w in ("하라", "하세요", "해라", "할 것")),
          got["reason"])
    check("잠금 없음 → 통과", not L.stop_check(root, active_issue=None, verdict=res)["block"])
    for v in ("stop", "plan_needed", "interview_needed", "plan_done", "blocked"):
        check(f"판정 {v} → 통과", not L.stop_check(root, active_issue=1039, verdict={"verdict": v})["block"])
    check("판정 모름(None) → 통과(fail-open)", not L.stop_check(root, active_issue=1039, verdict=None)["block"])
    prompt = L.record_prompt(root, "진행", session="s")
    L.ask(root, 1039, "decision", "어느 쪽?", "A", ["B"], 80, prompt_id=prompt["id"])
    got = L.stop_check(root, active_issue=1039, verdict=res, session="s")
    check("[중요] 답 대기 질문 있음 → 통과", not got["block"] and "답 대기" in got["reason"], str(got))
    L.record_prompt(root, "A로 해", session="s")
    check("답이 들어오면 다시 막는다", L.stop_check(root, active_issue=1039, verdict=res, session="s")["block"])
    L.record_prompt(root, "일단 토큰 없으니 인수인계 작성하고 마무리하자", session="s")
    got = L.stop_check(root, active_issue=1039, verdict=res, session="s")
    check("[중요] 사용자 멈춤 지시(15:37 원문) → 통과", not got["block"] and "멈춤 지시" in got["reason"], str(got))
    L.record_prompt(root, "계속", session="t")
    blocks = [L.stop_check(root, active_issue=1039, verdict=res, session="t")["block"] for _ in range(4)]
    check("연속 차단 상한 3 → 네 번째는 통과", blocks == [True, True, True, False], str(blocks))
    L.record_prompt(root, "계속", session="t")
    check("새 입력이면 차단 수 초기화", L.stop_check(root, active_issue=1039, verdict=res, session="t")["block"])
    # #1431 — 그 일감으로 질문을 등록한 세션만 session_bound
    start = L.record_prompt(root, "진행", session="w")
    L.ask(root, 1039, "decision", "어느 쪽?", "A", ["B"], 80, prompt_id=start["id"])
    reply = L.record_prompt(root, "1", session="w")
    L.assess_answer(root, 1039, "decision", "1", prompt_id=reply["id"], action=L.CONFIRM,
                    divergence=L.NONE, divergence_reason="추천 선택", option=1)
    got = L.stop_check(root, active_issue=1039, verdict=res, session="w")
    check("[중요] 그 일감 질문을 등록·답 기록한 세션 → 차단 + session_bound 참",
          got["block"] and got["session_bound"], str(got))
    L.record_prompt(root, "계속", session="v")
    got = L.stop_check(root, active_issue=1039, verdict=res, session="v")
    check("[중요] 다른 세션만 질문을 등록 → 차단이어도 session_bound 거짓",
          got["block"] and not got["session_bound"], str(got))
    other = L.record_prompt(root, "진행", session="x")
    L.ask(root, 2000, "decision", "어느 쪽?", "A", ["B"], 80, prompt_id=other["id"])
    reply = L.record_prompt(root, "1", session="x")
    L.assess_answer(root, 2000, "decision", "1", prompt_id=reply["id"], action=L.CONFIRM,
                    divergence=L.NONE, divergence_reason="추천 선택", option=1)
    got = L.stop_check(root, active_issue=1039, verdict=res, session="x")
    check("[중요] 이 세션이 다른 일감으로만 질문 등록 → 차단이어도 session_bound 거짓",
          got["block"] and not got["session_bound"], str(got))


def t_prestart_stop(root):
    def decision(session):
        return L.stop_check(root, active_issue=None, verdict=None, session=session)

    start = L.record_prompt(root, "진행해", session="this")
    L.ask(root, 1050, "classify", "어느 분류?", "신규 기능", confidence=90, prompt_id=start["id"])
    check("착수 전 질문의 답 대기 → 정상 종료", not decision("this")["block"])
    L.record_prompt(root, "응 신규 기능이야", session="other")
    check("다른 세션 입력으로 답 대기가 끝나지 않는다", not decision("this")["block"])
    reply = L.record_prompt(root, "기존 기능으로 바꿔", session="this")
    got = decision("this")
    check("같은 세션의 미처리 착수 전 답 → 차단", got["block"] and got["session_bound"]
          and got["issue_id"] == 1050, str(got))
    check("다른 세션은 통과", not decision("other")["block"])
    L.assess_answer(root, 1050, "classify", "기존 기능으로 바꿔", prompt_id=reply["id"],
                    action=L.FOLLOWUP, divergence=L.REVISE, divergence_reason="기존 기능 수정 요청")
    check("후속 질문을 아직 등록하지 않았으면 차단", decision("this")["block"])
    L.ask(root, 1050, "classify", "기존 기능 수정 범위인가요?", "기존 기능 수정", confidence=90,
          prompt_id=reply["id"])
    check("후속 질문을 등록한 뒤 답 대기 → 정상 종료", not decision("this")["block"])
    accepted = L.record_prompt(root, "응", session="this")
    L.assess_answer(root, 1050, "classify", "응", prompt_id=accepted["id"], action=L.CONFIRM,
                    divergence=L.NONE, divergence_reason="기존 기능 수정 확인")
    check("확정 뒤 정상 종료", not decision("this")["block"])
    L.ask(root, 1050, "investigate", "이 범위로?", "이대로", confidence=90, prompt_id=accepted["id"])
    L.record_prompt(root, "멈춰", session="this")
    got = decision("this")
    check("명시적 중단 뒤 정상 종료", not got["block"] and "멈춤 지시" in got["reason"], str(got))


def git_repo(root, name):
    """승인 범위용 실제 임시 git 저장소 — 장부가 등록 때 git 디렉터리를 푼다(#1343)."""
    import os
    import subprocess
    p = root / name
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    return os.path.realpath(p)


def act(sc):
    """가드가 실행 대상에서 푸는 범위 — 저장소·브랜치 + git 디렉터리."""
    import os
    return {**sc, "gitdir": os.path.realpath(os.path.join(sc["repo"], ".git"))}


def t_approves_1336(root):
    """#1336 — 승인 질문은 승인 대상 칸 + 객관식 Y/N, 답은 Y=1+confirm · N=2+stop · 상관없음=followup."""
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent / "client" / "workshop" / "hooks"))
    import pre_tool_guard as G

    start = L.record_prompt(root, "진행해", session="g")
    SC = {"repo": git_repo(root, "ledger-r"), "branch": "issue/1336"}
    OTHER = {"repo": git_repo(root, "other"), "branch": "issue/1336"}
    check("승인 대상 모르는 종류 거절", "승인 대상" in refused(
        L.ask, root, 1336, "decision", "커밋?", "Y", ["N"], 90, prompt_id=start["id"], approves=["deploy"]))
    check("승인 대상 빈 목록 거절", "승인 대상" in refused(
        L.ask, root, 1336, "decision", "커밋?", "Y", ["N"], 90, prompt_id=start["id"], approves=[]))
    check("Y/N 아닌 보기 거절", "객관식 Y/N" in refused(
        L.ask, root, 1336, "decision", "커밋?", "진행", ["보류"], 90, prompt_id=start["id"], approves=["commit"], scope=SC))
    check("대안 둘 거절", "객관식 Y/N" in refused(
        L.ask, root, 1336, "decision", "커밋?", "Y", ["N", "나중"], 90, prompt_id=start["id"], approves=["commit"], scope=SC))
    check("decision 밖 단계 거절", "객관식 Y/N" in refused(
        L.ask, root, 1336, "plan", "커밋?", "Y", ["N"], 90, prompt_id=start["id"], approves=["commit"], scope=SC))
    q = L.ask(root, 1336, "decision", "T2 커밋할까? 1. Y 2. N", "Y", ["N"], 90, prompt_id=start["id"],
              approves=["commit", "commit"], scope=SC)
    check("승인 질문 등록 · 칸 정리", q["ok"], str(q))
    led = str(Path(root) / L.STATE_NAME)
    check("가드: 답 전에는 승인 없음", not G.chat_approved("g", "commit", led, scope=act(SC)))
    side = L.record_prompt(root, "그거 말고 테스트 먼저 보여줘", session="g")
    why = refused(L.assess_answer, root, 1336, "decision", "그거 말고 테스트 먼저 보여줘", prompt_id=side["id"],
                  action=L.CONFIRM, divergence=L.REVISE, divergence_reason="상관없는 답을 승인으로", option=0)
    check("상관없는 답을 confirm 으로 기록 거절", "Y/N" in why, why)
    got = L.assess_answer(root, 1336, "decision", "그거 말고 테스트 먼저 보여줘", prompt_id=side["id"],
                          action=L.FOLLOWUP, divergence=L.REVISE, divergence_reason="Y/N 아님 — 다시 묻는다")
    check("상관없는 답 → followup(다시 묻기)", got["status"] == "followup_required", str(got))
    check("가드: followup 은 승인 아님", not G.chat_approved("g", "commit", led, scope=act(SC)))
    L.ask(root, 1336, "decision", "T2 커밋할까? 1. Y 2. N", "Y", ["N"], 90, prompt_id=side["id"], approves=["commit"], scope=SC)
    yes = L.record_prompt(root, "Y", session="g")
    why = refused(L.assess_answer, root, 1336, "decision", "Y", prompt_id=yes["id"], action=L.STOP,
                  divergence=L.FLIP, divergence_reason="잘못된 조합", option=1)
    check("1번(Y)+stop 조합 거절", "Y/N" in why, why)
    L.assess_answer(root, 1336, "decision", "Y", prompt_id=yes["id"], action=L.CONFIRM,
                    divergence=L.NONE, divergence_reason="Y", option=1)
    check("[중요] 가드: Y 기록 → 커밋 승인", G.chat_approved("g", "commit", led, scope=act(SC)))
    check("가드: 커밋 Y 로 push 는 아님", not G.chat_approved("g", "push", led, scope=act(SC)))
    L.ask(root, 1336, "decision", "커밋 다시 할까? 1. Y 2. N", "Y", ["N"], 90, prompt_id=yes["id"], approves=["commit"], scope=SC)
    no = L.record_prompt(root, "N", session="g")
    L.assess_answer(root, 1336, "decision", "N", prompt_id=no["id"], action=L.STOP,
                    divergence=L.FLIP, divergence_reason="N", option=2)
    check("[중요] 가드: 나중 N → 앞선 Y 무효", not G.chat_approved("g", "commit", led, scope=act(SC)))
    # #1339 T5 — 범위 칸
    check("git 승인 범위 없으면 거절", "scope" in refused(
        L.ask, root, 1336, "decision", "커밋?", "Y", ["N"], 90, prompt_id=no["id"], approves=["commit"]))
    check("범위 repo 상대 경로 거절", "절대 경로" in refused(
        L.ask, root, 1336, "decision", "커밋?", "Y", ["N"], 90, prompt_id=no["id"], approves=["commit"],
        scope={"repo": "r", "branch": "main"}))
    check("승인 질문 아닌 곳의 범위 거절", "approves" in refused(
        L.ask, root, 1336, "decision", "다음?", "A", ["B"], 90, prompt_id=no["id"], scope=SC))
    check("unresolved 는 명령 원문 필수", "command" in refused(
        L.ask, root, 1336, "decision", "실행?", "Y", ["N"], 90, prompt_id=no["id"], approves=["unresolved"], scope=SC))
    check("unresolved 는 다른 대상과 함께 거절", "함께" in refused(
        L.ask, root, 1336, "decision", "실행?", "Y", ["N"], 90, prompt_id=no["id"], approves=["unresolved", "commit"],
        scope={"command": "rm $X"}))
    q = L.ask(root, 1336, "decision", "실행할까?", "Y", ["N"], 90, prompt_id=no["id"], approves=["unresolved"],
              scope={"command": "rm $X/a"})
    check("unresolved 원문이 질문에 보인다", q["ok"] and "rm $X/a" in q.get("question", L._load(root)["questions"][-1]["question"]),
          str(q))
    o = L.ask(root, 1336, "decision", "다른 저장소 커밋?", "Y", ["N"], 90, prompt_id=no["id"], approves=["commit"],
              scope=OTHER)
    check("범위가 질문 끝에 보인다", OTHER["repo"] in L._load(root)["questions"][-1]["question"], str(o))
    yes2 = L.record_prompt(root, "Y", session="g")
    L.assess_answer(root, 1336, "decision", "Y", prompt_id=yes2["id"], action=L.CONFIRM,
                    divergence=L.NONE, divergence_reason="Y", option=1)
    check("[중요] R1091-1 다른 저장소 Y 로 이 저장소 커밋 안 풀림", not G.chat_approved("g", "commit", led, scope=act(SC)))
    check("그 저장소는 풀림", G.chat_approved("g", "commit", led, scope=act(OTHER)))


def t_scope_1343(root):
    """#1343 — 등록 때 git 디렉터리를 푼다(R1121-27) · force·branch-delete·tag-delete 는 refs 필수(R1121-25)."""
    start = L.record_prompt(root, "진행해", session="s")
    repo = git_repo(root, "r")
    q = L.ask(root, 1343, "decision", "커밋?", "Y", ["N"], 90, prompt_id=start["id"], approves=["commit"],
              scope={"repo": repo, "branch": "main"})
    got = L._load(root)["questions"][-1]["scope"]
    check("[중요] R1121-27 등록 때 gitdir 를 적는다", q["ok"] and got.get("gitdir") == act({"repo": repo})["gitdir"], str(got))
    check("git 저장소가 아니면 거절", "git 저장소가 아니다" in refused(
        L.ask, root, 1343, "decision", "커밋?", "Y", ["N"], 90, prompt_id=start["id"], approves=["commit"],
        scope={"repo": str(root), "branch": "main"}))
    check("[중요] R1121-25 branch-delete 는 refs 없으면 거절", "refs" in refused(
        L.ask, root, 1343, "decision", "지울까?", "Y", ["N"], 90, prompt_id=start["id"], approves=["branch-delete"],
        scope={"repo": repo, "branch": "main"}))
    check("refs 빈 목록 거절", "refs" in refused(
        L.ask, root, 1343, "decision", "지울까?", "Y", ["N"], 90, prompt_id=start["id"], approves=["force"],
        scope={"repo": repo, "branch": "main", "refs": []}))
    check("commit 에 refs 를 실으면 거절", "scope" in refused(
        L.ask, root, 1343, "decision", "커밋?", "Y", ["N"], 90, prompt_id=start["id"], approves=["commit"],
        scope={"repo": repo, "branch": "main", "refs": ["x"]}))
    L.ask(root, 1343, "decision", "지울까?", "Y", ["N"], 90, prompt_id=start["id"], approves=["branch-delete"],
          scope={"repo": repo, "branch": "main", "refs": ["refs/heads/foo", "bar"]})
    last = L._load(root)["questions"][-1]
    check("refs 는 접두를 떼고 정렬해 적고 질문 끝에 보인다",
          last["scope"].get("refs") == ["bar", "foo"] and "참조 bar, foo" in last["question"], str(last))


def t_guard_notice_1339(root):
    """#1339 ④ — 가드가 판정 실패로 통과시킨 기록은 그 세션의 Stop 판정에 한 번 실린다."""
    L.record_prompt(root, "x", session="gs")
    data = L._load(root)
    data["guard_failures"] = [{"id": "g1", "at": "2026-12-20T00:00:00+00:00", "session": "gs", "tool": "Bash",
                               "error": "RuntimeError: boom", "shown": False},
                              {"at": "2026-12-20T00:00:01+00:00", "session": "gs", "tool": "Write",
                               "error": "OSError: old", "shown": False}]
    L._save(root, data)
    other = L.stop_check(root, active_issue=None, verdict=None, session="other")
    check("R1121-59 다른 세션엔 안 실림(대상 고지가 아직 안 보인 상태에서)", "guard_notice" not in other, str(other))
    check("다른 세션 조회는 대상 고지를 소비하지 않는다", not L._load(root)["guard_failures"][0].get("shown"))
    got = L.stop_check(root, active_issue=None, verdict=None, session="gs")
    check("가드 실패 고지 실림 · 기록 ID(옛 기록은 시각)",
          "RuntimeError" in got.get("guard_notice", "") and got.get("guard_notice_ids") == ["g1", "2026-12-20T00:00:01+00:00"],
          str(got))
    again = L.stop_check(root, active_issue=None, verdict=None, session="gs")
    check("[중요] R1121-56 표시 확인 전에는 다음 Stop 에 다시 실린다", "RuntimeError" in again.get("guard_notice", ""),
          str(again))
    check("다른 세션 ID 로는 표시 안 함", L.guard_seen(root, "other", ["g1"]) == 0)
    check("표시 확인 — 실린 ID 만 적는다", L.guard_seen(root, "gs", got["guard_notice_ids"]) == 2)
    again = L.stop_check(root, active_issue=None, verdict=None, session="gs")
    check("가드 실패 고지는 표시 확인 뒤 다시 안 실린다", "guard_notice" not in again, str(again))
    orig = L._guard_notice
    for exc in (RecursionError, TypeError, KeyError):
        L._guard_notice = lambda *a, e=exc: (_ for _ in ()).throw(e("x"))
        try:
            got = L.stop_check(root, active_issue=None, verdict=None, session="gs")
            check(f"R1121-57 고지 처리 {exc.__name__} → 판정은 그대로", got.get("block") is False and "reason" in got, str(got))
        except Exception as e:                          # noqa: BLE001
            check(f"R1121-57 고지 처리 {exc.__name__} → 판정은 그대로", False, repr(e))
        finally:
            L._guard_notice = orig


def t_consumed_keep_1343(root):
    """#1343 R1121-44 — 장부 저장이 유효 시간 안의 가드 소비 기록을 개수로 자르지 않는다."""
    from datetime import datetime, timedelta
    now = datetime.now().astimezone()
    data = L._load(root)
    old = (now - timedelta(seconds=L.GUARD_KEEP_SEC + 60)).isoformat()
    data["guard_consumed"] = ([{"id": "old", "at": old}] + [{"id": f"c{i}", "at": now.isoformat()} for i in range(L.CAP + 50)]
                              + ["legacy"])
    L._save(root, data)
    kept = L._load(root)["guard_consumed"]
    ids = {r if isinstance(r, str) else r["id"] for r in kept}
    check("[중요] 유효 시간 안 소비 기록은 CAP 넘어도 전부 남는다", "c0" in ids and f"c{L.CAP + 49}" in ids, str(len(kept)))
    check("만료 기록은 지운다 · 옛 문자열은 남긴다", "old" not in ids and "legacy" in ids)


def t_decision_gate_1057(root):
    """#1057 — decision 답을 받고 기록하지 않은 채 끝내면 막고, 기록하면 통과한다."""
    def decision(session):
        return L.stop_check(root, active_issue=None, verdict=None, session=session)

    start = L.record_prompt(root, "진행해", session="d")
    L.ask(root, 1057, "decision", "C3 를 어떻게?", "제외", ["임시 포트"], 80, prompt_id=start["id"])
    check("decision 답 대기 → 정상 종료", not decision("d")["block"])
    reply = L.record_prompt(root, "1", session="d")
    got = decision("d")
    check("[중요] decision 답 미기록 → 차단", got["block"] and "결정 질문" in got["reason"]
          and got["issue_id"] == 1057, str(got))
    done = L.assess_answer(root, 1057, "decision", "1", prompt_id=reply["id"], action=L.CONFIRM,
                           divergence=L.NONE, divergence_reason="추천 선택", option=1)
    check("답 기록 응답에 질문·추천·대안", done["question"] == "C3 를 어떻게?" and done["recommended"] == "제외"
          and done["alternatives"] == ["임시 포트"] and done["action"] == L.CONFIRM, str(done))
    check("decision 기록 뒤 정상 종료", not decision("d")["block"])
    L.ask(root, 1057, "decision", "다음은?", "A", [], 80, prompt_id=reply["id"])
    L.record_prompt(root, "오늘은 여기까지 하고 마무리하자", session="d")
    got = decision("d")
    check("decision 중 멈춤 지시(부분 일치) → 통과", not got["block"] and "멈춤 지시" in got["reason"], str(got))


def t_hidden_answer_1273(root):
    """#1273 — 앞 질문 답이 기록되지 않은 채 다음 질문을 등록해도 멈춤 판정이 그 답을 본다."""
    def decision(session):
        return L.stop_check(root, active_issue=None, verdict=None, session=session)

    start = L.record_prompt(root, "1273번 진행하자.", session="h")
    L.ask(root, 1273, "classify", "분류는 버그?", "버그", confidence=85, prompt_id=start["id"])
    reply = L.record_prompt(root, "버그로 진행해", session="h")
    L.ask(root, 1273, "investigate", "조사 결과 기록?", "기록", confidence=85, prompt_id=reply["id"])
    got = decision("h")
    check("#1273 분류 답 미기록 + 조사 질문 등록 → 차단", got["block"] and got["issue_id"] == 1273
          and "classify 인터뷰" in got["reason"], str(got))
    L.assess_answer(root, 1273, "classify", "버그로 진행해", prompt_id=reply["id"], action=L.CONFIRM,
                    divergence=L.NONE, divergence_reason="추천 선택")
    got = decision("h")
    check("#1273 분류 답 기록 뒤 → 조사 답 대기로 통과", not got["block"] and "답 대기" in got["reason"], str(got))
    L.ask(root, 9, "classify", "다른 일감?", "버그", confidence=85, prompt_id=reply["id"])
    L.record_prompt(root, "다른 얘기", session="h")
    L.ask(root, 1273, "investigate", "조사 결과 기록?", "기록", confidence=85,
          prompt_id=L._load(root)["prompts"][-1]["id"])
    got = decision("h")
    check("#1273 다른 일감의 미기록 질문은 이 판정에 섞지 않는다", not got["block"], str(got))


def t_spec_content_1273(root):
    """#1273 — 스펙 질문은 등록 때 본문을 받고 여섯 항목 제목이 빠지면 거절한다(승인 뒤 거절 방지)."""
    full = ("### 문제·맥락\n\n왜\n\n### 초반 분류\n\n버그\n\n### 관측 결과\n\n명령\n\n"
            "### 범위·비범위\n\n안 함\n\n### 완료 조건\n\n- K1 [E2E] 화면 · 경로: 8103 /cluster · 입력: 페이지 열기 · 기대: 지휘 상태 카드 · 명령: curl -s localhost:8103/cluster\n\n### 열린 결정\n\n없음")
    check("#1273 스펙 본문 없이 spec 질문 → 거절", "스펙 본문" in refused(L.ask, root, 5, "spec", "q", "확정", [], 80))
    part = full.split("### 관측 결과")[0]
    got = refused(L.ask, root, 5, "spec", "q", "확정", [], 80, content=part)
    check("#1273 제목 빠진 스펙 → 등록 때 거절 · 빠진 키 표시", "빠진 것" in got and "observe" in got, got)
    check("#1273 거절된 질문은 장부에 없다", not L.open_questions(root, 5), str(L.open_questions(root, 5)))
    ok = L.ask(root, 5, "spec", "q", "확정", [], 80, content=full)
    check("#1273 여섯 항목 스펙 → 등록 · 본문 보존", ok["ok"] and ok["content"] == full.strip(), str(ok))
    check("#1273 다른 단계는 content 를 요구하지 않는다", L.ask(root, 5, "plan", "q", "r", [], 80)["ok"])


def t_lightweight_ask_1198(root):
    """#1198 T1 — 경량 선택은 스펙 단계·현재 입력·일반 절차 보기가 있을 때만 등록된다."""
    six = ("### 문제·맥락\n\n왜\n\n### 초반 분류\n\n신규\n\n### 관측 결과\n\n명령\n\n"
           "### 범위·비범위\n\n안 함\n\n### 완료 조건\n\n- K1 [E2E] 화면 · 경로: 8103 /cluster · 입력: 페이지 열기 · 기대: 지휘 상태 카드 · 명령: curl -s localhost:8103/cluster\n\n### 열린 결정\n\n없음")
    light = {"content": six, "paths": ["master/a.py"], "checks": [["python3", "master/test_a.py"]]}
    pid = prompt(root, "스펙 보자")
    ask = dict(prompt_id=pid, lightweight=light)
    check("경량: 다른 단계 거절", "스펙 질문" in refused(L.ask, root, 3, "plan", "q", "경량", ["일반"], 80, **ask))
    check("경량: 일반 절차 보기 없음 거절", "스펙 질문" in refused(L.ask, root, 3, "spec", "q", "경량", [], 80, **ask))
    check("경량: 입력 ID 없음 거절", "스펙 질문" in refused(L.ask, root, 3, "spec", "q", "경량", ["일반"], 80,
                                                     lightweight=light))
    check("경량: 키 누락 거절", "필요하다" in refused(L.ask, root, 3, "spec", "q", "경량", ["일반"], 80, prompt_id=pid,
                                                 lightweight={"content": six, "paths": ["a"]}))
    check("경량: 스펙 항목 누락 거절", "빠진 것" in refused(L.ask, root, 3, "spec", "q", "경량", ["일반"], 80, prompt_id=pid,
                                                    lightweight={**light, "content": "### 문제\n\n짧다"}))
    check("경량: 범위 형식 거절", "저장소 상대" in refused(L.ask, root, 3, "spec", "q", "경량", ["일반"], 80, prompt_id=pid,
                                                    lightweight={**light, "paths": ["../x"]}))
    q = L.ask(root, 3, "spec", "q", "경량", ["일반"], 80, **ask)
    check("경량: 등록·질문에 범위 표시", q["lightweight"]["paths"] == ["master/a.py"] and "master/a.py" in q["question"],
          str(q))


def t_runs_1198(root):
    """#1198 T2 — 실행 기록은 같은 장부 파일에 들어가고, 옛 장부(runs 없음)도 그대로 읽힌다."""
    import json
    old = {"schema": L.SCHEMA, "questions": [], "prompts": []}
    (root / L.STATE_NAME).write_text(json.dumps(old), encoding="utf-8")
    check("옛 장부: 실행 없음", L.latest_run(root, 5, "T1") is None and L.runs_of(root, 5) == [])
    check("옛 장부: 관문은 기록 없음 사유", "기록이 없다" in L.stage_gate(root, 5, "T1"))
    L.record_prompt(root, "옛 장부에 입력", session="o")
    check("옛 장부: 기존 동작 유지", len(json.loads((root / L.STATE_NAME).read_text())["prompts"]) == 1)
    check("실행: 모르는 결과 거절", "모르는 실행 결과" in refused(L.record_run, root, {"id": "r0", "issue_id": 5,
                                                                         "task": "T1", "status": "?"}))
    L.record_run(root, {"id": "r1", "issue_id": 5, "task": "T1", "status": L.RUN_FAIL})
    check("실행: 중복 id 거절", "이미 있다" in refused(L.record_run, root, {"id": "r1", "issue_id": 5, "task": "T1",
                                                                     "status": L.RUN_PASS}))
    check("관문: 검토 전", "검토하지 않았다" in L.stage_gate(root, 5, "T1"))
    pid = L.record_prompt(root, "재실행", session="o")["id"]
    check("검토: 실패에 다음 거절", "통과한 실행에만" in refused(L.review_run, root, 5, "r1", "다음", "재실행", pid))
    got = L.review_run(root, 5, "r1", "재실행", "재실행", pid)
    check("검토 기록", got["review"]["decision"] == "재실행" and got["review"]["session"] == "o", str(got))
    L.record_run(root, {"id": "r2", "issue_id": 5, "task": "T1", "status": L.RUN_PASS})
    check("검토: 같은 턴 입력 재사용 거절", "이미 다른 실행" in refused(L.review_run, root, 5, "r2", "재실행", "재실행", pid))

    def boom(run, review):
        raise L.LedgerError("노트 실패")
    pid = L.record_prompt(root, "다음", session="o")["id"]
    check("검토: 콜백 실패면 저장 안 함", "노트 실패" in refused(L.review_run, root, 5, "r2", "다음", "다음", pid,
                                                           on_review=boom)
          and not L.latest_run(root, 5, "T1")["review"])
    L.review_run(root, 5, "r2", "다음", "다음", pid)
    check("관문: 다음 뒤 통과", L.stage_gate(root, 5, "T1") == "")
    check("관문: 다른 태스크는 따로", "기록이 없다" in L.stage_gate(root, 5, "T2"))
    data = json.loads((root / L.STATE_NAME).read_text())
    for i in range(L.CAP + 5):
        data["runs"].append({"id": f"x{i}", "issue_id": 9, "task": "T2", "status": L.RUN_PASS, "review": None})
    L._save(root, data)
    kept = json.loads((root / L.STATE_NAME).read_text())["runs"]
    check("상한: CAP 건으로 줄인다", len(kept) == L.CAP, str(len(kept)))
    check("상한: 일감·태스크별 최신은 남긴다", any(r["id"] == "r2" for r in kept)
          and kept[-1]["id"] == f"x{L.CAP + 4}", str([r["id"] for r in kept[:3]]))


def t_spec_put_check_1306(root):
    """#1306 F — 비경량 스펙 질문도 기록 단계(SB.put)가 거절할 본문이면 등록 때 거절한다."""
    six = ("### 문제·맥락\n\n왜\n\n### 초반 분류\n\n신규\n\n### 관측 결과\n\n명령\n\n"
           "### 범위·비범위\n\n안 함\n\n### 완료 조건\n\n- K1 [E2E] 화면 · 경로: 8103 /cluster · 입력: 페이지 열기 · 기대: 지휘 상태 카드 · 명령: curl -s localhost:8103/cluster\n\n### 열린 결정\n\n없음")
    pid = prompt(root, "스펙 보자")
    bad = six + "\n<!-- ax:plan:begin v=1 -->\n"
    check("#1306 F 표지 섞인 스펙 질문 거절", "표지" in refused(L.ask, root, 3, "spec", "q", "기록", [], 80,
                                                         prompt_id=pid, content=bad))
    q = L.ask(root, 3, "spec", "q", "기록", [], 80, prompt_id=pid, content=six)
    check("#1306 F 정상 스펙 질문은 등록", q.get("content") == six, str(q)[:200])


def t_approves_1337(root):
    """#1337 D1 — post-e2e·spec-rewrite 승인 칸 · spec-rewrite 는 원문(content)을 칸에 두고 질문 끝에 보인다."""
    start = L.record_prompt(root, "정리해", session="h")
    q = L.ask(root, 1337, "decision", "#1337 E2E 실패 — 다시 열까요? Y/N", "Y", ["N"], 90, prompt_id=start["id"],
              approves=["post-e2e"])
    check("#1337 post-e2e 승인 칸 등록", q["ok"] and q["approves"] == ["post-e2e"], str(q))
    check("#1337 spec-rewrite 원문 없으면 거절", "원문" in refused(
        L.ask, root, 1337, "decision", "바꿀까요?", "Y", ["N"], 90, prompt_id=start["id"], approves=["spec-rewrite"]))
    done = "- K1 [통합] x · 경로: master/x.py · 입력: - · 기대: rc=0 · 명령: python -m master.x"
    q = L.ask(root, 1337, "decision", "바꿀까요?", "Y", ["N"], 90, prompt_id=start["id"], approves=["spec-rewrite"],
              content="  " + done + "\n")
    check("#1337 spec-rewrite 원문 칸(앞뒤 공백만 뺌) · 질문 끝에 보임", q["ok"] and q["content"] == done
          and q["question"].endswith(done), str(q)[:300])
    L.consume_question(root, q["id"], "test")
    check("#1337 쓴 승인 질문은 다시 못 쓴다", "이미 쓰였다" in refused(L.consume_question, root, q["id"], "test"))
    L.release_question(root, q["id"])
    L.consume_question(root, q["id"], "test")
    check("#1337 되돌린 뒤 다시 쓸 수 있다", True)


def t_choice_1340(root):
    """#1340 — 선택지 창 선택(kind=choice)도 원문 일치로 답이 된다 · 승인 질문 답으로는 거절."""
    check("#1340 모르는 입력 종류 거절", L.record_prompt(root, "x", session="c", kind="bogus")["ok"] is False)
    start = L.record_prompt(root, "진행해", session="c")
    L.ask(root, 1340, "decision", "어느 쪽?", "A안", ["B안"], 80, prompt_id=start["id"])
    pick = L.record_prompt(root, "A안", session="c", source="claude", kind="choice")
    check("#1340 선택 기록 · 종류 표시", pick["ok"] and L._load(root)["prompts"][-1].get("kind") == "choice", str(pick))
    why = refused(L.assess_answer, root, 1340, "decision", "B안", prompt_id=pick["id"], action=L.CONFIRM,
                  divergence=L.FLIP, divergence_reason="다른 보기", option=2)
    check("[중요] #1340 선택 원문과 다른 답 거절", "일치하지" in why, why)
    got = L.assess_answer(root, 1340, "decision", "A안", prompt_id=pick["id"], action=L.CONFIRM,
                          divergence=L.NONE, divergence_reason="선택지 창 1번", option=1)
    check("[중요] #1340 선택 기록으로 결정 답 통과", got["status"] == "answered", str(got))
    SC = {"repo": git_repo(root, "r"), "branch": "issue/1340"}
    q = L.ask(root, 1340, "decision", "커밋할까?", "Y", ["N"], 90, prompt_id=pick["id"], approves=["commit"], scope=SC)
    yes = L.record_prompt(root, "Y", session="c", kind="choice")
    why = refused(L.assess_answer, root, 1340, "decision", "Y", prompt_id=yes["id"], action=L.CONFIRM,
                  divergence=L.NONE, divergence_reason="Y", option=1)
    check("[중요] #1340 승인 질문은 선택지 창 답 거절", "선택지 창" in why, why)
    check("#1340 거절 뒤 승인 질문은 열린 채", L._load(root)["questions"][-1]["status"] == "open", str(q))
    chat = L.record_prompt(root, "Y", session="c")
    got = L.assess_answer(root, 1340, "decision", "Y", prompt_id=chat["id"], action=L.CONFIRM,
                          divergence=L.NONE, divergence_reason="Y", option=1)
    check("#1340 같은 승인 질문은 채팅 Y 로 통과", got["status"] == "answered", str(got))


def main() -> int:
    for fn in (t_approves_1337, t_spec_put_check_1306, t_ask_rules, t_no_question, t_session_answers, t_fabricated_answer, t_unrelated_answer,
               t_choices_and_confidence, t_open_questions, t_record_gate, t_set_plan_gate, t_failures,
               t_stop_check, t_prestart_stop, t_decision_gate_1057, t_hidden_answer_1273, t_spec_content_1273,
               t_lightweight_ask_1198,
               t_runs_1198, t_approves_1336, t_scope_1343, t_guard_notice_1339, t_consumed_keep_1343, t_choice_1340):
        with tempfile.TemporaryDirectory(prefix="ax-ledger-") as d:
            try:
                fn(Path(d))
            except Exception as e:                       # noqa: BLE001
                check(f"{fn.__name__} 예외 없음", False, f"{type(e).__name__}: {e}")
    t_gate_switch()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_interview_ledger: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
