"""마스터 버전·워커 지휘자 모드·지휘 기록 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json
from typing import Literal

from .app import _fail, mcp


@mcp.tool()
def get_master_version_tool() -> str:
    """마스터의 정체 — [중요] **버전 핸드셰이크** (소 3.1.8, κ.9 계약 표면).

    원전 `get_server_version` 이식. 원전은 exe 빌드 번호를 냈지만 우리는 exe 를 안 만들므로
    **git 커밋**이 그 자리에 온다(같은 기제, 우리 신호원).

    무엇을 막나: ① 세 클론 드리프트 ② 배달 드리프트(작업장 번들이 어느 마스터에서 왔나)
    ③ 클라이언트 계약(`.33` 의 폴백 캐시가 호환되는 마스터와 말하나).

    [중요] **`contract` 는 커밋과 다르다** — 도구 표면이 바뀔 때만 올린다. 커밋마다 바뀌면
    소비자가 매 커밋에 불호환을 의심한다.
    [주의] 모르는 값은 빈 문자열 + 사유다 — `"unknown"` 을 넣으면 두 「모름」이 같다고 판정된다.
    """
    try:
        from ...context_search.paths import resolve as resolve_paths
        from ...version import identity

        try:
            paths = resolve_paths("")
        except Exception:                                # noqa: BLE001 — 마운트 없이도 답한다
            paths = None
        return json.dumps({"ok": True, **identity(paths=paths)}, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def get_worker_mode_tool() -> str:
    """**워커 지휘자 모드**를 조회한다 (`#385`) — `lane` · `claude` · `codex`.

    [중요] 이것은 **워커에서 서브태스크를 수행·지휘하는 주체**를 고르는 값이고, 본문 작성
    레인(`codex`→`agy`→로컬)과는 **다른 층**이다. 지휘자가 그 레인에 위임하는 것이 아래 층이다.

    [주의] 마스터 **기계 전역** 값이라 프로젝트 태그가 없다 — 프로젝트별로 갈리는 값이 아니다.
    """
    try:
        from ...work import mode as wm
        m, src = wm.current()
        return json.dumps({"ok": True, "mode": m, "source": src,
                           "modes": list(wm.MODES), "describe": wm.describe(),
                           "state": wm.read_state()}, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def set_worker_mode_tool(mode: str, why: str = "", by: str = "", work_id: str = "") -> str:
    """워커 지휘자 모드를 바꾼다 (`#385`). `mode` 는 `lane` · `claude` · `codex`.

    [중요] **기록이지 잠금이 아니다** — 호출부가 명시한 인자와 `AX_WORKER_MODE` 가 여전히
    이긴다. 재부팅은 넘는다(`~/.cache/ax-dispatch/mode.json`).

    [중요] **표면은 이 한 벌이다** — Claude 스킬과 Codex 스킬이 **같은 이 도구를 부른다**
    (사용자 정정 2026-09-08: *"MCP와 스킬은 양자택일이 아니야"*). 도구마다 로직을 따로
    구현하면 두 벌이 갈라진다.

    [주의] 모르는 값은 **거절한다** — 조용히 기본값으로 접지 않는다.

    `work_id` 를 주면 **그 work 하나만** 바꾼다(`#392` ② — 장애 대응, 다음 파견부터 적용,
    파견이 도는 중이면 거절). 비우면 종전대로 새 등재의 전역 기본값을 바꾼다.
    """
    # [DOC] #392 ②: work_id 가 비어 있지 않으면 `wc.set_work_worker_mode(work_id.strip(), mode, why, by)` 로 간다. ValueError 는 기존과 같은 `{"ok": False, "reason": …, "modes": …}` 모양으로 돌려준다.
    try:
        from ...work import conductor as wc, mode as wm
        if work_id.strip():
            got = wc.set_work_worker_mode(work_id.strip(), mode, why, by)
        else:
            got = wc.set_worker(mode, why=why, by=by)
        return json.dumps(got, ensure_ascii=False)
    except ValueError as e:
        return json.dumps({"ok": False, "reason": str(e),
                           "modes": list(wm.MODES)}, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def get_orchestration_tool() -> str:
    """마스터 마지막 담당 기록과 워커 모드를 조회한다. 실행 생존 판정은 아니다.

    `client_tag`(`#1197`)는 마운트와 마스터 로컬 ax-client 태그 대조다 — `match` 거짓이면 두 값을 보고하고 승인 뒤 `fix`.
    """
    from ...work import conductor
    try:
        return json.dumps(conductor.snapshot(leftovers=True, client_tag_check=True), ensure_ascii=False)
    except (ValueError, OSError) as exc:
        return _fail(exc)


@mcp.tool()
def record_master_conductor_tool(agent: Literal["claude", "codex"], why: str, by: str = "") -> str:
    """실제 인수 후 claude/codex 담당을 기록한다. Argon은 서브 전용이다(#829). 세션 실행·종료·잠금이 아니다."""
    from ...work import conductor
    try:
        return json.dumps(conductor.record_master(agent, why, by), ensure_ascii=False)
    except (ValueError, OSError) as exc:
        return _fail(exc)
