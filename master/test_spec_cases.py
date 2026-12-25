"""완료 조건 실측 케이스 판정(`#1333`) — #1331 형 완료 조건은 거절되고, E2E 를 대역으로 채우면 거절되는가.

실행: .venv/bin/python master/test_spec_cases.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import spec_cases as SC              # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def spec(done: str) -> str:
    return ("## 문제·맥락\n\n왜\n\n## 초반 분류\n\n수정\n\n## 관측 결과\n\n화면\n\n"
            f"## 범위·비범위\n\n안 함\n\n## 완료 조건\n\n{done}\n\n## 열린 결정\n\n없음")


def refused(done: str) -> str:
    try:
        SC.check(spec(done))
    except SC.CaseError as e:
        return str(e)
    return ""


E2E = ("- K1 [E2E] 커밋 차단 · 경로: PreToolUse → master/client/workshop/hooks/pre_tool_guard.py · 입력: 승인 없는 git commit · "
       "기대: deny · 명령: python master/client/workshop/hooks/pre_tool_guard.py --source claude < k1.json")

# #1331 의 실제 완료 조건 — 수준·명령이 없다
w = refused("- C1 금지 명령 실행 시 훅이 차단하거나 승인 창을 띄운다(test_pre_tool_guard + 실물 1회)\n"
            "- C2 마스터 Claude·Codex 에 훅이 배선된다(master-local --check OK)")
check("#1331 형 완료 조건 거절", "수준" in w, w)
check("완료 조건 비면 거절", "케이스가 없다" in refused("검사"), refused("검사"))
check("수준 없는 줄 거절", "수준" in refused(E2E + "\n- C2 그냥 문장"), refused(E2E + "\n- C2 그냥 문장"))

# 대역 표지 — 이름이 거절문에 나온다
for cmd, mark in (("master-local --check", "--check"), ("python master/test_pre_tool_guard.py", "test_*.py"),
                  ("python -m unittest x", "unittest"), ("python -m master.sweep", "master.sweep")):
    w = refused(f"- K2 [E2E] 훅 · 경로: 훅 · 입력: 커밋 · 기대: deny · 명령: {cmd}")
    check(f"E2E 대역 거절 — {mark}", "대역" in w and mark in w, w)

check("E2E 경로·입력 없음 거절", "경로" in refused("- K1 [E2E] 훅 · 기대: deny · 명령: git commit"),
      refused("- K1 [E2E] 훅 · 기대: deny · 명령: git commit"))
check("단위만 있으면 거절(E2E 없음)",
      "E2E 케이스가 없다" in refused("- K1 [단위] 판정 · 기대: deny · 명령: python master/test_x.py"),
      refused("- K1 [단위] 판정 · 기대: deny · 명령: python master/test_x.py"))
check("명령 없음 거절", "명령" in refused("- K1 [E2E] 훅 · 경로: 훅 · 입력: 커밋 · 기대: deny"),
      refused("- K1 [E2E] 훅 · 경로: 훅 · 입력: 커밋 · 기대: deny"))

# 통과 — 단위는 대역 허용, E2E 는 실경로
ok = spec(E2E + "\n- K2 [단위] 판정 · 기대: 49/49 · 명령: python master/test_pre_tool_guard.py\n"
          "- K3 [통합] 실경로 상수 · 기대: OK · 명령: python -m master.x")
try:
    got = SC.check(ok)
    check("올바른 케이스 통과", [c.level for c in got] == ["E2E", "단위", "통합"], str(got))
    check("명령·기대 파싱", got[0].command.startswith("python master/client") and got[0].expect == "deny", str(got[0]))
except SC.CaseError as e:
    check("올바른 케이스 통과", False, str(e))
check("수준 영문 표기 허용", refused(E2E.replace("[E2E]", "[e2e]")) == "", refused(E2E.replace("[E2E]", "[e2e]")))
check("들여쓴 하위 줄은 케이스가 아니다", refused(E2E + "\n  - 참고: 메모") == "", refused(E2E + "\n  - 참고: 메모"))

# #1337 — 재현 P1·P2·P3·P4·P6
w = refused("- K1 [E2E] x · 경로: master/issue_flow.py · 입력: 없음 · 기대: 성공 · 명령: echo 성공")
check("#1337 echo 성공 E2E 거절(운영 경로 안 부름)", "운영 경로" in w, w)
w = refused("- K1 [E2E] x · 경로: 배선된 훅 · 입력: 없음 · 기대: 성공 · 명령: git commit")
check("#1337 경로 칸에 식별자 없음 거절", "운영 경로" in w, w)
w = refused(E2E + "\n1. 검증 안 된 완료 조건")
check("#1337 번호 목록 거절", "번호 목록" in w, w)
w = refused("  - K0 [단위] 들여쓴 조건 · 기대: ok · 명령: true\n" + E2E)
check("#1337 케이스 앞 들여쓴 줄 거절", "들여쓴" in w, w)
w = refused(E2E.replace("명령: python master/client/workshop/hooks/pre_tool_guard.py --source claude < k1.json", "명령: ``"))
check("#1337 백틱만 쓴 명령 거절", "빈 명령" in w, w)
w = refused(E2E + "\n- K1 [단위] 판정 · 기대: ok · 명령: true")
check("#1337 케이스 ID 중복 거절", "중복" in w, w)
check("#1337 주소 속 mockup 은 대역 아님",
      SC.proxy_marks("curl http://192.168.0.57:8103/api/v1/mockup-list") == [],
      str(SC.proxy_marks("curl http://192.168.0.57:8103/api/v1/mockup-list")))
check("#1337 단어 mock 은 대역", "mock" in SC.proxy_marks("python run.py --mock x"),
      str(SC.proxy_marks("python run.py --mock x")))
# 통과 — 모듈 표기 · 도구 이름 · URL
for path, cmd in (("master/spec_rewrite.py", "python -m master.spec_rewrite x"),
                  ("MCP spec_cases_tool → master/spec_cases.py", "python -m master.mcp_call spec_cases_tool --args-file a.json"),
                  ("http://192.168.0.57:8103/control/x", "curl -s http://192.168.0.57:8103/control/x")):
    w = refused(f"- K1 [E2E] x · 경로: {path} · 입력: a · 기대: ok · 명령: {cmd}")
    check(f"#1337 운영 경로 부르는 E2E 통과 — {path}", w == "", w)

# #1362 — 재현 ①②: 출력·읽기 명령 안의 경로 · 케이스 뒤 들여쓴 케이스 줄
for cmd in ("echo master/issue_flow.py ok", "cat master/issue_flow.py", "grep -n x master/issue_flow.py",
            "true && echo master/issue_flow.py", "X=1 printf '%s' master/issue_flow.py", "/bin/echo master/issue_flow.py",
            "out=$(echo master/issue_flow.py); test -n \"$out\""):
    w = refused(f"- K1 [E2E] x · 경로: master/issue_flow.py · 입력: a · 기대: ok · 명령: {cmd}")
    check(f"#1362 출력·읽기 명령 안의 경로는 부른 것 아님 — {cmd}", "운영 경로" in w, w)
for cmd in ("echo 준비 && python master/issue_flow.py", "out=$(python -m master.issue_flow x); [ -n \"$out\" ]",
            "AX_PROJECTS_ROOT=/x python master/issue_flow.py", "bash tests/e2e/a.sh master/issue_flow.py",
            "python run.py < master/issue_flow.py"):
    w = refused(f"- K1 [E2E] x · 경로: master/issue_flow.py · 입력: a · 기대: ok · 명령: {cmd}")
    check(f"#1362 실행하는 명령이 경로를 부르면 통과 — {cmd}", w == "", w)
w = refused("- K1 [E2E] x · 경로: /bin/echo · 입력: a · 기대: ok · 명령: /bin/echo hello")
check("#1362 경로가 프로그램 자체면 부른 것 — /bin/echo", w == "", w)
w = refused("- K1 [E2E] x · 경로: /bin/echo · 입력: a · 기대: ok · 명령: cat /bin/echo")
check("#1362 읽기 명령의 인자로만 나온 프로그램 경로는 부른 것 아님", "운영 경로" in w, w)
w = refused(E2E + "\n  - K2 [E2E] 숨은 케이스 · 경로: a/b.py · 입력: x · 기대: ok · 명령: echo 성공")
check("#1362 케이스 뒤 들여쓴 케이스 줄 거절", "들여쓴 케이스" in w, w)
w = refused(E2E + "\n\t* K2 (단위) 탭 들여쓰기 · 기대: ok · 명령: true")
check("#1362 탭으로 들여쓴 케이스 줄도 거절", "들여쓴 케이스" in w, w)
check("#1362 케이스 뒤 일반 메모는 그대로", refused(E2E + "\n  - K2 는 다음 일감에서") == "",
      refused(E2E + "\n  - K2 는 다음 일감에서"))

# #1366 — 실행 가능성(executable=True): 대입 없는 변수 · 찾을 수 없는 프로그램. 기본은 꺼짐
VENV = "/home/sim/ax-cluster/.venv/bin/python"


def refused_exec(cmd: str) -> str:
    try:
        SC.check(spec(f"- K1 [E2E] x · 경로: master/issue_flow.py · 입력: a · 기대: ok · 명령: {cmd}"), executable=True)
    except SC.CaseError as e:
        return str(e)
    return ""


w = refused_exec("${PY} -B master/issue_flow.py")
check("#1366 미정의 변수 거절", "대입되지 않은 변수 $PY" in w and "K1" in w, w)
check("#1366 기본(꺼짐)은 미정의 변수도 통과", refused("- K1 [E2E] x · 경로: master/issue_flow.py · 입력: a · 기대: ok · "
                                                 "명령: ${PY} -B master/issue_flow.py") == "")
for cmd, word in (("python master/issue_flow.py", "python"), ("/nonexistent/python master/issue_flow.py", "/nonexistent/python"),
                  ("true && nosuchprog_1366 master/issue_flow.py", "nosuchprog_1366")):
    w = refused_exec(cmd)
    check(f"#1366 찾을 수 없는 프로그램 거절 — {word}", "찾을 수 없는 프로그램" in w and word in w, w)
for cmd in (f"AX_PROJECTS_ROOT=/home/sim/ax-cluster {VENV} -m master.issue_flow x",
            f"for t in a b; do {VENV} -B master/issue_flow.py $t || exit 1; done",
            "bash tests/e2e/1366/k.sh master/issue_flow.py", "tests/e2e/1366/run.sh master/issue_flow.py",
            f"cd /tmp && {VENV} master/issue_flow.py | head -1",
            f"X=1; export Y=2; {VENV} master/issue_flow.py $X $Y $HOME \"$1\" $? '$NOPE'",
            f"out=$({VENV} -m master.issue_flow x); [ -n \"$out\" ]",
            f"if true; then {VENV} master/issue_flow.py; fi",
            f"read -r line < a.txt; {VENV} master/issue_flow.py $line"):
    w = refused_exec(cmd)
    check(f"#1366 실행 가능한 명령은 통과 — {cmd[:50]}", w == "", w)
check("#1366 undefined_vars 작은따옴표 안 무시", SC.undefined_vars("echo '$A' \"$B\"") == ["B"],
      str(SC.undefined_vars("echo '$A' \"$B\"")))
check("#1366 missing_programs 명령 치환 뒤 인자 조각 무시", SC.missing_programs("$(which python3) -c 1") == [],
      str(SC.missing_programs("$(which python3) -c 1")))

# #1366 — 켜는 자리: requester: master 프로젝트만 · 판정 실패는 꺼짐 · MCP·8101 호출부가 넘긴다
from unittest.mock import patch          # noqa: E402

with patch("master.issue_remote.requester_is_master", lambda name: name == "AXCluster"):
    check("#1366 runs_cases — requester: master 프로젝트만 켠다",
          SC.runs_cases("AXCluster") is True and SC.runs_cases("ModularStage") is False)
with patch("master.issue_remote.requester_is_master", side_effect=OSError("config")):
    check("#1366 runs_cases — 판정 실패는 꺼짐", SC.runs_cases("AXCluster") is False)
ROOT = Path(__file__).resolve().parent.parent
plan_src = (ROOT / "master/projects/mcp_tools/plan.py").read_text(encoding="utf-8")
routes_src = (ROOT / "master/task_queue/routes_issue_plan.py").read_text(encoding="utf-8")
check("#1366 MCP 세 도구(ask·spec_cases·spec)가 executable 을 넘긴다", plan_src.count("executable=SC.runs_cases()") == 3,
      str(plan_src.count("executable=SC.runs_cases()")))
check("#1366 8101 대행(ask·spec)이 프로젝트별로 넘긴다", routes_src.count("executable=spec_cases.runs_cases(p)") == 2,
      str(routes_src.count("executable=spec_cases.runs_cases(p)")))

# #1466 — 재기동 뒤에 다시 돌릴 케이스
def again(line: str) -> bool:
    return SC.parse(spec(line))[0].after_restart


_HEAD = "- K1 [E2E] x · 경로: master/mcp_call.py · 입력: a · 기대: ok · 명령: "
check("#1466 운영 서비스를 부르는 E2E 는 다시", again(_HEAD + "python -m master.mcp_call a_tool")
      and again(_HEAD + "curl -s http://localhost:8103/cluster"))
check("#1466 다른 E2E 는 다시 안 돈다", not again(_HEAD + "python tests/e2e/1/a.py"))
check("#1466 이름만 출력하는 명령은 세지 않는다", not again(_HEAD + "echo master.mcp_call; python tests/e2e/1/a.py"))
check("#1466 통합 케이스는 표시한 것만 다시", not again("- K1 [통합] x · 기대: ok · 명령: python -m master.mcp_call a_tool")
      and again("- K1 [통합] x · 기대: ok · 명령: python a.py · 재기동 뒤: 다시"))
_c = SC.parse(spec(_HEAD + "python a.py · 재기동 뒤: 다시"))[0]
check("[중요] #1466 표시가 명령에 섞이지 않는다", _c.command == "python a.py", _c.command)
w = refused(E2E + " · 재기동 뒤: 아니오")
check("#1466 「다시」 말고는 거절", "「다시」 만" in w, w)
for _t in (" · 재기동 뒤:", " · 재기동 뒤: ", " · 재기동 뒤 :"):
    w = refused(E2E + _t)
    check(f"[중요] #1511 값 없는 칸은 거절 — {_t!r}", "「다시」 만" in w, w)

print(f"{'OK' if FAIL == 0 else 'FAIL'} test_spec_cases: {PASS}/{PASS + FAIL} 통과")
sys.exit(1 if FAIL else 0)
