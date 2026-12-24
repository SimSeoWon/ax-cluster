"""`#1459` K3 — `.33` 의 실제 파이썬으로 새 등록 도구를 띄워 티켓을 요청해 본다.

`.33` 의 임시 폴더에 이 일감의 도구 하나와 설정만 두고 MCP 로 부른다. 요청은 SSH 통로로 이 기계의 시험 서버에 닿는다.
서버는 운영과 같은 등록 통로와 토큰 검사를 쓰고, 큐와 Git 원격은 임시 폴더에 있다. Redmine 은 실물이고 시험 일감 하나를
다시 돌릴 때마다 재사용한다. 워커에 맡기지 않는다. 게임 저장소와 배달된 폴더는 건드리지 않는다.
"""
from __future__ import annotations

import importlib.util
import json
import secrets
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1396", HERE.parent / "1396/k4_live.py")
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)

import test_requester_tickets as T                  # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master.auth import REQUESTER_SCOPE, BearerAuthMiddleware  # noqa: E402
from master.projects.register_route import RegisterApp         # noqa: E402
from master.work import register                    # noqa: E402

L, RIG, redmine, need = P.L, P.RIG, P.redmine, P.need
HOST, USER = "192.168.0.33", "user"
SCRATCH = "ax-e2e-1459"                             # .33 의 홈 아래 시험 전용 폴더
WORK = P.WORK = "e2e-1459"
P.FIND = "ax-e2e-1459-root"
TITLE = P.TITLE = "#1459 시험 — 실제 작업이 아니다"
ROOT = P.ROOT = f"`#1459` .33 에서 티켓을 요청하는 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n값을 고친다."
ASK = "#1459 .33 에서 요청하는 시험이다. 실제 작업이 아니다."
PY = r"%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]


def win(cmd: str) -> str:
    r = subprocess.run([*SSH, f"{USER}@{HOST}", cmd], capture_output=True, timeout=60)
    need(r.returncode == 0, f".33 — {(r.stderr or r.stdout).decode('cp949', 'replace').strip()[-300:]}")
    return r.stdout.decode("cp949", "replace").strip()


def there() -> bool:
    return win(f'if exist "%USERPROFILE%\\{SCRATCH}" (echo YES) else (echo NO)') == "YES"


def clean() -> None:
    if there():
        win(f'rmdir /s /q "%USERPROFILE%\\{SCRATCH}"')


