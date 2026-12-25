"""착수 전 인터뷰 단계 기록(`#960` T2) 계약 테스트 — [중요] **과정을 건너뛰면 거절되는가.**

실행: .venv/bin/python master/test_interview.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import interview as IV               # noqa: E402
from master import interview_categories as IC    # noqa: E402
from master import plan_block as PB              # noqa: E402
from master import testkit_issue as TK           # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def FakeIssue(body: str = "## 문제\n\n본문\n", notes=None):
    """#963 T9 — 공용 픽스처(LF 본문). 쓰기 실패 흉내는 `answer`."""
    return TK.FakeIssue(body, crlf=False, notes=notes or ())


CATS = IC.load()


_DEFAULT = object()


def _rec(fi: FakeIssue, step: str, cat: str = "", result: str = "결과", answer: str = "맞다",
         constraints=_DEFAULT):
    """조사 단계는 `#1190` 이어받은 제약이 필수다 — 따로 주지 않으면 「없음」을 싣는다."""
    if constraints is _DEFAULT:
        constraints = IV.NO_CONSTRAINTS if step == "investigate" else None
    return IV.record(1, step, result, answer, category=cat, getter=fi.get, noter=fi.note, cats=CATS,
                     inherited_constraints=constraints)


def _raises(fn, needle: str) -> bool:
    try:
        fn()
    except IV.InterviewError as e:
        return needle in str(e)
    return False


def test_feature_full_flow_with_skip():
    fi = FakeIssue()
    st = IV.status(1, getter=fi.get, cats=CATS)
    check("처음엔 분류", st["next"] == "classify" and not st["category"], str(st))
    check("분류 목록이 문서에서", {c["name"] for c in st["categories"]} == {"bug", "modify", "feature", "verify", "refactor"})
    out = _rec(fi, "classify", "feature")
    check("분류 뒤 조사", out["next"] == "investigate", str(out))
    _rec(fi, "investigate")
    out = _rec(fi, "specify")
    check("신규: 명세 뒤 재현 건너뜀 노트", out["written"] == ["specify", "reproduce(건너뜀)"], str(out["written"]))
    check("건너뜀 뒤 파급 측정", out["next"] == "impact", out["next"])
    check("건너뜀 노트 표지", "[ax:interview step=reproduce category=feature skipped=1 v=1]" in fi.journals[-1]["notes"])
    out = _rec(fi, "impact")
    check("다 거치면 스펙 영역", out["next"] == IV.SPEC, out["next"])
    st = IV.status(1, getter=fi.get, cats=CATS)
    check("노트에서 복원", st["done"] == ["classify", "investigate", "specify", "impact"]
          and st["skipped"] == ["reproduce"] and st["next"] == "spec", str(st))


def test_bug_has_reproduce():
    fi = FakeIssue()
    _rec(fi, "classify", "bug")
    _rec(fi, "investigate")
    out = _rec(fi, "specify")
    check("버그: 명세 뒤 재현", out["next"] == "reproduce" and out["written"] == ["specify"], str(out))
    check("버그: 재현 건너뛰고 파급 거절", _raises(lambda: _rec(fi, "impact"), "순서 건너뜀"))
    _rec(fi, "reproduce")
    check("재현 뒤 파급", IV.status(1, getter=fi.get, cats=CATS)["next"] == "impact")


def test_rejections():
    fi = FakeIssue()
    check("분류 전 조사 거절", _raises(lambda: _rec(fi, "investigate"), "분류가 먼저"))
    check("모르는 단계 거절", _raises(lambda: _rec(fi, "guess"), "모르는 단계"))
    check("모르는 분류 거절", _raises(lambda: _rec(fi, "classify", "port"), "분류 'port' 가 없다"))
    check("사용자 답 빈칸 거절", _raises(lambda: _rec(fi, "classify", "bug", answer="  "), "사용자 답이 비었다"))
    check("결과 빈칸 거절", _raises(lambda: _rec(fi, "classify", "bug", result=""), "결과가 비었다"))
    check("거절은 노트를 안 쓴다", fi.journals == [])
    _rec(fi, "classify", "feature")
    check("조사 건너뛰고 명세 거절", _raises(lambda: _rec(fi, "specify"), "순서 건너뜀"))
    check("적용 안 되는 재현 거절", _raises(lambda: _rec(fi, "reproduce"), "적용하지 않는다"))
    check("분류는 분류 단계에서만", _raises(lambda: _rec(fi, "investigate", "bug"), "분류 단계에서만"))
    planned = FakeIssue(body=PB.append("## 문제\n\n본문\n", [PB.IssuePlanTask("T1", "대기", "목표")]))
    check("플랜 있는 일감 거절", _raises(lambda: _rec(planned, "classify", "bug"), "플랜 영역이 이미"))


def test_redo_latest_wins_and_invalidates_later():
    fi = FakeIssue()
    for s, c in (("classify", "bug"), ("investigate", ""), ("specify", ""), ("reproduce", "")):
        _rec(fi, s, c)
    out = _rec(fi, "specify", result="고친 명세")
    check("명세 재기록 → 다음은 재현 다시", out["next"] == "reproduce", str(out))
    st = IV.state_of(fi.journals, CATS)
    check("재기록 뒤 재현 기록 무효", "reproduce" not in st.records)
    check("최신 명세가 기준", "고친 명세" in st.records["specify"].text)
    out = _rec(fi, "classify", "feature")
    check("분류 변경 → 처음부터", out["next"] == "investigate" and any("분류 변경" in x for x in out["log"]), str(out))
    check("분류 변경 뒤 상태", IV.state_of(fi.journals, CATS).category == "feature")


