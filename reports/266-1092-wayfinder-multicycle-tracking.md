# 266 — #1092 웨이파인더 다중 사이클 마감 추적

[Redmine #1092](http://192.168.0.57:8080/issues/1092) · 2026-12-05 KST · Codex

## 사용자 결정과 작업 위치

- 「우선순위 높은것부터 진행하자」는 열린 버그·개선 목록에서 우선순위가 「높음」인 #1092부터 진행하라는 지시로 해석했다.
- 인터뷰의 「1」로 모든 검수 통과 범위의 추적과 동일 노드의 사이클별 등록을 확정했다. 이어 「진행해」와 선택지 「1」로 로컬 서브 에이전트 수행 및 T1~T4 플랜 착수를 승인했다. 선택형 코드 건강도 검사는 생략하고 정적·회귀·공식 통합 검사를 실행했다.
- `issue_start_tool(1092)` 응답은 `ok: true`, `repo: "/home/sim/ax-cluster/.ax-issues/1092"`, `checkout: "/home/sim/ax-cluster"`, `branch: "issue/1092"`, `already: false`, `lock: "acquired"`, `start_rev: "6ec73669432795ccc6a872bd518b0682ed849435"`였다. 실제 편집과 검사는 응답의 `repo`에서 수행했다.
- 구현 커밋은 `5f4c68a62a229bb2698c45e134cb3646c32d6ff4`다.

## 재현과 변경

`main`의 `6ec7366`에서 `.venv/bin/python -B -`로 기존 `_MergeBranches` 대역, 실제 `cycle_decide(next/close)`, 임시 `issue_lock`·`issue_track`을 실행했다(rc 0). 서로 다른 노드와 같은 노드 재통과에서 모두 r2만 등록·연결됐고, `r1_authors=None`, `r2_authors=['claude']`였다.

- `master/issue_lock.py`에서 최종 사이클까지 검수 기록을 사이클 번호와 노드 번호 순으로 읽는다. 같은 노드의 이전 기록도 각 사이클에 남는다.
- `master/wayfinder_dispatch.py`의 최종 마감에서 각 기록을 `issue_track.register`로 등록한 직후 `issue_link.link_round`로 연결한다. 노드별 실제 작성 계열과 해시를 전달하고 응답과 Root 노트에서 사이클을 구분한다.
- 회귀 검사 두 건은 기존 브랜치 대역으로 마감 흐름을 실행하고 실제 임시 리뷰 큐와 추적 장부에서 각 해시의 `queued` 상태와 작성 계열을 검증한다. 같은 노드의 r1은 라운드 1 `codex`, r2는 라운드 2 `claude`로 관측했다. 운영 Root의 실제 마감 관측은 이번 검사 범위 밖이다.

## 검사 기록

공통 cwd는 일감 worktree, 프로젝트 루트는 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`, 해석기는 `/home/sim/ax-cluster/.venv/bin/python -B`다.

| 검사 | 결과 |
|---|---|
| `-m master.test_issue_lock` | rc 0 · 104/104 |
| `-m master.test_issue_track` | rc 0 · 111/111 |
| `-m master.test_issue_link` | rc 0 · 40/40 |
| `test_distributed_review_1050` · `test_close_tracks_previous_cycles_1092` · `test_cycle_track_guard_1071` 직접 호출 | rc 0 · 45/45 |
| `master.work.pystatic.run_static(".", 시작 리비전, 변경 Python 파일 4개)` | rc 0 · pyflakes·import·mypy 차단 0 · import 환경 오류 0 |
| `sh /tmp/ax-1092-checks.sh` → `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` | 재실행 rc 0 · `Ran 236 tests in 32.166s`, `OK` · 웨이파인더 392/392, 브랜치 35/35, 검사 15/15, 흐름 페이지 29/29 |
| `git diff --check` | rc 0 |

공식 통합 첫 실행은 rc 1이었다. `master/test_wayfinder.py`의 `#1071 close 순서 — push → 이 사이클 노드 추적 등록(authors=[family]) → link`와 `#1071 추적 등록 결과도 Root 노트에`가 기존 r2 단일 등록을 전제로 실패했다(`FAIL test_wayfinder: 390/392 통과`). 실패 장부의 재개 판정 뒤 두 단정을 r1·r2 등록·연결 순서와 두 사이클의 Root 노트 표시를 검사하도록 수정했다. 공식 통합 재실행 rc 0으로 같은 실패 장부를 닫았다.

세션 파일 `~/.codex/sessions/2026/12/05/rollout-2026-12-05T16-51-58-01a24530-3aa8-7f12-a3cc-21ba5a825d54.jsonl`.

최종 결과는 Redmine 마감 노트
