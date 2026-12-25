"""`#1509` K2 — 세 PC 에 실제로 연결하는 짧은 시험이 공용 틀로 통과하는가.

세 PC 에서 이름을 읽고, 시험 포트의 통로로 이 기계의 임시 서버에 닿는지 본다. 빌드하지 않고 세 PC 에 아무것도 쓰지 않는다.
"""
from __future__ import annotations

import http.server
import os
import subprocess
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import live_test                        # noqa: E402
from master.source_text import decode               # noqa: E402

DOOR = 41509
PCS = [live_test.PC("192.168.0.2", "janus", ports=(DOOR,)), live_test.PC("192.168.0.43", "sim", ports=(DOOR,)),
       live_test.PC("192.168.0.33", "user", ports=(DOOR,))]
WORD = "ax-live-1509"


class Hello(http.server.BaseHTTPRequestHandler):
    """정해 둔 글 하나를 돌려준다."""

    def do_GET(self):                               # noqa: N802
        self.send_response(200)
        self.end_headers()
        self.wfile.write(WORD.encode())

    def log_message(self, *_args):
        pass


def collect() -> dict:
    """세 PC 의 이름과, 통로로 읽은 글."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", DOOR), Hello)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = {}
    for pc in PCS:
        r = subprocess.run([*live_test.SSH, "-o", "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{DOOR}:127.0.0.1:{DOOR}",
                            f"{pc.user}@{pc.host}", f"hostname && curl -s http://127.0.0.1:{DOOR}/"],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        out[pc.host] = {"rc": r.returncode, "said": decode(r.stdout + r.stderr).text.split()}
        print(pc.host, out[pc.host], flush=True)
    server.shutdown()
    return out


def judge(facts: dict) -> dict[str, bool]:
    return {f"{host} 에서 통로로 닿음": got["rc"] == 0 and got["said"][-1:] == [WORD] for host, got in facts.items()}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, PCS, collect, judge, done="세 PC 에 틀로 연결함"))