def test_resume_after_interrupt():
    fi = FakeIssue()
    _rec(fi, "classify", "modify")
    _rec(fi, "investigate")
    # 세션이 끊겼다 — 새 세션은 노트만 읽는다
    fresh = FakeIssue(notes=[j["notes"] for j in fi.journals] + ["사람이 남긴 일반 노트"])
    st = IV.status(1, getter=fresh.get, cats=CATS)
    check("중단 뒤 다음 단계 명세", st["next"] == "specify" and st["category"] == "modify", str(st))
    check("분류 문서 경로를 돌려준다", st.get("category_doc", "").endswith("category-modify.md"))
    check("분류 문서 본문(guide)을 싣는다", "## 조사 (investigate)" in st.get("guide", ""))
    out = _rec(fresh, "specify")
    check("기록 응답에도 guide", "기존 기능 수정" in out.get("guide", ""))


def test_write_failure_is_transport_error():
    fi = FakeIssue()
    fi.answer = "[주의] 레드마인 갱신 실패"
    try:
        _rec(fi, "classify", "bug")
        ok = False
    except IV.InterviewTransportError:
        ok = True
    check("쓰기 실패는 전송 오류", ok)


def test_foreign_marks_ignored():
    notes = [IV.render("classify", "bug", result="r", user_answer="a"),
             "[ax:interview step=guess category=bug v=1]\nx",
             IV.render("investigate", "feature", result="r", user_answer="a")]
    st = IV.state_of([{"notes": n} for n in notes], CATS)
    check("모르는 표지·다른 분류는 무시", st.next == "investigate" and len(st.problems) == 2, str(st.as_dict()))


def test_missing_skip_note_does_not_deadlock():
    """`#969` ① (R390-3·4 · R397-6·7) — 본 노트는 남고 건너뜀 노트만 빠져도(두 번째 쓰기 실패) 교착이 없다.

    종전: `_next` 가 분류를 보지 않아 `reproduce` 를 다음으로 내놓고, 그 단계는 분류 문서가 적용하지
    않아 거절·`impact` 는 순서 건너뜀으로 거절 — 인터뷰가 어느 쪽으로도 못 나갔다(재현 2026-11-15).
    """
    notes = [IV.render("classify", "modify", result="r", user_answer="a"),
             IV.render("investigate", "modify", result="r", user_answer="a"),
             IV.render("specify", "modify", result="r", user_answer="a")]          # reproduce 건너뜀 노트 없음
    st = IV.state_of([{"notes": n} for n in notes], CATS)
    check("① 다음 단계는 적용되는 파급 측정", st.next == "impact", str(st.as_dict()))
    check("① 빠진 건너뜀 노트는 문제 한 줄로 보인다",
          any("reproduce" in p and "건너뜀 노트" in p for p in st.problems), str(st.problems))
    fi = FakeIssue(notes=notes)
    out = _rec(fi, "impact")
    check("① 파급 측정이 기록된다", out["step"] == "impact" and out["next"] == "spec", str(out))
    check("① 미적용 단계는 여전히 거절", _raises(lambda: _rec(fi, "reproduce"), "적용하지 않는다"))


def test_wayfinder_ask_on_feature_classify_982():
    """`#982` 트리거 A — 신규 기능으로 분류하는 응답에만 웨이파인더 질문이 실린다(버그·수정·뒤 단계는 없다)."""
    fi = FakeIssue()
    out = _rec(fi, "classify", "feature")
    ask = out.get("wayfinder_ask")
    check("#982 신규 기능 분류 → wayfinder_ask", isinstance(ask, dict) and "웨이파인더" in ask.get("question", "")
          and "ax-wayfinder" in ask.get("how", ""), str(out))
    check("#982 질문 첨부 로그 한 줄", any("wayfinder_ask" in ln for ln in out["log"]), str(out["log"]))
    check("#982 다음 단계는 그대로 조사", out["next"] == "investigate", out["next"])
    check("#982 노트에는 싣지 않는다(질문은 응답 몫)", "웨이파인더" not in fi.journals[-1]["notes"])
    out = _rec(fi, "investigate")
    check("#982 뒤 단계 응답엔 없다", "wayfinder_ask" not in out, str(out))
    for cat in ("bug", "modify", "verify"):            # `#1025` 검증도 묻지 않는다
        out = _rec(FakeIssue(), "classify", cat)
        check(f"#982 {cat} 분류 → 묻지 않는다", "wayfinder_ask" not in out
              and not any("wayfinder_ask" in ln for ln in out["log"]), str(out))
    # `#1024` 재현 세 경우 — 노드 일감·깨진 표지는 묻지 않고(로그), 일반 일감은 그대로 묻는다
    node = "## 문제\n\n본문\n\n<!-- ax:node v=1 root=741 type=작업 -->\n"
    broken = "## 문제\n\n본문\n\n<!-- ax:node v=1 root=abc -->\n"
    out = _rec(FakeIssue(node), "classify", "feature")
    check("#1024 노드 일감 → 묻지 않는다", "wayfinder_ask" not in out, str(out))
    check("#1024 노드 일감 로그", any("노드 일감(Root #741) — 웨이파인더 질문 생략" in ln for ln in out["log"]),
          str(out["log"]))
    check("#1024 노드 일감 분류는 그대로 기록", out["category"] == "feature" and out["next"] == "investigate", str(out))
    out = _rec(FakeIssue(broken), "classify", "feature")
    check("#1024 깨진 표지 → 묻지 않는다", "wayfinder_ask" not in out, str(out))
    check("#1024 깨진 표지 [주의] 로그", any("[주의] 노드 표지 형식 오류" in ln for ln in out["log"]), str(out["log"]))
    out = _rec(FakeIssue(), "classify", "feature")
    check("#1024 일반 일감 → 그대로 묻는다", isinstance(out.get("wayfinder_ask"), dict), str(out))
    # `#1027` — 표지 문자열을 인용(코드 스팬·펜스)만 한 비노드 일감은 그대로 묻는다(깨진 표지로 오판하지 않는다)
    quoted = ("## 문제\n\n본문 `<!-- ax:node v=1 root=741 type=작업 -->` 표지\n\n"
              "```\n<!-- ax:node v=1 root=741 type=작업 -->\n```\n")
    out = _rec(FakeIssue(quoted), "classify", "feature")
    check("#1027 인용만 한 비노드 일감 → 그대로 묻는다", isinstance(out.get("wayfinder_ask"), dict), str(out))
    check("#1027 인용만 한 비노드 일감 → 생략 로그 없음",
          not any("웨이파인더 질문 생략" in ln for ln in out["log"]), str(out["log"]))
    imperative = ("하세요", "하라", "해라", "하십시오")
    check("#982 질문 글은 명령형이 아니다",
          not any(w in IV.WAYFINDER_ASK["question"] + IV.WAYFINDER_ASK["how"] for w in imperative))


