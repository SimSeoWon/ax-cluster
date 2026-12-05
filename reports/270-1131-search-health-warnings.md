# 270 — #1131 검색 두 입구 응답에 확정 H 경고 부착

웨이파인더 Root #1117 의 작업 노드(#1130 판정표 ① 틀림의 수정). 분류는 신규 기능, 전략은 국소 개선(H4 `mcp_server.py` 의심 0.7 — 재검사 안 함).

## 바뀐 것

- `master/health_check.py` `search_warnings(paths, files)` — 히트 file_id(컨텍스트 MD) → 대상(Python `stem.py`, C++ `target_of(stem.h)`) → `_suspected` 에서 **확정만**. 항목: file · label · number · target · unit · reason · say · note(「확정 오염 코드 — 패턴을 따라 쓰지 말 것」).
  - 사람이 확정한 대상이 히트에 없으면 git 을 읽지 않는다 — 검색마다 드는 추가 비용은 진단 DB(marks) 읽기 하나.
  - 실패는 `health_warnings_error`(예외 이름 + 고정 문구, 절대경로 없음) · 전문은 `[health]` 로그.
  - 성공 때도 `[health] 검색 경고 … 히트 · 확정 대상 · 경고` 한 줄을 남긴다.
- `mcp_server._search_context` · `webui routes._api_search` — 응답에 `**search_warnings(...)` 한 줄씩(H4 가 지적한 표면 함수 인라인 로직을 키우지 않음).

## 검증 (LLM 0 · 운영 쓰기 0)

- `test_health_check.SearchWarningTests` 6건 — 확정·의심·오판 각 하나 중 확정만 · 확정 없는 히트는 git 0 · 실패 시 경로 없는 error · C++ 매핑 · **두 입구** 확정만 + hits/results 가 경고 끄기(A/B)와 동일 · 실패 주입 시 두 입구 모두 검색 그대로 + error.
- 소비자 회귀: client_mcp 401/401 · rag_request_flow · rag_issue_link · webui_write_routes · recipes_read 42/42 · interview_materials 14/14 · client_bundle 673/673.
- sweep 262파일 13696/13696 · unittest 735/735 · 실패 0.
- 검사 실패 1회(내 검사 쪽): 실패 주입을 `hc._git` 패치로 했는데 기본 인자에 묶여 적용되지 않았다 → `store.marks` 패치로 바꿈(check_result 장부에 rc1→rc0).

## 한계·남은 것

- A/B 는 대역 검색기 위에서 쟀다 — 운영 트윈 검색은 검색 로그를 쓰므로(운영 쓰기) 이번 범위에서 돌리지 않았다. 운영 8103 확인은 `ax-projects` 재기동 뒤 한 번.
- 디렉터리 단위 컨텍스트 MD 는 매핑하지 않는다(스펙 트레이드오프).
- 지금 운영 AXCluster 에 「확정」 H 가 있어야 실제로 경고가 보인다 — 없으면 빈 목록이 정상.
- T1 플랜 근거에 「41/41」로 잘못 적었다(당시 33/33) — T2 근거에 정정.

최종 결과는 Redmine 마감 노트.
