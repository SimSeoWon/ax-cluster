# 418 — #1371 워커 예약 공통 소유자·상태 저장 위치 (#1314 안개 F2)

- 일감: #1371 (Root #1314 웨이파인더 · 골 쪽 프리필 · 검증 · 코드 무변경)
- 기준 리비전: main `627f0db`
- 근거: rag:9993c5ee3dec4599b0a113e9746b8a78
- 선행: #1370 리포트 417 — 동일 워커 이중 점유 판정 가능

## 두 후보

- **①** 일감 잠금 장부 확장 — 골조 분산 파견이 큐 claim 전에 `master/issue_lock.py` 에 워커 예약을 건다. 웨이파인더 배정은 지금 그대로.
- **②** 큐 확장 — 웨이파인더 발주가 `master/task_queue`(상주 8101)에 배정을 claim 한다. 웨이파인더 장부는 큐로 옮기거나 두 곳에 쓴다.

## 근거표

| 기준 | 우열 | 근거 |
|---|---|---|
| 원자성 | ① | 장부는 프로세스 경계를 넘는 파일 잠금이다 — `master/issue_lock.py:136`(`_locked`) · `master/issue_lock.py:141`(`node_guard`, fcntl). 큐 판정은 큐 프로세스 안 RLock 이다 — `master/task_queue/logic.py:45` · `master/task_queue/logic_claim.py:151`. ②는 모든 예약이 8101 API 를 지나야 원자적이고, 웨이파인더 쪽 판정(`master/wayfinder_dispatch.py:175`)은 지금 큐 밖에서 돈다. |
| 바뀔 자리 수 | ① | ①은 골조 분산 쪽만 바뀐다 — 선택 `master/work/infer.py:499` · claim 지점 `master/work/infer.py:1553` · 해제(종결·회수). ②는 웨이파인더의 장부 호출이 큐로 옮겨야 한다 — 참조 수 아래 표(`wayfinder_dispatch` 27 · `wayfinder_review` 11 줄). |
| 부분 실패 재개 | ② | 큐는 리스 만료 회수가 있다 — `master/task_queue/server.py:27`(1200초) · `master/task_queue/reclaim.py:159`. 장부 배정에는 만료가 없고 배정 번호로만 풀린다 — `master/issue_lock.py:474`(`record_node_exit`) · `master/issue_lock.py:303`(`release`). ①은 큐 회수·종결 때 장부 예약을 함께 푸는 연결이 필요하다. |
| 서비스 경계 | ① | 큐 서비스는 이미 장부를 읽고 쓴다 — `master/task_queue/gates.py:50` · `master/task_queue/routes_wayfinder.py:44` · `master/task_queue/routes_issue_plan.py:281`. 장부가 아래층, 큐가 위층인 방향이 이미 서 있다. ②는 웨이파인더 발주를 8101 가동에 묶는다(지금 발주 판정은 큐 없이 돈다). |
| 정본 7단계·#860 | 같음 | 둘 다 마스터 안의 저장소다 — 골조 분산 claim 은 마스터가 워커 대신 한다(`master/work/runner.py:1434`). 워커 상주·pull 이 필요 없다. |
| 승인·작성 계열 보존 | ① | 장부 예약은 작성 계열을 서버가 정한 값으로 기록한다 — `master/issue_lock.py:324`(`reserve_node` family). 큐 claim 에는 계열 칸이 없고 work 레코드에서 읽는다 — `master/work/autodispatch.py:285`(`work_meta`). |

```json evidence
[{"path":"master/issue_lock.py","line":136,"text":"def _locked"},{"path":"master/issue_lock.py","line":141,"text":"def node_guard"},{"path":"master/issue_lock.py","line":324,"text":"def reserve_node"},{"path":"master/issue_lock.py","line":474,"text":"def record_node_exit"},{"path":"master/issue_lock.py","line":303,"text":"def release"},{"path":"master/task_queue/logic_claim.py","line":151,"text":"def claim_task"},{"path":"master/task_queue/logic.py","line":45,"text":"RLock"},{"path":"master/task_queue/reclaim.py","line":159,"text":"def _reclaim_loop"},{"path":"master/task_queue/server.py","line":27,"text":"lease_seconds: int = 1200"},{"path":"master/task_queue/gates.py","line":50,"text":"from .. import issue_lock"},{"path":"master/task_queue/routes_wayfinder.py","line":44,"text":"from .. import issue_lock"},{"path":"master/task_queue/routes_issue_plan.py","line":281,"text":"issue_lock"},{"path":"master/work/infer.py","line":499,"text":"def _free_workers"},{"path":"master/work/infer.py","line":1553,"text":"runner.claim("},{"path":"master/work/runner.py","line":1434,"text":"/api/v1/tasks/claim"},{"path":"master/wayfinder_dispatch.py","line":175,"text":"def _worker_pool"},{"path":"master/work/autodispatch.py","line":285,"text":"def work_meta"}]
```

