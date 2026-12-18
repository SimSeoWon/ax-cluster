"""코드 건강도 진단 조회와 사람 결정 기록 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json
from typing import Literal

from .app import _fail, mcp


@mcp.tool()
def health_suspects_tool(project: str = "") -> str:
    """코드베이스에서 망가진 것으로 **의심되는 부분의 목록** — 저장된 건강도 진단을 모아 보인다(읽기 전용, `#1107`).

    사용자가 「의심 목록 보여줘」·「코드 건강도 어때」라고 할 때 부른다. 새 검사(LLM 호출)는 하지 않는다.
    `files[].findings` 에 클래스별 H 번호(`label`)와 상태가 있다. 확정한 파일을 먼저 보인다.
    `stale` 은 검사 뒤 파일이 바뀐 기록이다. 확정은 사람만 한다.
    `note` 를 함께 전한다. `project` 를 비우면 마운트된 프로젝트.
    """
    from ... import health_check
    from ...context_search.paths import resolve_mounted_only
    try:
        return json.dumps({"ok": True, **health_check.suspects(resolve_mounted_only(project))}, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def health_dismiss_tool(finding_id: str, reason: str, user_answer: str, project: str = "") -> str:
    """건강도 의심 하나를 **오판으로 기록**한다 (`#1108`) — 그 파일이 바뀔 때까지 플랜 제안과 의심 목록에서 빠진다.

    기록은 `health_set_state_tool` 의 오판(dismissed)과 같은 자리(H 번호 상태)에 남는다(`#1134`). 응답 `id` 가 H 번호다.

    오판인지는 사용자가 정한다. `finding_id` 는 `health_suspects_tool`·`plan_propose_tool` 응답의 의심 `id`, `reason` 은
    왜 오판인지, `user_answer` 는 사용자 답 원문이다(셋 다 필수). 플랜 제안 중이었으면 기록한 뒤 다시 제안한다.
    """
    from ... import health_check
    from ...context_search.paths import resolve_mounted_only
    try:
        return json.dumps({"ok": True, **health_check.dismiss(resolve_mounted_only(project), finding_id, reason,
                                                              user_answer)}, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def health_get_tool(serial: str, project: str = "") -> str:
    """H 번호 하나의 대상 파일·클래스·이유·상태를 조회한다. 예: H12. 비우면 마운트된 프로젝트를 쓴다."""
    from ... import health_check
    from ...context_search.paths import resolve_mounted_only
    try:
        return json.dumps(health_check.get(resolve_mounted_only(project), serial), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def health_set_state_tool(serial: str, state: Literal["accepted", "dismissed", "applied", "open"],
                          reason: str, user_answer: str, project: str = "", commit: str = "",
                          branch: str = "") -> str:
    """H 번호를 확정(accepted)·오판(dismissed)·수정 완료(applied)·되돌리기(open)로 기록한다.

    사용자가 직접 결정한 뒤 호출한다. `reason` 은 이유, `user_answer` 는 사용자 답 원문이다.
    수정 완료는 확정한 H 만 된다 — 재검사가 「고침 기록 제안」을 냈을 때 고친 `commit`·`branch` 를 함께 준다(#1284).
    `project` 를 비우면 마운트된 프로젝트를 쓴다.
    """
    from ... import health_check
    from ...context_search.paths import resolve_mounted_only
    if state not in ("accepted", "dismissed", "applied", "open") or not reason.strip() or not user_answer.strip():
        return _fail(ValueError("확정·오판·수정 완료·되돌리기 중 하나와 이유, 사용자 답 원문이 필요하다"))
    fixed = {k: v.strip() for k, v in (("commit", commit), ("branch", branch)) if v.strip()}
    try:
        return json.dumps(health_check.set_state(resolve_mounted_only(project), serial, state,
                                                 note=reason, by=user_answer, **fixed), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def health_record_review_tool(serial: str, revision: str, verdict: Literal["supported", "unsupported", "uncertain"],
                              impact: str, side_effects: str, evidence: list[str],
                              severity: Literal["high", "mid", "low"] | None = None, project: str = "") -> str:
    """H 번호의 진위 검토를 기록한다. `revision`에는 실제로 읽은 현재 커밋 전체 해시를 준다.

    `impact`는 현재 문제의 영향 범위, `side_effects`는 수정 시 부작용, `evidence`는 확인한 파일·줄과 관측 사실이다.
    검토 결론이 supported일 때 심각도를 정한다. 사람의 확정·오판·수정 상태는 그대로다.
    """
    from ... import health_check
    from ...context_search.paths import resolve_mounted_only
    try:
        return json.dumps(health_check.record_review(resolve_mounted_only(project), serial, revision=revision,
                                                     verdict=verdict, impact=impact, side_effects=side_effects,
                                                     evidence=evidence, severity=severity), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)
