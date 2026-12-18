# 355 — #1095 웨이파인더 분산 사이클의 AXCluster 고정 제거 · Root 프로젝트 해석

일감: Redmine #1095 (마일스톤 9 — 개선·확장) · 2026-12-18 · 기존 기능 수정 · 전략 C0 기존 구조 유지

## 왜

웨이파인더 분산 사이클(발주·검수·Root 머지·사이클 마감·정리)이 `runner.SELF_PROJECT`("AXCluster")·Redmine 프로젝트 id 3·
`test_axcluster.py`·`OPS_REPO` 로 고정돼 있어 다른 등록 프로젝트의 Root 를 쓸 수 없었다. 그 고정은 #1039 T4(리포트 224)·
#1068(리포트 233)이 실증 대상 AXCluster 로 정한 것이고, 다른 프로젝트를 막으라는 사용자 결정은 없었다.

기준선(T1, 74454fa, 대역): preview 는 Root 와 무관하게 `config_of('AXCluster')` 만 불렀고, dispatch_cycle 은
마운트=OtherProj 면 「AXCluster가 마운트되어 있어야 한다」, Root project_id=77 이면 「AXCluster Redmine 프로젝트의 Root만
발주할 수 있다」로 거절했다(Redmine 쓰기 0).

## 사용자 결정 (착수 인터뷰 2026-12-18)

- 분류: 기존 기능 수정.
- 게임 Root(requester 가 .33)는 이번에 돌리지 않는다 — 검수는 요청자 몫(2026-11-29)이므로 마스터가 대신하지 않고
  「검수 주체가 마스터가 아니다(#1007)」로 거절. 실주행은 #1007.
- 비마운트 Root 는 거절(단일 마운트 §5.5.2).
- 마스터 작업 저장소는 `config.yaml` `master_workspace.checkout` 에 선언, 없으면 거절(색인 미러·bare 미사용).
- D1 키 모양: `master_workspace.checkout` · `wayfinder.checks: [{name, args}]`(`{python}` = 마스터 운영 venv python, cwd = 시험 머지 트리).
- 건강도 상세 검사는 건너뜀(정적 1차 의심만, 확정 진단 없음).

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| 4977d7d T2 | `projects/config.py` — `master_checkout`(절대 경로, #907 의 requester: master 전용 규칙 그대로)·`wayfinder_checks` 읽기·검증·to_yaml 왕복. 실제 4개 config 의 to_yaml 출력 변경 전후 sha256 동일 |
| 46fea48 T3 | 새 `wayfinder_project.py` — Root 일감 Redmine 프로젝트(숫자 → 식별자) → `redmine.project` 가 같은 등록 프로젝트 하나. 거절: 프로젝트 모름·식별자 못 읽음·일치 0/2개·비마운트·requester≠master·checkout 없음/git 아님·checks 없음. `redmine.project_identifier()` |
| 1234ac6 T4 | `wayfinder_dispatch` preview·dispatch_cycle·review·cycle_decide·prune_cycle 가 Root 프로젝트로 워커·준비 검사·cleanliness·GitBranches(checkout)·검수 검사·리뷰 트윈·운영 main 따라 세우기·정리 대상을 고른다. `wayfinder_checks.declared_check` |
| 1e36300 T5 | `task_queue/gates.py` `node_git(root_id)` — 배정 Root 프로젝트 저장소(거절이면 409·쓰기 0). routes_wayfinder start·submit |
| c6db97a T6 | `test_other_project_full_cycle_1095` — 실제 git·issue_lock·GitBranches 로 비-AXCluster 대역 전체 사이클 + 거절 3종 |

바꾸지 않은 것: `runner.SELF_PROJECT` 상수·#783 판정 · `issue_flow.REVIEW_PROJECT`(#907 AXCluster 전용 흐름) · 워커 배달물.
대역 branches 경로(검사)는 종전대로 `REVIEW_PROJECT`·`OPS_REPO` 를 기본으로 쓴다. `wayfinder_branches` CLI 는 `integration_check` 고정판 그대로.

## 함정

- 🔴 `AXCluster/config.yaml` 은 git 밖(마스터 로컬)이고 색인기가 수시로 `to_yaml` 로 다시 쓴다(작업 중에도 21:03 에 갱신됨).
  옛 코드의 to_yaml 은 `master_workspace` 를 `issue_worktree_root` 만으로 다시 써서 `checkout` 을 지운다 —
  그래서 실값 선언(`checkout: /home/sim/ax-cluster` · `wayfinder.checks` 공식 통합 한 벌)은 **배포(main ff·재기동) 뒤**에 넣는다.
  넣기 전까지 AXCluster Root 의 발주·검수·마감은 「master_workspace.checkout 이 없다」로 거절된다(쓰기 0).
- 이슈 응답의 `project_id` 는 숫자라 식별자 조회(`/projects/<id>.json`)가 한 번 더 든다. 실 Redmine `project_identifier(3)` = `ax-cluster` 확인.

## 검증

- test_projects 95/95 · test_wayfinder_project 18/18 · test_wayfinder 511/511 · test_wayfinder_branches 35/35 ·
  test_wayfinder_checks 18/18 · test_wayfinder_flow_page 29/29 · test_mcp_servers 113/113 · test_tagging 345/345
- 전수 `master.sweep` 278파일 14926/14926 · unittest 887/887 · 실패 0 · 공식 통합 rc 0
- C4(운영 MCP 실측)는 재기동·config 선언 뒤.

최종 결과는 Redmine 마감 노트.
