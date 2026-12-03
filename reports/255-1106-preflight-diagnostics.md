# #1106 플랜 제안 때 기존 건강도 진단 보이기

Root #1097 의 노드다. 사용자 결정은 넷이다. 파일 내용과 규칙이 그대로면 이전 진단도 유효로 본다, 플랜을 제안할 때 보인다, 두 제안 경로의 공용 함수에 붙인다, 마스터 단독으로 마감까지 진행한다(「1」).

`issue_start_tool` 응답: `repo=/home/sim/ax-cluster/.ax-issues/1106`, `start_rev=d8a149e`, 작성 계열 claude.

## 착수 전 실측

`d8a149e` 에서 저장된 대상 5개를 조회하니 모두 stale 이었다. 5개 파일은 검사 리비전 `bba3872` 이후 하나도 바뀌지 않았다. `diagnostic_store.lookup` 이 리비전 정확 일치를 요구했기 때문이다. 최근 7일 main 커밋은 208건이었다.

## 구현

- `888225e` T1. `lookup(..., same_content=)` 이 참이면 리비전이 달라도 그 파일의 결과를 쓴다. 규칙 버전은 늘 같아야 한다. 인자를 비운 호출은 종전과 같다.
- `2daa4b9` T2. `health_check.preflight` 가 플랜 대상 칸의 기존 `.py` 를 골라 Git blob 으로 내용을 비교하고, 진단 요약과 검사가 필요한 파일·명령을 돌려준다. 규칙 파일이 없는 프로젝트는 None.
- `06081d4` T3. `plan_proposal.propose` 응답에 `diagnostics` 를 싣는다. 조회 실패는 `error` 로 보이고 제안은 진행된다.
- `1f012c1` T4. `ax-plan` 스킬과 `master/README.md`.

## 검사

- test_diagnostic_store 6/6 · test_health_check 19/19 · test_plan_proposal 46/46 · test_plan_tools 107/107 · test_client_mcp 397/397 · test_tagging 306/306 · test_skill_conventions 54/54 · test_mcp_servers rc 0
- 공식 통합 검사 235/235, rc 0. 정적 검사 차단 0(pyflakes 8파일 · import 5모듈 · mypy 8파일). `git diff --check` rc 0.
- 운영 진단 기록을 읽은 제안 1회(worktree 코드, Redmine 노트 쓰기만 대역): 대상 3개 중 2개 진단 있음(의심 6), `master/plan_proposal.py` 1개만 검사 질문에 포함.

첫 조회 실측은 `AX_PROJECTS_ROOT` 없이 실행해 `ConfigError` 로 실패했다. 보고하고 사용자 승인 뒤 다시 실행했다. 안내 명령에는 이 변수를 넣었다.

## 한계

- 대상 칸에 경로로 적힌 `.py` 만 본다. 파일 이름만 적거나 디렉터리로 적은 대상은 조회하지 않는다.
- 파일 간 중복 지적은 검사 당시 기준이다. 응답의 `note` 로 알린다.
- 실제 LLM 검사는 이번에 돌리지 않았다. 검사 뒤 재조회는 LLM 대역으로 확인했다.

최종 결과는 Redmine 마감 노트.
