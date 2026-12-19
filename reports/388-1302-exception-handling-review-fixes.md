# 388 — #1302 리뷰 대응: 플랜·MCP 검색·큐·웹·사용량 예외 처리

일감 `#1302` (2026-12-19). 리뷰 15항목 중 13항목 수정, 2항목 기각.

## 결정

- **④ R516-4·R518-21 기각** — `stop_hook_active` 를 판정에 쓰지 않는 것은 의도된 동작이다. 반복 차단 방지는
  `stop_check` 의 `MAX_BLOCKS=3`(같은 세션 연속 차단 상한)이 맡고, #1040 은 첫 차단 뒤 2턴째로 이어 가기를 의도했다
  (리포트 225). 사유 코멘트는 #1040 에 남았다(사용자 결정, 조사 단계).
- **⑦ 경고 헬퍼 위치** — 플랜은 `health_warnings.py` 였으나, 그 모듈 import 실패에도 검색을 유지하는 기존 검사를 지키려면
  두 호출처에 실패 처리가 중복된다. 사용자 결정으로 새 중립 모듈 `master/search_warning_fields.py`(표준 라이브러리만
  맨 위, 건강도 모듈은 호출 때 import)를 만들고 `webui.routes` 는 재수출한다. 로거 이름이 바뀌어 기존 검사 두 줄을 맞췄다.

## 커밋

| 태스크 | 커밋 | 항목 |
|---|---|---|
| T1 ① rag_label_tool 예외 계약 · ⑦ 중립 모듈 | c7003cc | R448-4, R675-4, R676-4 |
| T2 ② 제목 실패 캐시·rag-logs to_thread · ⑧ candidate_keys | 8766fa8 | R448-7, R552-1, R934-1, R935-1 |
| T3 ③ 장부 귀속 세션 task·work | 93da1a0 | R477-2, R483-2 |
| T4 ⑤ hooks_ok 형식 오류 · ⑥ 없는 선행 ID | 6ad7524 | R517-2, R518-13, R624-1, R631-1 |

모든 묶음은 고치기 전 실패 검사를 먼저 더했다(재현 노트와 같은 모양).

## 검사

- 전수 sweep RC=0 — 281파일 · 15043/15043 · unittest 1054/1054 · 실패 파일 0
- 공식 통합(단독) RC=0
- 대상별: test_rag_labels 6/6 · test_health_check 69/69 · test_mcp_servers 116/116 · test_mcp_boundary 16/16 ·
  test_webui_route_baseline 119/119 · test_rag_logs_page+test_dismissal_candidates 43/43 · test_fixes_surface 291/291 ·
  test_session_usage 33/33 · test_client_master_local 163/163 · test_plan_proposal 120/120

## 남은 것

- C6 실물: 배포 뒤 8103 `/rag-logs` 200 · MCP 검색 ok (마감 뒤 실측).
- 조사 중 읽기 경로 부재 재조회 2회(`mcp_server.py` 경로·`_issue_titles` 위치) — 확인된 경로로 다시 읽었다.

최종 결과는 Redmine #1302 마감 노트.
