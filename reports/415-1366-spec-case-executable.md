# 415 — 스펙 케이스 명령의 실행 가능성 검사 (#1366)

## 왜
#1321 마감(2026-12-23)에서 완료 조건 K1~K6 명령이 `${PY} -B …` 였다. 스펙 기록 검사(`spec_cases.check`)는 형식만 봐서 통과했고,
마감 관문(`case_run.default_runner` — /bin/sh · 일감 worktree · ax-projects 서비스 환경)이 처음 실행할 때 6개 모두 rc 127 이었다.
완료 조건 절을 승인 받아 다시 써야 했다(사용자 「스펙 문서에서 문제가 발생하는 건 처음」).

## 무엇을 했나
- `spec_cases.check(content, *, executable=False)` — 켜면 케이스마다 실행하지 않고 본다:
  - 명령 안에서 대입(`NAME=`·`export`·`for NAME in`·`read NAME`)되지 않은 변수 참조 거절. 허용 HOME·PATH·USER·LOGNAME·PWD·SHELL·LANG·TMPDIR·특수 변수, 작은따옴표 안은 보지 않는다.
  - 셸 예약어·내장이 아닌 프로그램: 절대 경로는 실행 가능한 파일, 이름은 검사 프로세스 PATH(`shutil.which`). 상대 경로는 일감이 만들 파일이라 통과.
- `runs_cases(project)` — `requester: master`(마스터가 케이스를 돌리는 프로젝트)면 켠다. 판정 실패는 꺼짐(형식 검사만).
- 배선: `interview.write_spec` · `interview_ledger.ask`(스펙 본문·경량 선택) · `spec_rewrite.rewrite` 가 인자를 받고, MCP 세 도구와 8101 대행(ask·spec)이 넘긴다. 다른 프로젝트·`.33` 은 그대로.
- PATH 기준이 맞는 이유: 검사와 마감 관문 모두 ax-projects 서비스 안에서 돈다. 그 PATH 에 `python` 은 없고 `python3` 만 있다 — 케이스에 `python` 을 쓰면 기록 때 거절된다.

## 실측
- E2E(`master.mcp_call spec_cases_tool`, 일감 코드 MCP 서버): K1 「대입되지 않은 변수 $PY」 · K2 「찾을 수 없는 프로그램 python, /nonexistent/python」 · K3 관례 명령은 케이스 검사를 지나 「승인 기록이 없다」(본문 무변경).
- test_spec_cases 62/62(새 20건).

## 남은 것
- 이미 기록된 스펙은 다시 검사하지 않는다(범위 밖). 마감 관문에서 드러나면 지금처럼 `spec_cases_tool`.

최종 결과는 Redmine 마감 노트.
