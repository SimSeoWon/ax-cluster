"""`#1467` K3 — `.33` 에서 사이클을 되돌리고, 메인 브랜치와 합쳐 실제 언리얼로 빌드하고, 적용하고, 브랜치를 정리한다.

사이클 1 에서 티켓 셋 중 하나를 버리고 머지하고 사이클 2 를 머지한 상태에서 시작한다. 거기까지는 이 기계에서 만든다
(`.33` 에서 하는 것은 `#1461` 이 시험했다). 임시 복제본 · 큐 · 원격 · 토큰의 조건은 `tests/e2e/1461/k3_on33.py` 와 같다.
마감 추적은 임시 트윈 폴더에 남는다. 에디터로 하는 직접 확인은 정해 둔 답으로 대신한다. 대신 임시 폴더의 파일을 실제로
열어 두고 적용이 멈추는지는 본다.
"""
from __future__ import annotations

import importlib.util
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1461", HERE.parent / "1461/k3_on33.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

from master import cycle_block as CB                # noqa: E402
from master import issue_infra, issue_remote, issue_span     # noqa: E402
from master import spec_block as SB                 # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.client import bundle                    # noqa: E402
from master.context_synth import issue_track        # noqa: E402
from master.projects import profile                 # noqa: E402
from master.work import prefill_close, register, ticket_finish, work_tickets   # noqa: E402
from master.work.branch_names import durable_branch  # noqa: E402

P, L, RIG, redmine, need = B.P, B.L, B.RIG, B.redmine, B.need
WORK = P.WORK = B.WORK = "e2e-1467"
P.FIND = "ax-e2e-1467-root"
TITLE = P.TITLE = "#1467 시험 — 실제 작업이 아니다"
SPEC = "## 완료 조건\n- K1 [E2E] 에디터에서 상점을 연다 · 경로: 에디터 · 입력: 없음 · 기대: 열린다 · 명령: 사람이 한다"
P.ROOT = SB.put(f"`#1467` .33 에서 메인 브랜치에 적용하는 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n"
                "## 문제\n\n클래스를 만든다.", SPEC)
B.BOX = r"C:\Users\USER\ax-e2e-1467"
B.DRIVER = B.DRIVER.replace("ticket_close.py", "ticket_apply.py")
B.JOBS.update(Extra=("더한 값", "7"))
FIRST, SECOND, DROPPED = ("Item", "Shop", "Broken"), ("Extra",), "Broken"
TREE = f"ax-review-{WORK}"
SEEN = "시험 — 열어 봤다"
TESTED = "시험 — 상점이 열린다"


def specs(names) -> list[dict]:
    return [s for s in B.specs() if s["classes"][0].removeprefix("UAxProbe") in names]


def refresh(rig, no: int, start: str) -> None:
    """지난 시험의 하위 티켓을 지금 코드가 만드는 본문으로 바꾼다."""
    have = {TB.marker(r["description"]).key: i for i, r in L.ours(WORK).items()}
    for t in rig.tasks():
        key = f"{WORK}:r{no}:{t['task_id']}"
        if int(t.get("round") or 1) == no and key in have:
            child = work_tickets._child(key, no, f"task/{WORK}/base", start, durable_branch(WORK, t["task_id"], no), t["task_data"])
            said = redmine.update_issue(have[key], description=TB.render(child))
            need(not said.startswith("[주의]"), said)


def commit(rig, no: int) -> None:
    """워커 대신 정해 둔 코드를 커밋한다."""
    def agent(home, _cmd):
        task = next(t for t in rig.tasks() if t["status"] == "claimed")
        for f in task["target_files"]:
            (home / f).parent.mkdir(parents=True, exist_ok=True)
            (home / f).write_text(B.code(f), encoding="utf-8")
        return "RESULT: DONE"

    kept, real = profile.load, patch.object

    def load(project):
        return {"kind": "unreal"} if project == RIG.PROJECT else kept(project)

    with patch.object(RIG.patch, "object", lambda target, name, *a, **kw: real(target, name, load)
                      if target is profile and name == "load" else real(target, name, *a, **kw)):
        rig.execute(WORK, agent, redmine=redmine)
    bad = [(t["status"], t.get("fail_reason"), str(t.get("fail_detail"))[:300]) for t in rig.tasks()
           if int(t.get("round") or 1) == no and t["status"] != "verified"]
    need(not bad, f"조각 — {bad}")


