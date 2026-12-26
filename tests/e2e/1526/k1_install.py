"""`#1526` K1 — .2 의 Blender 가 .33 과 같은 버전·빌드인가. 읽기만 한다."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import live_test                        # noqa: E402
from master.source_text import decode               # noqa: E402

WORKER, HOME = live_test.PC("192.168.0.2", "janus"), live_test.PC("192.168.0.33", "user")
NEW = r"C:\Blender\blender-5.2.1-windows-x64\blender.exe"
OLD = r"C:\Program Files\Blender Foundation\Blender 4.3\blender.exe"
THEIRS = r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"


def run(pc: live_test.PC, command: str) -> str:
    r = subprocess.run([*live_test.SSH, f"{pc.user}@{pc.host}", command], stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    return decode(r.stdout + r.stderr).text.strip()


def version(pc: live_test.PC, exe: str) -> dict:
    """버전 줄과 빌드 해시."""
    lines = [ln.strip() for ln in run(pc, f'"{exe}" --version').splitlines()]
    return {"version": next((ln for ln in lines if ln.startswith("Blender ")), ""),
            "hash": next((ln for ln in lines if ln.startswith("build hash")), "")}


def collect() -> dict:
    out = {"new": version(WORKER, NEW), "old": version(WORKER, OLD), "theirs": version(HOME, THEIRS),
           "files": run(WORKER, r"dir /b C:\Blender").split()}
    print(out, flush=True)
    return out


def judge(facts: dict) -> dict[str, bool]:
    return {"5.2.1 이다": facts["new"]["version"].startswith("Blender 5.2.1"),
            ".33 과 버전·빌드가 같다": bool(facts["new"]["hash"]) and facts["new"] == facts["theirs"],
            "4.3.2 가 남아 있다": facts["old"]["version"].startswith("Blender 4.3.2"),
            "받은 zip 이 없다": facts["files"] == ["blender-5.2.1-windows-x64"]}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [WORKER, HOME], collect, judge, done="K1 통과"))
