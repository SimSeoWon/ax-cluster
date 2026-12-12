# 309 — AXCluster Python 정적 건강도 선별 (#1209)

## 범위와 승인

- 웨이파인더 Root #1192의 P1. 사용자는 「단독 처리하자」로 실행 방식을 정했고, 플랜 질문에는 「1」로 T1~T5의 등록과 구현·검증·마감을 승인했다.
- `issue_start_tool` 응답은 `repo=/home/sim/ax-cluster/.ax-issues/1209`, `branch=issue/1209`, `start_rev=7865852a6fd2532c4a45d7b207dcc9eda14219eb`, `lock=acquired`다.
- 대상은 기존 주간 목록의 AXCluster Python 파일이다. 전체·클래스 범위, C++ 선별, 상세 검사 개편은 후속 범위다. 운영 `batch.weekly_health`는 비활성이다.

## 동작

기준 리비전에서 저장소 전체의 참조와 import 관계를 읽고 목록에 들어온 Python 파일만 채점한다. 코드 양, 주석 처리 코드·할 일 표지, 레거시, 의존성, 팬인에 강도와 근거를 남긴다. 외부 규약 메서드와 동적 `getattr` 디스패치를 레거시 후보에서 제외한다. LLM 호출은 0회다.

수동 명령은 `AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -m master.health_check screen AXCluster`다. 진단 결과는 `diagnostics.db`에서 `hc-static:1` 규칙 버전으로 읽으며 기존 `/health-check`에서 파일별 근거와 함께 표시한다. 수동 실행은 주간 목록을 소비하지 않는다. 배치는 저장이 끝난 파일을 목록에서 제거하고 파싱 실패분을 남긴다. 기존 상세 검사와 H 번호는 별도 규칙 버전에서 조회한다.

## 실측

리포트 308의 기준 리비전 `4b9c28f74b8abc7cf88f6030c54b5ea57e3f8840`에서 실제 Git 객체를 읽어 `master.health_check.static_scores`로 운영 Python 310개를 채점했다. 점수 합계 내림차순과 경로명 순으로 정렬했다. 결과는 rc 0, 상위 62개에서 기존 LLM 의심 **6/6**, 상위 10개 동점 **0건**이다. 이 비교는 LLM 의심과의 일치이며, 사람 확정 기록에 대한 재현율은 확인하지 않았다.

| 기존 LLM 의심 파일 | 순위 |
|---|---:|
| `master/task_queue/server.py` | 2 |
| `client/runtime/client_mcp.py` | 52 |
| `master/issue_flow.py` | 24 |
| `master/projects/mcp_server.py` | 5 |
| `master/webui/app.py` | 13 |
| `master/issue_infra.py` | 32 |

징후가 산출된 파일은 코드 양 42, 주석 0, 레거시 14, 의존성 37, 코어 가중 33개였다. 주석 신호는 회귀 표본에서 따로 검증했다.

## 검사

모든 명령은 #1209 worktree의 승인된 Python으로 실행했고, AX 프로젝트 루트는 `/home/sim/ax-cluster`로 지정했다.

| 명령 | 결과 |
|---|---|
| `python -B -m unittest -q master.test_health_check.StaticScoreTests` | 최초 rc 1. 주석 표지 중복 계산(2.5 ≠ 2)과 검사용 레거시 호출 누락(1.0 ≠ 0.6666666666666666). `plan_start`가 `resume` 반환. 수정 후 rc 0, 3/3. |
| `python -B -m unittest -q master.test_health_check.StaticCommandTests` | rc 0, 1/1. 정식 CLI가 주간 대상만 기록하며 대기 목록 바이트 동일. |
| `python -B -m master.sweep --only health_check health_page batch` | rc 0, 3파일. 형식 A·B 92/92, unittest 54/54. |
| `python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v` | rc 0, 271/271. |
| `master.work.pystatic.run_static` | rc 0. pyflakes 7파일·import 4모듈·mypy 7파일에서 차단 0. |
| `python -B -m master.sweep` | rc 0, 272파일. 형식 A·B 14421/14421, unittest 818/818, 실패 파일 0. |

## 세션 근거

- 세션 기록 `2026/12/12/rollout-2026-12-12T19-24-37-01a269c8-8076-7062-83fc-67156c3d0927.jsonl`
- 운영 주말 배치 첫 회차는 활성화 결정 뒤 실측한다.
- 최종 결과는 Redmine #1209 마감 노트.
