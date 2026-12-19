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


E2E = "- K1 [E2E] 커밋 차단 · 경로: 배선된 PreToolUse 훅 · 입력: 승인 없는 git commit · 기대: deny · 명령: git -C /tmp/r commit --allow-empty -m x"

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
    check("명령·기대 파싱", got[0].command.startswith("git -C") and got[0].expect == "deny", str(got[0]))
except SC.CaseError as e:
    check("올바른 케이스 통과", False, str(e))
check("수준 영문 표기 허용", refused(E2E.replace("[E2E]", "[e2e]")) == "", refused(E2E.replace("[E2E]", "[e2e]")))
check("들여쓴 하위 줄은 케이스가 아니다", refused(E2E + "\n  - 참고: 메모") == "", refused(E2E + "\n  - 참고: 메모"))

print(f"{'OK' if FAIL == 0 else 'FAIL'} test_spec_cases: {PASS}/{PASS + FAIL} 통과")
sys.exit(1 if FAIL else 0)
