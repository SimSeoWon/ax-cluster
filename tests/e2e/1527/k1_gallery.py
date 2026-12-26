"""`#1527` K1 — 다른 곳에서 만든 그림을 넣으면 ComfyUI 에셋 목록에 번호 순서로 남는가.

.2 의 ComfyUI 를 켜서 그림 4장을 큰 번호부터 올리고, 껐다 켠 뒤 다시 본다. 어디서 실패해도 시험 그림을 지우고 끈다.
화면의 「에셋 → 생성됨」 은 이 목록(`/api/assets`)을 새것부터 보여 준다.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1525"))
from on2 import PC, PORT, TASK, call, listening, live_test, on2  # noqa: E402
from PIL import Image, ImageDraw                   # noqa: E402

DOOR = 18188
BASE = f"http://127.0.0.1:{DOOR}"
FOLDER = "ax/probe1527"
DISK = r"C:\ComfyUI\ComfyUI_windows_portable\ComfyUI\output\ax"
NAMES = [f"probe_{n}.png" for n in range(1, 5)]
START_SEC, STOP_SEC = 240, 60


def say(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


def start() -> None:
    on2(f'schtasks /run /tn "{TASK}"')
    until = time.monotonic() + START_SEC
    while time.monotonic() < until:
        try:
            call(BASE + "/system_stats", timeout=5)
            return
        except OSError:
            time.sleep(2)
    raise RuntimeError(f"{START_SEC}초 안에 ComfyUI 가 답하지 않았다")


def stop() -> bool:
    """ComfyUI 를 끈다 → 포트가 닫혔는가."""
    on2(f'schtasks /end /tn "{TASK}"')
    until = time.monotonic() + STOP_SEC
    while listening() and time.monotonic() < until:
        time.sleep(2)
    return not listening()


def upload(name: str) -> None:
    """번호를 그린 그림 한 장을 출력 폴더에 넣는다."""
    image = Image.new("RGB", (256, 256), "navy")
    ImageDraw.Draw(image).text((100, 120), name, fill="white")
    png = io.BytesIO()
    image.save(png, "PNG")
    mark = uuid.uuid4().hex
    fields = "".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                     for k, v in (("type", "output"), ("subfolder", FOLDER)))
    head = (f'{fields}--{mark}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
            "Content-Type: image/png\r\n\r\n")
    body = head.encode() + png.getvalue() + f"\r\n--{mark}--\r\n".encode()
    request = urllib.request.Request(BASE + "/upload/image", body, {"Content-Type": f"multipart/form-data; boundary={mark}"})
    with urllib.request.urlopen(request, timeout=60) as res:
        res.read()


def shown() -> list[dict]:
    """목록에 있는 시험 그림, 화면처럼 새것부터."""
    assets = json.loads(call(BASE + "/api/assets?limit=200&include_tags=output"))["assets"]
    mine = [a for a in assets if a["display_name"].startswith(FOLDER + "/")]
    return sorted(mine, key=lambda a: a["created_at"], reverse=True)


def clean() -> None:
    """목록에서 시험 그림을 뺀다."""
    for asset in shown():
        request = urllib.request.Request(f"{BASE}/api/assets/{asset['id']}", method="DELETE")
        with urllib.request.urlopen(request, timeout=30) as res:
            res.read()


def collect() -> dict:
    out = {"idle_before": not listening(), "why": ""}
    if not out["idle_before"]:
        out["why"] = "이미 켜져 있다. 누가 쓰는 중일 수 있어 건드리지 않는다"
        return out
    tunnel = subprocess.Popen([*live_test.SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-L",
                               f"127.0.0.1:{DOOR}:127.0.0.1:{PORT}", f"{PC.user}@{PC.host}"], stdin=subprocess.DEVNULL)
    try:
        start()
        for name in reversed(NAMES):
            upload(name)
        out["first"] = [a["name"] for a in shown()]
        say(f"넣은 뒤 {out['first']}")
        if not stop():
            raise RuntimeError("ComfyUI 가 꺼지지 않았다")
        start()
        out["again"] = [a["name"] for a in shown()]
        say(f"껐다 켠 뒤 {out['again']}")
        clean()
        out["left"] = [a["name"] for a in shown()]
    except Exception as e:                          # noqa: BLE001 — 무엇이 나든 지우고 끈 뒤 판정한다
        out["why"] = f"{type(e).__name__}: {e}"
        say(out["why"])
    finally:
        out["stopped"] = stop()
        tunnel.terminate()
        on2(rf"rmdir /s /q {DISK}\probe1527")
        on2(f"rmdir {DISK}")                        # 비어 있을 때만 지워진다
        out["disk"] = on2(rf"if exist {DISK}\probe1527 echo yes")[1]
        say(f"꺼짐 {out['stopped']} · 남은 폴더 [{out['disk']}]")
    return out


def judge(facts: dict) -> dict[str, bool]:
    return {"시작 전에 꺼져 있었다": facts["idle_before"],
            "1번부터 순서대로 보인다": facts.get("first") == NAMES,
            "껐다 켜도 같다": facts.get("again") == NAMES,
            "시험 그림을 지웠다": facts.get("left") == [] and facts.get("disk") == "",
            "ComfyUI 를 껐다": facts.get("stopped") is True}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K1 통과"))
