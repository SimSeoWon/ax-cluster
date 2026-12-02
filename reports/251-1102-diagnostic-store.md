# #1102 프로젝트별 진단 기록 저장·조회

사용자 「진행해」와 플랜 등록 질문에 대한 「응」에 따라 저장·조회만 구현했다. `issue_start_tool` 응답은 `repo=/home/sim/ax-cluster/.ax-issues/1102`, `start_rev=60bcfcaa821675c46d719b0a6aa7065c4024f5d2`, `lock=acquired`, `author.family=codex`였다. 설계 근거는 #1100·#1101 및 RAG `3ed03d9e6c42493db2f0f638203b1ec4`, `3b9f1e983c7948b2890016485440e71d`다.

- `ProjectPaths.diagnostic_db`는 트윈 루트의 `diagnostics.db`다. 저장 전에 조회하면 파일을 만들지 않는다. SQLite 연결 설정은 `sqlite_util`을 사용한다.
- 실행 ID는 리비전·규칙 버전·기준 리비전에 묶는다. 실행과 시도 번호로 재전송을 구분하고 같은 키에 다른 내용이 오면 거절한다. 판정, 실패, 제외 범위 및 시도 이력을 트랜잭션으로 기록한다.
- 조회는 지정한 리비전과 규칙 버전에서 실제 검사한 대상만 적용한다. 확인한 대상의 빈 발견 목록과 미검사 대상을 구분한다. 마지막 성공 기준은 실행의 최초 등록 순서와 시도 번호를 함께 사용해 오래된 실행의 재시도가 더 최근 실행의 성공 기준을 덮지 않도록 한다. 최초 결과가 늦게 도착하는 실행의 외부 순서는 후속 호출자가 정할 계약이다.
- 배치·착수·MCP/HTTP 호출자, 합성 Markdown과 색인 입력, 진단 응답 표시 경로는 이번 변경 파일에 포함되지 않는다.

집중 검사 `/home/sim/ax-cluster/.venv/bin/python -B -m unittest master.test_diagnostic_store -v` rc 0, 5/5. 실제 SQLite로 트윈 격리, 적용 상태, 부분·실패 이력, 동일 시도 동시 재전송과 늦은 재시도를 확인했다.

공식 통합 명령은 worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v`다. 첫 실행 rc 1. 병렬 결과 234개 중 `master/test_test_runnable.py`와 신규 `master/test_diagnostic_store.py`가 실패했고, unittest는 첫 실패까지 117개를 보고했다. 원문은 「8행 master import 앞에 sys.path.insert 가 없다」였다. 실패 장부에 변경 경로를 기록한 뒤 `plan_start`가 `resume`을 반환했다. 기존 직접 실행 방식에 맞춘 뒤 `/home/sim/ax-cluster/.venv/bin/python -B master/test_diagnostic_store.py` rc 0, 5/5.

세션 파일 `~/.codex/sessions/2026/12/03/rollout-2026-12-03T00-04-58-01a23749-9465-75c3-a68a-799606c7bf29.jsonl`.

같은 공식 통합 명령 재실행 rc 0, 병렬 검사 234개 실패 0(32.3초). 실패 장부 `check_result_tool` 응답 `closed=1, open=false`.

최종 결과는 Redmine 마감 노트.
