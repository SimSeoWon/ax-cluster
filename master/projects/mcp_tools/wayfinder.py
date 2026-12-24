"""웨이파인더 맵·분산 발주·검수·사이클 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json

from .app import _fail, mcp


# ── 웨이파인더 맵 (#982) — 본체는 master/wayfinder.py ──
# [중요] 사람 게이트 셋 — 맵 등록(`wayfinder_create_tool` confirm=True)·새 노드 등록(`wayfinder_register_tool`)·
#   Root 마감(`wayfinder_close_tool` confirm=True)은 사용자 답(`user_answer`)이 있어야 돈다. 미리보기·제안은 쓰기 0건.
#   규칙 거절은 `{"ok": false, "refused": true, "why"}` 로, 입력 형식 오류·읽기 실패는 `_fail` 로 돌아온다.

def _wf_node_ref(value):
    """`parent` — "Root" 는 그대로, 숫자 글자는 노드 번호(int)로."""
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return value


@mcp.tool()
def wayfinder_create_tool(root_id: int, destination: str, nodes: list[dict], fog: list[str] | None = None,
                          out_of_scope: list[str] | None = None, confirm: bool = False,
                          user_answer: str = "") -> str:
    """Root 일감에 웨이파인더 맵(목적지·노드·안개·비범위)을 만든다 (`#982`).

    `nodes` 항목은 `{"key", "title", "type"(프리필·작업·검증), "parent": "Root"|<key>, "deps": [keys], "summary",
    "basis"}`. 🔴 `#1091` — `parent` 에 「목적지」(골 쪽 첫 노드 — 골 리서치)도 된다. 양 끝 하나씩으로 시작한다.
    안개는 쓰기 때 키 F<n> 를 받는다. 🔴 `#1079` — 부모 사슬에 프리필이 없는 **작업** 노드는 `basis`(`{"material", "question"}` — 기존 자료와
    그 자료가 답하는 질문)가 필수다(없으면 `refused`·`missing_basis`). 답하는 자료가 없으면 프리필을 첫 노드로 둔다.
    `#1028` — 맵은 목적지 + **지금 집을 수 있는 첫 노드**(선행 없음, 하나 이상)로 시작한다. 노드 0개나 선행이 걸린
    노드는 거절된다 — 나머지 노드는 앞 노드가 끝난 뒤 `wayfinder_propose_tool` → `wayfinder_register_tool` 로 붙인다.
    `confirm=False`(기본)는 **미리보기뿐** — Redmine 쓰기 0건. 노드는 예정 키 P1·P2…로 표시한다(`#1036`).
    동의 뒤 같은 입력으로 `confirm=True` + `user_answer`(동의 원문)를 주면 Root 본문에만 등록한다.
    응답의 `created` 는 입력 key → 예정 키다. 일감·blocks는 선점 때 생긴다. 빈 동의는 거절한다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.create_map(root_id, destination, nodes, fog=fog or (),
                                               out_of_scope=out_of_scope or (), confirm=confirm,
                                               user_answer=user_answer), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_status_tool(root_id: int) -> str:
    """맵의 지금 상태 — 집을 수 있는 노드(Frontier)·상태별 개수와, 지도와 Redmine 의 대조 결과 (`#982`, 읽기 전용).

    `frontier` 는 메모리에서 다시 계산한 값이고 아무것도 쓰지 않는다. `check.ok` 가 false 면 `differences` 가
    지도와 Redmine 부모·관계·노드 표지의 차이다 — 손으로 맞추지 않고 사용자에게 보고하는 자리다.
    분산 배정이 있으면 `assignments` 에 서버가 확인한 워커와 실행·검수·재작업 상태를 표시한다.
    `next`(`#1075`) — 지금 지도의 다음 행동 `{kind, say, nodes, fog, options}`. kind 는 reverify·frontier·working·
    blocked·decide(열린 노드 0 — 다음 노드 제안 또는 Root 마감 미리보기를 사람에게 묻는다). `say` 를 사용자에게 보인다.
    frontier 면 `recommend{id, why}`(`#1091` — 골 리서치 → 바닥 상태 판정 순 추천).
    `#1400` — 일감과 지도의 제목이 다르면 `check.title_gaps` 에 실리고 `next.kind` 가 renew 다. 등록·선점·분산 발주가
    막혀 있으니 ax-wayfinder-renew 스킬로 노드를 갱신한다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.status(root_id), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_dispatch_preview_tool(root_id: int, node_ids: list[int | str]) -> str:
    """분산 사이클 발주 드라이런 (#1039). 준비된 티켓, 대기 사유, 예상 워커 배정을 보여 준다.

    지도 소속, 선행 완료, 스펙·플랜·체크리스트 및 현재 배정을 대조한다.
    예상 배정은 레지스트리와 잠금 장부 기준이다. 워커 연결, 예약, 권한 발급, Redmine 쓰기는 0건이다.
    """
    from ... import wayfinder_dispatch
    try:
        return json.dumps(wayfinder_dispatch.preview(root_id, node_ids), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_dispatch_tool(root_id: int, node_ids: list[int | str], confirm: bool = False,
                            user_answer: str = "") -> str:
    """분산 사이클 발주 (#1039). 기본 호출은 드라이런이다.

    실제 발주는 사용자가 미리보기 대상의 발주를 요청한 뒤에만 confirm=True와 원문을 사용한다.
    그때 조건을 다시 대조하고, 등록 워커에 예약·실행한 결과를 반환한다. 노드는 검수 대기로 인계한다.
    """
    from ... import wayfinder_dispatch
    try:
        if not confirm:
            outcome = wayfinder_dispatch.preview(root_id, node_ids)
        else:
            outcome = wayfinder_dispatch.dispatch_cycle(root_id, node_ids, user_answer)
        return json.dumps(outcome, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_review_tool(node_id: int, verdict: str, why: str = "", confirm: bool = False,
                          user_answer: str = "") -> str:
    """요청자 검수 (`#1050` T3 · `#1068`). 기본 호출은 미리보기다(Root 쓰기 0).

    `verdict`: pass(통과) · rework(문제 지적). 원격 종료가 확인돼 검수 대기인 배정만 받는다. 작업 노드의 pass
    미리보기는 자식 브랜치를 Root 위에 시험 머지하고 요청자 검사(공식 통합)를 돌려 `merge` 로 보인다(push 0).
    사용자 승인 뒤 `confirm=True` + `why`(검수 근거) + `user_answer`(승인 원문)로 부르면 검사 통과일 때만 Root 에
    push → 티켓 「완료」·100 → 맵 갱신 → 배정 해제. rework 는 지적 노트 → 재작업 대기(재배정은 사이클 판정 뒤).
    실패하면 `step` 을 보고하고, 같은 호출을 다시 부르면 끝난 단계는 건너뛰고 이어 간다.
    """
    from ... import wayfinder_dispatch
    try:
        return json.dumps(wayfinder_dispatch.review(node_id, verdict, why, confirm=confirm,
                                                    user_answer=user_answer), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_cycle_tool(root_id: int, decision: str = "status", confirm: bool = False, user_answer: str = "",
                         why: str = "") -> str:
    """분산 사이클 판정 (`#1068`). `decision`: status(현황, 쓰기 0) · next(다음 사이클) · close(마감).

    한 사이클 = 발주 → 워커 자식 브랜치 → 요청자 검수·Root 머지 → 원격 작업 모두 완료. next·close 는 기본
    미리보기이고, 사람 판정 뒤 `confirm=True` + `user_answer` + `why` 로만 쓴다. next 는 사이클 번호를 올린다(재작업
    대기 노드는 다음 발주에서 전진한 Root 의 새 자식으로). close 는 Root 를 main 위에 시험 머지·공식 통합 검사하고
    통과면 push 한 뒤 사이클을 마감한다. `#1070` — close 는 이어서 main 에서 도달 가능한 `wayfinder/<R>/*` 를
    Gitea 와 등록 워커 체크아웃(SSH · fetch --prune)에서 지우고 Root 노트를 남긴다. 미리보기 `cleanup` 은 지울 목록만,
    정리 실패는 마감을 되돌리지 않는다(`cleanup.errors`).
    """
    from ... import wayfinder_dispatch
    try:
        return json.dumps(wayfinder_dispatch.cycle_decide(root_id, decision, confirm=confirm,
                                                          user_answer=user_answer, why=why), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_sync_tool(root_id: int) -> str:
    """맵을 다시 계산해 바뀌었을 때만 Root 본문에 쓴다 (`#982`) — 새로 고침·정합 확인용.

    노드 마감 반영은 `issue_finish` 가 자동으로 한다(이 도구는 마감 노드를 받지 않는다). 대조에 차이가 있으면
    아무것도 쓰지 않고 차이 목록으로 거절한다. 응답의 `next`(`#1075`)는 status 와 같은 다음 행동이다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.sync(root_id), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_propose_tool(root_id: int, title: str, type: str, parent: str,  # noqa: A002
                           deps: list[int | str] | None = None, summary: str = "", graduates: str = "",
                           basis: dict | None = None) -> str:
    """새 노드 제안 (`#982`) — **Redmine 쓰기 0건.**

    🔴 `basis`(`#1079`) — `{"material": 근거 자료, "question": 그 자료가 답하는 질문}`. **작업** 노드의 부모 사슬·
    선행에 프리필이 없으면 필수다 — 없으면 거절(`refused`, `missing_basis`). 기존 자료가 이 노드의 질문에 답하지
    않으면 근거를 지어내지 말고 먼저 알아낼 것을 프리필 노드로 제안한다. 근거는 등록 때 Root 노트에 남는다.

    `graduates`(`#1000`) — 이 노드가 졸업시킬 안개 줄(글 그대로 또는 1부터 센 번호). 등록 때 노드와 함께 안개에서 걷힌다.

    `type` 은 프리필·작업·검증, `parent` 는 "Root"·"목적지"(골 쪽, `#1091`) 또는 노드 번호·예정 키 P<n>.
    🔴 `#1236` — 기본은 "Root"(골 쪽은 "목적지")다. 노드 부모는 사용자가 고른 경우만 — 응답 `parent_check` 가 등록
    조건(그 턴 입력 원문에 부모 표기 · `prompt_id`)을 알린다.
    `deps` 는 번호·예정 키와 안개 키 F<n>(아직 모르는 중간 — 걷힐 때까지 차단)를 받는다. 그 안개를 `graduates` 로
    졸업시키는 노드가 등록되면 F<n> 를 기다리던 선행이 새 노드로 바뀐다. `basis` 가 바닥 판정표 대상이면 맞음만 통과.
    응답의 `duplicates` 는 붙는 자리에서 Root 까지
    모든 단계의 형제와 비교한 중복 후보 점수(판정 아님), `reverify` 는 추가로 재검증 대상이 될 완료 노드다.
    제안을 사용자에게 보이고, 동의를 받으면 응답의 `proposal` 로 `wayfinder_register_tool` 을 부른다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.propose_node(root_id, title, type, _wf_node_ref(parent),
                                                 deps=deps or (), summary=summary,
                                                 graduates=graduates or None, basis=basis or None),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_edit_propose_tool(root_id: int, op: str, target: str = "", text: str = "", reason: str = "") -> str:
    """맵 편집 제안 (`#1000`) — **Redmine 쓰기 0건.** 노드 없이 안개·범위 밖·목적지를 바꾸거나 노드를 범위 밖으로 돌린다.

    `op`: fog_add(text) · fog_resolve(target, reason=결정 근거 — Root 노트에만 남는다) · fog_to_out(target, reason) ·
    destination(text) · out_edit(target, text) · out_to_fog(target, text 선택) · node_out(target=노드 번호 또는 P<n>, reason).
    🔴 `#1350` 골 오류: halt(reason=무엇이 틀렸나 — 지도를 멈춘다, 선점·발주·노드 등록·Root 마감 거절) ·
    destination_reset(text=새 목적지 — 정지 중에만. 새 노드를 만들지 않는다: 이전 노드 전부를 재시작 대상으로 적고
    완료 노드는 재검증 + 일감 「진행」·0% 로 다시 연다(명세·플랜은 그대로). 잠금 중인 이전 노드가 있으면 거절) ·
    restart_reopen(보정 — 재시작 중 「완료」로 남은 재시작 대상 일감만 「진행」·0% 로 연다, 지도 불변, 응답 `reopen`).
    재시작 순서: ①골 쪽 프리필 → ②바닥 쪽 프리필 → ③나머지 — 각 노드는 wayfinder_compare_tool 대조부터.
    `target` 은 줄 글 그대로 또는 1부터 센 번호(node_out 은 노드 번호·예정 키). 응답의 `before`·`after` 를 사용자에게 보이고,
    동의를 받으면 `proposal` 로 `wayfinder_edit_apply_tool` 을 부른다. node_out 은 파생 자식이 있으면 자식 목록과 함께
    거절된다(`refused`).
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.propose_edit(root_id, op, target=target or None, text=text, reason=reason),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_edit_apply_tool(root_id: int, proposal: dict, user_answer: str) -> str:
    """맵 편집 적용 (`#1000`) — 사람 게이트.

    `proposal` 은 `wayfinder_edit_propose_tool` 응답의 `proposal`, `user_answer` 는 사용자 동의 원문(필수, 비면 거절).
    지금 지도로 다시 계산하고 대조에 차이가 있으면 거절한다. 전·후·근거는 Root 노트에 남는다. node_out 은 관계 삭제 →
    Root → 노드 닫기 순서이고, 닫기만 실패하면 `step: 노드 닫기`·`map_written: true` 로 보고된다(되돌리지 않음).
    예정 노드의 node_out은 지도만 쓴다(관계 삭제·일감 닫기 없음).
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.apply_edit(root_id, proposal, user_answer=user_answer), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_renew_propose_tool(root_id: int, node_id: int | str, title: str = "", summary: str | None = None,
                                 description: str | None = None, reason: str = "") -> str:
    """노드 갱신의 전후 보기 (`#1400`). Redmine 쓰기 0건.

    노드의 일감이 원하던 것과 달라 내용을 바꿀 때 쓴다. `title` 을 비우면 지금 일감 제목을 지도에 맞춘다.
    `summary` 는 지도 요약, `description` 은 일감 본문에서 사람이 쓴 앞부분이다(노드 표지·스펙·플랜은 그대로).
    둘은 주지 않으면 바꾸지 않는다. `reason` 은 바꾸는 이유(필수, 한 줄)다. 응답 `proposal` 의 `issue`·`map` 전후와
    `reverify`(재검증으로 돌아갈 완료 노드 전부)를 사용자에게 보인다. 분산으로 작업 중인 노드와 정지·재시작 중인
    지도는 거절한다.
    """
    from ... import wayfinder_renew
    try:
        return json.dumps(wayfinder_renew.propose_renew(root_id, _wf_node_ref(node_id), title=title, summary=summary,
                                                        description=description, reason=reason), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_renew_apply_tool(root_id: int, proposal: dict, user_answer: str) -> str:
    """노드 갱신 적용 (`#1400`) — 사람 게이트.

    `proposal` 은 wayfinder_renew_propose_tool 응답 그대로, `user_answer` 는 동의 원문(필수)이다. 일감 제목·본문을 쓴
    뒤 Root 의 제목·요약·다이어그램을 쓰고, 지도의 완료 노드를 모두 재검증으로 돌린다. 닫힌 일감은 다시 열지 않는다.
    이유와 전후는 Root 노트에 남는다. 중간에 실패하면 `step` 과 `issue_written` 으로 어디까지 됐는지 알리며, 같은
    proposal 로 다시 부르면 남은 쓰기만 한다. 제안 뒤 일감이나 지도가 바뀌었으면 쓰지 않는다.
    """
    from ... import wayfinder_renew
    try:
        return json.dumps(wayfinder_renew.apply_renew(root_id, proposal, user_answer=user_answer), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_renew_review_tool(root_id: int, rows: list[dict] | None = None, confirm: bool = False,
                                user_answer: str = "") -> str:
    """재검증 노드를 표 하나로 확인한다 (`#1400`).

    `rows` 없이 부르면 볼 노드 목록을 준다. `rows` 는 재검증 노드 전부의 `{"node", "verdict": "맞음"|"틀림",
    "evidence"}` 이고 근거는 필수다. `confirm=False`(기본)는 미리보기(쓰기 0)다. 사용자에게 표를 보이고 동의를 받은 뒤
    `confirm=True` 와 `user_answer`(동의 원문)를 주면 맞음은 한 번에 완료로 돌아간다. 틀림은 재검증에 남으며
    wayfinder_rework_tool 로 그 일감을 다시 연다.
    """
    from ... import wayfinder_renew
    try:
        rows = [{**r, "node": _wf_node_ref(r.get("node"))} if isinstance(r, dict) else r for r in rows or ()]
        return json.dumps(wayfinder_renew.review_table(root_id, rows, confirm=confirm, user_answer=user_answer),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_register_tool(root_id: int, proposal: dict, user_answer: str, prompt_id: str = "") -> str:
    """제안한 노드를 등록한다 (`#982`) — 사람 게이트.

    `proposal` 은 `wayfinder_propose_tool` 응답의 `proposal`, `user_answer` 는 제안을 보인 뒤 받은 사용자 동의
    원문(필수, 비면 거절). 중복 후보·재검증 대상은 지금 지도로 다시 계산하고, 대조에 차이가 있으면 거절한다.
    지도에만 예정 키 P<n>으로 등록한다. 응답 `id`는 예정 키이며 Redmine 일감은 선점 때 만든다(`#1036`).
    🔴 `#1236` — 부모가 Root·목적지가 아닌 **노드**면 `prompt_id`(현재 턴 입력 훅의 ID)가 필요하다. 그 턴의 사용자
    입력 원문이 `user_answer` 와 같고 원문에 부모 표기(`#N`·`N`·`P<n>`)가 있어야 등록된다 — 아니면 쓰기 0 거절
    (`refused`). 사용자가 부모를 고르지 않았으면 부모를 "Root" 로 다시 제안한다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.register_node(root_id, proposal, user_answer=user_answer, prompt_id=prompt_id),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_claim_tool(root_id: int, node_id: int | str, owner: str = "", prepare_only: bool = False) -> str:
    """Frontier 노드를 선점한다 (`#982`) — 지도에 담당을 적고 작업중으로 옮긴다.

    `node_id`는 일감 번호 또는 예정 키 P<n>. 예정 노드는 이때 일감·선행 blocks를 만들고 지도 키와 참조를
    새 번호로 바꾼다(`#1036`). 응답 `id`가 일감 번호, `key`가 옛 예정 키다. 기존 번호 노드는 지도만 바꾼다.
    Redmine 담당자는 바꾸지 않는다. Frontier 아닌 노드는 거절한다. 응답의 `id`로 보통의 일감 흐름을 시작한다.
    `prepare_only=True`는 분산 인터뷰용 티켓을 준비하고 노드를 Frontier에 둔다. 이때 담당을 주지 않는다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.claim(root_id, node_id, owner, prepare_only=prepare_only), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_verified_tool(root_id: int, node_id: int | str, evidence: str) -> str:
    """재검증 노드를 근거와 함께 완료로 되돌린다 (`#982`) — 재시작 대상이면 확인 닫기.

    `evidence` 는 다시 돌린 검사·확인 결과(필수, 비면 거절). 재검증 상태가 아닌 노드는 거절한다.
    🔴 `#1350` 재시작 대상(골 재지정 뒤 이전 노드)은 지금 차례(①골 쪽 프리필 → ②바닥 쪽 프리필 → ③나머지)이고
    wayfinder_compare_tool 로 기록한 지금 골 기준 대조가 **전부 맞음**일 때만 받는다: 완료였던 노드는 지도 완료 +
    일감 「완료」·100 + 근거 노트, 완료 아니었던 노드는 상태 그대로(`kept`) 대상에서만 빼고 근거 노트. 예정 노드(P<n>)는
    대조 없이 근거로 확인한다(Root 노트만). 선행이 아직 완료가 아니면 거절.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.mark_verified(root_id, node_id, evidence), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_rework_tool(root_id: int, node_id: int, reason: str, owner: str, user_answer: str) -> str:
    """이전 노드를 다시 작업한다 (`#1350`) — 사람 게이트. 새 골·현재 결과에 맞지 않을 때 그 노드에서 롤백·수정한다.

    `reason` 은 무엇이 맞지 않는지, `owner` 는 지도 담당, `user_answer` 는 사용자 동의 원문(셋 다 필수).
    재시작 대상은 지금 차례이고 지금 골 기준 대조(wayfinder_compare_tool)에 다름·필요 없음이 하나 이상 있어야 한다 —
    그때 옛 스펙·플랜·판정표를 노드 일감 본문 「## 이전 골 기준 (골 재지정 날짜)」 절로 글자 그대로 옮기고(바이트 대조),
    일감이 「완료」면 「진행」·0% 로 연 뒤 지도를 작업중으로 옮긴다. 그 노드는 새 인터뷰(ax-plan)부터 하고 issue_finish
    마감이 다시 완료로 옮긴다 — 대조에 「필요 없음」이 있었으면 지도 「롤백됨」 절에 남는다. 재시작 밖 재검증 노드는
    일감만 다시 연다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.rework(root_id, node_id, reason, owner=owner, user_answer=user_answer),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_compare_tool(root_id: int, node_id: int | str, rows: list[dict] | None = None,
                           user_answer: str = "") -> str:
    """이전 작업 대조 (`#1350`) — 골 재지정 뒤 재시작 대상 노드마다 먼저 한다.

    `rows` 없이 부르면 **보기**(쓰기 0): 노드의 옛 스펙·플랜 태스크와 근거·체크리스트·판정표·마감 커밋과 바뀐 파일을
    새 골(`destination`)과 나란히 돌려준다(못 읽은 것은 `unread`). 사용자에게 보이고 항목마다 맞음/다름/필요 없음을 정한다.
    `rows`(`[{"target", "verdict"(맞음·다름·필요 없음), "evidence"}]`)와 `user_answer`(사용자 답 원문, 필수)로 부르면
    **기록**: 노드 일감 본문 ax:compare 영역(지금 골 표지)에 쓴다. 재시작 대상·지금 차례·일감 있는 노드만.
    다음: 전부 맞음 → wayfinder_verified_tool(확인 닫기) · 다름/필요 없음 → wayfinder_rework_tool(재작업).
    """
    from ... import wayfinder
    try:
        if not rows:
            return json.dumps(wayfinder.compare_view(root_id, node_id), ensure_ascii=False)
        return json.dumps(wayfinder.compare_write(root_id, node_id, rows, user_answer=user_answer),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_impact_tool(root_id: int, decision: str, why: str, targets: list[int] | None = None) -> str:
    """영향 판정 대기를 판정한다 (`#1096`).

    노드 마감·목적지 변경 뒤 지도의 「영향 판정 대기」 절에 오른 완료 노드를 다시 볼지 정한다. 대기가 남으면
    선점·분산 발주가 거절된다. `decision` 은 「영향 없음」(`why` = 근거) 또는 「흔들림」(`targets` = 다시 볼 대기
    노드 번호 · `why` = 사유). 흔들림이면 그 노드만 「재검증」이 된다. 대기 줄 전부를 한 번에 닫는다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.judge_impact(root_id, decision, why, targets or ()), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_verdict_tool(node_id: int, rows: list[dict]) -> str:
    """바닥 쪽 프리필 노드 일감 본문의 판정표(ax:verdict)를 쓴다 (`#1174`).

    `rows` 는 `[{"target", "verdict"(맞음·틀림·모름), "evidence"(rag:<request_id> · 온톨로지:<항목>)}]`. 영역이 없으면
    본문 끝에 더하고 있으면 통째로 바꾼다(영역 밖 본문 불변). 노드 표지·프리필·바닥 쪽이 아니거나 형식 오류면
    쓰기 0 으로 거절한다. 마감 판정표는 지도에서 재검증 중일 때 갱신할 수 있다. 판정 내용의 옳음은 보지 않는다(`#1091`).
    쓴 뒤 그 노드는 `issue_finish_tool` 의 판정표 관문을 통과한다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.write_verdict(node_id, rows), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def wayfinder_close_tool(root_id: int, confirm: bool = False, user_answer: str = "") -> str:
    """Root(맵) 마감 — 사람 게이트 (`#982`).

    `confirm=False`(기본)는 미리보기 — 막는 것(완료 아닌 노드·안개)을 보이고 쓰지 않는다. 미리보기를 보이고 명시적
    동의를 받은 뒤 `confirm=True` + `user_answer`(동의 원문)일 때, 막는 것이 0건이면 Root 를 「완료」로 닫는다.
    """
    from ... import wayfinder
    try:
        return json.dumps(wayfinder.close_root(root_id, confirm=confirm, user_answer=user_answer),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)
