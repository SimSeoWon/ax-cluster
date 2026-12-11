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


def _rec(fi: FakeIssue, step: str, cat: str = "", result: str = "결과", answer: str = "맞다"):
    return IV.record(1, step, result, answer, category=cat, getter=fi.get, noter=fi.note, cats=CATS)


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
    check("분류 목록이 문서에서", {c["name"] for c in st["categories"]} == {"bug", "modify", "feature", "verify"})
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
       "### 범위·비범위\n\n안 함\n\n### 완료 조건\n\n검사\n\n### 열린 결정\n\n없음")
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
        L.ask(root, 1, "spec", "이 스펙으로?", "확정", [], 85, prompt_id=pid)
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
        check("이미 쓴 뒤 재호출은 플랜 있음 거절", _raises(lambda: answer(fi, root, "1", 1), "플랜 영역이 이미"))


def main() -> int:
    for fn in (test_feature_full_flow_with_skip, test_wayfinder_ask_on_feature_classify_982, test_bug_has_reproduce, test_rejections,
               test_redo_latest_wins_and_invalidates_later, test_resume_after_interrupt,
               test_write_failure_is_transport_error, test_foreign_marks_ignored,
               test_missing_skip_note_does_not_deadlock, test_record_decision_1057,
               test_lightweight_spec_1198):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_interview: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
