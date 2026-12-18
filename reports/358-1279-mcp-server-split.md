# 358 — #1279 ax-projects MCP 서버를 도메인별 파일로 나눈다 (H4)

일감: Redmine #1279 (마일스톤 9 - 버그/개선) · 2026-12-18 · 기존 기능 수정 · 전략 선행 구조 개선(사용자)

## 왜

코드 건강도 H4 확정(심각도 중간) — `master/projects/mcp_server.py` 1,873줄에 도구 76개. 반환 규약이 갈라졌고
(도구 대부분 JSON 문자열 · `interview_*` 4개 dict, #1273) 그 규약이 파일에 없었으며, 도메인 순서가 섞였다.
머리말은 이미 「단일 창구 — 더 커지면 쪼갤 것」이라고 적고 있었다. 사용자 결정: 엔드포인트 하나는 유지하고
정의 파일만 도메인별로 나눈다, 응답 모양은 바꾸지 않는다.

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| fa58759 T2 | `master/projects/mcp_tools/` — app(`mcp`·`_fail`) · registry · search · ontology · conductor · plan · health · wayfinder · issue. `mcp_server.py` 는 진입·머리말(배치·반환 규약)·재수출만. 본문은 그대로 옮겼다 — AST 대조 86개 정의 중 다른 것은 의도한 둘(`_CODE_ROOT` parents[2]→[3], `set_worker_mode_tool` 인라인 `__import__` → 일반 import). `interview_materials.py`·검사 패치 2파일은 새 모듈을 본다 |
| 6c31a84 T3 | 경로로 도구를 읽는 넷 — `doc_sync/registry.py`(`_mcp_sources`) · `issue_wrapup.py`(`SESSION_MCP` 에 디렉토리 항목) · `test_skill_conventions` · `test_mcp_boundary` |
| 9a02992 T4 | 문서 — master/README.md · docs/16 · docs/skill-authoring.md · docs/document-sync.md (document-registry.json 은 참조 없음) |

## 함정 — 파급 측정에서 잡은 것

명세 때는 「검사 패치 3곳」만 보였다. 파급 측정에서 **import 없이 경로로 이 파일을 읽는 곳 넷**이 나왔다 —
문서 최신화 인벤토리(AST), 세션 MCP 재연결 안내(#1275), 스킬 규약 검사(정규식), MCP 경계 검사(ensure_ascii).
나눈 뒤 그대로 두면 옮긴 도구가 문서 근거·스킬 대조·경계 보호에서 조용히 빠진다. 넷 다 디렉토리를 함께 읽게 했다.

`_CODE_ROOT = Path(__file__).resolve().parents[N]` 는 파일이 한 단계 깊어지면 체크아웃이 아니라 `master/` 를 가리킨다 —
`test_followup` 의 「서버 체크아웃 = 이 테스트의 체크아웃」 검사가 이 자리를 지킨다.

## 수치

- 도구 76개 이름·입력 스키마: 분할 전 스냅샷과 차이 0.
- 최대 줄: search.py 329 · mcp_server.py 35 · 최대 cc: search._search_context 16.
- 문서 최신화 인벤토리 MCP 도구 82(main 과 동일).

## 검증

관련 검사 14개 통과(skill_conventions 56/56 · mcp_boundary 16/16 · mcp_servers 113/113 · followup 372/372 · issue_wrapup 70/70 등).
전수 sweep · 공식 통합은 마감 전, C5(운영 도구 목록)는 마감·재기동·세션 재연결 뒤.

## 알려 둘 것

`_search_context` 의 로거 이름이 `master.projects.mcp_server` 에서 `master.projects.mcp_tools.search` 로 바뀐다(`__name__`) — 로그 줄의 출처 이름만 다르다.

최종 결과는 Redmine 마감 노트.
