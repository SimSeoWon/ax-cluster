"""`#1530` K2 — .33 이 바쁘면 .2 가 다 만들고 .33 에는 결과만 모이는가.

언리얼을 켜는 대신, 늘 떠 있는 윈도우 탐색기를 .33 의 양보할 프로그램으로 적은 시험 설정을 쓴다.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k1_two_pcs import PCS, live_test, run, verdict  # noqa: E402

NAME = "probe1530_busy"


def busy33(raw: dict) -> None:
    next(p for p in raw["pcs"] if p["name"] == "win33")["yield_to"] = ["explorer"]


def judge(facts: dict) -> dict[str, bool]:
    makers = {i["pc"] for i in (facts.get("record") or {}).get("images", {}).values()}
    return {**verdict(facts, NAME, 2), ".2 가 다 만들었다": makers == {"win2"}}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, PCS, lambda: run(NAME, 2, busy33), judge, done="K2 통과"))
