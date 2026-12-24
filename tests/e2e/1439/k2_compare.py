"""`#1439` K2 — 티켓 없는 작업과 게임 프로젝트의 등록 · 전진 · 메인 브랜치 적용이 이 일감의 시작 커밋과 같은가.

시나리오는 `tests/e2e/1422/k3_compare.py` 를 그대로 쓰고, 적용의 보기만 · 요청자가 따로 있는 게임 프로젝트를 더한다.
Redmine 은 메모리다. 인자도 같다.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("k3_compare_1422", REPO / "tests/e2e/1422/k3_compare.py")
BEFORE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BEFORE)

K = BEFORE.K
K.BASELINE = "de05cfd96624d9535dcfbb8cf7455e3c38074650"
K.MIN_SCENARIOS = 47


def extra(run) -> None:
    BEFORE.extra(run)
    advance = ("advance_work", {"build_fn": BEFORE.built(True), "confirm": True})
    look, apply = ("finalize_work", {"reviewer": "사람"}), ("finalize_work", {"reviewer": "사람", "confirm": True})
    run("적용 — 보기만", lambda r: BEFORE.closing(r, advance, look))
    run("적용 — 본 뒤에", lambda r: BEFORE.closing(r, advance, look, apply, apply))
    run("게임 — 보기만", lambda r: BEFORE.closing(r, advance, look), requester="")
    run("게임 — 적용", lambda r: BEFORE.closing(r, advance, apply), requester="")


K.EXTRA = extra
K.ENTRY = __file__

if __name__ == "__main__":
    sys.exit(K.main())
