# 233 — #1068 웨이파인더 분산 git 사이클 (Root 원격 브랜치·자식 브랜치·요청자 검수·Root 머지·사이클 판정)

## 왜

#1062(P5) 3차 실발주(2026-11-29 00:02)는 두 워커 병렬·착수·제출·검수까지 돌았지만 git 이 분산 작업 사이클을 따르지 않았다.
Root 원격 브랜치가 없었고, 자식 브랜치가 main 에서 출발했으며, 워커 체크리스트가 공식 통합 검사를 시켰다(워커 환경에서 못 돎).
검수 통과는 머지 없이 티켓만 닫았고, 사이클·마감 개념이 없었다. 노드 커밋은 리뷰 큐에 오르지 않았다(C6 판정 불가).

사용자 정본(2026-11-29): Root 원격 브랜치 → 티켓 인터뷰 → 워커 지시 → 워커는 Root 에서 자식 원격 브랜치 → 완료 시 요청자에게 전달
→ 요청자 검수·Root 머지 → 원격 작업 모두 완료 체크 = 1사이클 → 마감/다음 사이클 결정(미흡 내용은 티켓, 전진한 Root 에서 새 자식).

## 결정

- 기존 분산 작업(work)의 기제(base 브랜치·서버가 서브 브랜치 생성·advance·improve·finalize)를 **참조해 별도로** 만든다.
  사용자: work 는 코드 작성·Redmine 의존이 심해 웨이파인더까지 넣으면 손쓸 수 없다. 나중에 브랜치 처리를 공통 기능으로 뺀다.
- 브랜치 처리는 work·Redmine·일감 잠금을 import 하지 않는 독립 모듈 — 나중에 분산작업이 import 만 하면 쓰이게.
- 브랜치 ref 는 서버가 만들고 커밋·push 는 워커 codex(#1066 유지). Root → main 은 사이클 마감 때 사람 승인.

## 변경

| 파일 | 내용 |
|---|---|
| `master/wayfinder_branches.py` (신규) | `wayfinder/<R>/root` · `wayfinder/<R>/r<k>/n<N>` · ensure_root/ensure_child(멱등·덮어쓰지 않음) · 임시 worktree 시험 머지(`--no-ff`)·검사·confirm 일 때만 non-force push · promote_to_main · CLI |
| `master/wayfinder_checks.py` (신규) | 요청자 검수 검사 = 시험 머지 트리에서 공식 통합(운영 AX_PROJECTS_ROOT) |
| `master/issue_lock.py` | 배정에 cycle·child_branch·child_base · Root 사이클 상태 `wayfinder_cycles`(읽기는 파일 생성 0, 사이클 단조) |
| `master/task_queue/server.py` | 노드 착수는 배정의 자식·기준만 사용(없거나 저장소에 없으면 409) — main 기준·옛 브랜치 이어쓰기 폐기 |
| `master/wayfinder_dispatch.py` | 발주가 Root·이번 사이클 자식 생성 뒤 예약 · 마감된 사이클·같은 사이클 재배정 거절 · 검수 pass 미리보기=시험 머지+검사, confirm=통과일 때만 Root push · rework=지적 노트 · cycle_status/cycle_decide(status·next·close) |
| `master/projects/mcp_server.py` | `wayfinder_cycle_tool` · review 설명 갱신 |
| `master/work/runner.py`·`client/runtime/session1_conductor.py` | 노드 지시문: 서버가 만든 자식으로 전환 · 검수 검사는 요청자 몫 · 변경 요약 제출 |
| `master/skills/ax-wayfinder/SKILL.md` | §3-6 사이클 흐름 |

## 검사

- test_wayfinder_branches 24/24(실물 bare 저장소) · test_issue_lock 87/87 · test_wayfinder 283/283 · test_tagging 306/306 ·
  test_runner 475/475 · test_mcp_servers 87/87(도구 68종) · test_skill_conventions 54/54 · 공식 통합 Ran 224 OK.

## 사고 — 검사가 운영 Gitea 에 push 했다

T2 중간에 test_wayfinder 의 발주 검사가 브랜치 대역 없이 `dispatch_cycle` 을 불러, 기본 `GitBranches()` 가 운영 origin 에
`wayfinder/500/root` · `wayfinder/500/r1/n1001` · `wayfinder/500/r1/n1002`(전부 b8ae9f0, 고유 커밋 0)를 만들었다.
막은 것: `dispatch_cycle` 은 대역 워커(`workers` 주입)인데 `branches` 대역이 없으면 실행·push 없이 거절한다(검사로 고정).
세 브랜치 삭제는 사용자 승인 대기(파괴적 git 연산 규칙).

## 남은 것

- 마감 뒤 실물(C6): `python -m master.wayfinder_branches root 1008 --confirm` → `merge 1008 wayfinder/1008/n1063 --confirm` ·
  `n1064` 같은 방식 → Root 에 두 커밋 · 공식 통합.
- 나중: 분산작업(work)이 브랜치 처리를 import 해 공용화.

최종 결과는 Redmine #1068 마감 노트.
