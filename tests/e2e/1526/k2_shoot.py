"""`#1526` K2 — 마스터가 .2 의 Blender 로 늑대와 마법사를 찍어 받는다.

SSH 로 바로 켠다. BoomerShooter 의 촬영 스크립트를 고치지 않고 돌리고, 그림은 .2 의 임시 폴더에 찍어 시험 기록 폴더로
받는다. 어디서 실패해도 이번에 켠 Blender 를 끄고 임시 폴더를 지운다. gemma 는 건드리지 않는다.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1525"))
from on2 import MODEL, PC, live_test, on2, resident  # noqa: E402
from PIL import Image                               # noqa: E402

BLENDER = r"C:\Blender\blender-5.2.1-windows-x64\blender.exe"
TOOLS = r"C:\trunk\BoomerShooter\Tools"
MARK = "ax-shoot-1526"
TEMP = rf"C:\Users\janus\AppData\Local\Temp\{MARK}"
SHOOT_SEC = 1200
WOLF = {f"{k}_{f:02d}_{d}.png" for k in ("color", "normal", "depth", "steel") for f in range(32) for d in (0, 1, 2, 3, 4, "top")}
MAGE = {f"color_{f:02d}_{d}.png" for f in range(18) for d in (0, 2, 7, "top")}
JOBS = {"wolf": (rf"{TOOLS}\Wolf\wolf_render.py", rf"{TOOLS}\Wolf", "", WOLF, 512),
        "mage": (rf"{TOOLS}\Mage\mage_render.py", rf"{TOOLS}\Mage\mage.glb", "preview", MAGE, 256)}
MINE = f"Get-CimInstance Win32_Process | ? {{ $_.Name -eq 'blender.exe' -and $_.CommandLine -like '*{MARK}*' }}"


def say(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


def gpu() -> int:
    return int(on2("nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits")[1].split()[0])


def mine() -> str:
    """이번에 켠 Blender 의 프로세스 번호."""
    return on2(f'powershell -NoProfile -Command "{MINE} | % ProcessId"')[1]


def shoot(name: str, record: Path) -> dict:
    """한 마리를 찍는다 → 종료 코드·걸린 초·메모리 최대."""
    script, source, extra, _, _ = JOBS[name]
    command = (f'{BLENDER} -b --python-exit-code 1 --python-expr "import sys; sys.dont_write_bytecode = True" '
               f"-P {script} -- {source} {TEMP}\\{name} {extra}").strip()
    t0, peak = time.monotonic(), gpu()
    with open(record / f"{name}.log", "wb") as log:
        p = subprocess.Popen([*live_test.SSH, f"{PC.user}@{PC.host}", command], stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT)
        while p.poll() is None:
            if time.monotonic() - t0 > SHOOT_SEC:
                p.kill()
                raise RuntimeError(f"{name}: {SHOOT_SEC}초 안에 끝나지 않았다")
            peak = max(peak, gpu())
            time.sleep(1)
    out = {"rc": p.returncode, "seconds": round(time.monotonic() - t0, 1), "peak": peak}
    say(f"{name} 촬영 {out}")
    return out


def fetch(name: str, record: Path) -> dict:
    """그림을 받아 본다 → 빠진 장·크기가 다르거나 빈 장."""
    _, _, _, want, side = JOBS[name]
    r = subprocess.run([*live_test.SSH, f"{PC.user}@{PC.host}", f"tar -cf - -C {TEMP}\\{name} ."], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=300)
    folder = record / name
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
        tar.extractall(folder, filter="data")
    have = {p.name for p in folder.glob("*.png")}
    bad = []
    for file in sorted(have & want):
        with Image.open(folder / file) as image:
            if image.size != (side, side) or not image.convert("RGBA").getchannel("A").getbbox():
                bad.append(file)
    out = {"count": len(have), "missing": sorted(want - have), "extra": sorted(have - want), "bad": bad,
           "info": (folder / "info.json").is_file()}
    say(f"{name} 받음 {out}")
    return out


def collect() -> dict:
    record = Path(os.environ[live_test.CHILD])
    out = {"before": resident(), "gpu_before": gpu(), "jobs": {}, "why": ""}
    say(f"시작 · 상주 {out['before']} · 메모리 {out['gpu_before']}MiB")
    try:
        on2(f"mkdir {TEMP}")
        for name in JOBS:
            out["jobs"][name] = shoot(name, record)
            if out["jobs"][name]["rc"]:
                raise RuntimeError(f"{name}: Blender 종료 코드 {out['jobs'][name]['rc']}")
            out["jobs"][name] |= fetch(name, record)
    except Exception as e:                          # noqa: BLE001 — 무엇이 나든 끄고 지운 뒤 판정한다
        out["why"] = f"{type(e).__name__}: {e}"
        say(out["why"])
    finally:
        if mine():
            on2(f'powershell -NoProfile -Command "{MINE} | % {{ Stop-Process -Id $_.ProcessId -Force }}"')
            time.sleep(2)
        on2(f"rmdir /s /q {TEMP}")
        out |= {"running": mine(), "temp": on2(f"if exist {TEMP} echo yes")[1], "after": resident(),
                "git": on2(r"git -C C:\trunk\BoomerShooter status --porcelain --ignored -- Tools")[1]}
        say(f"정리 · Blender [{out['running']}] · 임시 폴더 [{out['temp']}] · 상주 {out['after']} · Tools 변경 [{out['git']}]")
    return out


def judge(facts: dict) -> dict[str, bool]:
    def good(name: str) -> bool:
        job = facts["jobs"].get(name, {})
        return job.get("rc") == 0 and job.get("info") is True and not (job["missing"] or job["extra"] or job["bad"])
    return {"늑대 768장을 받았다": good("wolf") and facts["jobs"]["wolf"]["count"] == 768,
            "마법사 72장을 받았다": good("mage") and facts["jobs"]["mage"]["count"] == 72,
            "Blender 가 꺼졌다": facts["running"] == "", "임시 폴더를 지웠다": facts["temp"] == "",
            "gemma 가 그대로다": MODEL in facts["before"] and MODEL in facts["after"],
            "BoomerShooter 의 Tools 가 그대로다": facts["git"] == ""}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K2 통과"))
