# 377 — #1317 N4 해석 뒤 API 14행 — _ROUTES 로, __call__ 32줄

- 일감: #1317 (웨이파인더 Root #1309 H1 webui 라우팅 분리 · 노드 N4, 작업)
- 분류: 건강도 리팩터 · 전략 C0 국소 개선 (사용자 2026-12-19)
- 대상: 8103 대시보드 주소 처리 코드 master/webui/app.py — 동작 불변

## 무엇을 바꿨나 (app.py 한 파일, +168 −123)

| 전 | 후 |
|---|---|
| `_ROUTES` 뒤 API 14묶음 인라인 if 사슬(약 115줄) | `_ROUTES` 에 14행 추가(페이지 16 + API 14 = 30행, 지금 if 순서 그대로) |
| 본문 인라인 · root·paths·m 지역 변수 | `_h_api_domains`…`_h_api_task`(7) · `_h_api_health`·`_h_api_index_status`·`_h_api_tags`·`_h_api_context_doc` · `_h_search`(READ_POST) · `_h_board_list`·`_h_board_one` — 본문 그대로 |
| 쿼리 `scope.get("query_string", b"")` | `_Req.query` (None 일 때만 다름 — ASGI 는 늘 bytes) · `_Req.root` 칸(해석 시점 paths.root 한 번) |
| `__call__` 149줄 | **32줄** — 해석 전 표 · 메서드 관문 · 해석 · 해석 뒤 표 · 끝 404 |

- 게시판 `from . import board` 는 두 처리 함수 안으로 옮겼다 — 종전엔 일치하지 않은 경로도 import 를 거쳤다(응답 무관).
- BoardError `str(e)`·S2 문구는 그대로(동작 변경은 범위 밖).

## 측정

| 확인 | 결과 |
|---|---|
| 동작 보존 — N1 기준선(재생성 없음) | Ran 119 OK |
| __call__ 줄 수(AST) | 322(N2 전) → 221 → 149 → **32** |
| _ROUTES · 처리 메서드 · __call__ 안 /api/v1 | 30행 · 전부 존재 · 0 |
| 호환 이름 8개 · WebUI._write | 유지 · 없음 |
| webui 검사 16개 | 전부 rc0 |
| 전수 sweep (AX_PROJECTS_ROOT) | 280파일 · 14982/14982 · unittest 1022/1022 · 실패 0 |
| 공식 통합 | Ran 279 OK |

## 진행 메모

- 플랜 단계 전략 질문의 답은 interview_answer_tool 이 거절했다(「같은 세션에 답변보다 먼저 등록된 질문이 없다」 — decision 장부 전용). plan_propose 의 strategy 로 기록됐고, plan_set 은 answer_context 를 실어야 통과했다.

## 다음

- 마감 뒤: ax-projects(8103) 재기동 판정 · API 실물 확인(C5).
- N5: Redmine 제목 캐시·RAG 마스킹 이동 위치(안개 F1) + rag-logs 검증 중복(H2). N6: 블로킹 처리. V: H1 재검사.

최종 결과는 Redmine 마감 노트.
