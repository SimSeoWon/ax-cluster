"""`#1443` K3 — 0단계 없는 첫 등록을 초안부터 확정까지 하고, 실제 워커(`.43`)가 그 티켓을 끝내는지 본다.

등록 도구(`register_work_tool`)를 두 번 부른다. 초안을 보이는 동안 Redmine 과 원격 브랜치가 그대로인지, 내용을 바꾸면 거절하는지,
확정하면 초안에 보인 글이 하위 티켓에 그대로 실리는지 본다. Redmine 은 실물이고, 큐와 Git 원격은 임시 폴더에 있다.
시험 Root 하나와 하위 둘은 다시 돌릴 때 재사용한다.
"""
from __future__ import annotations

import importlib.util
import json
import secrets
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
from master.projects.mcp_tools import registry      # noqa: E402
from master.work import register                    # noqa: E402

P, L, RIG, redmine, need = Q.P, Q.L, Q.RIG, Q.redmine, Q.need
L.SCRATCH = "ax-e2e-1443"
WORK = P.WORK = Q.WORK = "e2e-1443"
P.FIND = "ax-e2e-1443-root"
TITLE = P.TITLE = "#1443 시험 — 실제 작업이 아니다"
ROOT = P.ROOT = f"`#1443` 첫 등록 초안 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n함수 둘이 비어 있다."
JOBS = {"a": "a() 는 정수 1 을 돌려준다.", "b": "b() 는 문자열 \"b\" 를 돌려준다."}
TRY = "from pkg.a import a; from pkg.b import b; print(a(), b())"


def specs(**todo) -> list[dict]:
    return [RIG.spec(name, contracts="항목에 없는 코드는 바꾸지 않는다.",
                     items=[{"id": "A1", "type": TB.CHANGE, "kind": "함수", "files": [f"pkg/{name}.py"], "target": f"def {name}()",
                             "todo": todo.get(name, said)}]) for name, said in JOBS.items()]


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = P.root()
    real = register.register_work
    with tempfile.TemporaryDirectory(prefix="ax-1443-") as td, RIG.Rig(Path(td), work_id=WORK).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:

        def wired(title, given, **kw):
            return real(title, given, **{**kw, "queue_url": RIG.QUEUE, "poster": rig.post, "patch": rig.patch_, "redmine": redmine})

        def call(given, **kw) -> dict:
            return json.loads(registry.register_work_tool(
                TITLE, "Sim/demo", json.dumps(given), original_request="#1443 초안 시험이다. 실제 작업이 아니다.",
                prefill=False, parent_issue=parent, **kw))

        def left():
            return rig.heads(), len(rig.idx.works), redmine.get_issue(parent)["updated_on"], len(L.ours(WORK))

        with patch.object(registry, "register_work", wired), patch.object(registry, "resolve", lambda _p: rig.paths()):
            before = left()
            shown = call(specs())
            need(shown["ok"], f"초안 — {shown}")
            for t in shown["tickets"]:
                print(f"[초안] {', '.join(t['files'])}\n{t['body']}\n", flush=True)
            changed = call(specs(b="b() 는 빈 글을 돌려준다."), draft=shown["draft"])
            quiet = left() == before
            made = call(specs(), draft=shown["draft"])
        need(made["ok"], f"확정 — {made}")
        Q.refresh(rig, 1, rig.main)
        tasks = Q.run(rig, facts, 1)
        attempts, heads = [t["attempt_count"] for t in tasks], rig.heads()
        merged = Path(td) / "merged"
        RIG.git(Path(td), "clone", "-q", "-b", "main", str(rig.bare), str(merged))
        for branch in sorted(b for b in heads if "/r1/" in b):
            RIG.git(merged, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-ff", "-m", "시험",
                    f"origin/{branch}")
        ran = Q.subprocess.run([Q.sys.executable, "-B", "-c", TRY], cwd=merged, capture_output=True, text=True).stdout.strip()
    works = CB.read(redmine.get_issue(parent)["description"]).cycles[-1].works
    kids = [redmine.get_issue(w.issue) for w in works]
    bodies = [TB._lf(k["description"]) for k in kids]
    for iid in (*(w.issue for w in works), parent):
        said = redmine.update_issue(iid, status_name="완료", done_ratio=100)
        need(not said.startswith("[주의]"), said)
    good = {
        "초안만 보임": not shown["registered"] and [t["names"] for t in shown["tickets"]] == [[n] for n in JOBS],
        "초안 동안 그대로": quiet,
        "바뀐 내용은 거절": not changed["ok"] and "초안을 다시 보이고" in str(changed),
        "초안의 글이 티켓에 그대로": len(bodies) == 2 and all(any(t["body"] in b for b in bodies) for t in shown["tickets"]),
        "Root 아래에 생김": all(k.get("parent") == parent for k in kids),
        "워커 결과가 맞음": ran == "1 b",
        "모두 닫힘": all(redmine.get_issue(i)["status"] == TK.CLOSED for i in (*(w.issue for w in works), parent)),
    }
    print(f"Root #{parent} · 하위 {', '.join(f'#{w.issue}' for w in works)} · 시도 {attempts} · 실행 결과 {ran}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("초안대로 티켓이 만들어지고 워커가 끝냄" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
