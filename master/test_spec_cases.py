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

print(f"{'OK' if FAIL == 0 else 'FAIL'} test_spec_cases: {PASS}/{PASS + FAIL} 통과")
sys.exit(1 if FAIL else 0)
