"""`#1372` K4 — 장부를 읽을 수 없으면 파견을 멈추고 장부를 바꾸지 않는다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1372/k4_broken.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import IL, main, run_many      # noqa: E402


def cases(root):
    rows = []
    good = {"schema": 1, "active": None, "paused": {}, "history": []}
    for name, body in (("JSON 깨짐", "{깨짐"), ("예약 형식 오류", json.dumps({**good, "piece_reservations": {"a": {}}}))):
        IL.state_path(root).write_text(body, encoding="utf-8")
        hand, claims = run_many(root, ["a"], [{"task_id": "t1"}])
        rows.append((name, claims == [] and "멈췄다" in hand.note
                     and IL.state_path(root).read_text(encoding="utf-8") == body))
    if all(ok for _, ok in rows):
        print("파견 중단 · 장부 바이트 동일")
    return rows


main(cases, "깨진 장부")
