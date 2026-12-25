"""`#1372` K2 — 예약이 claim 보다 먼저이고 빈 claim·경합·전원 예약을 처리한다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1372/k2_order.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import IL, WR, busy, main, run_many      # noqa: E402


def cases(root):
    real = WR.reserve

    def late(f, **kw):
        """고른 뒤 예약하기 전에 다른 작업이 a 를 잡은 상황."""
        if f.host == "a" and "a" not in busy(root):
            IL.reserve_node(root, 7, root_id=1, worker="a")
        return real(f, **kw)
    hand, claims = run_many(root, ["a"], [{"task_id": "t1"}])
    normal = len(hand.items) == 1 and all(held for _, held in claims) and not busy(root)
    hand, claims = run_many(root, ["a"], [])
    empty = claims == [("a", True)] and not busy(root)
    hand, claims = run_many(root, ["a", "b"], [{"task_id": "t1"}], reserve=late)
    race = {h for h, _ in claims} == {"b"} and len(hand.items) == 1 and busy(root) == {"a"}
    hand, claims = run_many(root, ["a"], [{"task_id": "t1"}])
    full = claims == [] and "노드 #7" in hand.note
    return [("정상 — 예약 뒤 claim, 끝나면 해제", normal), ("빈 claim — 바로 해제", empty),
            ("경합 — 다음 워커", race), ("전원 예약 — 집지 않고 물러남", full)]


main(cases, "예약 순서")
