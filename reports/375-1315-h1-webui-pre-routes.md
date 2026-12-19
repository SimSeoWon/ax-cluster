# 375 — #1315 N2 표 골격 + 해석 전 5경로

- 일감: #1315 (웨이파인더 Root #1309 H1 webui 라우팅 분리 · 노드 N2, 작업)
- 분류: 건강도 리팩터 · 전략 C0 국소 개선 (사용자 2026-12-19)

## 무엇을 바꿨나 (master/webui/app.py 한 파일)

| 전 | 후 |
|---|---|
| __call__ 상단 [DOC] 작업 지시 6줄 (#1311 틀림) | 삭제 |
| 해석 전 세 묶음이 if 사슬에 인라인 · 묶음마다 405 검사 | `_PRE_ROUTES` 3행(경로 묶음 → 처리 메서드) + `_pre_route` + 디스패처가 GET 외 405 「read-only method」를 한 번 |
| 묶음마다 scope 에서 쿼리 디코드 | `_Req`(scope·method·path·원본 쿼리·receive) — 파싱 방식은 처리 함수마다 그대로(/reports 기본, 나머지 keep_blank_values=True) |
| 본문 | `_h_reports` · `_h_rag_logs` · `_h_usage` 로 그대로 이동 |
| S1 메서드 관문·S2 해석 실패 인라인 | `_method_refusal(method, path)` · `_resolve_failure(e)` — 문구·순서 그대로(S2 예외 문자열 수정은 범위 밖) |

- 빈 `_ROUTES` 는 들이지 않았다 — 행이 0인 표는 호출부 0 이라 N3 에서 첫 행과 함께(사용자 선택).
- 호환 이름 8개(_issue_titles · _public_rag_entry · _public_rag_labels · rag_paths · search_paths · READ_POST · PREFIXES · EXACT) 그대로 · WebUI 에 _write 없음(test_webui_write_routes:76).

## 측정

| 확인 | 결과 |
|---|---|
| 동작 보존 — N1 기준선(재생성 없음) | T1 뒤 · T2 뒤 모두 Ran 119 OK |
| __call__ 줄 수(AST) | 322 → 221 |
| [DOC] | 0줄 |
| webui 검사 16개 | 전부 rc0 |
| 전수 sweep (AX_PROJECTS_ROOT) | 280파일 · 14982/14982 · unittest 1022/1022 · 실패 0 |
| 공식 통합 | Ran 279 OK |
| 바뀐 코드 파일 | app.py 하나 (+151 −110) |

## 다음

- 마감 뒤: ax-projects(8103) 재기동 판정 · 실물 GET /reports · /reports/ · /rag-logs · /rag-logs/ · /api/v1/rag-logs 200·Content-Type 확인(C5).
- N3: 해석 뒤 페이지 16행을 `_ROUTES` 로(O1·O5 포함 기준선 일치).

최종 결과는 Redmine 마감 노트.
