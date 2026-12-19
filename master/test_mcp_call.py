"""mcp_call — 서버 소유 확인 · SSE 이벤트·요청 ID · 빈 응답 실패 · 정리 · 시간 예산 · 운영 대상(`#1337`).

실행: .venv/bin/python master/test_mcp_call.py
"""
from __future__ import annotations

import io
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import mcp_call as MC                # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def raises(fn, word: str) -> bool:
    try:
        fn()
    except MC.CallError as e:
        return word in str(e)
    return False


class Resp(io.BytesIO):
    def __init__(self, body: str, sid: str = "S"):
        super().__init__(body.encode())
        self.headers = {"mcp-session-id": sid}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def t_messages():
    sse = ('event: message\ndata: {"jsonrpc":"2.0","method":"notifications/message","params":{}}\n\n'
           'event: message\ndata: {"jsonrpc":"2.0","id":2,\ndata: "result":{"content":[{"type":"text","text":"ok"}]}}\n\n')
    got = MC._messages(sse)
    check("#1337 SSE 이벤트 단위 · 여러 data 줄 이어 붙임", len(got) == 2 and got[1]["id"] == 2
          and got[1]["result"]["content"][0]["text"] == "ok", str(got))
    check("평문 JSON 응답", MC._messages('{"jsonrpc":"2.0","id":1,"result":{}}')[0]["id"] == 1)
    check("빈 본문 → 메시지 없음", MC._messages("") == [])


def t_post_and_invoke():
    real = MC.urllib.request.urlopen
    bodies = []

    def fake(req, timeout=None):
        msg = json.loads(req.data)
        bodies.append((msg.get("method"), timeout))
        return Resp(replies.pop(0)) if replies else Resp("")
    MC.urllib.request.urlopen = fake
    try:
        far = time.monotonic() + 100
        replies = ['data: {"jsonrpc":"2.0","id":9,"result":{}}\n\n']
        check("#1337 요청 ID 다른 응답 → 실패", raises(
            lambda: MC._post("http://x/mcp", "t", {"jsonrpc": "2.0", "id": 1, "method": "initialize"}, deadline=far), "요청 ID"))
        init = '{"jsonrpc":"2.0","id":1,"result":{"capabilities":{}}}'
        replies = [init, "", '{"jsonrpc":"2.0","id":2}']
        check("#1337 result 없는 tools/call → 실패(rc 0 아님)",
              raises(lambda: MC._invoke("http://x/mcp", "t", "x", {}, far), "result.content"))
        replies = [init, "", '{"jsonrpc":"2.0","id":2,"result":{"content":[]}}']
        check("#1337 빈 content → 실패", raises(lambda: MC._invoke("http://x/mcp", "t", "x", {}, far), "result.content"))
        replies = [init, "", '{"jsonrpc":"2.0","id":2,"result":{"content":[{"type":"text","text":" "}]}}']
        check("#1337 빈 본문 → 실패", raises(lambda: MC._invoke("http://x/mcp", "t", "x", {}, far), "비었다"))
        replies = [init, "", 'data: {"jsonrpc":"2.0","method":"x"}\n\ndata: {"jsonrpc":"2.0","id":2,'
                   '"result":{"content":[{"type":"text","text":"본문"}]}}\n\n']
        check("정상 응답 → 본문", MC._invoke("http://x/mcp", "t", "x", {}, far) == "본문")
        bodies.clear()
        replies = [init, "", '{"jsonrpc":"2.0","id":2,"result":{"content":[{"type":"text","text":"a"}]}}']
        MC._invoke("http://x/mcp", "t", "x", {}, time.monotonic() + 50)
        check("#1337 호출마다 남은 예산을 timeout 으로", all(t is not None and t <= 50 for _, t in bodies), str(bodies))
        check("#1337 예산을 넘기면 실패", raises(lambda: MC._post("http://x/mcp", "t", {"jsonrpc": "2.0", "id": 1},
                                                                deadline=time.monotonic() - 1), "예산"))
    finally:
        MC.urllib.request.urlopen = real


def t_stop():
    p = subprocess.Popen([sys.executable, "-c", "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                          "print('r', flush=True); time.sleep(60)"], stdout=subprocess.PIPE)
    p.stdout.readline()
    real = subprocess.Popen.wait
    calls = []

    def wait(self, timeout=None):
        calls.append(timeout)
        if timeout is not None:
            raise subprocess.TimeoutExpired("x", timeout)
        return real(self)
    subprocess.Popen.wait = wait
    try:
        MC._stop(p)
    finally:
        subprocess.Popen.wait = real
    check("#1337 종료 유예를 넘기면 kill 뒤 wait 로 회수", p.returncode is not None and calls[-1] is None, str(calls))


def t_ready_and_collision():
    with tempfile.TemporaryDirectory() as d:
        log = Path(d) / "log"
        log.write_text("INFO: Uvicorn running on http://127.0.0.1:1 (Press CTRL+C)\n", encoding="utf-8")
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            check("#1337 다른 포트의 기동 줄은 준비가 아니다(시간 초과)", raises(
                lambda: MC._wait_ready(p, log, 2, time.monotonic() + 1.5), "예산"))
            log.write_text("INFO: Uvicorn running on http://127.0.0.1:2 (Press CTRL+C)\n", encoding="utf-8")
            MC._wait_ready(p, log, 2, time.monotonic() + 5)
            check("자기 포트 기동 줄 → 준비", True)
        finally:
            p.kill()
            p.wait()
        dead = subprocess.Popen([sys.executable, "-c", "print('[Errno 98] address already in use')"],
                                stdout=open(log, "w"), stderr=subprocess.STDOUT)
        dead.wait()
        check("#1337 포트 충돌로 끝난 기동 → 「포트 충돌」", raises(
            lambda: MC._wait_ready(dead, log, 3, time.monotonic() + 5), "포트 충돌"))


def t_live_retry():
    """실물: 첫 포트를 남이 잡고 있으면 새 포트로 다시 띄워 이 저장소 서버를 부르고, 끝나면 서버가 남지 않는다."""
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    busy = taken.getsockname()[1]
    ports = [busy]
    real = MC._free_port
    MC._free_port = lambda: ports.pop(0) if ports else real()
    lines = []
    try:
        out = MC.call("plan_start_tool", {"issue_id": 1337}, log=lines.append)
    except MC.CallError as e:
        out = f"CallError {e}"
    finally:
        MC._free_port = real
        taken.close()
    try:                                  # 통합 실행기는 임시 프로젝트 루트라 도구가 거절할 수 있다 — 응답 수신만 본다
        body = json.loads(out)
    except ValueError:
        body = None
    check("#1337 [실물] 포트 충돌 → 다시 띄워 호출 · JSON 도구 응답", isinstance(body, dict) and "ok" in body
          and any("포트 충돌" in x for x in lines), str((lines, out[:200])))
    pid = next((int(x.split("pid ")[1].split(")")[0]) for x in lines if "pid " in x), None)
    gone = pid is not None and not Path(f"/proc/{pid}").exists()
    check("#1337 [실물] 호출 뒤 서버 프로세스 회수", gone, str(pid))


def main() -> int:
    for fn in (t_messages, t_post_and_invoke, t_stop, t_ready_and_collision, t_live_retry):
        fn()
    check("모르는 target 거절", raises(lambda: MC.call("x", {}, target="prod", log=lambda *_: None), "target"))
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_mcp_call: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