def test_record_decision_1057():
    """#1057 — decision 답이 장부에서 닫히고 결정 기록 노트 한 건이 남는다. 잘못된 답은 노트 0."""
    import tempfile
    import time
    from master import interview_ledger as L

    with tempfile.TemporaryDirectory(prefix="ax-decision-") as d:
        root = Path(d)

        def ctx(pid, option=1, action=L.CONFIRM):
            return {"prompt_id": pid, "action": action, "option": option}

        def call(fi, answer, context, divergence=L.NONE):
            return IV.record_decision(1057, answer, answer_context=context, divergence=divergence,
                                      divergence_reason="추천 선택", ledger_root=root, noter=fi.note)

        fi = FakeIssue()
        first = L.record_prompt(root, "진행해", session="s")["id"]
        none = L.record_prompt(root, "1", session="s")["id"]
        check("질문 없음 거절 · 노트 0", _raises(lambda: call(fi, "1", ctx(none)), "질문이 없다")
              and not fi.writes, str(fi.writes))
        time.sleep(0.01)
        L.ask(root, 1057, "decision", "C3 를 어떻게?", "제외", ["임시 포트"], 80, prompt_id=none)
        time.sleep(0.01)
        reply = L.record_prompt(root, "1", session="s")["id"]
        check("원문 불일치 거절", _raises(lambda: call(fi, "1번", ctx(reply)), "일치하지 않는다"))
        check("지난 턴 ID 거절", _raises(lambda: call(fi, "진행해", ctx(first)), "현재 사용자 입력"))
        check("answer_context 없음 거절", _raises(lambda: call(fi, "1", None), "answer_context"))
        check("거절 동안 노트 0", not fi.writes, str(fi.writes))
        out = call(fi, "1", ctx(reply))
        check("[중요] 장부 answered", out["ok"] and out["status"] == "answered" and out["pick"] == 1, str(out))
        q = next(x for x in L._load(root)["questions"] if x["id"] == out["question_id"])
        check("장부 질문 상태·확신도", q["status"] == "answered" and q["confidence_after"] > 80, str(q))
        note = fi.journals[-1]["notes"] if fi.journals else ""
        check("[중요] 결정 기록 노트 한 건", len(fi.writes) == 1 and note.startswith(IV.DECISION_MARK)
              and "C3 를 어떻게?" in note and "추천(1): 제외" in note and "대안(2): 임시 포트" in note
              and "사용자 답(원문): 1 · 선택 1" in note and "확신도 80 →" in note, note)
        check("같은 턴 중복 거절", _raises(lambda: call(fi, "1", ctx(reply)), "질문이 없다")
              and len(fi.writes) == 1)
        L.ask(root, 1057, "decision", "다음?", "A", [], 80, prompt_id=reply)
        time.sleep(0.01)
        bad = L.record_prompt(root, "x", session="s")["id"]
        fi.answer = "[주의] 레드마인 갱신 실패"
        try:
            call(fi, "x", ctx(bad, option=0, action=L.FOLLOWUP), divergence=L.REVISE)
            ok = False
        except IV.InterviewTransportError as e:
            ok = "장부는 followup_required 로 닫혔고" in str(e)
        check("노트 실패는 전송 오류(장부 상태 명시)", ok)


SIX = ("### 문제·맥락\n\n왜\n\n### 초반 분류\n\n신규\n\n### 관측 결과\n\n명령\n\n"
       "### 범위·비범위\n\n안 함\n\n### 완료 조건\n\n- K1 [E2E] 화면 · 경로: 8103 /cluster · 입력: 페이지 열기 · 기대: 지휘 상태 카드 · 명령: curl -s localhost:8103/cluster\n\n### 열린 결정\n\n없음")
LIGHT = {"content": SIX, "paths": ["master/a.py", "docs/b c.md"],
         "checks": [[".venv/bin/python", "master/test_a.py"], ["rg", "-n", "x|y", "master"]]}


def _spec_ready():
    """파급 측정까지 끝난 신규 기능 일감 — 다음 자리가 스펙 영역이다."""
    fi = FakeIssue()
    for step, cat in (("classify", "feature"), ("investigate", ""), ("specify", ""), ("impact", "")):
        _rec(fi, step, cat)
    return fi


