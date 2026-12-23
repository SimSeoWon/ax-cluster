"""`#1387` K4 — 조각 셋 등록(골조 없음) → 티켓 생성이 끊김 → 이어서 발행 → 다시 실행 → 티켓과 실물 대조 → 닫기.

a 와 a 를 쓰는 b 는 한 태스크, c 는 따로다. 그래서 티켓은 부모 하나와 하위 둘이다.

    k4_live.py            실제 Redmine(ax-cluster) — 시험 티켓 3개를 만들고 닫는다. 마감 도구가 돌린다.
    k4_live.py --fake     메모리 Redmine 에서 같은 흐름을 두 번(다시 돌린 경우 포함)

큐와 Git 원격은 임시이고 워커는 돌리지 않는다. 작업 번호와 커밋 날짜가 고정이라 몇 번을 돌려도 티켓은 3개다.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381")]
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

import rig as RIG                                   # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402

WORK = "e2e-1387"


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"실패: {what}")


class Cut:
    """n 번째 생성에서 끊기는 Redmine. 나머지는 그대로 넘긴다."""

    def __init__(self, rm, at: int):
        self._rm, self._left = rm, at

    def __getattr__(self, name):
        return getattr(self._rm, name)

    def create_issue(self, *a, **kw):
        self._left -= 1
        return {"error": "일부러 끊음"} if self._left == 0 else self._rm.create_issue(*a, **kw)


def spec(name: str, **kw) -> dict:
    return RIG.spec(name, items=[{
        "id": "A1", "type": "수정", "kind": "함수", "files": [f"pkg/{name}.py"], "target": f"def {name}()",
        "todo": f"{name}() 는 1 을 돌려준다.\n\n- 다른 함수는 그대로 둔다", "code": f"def {name}():\n    ..."}], **kw)


def ours(rm) -> dict[int, dict]:
    rows, why = TK.find(rm, f"key={WORK}", project="ax-cluster")
    need(not why, f"조회 — {why}")
    return {r["id"]: r for r in rows if (m := TB.marker(r["description"])) and m.key.split(":")[0] == WORK}


def flow(rm) -> dict:
    """임시 큐에서 등록과 파견을 돌리고 실물 값을 돌려준다."""
    with tempfile.TemporaryDirectory(prefix="ax-1387-") as td, RIG.Rig(Path(td), work_id=WORK).running() as rig:
        before = ours(rm)
        got = rig.register([spec("a"), spec("b", depends_on=["a"]), spec("c")], title="#1387 시험 — 실제 작업이 아니다",
                           original_request="#1387 묶어서 등록하는 시험이다. 실제 작업이 아니다.", redmine=rm)
        need(got.ok and got.work_id == WORK, f"등록 — {got}")
        base = rig.heads()[f"task/{WORK}/base"]
        if not before:
            need(len(ours(rm)) == 1, "등록 뒤에는 부모 하나다")
            cut = rig.dispatch(WORK, redmine=Cut(rm, 2))
            need(not cut["dispatched"] and not rig.ran and len(ours(rm)) == 2, f"둘째 하위에서 끊기면 파견 0 — {cut}")
            need("하위 티켓" in (rig.work(WORK).get("dispatch_note") or ""), "사유가 큐에 남는다")
        for n in (1, 2):
            sent = rig.dispatch(WORK, redmine=rm)
            need(sent["dispatched"] and len(rig.ran) == n and len(ours(rm)) == 3, f"발행 {n} — {sent}")
        need(not rig.posted, "큐가 일감을 따로 만들지 않는다")
        need(base == rig.heads()["main"], "메인 작업 브랜치는 시작 리비전이다")
        return {"issue": rig.work(WORK)["redmine_issue_id"], "main": rig.heads()["main"], "base": base,
                "branches": [f"task/{WORK}/r1/{t['task_id']}" for t in rig.tasks()], "before": bool(before)}


def run(rm) -> None:
    real = flow(rm)
    rows = ours(rm)
    parent = rows.pop(real["issue"])
    kids = {i: TB.parse(r["description"]) for i, r in rows.items()}
    section = CB.read(parent["description"])
    cycle = section.cycles[-1]
    same = (TB.parse(parent["description"]).start_rev == real["main"]
            and section.main_branch == f"task/{WORK}/base" and len(section.cycles) == 1
            and (cycle.state, cycle.start_rev) == (CB.RUNNING, real["base"])
            and [w.branch for w in cycle.works] == real["branches"]
            and {w.issue: w.branch for w in cycle.works} == {i: k.work_branch for i, k in kids.items()}
            and all((k.base_rev, k.base_branch, k.cycle) == (real["base"], section.main_branch, 1) for k in kids.values())
            and all(r["parent"] == real["issue"] for r in rows.values()))
    pair, alone = (kids[w.issue] for w in cycle.works)
    grouped = ([(i.id, i.files) for i in pair.items] == [("A1", ("pkg/a.py",)), ("A2", ("pkg/b.py",))]
               and "1. a (A1)\n2. b (A2)" in pair.keep and [i.files for i in alone.items] == [("pkg/c.py",)])
    for i in [*sorted(rows), real["issue"]]:              # 하위부터 — 열린 하위가 있으면 부모가 안 닫힌다
        if not ours(rm)[i]["closed"]:
            out = rm.update_issue(i, status_name="완료", done_ratio=100)
            need(not out.startswith("[주의]"), out)
    closed = [r["closed"] for r in ours(rm).values()]
    print("티켓 " + " · ".join(f"#{i}" for i in (real["issue"], *sorted(rows)))
          + (" (앞서 만든 것)" if real["before"] else " (새로 만듦)"))
    print(f"시험 티켓 {len(closed)}개 · 묶음 {'일치' if same and grouped else '불일치'} · "
          + ("모두 닫힘" if all(closed) else f"닫힘 {sum(closed)}/{len(closed)}"))
    need(same and grouped and all(closed) and len(closed) == 3, "묶음과 닫힘")


def fake():
    from test_tickets import FakeRM

    class Full(FakeRM):
        def update_issue(self, iid, *, notes="", description="", status_name="", done_ratio=None):
            if description:
                self.issues[iid]["description"] = TB._lf(description).replace("\n", "\r\n")
            if status_name:
                self.issues[iid]["closed"] = True
            return f"레드마인 #{iid} 갱신"

    return Full()


if __name__ == "__main__":
    if "--fake" in sys.argv[1:]:
        memory = fake()
        run(memory)
        run(memory)
    else:
        from master import redmine
        run(redmine)
