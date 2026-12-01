# 244 — #1079 웨이파인더 가드레일: Root 번호 작업 거절 · 작업 노드 근거

작업일 2026-12-01 KST. 사용자는 「응 1079번 진행하자」로 착수했다. 착수 전 인터뷰에서 분류는 버그(「1번으로 진행해」),
고친 뒤 동작은 코드로 강제하는 가드레일(「응 코드로 강제해 가드레일인거지」)로 정했다. Root 를 열림·닫힘으로 나눠 물은
질문은 사용자 지적(「Root는 다른 존재잖아?」, 「Root는 작업하는 영역이 아니잖아」)으로 「상태 무관 거절」로 정리했고,
거절 사유는 「처리할 일이 있다면 노드를 추가해야지」에 따라 노드 추가 → 선점 → 그 번호로 진행을 안내하게 했다.
플랜 안의 두 결정(판정 불가도 거절 · 근거는 Root 노트)은 「응.」으로 동의받았다.

## 원인

- ① `ax-wayfinder` §2.2 는 첫 노드를 「대개 프리필」로 권할 뿐, 기존 자료가 **지금 질문**에 답하는지 가리는 기준이
  없었다. #962 의 설계 보고서(「어떻게 구현하나」)가 후보 조사(「무엇을 시각화할까」)를 대신한 것으로 읽혔다.
- ② 「Root = 지도, 스스로 작업하지 않는다」는 개요 문구 한 줄뿐이었다. `search_context_tool` 은 `issue_id` 가 Root 인지
  보지 않고 검색·로그를 이었다(`request_id=a6d4bd4a98d94fe1ac1ef8a32d392167`).

## 재현(고치기 전)

대역 Redmine·대역 검색으로 운영 쓰기 0. 스크립트는 세션 scratchpad 의 `repro_1079.py`.

    ① create_map 작업 첫 노드 · 근거 없음 → ok |  | writes []
    ② search_context_tool(issue_id=962 Root) → {"hits": ["(대역)"]} | 로그 연결 issue_id = 962

## 변경

- T1 `c421aed` — `wayfinder.root_guard`: 본문에 지도 영역이 있으면 거절(`root_check=root`), 깨진 지도(`broken_map`)·
  읽기 실패(`fetch_failed`)도 거절(fail-closed). `search_context_tool` 은 `issue_id` 가 있으면 검색 전에 이 판정을
  거쳐, 거절이면 검색·검색 로그 없이 거절 JSON 을 돌려준다. 인터뷰 재료의 `_search_links` 는 거치지 않는다(비범위).
- T2 `3def3df` — `create_map`·`propose_node`·`register_node`: 부모 사슬·선행에 프리필이 없는 **작업** 노드는
  `basis={material, question}` 필수(`refused`·`missing_basis`). 근거는 미리보기·제안·로그에 실리고 등록 때 Root 노트에
  「근거 <P>: 자료 — 답하는 질문: …」으로 남는다. 지도 표 형식은 그대로. MCP 두 도구에 인자·설명.
- T3 `c9e9f3c` — `ax-wayfinder` 개요·§2·§3·§4 문구.

## 검사

- 재현 재실행: ① `refused`(missing_basis `impl`) ② 실제 Redmine #962 를 읽어 `root_check=root` 거절.
- `test_wayfinder` 342/342(새 `test_root_guard_1079`·`test_work_node_basis_1079`, 프리필 없는 작업 노드 고정값 2곳에 근거 추가)
  · `test_rag_issue_link` 6/6 · `test_mcp_servers` 89/0 · `test_skill_conventions` 54/54.
- 공식 통합 `Ran 232 tests` OK. 변경 파일 `py_compile` 통과. pyflakes 경고 4건(`test_mcp_servers` 미사용 import 2 ·
  `test_wayfinder` 미사용 변수 2)은 시작 리비전 `001fc91` 에도 있던 것이다.
- 검사 중 실패 2회는 장부에 적고 고쳤다: `test_root_guard_1079` 의 「쓰기 0」이 준비 단계 쓰기까지 센 검사 결함 ·
  T2 가드가 기존 고정값을 거절(플랜에 적은 갱신 대상).

## 남은 것

- C4(재기동 뒤 운영 Root 번호 검색 거절)는 마감·`ax-projects` 재기동 뒤에만 잴 수 있다.
- 최종 결과는 Redmine #1079 마감 노트.