def test_lightweight_spec_1198():
    """#1198 T1 — 스펙과 함께 승인한 경량 선택만 경량 플랜으로 등록되고, 범위가 글자 그대로 남는다."""
    import tempfile
    import time
    from master import interview_ledger as L

    def ask(root, light=LIGHT, alts=("일반 절차",)):
        pid = L.record_prompt(root, "스펙 보여줘", session="s")["id"]
        q = L.ask(root, 1, "spec", "이 스펙과 범위로 경량 진행할까?", "경량 진행", list(alts), 85,
                  prompt_id=pid, lightweight=light)
        time.sleep(0.01)
        return q

    def answer(fi, root, text, option, *, content=SIX, divergence=L.NONE, action=L.CONFIRM, pid=None):
        pid = pid or L.record_prompt(root, text, session="s")["id"]
        return IV.write_spec(1, content, text, getter=fi.get, updater=fi.update, cats=CATS, gate=True,
                             ledger_root=root, divergence=divergence, divergence_reason="사용자 선택",
                             answer_context={"prompt_id": pid, "action": action, "option": option}), pid

    def status(root, qid):
        return next(x for x in L._load(root)["questions"] if x["id"] == qid)["status"]

    with tempfile.TemporaryDirectory(prefix="ax-light-") as d:
        root = Path(d)
        # 경량 선택 없이 등록한 스펙 질문 — 종전대로 스펙만
        fi = _spec_ready()
        before = len(fi.writes)
        pid = L.record_prompt(root, "스펙 보여줘", session="s")["id"]
        L.ask(root, 1, "spec", "이 스펙으로?", "확정", [], 85, prompt_id=pid, content=SIX)
        time.sleep(0.01)
        out, _ = answer(fi, root, "1", 1)
        check("미승인(경량 없음) → 스펙만", out["ok"] and out["next"] == "plan" and "lightweight" not in out
              and PB.parse(fi.body) is None and len(fi.writes) == before + 1, str(out))

    with tempfile.TemporaryDirectory(prefix="ax-light-") as d:
        root = Path(d)
        fi = _spec_ready()
        before = len(fi.writes)
        q = ask(root)
        check("질문에 스펙과 실행 범위가 보인다", "### 완료 조건" in q["question"] and "docs/b c.md" in q["question"],
              q["question"])
        out, _ = answer(fi, root, "2", 2, divergence=L.FLIP)
        check("일반 절차 선택 → 스펙만 · 플랜 없음", out["ok"] and out["next"] == "plan" and "lightweight" not in out
              and PB.parse(fi.body) is None and len(fi.writes) == before + 1, str(out))

    with tempfile.TemporaryDirectory(prefix="ax-light-") as d:
        root = Path(d)
        fi = _spec_ready()
        before = len(fi.writes)
        q = ask(root)
        changed = SIX.replace("안 함", "조금 함")
        check("등록한 스펙과 다른 내용 거절", _raises(lambda: answer(fi, root, "1", 1, content=changed), "등록한 스펙과 다르다")
              and len(fi.writes) == before and status(root, q["id"]) == "open")
        check("1번에 어긋남이 있으면 거절", _raises(lambda: answer(fi, root, "1번, 파일 하나 더", 1, divergence=L.ADD),
                                            "다시 승인") and len(fi.writes) == before)
        check("원문 번호와 선택 불일치 거절", _raises(lambda: answer(fi, root, "2", 1), "일치하는 보기 번호")
              and len(fi.writes) == before)
        out, _ = answer(fi, root, "범위를 더 보자", 0, action=L.FOLLOWUP, divergence=L.ADD)
        check("후속 질문이면 아무것도 안 쓴다", out["status"] == "followup_required" and len(fi.writes) == before
              and PB.parse(fi.body) is None, str(out))

    with tempfile.TemporaryDirectory(prefix="ax-light-") as d:
        root = Path(d)
        fi = _spec_ready()
        before = len(fi.writes)
        q = ask(root)
        fi.answer = "[주의] 레드마인 갱신 실패"
        pid = L.record_prompt(root, "1", session="s")["id"]
        try:
            answer(fi, root, "1", 1, pid=pid)
            ok = False
        except IV.InterviewTransportError:
            ok = True
        check("전송 실패는 전송 오류 · 질문은 열린 채", ok and status(root, q["id"]) == "open"
              and PB.parse(fi.body) is None)
        fi.answer = ""
        out, _ = answer(fi, root, "1", 1, pid=pid)
        check("[중요] 같은 입력으로 재시도 성공", out["ok"] and out["lightweight"] == q["id"]
              and out["next"] == "plan_start" and status(root, q["id"]) == "answered", str(out))
        check("[중요] 스펙+플랜을 한 번의 갱신으로", len(fi.writes) == before + 2 and fi.writes[-2][0] == fi.writes[-1][0],
              str(len(fi.writes)))
        plan = PB.parse(fi.body)
        from master import spec_block as SB
        check("스펙 영역이 그대로", SB.parse(fi.body) == SIX)
        check("경량 표지 = 승인 질문", plan is not None and plan.lightweight_approval == q["id"])
        check("[중요] 승인 범위 글자 그대로", PB.lightweight_scope(plan) == {"paths": LIGHT["paths"],
                                                                     "checks": LIGHT["checks"]},
              str(plan and plan.tasks))
        check("구현·검증·마감 대기", [(t.id, t.state, t.deps) for t in plan.tasks]
              == [("T1", "대기", []), ("T2", "대기", ["T1"]), ("T3", "대기", ["T2"])])
        note = fi.journals[-1]["notes"]
        check("노트: 스펙 + 경량 플랜 · 질문 ID · 범위 · 확신도", "경량 플랜 등록" in note and q["id"] in note
              and "docs/b c.md" in note and "## 확신도" in note and "## 사용자 답\n\n1" in note, note)
        body_once = fi.body
        check("이미 쓴 뒤 같은 답 재호출은 거절(본문 그대로)", _raises(lambda: answer(fi, root, "1", 1), "")
              and fi.body == body_once)

        # #1263 — 스펙 인터뷰 재승인: 새 질문(새 범위) 1번이면 기존 경량 플랜을 교체한다
        wider = {**LIGHT, "paths": LIGHT["paths"] + ["master/c.py"]}
        q2 = ask(root, light=wider)
        n0 = len(fi.writes)
        out, _ = answer(fi, root, "1", 1)
        plan = PB.parse(fi.body)
        check("[중요] #1263 경량 재승인 → 새 질문·새 범위로 교체", out["ok"] and out["lightweight"] == q2["id"]
              and plan.lightweight_approval == q2["id"]
              and PB.lightweight_scope(plan)["paths"] == wider["paths"] and len(fi.writes) == n0 + 1, str(out))
        check("#1263 교체 뒤 태스크 대기 · 스펙 그대로 · 플랜 영역 하나",
              [(t.id, t.state) for t in plan.tasks] == [("T1", "대기"), ("T2", "대기"), ("T3", "대기")]
              and SB.parse(fi.body) == SIX and fi.body.count("ax:plan:begin") == 1, fi.body[-400:])
        ask(root)
        body_now = fi.body
        check("#1263 경량 플랜이 있으면 일반 절차(2번) 답은 거절 · 본문 그대로",
              _raises(lambda: answer(fi, root, "2", 2, divergence=L.FLIP), "경량 재승인") and fi.body == body_now)


