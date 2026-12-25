"""`#1461` K3 — `.33` 에서 티켓 결과를 보고, 빌드가 깨지는 티켓을 버리고, 나머지를 실제 언리얼로 빌드해 머지한다.

`.33` 의 임시 폴더에 NS 를 따로 복제하고 배달 목록 그대로 놓은 명령을 부른다. 큐와 Git 원격은 이 기계의 임시 폴더에 있고 SSH
통로로 잇는다. 토큰은 요청자 범위다. Redmine 은 실물이고 시험 일감 하나와 하위 셋을 다시 돌릴 때마다 재사용한다. 워커 대신
정해 둔 코드를 커밋한다. `.33` 의 원래 NS 폴더와 Gitea 의 NS 저장소는 읽기만 하고, 임시 폴더는 끝나면 지운다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1396", HERE.parent / "1396/k4_live.py")
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)

import test_requester_tickets as T                  # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.auth import REQUESTER_SCOPE, BearerAuthMiddleware  # noqa: E402
from master.client import bundle                    # noqa: E402
from master.projects import profile                 # noqa: E402
from master.source_text import decode               # noqa: E402

L, RIG, redmine, need = P.L, P.RIG, P.redmine, P.need
L.HOST, L.USER = HOST, USER = "192.168.0.33", "user"
RIG.PROJECT = "NS"
WORK = P.WORK = "e2e-1461"
P.FIND = "ax-e2e-1461-root"
TITLE = P.TITLE = "#1461 시험 — 실제 작업이 아니다"
ROOT = P.ROOT = f"`#1461` .33 에서 확인하고 머지하는 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n클래스 셋을 만든다."
MIRROR = Path("/home/sim/ax-cluster/NS/repo")       # Gitea 의 main 을 따라가는 사본. 읽기만 한다
ORIGIN = "/var/lib/gitea/gitea-repositories/sim/ns.git"
MINE = r"C:\Users\USER\Documents\NS"                 # 사용자의 폴더. 읽기만 한다
BOX = r"C:\Users\USER\ax-e2e-1461"
SUB = "Source/NS/AxProbe"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=30"]
HEAD = """#pragma once

#include "CoreMinimal.h"
#include "UObject/Object.h"
#include "AxProbe{name}.generated.h"

/** {about} */
UCLASS()
class NS_API UAxProbe{name} : public UObject
{{
	GENERATED_BODY()

public:
	/** {about} */
	int32 Value() const;
}};
"""
BODY = """#include "AxProbe{name}.h"

