# 378 — #1318 N5 RAG 로그 도우미를 rag_logs.py 로 · 검증 한 벌 (F1)

- 일감: #1318 (웨이파인더 Root #1309 H1·H2 webui 분리 · 노드 N5, 작업 · 안개 F1 졸업)
- 분류: 건강도 리팩터 · 전략 C0 국소 개선 (사용자 2026-12-19)
- 대상: 8103 대시보드 RAG 로그 — master/webui/app.py · master/webui/rag_logs.py, 동작 불변

## 결정 — F1 옮길 위치 = rag_logs.py (사용자)

세 도우미는 모두 RAG 로그 화면과 그 API 에서만 쓰인다. 후보는 rag_logs.py · 새 모듈 rag_public.py · routes.py(704줄)였다.

## 무엇을 바꿨나 (+93 −84)

| 전 (app.py) | 후 |
|---|---|
| `_TITLE_CACHE`·`_TITLE_TTL`·`_issue_titles` · `_public_rag_labels` · `_public_rag_entry` 정의(약 70줄) | rag_logs.py 의 `issue_titles`·`public_rag_labels`·`public_rag_entry`(본문 그대로) · app 은 같은 밑줄 이름으로 재수출 — test_rag_routes 의 패치·호출 지점 유지 |
| /api/v1/rag-logs 와 rag_logs.page 가 offset·limit·날짜·범위 검증을 각자 | `rag_logs.window_filters(filters) -> (offset, limit)` 한 벌 — 호출 2곳 |
| | app 의 쓰지 않게 된 `date` import 제거 |

- 🔴 issue_id 검증은 합치지 않았다 — 두 갈래가 다르다: API 는 늘 정수로 읽고 0 = 필터 없음·음수 거절, 화면은 값이 있을 때만 읽고 0 이하 거절. 합치면 한쪽 동작이 바뀐다(조사에서 대조).
- app 은 `window_filters` 를 이름으로 import 했다 — 기준선 검사의 대역 커버리지(AST 모듈 속성 집합)를 바꾸지 않기 위해서다.
- app 이 rag_logs 를 모듈 적재 때 import 하게 됐다(종전은 처리 함수 안 지연 import) — 순환 없음 확인.

## 측정

| 확인 | 결과 |
|---|---|
| 동작 보존 — N1 기준선(재생성 없음) | Ran 119 OK (T1 뒤·T2 뒤·import 정리 뒤 세 번) |
| test_rag_routes · test_rag_logs_page | rc0 · rc0 |
| app.py 의 세 도우미 정의 · 재수출 동일 객체 | 0 · True |
| 검증 코드(fromisoformat·invalid pagination) | rag_logs.py 한 곳 |
| webui 검사 16개 | 전부 rc0 |
| 전수 sweep (AX_PROJECTS_ROOT) | 280파일 · 14982/14982 · unittest 1022/1022 · 실패 0 |
| 공식 통합 | Ran 279 OK |

## 다음

- 마감 뒤: ax-projects(8103) 재기동 판정 · /rag-logs·/api/v1/rag-logs 실물(C5).
- N6 블로킹 처리(R552-1·R448-7·R648-3) · V H1·WebUI 재검사(메서드 35개 포함).

최종 결과는 Redmine 마감 노트.
