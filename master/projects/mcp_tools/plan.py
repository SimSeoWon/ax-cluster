"""범위 플랜·일감 플랜·착수 전 인터뷰·검사 결과 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json

from ... import spec_cases as SC
from .app import _fail, mcp


# ── 범위 플랜 (`#639`) — 본체는 `master/context_synth/scope_plan.py` ─────────────────────

@mcp.tool()
def request_scope_plan_tool(target: str, project: str = "") -> str:
    """한 **범위**(디렉토리·경로 또는 도메인)의 개선 플랜을 리뷰 큐에 요청한다 (`#639`, LLM 0).

    `target` 은 저장소 기준 상대 경로(색인 경계 안 — 예: `master/context_synth`) 또는
    `domain:<도메인>` 이다. 등재만 하고 바로 돌아온다 — 큐 소비자가 범위 안 파일의 마지막 커밋 중
    리뷰가 없는 것을 커밋 리뷰로 채운 뒤 플랜을 `plans/_scope/<slug>/<회차>/` 에 쓴다.
    산출물은 리뷰가 아니라 플랜이고, Redmine 에 등록하지 않는다. 이미 대기·진행·완료인 대상이면
    `already: true`. [중요] **마운트된 프로젝트만** 받는다 — `project` 를 비우면 마운트된 프로젝트.
    """
    try:
        import sys
        from ...context_search.paths import resolve_mounted_only
        from ...context_synth import scope_plan
        # 로그는 stderr 로 — stdout 은 stdio 전송이 쓰는 자리다(서비스에서는 둘 다 저널로 간다).
        return json.dumps(scope_plan.request(resolve_mounted_only(project), target, requester="mcp",
                                             logf=lambda m: print(m, file=sys.stderr, flush=True)),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


# ── 플랜 영역 (`#826` T5) — 본체는 `master/plan_tools.py`. 상태는 plan_transition_tool 로만 바뀐다 ──

@mcp.tool()
def plan_start_tool(issue_id: int, project: str = "") -> str:
    """일감을 시작하기 **전에** 부른다 — 스펙·플랜 판정과 프로젝트 7단계 표(읽기 전용, `#826`).

    판정이 `ok: false` 면 구현으로 넘어가지 않는다. 특히 `plan_needed` 는 RAG·현재 소스 대조 뒤
    사용자와 플랜을 쓰고 `plan_set_tool` 로 등록하라는 뜻이다. `project` 를 비우면 마운트된 프로젝트.
    `interview_needed`(`#960`)면 응답의 `interview`(다음 단계·분류 목록)와 `materials`(Python 이 모은
    일감·RAG·온톨로지·보고서·최근 완료 일감)로 착수 전 인터뷰를 진행한다 — 단계 기록은 `interview_step_tool`.
    """
    from ... import plan_tools
    try:
        return json.dumps(plan_tools.start(issue_id, project=project), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def plan_propose_tool(issue_id: int, tasks: list[dict], checklist: list, why: str,
                      autonomy: float | None = None, strategy: dict | None = None,
                      open_decisions: list[dict] | None = None) -> str:
    """플랜 확정의 첫 칸 — 태스크 목록 + 개발 완료 체크리스트 + 자율성 값을 **제안 노트**로 남긴다 (`#963`).

    `tasks` 는 plan_set 과 같은 항목(id·goal 필수 · target·deps·check·steps). `checklist` 는 항목 문자열 목록
    (또는 {id, item}). `autonomy` 0~1, 비우면 지금 플랜 값(없으면 0.5). 제안을 표로 보이고 사용자 동의를 받은 뒤
    같은 목록으로 `plan_set_tool(…, user_answer=동의)` 를 부른다. 고치면 다시 제안한다 — 최신 제안이 기준이다.
    응답 `diagnostics`(`#1106`)는 대상 파일의 기존 건강도 진단이다 — 표와 함께 보이고 `ask` 가 있으면 그대로 묻는다.
    `#1107` — 응답에 `diagnostics.strategy_ask` 가 있으면 지적과 함께 보이고 사용자가 고른 전략을 `strategy` 로 실어
    다시 제안한다(없으면 등록이 거절된다): `{choice, why, how}`. `choice` 는 기존 구조 유지 · 국소 개선 · 선행 구조 개선,
    선행 구조 개선은 `tasks`(구조 개선 태스크 ID 목록)도 싣는다.
    `#1056` — 응답에 `open_decisions_ask` 가 있으면 스펙 열린 결정에서 플랜·구현으로 미룬 줄(D1..Dn)이다. 줄마다
    이 플랜에서 정할지(`{id, how: "plan", answer}`) 어느 태스크에서 묻고 정할지(`{id, how: "task", task}`) 사용자에게
    묻고 `open_decisions` 로 실어 다시 제안한다 — 없으면 새 플랜 등록이 거절된다.
    """
    from ... import plan_proposal
    try:
        return json.dumps(plan_proposal.propose(issue_id, tasks, checklist, why, autonomy=autonomy,
                                                strategy=strategy, open_decisions=open_decisions),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def plan_autonomy_tool(issue_id: int, value: float, why: str, tasks: list[dict] | None = None) -> str:
    """자율성 값을 바꾸고 **대기 태스크만** 다시 짠 플랜 제안을 남긴다 (`#963`).

    `tasks` 는 사용자와 다시 정한 대기 태스크 목록(비우면 지금 대기 태스크 그대로). 시작된 태스크·근거·개발 완료
    체크리스트는 그대로 옮긴다. 본문은 바뀌지 않는다 — 제안을 보이고 동의를 받아 `plan_set_tool` 로 등록한다.
    """
    from ... import plan_proposal
    try:
        return json.dumps(plan_proposal.change_autonomy(issue_id, value, why, tasks=tasks), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def plan_set_tool(issue_id: int, tasks: list[dict], why: str, user_answer: str = "", divergence: str = "",
                  divergence_reason: str = "", answer_context: dict | None = None) -> str:
    """이슈 본문의 플랜 영역을 등록하거나 태스크를 추가·편집한다 (`#826`).

    `tasks` 는 원하는 **전체 목록**(표 순서): 항목마다 `id`·`goal` 필수, `target`·`deps`·`check`·
    `steps`(이 태스크가 하는 조건부 단계 번호, 예 `[2, 6]` — 형식 v2) 선택.
    [중요] `state`·`evidence` 는 받지 않는다 — 새 태스크는 「대기」, 기존 태스크는 본문 값 유지.
    시작된 태스크는 뺄 수 없다. `why` 는 노트로 남는다(필수).
    `#963` — 새 플랜·제안 흐름 일감은 **최신 플랜 제안과 같은 목록**이고 `user_answer`(사용자 동의 원문)가 있어야
    등록된다. 체크리스트·자율성은 그 제안에서 온다.
    `answer_context` 에 현재 입력 훅의 prompt_id, 문맥 판단 action(confirm/followup/stop),
    보기 선택이면 option(1부터)을 쓴다. followup_required 이면 후속 질문을 등록한다.
    `divergence`·`divergence_reason`(`#1040`): 관문이 켜진 프로젝트에서 `user_answer` 가 질문 장부의 추천 1번과
    얼마나 어긋나는지 — none(어긋남 없음)·add(보강)·revise(수정)·flip(뒤집기)과 그 이유. 확신도는 서버가 계산한다.
    """
    from ... import plan_tools
    try:
        return json.dumps(plan_tools.set_plan(issue_id, tasks, why, user_answer=user_answer, divergence=divergence,
                                              divergence_reason=divergence_reason, answer_context=answer_context),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def plan_transition_tool(issue_id: int, task_id: str, to: str, note: str = "", user_answer: str = "") -> str:
    """플랜 태스크 하나의 상태를 바꾼다 (`#826`) — 상태를 바꾸는 **유일한** 쓰기.

    `to`: 작업중 · 완료 · 차단 · 해당없음 · 대기. 완료는 근거(커밋 해시·검사 결과), 차단·해당없음은
    사유가 `note` 에 필수다. 선행이 안 끝났거나 허용되지 않는 전이는 거절된다. 응답의 `next` 가
    다음 판정이다.
    `#963` — `task_id` 가 `C<n>` 이면 개발 완료 체크리스트: `to` 충족(근거) · 제외(사유 + `user_answer`) · 미확인.
    `#1333` — 「실측 대기」·「실측 실패」로는 옮기지 못한다(실측 점유도 없앴다). 실측은 스펙 완료 조건의 케이스이고
    마감(`issue_finish_tool`)이 그 명령을 직접 돌려 기대와 맞아야 마감한다. 옛 실측 대기 항목은 충족·미확인으로만 나간다.
    """
    from ... import plan_tools
    try:
        return json.dumps(plan_tools.transition(issue_id, task_id, to, note, user_answer=user_answer),
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def interview_step_tool(issue_id: int, step: str, result: str, user_answer: str, category: str = "",
                        divergence: str = "", divergence_reason: str = "",
                        answer_context: dict | None = None,
                        inherited_constraints: list[dict] | str | None = None) -> dict:
    """착수 전 인터뷰 단계 하나를 일감 노트로 기록한다 (`#960`).

    `step`: classify(분류) · investigate(조사) · specify(명세) · reproduce(재현) · impact(파급 측정) — 순서 고정.
    `result` 는 사용자에게 보인 그 단계의 결과, `user_answer` 는 그 결과에 대한 사용자 확인·답이다(둘 다 필수).
    `category` 는 분류 단계에서만 준다(분류 문서 이름: bug · modify · feature …). 순서를 건너뛰거나 분류 문서가
    적용하지 않는 단계는 거절되고, 적용하지 않는 단계의 건너뜀 노트는 이 도구가 남긴다. 응답의 `next` 가 다음 단계다
    (`spec` 이면 `interview_spec_tool`).
    `answer_context` 에 현재 입력 훅의 prompt_id, 문맥 판단 action(confirm/followup/stop),
    보기 선택이면 option(1부터)을 쓴다. followup_required 이면 후속 질문을 등록한다.
    `divergence`·`divergence_reason`(`#1040`): 관문이 켜진 프로젝트에서 `user_answer` 가 질문 장부의 추천 1번과
    얼마나 어긋나는지 — none(어긋남 없음)·add(보강)·revise(수정)·flip(뒤집기)과 그 이유. 확신도는 서버가 계산한다.
    `inherited_constraints`(`#1190`): investigate 에서만, 거기서는 필수 — 앞선 일감·결정에서 이어받은 제약 목록
    `[{source: 근거 출처, forbids: 정확히 무엇을 막나, allows: 일 자체와 겹칠 때 허용 범위(선택)}]` 또는 이어받은
    제약이 없으면 문자열 「없음」. 없거나 형식이 틀리면 거절되고, 기록되면 조사 노트에 목록이 남는다.
    """
    from ... import interview
    try:
        return interview.record(issue_id, step, result, user_answer, category=category,
                                divergence=divergence, divergence_reason=divergence_reason,
                                answer_context=answer_context,
                                inherited_constraints=inherited_constraints)
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "error": str(e)}          # #1273 — 맨 위 ok (문자열 안 문자열 아님)


@mcp.tool()
def interview_ask_tool(issue_id: int, stage: str, question: str, recommended: str, confidence: int,
                       alternatives: list[str] | None = None, gaps: str = "", prompt_id: str = "",
                       lightweight: dict | None = None, content: str = "",
                       approves: list[str] | None = None, scope: dict | None = None) -> dict:
    """사용자에게 묻기 **전에** 질문을 장부에 등록한다 (`#1040`).

    `stage`: classify · investigate · specify · reproduce · impact(인터뷰 단계) · spec(스펙 영역) · plan(플랜 등록) ·
    decision(진행 중 다른 결정). `recommended` 는 가장 추천하는 방안(필수), `alternatives` 는 다른 방안 0~3개다.
    `confidence` 는 지금 사용자 의도를 얼마나 파악했는지 0~100 — 70 미만이면 `gaps`(무엇이 비었나)를 적는다.
    등록한 뒤 질문을 「1. 추천 … 2. … 3. …」 형태로 보이고, 사용자가 보기 밖의 말을 해도 그대로 받는다.
    관문이 켜진 프로젝트는 이 질문을 현재 턴의 입력 훅이 전달한 `prompt_id` 로 등록한다.
    `lightweight`(`#1198`, 선택): spec 단계에서만 싣는다 — {content: 확정 스펙(여섯 항목), paths: 저장소 상대 파일
    경로 목록, checks: 검사 명령 인자 배열 목록}. 1번(추천)이 경량 진행, 대안(1개 이상 필수)이 일반 절차다.
    스펙과 실행 범위가 질문에 함께 보이고, 1번 확인이면 `interview_spec_tool` 이 같은 스펙과 함께 경량 플랜을 등록한다.
    `content`(`#1273`): spec 단계(경량 아님)에서 필수 — 보일 스펙 본문. 여섯 항목 제목이 빠지면 등록이 거절된다.
    `approves`(`#1336`): 커밋·push·파괴적 git 승인 질문이면 대상 작업 목록(commit · push · force · reset ·
    branch-delete · tag-delete · rebase). stage="decision", recommended="Y", alternatives=["N"] 인 객관식 Y/N 만 받는다.
    `#1337` — 재기동 뒤 E2E 정리는 `post-e2e`, 완료 조건 다시 쓰기는 `spec-rewrite`(새 완료 조건 원문을 `content`
    에 싣는다 — 질문 끝에 붙어 보이고, `spec_cases_tool` 이 그 원문과 정확히 대조한다).
    답은 Y = option 1 + confirm, N = option 2 + stop, Y/N 이 아닌 답은 option 없이 followup(다시 묻는다).
    PreToolUse 가드는 이 칸과 최신 답(Y, 10분)으로만 승인을 판정한다.
    `scope`(`#1339`): git 승인이면 {repo: 실제 저장소 절대 경로(worktree 면 그 경로), branch: 현재 브랜치} 필수 —
    가드가 명령의 저장소·브랜치와 대조한다. `#1343` — force·branch-delete·tag-delete 승인은 `scope.refs`(지우거나
    덮을 참조 목록)도 필수다. 가드가 명령의 실제 대상과 대조하고, refspec 없는 강제 push 는 판정 불가다. 등록 때
    저장소의 gitdir 를 풀어 적고 가드가 대조한다(git 아닌 경로엔 git 승인 등록이 거절된다). 판정 불가로 막힌 명령은 approves=["unresolved"] ·
    scope={command: 막힌 명령 원문 그대로}로 묻고, Y 뒤 같은 원문이 한 번만 통과한다.
    """
    from ... import interview
    from ... import interview_ledger as L
    try:
        interview.ask_order(issue_id, stage)              # #1273 — 앞 단계 미기록이면 다음 질문을 받지 않는다
        return L.ask(L.default_root(), issue_id, stage, question, recommended, alternatives or [],
                     confidence, gaps, prompt_id=prompt_id, require_prompt=L.gate_enabled(),
                     lightweight=lightweight, content=content, approves=approves,
                     scope=scope, executable=SC.runs_cases())   # #1366
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "error": str(e)}          # #1273 — 맨 위 ok (문자열 안 문자열 아님)


@mcp.tool()
def interview_answer_tool(issue_id: int, user_answer: str, answer_context: dict, divergence: str,
                          divergence_reason: str) -> dict:
    """진행 중 결정(decision) 질문의 사용자 답을 기록한다 (`#1057`).

    `interview_ask_tool(stage="decision")` 으로 등록하고 물은 질문의 답을 받은 턴에 부른다. 같은 세션의 열린
    decision 질문을 닫고(answered · followup_required · stopped), 일감에 결정 기록 노트(질문 · 추천 · 대안 ·
    사용자 원문 · 선택 · 해석 · 확신도)를 남긴다. `user_answer` 는 사용자 원문 그대로, `answer_context` 는
    현재 입력 훅의 prompt_id · action(confirm/followup/stop) · option(보기 선택이면 1부터)이다.
    `divergence` 는 추천 1번과의 관계(none · add · revise · flip), `divergence_reason` 은 그 해석 근거다.
    답을 기록하지 않은 채 턴을 끝내면 관문이 켜진 프로젝트의 Stop 훅이 막는다.
    """
    from ... import interview
    try:
        return interview.record_decision(issue_id, user_answer, answer_context=answer_context,
                                         divergence=divergence, divergence_reason=divergence_reason)
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "error": str(e)}          # #1273 — 맨 위 ok (문자열 안 문자열 아님)


@mcp.tool()
def interview_close_tool(issue_id: int, question_id: str, why: str, prompt_id: str) -> dict:
    """답을 기록할 길이 없는 질문을 까닭과 함께 닫는다 (`#1502`).

    기록 도구가 답을 거절하는 질문(예: 플랜이 이미 있는 일감의 spec 질문)과, 닫힌 일감에 다른 세션이 남긴 질문만
    닫는다. 답을 기록할 수 있는 질문은 거절한다. `why` 는 필수이고 장부와 일감 노트에 남는다. `prompt_id` 는 현재
    턴의 입력 훅이 준 ID 다. `question_id` 를 모르면 빈 글로 부른다 — 거절 사유에 열린 질문 번호가 실린다.
    """
    from ... import interview
    try:
        return interview.close_question(issue_id, question_id, why, prompt_id=prompt_id)
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "error": str(e)}          # #1273 — 맨 위 ok


@mcp.tool()
def check_result_tool(issue_id: int, check: str, rc: int, paths: list[str] | None = None, summary: str = "") -> str:
    """일감 작업 중 돌린 검사 결과를 실패 장부에 적는다 (`#1040` ③).

    rc≠0 이면 열린 실패로 남고, 같은 `check` 를 rc 0 으로 다시 적으면 닫힌다. `paths` 는 실패가 가리키는 저장소
    상대 경로다. 저장소 밖 파일은 전체 경로로 적는다 — 플랜 대상에 전체 경로로 적힌 파일이면 이번 일감 것으로 본다(`#1503`). 다음 `plan_start_tool` 판정이 이것을 읽는다 — 실패 경로가 전부 이번 일감 변경(시작 리비전 이후
    커밋 + 미커밋) 안이면 resume(고치고 다시 검사), 밖이거나 경로를 모르면 stop(보고하고 멈춘다, 공용 규칙 §1.1).
    """
    from ... import interview_ledger as L
    try:
        return json.dumps(L.record_check(L.default_root(), issue_id, check, rc, paths=paths or [],
                                         summary=summary), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def spec_cases_tool(issue_id: int, done: str, prompt_id: str) -> dict:
    """스펙 영역의 「완료 조건」 절만 실측 케이스로 다시 쓴다 (`#1333` D4) — 옛 일감이 마감 관문을 지나기 위한 경로.

    `done` 은 새 완료 조건 본문(케이스 줄 `- K<n> [단위|통합|E2E] 설명 · 경로: … · 입력: … · 기대: … · 명령: …`)이다.
    먼저 `interview_ask_tool(stage="decision", approves=["spec-rewrite"], content=done, recommended="Y",
    alternatives=["N"])` 로 등록해 보이고, 사용자 Y 를 `interview_answer_tool` 로 기록한 뒤 같은 `prompt_id` 로 부른다 —
    승인이 없거나 원문이 정확히 같지 않거나 이미 쓴 승인이면 거절(쓰기 0, `#1337`). 케이스 판정(`spec_cases`)은 승인 조회보다
    먼저다. 완료 조건 절과 같은 수준 이상의 제목은 거절된다. 다른 스펙 항목·영역 밖 본문은 그대로 둔다.
    """
    from ... import spec_rewrite
    try:
        return spec_rewrite.rewrite(issue_id, done, prompt_id=prompt_id, executable=SC.runs_cases())  # #1366
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "error": str(e)}


@mcp.tool()
def interview_spec_tool(issue_id: int, content: str, user_answer: str, divergence: str = "",
                        divergence_reason: str = "", answer_context: dict | None = None) -> dict:
    """착수 전 인터뷰의 마지막 — 확정 스펙(여섯 항목 제목)을 일감 본문의 스펙 영역(ax:spec)에 쓴다 (`#960`).

    파급 측정까지 모든 단계가 기록돼 있어야 열린다. 본문의 영역 밖 글자는 그대로 둔다. `user_answer` 는 요약을
    보인 뒤 받은 사용자 승인이다(필수). 스펙 영역이 생기면 `plan_start_tool` 판정이 `plan_needed` 가 된다.
    경량 선택(`#1198`)을 실은 질문에 1번으로 답하면 스펙과 경량 플랜을 한 번에 쓰고 `lightweight`(승인 질문 ID)를 싣는다.
    `answer_context` 에 현재 입력 훅의 prompt_id, 문맥 판단 action(confirm/followup/stop),
    보기 선택이면 option(1부터)을 쓴다. followup_required 이면 후속 질문을 등록한다.
    `divergence`·`divergence_reason`(`#1040`): 관문이 켜진 프로젝트에서 `user_answer` 가 질문 장부의 추천 1번과
    얼마나 어긋나는지 — none(어긋남 없음)·add(보강)·revise(수정)·flip(뒤집기)과 그 이유. 확신도는 서버가 계산한다.
    """
    from ... import interview
    try:
        return interview.write_spec(issue_id, content, user_answer, divergence=divergence,
                                    divergence_reason=divergence_reason, answer_context=answer_context,
                                    executable=SC.runs_cases())   # #1366
    except Exception as e:                               # noqa: BLE001
        return {"ok": False, "error": str(e)}          # #1273 — 맨 위 ok (문자열 안 문자열 아님)