int32 UAxProbe{name}::Value() const
{{
	return {value};
}}
"""
# Broken 은 읽을 수는 있지만 없는 함수를 부른다. 합친 빌드만 잡을 수 있다
JOBS = {"Item": ("물건의 값", "3"), "Shop": ("상점의 값", "5"), "Broken": ("깨지는 값", "AxProbeNoSuchFunction()")}
# 임시 원격에는 LFS 서버가 없다. C++ 빌드에 필요 없으니 LFS 파일은 받지도 올리지도 않는다
NO_LFS = {"GIT_LFS_SKIP_SMUDGE": "1", "GIT_LFS_SKIP_PUSH": "1"}
# .33 에서 명령을 부른다. 한글이 든 인자는 파일로 받는다
DRIVER = """import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).resolve().parent
given = json.loads((here / "args.json").read_text(encoding="utf-8"))
env = {**os.environ, "GIT_LFS_SKIP_SMUDGE": "1", "GIT_LFS_SKIP_PUSH": "1"}
r = subprocess.run([sys.executable, ".ax/lib/axmaster/clientside/ticket_close.py", *given], cwd=here / "NS", env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
sys.stdout.buffer.write(r.stdout)
sys.exit(r.returncode)
"""


def files(name: str) -> list[str]:
    return [f"{SUB}/AxProbe{name}.{ext}" for ext in ("h", "cpp")]


def code(path: str) -> str:
    name = Path(path).stem.removeprefix("AxProbe")
    about, value = JOBS[name]
    return (HEAD if path.endswith(".h") else BODY).format(name=name, about=about, value=value)


def specs() -> list[dict]:
    return [RIG.spec(name, target_files=files(name), classes=[f"UAxProbe{name}"], contracts="이름을 바꾸지 않는다",
                     items=[{"id": "A1", "type": "신규", "kind": "클래스", "files": files(name),
                             "target": f"class UAxProbe{name} : public UObject", "todo": f"Value() 는 {about}을 int32 로 돌려준다."}])
            for name, (about, _value) in JOBS.items()]


def win(cmd: str, *, timeout: int = 120, ok=(0,)) -> str:
    r = subprocess.run([*SSH, f"{USER}@{HOST}", cmd], capture_output=True, timeout=timeout)
    said = decode(r.stdout + r.stderr).text.strip()
    need(r.returncode in ok, f".33 — {said[-400:]}")
    return said


def there() -> bool:
    return win(f'if exist "{BOX}" (echo YES) else (echo NO)') == "YES"


def clean() -> None:
    """임시 폴더를 지운다. 빌드가 남긴 프로세스가 파일을 잡고 있을 수 있어 몇 번 다시 한다."""
    for _ in range(6):
        if not there():
            return
        win(f'rmdir /s /q "{BOX}"', timeout=300, ok=(0, 1, 2, 5, 32, 145))
        time.sleep(5)
    need(not there(), f"{BOX} 를 지우지 못했다")


def untouched() -> tuple[str, str]:
    """바뀌면 안 되는 것 — 사용자의 NS 폴더와 Gitea 의 NS 저장소."""
    mine = win(f"git -C {MINE} status --porcelain & git -C {MINE} rev-parse HEAD & git -C {MINE} branch -a & "
               f"git -C {MINE} worktree list")
    return mine, RIG.git(MIRROR, "ls-remote", ORIGIN)


def game(tmp: Path):
    """원격이 NS 의 지금 main 인 임시 프로젝트."""
    rig = T.game(tmp, work_id=WORK)
    RIG.git(rig.bare, "fetch", "-q", str(MIRROR), "+HEAD:refs/heads/main")
    RIG.git(rig.repo, "fetch", "-q", "origin", "main")
    RIG.git(rig.repo, "checkout", "-q", "--detach", "FETCH_HEAD")
    rig.main = RIG.git(rig.repo, "rev-parse", "HEAD")
    return rig


def commit_all(rig) -> None:
    """워커 대신 정해 둔 코드를 태스크 브랜치마다 커밋한다."""
    def agent(home, _cmd):
        task = next(t for t in rig.tasks() if t["status"] == "claimed")
        for f in task["target_files"]:
            (home / f).parent.mkdir(parents=True, exist_ok=True)
            (home / f).write_text(code(f), encoding="utf-8")
        return "RESULT: DONE"

    kept, real = profile.load, patch.object

    def load(project):
        return {"kind": "unreal"} if project == RIG.PROJECT else kept(project)

    with patch.object(RIG.patch, "object", lambda target, name, *a, **kw: real(target, name, load)
                      if target is profile and name == "load" else real(target, name, *a, **kw)):
        rig.execute(WORK, agent, redmine=redmine)
    bad = [(t["status"], t.get("fail_reason"), str(t.get("fail_detail"))[:300]) for t in rig.tasks() if t["status"] != "verified"]
    need(not bad and len(rig.tasks()) == len(JOBS), f"조각 — {bad}")


@contextmanager
def requester(queue: int, git: int, token: str, kind: str):
    """.33 의 임시 체크아웃 → 명령을 부르는 함수."""
    need(not there(), f"{BOX} 가 이미 있다")
    try:
        win(f'mkdir "{BOX}" && set "GIT_LFS_SKIP_SMUDGE=1" && git clone -q git://127.0.0.1:{git}/bare.git "{BOX}\\NS"', timeout=900)
        # Windows 의 git 은 git:// 로 push 할 때 이 기능 때문에 멈춘다. 운영은 SSH 라 해당이 없다
        win(f'git -C "{BOX}\\NS" config sendpack.sideband false')
        config = json.loads(win(f"type {MINE}\\.ax\\config.json"))
        config.update(kind=kind, master={"host": "127.0.0.1", "services": {"task_queue": queue}},
                      checkout={"path": rf"{BOX}\NS", "branch": "main"})
        with tempfile.TemporaryDirectory(prefix="ax-1461-box-") as td:
            ax = Path(td) / ".ax"
            lib = ax / "lib/axmaster"
            for d in bundle.payload_dirs("requester"):
                (lib / d).mkdir(parents=True, exist_ok=True)
                (lib / d / "__init__.py").write_text(bundle.PAYLOAD_INIT, encoding="utf-8")
            for dest, src in bundle.payload_pairs("requester"):
                (lib / dest).write_text(bundle.payload_text(src), encoding="utf-8")
            (ax / "config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            (ax / "token").write_text(token, encoding="utf-8")
            (Path(td) / "run.py").write_text(DRIVER, encoding="utf-8")
            put(ax, "NS")
            put(Path(td) / "run.py", ".")
        win(f'echo .ax/>> "{BOX}\\NS\\.git\\info\\exclude" & echo editing>> "{BOX}\\NS\\README.md"')
        python = config["backends"]["python"]

        def run(*args: str) -> tuple[int, str]:
            with tempfile.TemporaryDirectory(prefix="ax-1461-args-") as td:
                path = Path(td) / "args.json"
                path.write_text(json.dumps(args, ensure_ascii=False), encoding="utf-8")
                put(path, ".")
            start = time.time()
            r = subprocess.run([*SSH, f"{USER}@{HOST}", f'"{python}" -B "{BOX}\\run.py"'], capture_output=True, timeout=3600)
            said = r.stdout.decode("utf-8", "replace") + decode(r.stderr).text
            print(f"\n===== {args[0]} · 종료 코드 {r.returncode} · {time.time() - start:.0f}초\n{said}", flush=True)
            return r.returncode, said

        yield run
    finally:
        clean()


def put(src: Path, dest: str) -> None:
    to = f"{USER}@{HOST}:{BOX.replace(chr(92), '/')}/{dest}/"
    r = subprocess.run(["scp", "-q", "-r", *SSH[1:], str(src), to], capture_output=True, timeout=120)
    need(r.returncode == 0, f".33 로 복사 — {decode(r.stderr).text[-300:]}")


def state() -> str:
    """작업 폴더에서 바뀌면 안 되는 것 — 고치던 파일, 지금 커밋과 브랜치, 폴더 목록."""
    return win(f'git -C "{BOX}\\NS" diff & git -C "{BOX}\\NS" status --porcelain & git -C "{BOX}\\NS" rev-parse HEAD & '
               f'git -C "{BOX}\\NS" branch & git -C "{BOX}\\NS" worktree list & dir /b "{BOX}\\NS"')


def beside() -> set[str]:
    """작업 폴더 옆에 있는 것."""
    return set(win(f'dir /b "{BOX}"').splitlines())


def tree() -> bool:
    """합쳐 본 임시 폴더가 남아 있나."""
    return win(f'if exist "{BOX}\\ax-cycle-{WORK}" (echo YES) else (echo NO)') == "YES"


def main() -> int:
    os.environ.update(NO_LFS)
    clean()
    before, kind, parent = untouched(), bundle._kind_for("NS"), P.root()
    token, base = secrets.token_hex(32), f"task/{WORK}/base"
    with tempfile.TemporaryDirectory(prefix="ax-1461-") as td, game(Path(td)).running() as rig:
        with patch("master.auth.load_token", lambda: RIG.TOKEN):
            got = rig.register(specs(), title=TITLE, original_request="#1461 시험이다. 실제 작업이 아니다.", redmine=redmine,
                               prefill=False, parent_issue=parent, confirm=True)
            need(got.ok, f"등록 — {got}")
            P.refresh(rig)
            commit_all(rig)
        heads = rig.heads()
        need(heads[base] == rig.main and len(heads) == 2 + len(JOBS), f"브랜치 — {heads}")
        gate = BearerAuthMiddleware(rig.client.app.app, RIG.TOKEN, scoped=((token, REQUESTER_SCOPE),), node_ticket_grants=True)
        open_ = SimpleNamespace(client=SimpleNamespace(app=gate), bare=rig.bare, tmp=rig.tmp)
        broken = next(t["ticket_id"] for t in rig.tasks() if files("Broken")[0] in t["target_files"])
        with L.served(open_) as ports, requester(*ports, token, kind) as run:
            was, near = state(), beside()

            def show() -> tuple[int, str, str]:
                rc, said = run("show", WORK)
                return rc, said, said.partition("확인 값 `")[2].partition("`")[0]

            rc1, first, seen = show()
            quiet = rig.heads() == heads and redmine.get_issue(broken)["status"] != TK.CLOSED
            kept = tree()
            rc2, _ = run("drop", WORK, "--ticket", str(broken), "--seen", seen, "--reason", "빌드가 깨진다", "--opinion", "이건 버리자")
            held = rig.heads() == heads
            rc3, second, seen = show()
            rc4, _ = run("merge", WORK, "--seen", seen, "--opinion", "나머지는 좋다")
            end = state()
            more = beside() ^ near                  # 시험이 명령에 넘긴 인자 파일 하나만 늘어야 한다
            print(f"작업 폴더 옆에서 달라진 것: {sorted(more)}", flush=True)
            same = end == was and "editing" in was and more == {"args.json"}
            if not same:
                print(f"작업 폴더 앞\n{was}\n뒤\n{end}", flush=True)
        now = rig.heads()
        names = set(filter(None, RIG.git(rig.bare, "ls-tree", "-r", "-z", "--name-only", base, "--", SUB).split("\0")))
    cycle = CB.read(redmine.get_issue(parent)["description"]).cycles[-1]
    kids = {w.issue: redmine.get_issue(w.issue) for w in cycle.works}
    dropped = [w for w in cycle.works if w.result.startswith("폐기")]
    open_root = redmine.get_issue(parent)["status"] != TK.CLOSED
    said = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not said.startswith("[주의]"), said)
    good = {
        "티켓 셋을 보임": all(f"#{i}" in first for i in kids) and "A1" in first and len(kids) == len(JOBS),
        "합친 빌드가 실패를 잡음": rc1 == 1 and "합친 검사가 통과하지 못했다" in first and kept
        and "AxProbeBroken.cpp" in first and "AxProbeNoSuchFunction" in first,
        "보기만으로는 그대로": quiet,
        "하나만 버림": rc2 == 0 and held and [w.issue for w in dropped] == [broken] and "빌드가 깨진다" in dropped[0].result,
        "나머지 빌드 통과": rc3 == 0 and "합친 검사 통과" in second,
        "머지함": rc4 == 0 and now[base] != heads[base] and names == {f for n in ("Item", "Shop") for f in files(n)},
        "다른 브랜치 그대로": {k: v for k, v in now.items() if k != base} == {k: v for k, v in heads.items() if k != base},
        "사이클 완료": (cycle.state, cycle.end_rev, cycle.opinion) == (CB.DONE, now[base], "나머지는 좋다"),
        "하위만 닫힘": open_root and all(k["status"] == TK.CLOSED for k in kids.values()),
        "작업 폴더 그대로": same,
        "임시 폴더 없음": not there(),
        "원래 NS 그대로": untouched() == before,
    }
    print(f"시험 일감 #{parent} · 하위 {', '.join(f'#{i}' for i in kids)} · 버린 것 #{broken}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print(".33 에서 빌드하고 머지함" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
