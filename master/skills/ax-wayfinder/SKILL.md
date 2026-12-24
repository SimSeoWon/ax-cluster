---
name: ax-wayfinder
description: AX 마스터에서 탐색이 필요한 큰 일감을 웨이파인더 맵으로 굴린다 — Root 일감 본문에 목적지·노드·안개를 적은 지도를 만들고, 집을 수 있는 노드(Frontier)를 골라 보통의 일감 흐름으로 처리하며, 새 노드는 제안과 사용자 동의 뒤에만 등록하고, Root 마감은 사람이 정한다. 신규 기능 인터뷰가 웨이파인더 진행을 물어 수락됐을 때나 "웨이파인더로 하자", "맵 만들어", "다음 노드 뭐야", "노드 추가", "/ax-wayfinder" 같은 발화에 발동. Claude·Codex 공용.
---

# ax-wayfinder — Root 일감의 지도로 탐색형 작업을 굴린다

## 목차

- 개요
- 사용 예
- 1. 도구
- 2. 맵 만들기
- 3. 진행 — Frontier 와 노드 처리
- 4. 새 노드 — 제안 → 동의 → 등록
- 5. 영향 판정과 재검증
- 6. Root 마감
- 7. 어긋남·거절
- 8. 안개·범위 밖·목적지 편집
- 9. 회고 — 여지 정비 (선택)
- 10. 골 오류 — 정지 · 골 재지정 · 재시작

## 개요

정본: `~/ax-cluster/master/skills/ax-wayfinder/SKILL.md` · 일감 `#982` · 본체 `master/wayfinder.py`

- **Root = 지도**다. Root 일감은 목적지·노드 표·안개·비범위를 본문의 지도 영역에 담을 뿐 스스로 작업하지 않는다.
  🔴 `#1079` — 코드가 강제한다: `ax-projects:search_context_tool` 은 `issue_id` 가 Root 면(열림·닫힘 무관, 판정 불가도)
  검색하지 않고 거절한다. Root 에서 처리할 일이 드러나면 4절로 노드를 추가하고 선점해 그 노드 번호로 진행한다.
- **맵은 자란다**(`#1028`). 처음에 확정하는 것은 **목적지 하나**이고, 맵은 목적지 + 지금 집을 수 있는 첫 노드로
  시작한다. 다음 노드는 앞 노드가 끝나 무엇을 모르는지 드러난 뒤 4절(제안 → 동의 → 등록)로 붙는다 — 처음부터
  노드 사슬을 다 깔면 설계서를 먼저 다 만드는 분산 작업(work)과 같아진다.
- 🔴 **양 방향으로 안개를 걷는다**(`#1091`, 사용자 2026-12-02). 골과 지금 상태 **양 끝**에서 출발해 미지의 중간
  경유지를 찾아간다. **골 쪽** 노드는 부모 칸에 예약어 「목적지」를 쓰고(골에서 거꾸로 자란다), **바닥 쪽** 노드는
  Root 아래다. 아직 모르는 중간은 안개 키 `F<n>` 로 선행에 걸어 둔다 — 걷히기 전엔 차단이고, 그 안개를 졸업시키는
  노드가 등록되면 선행이 그 노드로 바뀐다(두 쪽이 만난다). 양 끝도 **한 칸씩** 자란다(사슬 금지는 그대로).
- **노드는 지도에 먼저, 일감은 선점 때** 만든다(`#1036`). 착수 전 노드는 예정 키 P1·P2…로 지도에만 있다.
  선점하면 Root 하위 일감이 되고, 보통의 `ax-plan` 흐름(인터뷰·플랜·`ax-projects:issue_start_tool`·
  `ax-projects:issue_finish_tool`)으로 처리한다. 기존 번호만 있는 지도도 그대로 읽는다.
- 노드 타입은 넷 — **프리필**(미리 알아내야 하는 것) · **작업**(구현) · **검증**(확인) · **회고**(열린 작업이 끝난 뒤
  여지 정비 점검, 선택 — 9절, `#1189`).
