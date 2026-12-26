"""`#1528` K1 — 마스터가 .33 의 ComfyUI 를 켜고 끌 수 있고, 사용자의 것은 건드리지 않는가.

언리얼·Blender·ComfyUI 중 하나라도 켜져 있으면 아무것도 하지 않고 멈춘다. 결과 폴더는 파일 수만 센다.
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1525"))
from on2 import PORT, TASK, call, decode, live_test  # noqa: E402

PC = live_test.PC("192.168.0.33", "user")
DOOR = 18189
BASE = f"http://127.0.0.1:{DOOR}"
API = Path("/home/sim/ax-cluster/ax-comfy/repo/api")
FLOWS = ("monster_concept", "monster_concept_edit", "monster_model")
OURS = "--disable-auto-launch"                       # 사용자가 켜는 run_nvidia_gpu.bat 에는 없다
START_SEC, STOP_SEC = 240, 60
STATE = r"""
$p = Get-CimInstance Win32_Process
$busy = @($p | ? { $_.Name -match 'UnrealEditor|^blender' } | % { $_.Name })
$comfy = @($p | ? { $_.Name -match '^python' -and $_.CommandLine -match 'ComfyUI.main\.py' } | % { $_.CommandLine })
$port = @(Get-NetTCPConnection -State Listen -LocalPort 8188 -EA SilentlyContinue).Count
$root = 'C:\ComfyUI\ComfyUI_windows_portable\ComfyUI'
$files = @('output', 'input' | % { @(Get-ChildItem "$root\$_" -Recurse -File).Count })
ConvertTo-Json -Compress @{busy = $busy; comfy = $comfy; port = $port; files = $files}
"""


def say(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


def on33(command: str) -> str:
    """.33 에서 한 줄을 돌린다 → 표준 출력."""
    r = subprocess.run([*live_test.SSH, f"{PC.user}@{PC.host}", command], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=90)
    return decode(r.stdout).text.strip()


def state() -> dict:
    """.33 에서 켜져 있는 것과 결과 폴더의 파일 수."""
    script = "$ProgressPreference = 'SilentlyContinue'\n" + STATE
    return json.loads(on33("powershell -NoProfile -EncodedCommand " + base64.b64encode(script.encode("utf-16le")).decode()))


def wait_up() -> float:
    began = time.monotonic()
    while time.monotonic() - began < START_SEC:
        try:
            call(BASE + "/system_stats", timeout=5)
            return round(time.monotonic() - began, 1)
        except OSError:
            time.sleep(2)
    raise RuntimeError(f"{START_SEC}초 안에 ComfyUI 가 답하지 않았다")


def collect() -> dict:
    out = {"before": state(), "why": ""}
    out["idle"] = not (out["before"]["busy"] or out["before"]["comfy"] or out["before"]["port"])
    if not out["idle"]:
        out["why"] = f"쓰는 중이라 건드리지 않는다: {out['before']['busy'] or 'ComfyUI'}"
        say(out["why"])
        return out
    tunnel = subprocess.Popen([*live_test.SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-L",
                               f"127.0.0.1:{DOOR}:127.0.0.1:{PORT}", f"{PC.user}@{PC.host}"], stdin=subprocess.DEVNULL)
    try:
        on33(f'schtasks /run /tn "{TASK}"')
        out["up_sec"] = wait_up()
        nodes = json.loads(call(BASE + "/object_info", timeout=60))
        need = {n["class_type"] for f in FLOWS for n in json.loads((API / f"{f}.json").read_text(encoding="utf-8")).values()}
        out["missing"] = sorted(need - set(nodes))
        out["running"] = state()["comfy"]
        say(f"켜기 {out['up_sec']}초 · 빠진 노드 {out['missing']} · {out['running']}")
    except Exception as e:                          # noqa: BLE001 — 무엇이 나든 끄고 판정한다
        out["why"] = f"{type(e).__name__}: {e}"
        say(out["why"])
    finally:
        on33(f'schtasks /end /tn "{TASK}"')
        until = time.monotonic() + STOP_SEC
        while (after := state())["port"] and time.monotonic() < until:
            time.sleep(2)
        out["after"] = after
        tunnel.terminate()
        say(f"끈 뒤 포트 {after['port']} · 파일 수 {out['before']['files']} → {after['files']}")
    return out


def judge(facts: dict) -> dict[str, bool]:
    running, after = facts.get("running") or [], facts.get("after") or {}
    return {".33 이 비어 있었다": facts["idle"],
            "예약 작업으로 켜졌다": facts.get("up_sec") is not None,
            "워크플로 셋의 노드가 모두 있다": facts.get("missing") == [],
            "우리가 켠 것임을 알아본다": len(running) == 1 and OURS in running[0],
            "껐다": after.get("port") == 0 and after.get("comfy") == [],
            "결과 폴더의 파일 수가 그대로다": after.get("files") == facts["before"]["files"]}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K1 통과"))
