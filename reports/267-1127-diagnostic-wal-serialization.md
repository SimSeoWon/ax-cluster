# 267 — #1127 진단 DB의 동시 첫 기록

[Redmine #1127](http://192.168.0.57:8080/issues/1127) · 2026-12-05 KST · Codex

## 사용자 결정과 작업 위치

- 「다음 버그 수정하자」에 #1127을 제안했고, 사용자가 「응」으로 선택했다. 인터뷰에서 같은 시도와 서로 다른 시도의 동시 첫 기록을 검증하고, 진단 DB별 WAL 설정에 변경을 한정하기로 했다.
- 스펙 확정 뒤 「진행해」와 플랜 선택지 「1」로 T1~T3와 로컬 서브 에이전트 수행을 승인했다. 선택형 코드 건강도 재검사는 생략했다.
- `issue_start_tool(1127)` 응답은 `ok: true`, `repo: "/home/sim/ax-cluster/.ax-issues/1127"`, `checkout: "/home/sim/ax-cluster"`, `branch: "issue/1127"`, `already: false`, `lock: "acquired"`, `start_rev: "8ba5c596652ce97ef02114a9d9115e557dbf72d3"`였다. 편집과 구현 검사는 응답의 `repo`에서 진행했다.
- 구현 커밋은 `f8a7bba367ea93a61da4b37ba356141774f62ace`다.

## 현상과 수정

#1102에서 도입한 진단 저장 경로는 쓰기 연결마다 `sqlite_util.apply`로 WAL을 설정한다. #1114 전수 검사에서 새 DB의 동시 첫 기록이 `sqlite_util.py:34: OperationalError: database is locked`로 실패했다.

수정 전 `8ba5c59`에서 `.venv/bin/python -B -`로 새 임시 DB마다 세 스레드를 Barrier에서 동시에 풀었다. 동일 시도는 18/100회, 서로 다른 시도는 20/100회 실패했다. 같은 실험에서 `busy_timeout`을 WAL보다 먼저 설정했을 때도 각각 17/100회, 18/100회 실패했다. 파일 잠금으로 WAL 설정을 직렬화한 대조는 각각 0/100회였다.

`record`, `dismiss`, `mark`, `record_review`가 공통 쓰기 연결 경로를 사용한다. 진단 DB 옆 파일의 `flock`으로 WAL 설정을 직렬화하고 SQLite가 기존 쓰기 트랜잭션을 관리한다. 읽기 경로와 스키마, 공용 SQLite 헬퍼는 그대로 사용한다.

## 검사 기록

구현 검사의 cwd는 `/home/sim/ax-cluster/.ax-issues/1127`이다. 공식 통합·정적·관련 모듈 검사는 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`와 `/home/sim/ax-cluster/.venv/bin/python -B`를 사용했다.

| 검사 | 종료 코드와 관측 |
|---|---|
| 세 스레드 Barrier, 매회 새 DB, `python -B -` | rc 0 · `same: 0/100 failed; {}` 및 `distinct: 0/100 failed; {}` · 각각 저장 1건·3건, WAL |
| 세 프로세스의 신설 DB 동시 기록, `python -B -` | rc 0 · `process_exit=[0, 0, 0], saved=[True, True, True], attempts=3, journal=wal` |
| `-m unittest master.test_diagnostic_store -v` | rc 0 · 7/7 · 동시 저장, 읽기 시 파일 미생성, 초기 설정 예외 후 연결·잠금 정리와 재기록 |
| `-m master.test_sqlite_util` | rc 0 · 10/10 |
| `-m master.test_health_check`, `-m master.test_health_page` | 각각 rc 0 · 29/29, 5/5 |
| `master.work.pystatic.run_static(".", 시작 리비전, 변경 Python 파일 2개)` | rc 0 · pyflakes·import·mypy 차단 0 · import 환경 오류 0 |
| `sh /tmp/ax-1127-checks.sh` → `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` | rc 0 · `Ran 236 tests in 33.790s`, `OK` · 병렬 실패 0 |
| `git diff --check` | rc 0 |

동시 최초 쓰기 실증은 임시 진단 DB에서 수행했다. 운영 진단 DB의 최초 쓰기 경합은 미관측이다.

세션 파일 `~/.codex/sessions/2026/12/05/rollout-2026-12-05T16-51-58-01a24530-3aa8-7f12-a3cc-21ba5a825d54.jsonl`.

최종 결과는 Redmine 마감 노트
