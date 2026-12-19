"""E2E 케이스용 — 이 저장소 코드로 ax-projects MCP 서버를 잠깐 띄워 HTTP 로 도구 하나를 부른다 (`#1333`).

운영 ax-projects 는 8103 `/mcp`(HTTP·토큰)다. 마감 전에는 그 서비스가 아직 옛 main 코드라 새 동작을 못 본다.
그래서 케이스 명령이 **그 자리 코드**(마감 전 = 일감 worktree, 재기동 뒤 = 운영 저장소)로 같은 진입점
`python -m master.projects` 를 빈 루프백 포트에 띄우고, 같은 전송(streamable HTTP)·같은 토큰으로 부른 뒤 내린다.
데이터(트윈·장부·Redmine)는 운영 것 그대로다. 기동 기록은 임시 디렉터리에 둔다 — 운영 서비스의 신선도 기록을
덮지 않는다.

    python -m master.mcp_call <도구> --args-file <JSON 파일>

출력: 도구 응답 본문 + 끝줄 `rc=0`(호출 완료 — 도구가 거절해도 0) · 전송·기동 실패는 사유와 `rc=2`.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
START_WAIT = 90
CALL_TIMEOUT = 300


class CallError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(url: str, token: str, msg: dict, session: str = "", timeout: float = CALL_TIMEOUT):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if session:
        headers["mcp-session-id"] = session
    req = urllib.request.Request(url, data=json.dumps(msg).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        sid = r.headers.get("mcp-session-id", session)
        body = r.read().decode("utf-8", "replace")
    for line in body.splitlines():
        if line.startswith("data:"):
            body = line[5:].strip()
    return sid, (json.loads(body) if body.strip() else {})


def call(tool: str, arguments: dict, *, log=print) -> str:
    from master.auth import load_token
    token = load_token()
    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="ax-mcp-call-") as tmp:
        env = {k: v for k, v in os.environ.items() if k != "INVOCATION_ID"}
        env.update(AX_PROJECTS_HOST="127.0.0.1", AX_PROJECTS_PORT=str(port), AX_SERVICE_CODE_DIR=tmp,
                   PYTHONUNBUFFERED="1")
        env.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")
        logf = open(Path(tmp) / "server.log", "w+", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-m", "master.projects"], cwd=str(REPO), env=env,
                                stdout=logf, stderr=subprocess.STDOUT)
        url = f"http://127.0.0.1:{port}/mcp"
        t0 = time.monotonic()
        try:
            while True:
                if proc.poll() is not None:
                    logf.seek(0)
                    raise CallError(f"서버가 기동 중 끝났다 rc={proc.returncode} — {logf.read()[-400:]}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    if time.monotonic() - t0 > START_WAIT:
                        raise CallError(f"서버가 {START_WAIT}초 안에 열리지 않았다")
                    time.sleep(0.3)
            log(f"[mcp_call] 서버 {REPO} :{port} 기동 {time.monotonic() - t0:.1f}초")
            sid, init = _post(url, token, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "ax-case-e2e", "version": "1"}}})
            if "result" not in init:
                raise CallError(f"initialize 실패 — {init}")
            _post(url, token, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
            _, res = _post(url, token, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                        "params": {"name": tool, "arguments": arguments}}, sid)
            if "error" in res:
                raise CallError(f"tools/call 오류 — {res['error']}")
            r = res.get("result") or {}
            return "".join(c.get("text", "") for c in r.get("content") or [] if isinstance(c, dict))
        except urllib.error.URLError as e:
            raise CallError(f"HTTP 실패 — {e}") from e
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
            logf.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.mcp_call", description=__doc__.splitlines()[0])
    ap.add_argument("tool")
    ap.add_argument("--args-file", required=True)
    a = ap.parse_args(argv)
    try:
        args = json.loads(Path(a.args_file).read_text(encoding="utf-8"))
        print(call(a.tool, args))
    except (CallError, OSError, ValueError) as e:
        print(f"[mcp_call] 실패 — {e}")
        print("rc=2")
        return 2
    print("rc=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
