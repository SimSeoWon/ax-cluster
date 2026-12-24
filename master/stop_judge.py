"""Stop 훅 멈춤 판정 본체 (`#1364` — `interview_ledger` 에서 옮겼다).

`#1039`: plan_start 가 resume 을 줬는데 지휘자가 「재개했다」고 말하고 턴을 끝냈다. 막는 장치가 없었다.
Stop 훅은 같은 세션의 미처리 인터뷰 답과 활성 작업의 resume/next 를 함께 확인한다. 장부 읽기·쓰기·잠금은
질문 장부(`interview_ledger`)의 것을 그대로 쓰고, 호출 입구(`stop_check`·가드 실패 고지)는 장부에 남았다.
장부는 이 모듈의 이름(`STOP_WORDS`·`MAX_BLOCKS`·`_stop_check`)을 같은 이름으로 다시 노출한다.
[중요] 사유 문장은 사실만 적는다 — 훅 경로 글의 명령형은 주입으로 거부된다(CLAUDE.md). 무엇을 할지는 스킬이 말한다.
"""
from __future__ import annotations

STOP_WORDS = ("멈춰", "멈추", "멈춤", "중단", "그만", "스톱", "stop", "보류", "마무리", "인수인계", "끝내", "기다려",
              "잠깐", "나중에")
MAX_BLOCKS = 3                                        # 같은 세션 연속 차단 상한 — 넘으면 통과시키고 기록한다


def _stop_check(root, *, active_issue, verdict: dict | None, session: str = "") -> dict:
    """멈춤 판정 본체 — `stop_check` 가 가드 실패 고지를 덧붙인다.

    판정 순서(`#1333`·`#1337`·`#1362`): 사용자 멈춤 → 답 대기 질문 → 재기동 뒤 E2E 실패 → 같은 세션의 미처리 답 →
    일감 진행(`resume`·`next`). 막을 때마다 세션별 연속 차단 수를 세고 상한을 넘으면 통과시킨다.
    """
    n = int(active_issue) if active_issue else None
    v = (verdict or {}).get("verdict", "")
    tasks = (verdict or {}).get("tasks") or []
    session = str(session or "")[:80]
    if not session and (n is None or v not in ("resume", "next")):
        return {"block": False, "reason": f"#{n} 판정 {v or '모름'}" if n else "활성 일감 없음"}
    with L._locked(root):
        data = L._load(root)
        last, question, hidden = _stop_context(data, session)
        early = _stop_early(question, last, hidden, n)
        if early:
            return early
        post = [r for r in data.get("post_e2e", []) if r.get("status") == "open"]
        if post and not hidden:                          # #1333 — 재기동 뒤 E2E 실패는 사람이 Y/N 으로 정리할 때까지 멈춘다
            return _stop_post_e2e(root, data, session, post[0])
        if hidden:
            question = hidden
        pending = (question and question["stage"] in L.GATED and last and last["at"] > question["at"]
                   and question["status"] in ("open", "followup_required"))
        got = _stop_reason(question, last, pending, n, v, tasks)
        if isinstance(got, dict):
            return got
        n, v, tasks, reason = got
        bound = bool(pending) or _worked_on(data, session, n)
        count = _count_block(root, data, session)
        if count is None:
            return {"block": False, "reason": f"#{n} 연속 차단 상한 {MAX_BLOCKS} — 통과(기록됨)", "overflow": True}
    return {"block": True, "reason": f"{reason} ({count}/{MAX_BLOCKS})", "issue_id": n,
            "verdict": v, "tasks": tasks, "session_bound": bound}


def _worked_on(data: dict, session: str, n) -> bool:
    """이 세션이 그 일감으로 등록한 질문이 장부에 있는가 — 질문의 상태·단계는 가리지 않는다(`#1431`).

    세션이 비어 있으면 작업 중으로 보지 않는다. 다른 세션·다른 일감의 질문은 세지 않는다.
    """
    if not session or n is None:
        return False
    return any(q.get("session") == session and str(q.get("issue_id")) == str(n)
               for q in data.get("questions", []))


