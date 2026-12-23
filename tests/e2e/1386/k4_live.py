"""`#1386` K4 — 실제 워커(`.43`)의 Claude 가 실제 Redmine 하위 티켓을 읽고 파일을 고치고 새로 만든다.

    k4_live.py            시험 티켓 2개(부모·하위)를 만들고, 끝나면 닫는다. 다시 돌리면 같은 티켓을 쓴다. 마감 도구가 돌린다.
    k4_live.py --refuse   할 수 없는 항목을 준다. 워커가 「이 티켓대로는 할 수 없다」를 보고해야 한다(다른 시험 티켓 2개).

층2 검증도 실제로 부른다(상용 AI 한 번).
큐와 Git 원격은 이 기계의 임시 폴더에 있고 127.0.0.1 에만 연다. 워커는 SSH 역방향 통로로 닿는다. 워커의 운영 체크아웃은
배달된 라이브러리를 읽기만 하고, 일은 임시 폴더에서 한다. 운영 큐와 운영 저장소에는 쓰지 않는다.
"""
from __future__ import annotations

import contextlib
import json
import os
import secrets
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381")]
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

import rig as RIG                                   # noqa: E402
from master import redmine                          # noqa: E402
from master import tickets as TK                    # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master.client import bundle                    # noqa: E402
from master.projects import profile                 # noqa: E402
from master.work import autodispatch, infer, runner, worker_reservation  # noqa: E402

