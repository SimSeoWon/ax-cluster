# 383 — #1298 리뷰 대응 — 건강도 검사 run --all 인자 · 주간 배치 실패 고착

- 일감: #1298 (버그 · 마일스톤 10 - 버그/개선)
- Review-Items: R643-5, R644-5, R645-2, R647-2, R673-1, R674-1 (같은 지적 짝 3쌍)

## 결론

| 짝 | 결론 | 근거 |
|---|---|---|
| R645-2 / R647-2 | 고침 52f28e8 | `health_check run --all` 이 함께 준 `--rev`·`--base`·`--paths` 를 조용히 버렸다 — 재현: `--all --paths master/redmine.py --dry-run` 이 대상 115(단독 `--paths` 는 1). 이제 argparse 오류(rc 2)로 즉시 거절(검사·기록·LLM 0) |
| R673-1 / R674-1 | 고침 11e4375 | 주간 배치 `due()` 가 (들어온 시각, 이름)만으로 정렬하고 성공한 것만 지워, 실패 파일 3개가 회차 상한 3자리를 매번 차지했다(재현: 회차 1·2 모두 같은 실패 3개). 장부 항목 `fails` 를 두고 `result.failed` 만 +1 · 정렬 (fails, at, 이름) · 미룬 것(deferred)은 세지 않음 · 옛 항목 0 · 장부 version 1 그대로 |
| R643-5 / R644-5 | 기각 | 형제·메서드 상한 없음은 지적대로지만 상용 LLM 전용 경로(agy→codex→claude) — 상용 경로에 실측 근거 없는 상한 금지(사용자 결정 #823). 리뷰 예시(엔진 기반 파생 다수)는 #1136 이 이미 형제에서 뺀다. 원 일감 #1112 에 코멘트(#1269 관문) |

R643-5 기각 응답에 #1297 짝 후보(R644-5)가 실물로 나왔다 — 배포된 #1297 이 운영 경로에서 짝을 보였다.

## 측정

- 고치기 전 실패: test_all_refuses_scope_arguments_1298(SystemExit not raised) · test_health_batch_failed_files_go_last_1298(2회차도 a0 재시도)
- 고친 뒤: test_health_check 68 OK · test_batch 102/102
- 전수: SWEEP 281파일 · 15011/15011 통과(형식 A·B) · unittest 1042/1042 · 실패 파일 0개 · 90.3초 · 공식 통합 단독 280 OK
- [주의] 공식 통합을 전수 sweep 과 **동시에** 돌린 회차에서 test_29_test_runner 가 1회 실패(그 회차 sweep 안의 test_runner.py 는 통과) — 단독 재실행 280/280. 이번 변경 밖이라 고치지 않았다. 오늘 #1297 때 test_client_master_local 도 같은 조건(동시 실행)에서 1회 실패했다 — 동시 실행 간섭으로 보이나 원인은 확인하지 않았다.

## 남은 것

- C5 배포 뒤 실물 — 운영 CLI 로 `--all --paths` 거절 1회

최종 결과는 Redmine 마감 노트.