@contextmanager
def served(token: str):
    """운영과 같은 등록 통로와 토큰 검사를 127.0.0.1 에 열고 .33 의 127.0.0.1 로 잇는다 → 포트."""
    import uvicorn

    async def nothing(scope, receive, send):
        await send({"type": "http.response.start", "status": 404, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    port = L.free_port()
    app = BearerAuthMiddleware(RegisterApp(nothing), secrets.token_hex(32), scoped=((token, REQUESTER_SCOPE),))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    tunnel = [*SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{port}:127.0.0.1:{port}", f"{USER}@{HOST}"]
    try:
        with L.background(tunnel):
            yield port
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@contextmanager
def requester(port: int, token: str):
    """.33 의 임시 폴더에서 등록 도구를 MCP 서버로 띄운다 → 도구를 부르는 함수."""
    clean()
    try:
        with tempfile.TemporaryDirectory(prefix="ax-1459-box-") as td:
            box = Path(td) / SCRATCH
            (box / ".ax").mkdir(parents=True)
            (box / ".ax/config.json").write_text(json.dumps({
                "project": RIG.PROJECT, "master": {"host": "127.0.0.1", "services": {"projects": port}},
                "this_host": {"host": HOST, "os": "windows"}}), encoding="utf-8")
            (box / ".ax/token").write_text(token, encoding="utf-8")
            (box / "client_mcp.py").write_bytes((T.REPO / "client/runtime/client_mcp.py").read_bytes())
            r = subprocess.run(["scp", "-q", "-r", *SSH[1:], str(box), f"{USER}@{HOST}:"], capture_output=True, timeout=60)
            need(r.returncode == 0, f".33 로 복사 — {r.stderr.decode('cp949', 'replace')[-300:]}")
        p = subprocess.Popen([*SSH, f"{USER}@{HOST}", f'cd /d "%USERPROFILE%\\{SCRATCH}" && "{PY}" -B client_mcp.py'],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        seq = [0]

        def rpc(method: str, params: dict) -> dict:
            seq[0] += 1
            msg = {"jsonrpc": "2.0", "id": seq[0], "method": method, "params": params}
            p.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
            p.stdin.flush()
            line = p.stdout.readline()
            need(bool(line), f".33 의 도구가 답하지 않았다 — {method}")
            got = json.loads(line.decode("utf-8"))
            need(got.get("id") == seq[0] and "result" in got, f"{method} — {got}")
            return got["result"]

        def call(tool: str, **args) -> dict:
            text = rpc("tools/call", {"name": tool, "arguments": args})["content"][0]["text"]
            try:
                return json.loads(text)
            except ValueError:
                return {"ok": False, "error": text}

        try:
            rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1"}})
            call.tools = {t["name"]: t["inputSchema"]["properties"] for t in rpc("tools/list", {})["tools"]}
            yield call
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()
    finally:
        clean()


def main() -> int:
    parent, token = P.root(), secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="ax-1459-") as td, T.game(Path(td), work_id=WORK).running() as rig, \
            served(token) as port, requester(port, token) as call:
        def post(url, body, *, token=None, method="POST"):
            return rig._call(method, url.removeprefix(register.DEFAULT_QUEUE), body or None)

        def left():
            return rig.heads(), len(rig.idx.works), redmine.get_issue(parent)["description"]

        ask = {"title": TITLE, "original_request": ASK, "parent_issue": parent}
        with patch.object(register, "_post", post):
            before = left()
            shown = call("register_work", **ask, specs=[T.piece()])
            need(shown.get("draft"), f"초안 — {shown}")
            print(f"[초안] {shown['tickets'][0]['body']}\n", flush=True)
            wrong = call("register_work", **ask, specs=[T.piece(target="UItem::Nope")])
            other = call("register_work", **ask, specs=[T.piece(todo="3 을 돌려준다")], draft=shown["draft"])
            two = [T.new_class("Shop"), {**T.new_class("Bag"), "separate": ["Shop"]}]
            unsaid = call("register_work", **ask, specs=two)
            zero = call("register_work", **ask, specs=two, prefill=True)
            quiet = left() == before
            made = call("register_work", **ask, specs=[T.piece()], draft=shown["draft"])
            need(made.get("ok") is True, f"확정 — {made}")
            branch = f"task/{WORK}/base"
            born = rig.heads() == {"main": rig.main, branch: rig.main}
            ticket = TB.parse(redmine.get_issue(parent)["description"])
            rig.idx.works[WORK]["merge_status"] = "ready_for_review"    # 워커와 머지는 이 시험이 보는 일이 아니다
            T.close_cycle(rig, redmine, WORK, T.advance(rig, branch), parent)
            more = {"work_id": WORK, "round": 2, "specs": [{**T.piece(todo="3 을 돌려준다"), "opinion": "값이 너무 싸다"}]}
            next_ = call("improve_work", **more)
            still = rig.work(WORK)["round"] == 1
            opened = call("improve_work", **more, draft=next_.get("draft", ""))
            cycles = CB.read(redmine.get_issue(parent)["description"]).cycles
            untouched = rig.heads()["main"] == rig.main
    said = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not said.startswith("[주의]"), said)
    good = {
        "도구에 새 칸": {"prefill", "parent_issue", "draft"} <= set(call.tools["register_work"]) and "draft" in call.tools["improve_work"],
        "초안이 먼저": shown["registered"] is False and "UItem::Price" in shown["tickets"][0]["body"],
        "없는 함수는 멈춤": wrong.get("ok") is False and "UItem::Nope" in wrong["error"],
        "바뀐 내용은 멈춤": other.get("ok") is False and "확정한 초안과 내용이 다르다" in other["error"],
        "0단계를 물음": unsaid.get("ok") is False and "0단계를 쓸지" in unsaid["error"],
        "0단계 초안": zero.get("registered") is False and "return {};" in str(zero.get("tickets")),
        "그동안 아무것도 안 생김": quiet,
        "확정하면 브랜치": born,
        "요청한 곳 .33": ticket.requester == ".33" and ticket.request == ASK,
        "다음 사이클도 초안": next_.get("registered") is False and still and "Weight" in str(next_.get("not_assigned")),
        "확정하면 사이클 2": opened.get("ok") is True and [c.no for c in cycles] == [1, 2],
        "main 그대로": untouched,
        ".33 정리": not there(),
        "일감 닫힘": redmine.get_issue(parent)["status"] == "완료",
    }
    print(f"시험 일감 #{parent}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print(".33 에서 요청하고 정리함" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
