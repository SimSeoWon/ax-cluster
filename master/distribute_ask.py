"""플랜 다음에 분산 작업으로 할지 묻게 한다 (`#1474`).

작업할 클래스가 둘 이상이면 플랜 제안의 응답이 물을 것을 싣고(`ask`), 요청자가 사용자의 답 없이 직접 시작하면
거절한다(`start`). 사용자가 정한 기준은 새로 만들든 고치든 클래스 둘이다(2026-12-25). 클래스는 플랜 태스크의
대상에서 센다. 머리말과 본문은 한 클래스이고, 검사 파일과 문서는 세지 않는다.
"""
from __future__ import annotations

import re

from master import issue_lock
from master import plan_block as PB
from master import user_said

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


def _key(issue_id, need: dict) -> str:
    return f"distribute:{issue_id}:{'/'.join(need['classes'])}"


def shown(root, issue_id, need: dict, prompt_id: str) -> str:
    """물을 것을 지금 창에 줬다고 적는다 (`#1479`) → 못 적은 까닭."""
    try:
        user_said.shown(root, _key(issue_id, need), prompt_id=prompt_id)
    except user_said.SaidError as e:
        return str(e)
    return ""


def start_here(issue_id, prompt_id: str, run, *, root, getter, noter) -> dict:
    """마스터에서 바로 시작하는 일감도 같은 답을 받는다(`#1479`). `run()` 이 실제 시작이다."""
    n = int(issue_id)
    active, paused, _nodes = issue_lock.snapshot(root)
    state = "active" if active else "paused" if n in paused else "free"     # 다른 일감이 하는 중이면 `run` 이 거절한다
    return start(n, prompt_id, False, lambda only: {"ok": True, "lock_state": state} if only else run(),
                 root=root, getter=getter, noter=noter)


def start(issue_id, prompt_id: str, check_only: bool, run, *, root, getter, noter) -> dict:
    """요청자의 시작을 부르기 전에 사용자의 답이 있는지 본다.

    답은 지금 턴의 입력 번호로 받아 입력 기록에서 원문을 읽는다(`#1479`). 물은 적이 없으면 물을 말을 돌려주고 보였다고 적는다.
    `run(check_only)` 이 실제 시작이다. 하던 일감과 보류한 일감은 이미 정한 것이라 다시 묻지 않는다.
    """
    got = run(True)
    if not got.get("ok") or got.get("lock_state") != "free":
        return got if check_only or not got.get("ok") else run(False)
    plan = PB.parse(getter(issue_id).get("description") or "")
    need = ask(t.target for t in plan.tasks) if plan else None
    answer = ""
    if need:
        try:
            answer = " ".join(user_said.said(root, prompt_id, _key(issue_id, need), "start")["text"].split())
        except user_said.SaidError as e:
            shown(root, issue_id, need, prompt_id)
            return {"ok": False, "issue_id": issue_id, "step": "distribute", **need,
                    "why": f"분산 작업으로 할지 물은 답이 없다 — {e}. 분산하지 않겠다고 답하면 그 턴의 prompt_id 로 다시 부른다"}
    if check_only:
        return got
    got = run(False)
    if need and got.get("ok"):
        said = str(noter(issue_id, notes=NOTE.format(n=len(need["classes"]), names=" · ".join(need["classes"]), answer=answer)))
        if said.startswith("[주의]"):
            got["warning"] = f"분산하지 않기로 한 말을 적지 못했다 — {said}"
    return got
