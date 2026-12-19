"""E2E 케이스용 — 이 저장소 코드로 ax-projects MCP 서버를 잠깐 띄워 HTTP 로 도구 하나를 부른다 (`#1333`).

운영 ax-projects 는 8103 `/mcp`(HTTP·토큰)다. 마감 전에는 그 서비스가 아직 옛 main 코드라 새 동작을 못 본다.
그래서 케이스 명령이 **그 자리 코드**(마감 전 = 일감 worktree, 재기동 뒤 = 운영 저장소)로 같은 진입점
`python -m master.projects` 를 빈 루프백 포트에 띄우고, 같은 전송(streamable HTTP)·같은 토큰으로 부른 뒤 내린다.
데이터(트윈·장부·Redmine)는 운영 것 그대로다. 기동 기록은 임시 디렉터리에 둔다 — 운영 서비스의 신선도 기록을
덮지 않는다.

    python -m master.mcp_call <도구> --args-file <JSON 파일>

출력: 도구 응답 본문 + 끝줄 `rc=0`(호출 완료 — 도구가 거절해도 0) · 전송·기동 실패는 사유와 `rc=2`.

`#1337` —
- 서버 소유: 띄운 프로세스의 로그에 그 포트의 「Uvicorn running on」 줄이 찍혀야 준비로 본다(TCP 연결만으로 판정하지
  않는다). 포트를 남에게 뺏겨 기동이 실패하면 새 포트로 다시 띄운다(`START_TRIES`).
- 응답: SSE 를 이벤트 단위(빈 줄 구분, 여러 `data:` 줄은 이어 붙임)로 읽고 요청 ID 와 같은 JSON-RPC 응답만 쓴다.
  `result.content` 가 없거나 비면 실패(`rc=2`)다.
- 정리: 로그 파일은 컨텍스트로 닫고, 종료 유예를 넘기면 kill 뒤 wait 로 회수한다. 전체 호출에 공통 시간
  예산(`DEADLINE`, case_run 의 600초보다 짧다)을 쓴다. 서버는 호출 프로세스와 같은 프로세스 그룹이라 case_run 이
  시간 초과로 그룹을 끝내면 함께 끝난다.
- 재기동 뒤: `--target ops`(또는 환경 `AX_MCP_CALL_TARGET=ops`)면 띄우지 않고 운영 8103 `/mcp` 를 부른다.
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
START_TRIES = 3
DEADLINE = 540                                       # 전체 호출 예산(초) — case_run.TIMEOUT(600) 안
OPS_URL = "http://127.0.0.1:8103/mcp"


class CallError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise CallError(f"전체 시간 예산 {DEADLINE}초를 넘겼다")
    return left


def _messages(body: str) -> list:
    """응답 본문의 JSON-RPC 메시지들. SSE 면 이벤트 단위로 data 줄을 이어 붙여 읽는다."""
    text = body.replace("\r\n", "\n")
    if not any(line.startswith("data:") for line in text.splitlines()):
        return [json.loads(text)] if text.strip() else []
    out = []
    for event in text.split("\n\n"):
        data = [line[5:].lstrip() if line.startswith("data:") else None for line in event.splitlines()]
        data = [d for d in data if d is not None]
        if data:
            out.append(json.loads("\n".join(data)))
    return out


def _post(url: str, token: str, msg: dict, session: str = "", *, deadline: float):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if session:
        headers["mcp-session-id"] = session
    req = urllib.request.Request(url, data=json.dumps(msg).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=_remaining(deadline)) as r:
        sid = r.headers.get("mcp-session-id", session)
        body = r.read().decode("utf-8", "replace")
    if "id" not in msg:
        return sid, None
    for m in _messages(body):
        if isinstance(m, dict) and m.get("id") == msg["id"]:
            return sid, m
    raise CallError(f"{msg.get('method')} 응답에 요청 ID {msg['id']} 가 없다 — {body[-300:]}")


def _wait_ready(proc, log_path: Path, port: int, deadline: float) -> None:
    """띄운 프로세스가 그 포트를 잡았다는 로그 줄을 기다린다. 기동 실패면 CallError(포트 충돌 표시 포함)."""
    want = f"Uvicorn running on http://127.0.0.1:{port}"
    t0 = time.monotonic()
    while True:
        text = log_path.read_text(encoding="utf-8", errors="replace")
        if proc.poll() is not None:
            busy = "address already in use" in text.lower() or "errno 98" in text.lower()
            raise CallError(("포트 충돌 — " if busy else "") +
                            f"서버가 기동 중 끝났다 rc={proc.returncode} — {text[-400:]}")
        if want in text:
            return
        if time.monotonic() - t0 > START_WAIT:
            raise CallError(f"서버가 {START_WAIT}초 안에 :{port} 를 열지 않았다")
        _remaining(deadline)
        time.sleep(0.3)


def _stop(proc) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _invoke(url: str, token: str, tool: str, arguments: dict, deadline: float) -> str:
    sid, init = _post(url, token, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "ax-case-e2e", "version": "1"}}}, deadline=deadline)
    if "result" not in init:
        raise CallError(f"initialize 실패 — {init}")
    _post(url, token, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid, deadline=deadline)
    _, res = _post(url, token, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                "params": {"name": tool, "arguments": arguments}}, sid, deadline=deadline)
    if "error" in res:
        raise CallError(f"tools/call 오류 — {res['error']}")
    r = res.get("result")
    content = r.get("content") if isinstance(r, dict) else None
    if not isinstance(content, list) or not content:
        raise CallError(f"tools/call 응답에 result.content 가 없다 — {str(res)[:300]}")
    text = "".join(c.get("text", "") for c in content if isinstance(c, dict))
    if not text.strip():
        raise CallError("tools/call 응답 본문이 비었다")
    return text


def call(tool: str, arguments: dict, *, log=print, target: str = "") -> str:
    from master.auth import load_token
    token = load_token()
    deadline = time.monotonic() + DEADLINE
    target = target or os.environ.get("AX_MCP_CALL_TARGET", "")
    try:
        if target == "ops":
            log(f"[mcp_call] 운영 {OPS_URL} 호출(재기동 뒤)")
            return _invoke(OPS_URL, token, tool, arguments, deadline)
        if target:
            raise CallError(f"모르는 target {target!r} — ops 또는 비움")
        last = None
        for attempt in range(1, START_TRIES + 1):
            port = _free_port()
            with tempfile.TemporaryDirectory(prefix="ax-mcp-call-") as tmp:
                env = {k: v for k, v in os.environ.items() if k != "INVOCATION_ID"}
                env.update(AX_PROJECTS_HOST="127.0.0.1", AX_PROJECTS_PORT=str(port), AX_SERVICE_CODE_DIR=tmp,
                           PYTHONUNBUFFERED="1")
                env.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")
                log_path = Path(tmp) / "server.log"
                with open(log_path, "w+", encoding="utf-8") as logf:
                    proc = subprocess.Popen([sys.executable, "-m", "master.projects"], cwd=str(REPO), env=env,
                                            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
                    t0 = time.monotonic()
                    try:
                        try:
                            _wait_ready(proc, log_path, port, deadline)
                        except CallError as e:
                            if str(e).startswith("포트 충돌") and attempt < START_TRIES:
                                last = e
                                log(f"[mcp_call] :{port} 포트 충돌 — 다시 띄운다({attempt}/{START_TRIES})")
                                continue
                            raise
                        log(f"[mcp_call] 서버 {REPO} :{port} (pid {proc.pid}) 기동 {time.monotonic() - t0:.1f}초")
                        return _invoke(f"http://127.0.0.1:{port}/mcp", token, tool, arguments, deadline)
                    finally:
                        _stop(proc)
        raise CallError(f"기동 {START_TRIES}회 실패 — {last}")
    except urllib.error.URLError as e:
        raise CallError(f"HTTP 실패 — {e}") from e
    except TimeoutError as e:
        raise CallError(f"시간 초과 — {e}") from e


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.mcp_call", description=__doc__.splitlines()[0])
    ap.add_argument("tool")
    ap.add_argument("--args-file", required=True)
    ap.add_argument("--target", default="", help="ops = 운영 8103 /mcp (재기동 뒤)")
    a = ap.parse_args(argv)
    try:
        args = json.loads(Path(a.args_file).read_text(encoding="utf-8"))
        print(call(a.tool, args, target=a.target))
    except (CallError, OSError, ValueError) as e:
        print(f"[mcp_call] 실패 — {e}")
        print("rc=2")
        return 2
    print("rc=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
