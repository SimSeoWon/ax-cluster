# 245 — #1075 웨이파인더 노드 마감 뒤 「다음 행동」

작업일 2026-12-01 KST. 사용자는 「1075번 수정하자」로 착수했다. 착수 전 인터뷰에서 분류는 버그(「1번이야」),
고친 뒤 동작은 코드가 지도 상태로 다음 행동을 판정해 마감 응답과 status 둘 다에 싣는 것(「응 1번으로 진행해줘」),
`.33` `ax-issue` 연결 포함(파급 측정 「응 1번으로 진행해줘.」)으로 정했다. 플랜은 「1번으로 진행해」로 등록했다.

## 원인

- ① 노드 마감 응답(`wayfinder._sync` → `issue_finish` 의 `map`)이 `frontier` 목록만 돌려줬다. #1074 마감 때는 빈
  `frontier: []` 뿐이라 남은 안개·목적지·다음 행동이 보이지 않았다.
- ② 노드 일감은 `ax-plan` 흐름으로 마감하는데 그 마감 절차에 `ax-wayfinder` §3.5(Frontier 가 비면 다음 노드 제안)
  연결이 없었다.

## 재현(고치기 전)

대역 Redmine, 운영 쓰기 0 — 첫 노드 프리필 하나 · 안개 「어떤 기능을 시각화할지」 · 선점·마감.

    마감 응답 키: ['changed', 'frontier', 'ok']
    frontier: [] | next: null
    status 키: ['frontier', 'states'] | next: null

## 변경

- T1 `23dbe68` — `wayfinder.next_action(block)`(순수 계산): 재검증 → Frontier → 작업중만 남음 → 대기·차단 → 열린 노드 0
  순으로 `{kind, say, nodes, fog, options}`. 열린 노드 0(`decide`)은 목적지 도달을 코드가 판정할 수 없으므로 남은 안개와
  함께 「다음 노드 제안(`wayfinder_propose_tool`) 또는 Root 마감 미리보기(`wayfinder_close_tool`)」를 사람에게 묻게 한다.
  막힘(`blocked`)은 노드마다 `waiting_for`(완료 아닌 선행)를 싣는다. `_sync` 응답과 `frontier()`(status) 응답에 `next`
  키를 더했고 기존 키는 그대로다. 마감 때 「다음 행동(kind) — say」 로그 한 줄.
- T2 `a0f6400` — `ax-plan` 마감 절차 · `ax-wayfinder` §3.1·§3.5 · `.33` `ax-issue` §5 4 에 「`map.next` 의 `say` 를 완료
  보고에 싣고 그 행동을 묻는다(노드 등록은 동의 뒤)」 · MCP status·sync 도구 설명. `.33` 경로는 `issue_infra` 가 `map`
  을 그대로 돌려주고 `client_mcp` 가 8101 응답을 전달하는 것을 코드로 확인했다(실물 `.33` 마감은 미측정).

## 검사

- 재현 재실행: 마감 응답·status 둘 다 `next.kind=decide` · `fog=["어떤 기능을 시각화할지"]`.
- `test_wayfinder` 352/352(`test_next_action_1075` — 다섯 갈래 · #1074 마감 경로 · 기존 키 · 쓰기 0) · `test_issue_flow` 200 ·
  `test_issue_infra` 129 · `test_mcp_servers` 89/0 · `test_skill_conventions` 54 · `test_client_spec` 227 · `test_client_bundle` 673 ·
  `test_plan_tools` 107.
- 공식 통합 `Ran 232 tests` OK · 변경 파일 `py_compile` 통과 · `wayfinder.py` pyflakes 경고 0.

## 남은 것

- C4(재기동 뒤 운영 `wayfinder_status_tool` 에 `next`)는 마감·`ax-projects` 재기동 뒤에만 잴 수 있다.
- 최종 결과는 Redmine #1075 마감 노트.