## 참조 수

| 파일 | 세는 것(줄 단위) | 수 |
|---|---|---|
| master/wayfinder_dispatch.py | `issue_lock\.` | 27 |
| master/wayfinder_review.py | `issue_lock\.` | 11 |
| master/task_queue/gates.py | `issue_lock\.` | 5 |
| master/work/infer.py | `claim` | 34 |
| master/task_queue/logic_claim.py | `claim` | 36 |

```json refcount
[{"path":"master/wayfinder_dispatch.py","pattern":"issue_lock\\.","count":27},{"path":"master/wayfinder_review.py","pattern":"issue_lock\\.","count":11},{"path":"master/task_queue/gates.py","pattern":"issue_lock\\.","count":5},{"path":"master/work/infer.py","pattern":"claim","count":34},{"path":"master/task_queue/logic_claim.py","pattern":"claim","count":36}]
```

## 결정 문장

**추천 ① 일감 잠금 장부 확장.** 목적지(정책을 바꿀 때 고칠 판정 구현이 한 곳)에 가까운 쪽이다 — 장부의 `_load`(`master/issue_lock.py:74`)가 이미 「워커 하나에 실행 중 하나」를 읽을 때마다 강제하므로, 골조 분산 예약을 같은 장부에 넣으면 P2(워커 사용 중) 판정이 그 불변식 한 곳으로 모인다. ②는 웨이파인더 쪽 참조를 큐로 옮기는 비용이 크고 발주를 8101 가동에 묶는다. ②가 앞서는 것은 부분 실패 재개(리스 회수) 하나이고, ①은 그것을 큐 회수·종결 때 장부 예약을 푸는 연결로 채워야 한다.

F1(골조 분산 → 웨이파인더 티켓 이관)에 따른 갈래:
- **이관함**: 골조 분산 파견 경로가 웨이파인더 배정으로 들어가면 예약은 이미 장부 하나다 — ①이 그대로 결론이고 추가 저장소가 없다.
- **이관 안 함**: ①에 「큐 회수·종결 → 장부 예약 해제」 연결이 필요하다. 그래도 판정 자리는 장부 하나다.
두 갈래 모두 ①이다. 결정은 사용자가 고른다.

## P2 수정 노드 범위 초안 (①을 고르면)

1. 장부에 워커 예약 기록 종류를 넓힌다(노드 배정 + 골조 분산 조각) — 「워커 하나에 실행 중 하나」 불변식을 두 종류 합쳐 `_load` 한 곳에서 강제.
2. 골조 분산 파견: `_free_workers` 가 장부 실행 중 워커를 빼고, claim 전에 예약(실패하면 다음 후보) — `master/work/infer.py:499` · `master/work/infer.py:1553`.
3. 해제: 조각 종결·큐 리스 회수(`master/task_queue/reclaim.py:159`) 때 장부 예약을 푼다 — 재개 표지는 배정 번호.
4. 웨이파인더 `_worker_pool` 은 같은 장부를 읽으므로 그대로(종류 무관하게 실행 중이면 뺀다).
5. 검사: #1370 의 두 방향 재현이 「고르지 않는다」로 뒤집히는 E2E · 리스 회수 뒤 예약 해제 E2E · 기존 웨이파인더 예약 회귀.

## 검사

- K1 `k1_evidence.py` 근거 위치 실재 · K2 `k2_refcount.py` 참조 수 일치 · K3 `k3_form.py` 형식 통과 — 스크립트는 `/home/sim/ax-scratch/1371`, 경로는 실행 위치(cwd) 기준

최종 결과는 Redmine 마감 노트.
