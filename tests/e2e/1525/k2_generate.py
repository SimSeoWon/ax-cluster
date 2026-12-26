"""`#1525` K2 — 마스터가 .2 의 ComfyUI 를 켜서 그림 한 장을 받고 끈다.

예약 작업 `AxComfyUI` 로 로그인한 세션에서 켜고, SSH 통로로 HTTP API 를 부른다. 만드는 동안만 gemma 를 내리고,
어디서 실패해도 ComfyUI 를 끄고 gemma 를 다시 올린다. 받은 그림은 시험 기록 폴더에 남는다.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from on2 import MODEL, OLLAMA, PC, PORT, TASK, call, listening, live_test, on2, resident  # noqa: E402

DOOR = 18188
BASE = f"http://127.0.0.1:{DOOR}"
PROMPT = Path(os.environ["AX_PROJECTS_ROOT"]) / "ax-comfy/repo/api/concept_art_basic.json"
START_SEC, MAKE_SEC, STOP_SEC = 240, 600, 60
GPU = "nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits"


def say(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


def gpu() -> int:
    return int(on2(GPU)[1].split()[0])


def free_gemma() -> bool:
    """gemma 가 올라가 있으면 내린다 → 내렸는가."""
    if MODEL not in resident():
        return False
    call(OLLAMA + "/api/generate", {"model": MODEL, "prompt": "", "stream": False, "keep_alive": 0}, timeout=120)
    return True


def wait_up(tunnel) -> float:
    """HTTP 가 답할 때까지 기다린다 → 걸린 초."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < START_SEC:
        if tunnel.poll() is not None:
            raise RuntimeError("SSH 통로가 끊겼다")
        try:
            call(BASE + "/system_stats", timeout=5)
            return time.monotonic() - t0
        except OSError:
            time.sleep(2)
    raise RuntimeError(f"{START_SEC}초 안에 ComfyUI 가 답하지 않았다")


def make(out: dict) -> None:
    """그림 한 장을 만들어 기록 폴더에 받는다."""
    prompt = json.loads(PROMPT.read_text(encoding="utf-8"))
    for node in prompt.values():
        if node["class_type"] == "RandomNoise":
            node["inputs"]["noise_seed"] = time.time_ns() % 2**32
    t0 = time.monotonic()
    pid = json.loads(call(BASE + "/api/prompt", {"prompt": prompt}))["prompt_id"]
    say(f"생성 요청 {pid}")
    while time.monotonic() - t0 < MAKE_SEC:
        out["peak"] = max(out["peak"], gpu())
        entry = json.loads(call(f"{BASE}/api/history/{pid}")).get(pid)
        if entry and (entry["status"]["completed"] or entry["status"]["status_str"] == "error"):
            break
        if free_gemma():
            out["freed"] += 1
            say("브로커가 gemma 를 다시 올려 또 내렸다")
        time.sleep(1)
    else:
        raise RuntimeError(f"{MAKE_SEC}초 안에 그림이 나오지 않았다")
    out["seconds"] = round(time.monotonic() - t0, 1)
    out["status"] = entry["status"]["status_str"]
    if out["status"] != "success":
        raise RuntimeError(json.dumps(entry["status"], ensure_ascii=False)[:1500])
    image = next(i for o in entry["outputs"].values() for i in o.get("images", []))
    data = call(f"{BASE}/view?filename={image['filename']}&subfolder={image['subfolder']}&type={image['type']}")
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        out["size"] = list(struct.unpack(">II", data[16:24]))
    saved = Path(os.environ[live_test.CHILD]) / "picture.png"
    saved.write_bytes(data)
    out["picture"] = str(saved)
    say(f"그림 {out.get('size')} {len(data)}바이트 · {out['seconds']}초 · 메모리 최대 {out['peak']}MiB")


def stop() -> bool:
    """ComfyUI 를 끈다 → 포트가 닫혔는가."""
    say("끄기 " + on2(f'schtasks /end /tn "{TASK}"')[1])
    until = time.monotonic() + STOP_SEC
    while listening() and time.monotonic() < until:
        time.sleep(2)
    return not listening()


def collect() -> dict:
    out = {"idle_before": not listening(), "gpu_before": gpu(), "peak": 0, "freed": 0, "why": ""}
    if not out["idle_before"]:
        out["why"] = "이미 켜져 있다. 누가 쓰는 중일 수 있어 건드리지 않는다"
        return out
    tunnel = subprocess.Popen([*live_test.SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-L",
                               f"127.0.0.1:{DOOR}:127.0.0.1:{PORT}", f"{PC.user}@{PC.host}"], stdin=subprocess.DEVNULL)
    try:
        rc, text = on2(f'schtasks /run /tn "{TASK}"')
        say(f"켜기 rc {rc} {text}")
        out["start"] = round(wait_up(tunnel), 1)
        out["nodes"] = [n for n in json.loads(call(BASE + "/object_info", timeout=60)) if n.startswith("AX")]
        say(f"켜짐 {out['start']}초 · ax-comfy 노드 {out['nodes']}")
        out["freed"] += free_gemma()
        out["gpu_free"] = gpu()
        make(out)
    except Exception as e:                          # noqa: BLE001 — 무엇이 나든 끄고 되돌린 뒤 판정한다
        out["why"] = f"{type(e).__name__}: {e}"
        say(out["why"])
    finally:
        out["stopped"] = stop()
        tunnel.terminate()
        call(OLLAMA + "/api/generate", {"model": MODEL, "prompt": "ok", "stream": False, "keep_alive": -1,
                                        "options": {"num_predict": 1, "num_ctx": 8192}}, timeout=300)
        out["resident"] = resident()
        say(f"꺼짐 {out['stopped']} · 상주 {out['resident']}")
    return out


def judge(facts: dict) -> dict[str, bool]:
    return {"시작 전에 꺼져 있었다": facts["idle_before"],
            "ax-comfy 노드 6개가 읽혔다": len(facts.get("nodes", [])) == 6,
            "그림 한 장을 받았다": facts.get("status") == "success" and facts.get("size") == [1344, 768],
            "ComfyUI 를 껐다": facts.get("stopped") is True,
            "gemma 를 되돌렸다": MODEL in facts.get("resident", [])}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K2 통과"))
