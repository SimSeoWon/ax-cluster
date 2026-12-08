# 운영 상태

> 손으로 돌린 스냅샷이다(`python -m master.ops_snapshot`) — 라이브가 아니다. 지금 값은 원천을 다시 조회한다.

- 출처: `systemctl show <unit> -p ActiveState -p SubState -p ExecMainStartTimestamp` (읽기 전용)
- 출처: `git rev-parse HEAD` · `git status --porcelain` (마스터 체크아웃)
- 출처: 워커 `.ax/config.json` 의 `delivered_by` — `master.client.bundle.compare_version`
- 생성: 2026-12-09T02:15:16+09:00
- 마스터 HEAD: 70468e2a37ef

## 마스터

| 항목 | 값 |
|---|---|
| HEAD | 70468e2a37ef |
| 작업트리 | dirty |

## 상주 서비스

| 유닛 | ActiveState | SubState | 기동 시각 |
|---|---|---|---|
| ax-broker | active | running | Wed 2026-12-09 01:39:00 KST |
| ax-projects | active | running | Wed 2026-12-09 01:39:00 KST |
| ax-task-queue | active | running | Wed 2026-12-09 01:39:00 KST |

## 워커 배달 리비전 — 마운트 프로젝트 AXCluster

| 호스트 | 역할 | 배달 커밋 | 판정 | 뒤처짐 | 비고 |
|---|---|---|---|---|---|
| 192.168.0.2 | worker | 70468e2a37ef | same | 0 | 마스터 HEAD 와 같다 |
| 192.168.0.33 | worker | 70468e2a37ef | same | 0 | 마스터 HEAD 와 같다 |
| 192.168.0.43 | worker | 70468e2a37ef | same | 0 | 마스터 HEAD 와 같다 |
