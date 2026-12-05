# 277 — #1168 검색 경고 실패 격리와 티켓 경로 추출 수정

2026-12-05 · Codex · 로컬 서브 에이전트로 구현하고 마스터에서 차이와 검사를 대조했다.

## 범위와 승인

- 사용자 요청 「그럼 버그로 묶어서 등록해서 해당 이슈 먼저 수정해」. R660~R672에서 지적 10건을 골라 운영 코드 3경로와 테스트 2건으로 묶었다.
- 검색 경고에 대한 사용자 선택 「1」은 #1131 계약 복원이다. 결과·순서를 유지하며 경고 실패를 알린다. #1166 동명 클래스와 #1167 일반 오입력 중단 정책은 별도 일감이다.
- 사용자 「진행해」 뒤 로컬 서브 에이전트 「1」과 재검사 없는 국소 개선 「1」을 선택했고 「응!」으로 플랜과 착수에 동의했다.
- `issue_start_tool` 응답 `ok: true`, `repo: "/home/sim/ax-cluster/.ax-issues/1168"`, `branch: "issue/1168"`, `start_rev: "637c51ec2bff6bafec591a7578bff01601129bfe"`, `lock: "acquired"`, `author.family: "codex"`.
- Codex 세션 파일은 `rollout-2026-12-05T22-43-13-01a24671-cd68-7282-9dee-10027935ee91.jsonl`이다.

## 변경

- `8253f72` T1~T3. MCP·웹 검색이 같은 경고 처리 함수를 호출한다. 건강도 모듈 임포트·조회 예외의 전문은 로그에 남기고 응답에는 빈 경고 목록과 경로 없는 `health_warnings_error`를 넣는다.
- 티켓 대상 칸에서 플레이스홀더가 들어간 경로 토큰 전체를 제외한다. 다른 정상 Python·C++ 경로와 기존 확정 H 경고 매핑은 유지한다.
- 플랜 재제안 테스트는 같은 `say`에서 `note` 변경과 생략을 따로 검사한다. SQLite 형제 비교 테스트는 트랜잭션을 끝낸 뒤 연결을 닫고 삽입 예외에도 연결 종료를 보장한다.

## 검증

- 고치기 전 `.venv/bin/python -B -`로 대역 검색기와 인메모리 SQLite에 실패를 주입했다(rc 0). MCP 두 경우 모두 `ok=False hits=0`, 웹에서는 `ImportError`와 `RuntimeError`가 전파됐다. 티켓 결과는 `['a.py', 'pkg/ok.py']`, 플랜 입력은 진단 3회·서로 다른 note 1종, SQLite는 `OperationalError: no such table: classes; explicit_close=False`였다.
- 같은 조건으로 수정 후 재실행했다(rc 0). MCP와 웹 모두 검색 결과 2건·순서를 유지했다. 각각 빈 경고 목록과 `ImportError: 저장된 진단을 읽지 못했다` 또는 `RuntimeError: 저장된 진단을 읽지 못했다`를 반환했다. 티켓 결과는 `['pkg/ok.py']`, 플랜 테스트는 단정 7/7·진단 4회·서로 다른 note 3종, SQLite 삽입 예외에서는 `explicit_close=True`였다.
- worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m unittest master.test_health_check.SearchWarningTests` rc 0, 10/10. 전체 건강도 검사 42/42. `/home/sim/ax-cluster/.venv/bin/python -B master/test_plan_proposal.py` rc 0, 74/74. 집중 검사 중 변경 범위 밖 `master/projects/workshop_check.py:1`의 기존 이스케이프 문자열 경고가 표시됐다.
- 변경한 다섯 Python 파일에 `master.work.pystatic.run_static`을 기준 리비전 `637c51e`와 대조해 실행했다(rc 0). pyflakes 차단 0, 임포트 차단 0·환경 0, mypy 차단 0·노트 11.
- worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v` rc 0, `Ran 236 tests in 39.480s / OK`, 실패 0건. `git diff --check` rc 0.
- 실패 주입은 운영 데이터나 실제 모델을 사용하지 않았다. 실제 운영에서 경고 모듈 실패를 강제로 유발하는 검사는 수행하지 않았다.

최종 결과는 Redmine 마감 노트.
