# #1109 주말 코드베이스 건강도 검사

Root #1097의 작업 노드다. 시작 응답은 `ok=true`, `branch=issue/1109`, `repo=/home/sim/ax-cluster/.ax-issues/1109`, `start_rev=967db88be9b2c96c8934060189401df1fe2421dc`, `lock=acquired`, `author.family=codex`였다. 운영 체크아웃은 `main`을 유지했다.

사용자는 「마운트된 프로젝트만 수정없이 검사만 진행하여 기록하는거지?」라고 범위를 확인했다. 실행 시점의 마운트 프로젝트 하나를 읽기 전용으로 검사하고, 진단 저장소·실행 상태·사용량·로그에 기록하도록 확정했다. 주말 배치에서는 격리 임시 디렉터리의 Codex 읽기 전용 판정을 선택했다. 최초 적용·검증 대상은 AXCluster다.

## 구현과 커밋

- `6b67e82` T1. 대상 리비전과 파일 목록을 고정하고 진단 DB의 완료 파일을 제외해 미완료 범위를 재개한다. 첫 회차는 최근 한 주를, 후속 회차는 마지막 완료 리비전 이후 변경을 본다.
- `8ef4d92` T2·T3. 실행당 최대 3파일·상용 LLM 시도 6회, 파일별 진단 저장을 연결했다. 주말 배치는 Codex만 사용해 파일당 최대 한 번 시도한다. 토요일 02시 KST 이후 기존 `ax-batch`의 조건을 따르며, `--force`로 이 조건을 건너뛰지 않는다. 미완료 상태는 `health_batch.json`에 보존하고, 전체 범위를 완료했을 때 주간 마커를 쓴다.
- #938 리서치 파일 4개는 사용자 승인으로 stash `b60442d4a4042037d02c91d816599f9a407c36b4`에 보관했다. 추적 2개·미추적 2개의 Git blob 해시가 보관 전과 일치했다.

## 검사와 운영 관측

| 명령 또는 근거 | 결과 |
|---|---|
| `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B master/test_batch.py` | rc 0, 93/93. T1의 첫 실행은 531행 `SyntaxError: '(' was never closed`로 rc 1이었다. `check_result_tool` 기록 후 `plan_start_tool`의 `resume` 판정에 따라 수정했고 실패 장부를 닫았다. |
| 동일 환경의 `python -B -m unittest master.test_health_check master.test_diagnostic_store` | rc 0, 31/31. |
| 동일 환경의 `python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v` | 샌드박스 해제, rc 0, 235/235, 29.863초. |
| `python -B -m pyflakes`로 변경 Python 파일 6개 검사, `git diff --check` | 둘 다 rc 0. |
| 작업 트리 코드의 `python -B -m master.batch.run plan` 및 `status` | 둘 다 rc 0. 실제 마운트 AXCluster에 `weekly_health`와 대상 102개 및 `시각 미달 — 0시 < 2시` 표시. |
| `systemctl show ax-batch.service`와 journal | `TimeoutStartUSec=15min`. 기존 main의 00:12:24 회차는 00:27:24 KST에 `start operation timed out. Terminating.`으로 종료됐다. 새 코드 미배포 시점의 관측이다. |

사용자 승인 뒤 일시 중지 게이트를 HTTP로 확인했다. 첫 시도는 지문 계산에서 `AttributeError: module 'hashlib' has no attribute 'file_digest'`로 rc 1이었고, 모델 호출과 진단 쓰기 전이었다. 사용자 승인 뒤 SHA-256 스트리밍 계산으로 바꿔 작업 트리의 `master.batch.health.execute_local`만 실행했다. 정규 타이머 발동과 다른 배치는 실행하지 않았다.

- 실행 `weekly-health-900dd336e04c42e1b30176bd6149d41e`는 rc 0이었다. 기준 `e065e8eab2816d5a0b3c32acfbe19238b38823f7`, 검사 리비전 `967db88be9b2c96c8934060189401df1fe2421dc`, 규칙 `hc1:35ff500152f9bef2`였다.
- 대상 102개 중 `client/runtime/client_mcp.py`, `client/runtime/session1_conductor.py`, `master/agy_models.py` 3개를 읽기 전용 Codex 3회로 검사했다. 모델 처리 시간은 50.7초, 44.0초, 17.0초였다. SQLite 시도 1~3의 상태는 각각 `success`, 실패 0개, 잔여 99개, 범위 완료 `false`였다. 진단은 판정 확인을 의미하며 지적의 정확성은 별도 검토 대상이다.
- 검사 전후 Git HEAD, 작업 트리 상태, BM25와 컨텍스트 지문이 일치했다. 개발 완료 체크리스트 C1~C5에 근거를 기록했다.

세션 로그는 `~/.codex/sessions/2026/12/04/rollout-2026-12-04T23-57-29-01a2418f-718b-74e3-8df5-81f1dd4c1f28.jsonl`이다.

최종 결과는 Redmine 마감 노트.
