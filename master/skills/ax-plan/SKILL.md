---
name: ax-plan
description: AX 마스터에서 Redmine 일감을 **시작·재개·진행 마킹**할 때 쓴다 — 이슈 본문의 플랜 영역(`ax:plan`)을 확인하고, 없으면 사용자와 플랜을 짜서 등록하고, 태스크를 하나씩 작업중→완료로 옮긴다. "#N 진행해", "#N 시작하자", "일감 이어서", "다음 태스크", "T3 완료로", "플랜 짜자", "/ax-plan" 같은 발화에 발동. Claude·Codex 공용.
---

# ax-plan — 일감의 플랜 영역으로 일한다

## 목차

- 개요
- 사용 예
- 1. 도구 — `ax-projects` MCP
- 2. 일감을 시작할 때 — 구현보다 `ax-projects:plan_start_tool` 이 먼저다
- 3. 플랜을 짤 때 (`plan_needed`)
- 3-1. 일감 작업 시작·종료 — 브랜치와 리뷰 (`#879`, 마스터 AXCluster 저장소)
- 3-2. 한 번에 한 일감 — 잠금·보류·취소·완료 관문 (`#883`·`#889`)
- 4. 진행 마킹 — 시작할 때와 끝낼 때 둘 다
- 4-1. 경량 플랜 실행 (`#1198`)
- 5. 이 스킬이 바꾸지 않는 것

## 개요

정본: `~/ax-cluster/master/skills/ax-plan/SKILL.md` · 일감 `#826` · 본체 `master/plan_tools.py`

## 사용 예

이런 발화로 이 스킬이 쓰인다(description 의 발동 예):

    「#N 진행해」
    「#N 시작하자」
    「일감 이어서」
    「다음 태스크」
    「T3 완료로」
    「플랜 짜자」

구획은 위 목차의 제목으로 찾아 읽는다 — 절차는 「1. 도구 — `ax-projects` MCP」부터다.