def test_inherited_constraints_1190():
    """`#1190` — 조사 단계는 이어받은 제약 목록(또는 「없음」)이 있어야 기록된다."""
    def at_investigate():
        fi = FakeIssue()
        _rec(fi, "classify", "bug")
        return fi

    fi = at_investigate()
    before = len(fi.notes)
    check("#1190 인자 없음 → 거절", _raises(lambda: _rec(fi, "investigate", constraints=None), "이어받은 제약 목록이 없다"))
    check("#1190 빈 목록 → 거절", _raises(lambda: _rec(fi, "investigate", constraints=[]), "이어받은 제약 목록이 없다"))
    check("#1190 「없음」 밖 문자열 → 거절", _raises(lambda: _rec(fi, "investigate", constraints="모름"), "아니면 목록"))
    check("#1190 source 누락 → 거절",
          _raises(lambda: _rec(fi, "investigate", constraints=[{"forbids": "x"}]), "1번의 source 가 비었다"))
    check("#1190 forbids 빈칸 → 거절",
          _raises(lambda: _rec(fi, "investigate", constraints=[{"source": "#838", "forbids": " "}]),
                  "1번의 forbids 가 비었다"))
    check("#1190 항목이 객체가 아님 → 거절",
          _raises(lambda: _rec(fi, "investigate", constraints=["#838"]), "항목(객체)이 아니다"))
    check("#1190 모르는 칸 → 거절",
          _raises(lambda: _rec(fi, "investigate", constraints=[{"source": "a", "forbids": "b", "why": "c"}]),
                  "모르는 칸"))
    check("#1190 거절은 노트를 안 남긴다", len(fi.notes) == before, str(fi.notes[before:]))
    check("#1190 거절 뒤에도 다음은 조사", IV.state_of(fi.journals, CATS).next == "investigate")

    out = _rec(fi, "investigate", constraints=" 없음 ")
    check("#1190 「없음」 → 기록", out["ok"] and out["next"] == "specify", str(out))
    check("#1190 「없음」 은 노트에 표시", "## 이어받은 제약\n\n없음" in fi.notes[-1], fi.notes[-1])

    fi = at_investigate()
    items = [{"source": "#838 · f0e8a82", "forbids": "agy 의 저장소 파일 쓰기",
              "allows": "등록 정본 문서 1개"}, {"source": "리포트 126", "forbids": "커밋·push"}]
    out = _rec(fi, "investigate", constraints=items)
    note = fi.notes[-1]
    check("#1190 목록 → 기록", out["ok"] and out["next"] == "specify", str(out))
    check("#1190 목록이 노트에 표시",
          "1. 출처: #838 · f0e8a82 · 금지 대상: agy 의 저장소 파일 쓰기 · 허용 범위: 등록 정본 문서 1개" in note
          and "2. 출처: 리포트 126 · 금지 대상: 커밋·push" in note and "허용 범위" not in note.split("2. ")[1], note)
    check("#1190 제약 구획은 결과와 사용자 답 사이",
          note.index("## 결과") < note.index("## 이어받은 제약") < note.index("## 사용자 답"), note)
    check("#1190 조사 외 단계에 주면 거절",
          _raises(lambda: _rec(fi, "specify", constraints="없음"), "조사 단계에서만"))
    check("#1190 분류 단계에 주면 거절",
          _raises(lambda: _rec(FakeIssue(), "classify", "bug", constraints=items), "조사 단계에서만"))
    check("#1190 다른 단계 노트엔 제약 구획 없음", "## 이어받은 제약" not in fi.notes[0], fi.notes[0])


