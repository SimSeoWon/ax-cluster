"""`#1503` K2 — 실제 #1473 의 플랜과 실패 기록으로 판정하면 멈추지 않는가. 읽기만 한다.

#1473 은 닫혔으므로 본문을 메모리에서만 T6 진행 중으로 돌린다. 플랜을 다시 읽는 길과 AXCluster 설정은 실제 것이다.
"""
from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import interview_ledger as L            # noqa: E402
from master import plan_block as PB                 # noqa: E402
from master import plan_tools as PT                 # noqa: E402

ISSUE, FILE = 1473, "/home/sim/ax-scratch/1473/k2_clean.py"
OTHER = "/home/sim/ax-scratch/1473/not_in_plan.py"


def main() -> int:
    issue = PT._default_getter(ISSUE)
    tasks = [replace(t, state="작업중", evidence="") if t.id == "T6" else
             replace(t, state="대기", evidence="") if t.id == "T7" else t for t in PB.parse(issue["description"]).tasks]
    issue = {**issue, "description": PB.replace(issue["description"], tasks)}
    out = {}
    for path in (FILE, OTHER):
        with tempfile.TemporaryDirectory() as root:
            L.record_check(root, ISSUE, "K2 k2_clean.py", 1, paths=[path])
            got = PT.start(ISSUE, project="AXCluster", getter=lambda n: issue, materials=False,
                           failures=L.open_failures(root, ISSUE), changes=[])
        out[path] = got["verdict"]
        print(f"#{ISSUE} {got['tasks']} · {path} · {got['verdict']}")
    good = out == {FILE: "resume", OTHER: "stop"}
    print("플랜에 적힌 파일은 이어서 하고 없는 파일은 멈춤" if good else "기대와 다르다")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
