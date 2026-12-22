# 417 — #1370 동일 워커 이중 점유 검증 (#1314 안개 F3)

- 일감: #1370 (Root #1314 웨이파인더 · 검증 · 코드 무변경)
- 기준 리비전: main `eb748ec`
- 근거: rag:036eca3e013045e8a005aa2a6ce2981d
- 선행 판정: #1369 판정표 P2(워커 사용 중 4곳 — 틀림)

## 판정

**가능** — 골조 분산 queue 와 웨이파인더 배정은 같은 워커를 동시에 잡을 수 있다.

명세의 판정 기준(재기 전에 정함): 대역 재현에서 한쪽에 실행 중인 워커가 다른 쪽 선택에 그대로 골라지고, 두 경로 공통의 워킹트리 clean 판정이 그 워커를 막는다는 소스 근거가 없으면 「가능」.
두 조건 모두 성립했다(아래 K1·K2 · 작업 위치).

## 두 선택 경로

| 쪽 | 진입 | 빼는 것 | 보지 않는 것 |
|---|---|---|---|
| 골조 분산 | `work/infer._free_workers` → `runner.pick_worker` | 역할 · dispatch · 체크아웃 · claude · 능력 · 워킹트리 clean | 웨이파인더 배정 장부(`issue_lock` node_assignments) — 인자가 `facts`·`clean` 뿐 |
| 웨이파인더 | `wayfinder_dispatch._worker_pool` → `available_worker`·`reserve_worker` → `issue_lock.reserve_node` | 배정 장부의 실행 중 워커(두 번 — 후보와 예약 잠금 안) | 골조 분산 큐의 진행 조각 — 세 함수에 큐 참조 없음 |

웨이파인더끼리는 같은 장부 잠금으로 막힌다. 두 공정 사이에는 교차 판정이 없다.

## 대역 재현 (실 SSH·큐·잠금 장부·Redmine 0)

임시 디렉토리를 잠금 장부로 쓰고, 워커 사실과 clean 판정기를 주입했다(스크립트 `/home/sim/ax-scratch/1370`).

K1 — 웨이파인더에서 실행 중인 워커를 골조 분산이 고르는가:

```text
대역 장부(임시) 웨이파인더 실행 중: ['w-busy']
웨이파인더 후보(_worker_pool): ['w-free']
골조 분산 선택(_free_workers): ['w-busy', 'w-free']
_free_workers 인자: ['facts', 'clean'] — 잠금 장부 입력 없음
골조 분산 선택 판정: 웨이파인더 실행 중 워커를 고른다
```

K2 — 큐에서 조각을 진행 중인 워커를 웨이파인더가 고르는가:

```text
대역: w-piece 는 골조 분산 큐에서 조각 진행 중(가정) · 임시 잠금 장부는 비어 있다
available_worker 인자: ['lock_root', 'facts', 'mode', 'clean']
선택 함수 셋의 큐 참조: 없음
available_worker → w-piece
reserve_worker → w-piece
웨이파인더 선택 판정: 큐 진행 조각 워커를 고른다
```

부작용 대조: Redmine 최신 일감 번호가 재실행 전후 모두 1370 이다. 첫 실행은 번호 스냅샷보다 먼저 했고, 스냅샷 뒤 같은 두 명령을 다시 돌려 대조했다. 운영 잠금 장부(`~/ax-state`)·큐는 열지 않았다.

## 작업 위치 — clean 판정의 차단력

- 두 공정 모두 워커의 **같은 체크아웃 디렉토리**에서 지휘자를 돌린다: `master/work/infer.py:174` · `master/work/runner.py:756`(골조 분산) · `master/work/runner.py:1291`(웨이파인더 — `node_assignment_id`) 가 모두 `runner.agent_command(facts, facts.path, …)` 이고, `runner.py:536` 이 그 경로로 `cd` 한다.
- 공통 판정 `check_workshop`(`master/projects/workshop_check.py:165`)은 작업 범위 안 **추적 파일**의 `git status --porcelain` 만 본다. 미추적(`??`)은 차단 대상이 아니고(`parse_porcelain`, 같은 파일 147행), 현재 브랜치·HEAD 는 보지 않는다.
- 그래서 앞 작업이 커밋을 막 끝냈거나, 아직 읽기만 하거나, 새 파일만 만든 구간에는 「깨끗하다」로 판정된다 — 이 판정은 사람의 미커밋 변경을 지키는 장치이지 점유 표시가 아니다.

## 결과가 바꾸는 것

- P2(워커 사용 중) 수정 노드가 필요하다 — 실제 경로에 교차 판정이 없고, 같은 디렉토리를 두 지휘자가 함께 쓸 수 있다.
- 실 워커 동시 실행으로 피해(브랜치 전환이 앞 작업을 덮음 등)를 재는 측정은 하지 않았다 — 명세 비범위, 필요하면 별도 승인.

## F2 재료 (결정은 이 노드 밖)

- 웨이파인더 쪽에는 이미 원자 예약(`reserve_node` — 장부 잠금 안에서 실행 중 확인)이 있다. 골조 분산 쪽에는 예약이 없고 선택만 있다.
- 따라서 공통 소유자 후보는 ① 일감 잠금 장부 확장(골조 분산 조각도 `reserve_node` 류로 예약) ② 큐 확장(웨이파인더 배정도 큐에 기록) 둘이 실재 경로와 맞는다. 「효과 기록만」은 동시 선택을 막지 못한다.

## 검사

- K1 `k1_skeleton_side.py master/work/infer.py` rc0 · K2 `k2_wayfinder_side.py master/wayfinder_dispatch.py` rc0 · K3 `k3_report.py` 리포트 형식 통과

최종 결과는 Redmine 마감 노트.
