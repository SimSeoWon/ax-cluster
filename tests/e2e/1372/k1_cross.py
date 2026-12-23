"""`#1372` K1 — 골조 분산과 웨이파인더가 서로 쓰는 워커를 고르지 않는다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1372/k1_cross.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import IL, main, run_many, worker      # noqa: E402

from master import wayfinder_dispatch as WD         # noqa: E402


def cases(root):
    IL.reserve_node(root, 7, root_id=1, worker="a")
    hand, claims = run_many(root, ["a", "b"], [{"task_id": "t1"}])
    first = {h for h, _ in claims} == {"b"} and len(hand.items) == 1
    IL.reserve_piece(root, "b", project="P", owner={"pid": 1})
    both = [worker("a"), worker("b"), worker("c")]
    free = WD.available_worker(root, both, mode="codex")
    none = WD.reserve_worker(root, 1, 8, both[:2], mode="codex")
    second = free["ok"] and free["worker"].host == "c" and not none["ok"]
    return [("노드가 쓰는 워커를 골조 분산이 제외", first), ("조각이 쓰는 워커를 웨이파인더가 제외", second)]


main(cases, "양방향 제외")
