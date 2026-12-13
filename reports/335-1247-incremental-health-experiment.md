# 335 — #1247 Python 계단식 선별 비교 실험

웨이파인더 Root #1224. 설계 #1244, 현행 기준선 #1245, 그래프 재사용 검증 #1246을 사용했다. 사용자는 마스터 단독, 실험 프로세스 메모리 안의 재사용, 상용 LLM 0회를 선택했다. 작업 위치는 `/home/sim/ax-cluster/.ax-issues/1247`, 브랜치는 `issue/1247`, 시작 SHA는 `789b0a89c316d6648fb42180451e30e74a7a31de`다. `issue_start_tool`은 `ok=true, lock=acquired, already=false`를 반환했다.

## 실험

`master.health_experiment`는 동일 프로세스에서 Git blob과 추출 규칙 버전으로 AST, 참조 및 import 구문을 재사용한다. 삭제 파일은 현재 리비전 집계에서 빠진다. 전체 import와 최상위 import는 현재 리비전 경로 기준으로 다시 해석한다. S3는 현행 판정기를 사용하고, S4는 동일한 팬아웃 및 최상위 순환 규칙을 적용한다.

Tier 1은 텍스트 크기·들여쓰기와 변경 빈도를 사용한다. 덧대기 추세는 신규 파일 유보 기간을 두고 보조 경고로 사용한다. Tier 2는 장함수와 클래스의 연결된 메서드 그룹 및 상태 쓰기를 살핀다. 실험 고지는 S3 후보, 최상위 순환, Tier 2 구조 지적을 합친다. 팬아웃만 높은 경우도 비교 가능한 S4 데이터로 남긴다. 운영 배치, 진단 DB, 플랜 사전 고지 및 기존 그래프에 실험을 연결하지 않았다.

```sh
AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B \
  -m master.health_experiment --repo . --config-root /home/sim/ax-cluster/AXCluster \
  f7d41d2 789b0a89c316
```

종료 코드 0. `f7d41d2d41c3abe5b27386dc6a60a27d41b61579`에서 시작해 `789b0a89c316d6648fb42180451e30e74a7a31de`를 같은 프로세스에서 차례로 측정했다. 두 리비전 사이 실제 Python 경로 변경은 11건이며, 추가 4건과 수정 7건이다.

| 관측 | 최초 수집 | 증분 회차 |
|---|---:|---:|
| 운영 Python | 319 | 323 |
| 현행 AST 호출 | 5,826 | 5,926 |
| 실험 AST 호출 | 593 | 11 |
| 파싱 생략 운영 파일 | 0/319 | 316/323 (97.83%) |
| 실험 시간 | 12.951초 | 2.905초 |
| 현행 정적 의심 | 98/319 | 100/323 |
| 실험 고지 | 55/319 | 55/323 (17.03%) |
| S3·S4 결과 차이 / 미검사 파일 | 0 / 0 | 0 / 0 |

실험 시간은 Git 입력 및 이력 조회를 포함한다. 현행 채점 시간은 AST 계측을 포함한 채점 구간만 28.183초와 25.186초다. 계측 경계가 달라 직접 배율은 계산하지 않았다.

증분 파싱 생략 70% 이상과 S3·S4 동등성은 충족했다. 고지율 10% 이하는 미달이다. 분리 뒤 `server.py`와 대형 `projects/mcp_server.py`는 구조 고지 대상에서 빠졌고, `WebUI.__call__` 316줄은 장함수로 검출했다. `ContextIndex`의 기존 최상위 순환 표지는 유지했다. 통제된 클래스 대조쌍은 회귀 검사에서 구분했다. 운영 다중 책임 클래스의 변별률은 미판정이다.

## 검사 및 세션 근거

| 검사 | 결과 |
|---|---|
| `python -B -m unittest master.test_health_experiment master.test_health_check master.test_pyparse` | 최초 60건 중 오류 1건. 다중 책임 클래스 예제가 Tier 1의 크기 기준 미달이었다. 예제 보강 후 rc0, 60/60 |
| `python -B master/test_health_experiment.py` | 최초 `ModuleNotFoundError: No module named 'master'`. 저장소의 직접 실행 규약에 맞춰 import 경로를 추가한 뒤 rc0, 4/4 |
| `python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v` | 최초 rc1, `test_test_runnable`이 같은 누락을 확인. 수정본 rc0, 272/272 |
| `AX_PROJECTS_ROOT=/home/sim/ax-cluster python -B -m master.sweep` | 최초 rc1, 신규 검사 파일의 같은 import 오류 1건. 수정본 rc0, 273파일, 형식 A·B 14485/14485, unittest 830/830, 실패 파일 0 |
| `master.work.pystatic.run_static` | rc0, pyflakes 4파일·import 3모듈·mypy 4파일, 차단 0. 최종 pyflakes 및 `git diff --check` rc0 |

최초 `git log` 조회는 형식 인자 인용 누락으로 `fatal: ambiguous argument '%s'`(rc128), 인용을 고쳐 재조회 rc0. 공식 검사 등록 파일은 사용자 「1」 승인 뒤 한 항목만 추가했다. 이번 「1」은 리포트 추가 및 일감 브랜치 커밋 승인으로 기록했다. Redmine의 실측·검사 노트는 되읽었다.

세션 `rollout-2026-12-13T22-41-31-01a26fa3-1f41-7e92-8a18-2e53e0030209.jsonl`. 이 리포트는 실험 및 검증 시점까지 기록한다. 최종 결과는 Redmine 마감 노트.
