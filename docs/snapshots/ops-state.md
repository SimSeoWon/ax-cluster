# 운영 상태

> 손으로 돌린 스냅샷이다(`python -m master.ops_snapshot`) — 라이브가 아니다. 지금 값은 원천을 다시 조회한다.

- 출처: `systemctl show <unit> -p ActiveState -p SubState -p ExecMainStartTimestamp` (읽기 전용)
- 출처: `git rev-parse HEAD` · `git status --porcelain` (마스터 체크아웃)
- 출처: 워커 `.ax/config.json` 의 `delivered_by` — `master.client.bundle.compare_version`
- 생성: 2026-12-19T00:10:24+09:00
- 마스터 HEAD: 34b3923801cf

## 마스터

| 항목 | 값 |
|---|---|
| HEAD | 34b3923801cf |
| 작업트리 | clean |

## 상주 서비스

| 유닛 | ActiveState | SubState | 기동 시각 |
|---|---|---|---|
| ax-broker | active | running | Fri 2026-12-18 20:40:18 KST |
| ax-projects | active | running | Sat 2026-12-19 00:08:17 KST |
| ax-task-queue | active | running | Sat 2026-12-19 00:08:12 KST |

## 워커 배달 리비전 — 마운트 프로젝트 AXCluster

| 호스트 | 역할 | 배달 커밋 | 판정 | 뒤처짐 | 비고 |
|---|---|---|---|---|---|
| 192.168.0.2 | worker | 34b3923801cf | same | 0 | 마스터 HEAD 와 같다 |
| 192.168.0.33 | worker | 34b3923801cf | same | 0 | 마스터 HEAD 와 같다 |
| 192.168.0.43 | worker | 34b3923801cf | same | 0 | 마스터 HEAD 와 같다 |