- 노드 상태 — 완료 · Frontier(지금 집을 수 있음) · 작업중 · 차단 · 대기 · 재검증.
- 지도 영역이 기록이고 Redmine 의 부모·관계는 그 보이는 사본이다. 둘이 어긋나면 도구가 거절한다.
- Redmine 에서 노드는 **모두 Root 의 직속 하위 일감**이다. 파생 트리(누가 누구에서 나왔나)는 지도 표의 「부모」 칸과
  다이어그램에만 있다 — Redmine 은 열린 하위 일감이 있는 부모를 닫지 못하고 조상-후손 관계도 거절한다(#982 T7 실측).
  선행은 지도에 먼저 적고, 선점 때 이미 일감이 있는 선행과 형제 사이 `blocks` 를 건다.
- 사람 게이트는 셋 — **맵 등록 · 새 노드 등록 · Root 마감**. 셋 다 사용자 동의 원문(`user_answer`) 없이는 쓰지 않는다.
- 지금 범위 밖: `.33` 요청자 표면(`ax-client`)과 원격 브랜치 연동. 이 스킬은 마스터 세션 전용이다.

## 사용 예

이런 발화로 이 스킬이 쓰인다(description 의 발동 예):

    「웨이파인더로 하자」 — 인터뷰의 웨이파인더 질문에 수락한 경우 포함
    「맵 만들어」
    「다음 노드 뭐야」
    「노드 추가」
    「/ax-wayfinder」

## 1. 도구

모두 `ax-projects` MCP 다. 응답은 JSON 이고, 규칙 거절은 `ok: false` + `refused: true` + `why`, 입력 형식 오류·
읽기 실패는 `ok: false` + `error` 다.

    ax-projects:wayfinder_create_tool(root_id, destination, nodes, fog, out_of_scope, confirm, user_answer)   맵 미리보기·등록
    ax-projects:wayfinder_status_tool(root_id)                         Frontier·상태 개수 + 지도/Redmine 대조 (읽기)
    ax-projects:wayfinder_dispatch_tool(root_id, node_ids, confirm, user_answer)   분산 사이클 드라이런·발주
    ax-projects:wayfinder_review_tool(node_id, verdict, why, confirm, user_answer)   요청자 검수 — Root 머지·지적
    ax-projects:wayfinder_cycle_tool(root_id, decision, confirm, user_answer, why)   사이클 판정 — 현황·다음·마감
    ax-projects:wayfinder_sync_tool(root_id)                           다시 계산 — 바뀌었을 때만 Root 본문 쓰기
    ax-projects:wayfinder_propose_tool(root_id, title, type, parent, deps, summary, graduates)   새 노드 제안 (쓰기 0)
    ax-projects:wayfinder_register_tool(root_id, proposal, user_answer)   제안 등록 (사람 게이트)
    ax-projects:wayfinder_claim_tool(root_id, node_id, owner, prepare_only)   Frontier 선점 또는 분산 인터뷰용 티켓 준비
    ax-projects:wayfinder_impact_tool(root_id, decision, why, targets)   영향 판정 대기 판정 (#1096)
    ax-projects:wayfinder_compare_tool(root_id, node_id, rows, user_answer)   이전 작업 대조 보기·기록 (#1350)
    ax-projects:wayfinder_rework_tool(root_id, node_id, reason, owner, user_answer)   이전 노드 재작업 (#1350, 사람 게이트)
    ax-projects:wayfinder_verified_tool(root_id, node_id, evidence)    재검증 노드 완료 (근거 필수)
    ax-projects:wayfinder_verdict_tool(node_id, rows)                   바닥 쪽 프리필 본문 판정표 쓰기 (#1174)
    ax-projects:wayfinder_close_tool(root_id, confirm, user_answer)    Root 마감 미리보기·마감 (사람 게이트)
    ax-projects:wayfinder_edit_propose_tool(root_id, op, target, text, reason)   맵 편집 제안 (쓰기 0)
    ax-projects:wayfinder_edit_apply_tool(root_id, proposal, user_answer)      맵 편집 적용 (사람 게이트)

## 2. 맵 만들기

1. **목적지를 인터뷰로 확정한다** — 끝났을 때 무엇이 되어 있나를 사용자 언어로 정한다. 인터뷰가 확정하는 것은
   **목적지 하나**다. 사용자가 말한 중간 경유지·방법 설명은 참조 자료다 — 맵에 노드로 옮기지 않는다(일감 본문·노트에
   남아 있다). 한 턴에 질문 하나, 가설과 추정 답을 먼저 보인다. 목적지는 「끝났을 때 무엇이 관측되는가」로 쓴다 —
   반증 가능한 문장이어야 골 쪽 리서치가 날카로워진다.
2. **첫 노드를 정한다 — 양 끝 하나씩**(`#1091`). 지금 바로 집을 수 있는 노드만 둔다.
   - **골 쪽** — 골을 철저히 리서치·분석하는 프리필(부모 「목적지」). 골이 더 명확하므로 여기서 기준이 나온다.
   - **바닥 쪽** — 그 골을 기준으로 지금 프로젝트 상태를 RAG·온톨로지로 판정하는 프리필(부모 Root). 기존 코드가
     잘못 작성됐을 수 있으므로 「무엇이 있나」 목록이 아니라 **판정표**(대상 · 맞음/틀림/모름 · 근거 `rag:<request_id>`
     또는 `온톨로지:<항목>`)를 일감 본문에 남긴다 — 없으면 마감이 거절된다(`#1091` ⓐ, 형식은 `master/verdict_block.py`).
     쓰기는 `ax-projects:wayfinder_verdict_tool(node_id, rows)`(`#1174`) — 행은 `{"target", "verdict", "evidence"}`,
     영역을 통째로 바꾸고 영역 밖 본문은 그대로 둔다. 형식 오류·골 쪽·작업 노드·완료 노드는 쓰기 0 으로 거절된다.
     **바닥 쪽 프리필은 전부 이 판정 노드다** — 상태 판정이 아닌 조사(무엇을 만들까 등)는 골 쪽에 둔다.
   어느 쪽을 먼저 집을지는 순서가 정해져 있지 않다 — 3절의 `next.recommend` 가 우선순위로 추천한다.
   **선행이 걸린 노드는 만들지 않는다** — 도구가 거절한다.
   🔴 `#1079` — 작업 노드를 첫 노드로 두려면 **기존 자료가 그 노드의 질문에 이미 답하는지** 먼저 가린다. 자료가 다른
   질문에 답하면(예: 「어떻게 구현하나」 설계서 ≠ 「무엇을 만들까」 후보 조사) 답이 없는 것이다 — 그 질문을 프리필로
   둔다. 답한다면 노드에 `basis`(`{"material": 자료, "question": 그 자료가 답하는 질문}`)를 적는다. 부모 사슬에
   프리필이 없는 작업 노드는 `basis` 없이 거절되고(`missing_basis`), 근거는 등록 때 Root 노트에 남는다.
   사용자가 이미 경계로 밝힌 것은 `out_of_scope`, 「모른다」고 분명히 한 것은 `fog` 에 적을 수 있다(선택).
3. **미리보기 → 보이고 동의받는다** — `ax-projects:wayfinder_create_tool(..., confirm=False)`. `nodes` 항목은
   `{"key", "title", "type", "parent": "Root"|"목적지", "deps": [], "summary", "basis"}` 이다. 안개는 쓰기 때
   `F1`·`F2`… 키를 받는다. 쓰기는 0건이고 노드는 예정 키
   P1·P2…로 보인다. 목적지·첫 노드·안개·비범위를 사용자에게 보인다. 고치면 다시 미리보기.
4. **등록** — 명시 동의를 받은 뒤 같은 입력으로 `confirm=True`, `user_answer` 에 사용자 동의 원문을 싣는다.
   Root 지도만 쓴다(일감 0). `created` 는 입력 key → 예정 키다. 일감은 3절의 선점 때 만든다.
   도중 실패는 되돌리지 않는다 — 응답의 `created`·`step`·`why` 를 그대로 보고한다(7).

## 3. 진행 — Frontier 와 노드 처리

1. `ax-projects:wayfinder_status_tool(root_id)` 로 Frontier 와 대조 결과를 본다. `check.ok` 가 false 면 7로 간다.
   Frontier 가 여럿이면 `next.recommend`(`#1091`)가 추천 노드와 이유를 준다 — 골 리서치가 안 끝났으면 골 쪽 먼저,
   그다음 바닥 상태 판정. 추천과 이유를 사용자에게 보이고 고르게 한다.
   응답의 `next`(`#1075`)가 지금 지도의 다음 행동이다 — `kind` judge·reverify·frontier·working·blocked·decide 와
   `say`(사람에게 보일 한 줄)·`options`(쓸 도구). 그 `say` 를 사용자에게 보이고 거기서 시작한다.
2. 사용자에게 단독 처리와 분산 발주 중 어떤 방식으로 진행할지 묻는다. 이 작업의 방식을 이미 정했으면 그 답을 따른다.
3. 단독 처리에서는 Frontier가 여럿이면 어느 노드를 집을지 묻는다. 한 건씩 선점, 인터뷰, 플랜, 구현, 검증을 진행한다.
   `ax-projects:wayfinder_claim_tool(root_id, node_id, owner)` 로 선점한다. `node_id` 는 번호 또는 예정 키 P<n>이다.
   예정 노드면 일감·선행 blocks를 만들고, 지도 키와 그 키를 가리키는 부모·선행을 번호로 바꾼다.
   응답 `id` 는 일감 번호, `key` 는 옛 예정 키다. Redmine 담당자는 그대로다. 별도 동의 게이트는 없다.
4. **선점 응답의 `id`** 로 노드 일감을 보통의 `ax-plan` 흐름으로 처리한다 — `ax-projects:plan_start_tool` 부터.
5. 노드 일감을 `ax-projects:issue_finish_tool` 로 마감하면 맵이 자동으로 갱신된다(노드 표지 → Root sync).
   손으로 지도를 고치지 않는다.
   그다음 Frontier 가 비었고 목적지에 아직 닿지 않았으면, 끝난 노드의 결과로 드러난 다음 노드를 4절로 제안한다 —
   맵은 이렇게 자란다(`#1028`). 무엇을 붙일지는 사용자와 정한다.
   🔴 `#1075` — 마감 응답의 `map.next` 가 이 판정을 코드로 준다. 완료 보고에 그 `say` 를 반드시 싣는다:
   바닥 쪽 프리필(판정표)을 마감하면 `next.candidates`(`#1091` ⓑ)에 **틀림 → 「현재 문제점 수정」 노드 후보**(중간
   경유지) · **모름 → 안개 후보**가 실린다 — 등록은 4절·8절의 제안·동의 뒤에만 한다.
   `decide`(열린 노드 0)면 남은 안개와 함께 「다음 노드 제안(4절) 또는 Root 마감 미리보기(6절)」를 묻고,
   `next.retro`(`#1189`)가 있으면 세 번째 선택지로 「회고 노드 열기(9절)」를 함께 보인다 — 강제가 아니다.
   `frontier` 면 착수할 노드를, `blocked` 면 막힌 노드와 남은 선행을, `judge`·`reverify` 면 5절을 안내한다.
   🔴 `#1079` — 사용자가 Root 에서 조사·구현을 요청해도 Root 번호로 실행하지 않는다. 그 일을 노드로 제안(4절) →
   동의 → 등록 → 선점한 뒤 **그 노드 일감**에서 `ax-plan` 으로 한다. 검색도 노드 번호로 건다.
6. 분산 발주는 사이클마다 반복한다(`#1068`, 사용자 정본 2026-11-29). git 은 이렇게 간다 —
   Root 원격 브랜치 `wayfinder/<R>/root` → 이번 사이클 자식 `wayfinder/<R>/r<k>/n<N>`(서버가 지금 Root tip 에서 만든다)
   → 워커는 그 자식에 커밋·push·제출 → 요청자 검수·Root 머지 → 모두 끝나면 사이클 판정(다음 사이클 · 마감=main 반영).
   - 이번 사이클의 작업 가능한 노드를 보여 주고 사용자와 준비 대상을 정한다.
     `ax-projects:wayfinder_claim_tool(root_id, node_id, prepare_only=True)` 로 한 건씩 티켓을 준비한다.
     번호가 있는 Frontier는 그 티켓을 재사용한다. 준비한 노드는 담당 없이 Frontier에 남는다.
   - 각 티켓에서 `ax-projects:plan_start_tool`로 착수 전 인터뷰를 열고 사용자와 명세·태스크·개발 완료 체크리스트를 확정한다.
   - `ax-projects:wayfinder_dispatch_preview_tool(root_id, node_ids)` 로 드라이런한다.
     준비된 티켓, 대기 사유, 잠금 장부와 레지스트리 기준 예상 워커를 보여 준다.
     드라이런이 끝나면 사용자의 실제 발주 요청을 기다린다. 요청 뒤 같은 대상을
     `ax-projects:wayfinder_dispatch_tool(root_id, node_ids, confirm=True, user_answer=요청 원문)` 로 발주한다.
     발주가 Root(없으면 main 에서)와 노드마다 이번 사이클 자식 브랜치를 만든다.
   - 티켓 체크리스트에 공식 통합 같은 **검수 검사를 워커 몫으로 적지 않는다** — 검수 검사는 요청자가 한다.
   - 이번 묶음의 결과를 티켓에서 모아 검수한다(`#1050`·`#1068`). 워커는 착수·결과 제출을 티켓 권한으로 기록하고,
     작성 계열은 발주 지휘자 모드, 커밋 범위는 서버가 저장소에서 구한 값이다.
     `ax-projects:wayfinder_review_tool(node_id, verdict="pass")` 미리보기가 자식을 Root 위에 시험 머지하고 공식 통합을
     돌려 `merge` 로 보인다(push 0). 그 결과를 보이고 사용자 판정을 받는다.
     통과면 `confirm=True` + `why` + `user_answer` 로 부른다 — 검사 통과일 때만 Root 에 push → 티켓 「완료」·맵 갱신·
     배정 해제. 문제가 있으면 `verdict="rework"` 로 지적 노트를 남긴다 — 재배정은 이번 사이클에 하지 않는다.
     실패하면 `step` 을 보고하고 묻는다 — 같은 호출을 다시 부르면 끝난 단계는 건너뛴다.
   - 이번 사이클 배정이 모두 끝나면 `ax-projects:wayfinder_cycle_tool(root_id)` 로 현황을 보이고 사람에게 묻는다:
     **다음 사이클**(`decision="next"`) — 재작업 대기 노드는 다음 발주에서 전진한 Root 의 새 자식으로 재배정된다,
     **마감**(`decision="close"`) — 미리보기가 Root 를 main 위에 시험 머지·공식 통합하고, 승인 뒤 confirm 이면 push.
     선행이 끝나거나 안개가 걷힌 노드는 다음 사이클에서 준비한다.
7. 지도가 실제와 다르게 보이면 `ax-projects:wayfinder_sync_tool(root_id)` 로 다시 계산한다. 바뀐 것이 없으면 쓰지 않는다.

## 4. 새 노드 — 제안 → 동의 → 등록

작업 중 지도에 없던 일이 드러나면 바로 일감을 만들지 않는다.

1. `ax-projects:wayfinder_propose_tool(root_id, title, type, parent, deps, summary, basis)` — 쓰기 0건.
   **작업** 노드인데 부모 사슬·선행에 프리필이 없으면 `basis` 가 필수다(`#1079`, 2절 판정과 같다). 기존 자료가 그
   질문에 답하지 않으면 근거를 지어내지 말고 그 질문을 프리필 노드로 먼저 제안한다.
   🔴 `#1091` ⓒ — `basis.material` 이 바닥 판정표의 대상이면 그 판정이 **맞음**일 때만 통과한다(틀림·모름이면 거절 —
   잘못 짜였을 수 있는 코드를 근거로 삼지 않는다).
   **골 쪽에서 거꾸로 자라기**: `parent` 를 골 쪽 노드(또는 「목적지」)로, 아직 모르는 선행은 `deps` 에 안개 키
   `F<n>` 로 건다 — 그 노드는 안개가 걷힐 때까지 차단이다. **바닥 쪽에서 만나기**: 그 안개를 걷는 노드를
   `graduates="F<n>"` 로 제안·등록하면 `F<n>` 를 기다리던 노드의 선행이 새 노드로 바뀐다.
   `parent` 는 "Root" 또는 노드 번호·예정 키 P<n>이다. `deps` 도 번호·예정 키를 받는다.
   🔴 `#1236` — 부모는 "Root"(골 쪽은 「목적지」)로 제안한다. 다른 노드 아래는 사용자가 그 번호를 골랐을 때만이다 —
   등록 도구가 그 턴의 입력 원문에 부모 표기(`#N`·`N`·`P<n>`)가 있는지 대조하고 없으면 거절한다(응답 `parent_check`).
   이 노드가 안개 한 줄을 구체화한 것이면 `graduates` 에 그 줄(글 또는
   1부터 센 번호)을 준다 — 등록 때 노드와 함께 안개에서 걷힌다(졸업).
2. 응답의 `duplicates`(붙는 자리에서 Root 까지 **모든 단계의 형제**와 비교한 중복 후보 점수, 판정 아님)를 보인다.
   🔴 `#1096` — 노드 추가는 완료 노드를 재검증으로 바꾸지 않는다. 다시 볼지는 노드 마감·목적지 변경 뒤 5절에서 정한다.
3. 사용자에게 묻는다 — 새 노드로 등록 · 기존 형제 노드에 합치기 · 하지 않기.
4. 등록에 동의하면 `ax-projects:wayfinder_register_tool(root_id, proposal, user_answer, prompt_id)` — `proposal` 은
   1의 응답 그대로, `user_answer` 는 동의 원문, `prompt_id` 는 그 동의를 받은 턴의 입력 훅 ID(노드 부모일 때 필수)다. 합치기로 하면 등록하지 않고 그 형제 노드의 범위 안에서 처리한다.
   응답 `id` 는 새 예정 키다. 일감·blocks는 만들지 않으며 선점할 때 번호가 생긴다.

## 5. 영향 판정과 재검증

🔴 `#1096` (사용자 2026-12-14 — 코드 강제). 재검증은 **노드 추가 때 자동으로 걸리지 않는다**. 계기는 둘이다:

    노드 마감      그 노드의 선행 · 부모 사슬(Root·목적지 전까지) · basis 대상 프리필 중 완료 노드
    목적지 변경    골 쪽 완료 노드 · 판정표가 있는 완료 바닥 프리필 · 판정 맞음을 basis 로 삼은 완료 작업 노드

이 후보가 지도의 「영향 판정 대기」 절에 오르고 `next.kind` 가 `judge` 가 된다. **판정 전에는 선점·분산 발주가
거절된다.** 대기 줄(`next.pending`)을 보이고 방금 끝난 결과·바뀐 골이 그 결론을 흔드는지 사용자와 정한 뒤
`ax-projects:wayfinder_impact_tool(root_id, decision, why, targets)` 로 기록한다 — 「영향 없음」(`why` = 근거) 또는
「흔들림」(`targets` = 다시 볼 대기 노드 · `why` = 사유). 대기 줄 전부가 한 번에 닫히고, 흔들림 대상만 `재검증`이 된다.
basis 는 선점 때 노드 일감 본문 근거 줄로 남는다(목적지 변경의 basis 의존 추적).

`재검증` 상태가 된 노드는 그 노드의 검사·확인을 다시 돌린다. 결과가 맞으면
`ax-projects:wayfinder_verified_tool(root_id, node_id, evidence)` 로 완료로 되돌린다 — `evidence` 는 다시 돌린
검사 이름과 결과(커밋 해시·통과 줄)다. 결과가 틀리면 완료로 되돌리지 않고 사용자에게 보고한다.

## 6. Root 마감

1. `ax-projects:wayfinder_close_tool(root_id)` — 미리보기. `blockers`(완료 아닌 노드·남은 안개)를 보인다.
2. 막는 것이 있으면 마감하지 않는다 — 그 목록이 다음 할 일 후보다.
3. 막는 것이 0건이고 사용자가 명시적으로 마감에 동의했을 때만 `confirm=True` + `user_answer`(동의 원문)로 부른다.
   짧은 수긍(「응」)은 앞에 마감을 물었을 때만 동의로 읽는다.

## 7. 어긋남·거절

- **어긋남** — `ax-projects:wayfinder_status_tool` 의 `check.differences` 나 쓰기 도구의 거절 `why` 에 지도와 Redmine
  (부모·`blocks` 관계·노드 표지)의 차이가 나오면 **손으로 고치지 않는다.** 차이 목록을 그대로 보이고 어떻게
  할지 사용자에게 묻는다.
- **거절**(`refused: true`) — 사유를 그대로 보고하고 사용자에게 묻는다. 우회 호출·임시 스크립트로 대신하지 않는다.
- **도중 실패**(`step`·`created`) — 이미 만들어진 번호와 멈춘 단계를 보고한다. 되돌리기·재시도는 사용자가 정한다.
- `error`(입력 형식·읽기 실패) — 입력을 고칠 수 있으면 고쳐 다시 미리보기부터, 읽기 실패면 보고하고 멈춘다.

- **제목 차이**(`check.title_gaps` · `next.kind` renew, `#1400`) — 노드 일감을 고쳤는데 지도가 옛 내용이다. 등록·선점·분산
  발주가 막힌다. `ax-wayfinder-renew` 스킬로 일감과 지도를 함께 갱신하고 완료 노드를 다시 확인한다.

## 8. 안개·범위 밖·목적지 편집

노드 없이 지도만 바꾸는 일이다. 순서는 늘 **제안(쓰기 0) → 보이고 묻기 → 동의 원문으로 적용**이다.
지도 영역을 손으로 고치지 않는다 — Root 마감은 안개가 남아 있으면 거절되므로, 안개는 이 경로로만 줄인다.

    「기획서 나왔으니 ○○ 안개 걷어줘」   새 노드면 4절 + graduates · 노드 없이 결정만이면 fog_resolve
    「○○는 기존 것으로 충분하다고 정했어」 fog_resolve(target, reason=결정 근거 — Root 노트에만 남는다)
    「○○는 이번엔 안 해」               fog_to_out(target, reason)
    「□□ 노드는 이번 범위 아니야」        node_out(target=노드 번호 또는 예정 키, reason)
    「△△도 아직 모르겠어」              fog_add(text) — 쓰기 때 키 F<n> 를 받는다
    목적지 문구 바꾸기                  destination(text) — 적용 때 골 의존 완료물이 영향 판정 대기에 오른다(5절)
    「이 노드 내가 원하던 게 아니야」      ax-wayfinder-renew 스킬 — 노드의 일감과 지도를 함께 고친다
    「골 자체가 잘못됐어」               halt(reason) → destination_reset(text) — 10절
    범위 밖 줄 고치기 · 다시 안개로       out_edit(target, text) · out_to_fog(target)

1. `ax-projects:wayfinder_edit_propose_tool(root_id, op, target, text, reason)` — `target` 은 줄 글 그대로 또는
   1부터 센 번호, 안개는 키 `F<n>` 나 키 뗀 글도 된다(`#1091`). 응답의 `before`·`after` 를 사용자에게 보인다.
   노드 없이 걷히는 안개(fog_resolve·fog_to_out)를 선행으로 걸던 노드가 있으면 `unlinks` 에 「선행 F<n> 해제」가
   실린다 — 그 노드는 더 기다리지 않는다. 함께 보인다.
2. **node_out** 은 응답의 `relations`(지울 관계)·`dependents`(선행에서 빠질 노드)도 보인다. 파생 자식이 있거나
   이미 완료된 노드면 거절(`refused`)된다 — 자식 목록을 보이고 무엇부터 할지 묻는다.
   예정 노드는 지도에서만 뺀다(관계 삭제·일감 닫기 없음).
3. 동의를 받으면 `ax-projects:wayfinder_edit_apply_tool(root_id, proposal, user_answer)` — `proposal` 은 1의 응답
   그대로. node_out 이 `step: 노드 닫기` · `map_written: true` 로 끝나면 지도는 이미 범위 밖이다 — 그 노드 일감만
   닫히지 않은 것이므로 보고하고 사용자에게 묻는다.

## 9. 회고 — 여지 정비 (선택)

`#1189` — 켄트 벡 *Tidy First?* 의 「기능과 여지」: 기능만 이어 붙이면 구조의 여지가 줄어든다. 열린 작업이 끝난
자리(`decide`)가 그 쉼표다. 근거: `reports/research/2026-12-08-1189-kent-beck-optionality-wayfinder-retro.md`.

- **추천은 코드가 한다.** `next.retro` 는 완료된 작업 노드가 1개 이상 · 남은 안개 0 · 완료된 회고 노드 0 일 때만
  실린다. 회고를 마친 뒤의 `decide` 에는 실리지 않는다(반복 추천 없음). 노드마다 회고를 끼워 넣지 않는다.
- **열기** — 사용자가 고르면 4절 그대로 `ax-projects:wayfinder_propose_tool(root_id, title, "회고", "Root")` → 동의 →
  등록. 회고 노드에는 작업 노드의 근거(`basis`) 요구가 없다.
- **점검 세 가지** — 그 노드 일감에서 Root 의 변경 범위(이번 사이클 커밋·수정 파일·리뷰 노트)를 대상으로 본다:
  ① 중복 — 새로 생긴 중복·유사 패턴 ② 가독성 — 책임이 커진 함수·모듈, 다음 변경 때 여러 파일을 함께 건드리게 된
  결합 지점 ③ 다른 방법 — 더 단순하거나 유연한 구조 대안 1~2개 비교. 결과는 노드 일감 노트에 남긴다.
- **결론은 사람이 고른다** — 점검 결과와 함께 넷 중 하나를 묻고, 기존 도구로 잇는다:

      Tidy After   지금 작게 정리 — 동작을 바꾸지 않는 정비 작업 노드 하나를 4절로 제안
      Tidy First   다음 기능 전 정리 — 후속 기능 노드가 있으면 정비 노드를 그 선행으로 제안
      Tidy Later   나중으로 — Redmine 후속 일감·아이디어로 근거만 남기고 6절 Root 마감
      Tidy Never   안 함 — 변경 가능성이 낮은 영역이면 바로 6절 Root 마감

- 회고 노드 자체는 코드를 고치지 않는다. 정비는 Tidy After/First 로 붙은 **작업 노드**가 보통의 흐름으로 한다.

## 10. 골 오류 — 정지 · 골 재지정 · 재시작

`#1350` (사용자 2026-12-20). 목적지 문구를 다듬는 것(8절 `destination`)과 다르다 — **골 자체가 틀렸다**고 사용자가
알아챘을 때의 흐름이다. 🔴 **새 노드를 만들지 않는다** — 기존 노드를 새 골로 다시 본다. 순서는 코드가 강제한다
(`next.kind` halted → restart, 단계 `next.stage` 1·2·3, 다음 노드 `next.compare`).

1. **정지** — `ax-projects:wayfinder_edit_propose_tool(root_id, "halt", reason=무엇이 틀렸나)` → 보이고 동의 →
   `ax-projects:wayfinder_edit_apply_tool`. 지도에 「정지」 절이 생기고 선점·분산 발주·노드 등록·Root 마감이 거절된다.
2. **골 재지정** — 2절 1처럼 새 목적지를 사용자와 정하고 `destination_reset(text=새 목적지)` 를 제안 → 동의 → 적용한다
   (정지 중에만). 이전 노드는 **지우지 않는다** — 전부 「재시작」 절에 오르고, 완료였던 노드는 지도 「재검증」 + 일감
   「진행」·0% 로 다시 열린다(나머지는 노트만). 명세·플랜·노트는 그대로 남는다. 일감 잠금이 걸린 이전 노드가 있으면
   거절된다 — 먼저 보류·마감한다. 재시작 중 「완료」로 남은 일감이 있으면(옛 흐름으로 재지정한 지도) 보정 op
   `restart_reopen` 을 제안 → 동의 → 적용해 연다(지도 불변).
3. **재시작** — ①골 쪽 프리필 → ②바닥 쪽 프리필 → ③나머지 순서로 이전 노드를 하나씩 본다. 재시작이 끝날 때까지
   새 노드 등록·선점·분산 발주는 거절된다. 노드마다:
   1. **이전 작업 대조 보기** — `ax-projects:wayfinder_compare_tool(root_id, node_id)` (rows 없이, 쓰기 0). 옛 스펙·플랜
      태스크와 근거·체크리스트·판정표·마감 커밋과 바뀐 파일이 새 골과 나란히 온다. 사용자에게 보인다.
   2. **판정** — 항목마다 맞음/다름/필요 없음과 근거를 사용자와 정해 같은 도구에 `rows`·`user_answer` 로 기록한다
      (노드 일감 본문 `ax:compare`). 판정을 대신 정하지 않는다.
   3. **갈래** — 전부 맞음 → `ax-projects:wayfinder_verified_tool(근거)` 확인 닫기(완료였던 노드는 지도 완료 + 일감
      「완료」·100, 완료 아니었던 노드는 상태 그대로 대상에서만 빠진다). 다름·필요 없음이 있으면 →
      `ax-projects:wayfinder_rework_tool(reason, owner, user_answer)` — 동의 뒤에만. 옛 스펙·플랜·판정표가 노드 일감
      「## 이전 골 기준 (골 재지정 날짜)」 절로 글자 그대로 옮겨지고(표지 `ax:prev-*`) 지도는 작업중이 된다. 그 노드
      일감에서 `ax-plan` 새 인터뷰부터 롤백·수정하고 `ax-projects:issue_finish_tool` 로 마감한다 — 대조에 「필요 없음」이
      있었으면 지도 「롤백됨」 절에 한 줄이 남는다.
   예정 노드(P<n>, 일감 없음)는 대조 없이 — 필요하면 `ax-projects:wayfinder_verified_tool(근거)`, 필요 없으면 8절 `node_out`.
   선행이 아직 완료가 아니면 확인 닫기가 거절된다(Redmine 이 열린 선행이 있는 일감을 닫지 않는다).
   대상이 다 끝나면 「재시작」 절이 걷히고 `next` 가 보통 흐름(3절)으로 돌아온다. 남은 안개도 새 골 기준으로 다시 본다.
4. 읽기만 할 때는 `python -m master.wayfinder status <Root>`(운영 저장소, `AX_PROJECTS_ROOT` 필요)가
   `ax-projects:wayfinder_status_tool` 과 같은 값(정지·재시작 포함)을 JSON 으로 낸다.
