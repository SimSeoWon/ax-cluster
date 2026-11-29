# 236 — #1070 웨이파인더 사이클 마감 뒤 브랜치 정리

## 왜

#1008 사이클 1 마감(2026-11-29 16:38, Root 3259c4e → main dbeb023) 뒤 `wayfinder/1008/*` 가 Gitea·워커 로컬·원격추적
캐시에 그대로 남았다(사용자 지적). `cycle_decide(close)` 는 push → 사이클 closed → 운영 main ff 에서 끝났고,
분산 작업 정리(`master/work/cleanup.py`)는 `^(attempt|task)/` 만 대상이라 `wayfinder/*` 는 후보가 아니었다.
#1068 이 work 를 참조해 따로 만들면서 정리를 옮기지 않은 것이 원인이다(분류: 버그).

재현(17:29): Gitea 3(root·n1063·n1064) · `.43` 로컬 1 + 원격추적 1 · `.2` 로컬 1 + 원격추적 3 · `.33` 0.

## 결정

- 규칙 그대로: main 도달 가능만 지운다 · 워커 체크아웃은 임시 저장소 · 삭제는 서버가 SSH 로.
- 시점은 사이클 close 직후. 사이클이 closed 면 next·재배정이 거절되므로 Root 를 지워도 흐름을 막지 않는다
  (필요하면 `ensure_root` 가 main 에서 다시 만든다).
- 워커는 그 프로젝트의 등록 워커 전부 — 배정되지 않은 `.2` 에도 다른 노드의 원격추적이 남아 있었다.
- 구현은 웨이파인더 쪽에 둔다(#1068 의 work 비의존 결정). work 정리 코드는 바꾸지 않았다.

## 변경

| 파일 | 내용 |
|---|---|
| `master/wayfinder_branches.py` | `is_ours`(Root 잎·사이클 자식·옛 `n<N>` 만) · `Pruned` · `prune_remote` — base 도달 가능만 `--force-with-lease=<ref>:<tip>` 로 원격 삭제, 도달 불가·규약 밖은 이유와 함께 남김, 기본 미리보기 · CLI `prune <R>` |
| `master/wayfinder_dispatch.py` | `prune_targets`(등록 워커 전부, dispatch 가용성 무관) · `prune_worker`(SSH `fetch --prune` → 도달 가능·비체크아웃 로컬만 `branch -D`, `--format` 미사용) · `prune_cycle`(Gitea → 워커) · `prune_note` · `cycle_decide(close)` 배선(미리보기 `cleanup` 목록 · confirm 뒤 정리+Root 노트 · 실패는 마감 유지 · 대역 branches 면 워커 SSH·노트 생략) · CLI `python -m master.wayfinder_dispatch prune <R> [--confirm] [--note]` |
| `master/projects/mcp_server.py` | `wayfinder_cycle_tool` 설명 |

## 실측에서 잡은 것

첫 실물 미리보기(쓰기 0)가 `.43` 의 n1063 을 「main 에 병합되지 않았다」로 보였다. `.43` 은 마감 뒤 fetch 를 안 해서
자기 `origin/main` 이 dbeb023 이전이었다. 적용은 fetch 를 먼저 하니 맞게 판정하지만 미리보기가 틀린 목록을 보이면
승인 근거가 흔들린다 → 미리보기 판정은 마스터 저장소 기준(`GitBranches.reachable`)으로 바꿨다. 단위 검사는 그 전부터
통과했다 — 대역은 이 경우를 몰랐다.

## 검증

- test_wayfinder_branches 35/35 · test_wayfinder 299/299 · test_mcp_servers 87/87 · test_wayfinder_checks 15/15 ·
  test_integration_coverage OK · pyflakes 0(대상 파일) · 공식 통합 Ran 225 OK 실패 0.
- 실물(C3): 드라이런 목록 → 사용자 승인 → `prune 1008 --confirm --note` rc0. 독립 재측정 17:39:50 — Gitea `wayfinder/*` 0 ·
  `.43`·`.2`·`.33` `branch -a` 에 wayfinder 0 · 세 tip 모두 origin/main 도달 가능(잃은 커밋 0). Root #1008 노트 남김.
- [주의] `test_wayfinder.py:313`·`:360` 의 pyflakes 미사용 변수 경고 2건은 시작 리비전에도 있다 — 범위 밖.
- 관찰(범위 밖): `.43`·`.2` 에 `remotes/origin/issue/900` 원격추적이 남아 있다 — Gitea 에 그 브랜치가 있는지는 재지 않았다.

## 남은 것

- 다음 사이클 close 가 이 경로를 처음으로 자동으로 탄다(이번 실물은 수동 CLI).
- #1071 · #1072 는 별건.

최종 결과는 Redmine #1070 마감 노트.