def _stop_context(data: dict, session: str):
    """(이 세션의 최신 입력, 최신 질문, 가려진 미기록 답 질문) — 세션이 없으면 셋 다 없다."""
    last = next((p for p in reversed(data["prompts"]) if session and p.get("session") == session), None)
    question = next((q for q in reversed(data["questions"]) if session and q.get("session") == session), None)
    # #1273 — 다음 질문을 등록해도 같은 일감의 앞 질문에 기록 안 된 답이 있으면 가려지지 않는다
    mine = [q for q in data["questions"]
            if question and q.get("session") == session and q["issue_id"] == question["issue_id"]]
    # 같은 단계에 뒤 질문(후속 질문)이 있으면 앞 질문은 그것으로 넘어갔다
    hidden = question and last and next(
        (q for i, q in reversed(list(enumerate(mine)))
         if q is not question and q["stage"] in L.GATED and q["status"] in ("open", "followup_required")
         and last["at"] > q["at"] and not any(o["stage"] == q["stage"] for o in mine[i + 1:])),
        None)
    return last, question, hidden


def _stop_early(question, last, hidden, n) -> dict | None:
    """막지 않는 앞 판정 — 이 턴의 사용자 멈춤 답, 아직 답이 오지 않은 질문."""
    if question and question["status"] == "stopped" and last and question.get("prompt_id") == last["id"]:
        return {"block": False, "reason": f"#{question['issue_id']} 사용자 멈춤 지시"}
    if (not hidden and question and question["status"] == "open"
            and (last is None or last["at"] < question["at"])
            and (question["stage"] in L.GATED or question["issue_id"] == n)):
        return {"block": False, "reason": f"#{question['issue_id']} 답 대기 질문 {question['stage']}"}
    return None


def _stop_post_e2e(root, data: dict, session: str, row: dict) -> dict:
    """재기동 뒤 E2E 실패 기록이 열려 있으면 막는다 — 연속 차단 상한을 넘으면 통과(기록됨)."""
    reason = L.post_e2e_reason(row)
    count = _count_block(root, data, session)
    if count is None:
        return {"block": False, "reason": f"{reason} — 연속 차단 상한 {MAX_BLOCKS}(기록됨)", "overflow": True}
    return {"block": True, "reason": f"{reason} ({count}/{MAX_BLOCKS})", "issue_id": row["issue_id"],
            "verdict": "post_e2e", "tasks": [], "session_bound": True}


def _stop_reason(question, last, pending, n, v: str, tasks: list):
    """막을 사유 `(일감, 판정, 태스크, 사유)` — 막지 않으면 통과 판정 사전."""
    if pending:
        n = question["issue_id"]
        text = last["text"].strip().casefold()
        # decision 은 진행 중 결정이라 일감 진행과 같은 부분 일치로 멈춤 지시를 본다(#1057).
        if (text in STOP_WORDS if question["stage"] != "decision"
                else any(w in text for w in STOP_WORDS)):
            return {"block": False, "reason": f"#{n} 사용자 멈춤 지시"}
        where = "결정 질문" if question["stage"] == "decision" else f"{question['stage']} 인터뷰"
        return n, "interview", [], f"[AX 멈춤 판정] #{n} {where}에 같은 세션의 미처리 답변이 있음"
    if n is None:
        return {"block": False, "reason": "활성 일감 없음"}
    if v not in ("resume", "next"):
        return {"block": False, "reason": f"#{n} 판정 {v or '모름'}"}
    if last and any(w in last["text"].casefold() for w in STOP_WORDS):
        return {"block": False, "reason": f"#{n} 사용자 멈춤 지시"}
    return n, v, tasks, (f"[AX 멈춤 판정] #{n} 일감 잠금 활성 · plan_start 판정 {v} · 대상 태스크 "
                         f"{', '.join(tasks) or '-'} · 답 대기 질문 없음 · 실패 장부 stop 아님 · 사용자 멈춤 지시 없음")


def _count_block(root, data: dict, session: str) -> int | None:
    """세션의 연속 차단 수를 하나 올려 저장한다 — 상한을 넘으면 0 으로 되돌리고 None(통과)."""
    blocks = data.setdefault("stop_blocks", {})
    key = session or "-"
    count = int(blocks.get(key, 0)) + 1
    if count > MAX_BLOCKS:
        blocks[key] = 0
        L._save(root, data)
        return None
    blocks[key] = count
    L._save(root, data)
    return count


# 장부가 끝에서 이 모듈의 이름을 다시 노출하므로 장부 import 는 맨 끝에 둔다(어느 쪽을 먼저 불러도 순환이 풀린다).
from master import interview_ledger as L  # noqa: E402