## 1. 도구 — `ax-projects` MCP

    ax-projects:plan_start_tool(issue_id)                       시작 판정 + 7단계 표 (읽기)
    ax-projects:interview_ask_tool(issue_id, stage, question, recommended, confidence, alternatives, gaps, content)   묻기 전 질문 장부 (#1040·#1273)
    ax-projects:interview_answer_tool(issue_id, user_answer, answer_context, divergence, divergence_reason)   decision 답 기록 (#1057)
    ax-projects:interview_close_tool(issue_id, question_id, why, prompt_id)   답을 기록할 길이 없는 질문 닫기 (#1502)
    ax-projects:interview_step_tool(issue_id, step, result, user_answer, category, divergence, divergence_reason, inherited_constraints)   착수 전 인터뷰 단계 노트 (#960·#1190)
    ax-projects:interview_spec_tool(issue_id, content, user_answer)   인터뷰 끝 — 스펙 영역(ax:spec) 기록 (#960)
    ax-projects:plan_propose_tool(issue_id, tasks, checklist, why, autonomy, strategy)   플랜 제안 노트 — 태스크·완료 체크리스트·자율성·전략 (#963·#1107)
    ax-projects:health_suspects_tool(project)                   코드베이스 의심 목록 — 저장된 진단만 읽는다 (#1107)
    ax-projects:health_get_tool(serial, project)                  H 번호의 클래스·이유·상태를 조회 (#1116)
    ax-projects:health_set_state_tool(serial, state, reason, user_answer, project, commit, branch)   사람의 확정·오판·수정 완료를 기록 (#1116·#1284)
    ax-projects:plan_set_tool(issue_id, tasks, why, user_answer)   등록 — 최신 제안과 같은 목록 + 사용자 동의 (#963)
    ax-projects:plan_autonomy_tool(issue_id, value, why, tasks)    자율성 변경 → 대기 태스크만 재제안(스킬 ax-autonomy)
    ax-projects:plan_transition_tool(issue_id, task_id, to, note)   상태 전이 — 상태를 바꾸는 유일한 쓰기
    ax-projects:check_result_tool(issue_id, check, rc, paths, summary)   검사 결과 → 실패 장부 (#1040)
    ax-projects:issue_start_tool(issue_id, prompt_id)           작업 시작 — 로컬 issue/<N> · 시작 리비전 기록 (#879)
    ax-projects:issue_finish_tool(issue_id, confirm=False)      작업 종료 — main 적용 · 마감 추적 등록 · 잠금 해제 (#879·#884)

MCP 가 안 보이거나 실패하면 사유를 보고하고 묻는다. `ax-client:redmine_note` 로 본문 전체를 보내
플랜을 고치는 우회는 하지 않는다 — 그 경로는 T2 규칙(근거 없는 완료 거절 등)을 거치지 않는다.

## 2. 일감을 시작할 때 — 구현보다 `ax-projects:plan_start_tool` 이 먼저다

판정이 `ok: false` 면 **구현하지 않는다.** 응답의 `next_action` 이 할 일이다.
🔴 `#920` — 운영 시작은 `ax-projects:issue_start_tool` 로만 한다. 연결의 clientInfo 가 작성 계열 기록이 되어
리뷰 큐가 교차 계열 리뷰어를 고르므로, `issue_flow.start` 파이썬 직접 호출은 거절된다. 지휘자를 교대했으면
이어받은 세션도 이 도구를 한 번 불러 계열을 더한다(같은 worktree 면 `already`).

    interview_needed ↓ 아래 「착수 전 인터뷰」 — 플랜·스펙 영역이 둘 다 없다 (#960)
    spec_invalid     스펙 영역 태그 오류를 보여 주고 본문을 함께 고친다
    plan_needed      ↓ 3절 — 스펙 영역은 있고 플랜이 없다. 플랜을 짠다
    no_spec          플랜만 있고 본문에 글이 없는 옛 일감 — 스펙을 사용자와 먼저 쓴다
    plan_invalid     형식 오류를 보여 주고 본문을 함께 고친다
    plan_violations  규칙 위반을 보여 주고 함께 고친다
    blocked          차단 사유·대기 선행을 보고하고 멈춘다
    plan_done        태스크는 끝났다 — 일감 완료는 스펙·승인 규칙으로 따로 판단한다
    resume           작업중 태스크를 **실제 코드·리비전과 대조한 뒤** 이어서 한다
    next             그 태스크를 `ax-projects:plan_transition_tool(…, "작업중")` 으로 옮기고 시작한다

`steps` 는 프로젝트 kind 별 7단계 표다 — `해당없음` 단계는 하지 않고, `조건부` 는 태스크가 정한다.

`spec_missing` (`#911`) 은 스펙 템플릿 [`docs/issue-spec.md`](../../../docs/issue-spec.md) 의 여섯 항목 중 제목 줄에
없는 것의 키다 — **경고일 뿐 판정을 바꾸지 않는다.** 새 스펙은 아래 인터뷰의 스펙 영역으로 쓴다.

**착수 전 인터뷰** (`#960`, 절차 정본 [`docs/issue-spec.md`](../../../docs/issue-spec.md) §4) — 판정이 `interview_needed`
이면 한다. 사람이 대화창에 있을 때만 한다 — 워커·자동 리뷰·훅 경로에서는 묻지 않는다.
**순서는 도구가 강제한다** — 앞 단계 노트가 없으면 다음 단계 기록이 거절되고, 스펙 영역이 없으면 플랜 등록이
거절된다. 판정 응답의 `interview`(다음 단계·분류 목록)와 `materials`(Python 이 모은 일감 본문·코멘트·마일스톤·
RAG·온톨로지·보고서·최근 완료 일감)가 재료다 — 같은 조회를 세션이 다시 하지 않는다.

    분류       첫 질문. 마일스톤·제목·사용자 발화로 예측하고 되묻는다 — 분류 목록은 `interview.categories`
    조사       분류 문서 본문(`guide`)이 무엇을 찾고 물을지 말한다
    명세       사용자 언어로 목표를 되말하고 고친다 — 완료 조건·비범위를 정한다
    재현       분류 문서 `steps` 에 있을 때만(버그). 없으면 도구가 건너뜀 노트를 남긴다
    파급 측정   고칠 자리의 호출자·인접 모듈·상주 서비스·배달 대상
    스펙 영역   여섯 항목 요약을 보이고 명시 승인을 받은 뒤 `ax-projects:interview_spec_tool`

- 단계마다 **결과 제시 → 사용자 확인 → `ax-projects:interview_step_tool`** 로 끝낸다. `result` 는 보인 결과,
  `user_answer` 는 사용자의 확인·답이다(둘 다 필수). `category` 는 분류 단계에서만 준다.
- 🔴 `#1273` — **기록 도구의 응답 맨 위 `ok` 를 확인한 뒤에만 「기록했다」고 말한다.** `ok: false` 면 사유를 그대로
  보이고 같은 턴에 고쳐 다시 부른다(같은 입력 ID 로 다시 기록된다). 앞 단계가 기록되지 않았으면 다음 단계 질문
  등록(`ax-projects:interview_ask_tool`)이 거절되고, 기록 안 된 답이 남은 채 턴을 끝내면 Stop 훅이 막는다.
  스펙 질문은 보일 본문을 `content` 로 실어 등록한다 — 여섯 항목 제목이 빠지면 승인을 묻기 전에 거절된다.
- `#1502` — 답을 기록할 수 없는 질문은 등록이 거절되고 사유에 대신 할 일이 온다(플랜이 있는 일감의 스펙 질문 ·
  스펙을 쓴 뒤의 단계 질문 · 제안 없는 플랜 질문). 이미 남은 질문은 `ax-projects:interview_close_tool` 로 까닭과
  함께 닫는다. 답을 기록할 수 있는 질문은 닫히지 않는다.
- 🔴 `#1190` — 조사 단계 기록은 `inherited_constraints` 가 필수다: 앞선 일감·결정에서 이어받은 제약 목록
  `[{source: 근거 출처, forbids: 정확히 무엇을 막나, allows: 일 자체와 겹칠 때 허용 범위(선택)}]` 또는 「없음」.
  옛 거절 근거를 금지 대상 확인 없이 전제로 옮기지 않게 하는 칸이다(#1178) — 무엇을 찾는지는 분류 문서 조사 절.
  다른 단계에 주면 거절된다.
- 사용자가 「다르다」고 하면 그 단계를 다시 기록한다 — 최신 노트가 기준이고 뒤 단계는 다시 한다.
- 응답의 `next` 가 다음 단계다. 단계를 고르는 것은 그 값이지 내 짐작이 아니다.
- 분류 응답에 `wayfinder_ask` 가 실려 오면(머리말 `wayfinder_ask: true` 인 분류 — 지금은 신규 기능) 조사 단계 전에
  그 `question` 을 사용자에게 그대로 묻는다(`#982`). 수락이면 `ax-wayfinder` 스킬로 넘어가고 지금 일감이 맵의
  Root 가 된다. 거절이면 이 인터뷰를 이어 간다. 버그·수정·검증 분류에는 실리지 않는다 — 묻지 않는다.
- 🔴 `#1396` — 새로 만들거나 고칠 **클래스가 둘 이상**이면 명세 단계에서 0단계(클래스와 서로 부르는 선언을 먼저 만드는
  사이클)를 제안한다. 쓸지는 사용자가 정한다. 물을 것과 진행 순서는 [`reference/prefill.md`](reference/prefill.md) 를 읽고 따른다.
- 분류 문서: [`reference/category-bug.md`](reference/category-bug.md) ·
  [`reference/category-modify.md`](reference/category-modify.md) ·
  [`reference/category-feature.md`](reference/category-feature.md) ·
  [`reference/category-verify.md`](reference/category-verify.md)(코드 무변경 실물 판정 — 웨이파인더 검증 노드, `#1025`) ·
  [`reference/category-refactor.md`](reference/category-refactor.md)(동작 불변 건강도 리팩터 — 조사·명세만, 스펙 완료 조건에
  「동작 보존」 줄이 없으면 스펙 기록 거절, `#1283`)
  — 분류를 더할 때는 문서 하나를 더한다(머리말 `name`·`label`·`steps`).

질문하는 방식(#939)은 그대로다:

    장부     묻기 전에 ax-projects:interview_ask_tool — stage(단계·spec·plan·decision) · 추천 1번(필수) · 대안 0~3 ·
             확신도 0~100(70 미만이면 gaps) · spec 이면 content(보일 스펙 본문, #1273)
    가설     「가설: …」 / 「확신도: N — 빈 것: …」 를 질문보다 먼저 보인다
    질문     한 턴에 하나 · 「질문: …」 다음에 「1. 추천 … 2. … 3. …」 · 보기 밖의 채팅 답도 그대로 받는다
    답 판단  등록한 질문·보기와 사용자 원문을 함께 읽는다. 문맥상 분명한 선택·동의는 confirm,
             수정·보강·확인이 필요한 의견은 followup, 명시적 중단은 stop. 특정 문법으로 다시 입력시키지 않는다.
    기록     현재 입력 훅의 prompt_id를 질문 등록과 답변의 answer_context에 넣는다.
             answer_context = {prompt_id, action, option(보기 선택일 때 1부터)}.
             user_answer는 사용자 원문, divergence는 추천안과의 관계(none·add·revise·flip),
             divergence_reason은 그 해석의 근거다.
             followup_required를 받으면 의견을 반영한 질문을 같은 단계에 등록해 보여 준다.
             decision 질문의 답은 받은 턴에 ax-projects:interview_answer_tool 로 기록한다(#1057) — 장부를 닫고
             일감에 결정 기록 노트를 남긴다. 기록하지 않고 턴을 끝내면 Stop 훅이 막는다
             「알아서 해」는 A/B 둘로 좁혀 다시 묻는다
    멈춤     스펙 영역을 쓴 턴은 거기까지 — 플랜 등록·구현은 다음 턴

`AskUserQuestion` 같은 선택지 도구로 물을 때도 같다 — 질문 문장에 가설과 추정 답을 싣고, 추천 선택지를 맨 앞에 둔다.
`#1340` — Claude 에서는 선택지 창 답도 입력 장부에 「선택」(`kind: choice`)으로 남고, 도구 결과 뒤 컨텍스트에
`AX interview prompt_id for this choice: <ID>` 가 온다. 그 답은 이 ID 를 `answer_context.prompt_id` 로 기록한다(질문은 창을
띄우기 전에 등록). 승인 질문(`approves`)은 선택지 창 답으로 확정되지 않는다 — 채팅 Y/N 으로 받는다. Codex 는 해당 없다.
🔴 `#1040`·`#1051` — 관문(`interview_gate: enforce`)은 질문 선등록·같은 세션의 실제 입력 원문·단계 순서를 검증한다.
활성 질문에 세션 연결이 없는 이전 장부에서 재개하면 현재 입력 ID로 질문을 등록해 사용자와 다시 문답한다.

## 3. 플랜을 짤 때 (`plan_needed`)

1. `ax-projects:search_context_tool`(task_type=`user_command`, user_request=사용자 원문 그대로)로 기존 설계·기능을 찾는다
2. 결과를 **현재 소스와 대조한다** — 합성 문서는 어느 파일을 볼지 찾는 데까지다
3. 요청에 따로 검증할 기능이 둘 이상이면 태스크 전에 **기능 분해 표**(10줄 이내 · 기능·책임·선행·검증,
   `docs/issue-spec.md` §5)를 먼저 보이고 승인받는다 — 승인된 행이 태스크나 자식 일감의 단위가 된다
4. 근거와 함께 작은 태스크(목표·대상·선행·검증)와 **개발 완료 체크리스트**(스펙 영역의 완료 조건에서)를
   **사용자와 대화로** 정한다 — 모호하거나 정보가 없으면 묻는다, 인터뷰가 끝났어도 추측으로 채우지 않는다.
   남은 갈림길은 위 「착수 전 인터뷰」의 가설·질문 형식으로 묻는다
5. **제안** — `ax-projects:plan_propose_tool(issue_id, tasks, checklist, why, autonomy)` 로 제안 노트를 남기고 표를
   보인다(`#963`). 자율성은 비우면 지금 값(없으면 0.5). 사용자가 고치면 다시 제안한다 — 최신 제안이 기준이다.
   응답에 `diagnostics`(`#1106`)가 있으면 대상 파일의 기존 건강도 진단이다. `summary` 와 `files` 의 지적을 표와 함께
   보이고(`note` 가 있으면 같이), `ask` 가 있으면 그대로 묻는다. 동의하면 운영 저장소에서 `command` 를 실행한 뒤 다시
   제안해 결과를 보인다(파일당 상용 LLM 1회 — 동의 없이 돌리지 않는다). 거절하면 그대로 진행하고, `error` 면 사유만 보인다.
   `diagnostics.static`(`#1211`)은 LLM 없는 1차 정적 의심이다 — 파일별 `score`·`signals`·`stale` 를 `note` 와 함께 보이되
   전략 질문은 걸지 않는다. `ask` 의 「(정적 의심)」 파일은 상세 검사를 권하는 자리다.
   🔴 **전략**(`#1107`·`#1111`) — `diagnostics.strategy_ask` 가 있으면 파일·클래스별 `say`(예: 「… 망가진 것으로 의심 [0.7]」)와
   이유를 보이고 셋 중 무엇으로 할지 묻는다. 의심은 모델의 예측이며 확정은 사람만 한다. 답을 `strategy={choice, why, how}` 로
   실어 다시 제안한다 — 없으면 등록이 거절된다. 대신 고르지 않는다.
   `#1283` — 이 일감에 연결된 H(`#1281` 일감화)는 그 H 를 고치는 것이 이 일감이라 전략 질문에서 빠진다. 진단에는
   `own: true` 와 「이 일감이 고치는 H」 `note` 로 남으니 표에 함께 보인다. 연결을 못 읽으면 지금처럼 묻고
   `diagnostics.linked_error` 를 보인다.

       기존 구조 유지    그냥 기존 방식대로 · how = 최소 수정 범위와 회귀 검사
       국소 개선         이번 작업 범위만 최소로 고치기 · how = 고칠 범위 · 유지할 동작 · 따라 쓰지 않을 문제 패턴
       선행 구조 개선    전반을 고친 뒤 작업하기 · how = 영향받는 호출자 · 동작 보존 확인, tasks = 구조 개선 태스크 ID(원래 작업은 그 뒤)

   고른 전략은 체크리스트 `C0` 으로 본문에 남고, 마감 전에 지켰는지 근거와 함께 「충족」으로 옮긴다. 사용자가
   목록을 보자고 하면 `ax-projects:health_suspects_tool` 결과를 `note` 와 함께 보인다.
   **확정·오판** (`#1116`) — 각 지적의 H 번호(`label`)와 상태를 같이 보인다. `stale` 이면 검사 뒤 파일이 바뀐 것이다.
   사용자와 현재 소스를 대조하고, 결정과 이유를 확인한 뒤 `ax-projects:health_set_state_tool` 로 기록해 플랜을 다시 제안한다.
   확정은 고칠 때까지 「망가졌다」로 알리고, 오판은 그 코드가 바뀔 때까지 목록에서 뺀다.
   🔴 **미룬 결정**(`#1056`) — 응답에 `open_decisions_ask` 가 있으면 스펙 「열린 결정」에서 플랜·구현으로 미룬 줄(`D1`..)이다.
   표와 함께 줄마다 「이 플랜에서 정함(답)」인지 「어느 태스크에서 묻고 정함」인지 묻고, 답을
   `open_decisions=[{id, how: "plan", answer} | {id, how: "task", task: "T<n>"}]` 로 실어 다시 제안한다 — 빠진 줄이
   있으면 새 플랜 등록이 거절된다. 「T<n> 에서 정함」으로 둔 결정은 그 태스크를 시작할 때 decision 질문으로 묻는다.
6. **동의 → 등록** — 동의를 받으면 그 목록 그대로 `ax-projects:plan_set_tool(…, user_answer=사용자 동의 원문)`.
   제안과 다른 목록·빈 동의는 거절된다. 체크리스트·자율성은 제안에서 온다. 새 플랜은 스펙 영역이 없으면
   거절된다(`#960`) — 그때는 착수 전 인터뷰부터다. 제안 노트가 없는 옛 플랜의 편집은 지금처럼 된다
   `#1474` — 제안 응답에 `distribute_ask` 가 있으면 작업할 클래스가 둘 이상이다. 등록한 다음 그 `question` 을 묻는다.
   하겠다고 하면 `distribute` 스킬로 가고 이 일감을 `parent_issue` 에 적는다. 아니면 그 답을 한 턴의
   입력 번호를 `prompt_id` 에 실어 `ax-projects:issue_start_tool` 로 시작한다(`#1479`). 묻지 않았으면 `step: distribute` 로 거절되고
   물을 말이 온다. 번호를 지어내지 않는다.

`tasks` 항목: `id`·`goal` 필수, `target`·`deps`(목록)·`check`·`steps` 선택. `state`·`evidence` 는
넣지 않는다 — 새 태스크는 「대기」로 들어간다. `steps` 는 그 태스크가 하는 **조건부 단계 번호**
(`ax-projects:plan_start_tool` 의 `steps` 표에서 「조건부」인 것, 예 `[2, 6]`)다 — 추측으로 채우지 말고 사용자와 정한다.

## 3-1. 일감 작업 시작·종료 — 브랜치와 리뷰 (`#879`, 마스터 AXCluster 저장소)

- 첫 태스크에 손대기 **전에** `ax-projects:issue_start_tool` 을 부른다. 플랜이 없거나 판정이 ok 가 아니면
  거절된다. 깨끗한 `main` = `origin/main` 이어야 하고, 아니면 사유를 보고하고 멈춘다(고치지 않는다).
  🔴 `#907` — **이 절은 AXCluster(`requester: master`) 전용이다.** 운영 저장소(`/home/sim/ax-cluster`)는
  서비스가 실행하는 코드라 **늘 `main` 에 둔다.** 시작은 `AXCluster/config.yaml` 의
  `master_workspace.issue_worktree_root`(`/home/sim/ax-cluster/.ax-issues`) 아래 `<N>` 에 `issue/<N>` worktree 를
  만든다. **응답의 `repo` 가 그 worktree 이고 편집·검사·커밋은 거기서 한다**(`checkout` = 운영 저장소 —
  거기서 편집하지 않는다). 값이 없거나 `requester: master` 가 아니면 시작이 거절된다 — 경로를 추정하지 않는다.
  🔴 `#906` — `track.local_clone`(`AXCluster/repo`)은 색인기의 main 추적 미러다(push 봉인). 작업 위치가
  아니며, 봉인된 저장소·미러 안 경로는 거절된다.
  [중요] 게임·언리얼 프로젝트는 이 절을 쓰지 않는다 — `.33` 요청자가 자기 저장소의 로컬 브랜치에서 한다(아래 `.33` 줄).
  `master_workspace` 를 그 프로젝트 config 에 두면 읽기 단계에서 설정 오류로 거절된다.
- 커밋은 worktree 의 `issue/<N>`에 쌓는다. 🔴 사용자가 그 일감에 「진행해」라고 했으면 공용 규칙
  `docs/orchestrator-rules.md` §1.9(일감 완결 흐름)대로 커밋·`confirm=True`·재기동(판정된 것만)·배달까지
  묻지 않고 끝낸다. 그 밖에는 커밋마다 승인을 받는다.
  🔴 `#1336` — 그 승인은 `ax-projects:interview_ask_tool`(stage=decision, recommended="Y", alternatives=["N"],
  `approves`=[commit · push · force · reset · branch-delete · tag-delete · rebase 중 대상])로 묻는다. 답은 Y = option 1 +
  confirm, N = option 2 + stop, Y/N 이 아닌 답은 option 없이 followup 으로 적고 다시 묻는다. PreToolUse 가드는 이 칸과
  최신 답만 본다 — 칸 없는 질문의 승인으로는 커밋·push·파괴적 git 이 풀리지 않는다.
  🔴 `#1339` — git 승인은 `scope={repo: 실행할 저장소 절대 경로(worktree 면 그 경로), branch: 현재 브랜치}` 도 싣는다.
  가드는 명령의 실제 저장소·브랜치와 대조하고, 범위가 없거나 다르면 풀리지 않는다.
  🔴 `#1343` — force·branch-delete·tag-delete 승인은 `scope.refs`(지우거나 덮을 참조 목록)도 필수다. 가드가 명령의
  실제 대상과 대조하고, refspec 없는 강제 push 는 판정 불가다. 등록 때 저장소의 gitdir 를 풀어 적고 가드가 대조한다
  (git 아닌 경로엔 git 승인 등록이 거절된다). 가드가 「판정 불가」로 막은 명령은
  단순한 형태로 다시 쓰거나, 막힌 원문을 보이고 `approves=["unresolved"]`·`scope={command: 원문 그대로}` 로 물어
  Y 뒤 같은 원문을 한 번 실행한다.
- 🔴 `#1169` — 자동 리뷰 지적(R 항목)을 고친 커밋은 메시지 끝 트레일러에 행 번호까지 적는다:
  `Fixes-Review: R660-1, R662-4`. 마감(`ax-projects:issue_finish_tool`, `confirm=True`) 때 범위 커밋의 이 줄만 읽어 그 항목을
  `applied` + 그 커밋으로 기록한다 — 본문·제목의 R 번호 언급은 읽지 않는다. `dismissed`·다른 커밋 `applied` 는
  덮지 않고 충돌로, 없는 번호는 거절로 마감 노트·응답 `fixes`·`problems` 에 남는다(마감은 그대로). 재시도 대기는
  리뷰 큐 주기 동기화가 라운드가 열려 있는 동안 다시 시도한다. `.33` 게임 프로젝트 마감(`ax-client:issue_finish`)도
  같은 규칙으로 처리한다 — 트레일러는 그 프로젝트의 Gitea 저장소에서 읽는다(`#1171`).
  `#1176` — 일감이 고칠 항목은 본문에 줄 머리 `Review-Items: R660-1, R662-4` 로 적는다. 마감 때 이 줄 중 범위
  트레일러에 없는 항목을 노트 한 줄(「리뷰 항목 누락 — …」)로 알린다 — 경고만이고 마감·`ok`·`problems` 는 그대로다.
- 모든 태스크가 끝나면 `ax-projects:issue_finish_tool(N)`(기본 `confirm=False`)으로 범위·커밋 목록을 확인하고
  승인(§1.9 의 「진행해」 포함) 뒤에 `confirm=True` 로 부른다. 그 호출이 push·로컬 브랜치 삭제·**마감 추적 등록**
  (범위의 해시 전부)·색인기 리뷰 연결·**잠금 해제**·Redmine 「리뷰 요청」 노트와 **「완료」·100 닫기**를
  이어서 한다(`#884`·`#889` — main 적용 = 마감). worktree 방식에서는 push 뒤 **운영 `main` 을 끝 커밋으로
  fast-forward**(= oneshot 서비스가 그 코드를 쓰기 시작)하고 worktree 를 지운다. 상주 서비스 재기동은 §1.9 재기동 정책(신선도 판정된 것만 · oneshot 확인)을 따른다. 기존 remote·쓰기 가드가 거절하면 우회하지 않고 보고한다.
  `#1058` — `origin/main` 이 앞서 나가 base 단계에서 거절되면 응답의 `incoming`(들어온 커밋·겹친 파일)을 보인다.
  `merge_offer` 가 있으면(겹침 없음) 머지 커밋 안을 묻고, 승인 뒤 `ax-projects:issue_finish_tool(N, merge_main=True)` →
  검사 다시 → 미리보기 → `confirm=True`. 겹치면 해결을 사람에게 묻는다(rebase·강제 push 안 함).
  🔴 `#1075` — 웨이파인더 노드 일감이면 마감 응답의 `map.next` 가 그 Root 의 **다음 행동**이다(`kind`·`say`·`options`).
  완료 보고에 `say` 를 그대로 보이고 그 행동을 사용자에게 묻는다(`ax-wayfinder` §3.5) — 다음 노드는 제안·동의 뒤에만
  등록한다. `map.skipped`(노드 표지 없음)면 해당 없다.
  `#1400` — 웨이파인더 노드 일감의 제목이나 주제를 바꿨으면 `ax-wayfinder-renew` 스킬로 Root 지도에도 반영한다.
  범위 리뷰를 직접 등재하지 않는다 — **해시별 커밋 리뷰**가
  끝날 때마다 진행 노트가 붙고, 모두 끝나면 **종합 리뷰 1회**가 걸려 그 결과가 같은 일감에 노트로 붙는다
  (닫힌 일감에도 붙는다 · 다시 열거나 새 일감을 만들지 않는다). 기다리지 않고 다음 일감으로 간다.
- 🔴 마감 뒤 기록 (사용자 결정 2026-11-08) — 셋의 몫이 다르다:
  **리포트**는 일감 커밋 시점까지 쓰고 끝에 「최종 결과는 Redmine 마감 노트」 한 줄을 둔다(마감 뒤 다시 고치지 않는다).
  **Redmine** 마감 노트가 마감 결과의 정본이다(`ax-projects:issue_finish_tool` 이 남긴다 — 배포 결과는 노트로 덧붙인다).
  **인수인계서**(`docs/orchestrator-handoff.md`)는 🔴 **묻고 허락할 때만** 마감 직후 main 에 문서 커밋 하나로 갱신한다
  (`#1203`, 사용자 2026-12-12) — 마감 응답 `handoff_ask` 의 `question` 을 `ax-projects:interview_ask_tool`(stage=decision)로
  묻고 답을 `ax-projects:interview_answer_tool` 로 기록한다. 허락이면 `yes`(인수인계 커밋·push 뒤 마무리 명령 한 번),
  거절이면 `no`(`--no-handoff` — 인계 커밋 없이 배달, 노트에 「인계 생략 — 사용자 거절」). 운영 체크아웃에 미커밋으로 두면 다음
  `ax-projects:issue_start_tool` 이 거절된다. 🔴 **순서: 재기동 → 인수인계서 커밋·push → 마지막에 배달
  (`master.client update`) → `check` rc0.** 🔴 `#921` — 이 순서는 **명령 하나가 집행한다**: 마감 응답의 `next`
  (`.venv/bin/python -m master.issue_wrapup <N>`, 운영 저장소에서). 신선도 판정된 상주만 재기동하고(상주마다 자기 oneshot 만 대기 — 상한 넘긴 상주만 남겨 rc 1, #1059),
  인수인계서가 끝 커밋 뒤에 없고 `--no-handoff` 도 없으면 **배달 전에 rc 2 로 멈춘다**(묻지 않고 부른 경우 — 위 질문을 한다) — 인수인계 커밋·push 뒤 같은 명령을 다시 부르면
  배달·마스터 정렬(`master-local --apply`·`--check`, #1061)·기록까지 끝난다(rc 0). rc 1 은 실패 보고다(고치지 않는다). 배달을 인수인계 커밋보다 먼저 하면 워커가 1커밋 뒤처진다(#916) —
  그래서 인수인계서에는 배달 **예정**(「이 커밋 직후 배달」)으로 적고, 배달 결과는 Redmine 마감 노트에 덧붙인다.
  `#1275` — 마무리 출력에 `session: 세션 MCP 재연결 필요 — …` 줄이 있으면 이 세션의 그 서버는 옛 코드·도구 목록이다.
  사용자에게 `/mcp` 재연결을 요청하고, 그 서버로 하는 실측(C 항목)은 재연결 뒤에 한다. 줄이 없으면 재연결이 필요 없다.
  `#1282` — 마감 응답에 `health_ask` 가 있으면 이 일감에 연결된 확정 H 가 있다. 마무리 명령 뒤(색인 미러가 끝 커밋을
  받은 뒤) 그 `question` 을 `ax-projects:interview_ask_tool`(stage=decision)로 묻는다 — 파일당 상용 LLM 1회다. 동의하면
  운영 저장소에서 `command` 를 돌리고 `after`(`health_check linked <프로젝트> <N>`, 읽기)로 판정을 보인다. 「고침 기록 제안」인
  H 만 사용자에게 다시 묻고, 동의하면 `ax-projects:health_set_state_tool`(state=`applied`, `user_answer`, 고친 `commit`)로 기록한다.
  「확정 유지」·「재검사 전」은 그대로 둔다 — 자동으로 닫지 않는다(`#1116`). 거절이면 아무것도 돌리지 않는다.
- 등록이 실패하면 잠금이 **남고 일감도 열린 채다**(`registered: false` · `closed: false` · `why`) — 리뷰가
  이어지지 않은 채 다음으로 가지 않게 하는 장치다. 사유를 보고하고 묻는다(같은 인자로 다시 부르면 같은
  범위는 `already`). 닫기만 실패하면(`closed: false` · `Redmine 닫기` in `why`) 노트는 남는다 — 보고하고 묻는다.
- `.33` 요청자는 같은 규칙을 `ax-client` 도구(`plan_*`·`issue_*`, 8101 대행)와 `ax-issue` 스킬로 쓴다 —
  git 은 그 기계 저장소의 로컬 브랜치 `issue/<N>` 에서 하고 인프라는 기록만 한다(본체 `master/issue_infra.py`).
  `#1474` — 작업할 클래스가 둘 이상이면 플랜 다음에 분산 작업을 묻는다. 묻지 않은 시작은 `step: distribute` 로 거절된다. 마감 범위만은
  마스터가 Gitea 저장소에서 읽어 확인하고, 해시는 도구가 git 에서 구한다 — 세션이 적어 넣지 않는다(`#933`).
  🔴 `#931` — 그 `ax-client:issue_start`·`ax-client:issue_finish`·`ax-client:issue_pause`·`ax-client:issue_cancel` 은
  게임 프로젝트용이다.
  AXCluster(`requester: master`)를 대상으로 부르면 서버가 `step: requester` 로 거절한다(잠금·추적·Redmine
  무변경) — 이 절의 `ax-projects` 도구를 쓴다. `ax-client:plan_*` 은 AXCluster 에도 그대로 된다.

## 3-2. 한 번에 한 일감 — 잠금·보류·취소·완료 관문 (`#883`·`#889`)

    ax-projects:issue_pause_tool(issue_id)                              보류 — 잠금 해제 · 브랜치 유지
    ax-projects:issue_cancel_tool(issue_id, confirm=False, delete_branch=False)   취소 — 기본은 미리보기

- `ax-projects:issue_start_tool` 가 일감 잠금을 잡는다. 잠금은 `ax-projects:issue_finish_tool` 가 **마감 추적 등록에 성공한 뒤** 푼다
  (`#884` T5, 사용자 결정 2026-11-04) — 그 전(작업 중·등록 실패)에는
  다른 일감의 `ax-projects:issue_start_tool`·「작업중」 전이가 `#N 작업이 진행 중이다` 로 거절된다 — 그 문장을
  사용자에게 보여 주고 **완료·보류·취소 중 무엇을 할지 묻는다.** 잠금 파일을 손으로 고치지 않는다.
- 보류는 깨끗한 `issue/<N>` worktree 에서만 된다 — worktree 를 지우고 브랜치는 남긴다. 재개는
  `ax-projects:issue_start_tool(N)` 을 다시 부르면 worktree 가 다시 생긴다.
- 취소는 `confirm=False` 미리보기의 **로컬 전용 커밋 목록**을 보여 주고 승인을 받은 뒤 `confirm=True`.
  브랜치 삭제(`delete_branch=True`)는 그 목록을 보여 준 **별도 승인**이 있을 때만이다.
- 일감 마감은 **`ax-projects:issue_finish_tool` 하나**다 — main 에 적용하면 그 자리에서 「완료」·100 으로 닫힌다(`#889`,
  사용자 결정 2026-11-06·11-07). 손으로 「완료」를 보내면 `redmine.update_issue` 관문이 **일감 잠금만** 본다:
  그 일감이 아직 작업 중(잠금 활성·보류 — 등록된 프로젝트 트윈을 훑는다)이면 `[주의] … 완료 거절` 로
  아무것도 쓰지 않는다 — finish·보류·취소가 먼저다. 잠금 밖 일감은 그대로 닫힌다. 읽기 실패면 막는다.
  **리뷰는 관문이 아니다** — 해시별·종합 리뷰의 높음 지적은 노트·R번호 게시판·주간 플랜으로 올라가고,
  처리(수정 후 applied · 오탐이면 `ax-client:update_fix_status(dismissed, note=사유)`)는 사용자와 정해 별건으로 한다.

## 4. 진행 마킹 — 시작할 때와 끝낼 때 둘 다

- 태스크에 손대기 **전에** `작업중` 으로 옮긴다 (선행이 안 끝났으면 거절된다)
- 끝나면 `완료` + `note` 에 근거(커밋 해시·검사 결과). 근거 없는 완료는 거절된다
- `#1205` — 작업 중 검사는 `python -m master.sweep --changed`(바뀐 것과 그것을 직접 쓰는 검사만)나
  `--only` 로 돌린다. 🔴 `#1466` — 전체 검사와 스펙 케이스는 커밋한 뒤 일감 worktree 에서
  `.venv/bin/python -m master.finish_check <N>` 으로 **한 번** 돌리고 끝날 때까지 한 호출로 기다린다. 마감이 그 결과를 쓴다.
  커밋 전에 따로 전수를 돌리지 않는다(공용 규칙 §1.9). `#1511` — 스펙에 전체 검사가 없으면 이 명령과 마감이 더해 돌린다.
  끝줄이 「결과를 저장하지 못해」면 마감 때 같은 검사를 다시 돈다 — 까닭을 보고한다
- 응답에 `evidence_warning`(`#908`)이 실리면 근거에 커밋·검사·관측 표지가 없거나 「검사 미실시」가 적힌 것이다.
  전이는 이미 됐다(경고만) — 사용자에게 그대로 보이고, 실제로 검사를 안 했으면 그 사실을 보고에 남긴다
- 막히면 `차단` + 사유, 이번 범위가 아니면 `해당없음` + 사유
- 응답의 `next` 가 다음 판정이다 — 다음 태스크를 고르는 것은 그 판정이지 내 짐작이 아니다
- 🔴 `#1040` — 판정이 `resume`·`next` 면 **그 턴에 이어 간다.** 「재개했다」고 말하고 턴을 끝내지 않는다. 멈출 수 있는
  것은 셋뿐이다: 사용자에게 물을 것이 있을 때(`ax-projects:interview_ask_tool` stage=`decision` 으로 등록하고 묻는다 — 답은 `ax-projects:interview_answer_tool` 로 기록) · 판정이
  `stop` 일 때 · 사용자가 멈추라고 했을 때. 관문이 켜진 프로젝트는 `Stop` 훅이 그 밖의 턴 종료를 막는다
- 🔴 `#1040` — 검사가 실패하면 `ax-projects:check_result_tool(issue_id, check, rc, paths, summary)` 로 적고
  `ax-projects:plan_start_tool` 판정을 다시 본다. `resume`(실패 경로가 이번 일감 변경 안)이면 고치고 같은 검사를
  rc 0 으로 다시 적는다 · `stop`(변경 밖·경로 모름)이면 원인만 조사하고 고치지 않고 보고한다(공용 규칙 §1.1).
  `#1503` — 저장소 밖 파일은 플랜 대상에 **전체 경로로**(`/…`·`~/…`, 폴더도 된다) 적혀 있으면 이번 일감 것이다. `paths` 에도
  전체 경로로 적는다. 「(읽기만)」 대상·이름만 적은 대상·운영 저장소 안의 파일은 해당하지 않는다
- **개발 완료 체크리스트**(`C<n>`, `#963`)도 같은 도구로 **작업 중에** 표시한다 — `충족` + 근거(빈약하면 경고만) ·
  `제외` + 사유 + `user_answer`(사용자 답, 없으면 거절) · 다시 볼 때 `미확인` + 사유 ·
  「실측 대기」·「실측 실패」는 없다(`#1333` — 전이가 거절된다)
- 🔴 `#1333` — **실측은 스펙 완료 조건의 케이스다.** 스펙을 정할 때 완료 조건마다 `- K<n> [단위|통합|E2E] 설명 · 경로: … ·
  입력: … · 기대: … · 명령: …` 한 줄을 사용자와 정한다(E2E 하나 이상 · E2E 는 경로·입력 필수 · 대역 명령 금지 — 스펙 기록이
  거절한다). 기대 칸은 출력에 들어 있어야 할 글과 선택 `rc=<n>`(없으면 rc 0)이다. `#1366` — 마스터가 케이스를 돌리는
  프로젝트(AXCluster)는 명령도 실행 가능해야 한다: 대입 없는 변수(`${PY}` 등)·찾을 수 없는 프로그램은 기록이 거절한다 —
  파이썬은 `/home/sim/ax-cluster/.venv/bin/python` 절대 경로로 쓴다.
- 🔴 `#1509` — 다른 PC 를 쓰는 시험 스크립트는 `master/live_test.py` 의 `main` 으로 돌린다(쓰는 법은 그 파일 머리말). 쓰지 않으면
  마감이 거절한다. 커밋 전에 `--check` 로 이름과 연결만 본다. 실패하면 남은 로그를 읽고, 판정만 틀렸으면 고쳐 `--judge` 로 본다.
  두 번 이어 실패하면 실패를 보이고 다시 돌릴지 묻는다. 답을 받으면 일감 worktree 에서
  `.venv/bin/python -m master.live_test again <스크립트> --prompt-id <입력 ID>` 로 한 번 연다
- 마감(`ax-projects:issue_finish_tool`)은 ① 「미확인」 항목이 남으면 목록을 보이고 멈춘다(`step: checklist`) —
  사용자에게 항목별로 묻고(근거 보강 · 이번 범위 제외 · 작업 계속) 답을 기록한 뒤 다시 부른다 ② 🔴 스펙 케이스 명령을
  일감 worktree 에서 **직접 돌리고** 하나라도 기대와 다르면 `step: cases` 로 거절한다(케이스별 rc·끝 줄). 근거 문장으로는
  통과하지 않는다. `#1363`·`#1466` — `finish_check` 나 미리보기가 전부 통과하면 결과를 적어 두고, 그 뒤 끝 커밋·작업 트리·스펙 해시·
  케이스 목록이 그대로면 다시 돌리지 않는다(로그 「미리보기 결과 재사용」) — 하나라도 바뀌면 확정에서 다시 돈다.
  케이스 형식이 아닌 옛 완료 조건은 `ax-projects:interview_ask_tool`(stage=decision,
  `approves: ["spec-rewrite"]`, `content` = 새 완료 조건 원문, Y/N)로 승인받은 뒤
  `ax-projects:spec_cases_tool(issue_id, done, prompt_id)` 로 완료 조건 절만 다시 쓴다(원문 정확 대조 · 승인 1회용, `#1337`)
- 🔴 마무리(`master.issue_wrapup`)는 재기동 뒤 운영 서비스를 부르는 E2E 와 「재기동 뒤: 다시」를 적은
  케이스만 운영 코드로 한 번 더 돌린다(`#1466`). 실패하면 잠금·일감 상태를 바꾸지
  않고 장부에 적은 뒤 rc 1 로 멈추고, Stop 훅이 그 사실을 보인다. 그 자리에서 「지금 점유 중인 #M 을 보류하고 #N 으로
  돌아갈까요? Y/N」(점유 없으면 「#N 을 다시 열까요?」)을 `ax-projects:interview_ask_tool`(stage=decision,
  `approves: ["post-e2e"]`, Y/N — 실패 기록 뒤에 등록, `#1337`)로 묻고 답을 기록한 뒤 운영 저장소에서 `.venv/bin/python -m master.post_e2e <N> yes|no --prompt-id <입력 ID>` —
  Y 면 #M 보류 → #N 「진행」, N 이면 사유 노트만. 그 뒤 Y 는 `ax-projects:plan_propose_tool` → 동의 → `ax-projects:plan_set_tool` → `ax-projects:issue_start_tool`

[주의] 완료는 되돌리지 못한다. 잘못 마킹했으면 사용자에게 알리고 본문을 함께 고친다.
[주의] 같은 일감을 두 세션이 동시에 마킹하지 않는다 — 나중 쓰기가 앞의 수정을 덮는다.

## 4-1. 경량 플랜 실행 (`#1198`)

플랜 표지에 `lightweight=<질문 ID>` 가 있는 일감(스펙과 함께 승인한 T1 구현 · T2 검증 · T3 마감)의 T1·T2 는 내가
직접 고치거나 돌리지 않는다 — 승인 범위를 허용 목록으로 건 헤드리스 서브 에이전트가 실행한다. 한 단계마다:

1. `ax-projects:plan_transition_tool` 로 T<n> 을 `작업중` 으로 옮긴다
2. 운영 저장소(`/home/sim/ax-cluster`)에서 `.venv/bin/python -m master.lightweight_run run <N> T<n>`
   (보완 지시가 있으면 파일에 써서 `--instruction-file <파일>`) — 일감 worktree 에서 실행하고 JSON 을 낸다
3. `status`·`reasons`·`changed`·`summary`(T2 는 `checks`)를 사용자에게 그대로 보인다
4. 보완·재실행·다음을 `ax-projects:interview_ask_tool`(stage=`decision`)로 묻고, 답을 `ax-projects:interview_answer_tool` 로 기록한다
5. 답 원문을 파일에 써서 `.venv/bin/python -m master.lightweight_run review <N> <run_id> <보완|재실행|다음>
   --answer-file <파일> --prompt-id <입력 훅의 prompt_id>` — Redmine 에 노트 한 건이 남는다
6. `다음` 이면 `ax-projects:plan_transition_tool` 로 T<n> `완료`(근거에 run id). 보완·재실행이면 2로 돌아간다

`완료` 전이는 그 태스크의 **최신 실행**이 통과이고 `다음` 이 기록됐을 때만 열린다(`plan_tools` 관문). 이전 실행을
검토하지 않으면 다음 실행도 거절된다. 🔴 `범위 밖 중단`(권한 거부 · 승인 밖 파일 변경 · 커밋 · 「범위 밖:」 줄)이면
멈추고 보고한다 — 범위를 넓히지 않는다. 범위를 바꾸려면 스펙 인터뷰에서 다시 승인받는다. 실행 목록은
`.venv/bin/python -m master.lightweight_run status <N>`.

마감(T3) — T2 가 `다음`·`완료` 가 된 뒤(T1 변경의 커밋은 일감 흐름 §1.9 그대로):

1. T3 을 `작업중` 으로 옮기고 `ax-projects:issue_finish_tool(N)`(confirm=False) — 결과의 `lightweight` 구획이 승인
   범위와 T1·T2 의 최신 실행(run id·상태·변경·검사·결정)을 보인다. T1·T2 미완료이거나 최신 실행이 통과·`다음` 이
   아니면 `step: lightweight` 로 거절된다(쓰기 0)
2. 그 근거를 보이고 마감 승인을 사용자에게 묻는다
3. 승인 뒤 T3 `완료`(근거 = 사용자 승인 + 미리보기) → `ax-projects:issue_finish_tool(N, confirm=True)` — push 뒤
   `[ax:lightweight-close] 경량 마감 근거` 노트 한 건이 남는다(실패는 `problems`)
4. 이어서 평소의 마감 뒤 절차(`master.issue_wrapup` — 인수인계·배달 관문은 그대로)

경량 일감은 별도 리포트를 쓰지 않는다 — 경량 마감 노트가 근거다. 버그 분류 일감의 「고치기 전 실패(재현)」 근거는
착수 인터뷰 재현 노트다 — T2 는 고친 뒤에만 돌므로, 마감 미리보기 `lightweight.reproduce` 와 마감 노트의 「재현(인터뷰)」 줄이
그 노트를 잇는다(없으면 「재현 노트 없음」 표시만, 마감은 막지 않는다 · `#1201`).

## 5. 이 스킬이 바꾸지 않는 것

⑦ 전진·finalize 게이트와 일감의 Redmine 상태(「완료」로 닫기)는 그대로다. 커밋·푸시·배달·서비스 재기동은
공용 규칙 §1.9(일감 「진행해」)의 흐름 밖에서는 기존 승인 규칙 그대로다. 태스크가 전부 완료돼도 일감을 닫는 것은
`ax-projects:issue_finish_tool` 로만 한다.
