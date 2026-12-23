# 420 — 골조 분산을 웨이파인더 티켓 분산으로 옮길 수 있나 (#1373)

> **정정 (2026-12-23, #1374):** 이 리포트의 「등록 못 옮김」 판정과 종류별 추천은 골조를 그대로 유지한다는 전제로 낸 것이라 더 쓰지 않는다. 사용자의 방향은 코드 주석의 작업 지시를 Redmine 하위 티켓으로 옮기고 티켓 발행과 git 관리를 공용 함수로 만드는 것이다. 새 설계는 [리포트 421](421-1374-redmine-ticket-distribution-design.md)에 있다. #1008 이 막은 것은 웨이파인더 노드를 골조 경로로 보내는 것이며 이 방향과 부딪히지 않는다. 단계별 근거 위치는 그대로 유효하다.

기준 리비전 `0244eba` · 코드 무변경 · 실제 파견 없음 · 근거 rag:70b86ca27ee1427baf15538140e3f7c2

## 1. 결론

- **전부 옮기는 안은 두 종류 모두 추천하지 않는다.** 등록 단계에서 골조 게이트가 사라지기 때문이다.
- **게임은 그대로 둠을 추천한다.** 게임 Root 는 지금 티켓 분산이 거절하므로(`master/wayfinder_project.py:65`) 함께 쓸 대상이 아직 없다.
- **AXCluster 는 일부만 공유를 추천한다.** 대상은 취소 신호와 통합 검사 두 가지다.

**결정 문장:** 게임은 그대로 두고, AXCluster 는 취소 신호와 통합 검사만 두 경로가 함께 쓰게 한다.

**사용자 확정 (2026-12-23):** 추천대로 확정했다. 공유 작업의 구현은 이 일감에 없고, 새 노드로 제안한다.

## 2. 판정 기준

- 그대로 옮김: 티켓 분산에 같은 일을 하는 코드가 이미 있다.
- 보완하면 옮김: 제약을 어기지 않고 채울 수 있다.
- 못 옮김: 옮기면 정본 7단계, 네 검사 게이트, 사람 승인 중 하나가 깨진다.
- 모름: 코드로 확인하지 못했다.
- 못 옮김이 하나라도 있는 종류에는 이관함을 추천하지 않는다.

| 종류 | 그대로 옮김 | 보완하면 옮김 | 못 옮김 | 모름 |
|---|---|---|---|---|
| 게임 | 0 | 8 | 1 | 0 |
| AXCluster | 1 | 7 | 1 | 0 |

## 3. 게임 대조표

| 단계 | 판정 | 골조 분산 | 티켓 분산 | 고칠 곳 또는 깨지는 제약 | 근거 |
|---|---|---|---|---|---|
| 등록 | **못 옮김** | 요청자가 만든 골조를 등재하고 파견 전에 골조를 검사한다 | 명세·태스크·체크리스트 유무만 본다. 골조가 없다 | 깨지는 제약: 정본 ②③(.33 이 골조를 작업 브랜치에 커밋)과 네 검사 게이트 중 골조 게이트. 티켓에 골조를 되살리면 #1008(웨이파인더를 골조 경로에 태우지 않는다)과 부딪힌다 | `master/work/register.py:444`<br>`master/work/infer.py:624`<br>`master/wayfinder_dispatch.py:58` |
| 브랜치 | **보완하면 옮김** | 서버가 조각마다 서브 브랜치를 base 커밋에서 만든다 | 마스터 작업 저장소에서 Root·자식 브랜치를 만든다. 게임은 그 저장소가 없어 거절된다 | 고칠 곳: 요청자 저장소에서 브랜치를 만드는 .33 표면(#1007) | `master/work/subbranch.py:81`<br>`master/wayfinder_dispatch.py:331`<br>`master/wayfinder_project.py:70` |
| 워커 선택 | **보완하면 옮김** | 예약되지 않은 워커가 빌 때마다 다음 조각을 집는다 | 같은 예약 장부를 보지만, 워커가 모자란 노드는 대기로 돌려주고 끝난다 | 고칠 곳: 발주 안에서 대기 노드를 이어 배정하는 반복 | `master/work/infer.py:1519`<br>`master/work/infer.py:1618`<br>`master/wayfinder_dispatch.py:176`<br>`master/wayfinder_dispatch.py:344` |
| 실행 | **보완하면 옮김** | lane·claude·codex 세 방식으로 본문을 쓴다 | claude·codex 만 된다. 원격 실행기는 공용이다 | 고칠 곳: lane 방식(정본 ⑤의 제미나이·로컬 LLM) 실행 경로 | `master/work/infer.py:1118`<br>`master/work/infer.py:1089`<br>`master/work/runner.py:776`<br>`master/wayfinder_dispatch.py:293`<br>`master/work/runner.py:1316` |
| 검증 | **보완하면 옮김** | 커밋 전에 층1·층2, 통합 때 언리얼 빌드 | 제출 때 커밋 범위만 대조하고, 검수 때 마스터에서 선언 검사를 돌린다. 층1·층2 와 언리얼 빌드 연결이 없다 | 고칠 곳: Root 머지 전 층1·층2 와 요청자 PC 언리얼 빌드. 층1 의 동결 대조는 골조 원본이 있어야 한다 | `master/work/wcommit.py:397`<br>`master/work/wcommit.py:425`<br>`master/work/followup.py:516`<br>`master/task_queue/routes_wayfinder.py:99`<br>`master/wayfinder_checks.py:92` |
| 재시도 | **보완하면 옮김** | 고칠 수 있는 실패는 사유를 달아 같은 라운드에 다시 맡긴다 | 사람이 지적한 뒤 다음 사이클에만 다시 맡긴다 | 고칠 곳: 사이클 안 자동 재시도와 실패 사유 전달 | `master/task_queue/logic_lifecycle.py:220`<br>`master/task_queue/logic_claim.py:178`<br>`master/wayfinder_review.py:150`<br>`master/wayfinder_dispatch.py:514` |
| 취소 | **보완하면 옮김** | 조각을 취소하면 원격 실행도 멈춘다 | 실행 중 중단 신호가 늘 거짓이고 배정 상태에 취소가 없다 | 고칠 곳: 배정 취소 상태와 원격 중단 신호 연결 | `master/task_queue/logic_lifecycle.py:424`<br>`master/work/runner.py:1338`<br>`master/work/runner.py:1332`<br>`master/issue_lock.py:614` |
| 통합 | **보완하면 옮김** | 서브 브랜치를 전부 머지하고 한 번 검사한다 | 노드마다 따로 머지·검사한다. 검수 주체가 마스터가 아니면 거절한다 | 고칠 곳: .33 검수 표면(#1007)과 묶음 머지(정본 ⑦ 「전부 머지하고 한 번 검사」) | `master/work/review.py:1782`<br>`master/work/review.py:1655`<br>`master/work/followup.py:516`<br>`master/wayfinder_project.py:65`<br>`master/wayfinder_review.py:163` |
| 사람 승인 | **보완하면 옮김** | 라운드 전진과 최종 마감에서 승인받는다 | 노드 검수와 사이클 마감에서 승인받는다. 게임은 그 앞에서 거절된다 | 고칠 곳: .33 승인 표면(#1007)과 노드 묶음 승인(지금은 노드 수만큼 승인이 는다) | `master/work/review.py:1820`<br>`master/work/review.py:1234`<br>`master/wayfinder_review.py:118`<br>`master/wayfinder_dispatch.py:548`<br>`master/wayfinder_project.py:65` |

## 4. AXCluster 대조표

| 단계 | 판정 | 골조 분산 | 티켓 분산 | 고칠 곳 또는 깨지는 제약 | 근거 |
|---|---|---|---|---|---|
| 등록 | **못 옮김** | 골조를 등재하고 파견 전에 파이썬 골조 검사를 돌린다 | 명세·태스크·체크리스트 유무만 본다. 골조가 없다 | 깨지는 제약: 네 검사 게이트 중 골조 게이트가 사라진다. 티켓에 골조를 되살리면 #1008 과 부딪힌다 | `master/work/register.py:444`<br>`master/work/infer.py:624`<br>`master/work/decompose.py:392`<br>`master/wayfinder_dispatch.py:58` |
| 브랜치 | **그대로 옮김** | 서버가 조각마다 서브 브랜치를 base 커밋에서 만든다 | 서버가 Root 브랜치와 노드마다 자식 브랜치를 만든다 | 없음 | `master/work/subbranch.py:81`<br>`master/wayfinder_branches.py:115`<br>`master/wayfinder_branches.py:127` |
| 워커 선택 | **보완하면 옮김** | 예약되지 않은 워커가 빌 때마다 다음 조각을 집는다 | 같은 예약 장부를 보지만, 워커가 모자란 노드는 대기로 돌려주고 끝난다 | 고칠 곳: 발주 안에서 대기 노드를 이어 배정하는 반복 | `master/work/infer.py:1519`<br>`master/work/infer.py:1618`<br>`master/wayfinder_dispatch.py:176`<br>`master/wayfinder_dispatch.py:344` |
| 실행 | **보완하면 옮김** | lane·claude·codex 세 방식으로 본문을 쓴다 | claude·codex 만 된다. 원격 실행기는 공용이다 | 고칠 곳: lane 방식 실행 경로 | `master/work/infer.py:1118`<br>`master/work/infer.py:1089`<br>`master/work/runner.py:776`<br>`master/wayfinder_dispatch.py:293`<br>`master/work/runner.py:1316` |
| 검증 | **보완하면 옮김** | 커밋 전에 층1·층2 | 제출 때 커밋 범위만 대조하고 Root 머지 전에 공식 통합 검사를 돌린다. 층1·층2 가 없다 | 고칠 곳: Root 머지 전 층1·층2. 층1 의 동결 대조는 골조 원본이 있어야 한다 | `master/work/wcommit.py:397`<br>`master/work/wcommit.py:425`<br>`master/task_queue/routes_wayfinder.py:99`<br>`master/wayfinder_checks.py:92` |
| 재시도 | **보완하면 옮김** | 고칠 수 있는 실패는 사유를 달아 같은 라운드에 다시 맡긴다 | 사람이 지적한 뒤 다음 사이클에만 다시 맡긴다 | 고칠 곳: 사이클 안 자동 재시도와 실패 사유 전달 | `master/task_queue/logic_lifecycle.py:220`<br>`master/task_queue/logic_claim.py:178`<br>`master/wayfinder_review.py:150`<br>`master/wayfinder_dispatch.py:514` |
| 취소 | **보완하면 옮김** | 조각을 취소하면 원격 실행도 멈춘다 | 실행 중 중단 신호가 늘 거짓이고 배정 상태에 취소가 없다 | 고칠 곳: 배정 취소 상태와 원격 중단 신호 연결 | `master/task_queue/logic_lifecycle.py:424`<br>`master/work/runner.py:1338`<br>`master/work/runner.py:1332`<br>`master/issue_lock.py:614` |
| 통합 | **보완하면 옮김** | 전부 머지하고 공식 통합 검사, 바뀐 파일 회귀 검사, 정적 검사를 한 번 돌린다 | 노드마다 머지하고 공식 통합 검사만 돌린다 | 고칠 곳: 바뀐 파일 회귀 검사와 정적 검사를 검수 검사에 연결 | `master/work/review.py:1782`<br>`master/work/review.py:1655`<br>`master/work/followup.py:530`<br>`master/wayfinder_review.py:163`<br>`master/wayfinder_checks.py:92`<br>`master/wayfinder_branches.py:232` |
| 사람 승인 | **보완하면 옮김** | 라운드 전진과 최종 마감에서 승인받는다 | 노드 검수와 사이클 마감에서 승인받는다 | 고칠 곳: 노드 묶음 승인. 지금은 노드 수만큼 승인이 는다 | `master/work/review.py:1820`<br>`master/work/review.py:1234`<br>`master/wayfinder_review.py:118`<br>`master/wayfinder_dispatch.py:548` |

「티켓 분산에 층1·층2 가 없다」는 `master/wayfinder_dispatch.py`, `wayfinder_review.py`, `wayfinder_branches.py`, `wayfinder_checks.py`, `task_queue/routes_wayfinder.py` 에서 layer1·layer2·wcommit·pystatic·scope_check 를 검색해 0건으로 확인했다. 티켓 경로의 교차 계열 리뷰는 사이클 마감 뒤에 돈다(`track_cycle_nodes`). 머지를 막는 검사가 아니다.

## 5. 세 안의 득실

| 안 | 얻는 것 | 잃는 것 |
|---|---|---|
| 이관함 | 브랜치, 재시도, 취소, 통합, 검사, 승인의 중복 판정 6가지가 하나가 된다 | 골조 게이트가 사라진다. 게임 8곳, AXCluster 7곳을 보완해야 한다. 조각마다 티켓·명세·승인이 생긴다 |
| 일부만 공유 | 취소 신호와 통합 검사 2가지가 하나가 된다. 티켓 작업도 도중에 멈출 수 있고 회귀·정적 검사를 받는다 | 재시도, 브랜치, 승인은 두 벌로 남는다 |
| 그대로 둠 | 바꿀 것이 없고 두 경로의 게이트가 그대로다 | 중복 6가지가 남는다. 티켓 작업은 도중에 멈출 수 없다 |

## 6. 추천 이유

- **게임 — 그대로 둠.** 못 옮김이 1칸이라 이관함은 제외된다. 일부 공유는 게임 티켓 분산이 열린 뒤(#1007)에야 쓸 곳이 생긴다. 그때 다시 본다.
- **AXCluster — 일부만 공유.** 못 옮김이 1칸이라 이관함은 제외된다. 취소와 통합 검사는 골조 쪽에 이미 있는 것을 티켓 쪽에 연결하는 일이고, 정본 7단계와 게이트를 건드리지 않는다. 재시도는 사이클 끝에 사람이 정한다는 #1068 결정이 있어 공유 대상에서 뺐다.

**결론을 바꿀 수 있는 결정 하나:** AXCluster 에서 골조 게이트를 「승인된 명세와 태스크」로 대신해도 된다고 정하면 등록 칸이 보완으로 바뀐다. 그러면 이관함을 다시 비교할 수 있다. 이 리포트는 네 게이트 유지를 전제로 했다.

## 7. 참고와 한계

- 실제 기록: AXCluster 큐의 골조 work 는 32건(머지 13, 취소 11, 반려 8)이고 마지막 등록은 2026-11-01 이다. 잠금 장부에 남은 티켓 분산 사이클은 #1008 한 건이다. 게임 큐는 마운트 밖이라 세지 않았다.
- 코드를 읽어 판정했다. 보완에 드는 작업량, 속도, 비용은 재지 않았다.
- 후속 후보: `master/work/skeleton_gate.py` 머리말이 폐기된 통합자 구조를 아직 설명한다. 고치지 않았다.

## 8. 검사

- K1 근거 위치, K2 대조표 18칸, K3 추천 규칙. 스크립트는 저장소 밖 `/home/sim/ax-scratch/1373` 에 있다.
- 틀린 입력(없는 줄, 빈 칸, 못 옮김이 있는데 이관함 추천)에서 각각 종료 코드 1 을 확인했다.

최종 결과는 Redmine 마감 노트.

## 부록 — 검사용 데이터

```json evidence
[{"path":"master/work/register.py","line":444,"text":"def register_work("},{"path":"master/work/infer.py","line":624,"text":"_DC.python_skeleton_gate(paths, base, want)"},{"path":"master/work/decompose.py","line":392,"text":"def python_skeleton_gate("},{"path":"master/wayfinder_dispatch.py","line":58,"text":"def plan_problem("},{"path":"master/work/subbranch.py","line":81,"text":"def create("},{"path":"master/wayfinder_branches.py","line":115,"text":"def ensure_root("},{"path":"master/wayfinder_branches.py","line":127,"text":"def ensure_child("},{"path":"master/wayfinder_dispatch.py","line":331,"text":"branches = GitBranches(project.checkout)"},{"path":"master/wayfinder_project.py","line":65,"text":"if not cfg.requester_is_master:"},{"path":"master/wayfinder_project.py","line":70,"text":"if not checkout:"},{"path":"master/work/infer.py","line":1519,"text":"facts, reserved = _WR.available(facts)"},{"path":"master/work/infer.py","line":1618,"text":"while more and not state[\"stop\"]"},{"path":"master/wayfinder_dispatch.py","line":176,"text":"free, _ = worker_reservation.split(facts"},{"path":"master/wayfinder_dispatch.py","line":344,"text":"checked[\"waiting\"].append({\"id\": node[\"id\"], \"why\": free[\"why\"]})"},{"path":"master/work/infer.py","line":1118,"text":"_LN.run_chain("},{"path":"master/work/infer.py","line":1089,"text":"runner.run_worker(f, tid"},{"path":"master/work/runner.py","line":776,"text":"SESSION1_MODES = ("},{"path":"master/wayfinder_dispatch.py","line":293,"text":"if worker_mode not in runner.SESSION1_MODES:"},{"path":"master/work/runner.py","line":1316,"text":"def run_node_ticket("},{"path":"master/work/wcommit.py","line":397,"text":"l1 = layer1.check("},{"path":"master/work/wcommit.py","line":425,"text":"verdict = verifier(c.files)"},{"path":"master/task_queue/routes_wayfinder.py","line":99,"text":"span = issue_span.verify_span("},{"path":"master/wayfinder_checks.py","line":92,"text":"def declared_check("},{"path":"master/work/followup.py","line":516,"text":"return local_build_fn(project="},{"path":"master/work/followup.py","line":530,"text":"return code_build_fn("},{"path":"master/task_queue/logic_lifecycle.py","line":220,"text":"if result == \"revise\":"},{"path":"master/task_queue/logic_claim.py","line":178,"text":"in (\"pending\", \"needs_revision\")"},{"path":"master/wayfinder_review.py","line":150,"text":"def _rework("},{"path":"master/wayfinder_dispatch.py","line":514,"text":"def _cycle_next("},{"path":"master/task_queue/logic_lifecycle.py","line":424,"text":"def cancel_task("},{"path":"master/work/runner.py","line":1338,"text":"stop=lambda: False"},{"path":"master/work/runner.py","line":1332,"text":"cancelled=lambda: False"},{"path":"master/issue_lock.py","line":614,"text":"required = {None: (NODE_RUNNING,)"},{"path":"master/work/review.py","line":1655,"text":"def advance_work("},{"path":"master/work/review.py","line":1782,"text":"integ = integrate_durables(tree"},{"path":"master/wayfinder_review.py","line":163,"text":"def _merge_and_note("},{"path":"master/wayfinder_branches.py","line":232,"text":"def promote_to_main("},{"path":"master/work/review.py","line":1820,"text":"if not confirm:"},{"path":"master/work/review.py","line":1234,"text":"def finalize_work("},{"path":"master/wayfinder_review.py","line":118,"text":"if not why.strip() or not user_answer.strip():"},{"path":"master/wayfinder_dispatch.py","line":548,"text":"def _cycle_close("}]
```

```json matrix
[{"kind":"게임","stage":"등록","verdict":"못 옮김","evidence":["master/work/register.py:444","master/work/infer.py:624","master/wayfinder_dispatch.py:58"],"need":"깨지는 제약: 정본 ②③(.33 이 골조를 작업 브랜치에 커밋)과 네 검사 게이트 중 골조 게이트. 티켓에 골조를 되살리면 #1008(웨이파인더를 골조 경로에 태우지 않는다)과 부딪힌다"},{"kind":"게임","stage":"브랜치","verdict":"보완하면 옮김","evidence":["master/work/subbranch.py:81","master/wayfinder_dispatch.py:331","master/wayfinder_project.py:70"],"need":"고칠 곳: 요청자 저장소에서 브랜치를 만드는 .33 표면(#1007)"},{"kind":"게임","stage":"워커 선택","verdict":"보완하면 옮김","evidence":["master/work/infer.py:1519","master/work/infer.py:1618","master/wayfinder_dispatch.py:176","master/wayfinder_dispatch.py:344"],"need":"고칠 곳: 발주 안에서 대기 노드를 이어 배정하는 반복"},{"kind":"게임","stage":"실행","verdict":"보완하면 옮김","evidence":["master/work/infer.py:1118","master/work/infer.py:1089","master/work/runner.py:776","master/wayfinder_dispatch.py:293","master/work/runner.py:1316"],"need":"고칠 곳: lane 방식(정본 ⑤의 제미나이·로컬 LLM) 실행 경로"},{"kind":"게임","stage":"검증","verdict":"보완하면 옮김","evidence":["master/work/wcommit.py:397","master/work/wcommit.py:425","master/work/followup.py:516","master/task_queue/routes_wayfinder.py:99","master/wayfinder_checks.py:92"],"need":"고칠 곳: Root 머지 전 층1·층2 와 요청자 PC 언리얼 빌드. 층1 의 동결 대조는 골조 원본이 있어야 한다"},{"kind":"게임","stage":"재시도","verdict":"보완하면 옮김","evidence":["master/task_queue/logic_lifecycle.py:220","master/task_queue/logic_claim.py:178","master/wayfinder_review.py:150","master/wayfinder_dispatch.py:514"],"need":"고칠 곳: 사이클 안 자동 재시도와 실패 사유 전달"},{"kind":"게임","stage":"취소","verdict":"보완하면 옮김","evidence":["master/task_queue/logic_lifecycle.py:424","master/work/runner.py:1338","master/work/runner.py:1332","master/issue_lock.py:614"],"need":"고칠 곳: 배정 취소 상태와 원격 중단 신호 연결"},{"kind":"게임","stage":"통합","verdict":"보완하면 옮김","evidence":["master/work/review.py:1782","master/work/review.py:1655","master/work/followup.py:516","master/wayfinder_project.py:65","master/wayfinder_review.py:163"],"need":"고칠 곳: .33 검수 표면(#1007)과 묶음 머지(정본 ⑦ 「전부 머지하고 한 번 검사」)"},{"kind":"게임","stage":"사람 승인","verdict":"보완하면 옮김","evidence":["master/work/review.py:1820","master/work/review.py:1234","master/wayfinder_review.py:118","master/wayfinder_dispatch.py:548","master/wayfinder_project.py:65"],"need":"고칠 곳: .33 승인 표면(#1007)과 노드 묶음 승인(지금은 노드 수만큼 승인이 는다)"},{"kind":"AXCluster","stage":"등록","verdict":"못 옮김","evidence":["master/work/register.py:444","master/work/infer.py:624","master/work/decompose.py:392","master/wayfinder_dispatch.py:58"],"need":"깨지는 제약: 네 검사 게이트 중 골조 게이트가 사라진다. 티켓에 골조를 되살리면 #1008 과 부딪힌다"},{"kind":"AXCluster","stage":"브랜치","verdict":"그대로 옮김","evidence":["master/work/subbranch.py:81","master/wayfinder_branches.py:115","master/wayfinder_branches.py:127"],"need":""},{"kind":"AXCluster","stage":"워커 선택","verdict":"보완하면 옮김","evidence":["master/work/infer.py:1519","master/work/infer.py:1618","master/wayfinder_dispatch.py:176","master/wayfinder_dispatch.py:344"],"need":"고칠 곳: 발주 안에서 대기 노드를 이어 배정하는 반복"},{"kind":"AXCluster","stage":"실행","verdict":"보완하면 옮김","evidence":["master/work/infer.py:1118","master/work/infer.py:1089","master/work/runner.py:776","master/wayfinder_dispatch.py:293","master/work/runner.py:1316"],"need":"고칠 곳: lane 방식 실행 경로"},{"kind":"AXCluster","stage":"검증","verdict":"보완하면 옮김","evidence":["master/work/wcommit.py:397","master/work/wcommit.py:425","master/task_queue/routes_wayfinder.py:99","master/wayfinder_checks.py:92"],"need":"고칠 곳: Root 머지 전 층1·층2. 층1 의 동결 대조는 골조 원본이 있어야 한다"},{"kind":"AXCluster","stage":"재시도","verdict":"보완하면 옮김","evidence":["master/task_queue/logic_lifecycle.py:220","master/task_queue/logic_claim.py:178","master/wayfinder_review.py:150","master/wayfinder_dispatch.py:514"],"need":"고칠 곳: 사이클 안 자동 재시도와 실패 사유 전달"},{"kind":"AXCluster","stage":"취소","verdict":"보완하면 옮김","evidence":["master/task_queue/logic_lifecycle.py:424","master/work/runner.py:1338","master/work/runner.py:1332","master/issue_lock.py:614"],"need":"고칠 곳: 배정 취소 상태와 원격 중단 신호 연결"},{"kind":"AXCluster","stage":"통합","verdict":"보완하면 옮김","evidence":["master/work/review.py:1782","master/work/review.py:1655","master/work/followup.py:530","master/wayfinder_review.py:163","master/wayfinder_checks.py:92","master/wayfinder_branches.py:232"],"need":"고칠 곳: 바뀐 파일 회귀 검사와 정적 검사를 검수 검사에 연결"},{"kind":"AXCluster","stage":"사람 승인","verdict":"보완하면 옮김","evidence":["master/work/review.py:1820","master/work/review.py:1234","master/wayfinder_review.py:118","master/wayfinder_dispatch.py:548"],"need":"고칠 곳: 노드 묶음 승인. 지금은 노드 수만큼 승인이 는다"}]
```

```json decision
{"options":["이관함","일부만 공유","그대로 둠"],"recommend":{"게임":"그대로 둠","AXCluster":"일부만 공유"},"sentence":"게임은 그대로 두고, AXCluster 는 취소 신호와 통합 검사만 두 경로가 함께 쓰게 한다"}
```
