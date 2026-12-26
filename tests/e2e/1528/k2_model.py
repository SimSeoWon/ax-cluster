"""`#1528` K2 — .2 에서 컨셉 그림 네 장과 3D 모델 하나가 이어서 나오는가.

실제 기능에서는 사용자가 그림을 고른다. 여기서는 첫 장을 쓴다. 어디서 실패해도 시험 파일을 지우고 끈다.
받은 그림과 모델은 실행 기록 폴더에 남는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1525"))
from on2 import PC, PORT, TASK, call, listening, live_test, on2  # noqa: E402

DOOR = 18188
BASE = f"http://127.0.0.1:{DOOR}"
API = Path("/home/sim/ax-cluster/ax-comfy/repo/api")
FOLDER = "probe1528"
DISK = r"C:\ComfyUI\ComfyUI_windows_portable\ComfyUI"
START_SEC, STOP_SEC, MAKE_SEC = 240, 60, 900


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


def watch(peak: dict, done: threading.Event) -> None:
    """3초마다 그래픽 메모리 최대와 RAM 최소 여유를 적는다."""
    while not done.wait(3):
        try:
            used = int(on2("nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits")[1].split()[0])
            free = json.loads(call(BASE + "/system_stats"))["system"]["ram_free"] / 2**30
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            continue
        peak["vram_mib"] = max(peak.get("vram_mib", 0), used)
        peak["ram_free_gb"] = round(min(peak.get("ram_free_gb", 999), free), 1)


def make(flow: str, picture: str = "") -> tuple[float, list[Path]]:
    """워크플로 하나를 돌리고 결과를 받는다 → (초, 받은 파일)."""
    prompt = json.loads((API / f"{flow}.json").read_text(encoding="utf-8"))
    for node in prompt.values():
        if "filename_prefix" in node["inputs"]:
            node["inputs"]["filename_prefix"] = f"{FOLDER}/{node['inputs']['filename_prefix'].split('/')[-1]}"
        if picture and node["class_type"] == "LoadImage":
            node["inputs"]["image"] = picture
    began = time.monotonic()
    pid = json.loads(call(BASE + "/api/prompt", {"prompt": prompt}))["prompt_id"]
    while not (entry := json.loads(call(f"{BASE}/api/history/{pid}")).get(pid)):
        if time.monotonic() - began > MAKE_SEC:
            raise RuntimeError(f"{flow}: {MAKE_SEC}초를 넘겼다")
        time.sleep(3)
    sec = round(time.monotonic() - began, 1)
    if entry["status"]["status_str"] != "success":
        raise RuntimeError(f"{flow}: {json.dumps(entry['status']['messages'][-1], ensure_ascii=False)[:600]}")
    files = []
    for f in (f for o in entry["outputs"].values() for v in o.values() for f in v):
        if isinstance(f, dict) and f.get("type") == "output":
            saved = Path(os.environ[live_test.CHILD]) / f["filename"]
            query = urllib.parse.urlencode({"filename": f["filename"], "subfolder": f["subfolder"], "type": "output"})
            saved.write_bytes(call(f"{BASE}/view?{query}", timeout=120))
            files.append(saved)
    say(f"{flow} {sec}초 · 파일 {len(files)}개")
    return sec, files


def upload(path: Path) -> str:
    """그림을 입력 폴더에 넣는다 → LoadImage 에 적을 이름."""
    mark = uuid.uuid4().hex
    head = (f'--{mark}\r\nContent-Disposition: form-data; name="subfolder"\r\n\r\n{FOLDER}\r\n'
            f'--{mark}\r\nContent-Disposition: form-data; name="image"; filename="{path.name}"\r\n'
            "Content-Type: image/png\r\n\r\n")
    body = head.encode() + path.read_bytes() + f"\r\n--{mark}--\r\n".encode()
    request = urllib.request.Request(BASE + "/upload/image", body, {"Content-Type": f"multipart/form-data; boundary={mark}"})
    with urllib.request.urlopen(request, timeout=60) as res:
        res.read()
    return f"{FOLDER}/{path.name}"


def clean() -> None:
    """ComfyUI 목록에서 시험 파일을 뺀다."""
    for asset in json.loads(call(BASE + "/api/assets?limit=500"))["assets"]:
        if FOLDER in json.dumps(asset):
            request = urllib.request.Request(f"{BASE}/api/assets/{asset['id']}", method="DELETE")
            with urllib.request.urlopen(request, timeout=30) as res:
                res.read()


def collect() -> dict:
    out = {"idle_before": not listening(), "why": "", "peak": {}}
    if not out["idle_before"]:
        out["why"] = "이미 켜져 있다. 누가 쓰는 중일 수 있어 건드리지 않는다"
        return out
    tunnel = subprocess.Popen([*live_test.SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-L",
                               f"127.0.0.1:{DOOR}:127.0.0.1:{PORT}", f"{PC.user}@{PC.host}"], stdin=subprocess.DEVNULL)
    done = threading.Event()
    try:
        start()
        threading.Thread(target=watch, args=(out["peak"], done), daemon=True).start()
        out["concept_sec"], pictures = make("monster_concept")
        out["concepts"] = [p.name for p in pictures]
        out["model_sec"], made = make("monster_model", upload(pictures[0]))
        out["glb"] = [p.stat().st_size for p in made if p.suffix == ".glb" and p.read_bytes()[:4] == b"glTF"]
        out["views"] = sum(p.name.startswith("model_color") for p in made)
        clean()
    except Exception as e:                          # noqa: BLE001 — 무엇이 나든 지우고 끈 뒤 판정한다
        out["why"] = f"{type(e).__name__}: {e}"
        say(out["why"])
    finally:
        done.set()
        out["stopped"] = stop()
        tunnel.terminate()
        for side in ("output", "input"):
            on2(rf"rmdir /s /q {DISK}\{side}\{FOLDER}")
        out["disk"] = on2(rf"(if exist {DISK}\output\{FOLDER} echo yes) & (if exist {DISK}\input\{FOLDER} echo yes)")[1]
        say(f"메모리 {out['peak']} · 꺼짐 {out['stopped']} · 남은 폴더 [{out['disk']}]")
    return out


def judge(facts: dict) -> dict[str, bool]:
    return {"시작 전에 꺼져 있었다": facts["idle_before"],
            "컨셉 그림이 네 장이다": len(facts.get("concepts", [])) == 4,
            "3D 모델이 하나 나왔다": len(facts.get("glb", [])) == 1,
            "여덟 방향 그림이 나왔다": facts.get("views") == 8,
            "시험 파일을 지웠다": facts.get("disk") == "",
            "ComfyUI 를 껐다": facts.get("stopped") is True}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K2 통과"))
