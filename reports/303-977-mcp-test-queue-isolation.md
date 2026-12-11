# 303 — #977 MCP 서버 테스트의 임시 큐 격리

- 일감 [#977](http://192.168.0.57:8080/issues/977) · 2026-12-11 · 작성 Codex · 분류 버그
- 세션 `~/.codex/sessions/2026/12/11/rollout-2026-12-11T22-54-04-01a26561-e647-76f2-aced-0905778ea2ad.jsonl`
- `issue_start_tool` 응답 `ok=true`, `repo=/home/sim/ax-cluster/.ax-issues/977`, `branch=issue/977`, `start_rev=16e0624815b8d7ea85f35046924e9f06d3333da4`, `lock=acquired`. `done`과 `why` 필드는 없었다.

## 원인과 범위

`f78fef82`에서 도입한 `test_mcp_servers.py`의 모듈 전역 설정이 임시 큐를 `AX_TASK_QUEUE_ROOT`에 넣었다. `persistence.is_live_queue_root`는 환경변수와 같은 큐 루트를 라이브로 판정한다. 그 조건에서 등재 경로를 실행하면 `_read_redmine_config`가 마스터의 Redmine URL·키·프로젝트 해석자로 폴백할 수 있었다. 현재 검사의 등재 경로에서는 실제 이슈 생성이 관측되지 않았다. #973의 `f88d714`는 비동기 판정을 예약 시점에 고정했다.

수정 전 같은 임시 큐로 기존 `is_live_queue_root`를 직접 호출했다. 환경변수가 다른 임시 경로를 가리킬 때 `False`, 같은 임시 경로를 가리킬 때 `True`였다. 종료 코드 0이며 경로 판정만 실행했다. `test_rounds`와 `test_redmine_live_guard`의 동일 환경변수 사용은 의도적인 라이브·회귀 검사다.

사용자 「1. 테스트할 때  지금 마운트된 프로젝트가 아니라 정적으로 고정된 것이라는거지?」와 「아니면 기존에는 실제 프로덕션을 건드릴 수 있어서 그런걸까? 근데 마운트 안된 프로젝트라고 건들여도 되는건 아니잖아」에 따라 임시 레지스트리의 `AXCluster`는 테스트 값으로 유지하고, 운영 프로젝트 마운트와 무관한 격리를 확인했다.

## 변경과 검사

`c99fb52` (T1)에서 `master/test_mcp_servers.py` 한 곳을 바꿨다. 전역 임시 라이브 선언을 제거하고 stdio 큐 초기화에만 임시 경로를 주입한다. 실제 설정 폴백 함수가 동작하는 동안 Redmine 해석자 3개를 대역으로 두고 호출 0회를 단언한다. 기존 프로젝트·Gitea 임시 경로와 MCP 검사를 유지했다.

아래 명령은 일감 worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`와 운영 `.venv/bin/python`으로 실행했다.

| 검사 | 결과 |
|---|---|
| `git diff --check` | rc 0 |
| `-u -B -m master.test_mcp_servers` | 샌드박스 밖 rc 0, `통과 105 · 실패 0` · 새 격리 검사 3개 통과 |
| `-B -m master.test_redmine_live_guard` | rc 0, `OK test_redmine_live_guard: 17/17 통과` |
| `-B -m unittest discover -s tests/integration -p test_axcluster.py -f -v` | 샌드박스 밖 rc 0, `Ran 244 tests in 35.973s`, `OK` |
| `-B -m master.sweep` | 샌드박스 밖 rc 0, 270파일 · 형식 A·B 14081/14081 · unittest 812/812 · 실패 파일 0 · 58.0초 |

기본 샌드박스의 대상 검사와 스택 진단은 기존 `_strategy_paths`의 FastAPI `TestClient` 호출에서 대기했다. 스택은 `starlette.testclient`에서 AnyIO의 `run_sync_from_thread` 결과를 기다렸고 새 격리 검사 3개는 이미 통과했다. 기본 샌드박스의 두 프로세스는 중단(rc 130)했다. 같은 대상 검사는 샌드박스 밖에서 통과했다.

최종 결과는 Redmine 마감 노트.