def merge(rig, drop: str = "") -> str:
    """이 기계에서 하나를 버리고 머지한다 → 분산작업 브랜치의 끝."""
    repo, kw = rig.paths().repo, {"api": rig.api, "rm": redmine}
    ready = prefill_close.load(repo, WORK, **kw)
    if drop:
        lost = next(p.issue for p in ready.pieces if B.files(drop)[0] in p.task["target_files"])
        got = prefill_close.drop(repo, WORK, [lost], reason="쓰지 않는다", seen=ready.seen, opinion="시험 — 버린다", **kw)
        need(got["ok"], f"버리기 — {got}")
        ready = prefill_close.load(repo, WORK, **kw)
    got = prefill_close.merge(repo, WORK, seen=ready.seen, opinion="시험 — 맞다",
                              build_fn=lambda tree: {"passed": True, "summary": "시험"}, **kw)
    need(got["ok"], f"머지 — {got}")
    return got["end_rev"]


def two_cycles(rig, parent: int) -> str:
    """사이클 둘을 머지한다 → 사이클 1 의 끝."""
    got = rig.register(specs(FIRST), title=TITLE, original_request="#1467 시험이다. 실제 작업이 아니다.", redmine=redmine,
                       prefill=False, parent_issue=parent, confirm=True)
    need(got.ok, f"등록 — {got}")
    refresh(rig, 1, rig.main)
    commit(rig, 1)
    one = merge(rig, DROPPED)

    def improve(draft=""):
        return register.improve_work(
            WORK, [register.TaskSpec(**s) for s in specs(SECOND)], round=2, paths=rig.paths(), queue_url=RIG.QUEUE,
            poster=rig.post, patch=rig.patch_, getter=lambda url: rig._call("GET", url.removeprefix(RIG.QUEUE)),
            redmine=redmine, draft=draft)

    got = improve(improve().draft.id)
    need(got.ok, f"사이클 2 등록 — {got}")
    refresh(rig, 2, one)
    commit(rig, 2)
    merge(rig)
    return one


def names(rig, branch: str) -> set[str]:
    """그 브랜치에 있는 시험용 파일."""
    return set(filter(None, RIG.git(rig.bare, "ls-tree", "-r", "-z", "--name-only", branch, "--", B.SUB).split("\0")))


def tree() -> bool:
    return B.win(f'if exist "{B.BOX}\\{TREE}" (echo YES) else (echo NO)') == "YES"


def held(python: str, seconds: int = 45):
    """에디터처럼 임시 폴더의 파일 하나를 열어 두는 프로세스."""
    path = f"{B.BOX}\\{TREE}\\NS.uproject"
    code = f"f=open(r'{path}');print('open',flush=True);import time;time.sleep({seconds})"
    job = subprocess.Popen([*B.SSH, f"{B.USER}@{B.HOST}", f'"{python}" -c "{code}"'], stdout=subprocess.PIPE)
    need(job.stdout.readline().strip() == b"open", "파일을 열지 못했다")
    return job