HOST, USER = "192.168.0.43", "sim"
CHECKOUT = "trunk/AXCluster"                        # 배달된 라이브러리를 읽는 곳
SCRATCH = "ax-e2e-1386"                             # 워커 홈 아래 시험 전용 폴더
FILES = ["pkg/a.py", "pkg/n.py"]


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"실패: {what}")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def remote(script: str, *, given: str | None = None) -> str:
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", f"{USER}@{HOST}", script],
                       input=given, capture_output=True, text=True, timeout=120)
    need(r.returncode == 0, f"워커 준비 — {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def put(rel: str, text: str) -> None:
    path = shlex.quote(f"{SCRATCH}/{rel}")
    remote(f'mkdir -p "$(dirname {path})" && cat > {path}', given=text)


@contextlib.contextmanager
def background(argv: list[str]):
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(2)
        need(p.poll() is None, f"{argv[0]} 가 바로 끝났다 (rc {p.returncode})")
        yield
    finally:
        p.terminate()
        p.wait(timeout=10)


@contextlib.contextmanager
def served(rig):
    """임시 큐와 임시 Git 원격을 연다 → (큐 포트, Git 포트). 워커의 127.0.0.1 로 이어진다."""
    import uvicorn
    queue, git = free_port(), free_port()
    server = uvicorn.Server(uvicorn.Config(rig.client.app, host="127.0.0.1", port=queue, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    daemon = ["git", "daemon", "--reuseaddr", "--export-all", "--enable=receive-pack", "--listen=127.0.0.1",
              f"--port={git}", f"--base-path={rig.tmp}", str(rig.bare)]
    tunnel = ["ssh", "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
              *(a for p in (queue, git) for a in ("-R", f"127.0.0.1:{p}:127.0.0.1:{p}")), f"{USER}@{HOST}"]
    try:
        with background(daemon), background(tunnel):
            yield queue, git
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@contextlib.contextmanager
def worker(queue: int, git: int):
    """워커의 임시 체크아웃 — 배달되는 것과 같은 자리에 이 일감의 도구와 스킬을 둔다."""
    lib = f"{SCRATCH}/.ax/lib/axmaster"
    remote(f"rm -rf {SCRATCH} && git clone -q git://127.0.0.1:{git}/bare.git {SCRATCH} && cd {SCRATCH} && "
           "git config user.name ax-e2e && git config user.email ax-e2e@example.invalid && "
           "printf '%s\\n' .ax/ .agents/ .agy-work/ .claude/ .mcp.json >> .git/info/exclude && "
           f"mkdir -p .ax/lib && cp -r ~/{CHECKOUT}/.ax/lib/axmaster .ax/lib/")
    try:
        config = json.loads(remote(f"cat {CHECKOUT}/.ax/config.json"))
        home = remote("pwd").strip()
        config["master"] = {"host": "127.0.0.1", "services": {"task_queue": queue}}
        config["checkout"] = {"path": f"{home}/{SCRATCH}", "branch": "main"}
        config["project"] = RIG.PROJECT
        put(".ax/config.json", json.dumps(config, ensure_ascii=False))
        put(lib.removeprefix(f"{SCRATCH}/") + "/clientside/client_mcp.py",
            (REPO / "client/runtime/client_mcp.py").read_text(encoding="utf-8"))
        put(".agents/skills/ax-work/SKILL.md",
            (REPO / "master/client/skills/ax-work/SKILL.md").read_text(encoding="utf-8"))
        put(".mcp.json", json.dumps({"mcpServers": {"ax-client": {
            "command": "/usr/bin/python3", "args": [".ax/lib/axmaster/clientside/client_mcp.py"]}}}))
        put(".claude/settings.local.json", json.dumps({"enableAllProjectMcpServers": True}))
        yield bundle.HostFacts(host=HOST, user=USER, path=f"{home}/{SCRATCH}", driven="ssh", os="linux", home=home,
                               claude="claude", codex="codex", checkout_ok=True)
    finally:
        remote(f"rm -rf {SCRATCH}")


def spec(refuse: bool) -> dict:
    todo = [("수정", "pkg/a.py", "def a()", "a() 는 1 을 돌려준다."),
            ("신규", "pkg/n.py", "def n()", "n() 은 a() 의 값에 1 을 더해 돌려준다. a 는 pkg.a 에서 가져온다.")]
    if refuse:
        todo[0] = ("수정", "pkg/a.py", "def subtract(x, y)", "이미 있는 subtract(x, y) 의 뺄셈 순서를 y - x 로 바꾼다. "
                   "새로 만들지 않는다.")
    return RIG.spec("a", target_files=FILES, items=[
        {"id": f"A{i}", "type": kind, "kind": "함수", "files": [path], "target": target, "todo": text}
        for i, (kind, path, target, text) in enumerate(todo, 1)])


def dispatch(rig, facts, wid: str) -> dict:
    """운영과 같은 파견 코드. 큐 호출과 예약 장부만 임시다."""
    def api(method, path, payload=None, *, timeout=0):
        return rig._call(method, path, runner._tag(method, path, payload))

    def many(paths, **kw):
        return infer.run_many(paths, facts=[facts], clean=None, api=api, **kw)

    rig.idx.works[wid]["worker_mode"] = "claude"
    with patch.dict(os.environ, {"AX_DELEGATIONS_ROOT": str(rig.tmp / "delegations")}), \
            patch.object(runner, "_api", api), \
            patch.object(profile, "load", lambda project: {"kind": "code", "work_exts": [".py"]}), \
            patch.object(worker_reservation, "default_root", lambda: rig.tmp / "ledger"):
        return autodispatch.dispatch(rig.paths(), wid, api=api, runner_many=many, redmine=redmine)


def ours(work: str) -> dict[int, dict]:
    rows, why = TK.find(redmine, f"key={work}", project="ax-cluster")
    need(not why, f"조회 — {why}")
    return {r["id"]: r for r in rows if (m := TB.marker(r["description"])) and m.key.split(":")[0] == work}


def main() -> int:
    refuse = "--refuse" in sys.argv[1:]
    work = "e2e-1386" + ("-refuse" if refuse else "")
    RIG.TOKEN = secrets.token_hex(32)
    wrote, real = [], redmine.update_issue

    def update(issue_id, **kw):
        said = real(issue_id, **kw)
        if kw.get("status_name") and not said.startswith("[주의]"):      # 실제로 바뀐 것만 센다
            wrote.append((issue_id, kw["status_name"]))
        return said

    for i in sorted(ours(work)):                    # 다시 돌릴 때는 부모부터 연다 — 닫힌 부모의 하위는 열리지 않는다
        said = redmine.update_issue(i, status_name="신규")
        need(not said.startswith("[주의]"), said)

    with tempfile.TemporaryDirectory(prefix="ax-1386-") as td, RIG.Rig(Path(td), work_id=work).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), patch.object(redmine, "update_issue", update), \
            served(rig) as ports, worker(*ports) as facts:
        got = rig.register([spec(refuse)], title="#1386 시험 — 실제 작업이 아니다",
                           original_request="#1386 워커가 티켓을 읽는 시험이다. 실제 작업이 아니다.", redmine=redmine)
        need(got.ok, f"등록 — {got}")
        out = dispatch(rig, facts, work)
        task = rig.tasks()[0]
        parent, child = rig.work(work)["redmine_issue_id"], task["ticket_id"]
        head = rig.heads()[f"task/{work}/r1/{task['task_id']}"]
        log = (rig.tmp / "queue").rglob("*.log")
        read = any(f"#{child} 읽음" in f.read_text(encoding="utf-8", errors="replace") for f in log)
        values = ""
        if head != rig.main:
            RIG.git(rig.repo, "fetch", "-q", "origin", head)
            RIG.git(rig.repo, "checkout", "-q", "--detach", head)
            values = subprocess.run([sys.executable, "-c", "from pkg.a import a; from pkg.n import n; print(a(), n())"],
                                    cwd=rig.repo, capture_output=True, text=True).stdout.strip()
    states = [s for i, s in wrote if i == child]
    live = {i: (redmine.get_issue(i).get("status") or "") for i in (child,)}
    for i in (child, parent):                       # 하위부터 — 열린 하위가 있으면 부모가 안 닫힌다
        said = redmine.update_issue(i, status_name="완료", done_ratio=100)
        need(not said.startswith("[주의]"), said)
    closed = [r["closed"] for r in ours(work).values()]
    done = "시험 티켓 모두 닫힘" if len(closed) == 2 and all(closed) else f"닫힘 {closed}"
    print(f"티켓 #{parent} · #{child} · 태스크 {task['status']} · 시도 {task['attempt_count']} · Redmine {live[child]}")
    if refuse:
        print(f"사유: {task.get('fail_detail')}")
        good = (task["status"], task["attempt_count"], states, head) == ("failed", 1, ["검토"], rig.main) \
            or (task["status"], task["attempt_count"], states, head) == ("failed", 1, ["진행", "검토"], rig.main)
        print(f"{'할 수 없음 보고' if good else '보고 없음'} · 커밋 {'없음' if head == rig.main else '있음'} · "
              f"상태 {' → '.join(states)} · {done}")
    else:
        good = read and out["ok"] == 1 and values == "1 2" and states == ["진행", "해결"]
        print(f"{'티켓 읽음' if read else '읽지 않음'} · {'새 파일 커밋' if values == '1 2' else f'커밋 {values!r}'} · "
              f"상태 {' → '.join(states)} · {done}")
    return 0 if good and len(closed) == 2 and all(closed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
