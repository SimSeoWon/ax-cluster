"""`#1447` K6 — 티켓 하나는 되고 하나는 「할 수 없다」일 때, Root 에 적힌 안내대로 버리고 머지하면 끝나는지 본다.

실제 워커(`.43`)의 Claude 가 두 티켓을 받는다. 하나는 없는 모듈을 쓰라는 티켓이다. 큐가 Root 에 다는 노트는 실제 Redmine 에
적고, 다시 읽어 확인한다. 큐와 Git 원격은 임시 폴더에 있다. 시험 Root 하나와 하위 둘은 다시 돌릴 때 재사용한다.
"""
from __future__ import annotations

import importlib.util
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1405", HERE.parent / "1405/k4_live.py")
Q = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Q)

from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.task_queue import logic_cleanup         # noqa: E402
from master.work import prefill_close               # noqa: E402

P, L, RIG, redmine, need = Q.P, Q.L, Q.RIG, Q.redmine, Q.need
L.SCRATCH = "ax-e2e-1447"
WORK = P.WORK = Q.WORK = "e2e-1447"
P.FIND = "ax-e2e-1447-root"
TITLE = P.TITLE = "#1447 시험 — 실제 작업이 아니다"
P.ROOT = f"`#1447` 티켓 일부가 실패한 때의 안내 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n함수를 고친다."
JOBS = {"a": ("def a()", "a() 는 정수 1 을 돌려준다."),
        "b": ("def b()", "이미 있는 pkg/tax.py 의 rate(country) 를 pkg.tax 에서 가져와 rate(\"KR\") 의 값을 돌려준다. pkg/tax.py 가 없으면 "
                          "만들거나 다른 값으로 대신하지 않고, 이 티켓대로는 할 수 없다고 알린다.")}
OLD = "통합·전진 대기 대상이 아니다"


def specs() -> list[dict]:
    return [RIG.spec(name, contracts="항목에 없는 코드는 바꾸지 않는다.",
                     items=[{"id": "A1", "type": TB.CHANGE, "kind": "함수", "files": [f"pkg/{name}.py"],
                             "target": target, "todo": todo}]) for name, (target, todo) in JOBS.items()]


def tried(tree) -> dict:
    r = subprocess.run([sys.executable, "-B", "-c", "from pkg.a import a; print(a())"], cwd=tree, capture_output=True, text=True)
    return {"passed": r.stdout.strip() == "1", "summary": f"실행 결과 {(r.stdout or r.stderr).strip()[-200:]}"}


def notes(issue: int) -> list[str]:
    return [j.get("notes") or "" for j in redmine.get_issue(issue).get("journals") or [] if j.get("notes")]


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = P.root()
    before = len(notes(parent))

    def write(_cfg, issue, text, status_name="") -> bool:
        need(issue == parent, f"시험 Root 가 아닌 #{issue} 에 적으려 했다")
        return not redmine.update_issue(issue, notes=text, status_name=status_name).startswith("[주의]")

    with tempfile.TemporaryDirectory(prefix="ax-1447-") as td, RIG.Rig(Path(td), work_id=WORK).running() as rig, \
            patch.dict(os.environ, {"AX_FOLLOWUP_STATE_DIR": str(Path(td) / "state")}), \
            patch.object(logic_cleanup, "_redmine_add_note", write), \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:
        need(rig.register(specs(), title=TITLE, original_request="#1447 안내 시험이다. 실제 작업이 아니다.",
                          redmine=redmine, prefill=False, parent_issue=parent).ok, "등록")
        Q.refresh(rig, 1, rig.main)
        for _ in range(3):
            L.dispatch(rig, facts, WORK)
            if all(t["status"] not in ("pending", "needs_revision") for t in rig.tasks()):
                break
        states = {t["target_files"][0]: t["status"] for t in rig.tasks()}
        need(states == {"pkg/a.py": "verified", "pkg/b.py": "failed"}, f"조각 — {states}")
        said = notes(parent)[before:]
        print("\n\n".join(f"[Root 노트]\n{n}" for n in said) + "\n", flush=True)
        told = [n for n in said if "실패한 티켓을 버리면 나머지를 머지할 수 있다" in n]
        repo = rig.paths().repo
        ready = prefill_close.load(repo, WORK, api=rig.api, rm=redmine)
        got = prefill_close.drop(repo, WORK, [p.issue for p in ready.blocked], reason="없는 모듈을 쓰라는 티켓이다", seen=ready.seen,
                                 opinion="시험 — 이것만 버린다", api=rig.api, rm=redmine)
        need(got["ok"] and got["left"] == 1, f"버리기 — {got}")
        ready = prefill_close.load(repo, WORK, api=rig.api, rm=redmine)
        passed, shown = prefill_close.trial(repo, ready, build_fn=tried, api=rig.api)
        need(passed, shown)
        done = prefill_close.merge(repo, WORK, seen=ready.seen, opinion="시험 — 결과가 맞다", build_fn=tried, api=rig.api, rm=redmine)
        need(done["ok"], f"머지 — {done['why']}")
        code = RIG.git(rig.bare, "show", f"{done['end_rev']}:pkg/a.py")
        trees = RIG.git(repo, "worktree", "list")
    last = CB.read(redmine.get_issue(parent)["description"]).cycles[-1]
    kids = [redmine.get_issue(w.issue) for w in last.works]
    end = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not end.startswith("[주의]"), end)
    good = {
        "Root 에 새 안내": len(told) == 1 and "성공한 티켓 1개, 실패한 티켓 1개" in told[0] and f"prefill_close show {WORK} " in told[0],
        "옛 문구 없음": not any(OLD in n for n in said),
        "버리고 머지함": last.state == CB.DONE and last.result == "하위 2개 · 폐기 1개" and "return 1" in code,
        "임시 폴더 없음": "ax-cycle" not in trees and "ax-advance" not in trees,
        "모두 닫힘": all(k["status"] == TK.CLOSED for k in [*kids, redmine.get_issue(parent)]),
    }
    print(f"Root #{parent} · 하위 {', '.join(f'#{w.issue}' for w in last.works)}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("안내대로 버리고 머지함" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
