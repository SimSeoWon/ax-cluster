"""`#1501` K1 — 사이클 표의 「결과」 칸을 경우마다 본다. 임시 큐와 임시 Git 원격, 메모리 Redmine 으로 돈다."""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master")]
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

import test_work_tickets as T                       # noqa: E402

rows = []
BAD = {"passed": False, "summary": "깨짐"}


def see(name: str, want, got) -> None:
    rows.append(want == got)
    print(f"{'됨' if want == got else '안 됨'} · {name} · 기대 {want} · 실제 {got}")


def cells(c, no: int = -1) -> dict[int, str]:
    return {w.issue: w.result for w in c.cycles()[no].works}


def want(c) -> dict[int, str]:
    """머지하면 적혀야 할 칸 — 남은 티켓마다 워커의 커밋."""
    return {p.issue: f"머지 — 커밋 `{p.head[:12]}`" for p in c.load().pieces}


def main() -> int:
    with T.running() as (rig, rm):
        c = T.Closer(rig, rm, T.worked(rig, rm))
        blank, full = {102: "", 103: ""}, want(c)
        see("머지하기 전", blank, cells(c))
        got = c.merge(build_fn=lambda _t: BAD)
        see("합친 검사가 실패했다", (False, blank), (got["ok"], cells(c)))
        rm.broken = True
        got = c.merge()
        see("머지는 됐는데 적지 못했다", (True, False, blank), (got["merged"], got["ok"], cells(c)))
        rm.broken = False
        got = c.merge()
        see("같은 명령을 다시 불렀다", (True, full), (got["ok"], cells(c)))
        T.cycle(rig, rm, c.wid, 2, "return 2")
        second = want(c)
        c.merge()
        see("다음 사이클을 머지했다", second, cells(c))
        see("앞 사이클의 칸은 그대로", full, cells(c, 0))
        c.undo(1)
        see("되돌린 사이클", (T.CB.REVERTED, second), (c.cycles()[-1].state, cells(c)))
    with T.running() as (rig, rm):
        c = T.Closer(rig, rm, T.worked(rig, rm))
        full = want(c)
        c.drop(103)
        c.merge()
        see("하나를 버리고 나머지를 머지했다", {102: full[102], 103: "폐기 — 약속과 다르다"}, cells(c))
        see("되돌릴 때 버린 티켓은 뺀다", [102], [w.issue for w in c.look(0).works])
    with T.running() as (rig, rm):
        c = T.Closer(rig, rm, T.worked(rig, rm))
        c.drop(102, 103)
        see("모두 버렸다", dict.fromkeys((102, 103), "폐기 — 약속과 다르다"), cells(c))
    with T.running() as (rig, rm):
        c = T.Closer(rig, rm, T.finished(rig, rm))
        full = want(c)
        c.merge()
        see("0단계를 머지했다", full, cells(c))
    print(f"{sum(rows)}/{len(rows)}")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