def test_inherited_constraints_route_1190():
    """`#1190` C3 — 실제 8101 앱(TestClient, 소켓 없음)이 인자를 받아 같은 판정을 낸다(Redmine·장부는 대역)."""
    import tempfile
    from pathlib import Path
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from master.task_queue import gates as G
    from master.task_queue import server as SV
    from master.task_queue.persistence import TaskIndex

    token = "master-" + "m" * 40
    fi = FakeIssue()
    _rec(fi, "classify", "bug")
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        with patch.object(SV, "TaskIndex", return_value=TaskIndex(root)), \
                patch.object(SV, "_bootstrap_log_rotation"), \
                patch.object(SV, "recover_stuck_works", return_value=[]), \
                patch.object(SV, "load_token", return_value=token), \
                patch("master.auth.load_role_token", return_value=""), \
                patch("threading.Thread.start"), patch("uvicorn.run") as run:
            SV._run_http_server(root, 0, "127.0.0.1")
        client = TestClient(run.call_args.args[0])
        head = {"Authorization": f"Bearer {token}"}
        base = {"issue_id": 1, "step": "investigate", "result": "조사", "user_answer": "맞다", "project": "AXCluster"}
        with patch.object(G.ServerContext, "_mount_gate", staticmethod(lambda *a, **k: (None, "AXCluster"))), \
                patch.object(IV, "_default_getter", fi.get), patch.object(IV, "_default_noter", fi.note), \
                patch.object(IV, "_ledger", lambda *a, **k: None):
            no = client.post("/api/v1/interview/step", json=base, headers=head)
            bad = client.post("/api/v1/interview/step", headers=head,
                              json={**base, "inherited_constraints": [{"source": "#838"}]})
            ok = client.post("/api/v1/interview/step", headers=head,
                             json={**base, "inherited_constraints": [{"source": "#838", "forbids": "쓰기"}]})
    got = no.json()
    check("#1190 8101 — 제약 없음 → 200 + interview_refused", no.status_code == 200 and got.get("ok") is False
          and got.get("status") == "interview_refused" and "이어받은 제약 목록이 없다" in got.get("why", ""), no.text)
    check("#1190 8101 — forbids 누락 → 거절", bad.json().get("status") == "interview_refused"
          and "forbids 가 비었다" in bad.json().get("why", ""), bad.text)
    check("#1190 8101 — 목록 → 기록 + 노트", ok.json().get("ok") is True and ok.json().get("next") == "specify"
          and "1. 출처: #838 · 금지 대상: 쓰기" in fi.notes[-1], ok.text)


def test_same_turn_rerecord_1273():
    """`#1273` — 같은 턴에서 해석 근거 없이 거절된 단계 기록은 같은 입력 ID 로 다시 부르면 기록된다."""
    import tempfile
    import time
    from pathlib import Path
    from master import interview_ledger as L

    fi = FakeIssue()
    with tempfile.TemporaryDirectory(prefix="ax-rerec-") as d:
        root = Path(d)
        start = L.record_prompt(root, "1273번 진행하자.", session="r")["id"]
        L.ask(root, 1, "classify", "분류는 버그?", "버그", ["수정"], 85, prompt_id=start)
        time.sleep(0.01)
        reply = L.record_prompt(root, "버그로 진행해", session="r")["id"]

        def rec(**kw):
            return IV.record(1, "classify", "버그로 분류", "버그로 진행해", category="bug", getter=fi.get,
                             noter=fi.note, cats=CATS, gate=True, ledger_root=root, **kw)

        first = _raises(lambda: rec(divergence=L.NONE, divergence_reason="추천 선택"), "답변 해석")
        check("#1273 해석 근거(answer_context) 없는 기록 → 거절 · 노트 없음", first and not fi.notes, str(fi.notes))
        again = rec(divergence=L.NONE, divergence_reason="추천 선택",
                    answer_context={"prompt_id": reply, "action": L.CONFIRM, "option": 1})
        check("#1273 같은 턴 같은 입력 ID 로 다시 기록 → ok · 다음 단계", again.get("ok") is True
              and again.get("next") == "investigate" and len(fi.notes) == 1, str(again))
        check("#1273 다시 기록 뒤 분류 질문이 닫혔다", not L.open_questions(root, 1), str(L.open_questions(root, 1)))


def test_ask_order_1273():
    """`#1273` — 앞 단계 미기록이면 다음 질문을 받지 않는다 · 기록된 단계 재질문·plan·decision 은 그대로 · 읽기 실패면 거절."""
    fi = FakeIssue()
    order = lambda stage, getter=None: IV.ask_order(1, stage, getter=getter or fi.get, cats=CATS)   # noqa: E731
    check("#1273 첫 질문 classify 허용", not _raises(lambda: order("classify"), "질문 순서"))
    check("#1273 분류 미기록 → investigate 질문 거절", _raises(lambda: order("investigate"), "다음 단계는 분류(classify)"))
    check("#1273 분류 미기록 → spec 질문 거절", _raises(lambda: order("spec"), "질문 순서"))
    check("#1273 plan·decision 은 보지 않는다", not _raises(lambda: order("plan"), "질문 순서")
          and not _raises(lambda: order("decision"), "질문 순서"))
    _rec(fi, "classify", "bug")
    check("#1273 분류 기록 뒤 investigate 허용", not _raises(lambda: order("investigate"), "질문 순서"))
    check("#1273 기록된 분류 다시 묻기 허용", not _raises(lambda: order("classify"), "질문 순서"))
    check("#1273 두 칸 앞 specify 거절", _raises(lambda: order("specify"), "다음 단계는 조사(investigate)"))
    check("#1273 읽기 실패 → 거절(fail-closed)",
          _raises(lambda: order("classify", getter=lambda n: {"error": "down"}), "읽지 못했다"))


