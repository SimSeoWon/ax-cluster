# 385 — #1300 리뷰 대응: 문서 최신화 관문 rc · agy 검증 실패 사용량

날짜: 2026-12-19 · 일감 #1300 (마일스톤 10 - 버그/개선) · 분류 버그
Review-Items: R729-1, R733-1, R743-3, R745-3

## 무엇이 틀렸나 (재현 — 대역 주입, 쓰기 0)

| 묶음 | 고치기 전 | 고친 뒤 |
|---|---|---|
| ① 쓰기 전 관문 `publish.preflight` (R729-1·R733-1) | `rev-parse main`·`origin/main` 의 rc 를 버려, 둘 다 `TimeoutExpired` 로 실패하면 「관문 통과: main=TimeoutExp」 | 어느 쪽이든 rc≠0 이면 호출·출력으로 `DocSyncError`(쓰기 0). 정상 통과·불일치 거절 그대로 |
| ② agy 응답 검증 `draft._call_agy` (R743-3·R745-3) | `merge_response` 의 `DocSyncError` 로 빠져나가 측정 사용량은 「미측정」, `raw_response` 는 None | `_call_agy` 안에서 잡아 (원문, 사유, meta) 반환 — failures 에 원문, usage_log 에 측정값 rc 1. 검증 규칙(#1178)은 그대로 실패 |

## 커밋

- T1 `2cdf5ea` — ① · 검사 `test_rev_parse_failure_refused_1300`(고치기 전 실패)
- T2 `fc18fde` — ② · 검사 `test_reply_check_failure_keeps_usage_and_raw_1300`(고치기 전 실패)

## 범위 밖으로 둔 것

- `publish()` 63행 `rev-parse HEAD` 도 rc 를 버린다 — 리뷰 항목에 없어 사용자 결정으로 범위 밖(조사 단계).

## 검사

- 전수 `master.sweep`: 281파일 · 15017/15017 · unittest 1047/1047 · 실패 0
- 공식 통합: 280 OK

## 남은 것

- C4 배포 뒤 실물 — `python -m master.doc_sync plan`(LLM 0) rc 0. 마감 뒤 확인한다.

최종 결과는 Redmine 마감 노트.
