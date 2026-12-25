"""`#1498` K4 — `.33` 에서 등록부터 정리까지, 사이에 만든 에셋과 함께 한 번에 메인 브랜치에 적용한다.

티켓 하나를 버리고 머지한 뒤 에셋 커밋을 올리고, 다음 사이클을 그 위에서 열어 머지하고, 적용한다. 명령과 등록 도구와 훅은
`.33` 의 임시 복제본에서 실제 파이썬으로 부르고 빌드도 실제 언리얼이다. 워커 정리는 `.2` 와 `.43` 의 임시 복제본에 실제 SSH 로
한다. 조건은 `tests/e2e/1479/k4_flow33.py` 와 같다. 큐와 Git 원격은 이 기계의 임시 폴더에 있고, Redmine 은 실물이며 시험
일감을 다시 돌릴 때마다 재사용한다. 워커의 커밋과 사용자의 말은 시험이 대신 만든다. 원래의 NS 폴더 셋과 Gitea 의 NS 저장소는
읽기만 한다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import secrets
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SPOOL = tempfile.TemporaryDirectory(prefix="ax-1498-spool-")
os.environ["AX_DISPATCH_SPOOL"] = SPOOL.name        # 시험이 운영 파견 서비스를 깨우지 않게 한다

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1479", HERE.parent / "1479/k4_flow33.py")
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)

from master import cycle_block as CB                # noqa: E402
from master import issue_infra, issue_remote, issue_span  # noqa: E402
from master import spec_block as SB                 # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.client import bundle                    # noqa: E402
from master.context_synth import issue_track        # noqa: E402
from master.source_text import decode               # noqa: E402
from master.work import register, ticket_finish, worker_clean  # noqa: E402

F, C, A, B, Q = G.F, G.C, G.A, G.B, G.Q
P, L, RIG, redmine, need = B.P, B.L, B.RIG, B.redmine, B.need
WORK = P.WORK = B.WORK = A.WORK = "e2e-1498"
BASE = f"task/{WORK}/base"
P.FIND = "ax-e2e-1498-root"
TITLE = P.TITLE = "#1498 시험 — 실제 작업이 아니다"
P.ROOT = SB.put(f"`#1498` 에셋을 함께 적용하는 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n클래스를 만든다.", A.SPEC)
B.BOX = C.B.BOX = r"C:\Users\USER\ax-e2e-1498"
A.TREE = f"ax-review-{WORK}"
B.JOBS.clear()
B.JOBS.update(Item=("물건의 값", "3"), Shop=("상점의 값", "5"), Unused=("쓰지 않을 값", "7"), Late=("나중 값", "9"))
FIRST, SECOND, DROPPED = ("Item", "Shop", "Unused"), ("Late",), "Unused"
DOOR = 41498                                        # 워커에서 임시 원격에 닿는 포트. `.2` 의 윈도우가 예약한 범위 밖이다
ASSET = "Content/AxProbe/AxProbeTable.uasset"
# (주소, 계정, 임시 복제본, 원래 NS 폴더)
WORKERS = (("192.168.0.2", "janus", r"C:\Users\janus\ax-e2e-1498", r"C:\trunk\NS"),
           ("192.168.0.43", "sim", "/home/sim/ax-e2e-1498", "/home/sim/trunk/NS"))


def on(host: str, user: str, cmd: str, *, ok=(0,), timeout: int = 600) -> str:
    """워커에서 명령을 부른다."""
    r = subprocess.run([*B.SSH, f"{user}@{host}", cmd], capture_output=True, timeout=timeout)
    said = decode(r.stdout + r.stderr).text.strip()
    need(r.returncode in ok, f"{host} — {said[-300:]}")
    return said


def originals() -> list[str]:
    """바뀌면 안 되는 워커의 원래 폴더."""
    return [on(h, u, " && ".join(f'git -C "{mine}" {c}' for c in ("status --porcelain", "rev-parse HEAD", "branch -a")))
            for h, u, _box, mine in WORKERS]


def drop_box(host: str, user: str, box: str) -> None:
    on(host, user, f'if exist "{box}" rmdir /s /q "{box}"' if ":" in box else f'rm -rf "{box}"')


@contextmanager
def workers(git: int, heads: dict):
    """워커마다 그 작업의 브랜치와 추적 참조가 남은 임시 복제본을 둔다. 하나는 태스크 브랜치에 서 있다."""
    mine = sorted(b for b in heads if b != "main")
    doors = [L.background([*B.SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{DOOR}:127.0.0.1:{git}", f"{u}@{h}"])
             for h, u, _box, _mine in WORKERS]
    try:
        with doors[0], doors[1]:
            for host, user, box, _mine in WORKERS:
                drop_box(host, user, box)
                skip = 'set "GIT_LFS_SKIP_SMUDGE=1" &&' if ":" in box else "GIT_LFS_SKIP_SMUDGE=1"
                on(host, user, f'{skip} git clone -q git://127.0.0.1:{DOOR}/bare.git "{box}"', timeout=900)
                on(host, user, " && ".join(f'git -C "{box}" branch -q --no-track {b} origin/{b}' for b in mine))
            host, user, box, _mine = WORKERS[1]
            on(host, user, f'git -C "{box}" switch -q {mine[-1]}')
            yield
    finally:
        for host, user, box, _mine in WORKERS:
            drop_box(host, user, box)


def refs(host: str, user: str, box: str) -> list[str]:
    """그 복제본에 남은 이 작업의 브랜치와 추적 참조."""
    q = '"' if ":" in box else "'"
    said = on(host, user, f'git -C "{box}" for-each-ref --format={q}%(refname){q}')
    return [r for r in said.split() if f"task/{WORK}/" in r]


def guard(python: str, rel: str) -> str:
    """`.33` 의 수정 전 훅에 파일 하나를 고친다고 묻는다 → 막은 까닭. 열어 주면 빈 글."""
    root = f"{B.BOX}\\NS"
    given = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "cwd": root, "session_id": G.SESSION,
             "tool_input": {"file_path": f"{root}\\{rel}"}}
    r = subprocess.run([*B.SSH, f"{B.USER}@{B.HOST}", f'"{python}" -B "{root}\\.claude\\hooks\\source_guard.py"'],
                       input=json.dumps(given).encode(), capture_output=True, timeout=60)
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    return out.get("hookSpecificOutput", {}).get("permissionDecisionReason") or out.get("systemMessage", "")


def main() -> int:
    os.environ.update(B.NO_LFS)
    B.clean()
    before, kind, others, parent = B.untouched(), bundle._kind_for("NS"), originals(), P.root()
    python = json.loads(B.win(f"type {B.MINE}\\.ax\\config.json"))["backends"]["python"]
    token = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="ax-1498-") as td, B.game(Path(td)).running() as rig:
        def source(project):
            return (lambda *a: issue_span._run_git(rig.bare, *a)), str(rig.bare), "main"

        def post(url, body, *, token=None, method="POST"):
            return rig._call(method, url.removeprefix(register.DEFAULT_QUEUE), body or None)

        gate = B.BearerAuthMiddleware(rig.client.app.app, RIG.TOKEN, scoped=((token, B.REQUESTER_SCOPE),), node_ticket_grants=True)
        open_ = SimpleNamespace(client=SimpleNamespace(app=gate), bare=rig.bare, tmp=rig.tmp)
        twin = Path(td) / "NS"
        with patch.object(ticket_finish, "span_source", source), patch.object(issue_infra, "project_root", lambda p: twin), \
                patch.object(ticket_finish.REC, "default_health_hook", None), patch.object(register, "_post", post), \
                patch.object(issue_remote, "infra_fixes_hook", lambda repo: None), \
                Q.served(token) as projects, L.served(open_) as ports, B.requester(*ports, token, kind) as run:
            F.add_port(projects)
            C.hooks()

            def git(cmd: str) -> str:
                return B.win(f'git -C "{B.BOX}\\NS" {cmd}')

            def at() -> tuple[str, str]:
                return git("branch --show-current"), git("rev-parse HEAD")

            def approve(script: str, *args: str, text: str, tested: bool = False) -> tuple[str, bool, str]:
                """보이고, 사용자의 말을 넣고, 승인한다 → (보인 글, 됐나, 끝난 글)."""
                *step, what = args
                rc, look = run(script, *step, "show", WORK)
                need(rc == 0, f"{script} {step} show — {look[-400:]}")
                yes = G.say(python, text)
                rc, said = run(script, *step, what, WORK, "--seen", look.partition("확인 값 `")[2].partition("`")[0],
                               "--said", yes, *(("--tested", yes) if tested else ()))
                return look, rc == 0, said

            def enroll(tool: str, text: str, **ask) -> None:
                """초안을 받고 확정한다."""
                draft = F.tool(python, tool, **ask, prompt_id=G.say(python, "시험 — 티켓을 나눠 줘"))
                need(bool(draft.get("draft")), f"초안 — {draft}")
                got = F.tool(python, tool, **ask, draft=draft["draft"], prompt_id=G.say(python, text))
                need(got.get("ok") is True, f"등록 — {got}")

            def work(no: int, start: str) -> None:
                A.refresh(rig, no, start)
                with patch("master.auth.load_token", lambda: RIG.TOKEN):
                    A.commit(rig, no)

            # 등록하고 작업 폴더를 바꾼다. 고치던 것이 있으면 바꾸지 않는다
            enroll("register_work", "시험 — 이대로 등록하자", title=TITLE, specs=A.specs(FIRST), parent_issue=parent, prefill=False,
                   original_request="#1498 시험이다. 실제 작업이 아니다.")
            was = at()
            rc, said = run("ticket_folder.py", "work", WORK)
            refused = rc != 0 and "README.md" in said and at() == was
            git("checkout -q -- README.md")
            rc, _ = run("ticket_folder.py", "work", WORK)
            moved = rc == 0 and at() == (BASE, rig.heads()[BASE])
            busy = guard(python, r"Config\DefaultGame.ini")
            work(1, rig.main)
            # 하나를 버리고 머지한다
            rc, look = run("ticket_close.py", "show", WORK)
            need(rc == 0, "결과 보기")
            unused = next(t["ticket_id"] for t in rig.tasks() if B.files(DROPPED)[0] in t["target_files"])
            yes = G.say(python, "시험 — 쓰지 않는 것은 버리자")
            rc, _ = run("ticket_close.py", "drop", WORK, "--ticket", str(unused), "--seen",
                        look.partition("확인 값 `")[2].partition("`")[0], "--reason", "쓰지 않는다", "--said", yes)
            need(rc == 0, "버리기")
            _, merged, _ = approve("ticket_close.py", "merge", text="시험 — 나머지는 머지하자")
            latest = at() == (BASE, rig.heads()[BASE])
            opened, closed = guard(python, r"Config\DefaultGame.ini"), guard(python, r"Source\NS\NS.cpp")
            # 에셋을 만들어 올린다
            with tempfile.TemporaryDirectory(prefix="ax-1498-asset-") as box:
                made = Path(box) / Path(ASSET).name
                made.write_bytes(b"\0" + os.urandom(2048))
                B.win(f'mkdir "{B.BOX}\\NS\\Content\\AxProbe"')
                B.put(made, "NS/Content/AxProbe")
            git(f'add "{ASSET}"')
            git('-c user.name=ax-e2e -c user.email=ax-e2e@example.invalid commit -q -m "ax-e2e asset"')
            asset = at()[1]
            look, pushed, _ = approve("ticket_apply.py", "push", "apply", text="시험 — 표가 열린다, 올리자", tested=True)
            pushed = pushed and ASSET in look and rig.heads()[BASE] == asset
            # 다음 사이클
            enroll("improve_work", "시험 — 하나 더 만들자", work_id=WORK, round=2, specs=A.specs(SECOND))
            work(2, asset)
            _, again, _ = approve("ticket_close.py", "merge", text="시험 — 이것도 머지하자")
            again = again and at() == (BASE, rig.heads()[BASE])
            heads = rig.heads()
            with workers(ports[1], heads):
                dirty = [bool(refs(h, u, box)) for h, u, box, _mine in WORKERS]
                look, applied, said = approve("ticket_apply.py", "main", "apply", text="시험 — 잘 된다, 적용하자", tested=True)
                shown = "적용하면 지울 브랜치" in look and all(b in look for b in heads if b != "main") and ASSET in look
                now, home = rig.heads(), at()
                here = [r for r in git('for-each-ref "--format=%(refname)"').split() if r.startswith((f"refs/heads/task/{WORK}/", f"refs/remotes/origin/task/{WORK}/"))]
                track = issue_track.current(twin, parent) or {}
                inside = A.names(rig, "main"), RIG.git(rig.bare, "ls-tree", "-r", "-z", "--name-only", "main", "--", ASSET).strip("\0")
                ours = [(h, u, box, "ssh", "worker", "always") for h, u, box, _mine in WORKERS]
                with patch.object(bundle, "workshops", lambda _project: ours):
                    swept = worker_clean.run(rig.paths())
                left = [r for h, u, box, _mine in WORKERS for r in refs(h, u, box)]
                stands = {on(h, u, f'git -C "{box}" branch --show-current') for h, u, box, _mine in WORKERS}
    root = redmine.get_issue(parent)
    section = CB.read(root["description"])
    kids = {w.issue: redmine.get_issue(w.issue) for c in section.cycles for w in c.works}
    notes = [str(j.get("notes") or "") for j in root["journals"] if "워커 PC" in str(j.get("notes") or "")]
    want = {f for n in ("Item", "Shop", "Late") for f in B.files(n)}
    good = {
        "고치던 것이 있으면 폴더를 바꾸지 않음": refused,
        "등록 뒤 분산작업 브랜치로 바꿈": moved,
        "버리고 머지함": merged and latest,
        "Config 만 사이클 사이에 열림": "수정이 막혔다" in busy and opened == "" and "다음 사이클" in closed,
        "에셋을 올림": pushed and len(section.pushes) == 1 and section.pushes[0].commit == asset and "표가 열린다" in section.pushes[0].said,
        "다음 사이클이 그 위에서 열림": again and section.cycles[1].start_rev == asset,
        "지울 브랜치를 먼저 보임": shown,
        "한 번에 적용함": applied and inside == (want, ASSET),
        "마감 추적에 에셋 커밋": asset in [h["sha"] for h in track.get("hashes") or ()],
        "원격 정리": set(now) == {"main"} and bool(section.cleaned),
        ".33 정리": not here and home == ("main", now["main"]),
        "워커 정리": all(dirty) and swept == {"finished": 1, "left": 0} and not left and stands == {"main"},
        "워커 결과를 Root 에 적음": bool(notes) and all(h in notes[-1] for h, *_ in WORKERS),
        "모두 닫힘": root["status"] == TK.CLOSED and len(kids) == 4 and all(k["status"] == TK.CLOSED for k in kids.values()),
        "임시 폴더 없음": not B.there(),
        "원래 NS 그대로": B.untouched() == before and originals() == others,
    }
    print(f"시험 일감 #{parent} · 하위 {', '.join(f'#{i}' for i in kids)} · 에셋 커밋 {asset[:12]} · 워커 남은 것 {left}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("한 번에 적용하고 세 곳을 정리함" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
