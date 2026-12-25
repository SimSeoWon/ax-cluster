"""`#1500` K2 — 등록하고 파견하면 실제 Redmine 의 Root 가 「신규」에서 「진행」이 되는가.

큐와 Git 원격은 임시이고 워커는 돌리지 않는다. 시험 일감은 Root 하나와 하위 둘이고, 끝나면 닫는다. 작업 번호와 커밋
날짜가 고정이라 다시 돌리면 같은 일감을 처음 상태로 되돌려 쓴다.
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
from master import redmine                          # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402

WORK = "e2e-1500"


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"실패: {what}")


def ours() -> dict[int, dict]:
    rows, why = TK.find(redmine, f"key={WORK}", project="ax-cluster")
    need(not why, f"조회 — {why}")
    return {r["id"]: r for r in rows if (m := TB.marker(r["description"])) and m.key.split(":")[0] == WORK}


def write(issue: int, **kw) -> None:
    said = redmine.update_issue(issue, **kw)
    need(not said.startswith("[주의]"), said)


def status(issue: int) -> str:
    return redmine.get_issue(issue).get("status") or ""


def reset() -> None:
    """지난 시험의 일감을 처음 상태로 둔다. 부모부터 연다 — 닫힌 부모의 하위는 열리지 않는다."""
    for i, row in sorted(ours().items()):
        body = row["description"]
        if TB.marker(body).kind == "parent":
            first = CB.Section(CB.read(body).main_branch, (CB.Cycle(1),))
            write(i, status_name="신규", description=CB.put(body, first))
        else:
            write(i, status_name="신규")


def spec(name: str) -> dict:
    return RIG.spec(name, items=[{"id": "A1", "type": "수정", "kind": "함수", "files": [f"pkg/{name}.py"],
                                  "target": f"def {name}()", "todo": f"{name}() 는 1 을 돌려준다.",
                                  "code": f"def {name}():\n    ..."}])


def main() -> int:
    reset()
    with tempfile.TemporaryDirectory(prefix="ax-1500-") as td, RIG.Rig(Path(td), work_id=WORK).running() as rig:
        got = rig.register([spec("a"), spec("c")], title="#1500 시험 — 실제 작업이 아니다",
                           original_request="#1500 Root 티켓의 상태를 보는 시험이다. 실제 작업이 아니다.", redmine=redmine)
        need(got.ok, f"등록 — {got}")
        root = rig.work(WORK)["redmine_issue_id"]
        seen = [status(root)]
        sent = rig.dispatch(WORK, redmine=redmine)
        need(sent["dispatched"], f"파견 — {sent}")
        seen.append(status(root))
        kids = [t["ticket_id"] for t in rig.tasks()]
        below = [status(i) for i in kids]
    for i in (*kids, root):                         # 하위부터 — 열린 하위가 있으면 부모가 안 닫힌다
        write(i, status_name="완료", done_ratio=100)
    closed = [r["closed"] for r in ours().values()]
    done = len(closed) == 3 and all(closed)
    print(f"Root #{root} · 하위 {', '.join(f'#{i}' for i in kids)} 상태 {below}")
    print(f"{' → '.join(seen)} · " + ("시험 일감 모두 닫힘" if done else f"닫힘 {closed}"))
    return 0 if seen == ["신규", "진행"] and below == ["신규", "신규"] and done else 1


if __name__ == "__main__":
    raise SystemExit(main())
