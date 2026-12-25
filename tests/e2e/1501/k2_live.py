"""`#1501` K2 — 티켓 하나를 버리고 하나를 머지하면 실제 Redmine 의 사이클 표에 결과가 모두 적히는가.

큐와 Git 원격은 임시이고 워커는 돌리지 않는다. 시험 일감은 Root 하나와 하위 둘이고, 끝나면 닫는다. 작업 번호와 커밋
날짜가 고정이라 다시 돌리면 같은 일감을 처음 상태로 되돌려 쓴다.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master")]
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

import test_work_tickets as T                       # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import redmine                          # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402

WORK = "e2e-1501"
WHY = "시험으로 버린다"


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


def reset() -> None:
    """지난 시험의 일감을 처음 상태로 둔다. 부모부터 연다 — 닫힌 부모의 하위는 열리지 않는다."""
    for i, row in sorted(ours().items()):
        body = row["description"]
        if TB.marker(body).kind == "parent":
            first = CB.Section(CB.read(body).main_branch, (CB.Cycle(1),))
            lines = body.splitlines()               # 끝난 사이클은 고칠 수 없어 표를 걷어 내고 새로 적는다
            begin, end = TB.cycles_at(lines)
            write(i, status_name="신규", description=CB.put("\n".join(lines[:begin] + lines[end + 1:]), first))
        else:
            write(i, status_name="신규")


def main() -> int:
    reset()
    with tempfile.TemporaryDirectory(prefix="ax-1501-") as td, T.RIG.Rig(Path(td), work_id=WORK).running() as rig:
        given = [T.RIG.spec(n, items=[T.item(n)]) for n in "ac"]
        got = rig.register(given, title="#1501 시험 — 실제 작업이 아니다", redmine=redmine,
                           original_request="#1501 사이클 표의 결과 칸을 보는 시험이다. 실제 작업이 아니다.")
        need(got.ok, f"등록 — {got}")
        root = rig.work(WORK)["redmine_issue_id"]

        def agent(home, _cmd):
            task = next(t for t in rig.tasks() if t["status"] == "claimed")
            for f in task["target_files"]:
                (home / f).write_text(f"def {Path(f).stem}():\n    return 1\n", encoding="utf-8")
            return "RESULT: DONE"

        with patch("master.auth.load_token", return_value=T.RIG.TOKEN):
            rig.execute(WORK, agent, redmine=redmine)
        c = T.Closer(rig, redmine, WORK)
        keep, lost = sorted(c.load().pieces, key=lambda p: p.issue)
        want = {keep.issue: f"머지 — 커밋 `{keep.head[:12]}`", lost.issue: f"폐기 — {WHY}"}
        said = c.drop(lost.issue, reason=WHY)
        need(said["ok"], f"버리기 — {said}")
        said = c.merge()
        need(said["ok"], f"머지 — {said}")
    last = CB.read(redmine.get_issue(root)["description"]).cycles[-1]
    cells = {w.issue: w.result for w in last.works}
    for i in (*want, root):                         # 하위부터 — 열린 하위가 있으면 부모가 안 닫힌다
        write(i, status_name="완료", done_ratio=100)
    closed = [r["closed"] for r in ours().values()]
    done = len(closed) == 3 and all(closed)
    print(f"Root #{root} · 사이클 {last.state}")
    for i, text in cells.items():
        print(f"#{i} · {text}")
    same = cells == want and last.state == CB.DONE
    print(("표의 모든 줄 일치" if same else f"다름 — 기대 {want}") + " · "
          + ("시험 일감 모두 닫힘" if done else f"닫힘 {closed}"))
    return 0 if same and done else 1


if __name__ == "__main__":
    raise SystemExit(main())
