"""플랜 다음에 분산 작업으로 할지 묻게 한다 (`#1474`).

작업할 클래스가 둘 이상이면 플랜 제안의 응답이 물을 것을 싣고(`ask`), 요청자가 사용자의 답 없이 직접 시작하면
거절한다(`start`). 사용자가 정한 기준은 새로 만들든 고치든 클래스 둘이다(2026-12-25). 클래스는 플랜 태스크의
대상에서 센다. 머리말과 본문은 한 클래스이고, 검사 파일과 문서는 세지 않는다.
"""
from __future__ import annotations

import re

from master import plan_block as PB

ENOUGH = 2
QUESTION = "작업할 클래스가 {n}개다({names}). 분산 작업으로 할까요?"
NOTE = "분산 작업을 제안했고 직접 하기로 했다. 클래스 {n}개: {names}\n사용자: {answer}"
_FILE = re.compile(r"[\w./\\-]*?(\w+)\.(?:hpp|cpp|cc|py|h|c)\b(?:\s*/\s*\.\w+)*", re.A)
_NAME = re.compile(r"\b[UAFSI]([A-Z]\w*[a-z]\w*)", re.A)
_TEST = re.compile(r"(?i)^(test|check)_|_test$|Tests?$|^__init__$")


def classes(targets) -> list[str]:
    """대상에 적힌 클래스들. 파일은 이름으로, 파일 없이 적은 언리얼 클래스는 앞 글자를 떼고 센다."""
    found: dict[str, None] = {}
    for target in targets:
        text = str(target or "")
        for name in [*_FILE.findall(text), *_NAME.findall(_FILE.sub(" ", text))]:
            if not _TEST.search(name):
                found.setdefault(name)
    return list(found)


def ask(targets) -> dict | None:
    """분산 작업을 물어야 하면 센 클래스와 물을 말. 아니면 None."""
    names = classes(targets)
    if len(names) < ENOUGH:
        return None
    return {"classes": names, "question": QUESTION.format(n=len(names), names=" · ".join(names))}


def start(issue_id, answer: str, check_only: bool, run, *, getter, noter) -> dict:
    """요청자의 시작을 부르기 전에 사용자의 답이 있는지 본다.

    `run(check_only)` 이 실제 시작이다. 하던 일감과 보류한 일감은 이미 정한 것이라 다시 묻지 않는다.
    """
    got = run(True)
    if not got.get("ok") or got.get("lock_state") != "free":
        return got if check_only or not got.get("ok") else run(False)
    plan = PB.parse(getter(issue_id).get("description") or "")
    need = ask(t.target for t in plan.tasks) if plan else None
    answer = " ".join((answer or "").split())
    if need and not answer:
        return {"ok": False, "issue_id": issue_id, "step": "distribute", **need,
                "why": "분산 작업으로 할지 사용자에게 묻지 않았다. 분산하지 않겠다고 하면 그 말을 distribute_answer 에 싣는다"}
    if check_only:
        return got
    got = run(False)
    if need and got.get("ok"):
        said = str(noter(issue_id, notes=NOTE.format(n=len(need["classes"]), names=" · ".join(need["classes"]), answer=answer)))
        if said.startswith("[주의]"):
            got["warning"] = f"분산하지 않기로 한 말을 적지 못했다 — {said}"
    return got
