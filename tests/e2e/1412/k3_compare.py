"""`#1412` K3 — 티켓 없는 작업의 등록 · 파견 · 커밋 전 검사 · 개선 요청이 이 일감의 시작 커밋과 같은가.

시나리오는 `tests/e2e/1405/k3_compare.py` 에서 티켓 없는 것만 가져오고, 층1 · 층2 가 막는 경우를 더한다.
티켓 작업은 이 일감에서 일부러 바꾸므로 여기서 재지 않는다. 인자도 같다.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("k3_compare_1405", REPO / "tests/e2e/1405/k3_compare.py")
BEFORE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BEFORE)

K = BEFORE.K
RUNS = BEFORE.BEFORE.BEFORE
ALL = BEFORE.extra
K.BASELINE = "4956023414cb6f7cfc55716a6524d132b588a694"
K.MIN_SCENARIOS = 38


def writes(text: str):
    """a 파일에 `text` 를 쓰는 워커."""
    def agent(home, _cmd):
        (home / "pkg/a.py").write_text(text, encoding="utf-8")
        return "RESULT: DONE"
    return agent


def erase(home, _cmd) -> str:
    (home / "pkg/a.py").unlink()
    return "RESULT: DONE"


def extra(run) -> None:
    ALL(lambda name, body, **kw: None if name.startswith("티켓") else run(name, body, **kw))
    run("실행 — 구문 오류", lambda r: RUNS.executed(r, writes("def a(:\n")))
    run("실행 — 함수 삭제", lambda r: RUNS.executed(r, writes("X = 1\n")))
    run("실행 — 파일 삭제", lambda r: RUNS.executed(r, erase))


K.EXTRA = extra
K.ENTRY = __file__

if __name__ == "__main__":
    sys.exit(K.main())
