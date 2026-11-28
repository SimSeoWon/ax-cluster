# 231 — #1066 웨이파인더 노드 발주 codex 의 `.git` 읽기 전용 (샌드박스 해제)

## 무엇이 깨졌나

#1062(P5) 2차 실발주(2026-11-28 23:11)에서 `.43` 워커 codex 가 노드 지시문대로 `git fetch origin` 을 돌렸고
`error: cannot open '.git/FETCH_HEAD': Read-only file system`(rc 255)로 멈췄다. 커밋·push·제출 0.

## 실측 (.43 `/home/sim/trunk/AXCluster`, LLM 없이 `codex sandbox`)

| 조건 | 작업 폴더 파일 쓰기 | `.git` 쓰기 | `git fetch` |
|---|---|---|---|
| `-P :workspace` (파견과 같은 `workspace-write`) | O | Read-only | rc 255 |
| 위 + `writable_roots=["<checkout>/.git"]` | — | Read-only | rc 255 |
| `-P :danger-full-access` | O | O | rc 0 |
| 일반 SSH(샌드박스 밖) | O | O | rc 0 |

codex `workspace-write` 는 작업 폴더를 쓰기로 열면서 그 안의 `.git` 을 따로 읽기 전용으로 다시 묶는다.
`writable_roots` 로도 풀리지 않는다 — 샌드박스를 켠 채로 codex 가 git 을 쓰는 방법은 없다.

## 결정과 변경

사용자 결정(2026-11-28): 「걍 다 쓰기 가능하게 풀어」. **노드 티켓 실행의 codex 만** `-s danger-full-access` 로 띄운다.

- `master/work/runner.py` `agent_command` — `node_assignment_id` 가 있으면 `danger-full-access`(network·agy writable_roots·windows.sandbox 손잡이 불필요)
- `client/runtime/session1_conductor.py` `build_argv` — `node_issue_id` 가 있으면 같은 값(Windows 세션1)
- 지시문(codex 가 fetch·브랜치·커밋·push·제출을 직접)은 그대로
- 일반 조각 파견은 `workspace-write` 유지

## 버린 경로 — 왜 처음에 그렇게 갔나

처음 스펙은 「git 은 마스터 SSH, codex 는 파일만」이었다(`runner.py` 의 「git 은 워커의 LLM 이 만지지 않는다」
원칙과 `wcommit` 재사용). 착수·브랜치 준비·커밋·push·제출·복귀 사슬(`work/node_cycle.py`)과 서버 착수·제출 함수
분리(`wayfinder_node.py`)까지 만들고 검사도 통과했지만, **사용자가 바란 것은 즉시 쓰기 가능하게 푸는 것**이었다.
`.git` 이 설정으로 안 풀린다는 사실을 착수 전에 재지 않고 옛 원칙을 근거로 우회 설계를 먼저 제안한 것이 잘못이다.
그 코드는 커밋하지 않고 되돌렸다(패치는 마스터 scratchpad 에만).

## 검사

- `test_runner` 466/466 (노드 Linux 명령·Windows argv = danger-full-access · 일반 파견 workspace-write)
- `test_client_bundle` 673/673 · `test_residency` 204/204 · `test_wayfinder` 268/268 · `test_orchestration_control` 30/30
- 공식 통합 `tests/integration` rc 0

## 남은 것

- 실물: #1062 재발주에서 `.43`·`.2` 가 fetch·커밋·push·제출까지 가는지.
- [주의] 노드 발주 codex 는 이제 워커 디스크 전체에 쓸 수 있다 — 지시문·티켓이 범위를 정한다.
- #1067(`.2` 검색 rc 1 오중단)은 별건. 노드 지시문에 `SELF_REPO_NOTE`(「A search that finds no matches is not a failure.」)가 빠져 있다는 단서가 있다.

최종 결과는 Redmine #1066 마감 노트.
