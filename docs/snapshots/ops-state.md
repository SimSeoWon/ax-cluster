# 운영 상태

> 손으로 돌린 스냅샷이다(`python -m master.ops_snapshot`) — 라이브가 아니다. 지금 값은 원천을 다시 조회한다.

- 출처: `systemctl show <unit> -p ActiveState -p SubState -p ExecMainStartTimestamp` (읽기 전용)
- 출처: `git rev-parse HEAD` · `git status --porcelain` (마스터 체크아웃)
- 출처: 워커 `.ax/config.json` 의 `delivered_by` — `master.client.bundle.compare_version`
- 생성: 2026-12-07T01:05:10+09:00
- 마스터 HEAD: a8d355acaa07

## 마스터

| 항목 | 값 |
|---|---|
| HEAD | a8d355acaa07 |
| 작업트리 | dirty |

## 상주 서비스

| 유닛 | ActiveState | SubState | 기동 시각 |
|---|---|---|---|
| ax-broker | active | running | Sun 2026-12-06 21:37:16 KST |
| ax-projects | active | running | Mon 2026-12-07 00:11:48 KST |
| ax-task-queue | active | running | Mon 2026-12-07 00:11:43 KST |

## 워커 배달 리비전 — 마운트 프로젝트 AXCluster

| 호스트 | 역할 | 배달 커밋 | 판정 | 뒤처짐 | 비고 |
|---|---|---|---|---|---|
| 192.168.0.2 | worker | dbc3f1cbf80e | drifted | 1 | dbc3f1c — HEAD 보다 1 커밋 뒤 (재배달 필요) |
| 192.168.0.33 | worker | dbc3f1cbf80e | drifted | 1 | dbc3f1c — HEAD 보다 1 커밋 뒤 (재배달 필요) |
| 192.168.0.43 | worker | dbc3f1cbf80e | drifted | 1 | dbc3f1c — HEAD 보다 1 커밋 뒤 (재배달 필요) |
