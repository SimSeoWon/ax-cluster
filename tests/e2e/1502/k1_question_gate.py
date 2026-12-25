"""`#1502` K1 — 답을 기록할 수 없는 질문이 등록되는가, 남은 질문을 닫을 수 있는가.

임시 장부와 메모리 일감으로 돈다. 실제 Redmine 과 운영 장부에 닿지 않는다.
"""
from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master")]
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

import test_interview as T                          # noqa: E402
from master import interview as IV                  # noqa: E402
from master import interview_ledger as L            # noqa: E402
from master import plan_block as PB                 # noqa: E402
from master import plan_proposal as PP              # noqa: E402
from master import spec_block as SB                 # noqa: E402

rows = []
TASK = [{"id": "T1", "goal": "목표"}]


def see(name: str, want, got) -> None:
    rows.append(want == got)
    print(f"{'됨' if want == got else '안 됨'} · {name} · 기대 {want} · 실제 {got}")


def issue(*, spec=False, proposal=False, plan="", steps=True, closed=False):
    """그 상태의 메모리 일감. `plan` 은 "보통"·"경량"·"경량 마감" 중 하나다."""
    fi = T.FakeIssue()
    if steps:
        for step, cat in (("classify", "bug"), ("investigate", ""), ("specify", ""), ("reproduce", ""), ("impact", "")):
            T._rec(fi, step, cat)
    if spec:
        fi.body = SB.put(fi.body, T.SIX)
    if proposal:
        PP.propose(1, TASK, ["확인"], "까닭", getter=fi.get, noter=fi.note)
    if plan:
        if plan == "보통":
            fi.body = PB.append(fi.body, [PB.IssuePlanTask("T1", "대기", "목표")])
        else:
            fi.body = IV._lightweight_body(fi.body, "0" * 12, T.LIGHT)
        if plan == "경량 마감":
            tasks = [replace(t, state="완료", evidence="근거") for t in PB.parse(fi.body).tasks]
            fi.body = PB.replace(fi.body, tasks)
    real = fi.get
    fi.get = lambda n: {**real(n), "status": "완료" if closed else "진행", "closed": closed}
    return fi


def order(fi, stage: str) -> str:
    try:
        IV.ask_order(1, stage, getter=fi.get, cats=T.CATS)
    except IV.InterviewError:
        return "거절"
    return "등록"


def asking() -> None:
    ready = issue()
    see("인터뷰를 마침 — 기록한 단계를 다시 묻는다", "등록", order(ready, "impact"))
    see("인터뷰를 마침 — 스펙", "등록", order(ready, "spec"))
    see("스펙이 없다 — 플랜", "거절", order(ready, "plan"))
    see("처음 — 분류", "등록", order(issue(steps=False), "classify"))
    spec = issue(spec=True)
    see("스펙이 있다 — 분류", "거절", order(spec, "classify"))
    see("스펙이 있다 — 스펙 고치기", "등록", order(spec, "spec"))
    see("제안이 없다 — 플랜", "거절", order(spec, "plan"))
    see("스펙과 제안이 있다 — 플랜", "등록", order(issue(spec=True, proposal=True), "plan"))
    plan = issue(spec=True, proposal=True, plan="보통")
    see("플랜이 있다 — 스펙 (#1473)", "거절", order(plan, "spec"))
    see("플랜이 있다 — 분류", "거절", order(plan, "classify"))
    see("플랜이 있다 — 플랜 고치기", "등록", order(plan, "plan"))
    see("플랜이 있다 — 결정", "등록", order(plan, "decision"))
    see("인터뷰 없이 플랜만 있다 — 분류", "거절", order(issue(plan="보통", steps=False), "classify"))
    see("제안 없이 플랜만 있다 — 플랜", "거절", order(issue(spec=True, plan="보통"), "plan"))
    light = issue(spec=True, plan="경량")
    see("경량 플랜 — 스펙으로 다시 승인", "등록", order(light, "spec"))
    see("경량 플랜 — 플랜", "거절", order(light, "plan"))
    see("마감한 경량 플랜 — 스펙", "거절", order(issue(spec=True, plan="경량 마감"), "spec"))


def left(root, stage: str, session: str = "me") -> str:
    """답은 왔는데 기록하지 못한 질문 하나를 남긴다 → 질문 번호."""
    pid = L.record_prompt(root, "보여줘", session=session)["id"]
    qid = L.ask(root, 1, stage, "이대로 할까요?", "한다", ["고친다"], 90, prompt_id=pid,
                **({"content": T.SIX} if stage == "spec" else {}))["id"]
    L.record_prompt(root, "그렇게 해", session=session)
    return qid


def blocked(root, session: str = "me") -> bool:
    return L.stop_check(root, active_issue=None, verdict=None, session=session)["block"]


def close(root, fi, qid: str, why: str = "답을 기록할 길이 없다") -> str:
    if not hasattr(IV, "close_question"):
        return "도구 없음"
    pid = L.record_prompt(root, "닫아", session="me")["id"]
    try:
        IV.close_question(1, qid, why, prompt_id=pid, getter=fi.get, noter=fi.note, ledger_root=root)
    except IV.InterviewError:
        return "거절"
    return "닫음"


def closing() -> None:
    def case(name, want, fi, stage, *, session="me", after=None, **kw):
        with tempfile.TemporaryDirectory(prefix="ax-1502-") as td:
            qid = left(td, stage, session)
            got = close(td, fi, qid, **kw)
            see(name, want, got)
            if after is not None:
                L.record_prompt(td, "다음 일", session=session)
                see(f"{name} — 다음 턴에 멈춤 훅이 막는가", after, blocked(td, session))

    plan = issue(spec=True, proposal=True, plan="보통")
    case("플랜이 있는 일감의 스펙 질문을 닫는다", "닫음", plan, "spec", after=False)
    case("까닭이 비었다", "거절", plan, "spec", why=" ", after=True)
    case("답을 기록할 수 있는 스펙 질문", "거절", issue(), "spec", after=True)
    case("답을 기록할 수 있는 결정 질문", "거절", plan, "decision", after=True)
    case("닫힌 일감에 다른 세션이 남긴 결정 질문", "닫음", issue(closed=True), "decision", session="other")
    case("닫힌 일감에 이 세션이 남긴 결정 질문", "거절", issue(closed=True), "decision", after=True)
    case("열린 일감에 다른 세션이 남긴 결정 질문", "거절", plan, "decision", session="other")
    broken = issue(plan="보통")
    broken.get = lambda n: {"error": "down"}
    case("일감을 읽지 못했다", "거절", broken, "spec", after=True)
    with tempfile.TemporaryDirectory(prefix="ax-1502-") as td:
        qid = left(td, "spec")
        close(td, plan, qid)
        see("이미 닫은 질문과 없는 질문", ["거절", "거절"], [close(td, plan, qid), close(td, plan, "f" * 12)])


if __name__ == "__main__":
    asking()
    closing()
    print(f"{sum(rows)}/{len(rows)}")
    raise SystemExit(0 if all(rows) else 1)
