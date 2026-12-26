"""`#1525` 시험 셋이 함께 쓰는 것 — .2 에 명령을 보내고 Ollama 를 읽는다."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import live_test                        # noqa: E402
from master.source_text import decode               # noqa: E402

PC = live_test.PC("192.168.0.2", "janus")
OLLAMA = "http://192.168.0.2:11434"
MODEL = "gemma4:e4b"
TASK = "AxComfyUI"
PORT = 8188


def on2(command: str, *, stdin: str = "", timeout: float = 60) -> tuple[int, str]:
    """.2 의 cmd 로 한 줄을 돌린다 → (rc, 출력)."""
    r = subprocess.run([*live_test.SSH, f"{PC.user}@{PC.host}", command], input=stdin.encode(), capture_output=True,
                       timeout=timeout)
    return r.returncode, decode(r.stdout + r.stderr).text.strip()


def call(url: str, body=None, *, headers=None, timeout: float = 30) -> bytes:
    """GET, 본문이 있으면 POST."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def resident() -> list[str]:
    """.2 의 Ollama 에 올라가 있는 모델."""
    return [m["name"] for m in json.loads(call(OLLAMA + "/api/ps"))["models"]]


def listening() -> bool:
    """.2 에서 ComfyUI 포트가 열려 있는가."""
    return f":{PORT} " in on2(f'netstat -ano -p tcp | findstr LISTENING | findstr ":{PORT} "')[1]