def test_ask_order_route_1273():
    """`#1273` — 8101 질문 등록이 순서를 본다: 분류 미기록 investigate → 200 + interview_refused · 장부 무변경."""
    import tempfile
    from pathlib import Path
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from master import interview_ledger as IL
    from master.task_queue import gates as G
    from master.task_queue import server as SV
    from master.task_queue.persistence import TaskIndex

    token = "master-" + "m" * 40
    fi = FakeIssue()
    with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as led:
        root = Path(t)
        with patch.object(SV, "TaskIndex", return_value=TaskIndex(root)), \
                patch.object(SV, "_bootstrap_log_rotation"), \
                patch.object(SV, "recover_stuck_works", return_value=[]), \
                patch.object(SV, "load_token", return_value=token), \
                patch("master.auth.load_role_token", return_value=""), \
                patch("threading.Thread.start"), patch("uvicorn.run") as run:
            SV._run_http_server(root, 0, "127.0.0.1")
        client = TestClient(run.call_args.args[0])
        head = {"Authorization": f"Bearer {token}"}
        base = {"issue_id": 1, "question": "조사 결과 기록?", "recommended": "기록", "confidence": 80,
                "project": "AXCluster"}
        with patch.object(G.ServerContext, "_mount_gate", staticmethod(lambda *a, **k: (None, "AXCluster"))), \
                patch.object(IV, "_default_getter", fi.get), \
                patch.object(IL, "default_root", lambda *a, **k: Path(led)), \
                patch.object(IL, "gate_enabled", lambda *a, **k: False):
            bad = client.post("/api/v1/interview/ask", json={**base, "stage": "investigate"}, headers=head)
            ok = client.post("/api/v1/interview/ask", json={**base, "stage": "classify"}, headers=head)
            questions = [q["stage"] for q in IL._load(Path(led))["questions"]]
            for step, cat in (("classify", "bug"), ("investigate", ""), ("specify", ""), ("reproduce", ""),
                              ("impact", "")):
                _rec(fi, step, cat)
            nospec = client.post("/api/v1/interview/ask", json={**base, "stage": "spec"}, headers=head)
            spec = client.post("/api/v1/interview/ask", json={**base, "stage": "spec", "content": SIX}, headers=head)
    got = bad.json()
    check("#1273 8101 — 분류 미기록 investigate → interview_refused", bad.status_code == 200
          and got.get("ok") is False and got.get("status") == "interview_refused"
          and "질문 순서" in got.get("why", ""), bad.text)
    check("#1273 8101 — classify 는 등록 · 장부에 investigate 없음", ok.json().get("ok") is True
          and questions == ["classify"], ok.text + str(questions))
    check("#1273 8101 — spec 질문 본문 없음 → interview_refused", nospec.json().get("ok") is False
          and "스펙 본문" in nospec.json().get("why", ""), nospec.text)
    check("#1273 8101 — spec 질문 본문 전달 → 등록", spec.json().get("ok") is True
          and spec.json().get("content") == SIX.strip(), spec.text)


def test_refactor_short_path_1283():
    """`#1283` — 건강도 리팩터: 조사·명세 뒤 스펙 · 완료 조건에 「동작 보존」 없으면 거절 · 다른 분류는 관문 없음."""
    fi = FakeIssue()
    _rec(fi, "classify", "refactor")
    out = _rec(fi, "investigate")
    check("#1283 조사 뒤 명세", out["next"] == "specify", str(out))
    out = _rec(fi, "specify")
    check("#1283 명세 뒤 재현·파급 건너뜀 → 스펙", out["next"] == IV.SPEC
          and out["written"] == ["specify", "reproduce(건너뜀)", "impact(건너뜀)"], str(out))

    def spec(f, content):
        return IV.write_spec(1, content, "승인", getter=f.get, updater=f.update, cats=CATS, gate=False)
    check("#1283 동작 보존 줄 없음 → 거절·쓰기 0", _raises(lambda: spec(fi, SIX), "동작 보존")
          and "ax:spec:begin" not in fi.body, fi.body[-200:])
    elsewhere = SIX.replace("### 열린 결정\n\n없음", "### 열린 결정\n\n동작 보존은 나중")
    check("#1283 다른 절의 「동작 보존」은 세지 않는다", _raises(lambda: spec(fi, elsewhere), "동작 보존"))
    kept = SIX.replace("### 완료 조건\n\n", "### 완료 조건\n\n- K0 [통합] 동작 보존: 도구 76개 스키마 스냅샷 비교 · 기대: 동일 · 명령: python -m x\n")
    got = spec(fi, kept)
    check("#1283 동작 보존 줄 있음 → 기록", got["ok"] and got["category"] == "refactor"
          and "동작 보존: 도구 76개" in fi.body, str(got)[:300])
    other = _spec_ready()
    check("#1283 다른 분류는 관문 없음", spec(other, SIX)["ok"])


def test_review_fixes_1306():
    """#1306 — G 건너뛴 단계 질문은 기록으로 보지 않는다 · I 완료 조건 절은 하위 제목·펜스 안 # 줄에서 끊기지 않는다."""
    fi = FakeIssue()
    order = lambda stage: IV.ask_order(1, stage, getter=fi.get, cats=CATS)   # noqa: E731
    _rec(fi, "classify", "feature")
    _rec(fi, "investigate")
    out = _rec(fi, "specify")
    check("#1306 G 전제 — 신규는 재현을 건너뛴다", "reproduce(건너뜀)" in out["written"], str(out))
    check("#1306 G 건너뛴 reproduce 질문 거절", _raises(lambda: order("reproduce"), "질문 순서"))
    check("#1306 G 기록된 specify 재질문은 그대로", not _raises(lambda: order("specify"), "질문 순서"))
    spec = ("### 완료 조건\n\n- 검사\n\n#### 세부\n\n- 동작 보존: 스냅샷\n\n```\n# 주석\n동작 보존 예시\n```\n"
            "\n- 끝 줄\n\n### 열린 결정\n\n없음")
    got = IV._done_section(spec)
    check("#1306 I 하위 제목 아래도 완료 조건", "동작 보존: 스냅샷" in got, got)
    check("#1306 I 펜스 안 # 줄에서 끊기지 않는다", "끝 줄" in got and "# 주석" in got
          and "동작 보존 예시" in got, got)
    check("#1306 I 같은 레벨 다음 절에서 끝난다", "없음" not in got, got)
    other = "## 완료 조건\n\n- 검사\n\n# 다른 큰 절\n\n- 동작 보존"
    check("#1306 I 상위 레벨 제목에서 끝난다", "동작 보존" not in IV._done_section(other))