def main() -> int:
    os.environ.update(B.NO_LFS)
    B.clean()
    before, kind, parent = B.untouched(), bundle._kind_for("NS"), P.root()
    python = B.json.loads(B.win(f"type {B.MINE}\\.ax\\config.json"))["backends"]["python"]
    token, base = secrets.token_hex(32), f"task/{WORK}/base"
    with tempfile.TemporaryDirectory(prefix="ax-1467-") as td, B.game(Path(td)).running() as rig:
        twin = Path(td) / "twin"
        twin.mkdir()

        def source(project):
            return (lambda *a: issue_span._run_git(rig.bare, *a)), str(rig.bare), "main"
        with patch("master.auth.load_token", lambda: RIG.TOKEN):
            one = two_cycles(rig, parent)
        heads = rig.heads()
        lost = next(w.branch for w in CB.read(redmine.get_issue(parent)["description"]).cycles[0].works
                    if w.result.startswith("폐기"))
        gate = B.BearerAuthMiddleware(rig.client.app.app, RIG.TOKEN, scoped=((token, B.REQUESTER_SCOPE),), node_ticket_grants=True)
        open_ = SimpleNamespace(client=SimpleNamespace(app=gate), bare=rig.bare, tmp=rig.tmp)
        with patch.object(ticket_finish, "span_source", source), patch.object(issue_infra, "project_root", lambda p: twin), \
                patch.object(ticket_finish.REC, "default_health_hook", None), \
                patch.object(issue_remote, "infra_fixes_hook", lambda repo: None), \
                L.served(open_) as ports, B.requester(*ports, token, kind) as run:
            was, near = B.state(), B.beside()

            def show(what: str, *more: str) -> tuple[int, str, str]:
                rc, said = run(what, "show", WORK, *more)
                return rc, said, said.partition("확인 값 `")[2].partition("`")[0]

            def apply(what: str, seen: str, opinion: str, *more: str) -> tuple[int, str]:
                return run(what, "apply", WORK, "--seen", seen, "--opinion", opinion, *more)

            r1, undo, seen = show("revert", "--to", "1")
            quiet = rig.heads() == heads
            r2, _ = apply("revert", seen, "시험 — 되돌리자", "--to", "1", "--reason", "필요 없다")
            back = rig.heads()
            r3, shown, seen = show("main")
            still = rig.heads() == back and redmine.get_issue(parent)["status"] != TK.CLOSED
            kept = tree() and B.win(f'dir /b /s "{B.BOX}\\{TREE}\\Binaries\\Win64\\UnrealEditor-NS.dll"').endswith(".dll")
            r4, untested = apply("main", seen, SEEN)
            job = held(python)
            r5, busy = apply("main", seen, SEEN, "--tested", TESTED)
            alone = rig.heads() == back and tree()
            job.wait(timeout=120)
            r6, done = apply("main", seen, SEEN, "--tested", TESTED)
            now, track = rig.heads(), issue_track.current(twin, parent) or {}
            inside, gone = names(rig, "main"), not tree()
            root = redmine.get_issue(parent)
            r7, again = apply("main", seen, SEEN, "--tested", TESTED)
            r8, sweep, seen = show("clean")
            r9, _ = apply("clean", seen, "시험 — 모두 지우자")
            left = rig.heads()
            saved = B.win(f'git -C "{B.BOX}\\NS" rev-parse refs/ax/pruned/{lost}')
            end, more = B.state(), B.beside() ^ near
            print(f"작업 폴더 옆에서 달라진 것: {sorted(more)}", flush=True)
            same = end == was and "editing" in was and more == {"args.json"}
            if not same:
                print(f"작업 폴더 앞\n{was}\n뒤\n{end}", flush=True)
        same_tree = RIG.git(rig.bare, "diff", "--stat", one, back[base]) == ""
    body = redmine.get_issue(parent)["description"]
    section = CB.read(body)
    kids = {w.issue: redmine.get_issue(w.issue) for c in section.cycles for w in c.works}
    note = str([j.get("notes") for j in root["journals"]][-3:])
    good = {
        "되돌릴 것을 먼저 보임": r1 == 0 and "사이클 2" in undo and "AxProbeExtra" in undo and quiet,
        "되돌림": r2 == 0 and same_tree and {k for k in back if back[k] != heads[k]} == {base}
        and [c.state for c in section.cycles] == [CB.DONE, CB.REVERTED],
        "합쳐서 실제로 빌드함": r3 == 0 and "합친 빌드 [통합] 통과" in shown and "AxProbeItem.cpp" in shown and still,
        "빌드한 폴더를 남김": kept and TREE in shown and "상점을 연다" in shown,
        "시험 결과가 없으면 멈춤": r4 == 1 and "--tested" in untested,
        "폴더가 열려 있으면 멈춤": r5 == 1 and "에디터를 닫고" in busy and alone,
        "적용함": r6 == 0 and "적용했다" in done and now["main"] != back["main"]
        and inside == {f for n in ("Item", "Shop") for f in B.files(n)} and gone,
        "마감 기록": root["status"] == TK.CLOSED and SEEN in note and TESTED in note
        and (track.get("base"), track.get("end")) == (back["main"], now["main"]),
        "두 번 적지 않음": r7 == 0 and "이미 적용했다" in again,
        "한 번에 정리": r8 == 0 and r9 == 0 and lost in sweep and set(left) == {"main"} and saved == heads[lost]
        and heads[lost] in section.cleaned,
        "작업 폴더 그대로": same,
        "임시 폴더 없음": not B.there(),
        "원래 NS 그대로": B.untouched() == before,
        "모두 닫힘": all(k["status"] == TK.CLOSED for k in kids.values()),
    }
    print(f"시험 일감 #{parent} · 하위 {', '.join(f'#{i}' for i in kids)}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print(".33 에서 적용하고 정리함" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
