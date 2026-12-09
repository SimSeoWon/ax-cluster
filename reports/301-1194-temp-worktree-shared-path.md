# 301 — #1194 임시 worktree 를 .ax-worktrees 로 — 다른 유닛의 prune 이 사용 중 등록을 지우지 않게

> 일감 [#1194](http://192.168.0.57:8080/issues/1194) · 2026-12-10 · Claude · 분류 버그 · 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 범위를 좁힌 이유

#1194 는 #1193 C4 실측(12-09)에서 나온 잔재 판정 오류 두 갈래로 등록됐다. 12-10 세션에서 대조해 보니
① 격리 /tmp worktree 「지울 것 후보」 오판정과 ② 보류 `issue/N` 승격은 #1193 T5·T6(`cba6b21`)이 이미 고쳤고,
우선순위 제안은 #1193·#1195 로 동작 중이었다. 본문의 [가설] 하나만 남았다 — prune 이 남의 사용 중 등록을 지우는가.
사용자 결정(12-10): 닫지 않고 그 원인으로 범위를 좁혀 진행.

## 2. 원인 — 관측과 재현

- 같은 저장소(`/home/sim/ax-cluster` 밑)에 `/tmp` 격리 유닛(`ax-projects`·`ax-task-queue`, PrivateTmp=true)과
  비격리 유닛(`ax-indexer`·`ax-review-queue`·`ax-batch`)이 임시 worktree 를 만들고 `git worktree prune` 을 부른다.
  git 2.34 의 prune 은 유예 없이 「gitdir 없음」 등록을 지운다 — 상대의 /tmp 는 안 보이므로 사용 중 트리가 지워질 수 있다.
- 운영 관측: 11-15 22:41~46 `ax-batch`(pid 1113428)·`ax-indexer`(pid 1079981) 고정 트리 2개가 쓰는 도중 등록을 잃었다
  (「고정 트리 상태 확인 실패 rc=128」·「제거 실패 … 작업 폴더가 아닙니다」). 11-01 이후 고정 트리 590건 중 1건.
  prune 을 부른 프로세스는 로그로 특정하지 못했다. 피해: `check_writes` 쓰기 검사가 조용히 무력화.
- 재현(임시 클론): `unshare -rm` + tmpfs `/tmp` 에서 `git worktree prune -v` → 진짜 /tmp 트리 등록 삭제(rc=128),
  홈 밑 트리는 유지. 이 재현이 `test_temp_worktree` 의 C1 검사가 됐다.

## 3. 설계 판단

- 공유 경로는 스펙 초안의 `~/.cache/ax-worktrees` 가 아니라 **`/home/sim/ax-cluster/.ax-worktrees/`** 다 — 파급 측정에서
  `ax-projects`(ReadWritePaths=/home/sim/ax-cluster)·`ax-task-queue`(+ax-state)가 ProtectSystem=strict 라 `~/.cache` 에
  못 쓴다는 것이 나왔다. AX 루트 밑이면 유닛 파일 무변경(사용자 선택 1).
- 헬퍼 기준은 `AX_PROJECTS_ROOT` 가 아니라 코드 루트(`master/` 의 부모)다 — CLI(doc_sync)는 그 변수를 늘 주지 않는다.
  검사는 `AX_WORKTREE_BASE` 로 덮는다.

## 4. 바꾼 것

| 태스크 | 커밋 | 내용 |
|---|---|---|
| T1 | `28bb20f` | `master/temp_worktree.py`(`base_dir`·`mkdtemp`·`is_temp_worktree`) · `.gitignore` `/.ax-worktrees/` · `test_temp_worktree`(C1 재현) · checks.json 등록 |
| T2 | `46aef49` | `pinned_tree`·`wayfinder_branches` 시험 머지·`doc_sync/agy_lane` 사본이 헬퍼 경로 사용 |
| T3 | `63c9711` | `agy_trace._PINNED` 공유 경로 축약 · `session_provenance` 가 그 cwd 를 `tmp_ax` 로 · `leftovers` 가 마스터 `.ax-worktrees/` 항목을 「사람이 볼 것」 |

master 의 `worktree add` 중 /tmp 에 만드는 곳은 0이다(나머지: review·revise·revalidation 은 저장소 옆, issue_flow 는 `.ax-issues`).

## 5. 검사

- test_temp_worktree 4/4 · test_pinned_tree 4/4 · test_wayfinder_branches 35/35 · test_wayfinder 417/417 · test_doc_sync_agy 11/11 ·
  test_doc_sync_draft 17/17 · test_agy_trace 35/35 · test_session_provenance 12/12 · test_leftovers 11/11 · test_conductor_issue_handoff 7/7 ·
  test_usage_page 12/12 · test_integration_coverage 2/2.
- master.sweep(AX_PROJECTS_ROOT 지정) 270파일 14044/14044 · unittest 812/812 · 실패 0. 첫 실행은 변수 없이 돌려 test_sandbox 1건이
  「운영 루트를 모른다」로 실패 — 변수를 주고 다시 돌려 0.
- [주의] worktree 에 `.venv` 가 없어 첫 검사 명령이 경로 부재로 실패했다 — 운영 `.venv` 로 다시 돌렸다.

## 6. 비범위·후속

- PrivateTmp 해제 · prune 호출 제거 · 유닛 파일 변경 · 워커 쪽.
- `webui/usage_page.py` 의 `tmp_ax` 라벨 「레인 임시 디렉터리 (/tmp/ax-*)」는 이제 `.ax-worktrees` 도 센다 — 대상 밖이라 안 고쳤다(후속 후보).
- C4(마감 뒤 실측): 재기동 뒤 운영 로그의 고정 트리 생성 경로가 `.ax-worktrees/` 인지 — #1195 C4(실측 점유 → 새 세션 제안 ①) 실측을 겸한다.
