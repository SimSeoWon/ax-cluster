"""AX 일감 작업 흐름(시작·마감·보류·취소) 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json

from mcp.server.mcpserver import Context

from .app import _fail, mcp


# ── 일감 작업 흐름 (`#879` T5) — 본체는 `master/issue_flow.py` ─────────────────────────────

@mcp.tool()
def issue_start_tool(issue_id: int, ctx: Context, prompt_id: str = "") -> str:
    """일감 작업을 **시작**한다 (`#879`) — 구현에 손대기 전에 부른다.

    `plan_start` 판정이 ok 가 아니면 거절한다(플랜 강제). 🔴 `#907` — **AXCluster(`requester: master`) 전용.**
    운영 저장소(`/home/sim/ax-cluster`)는 깨끗한 `main` = `origin/main` 그대로 두고,
    `config.yaml` `master_workspace.issue_worktree_root/<N>` 에 `issue/<N>` worktree 를 만들어 시작 리비전을
    Redmine 노트로 남긴다. **응답의 `repo` 가 그 worktree(편집·커밋 위치)**, `checkout` 이 운영 저장소다.
    이미 그 worktree 가 있으면 `already`. 값이 없거나 requester 가 master 가 아니면 거절한다(추정 없음) —
    게임 프로젝트는 `.33` 의 `ax-client issue_*` 를 쓴다. `#906` — 색인 미러(push 봉인)는 거절한다.
    `#829` — Antigravity 연결은 마스터 지휘에서 제외되어 운영 시작을 거절한다. Argon은 서브 작업 전용이다.
    `#1479` — 작업할 클래스가 둘 이상이면 `step: distribute` 로 거절하고 물을 말(`question`)을 준다. 사용자가 분산하지
    않겠다고 답하면 그 턴의 입력 번호를 `prompt_id` 에 싣는다. 하던 일감과 보류한 일감은 묻지 않는다.
    """
    from ... import distribute_ask, interview_ledger, issue_flow, issue_remote
    try:
        # 🔴 `#920` — 연결의 clientInfo 가 작성 계열 신호다. 인자가 아니라 스키마에 안 보인다.
        params = ctx.session.client_params
        client = params.client_info.name if params else ""
        got = distribute_ask.start_here(
            issue_id, prompt_id, lambda: issue_flow.start(issue_id, client=client),
            root=interview_ledger.default_root(issue_flow.WORKSPACE_PROJECT),
            getter=issue_remote.default_getter, noter=issue_remote.default_noter)
        return json.dumps(got, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def issue_finish_tool(issue_id: int, confirm: bool = False, merge_main: bool = False) -> str:
    """일감 작업을 **마친다** (`#879`). [중요] `confirm=False`(기본)는 범위·커밋 목록만 보여 주고 아무것도
    바꾸지 않는다 — 사용자 승인을 받은 뒤에만 `confirm=True`.

    승인 시: `push origin issue/<N>:main`(fast-forward 만) → 운영 `main` fast-forward(`#907`, 서비스 코드
    반영) → worktree 제거 → `issue/<N>` 삭제 →
    마감 추적 등록(`issue_track` · 범위의 해시 전부) → 색인기 리뷰 연결 → 일감 잠금 해제(**등록이 성공했을
    때만**) → Redmine 「리뷰 요청」 노트 + **「완료」·100 닫기**(등록 성공 시 — `#889`, main 적용 = 마감).
    운영 서비스 배포·재기동은 별도 승인이다. 기존 remote·쓰기 가드는 우회하지 않는다.
    범위 리뷰를 직접 등재하지 않는다 — 해시별 커밋 리뷰가 끝날 때마다 진행 노트가, 모두 끝나면 종합 리뷰
    1회의 결과가 같은 일감에 노트로만 남는다(닫힌 뒤에도). 등록이 실패하면 잠금이 남고 일감은 열린 채다.
    실패 단계는 `why`, 끝난 단계는 `done`, 닫혔는지는 `closed` 다.
    `.33` 요청자는 같은 기록을 `ax-client` 의 `issue_finish`(8101)로 한다(`ax-issue` 스킬).
    `#1058` — `origin/main` 이 앞서 나가면 base 거절에 들어온 커밋·겹침(`incoming`)이 실리고, 겹치지 않으면
    `merge_offer` 가 나온다. 사용자 승인 뒤 `merge_main=True`(confirm 없이)가 일감 worktree 에 머지 커밋만
    만든다(push 0) — 그 뒤 검사를 다시 돌리고 미리보기 → `confirm=True`.
    """
    from ... import issue_flow
    try:
        return json.dumps(issue_flow.finish(issue_id, confirm=confirm, merge_main=merge_main), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def issue_pause_tool(issue_id: int) -> str:
    """진행 중인 일감을 **보류**한다 (`#883`) — 일감 잠금을 풀고 `issue/<N>` 브랜치는 남긴다.

    `issue/<N>` worktree 가 깨끗해야 한다(미커밋 변경은 거절). 잠금을 보류로 옮기고 worktree 를 지운 뒤
    (`#907`, 브랜치는 남는다) Redmine 에 「보류」 노트를 남긴다. 재개는 `issue_start_tool(N)` 이다.
    """
    from ... import issue_flow
    try:
        return json.dumps(issue_flow.pause(issue_id), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def issue_cancel_tool(issue_id: int, confirm: bool = False, delete_branch: bool = False) -> str:
    """일감 작업을 **취소**한다 (`#883`). [중요] `confirm=False`(기본)는 잠금 상태·브랜치·
    로컬에만 있는 커밋 목록만 보여 주고 아무것도 바꾸지 않는다 — 사용자 승인 뒤에만 `confirm=True`.

    승인 시: (worktree 가 있으면 제거 — `#907`) → 잠금 해제 → Redmine 「취소」 노트(커밋 목록).
    브랜치는 기본으로 남긴다. `delete_branch=True`일 때만 `git branch -D` — 로컬 전용 커밋은
    되살릴 수 없으므로 그 목록을 사용자에게 보여 주고 삭제 승인을 따로 받는다.
    """
    from ... import issue_flow
    try:
        return json.dumps(issue_flow.cancel(issue_id, confirm=confirm, delete_branch=delete_branch),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)
