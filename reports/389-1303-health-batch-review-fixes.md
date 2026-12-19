# 389 — #1303 리뷰 대응: 건강도·배치

일감 `#1303` (2026-12-19). 리뷰 26항목(14묶음 A–N) 전부 수정. 기각 없음.

## 결정

- **F 못 푼 범위** — 범위마다 실패 횟수(`fails`)를 세고 첫 실패만 [주의] 경고한다. `HOLD_AFTER`(24)를 넘으면
  재시도 목록에서 빼 장부 `held` 로 옮긴다 — 지우지 않는다(#1298 「실패를 버리지 않는다」), [중요] 한 번(사용자 결정, 조사 단계).
  held 를 정리하는 명령은 범위 밖이다.
- **G 잠금 범위** — 장부 잠금은 읽기·병합·저장만 감싼다. `resolve_ranges` 가 스냅샷을 잠금 밖에서 풀고, 다시 잠가
  스냅샷 범위만 빼고 남은·보류 범위와 파일(`at` 이 더 새로운 쪽)을 합친다. `execute` 의 rev-parse·ls-tree·
  `checked_unchanged` 도 잠금 밖이고, 그 사이 다시 들어온 파일(`at` 이 바뀐 것)은 지우지 않는다(사용자 결정).
- **J** — 수동 정적 검사 대상은 HEAD 트리에 있는 파일만. 장부는 바꾸지 않는다(배치 `execute` 의 gone 정리가 맡는다).
- **L** — `_tier_two` 만 고쳤다. 같은 파일 152행의 splitlines 는 리뷰 범위 밖이라 그대로 둔다.

## 커밋

| 태스크 | 커밋 | 묶음 | 항목 |
|---|---|---|---|
| T1 배치 | 7a93155 | A 장부 형식 · B 이월 표시 · C 전부 이월 로그 · F 보류 · G 잠금 밖 git · J 지운 파일 | R633-1, R635-2, R634-2, R635-4, R634-5, R635-7, R673-3, R674-3, R673-4, R674-4, R789-1, R796-3 |
| T2 경로 파싱 | 4d4e5e1 | H 닫히지 않은 플레이스홀더 · I changed_files -z · K _tree -z · M literal pathspec | R675-1, R676-1, R781-1, R782-1, R802-1, R874-2, R877-4 |
| T3 지표·표시 | fe2a3b3 | D C++ 분모 원문 줄 · E HEAD 없는 파일 제외 · L 줄 경계 · N 재검사 전 표시 | R643-6, R644-6, R644-8, R837-1, R838-1, R954-2, R957-2 |

모든 묶음은 고치기 전 실패 검사를 먼저 더했다:
- T1: test_batch — A 3건 실패, B 1건 실패, F 이후 AttributeError(HOLD_AFTER 없음)
- T2: test_sweep 1건, test_health_check 2건, test_health_delta 1건
- T3: test_health_check 3건, test_health_experiment 1건

## 검사

- 전수 sweep RC=0: 281파일, 15054/15054, unittest 1060/1060, 실패 파일 0
- 공식 통합(단독) RC=0
- 대상별:
  - test_batch 112/112
  - test_sweep 81/81
  - test_health_check + test_health_delta + test_health_experiment 103/103
  - test_plan_proposal 120/120

## 남은 것

- C5(배포 뒤 실물) — 운영 장부로 `count_input` 이 오류 없이 돌고 `health_check linked` 출력이 새 형식인지 마감 뒤 확인한다.

최종 결과는 Redmine 마감 노트.