def test_spec_digest_note_1337():
    """#1337 D2 — 스펙 기록 노트에 승인 당시 스펙 해시 줄이 남고, 영역 글과 같은 해시다."""
    from master import spec_block as SB
    fi = _spec_ready()
    got = IV.write_spec(1, SIX, "승인", getter=fi.get, updater=fi.update, cats=CATS, gate=False)
    note = fi.journals[-1]["notes"]
    m = SB.DIGEST_RE.search(note)
    check("#1337 스펙 노트 해시 줄 = 영역 글 해시", got["ok"] and m and m.group(1) == SB.digest(SB.parse(fi.body)),
          note[-200:])


def test_shut_questions_1502():
    """`#1502` — 답을 기록할 수 없는 질문은 등록하지 않고, 남은 질문은 기록할 길이 없을 때만 까닭과 함께 닫는다."""
    import tempfile
    from master import interview_ledger as L
    from master import plan_proposal as PP
    from master import spec_block as SB

    def order(stage):
        return lambda: IV.ask_order(1, stage, getter=fi.get, cats=CATS)

    fi = _spec_ready()
    check("#1502 스펙 없이 플랜 질문 거절", _raises(order("plan"), "스펙 영역이 없다"))
    fi.body = SB.put(fi.body, SIX)
    check("#1502 스펙 뒤 단계 질문 거절", _raises(order("impact"), "스펙 영역이 이미"))
    check("#1502 스펙 고치기는 등록", not _raises(order("spec"), ""))
    check("#1502 제안 없이 플랜 질문 거절", _raises(order("plan"), "플랜 제안이 없다"))
    PP.propose(1, [{"id": "T1", "goal": "목표"}], ["확인"], "까닭", getter=fi.get, noter=fi.note)
    check("#1502 제안 뒤 플랜 질문은 등록", not _raises(order("plan"), ""))
    fi.body = PB.append(fi.body, [PB.IssuePlanTask("T1", "대기", "목표")])
    check("#1502 플랜이 있으면 스펙 질문 거절 · 쓸 도구를 알린다", _raises(order("spec"), "spec_cases_tool"))
    check("#1502 결정 질문은 등록", not _raises(order("decision"), ""))
    with tempfile.TemporaryDirectory() as root:
        def left(stage, session="s"):
            pid = L.record_prompt(root, "보여줘", session=session)["id"]
            return L.ask(root, 1, stage, "이대로 할까요?", "한다", [], 90, prompt_id=pid,
                         content=SIX if stage == "spec" else "")["id"]

        def close(qid, why="기록할 길이 없다", get=None):
            pid = L.record_prompt(root, "닫아", session="s")["id"]
            return IV.close_question(1, qid, why, prompt_id=pid, ledger_root=root, getter=get or fi.get, noter=fi.note)

        def blocked():
            return L.stop_check(root, active_issue=None, verdict=None, session="s")["block"]

        spec, notes = left("spec"), len(fi.journals)
        check("#1502 까닭 없이 닫지 않는다", _raises(lambda: close(spec, " "), "까닭이 비었다"))
        check("#1502 모르는 번호면 열린 질문을 알린다", _raises(lambda: close(""), f"{spec}(spec)"))
        check("#1502 닫기 전에는 멈춤 훅이 막는다", blocked() and len(fi.journals) == notes)
        got = close(spec)
        check("#1502 닫고 노트를 남긴다", got["ok"] and fi.journals[-1]["notes"].startswith(IV.CLOSE_MARK)
              and "기록할 길이 없다" in fi.journals[-1]["notes"], str(got))
        check("#1502 닫은 뒤에는 막지 않는다", not blocked())
        mine, other = left("decision"), left("decision", "t")
        check("#1502 기록할 수 있는 질문은 닫지 않는다", _raises(lambda: close(mine), "기록할 수 있다")
              and _raises(lambda: close(other), "기록할 수 있다"))
        done = lambda n: {**fi.get(n), "status": "완료"}                                          # noqa: E731
        check("#1502 닫힌 일감 — 다른 세션이 남긴 것만 닫는다", close(other, get=done)["ok"]
              and _raises(lambda: close(mine, get=done), "기록할 수 있다"))


def main() -> int:
    for fn in (test_shut_questions_1502, test_spec_digest_note_1337, test_review_fixes_1306, test_feature_full_flow_with_skip, test_wayfinder_ask_on_feature_classify_982, test_bug_has_reproduce, test_rejections,
               test_redo_latest_wins_and_invalidates_later, test_resume_after_interrupt,
               test_write_failure_is_transport_error, test_foreign_marks_ignored,
               test_missing_skip_note_does_not_deadlock, test_record_decision_1057,
               test_lightweight_spec_1198, test_inherited_constraints_1190,
               test_inherited_constraints_route_1190, test_ask_order_1273, test_ask_order_route_1273,
               test_same_turn_rerecord_1273, test_refactor_short_path_1283):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_interview: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
