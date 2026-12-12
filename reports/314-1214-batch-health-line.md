# 314 — 주말 배치 결과 줄 KeyError 수정 (#1214)

## 범위와 승인

- 웨이파인더 Root #1192 작업 노드(#1213 실측 실패의 후속 ①). 노드 제안·등록·「P1 단독으로 진행해」 → 분류 버그 · 방향 「출력 쪽을 반환값에 맞춰서」 · 명세·재현·파급·스펙·플랜 T1~T3/C1~C3 모두 추천 승인. 플랜 진단의 run.py 상세 검사는 생략(사용자 1번).

## 원인

- #1109 `8ef4d92`(2026-12-05)가 `master/batch/run.py` `Outcome.line` 에 `r["base"]` 를 넣었지만, 같은 커밋의 `master/batch/health.py` `execute` 는 처음부터 `baseline`(기준선 시각)·`revision` 을 돌려줬다 — 정적·LLM 경로 모두.
- #1111 로 `batch.weekly_health` 가 곧 꺼져 한 번도 돌지 않았고, `test_batch.py` 에 결과 줄 검사가 없었다.
- **정정:** 리포트 313 의 「#1209 `b83e78f` 이후로 추정」은 틀렸다 — 원인은 #1109 다.

## 재현 (고치기 전, main d239e4a)

execute 의 두 반환 모양(진행 중·완료)을 실제 `run.Outcome(...).line()` 에 넣음 → 둘 다 `KeyError 'base'` (#1213 22:18 실측 `run.py:89` 와 같은 자리).

## 수정

- `Outcome.line` weekly_health 분기: `{base}..{revision}` → `기준선 {baseline} · 리비전 {revision[:12]}`. 반환 계약·주간 기록·게이트 무변경.
- `master/test_batch.py` `test_health_batch_line_1214` — 두 반환 모양으로 기준선·리비전·집계 줄을 검사.

## 검사

| 항목 | 결과 |
|---|---|
| test_batch 고치기 전 | 92/96 — 새 4건 KeyError 'base' |
| test_batch 고친 뒤 | 96/96 |
| 실물(설정 false 유지) | 실제 health_week.json + HEAD 로 만든 반환을 run.Outcome.line() → 「▶ weekly_health: 기준선 2026-12-12T22:18:22 · 리비전 d239e4ad237a · 대상 73건 · 검사 완료 0 · 이번 실패 0 · 남은 73 · 상용 시도 0 · 이어서 검사」 |
| sweep | rc 0 · 272파일 · 14428/14428 · unittest 824/824 · 실패 0 |
| 공식 통합 | 271/271 |

## 남은 것

- F4: 정적 주간 경로의 재검사 걸러내기(76 중 75) · 회당 3개 상한 — 별도 노드.
- 배치 타이머 경로의 실물 재측정(설정을 켜서 한 회차)은 F4 노드에서.

최종 결과는 Redmine 마감 노트.
