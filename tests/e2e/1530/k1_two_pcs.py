"""`#1530` K1 — 네 장을 부탁하면 두 PC 가 나눠 만들고 .33 에 순서대로 모이며, 뒤가 깨끗한가.

보관 위치를 실행 기록 폴더로, 나누는 기준을 두 장으로 바꾼 설정으로 `python -m master.comfy` 를 돌린다(`#1531`). 끝나면 시험 그림을 지우고 두 PC 를 끈다.
한쪽이라도 ComfyUI 가 켜져 있거나 양보할 프로그램이 있으면 건드리지 않고 멈춘다.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from master import live_test  # noqa: E402
from master.comfy import request  # noqa: E402

PCS = [live_test.PC("192.168.0.33", "user"), live_test.PC("192.168.0.2", "janus")]
WOLF = ("A feral wolf, a quadruped animal, massive muscular shoulders, crimson red fur, bright steel armor plates on the "
        "shoulders, chest, ribs and legs, bare furry head without any metal, glowing yellow eyes, oversized jaw. A real "
        "four-legged animal with the natural anatomy of a wolf: long horizontal back parallel to the ground, belly facing "
        "down, four paws on the ground, all four legs straight and clearly separated. Neutral still pose, head level "
        "looking forward, tail straight out behind.")


def files(pc) -> list[int]:
    """그 PC 의 ComfyUI 출력·입력 폴더의 파일 수."""
    return [int(pc.run(rf'dir /s /b /a-d {pc.comfy}\{side} 2>nul | find /c /v ""') or 0) for side in ("output", "input")]


def comfy(config: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, "-B", "-m", "master.comfy", "--config", str(config), *args], cwd=ROOT,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=1500)
    print(r.stdout, flush=True)
    return r.returncode, r.stdout


def run(name: str, count: int, change=None) -> dict:
    """`count` 장을 부탁하고, 모인 모습을 본 뒤 지우고 끈다 → 모은 값. `change` 는 시험 설정을 고친다."""
    box = Path(os.environ[live_test.CHILD])
    raw = yaml.safe_load(request.CONFIG.read_text(encoding="utf-8")) | {"keep": str(box / "keep"), "share_from": 2}
    cfg = request.load()
    before = {p.name: {**p.state(), "files": files(p)} for p in cfg.pcs}
    out: dict = {"idle": not any(s["busy"] or s["port"] for s in before.values()), "why": "",
                 "before": {k: s["files"] for k, s in before.items()}}
    if not out["idle"]:
        out["why"] = f"쓰는 중이라 시작하지 않는다: {before}"
        return out
    if change:
        change(raw)
    config, text = box / "pcs.yaml", box / "wolf.txt"
    config.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    text.write_text(WOLF, encoding="utf-8")
    try:
        out["rc"], _ = comfy(config, "make", name, "--text-file", str(text), "--count", str(count))
        kept = box / "keep" / name
        out["record"] = json.loads((kept / "request.json").read_text(encoding="utf-8"))
        out["pictures"] = {p.name: [*Image.open(p).size, hashlib.sha256(p.read_bytes()).hexdigest()] for p in kept.glob("*.png")}
        out["made"] = {p.name: p.state()["port"] for p in cfg.pcs}
        cfg.screen.connect()
        out["seen"] = cfg.screen.listed(f"{cfg.folder}/{name}")
        out["work"] = {p.name: p.run(rf"if exist {p.comfy}\output\{cfg.folder}\{request.WORK} echo yes") for p in cfg.pcs}
        print(f"목록 {out['seen']} · 켜짐 {out['made']}", flush=True)
    except Exception as e:                          # noqa: BLE001 — 무엇이 나든 지우고 끈 뒤 판정한다
        out["why"] = f"{type(e).__name__}: {e}"
        print(out["why"], flush=True)
    finally:
        cfg.screen.disconnect()
        out["remove"] = comfy(config, "remove", name)[0]
        out["close"] = comfy(config, "close")[0]
        after = {p.name: {**p.state(), "files": files(p)} for p in cfg.pcs}
        out["left"] = {k: s["port"] + s["ours"] for k, s in after.items()}
        out["after"] = {k: s["files"] for k, s in after.items()}
        print(f"파일 수 {out['before']} → {out['after']} · 남은 ComfyUI {out['left']}", flush=True)
    return out


def verdict(facts: dict, name: str, count: int) -> dict[str, bool]:
    record, want = facts.get("record") or {}, [f"{name}_{n}.png" for n in range(1, count + 1)]
    pictures = facts.get("pictures") or {}
    return {"두 PC 가 비어 있었다": facts["idle"],
            "명령이 문제없이 끝났다": facts.get("rc") == 0 and record.get("problems") == [],
            "마스터에 서로 다른 그림이 다 있다": sorted(pictures) == want and all(p[:2] == [1024, 1024] for p in pictures.values())
            and len({p[2] for p in pictures.values()}) == count,
            "번호마다 시드가 다르게 기록됐다": len({i["seed"] for i in record.get("images", {}).values()}) == count,
            ".33 목록에 1번부터 순서대로 보인다": facts.get("seen") == want,
            "만들 때 쓴 폴더가 남지 않았다": facts.get("work") == {"win33": "", "win2": ""},
            ".2 는 바로 꺼지고 .33 은 켜져 있었다": facts.get("made") == {"win33": 1, "win2": 0},
            "지우기와 닫기 뒤 둘 다 꺼졌다": (facts.get("remove"), facts.get("close"), facts.get("left")) == (0, 0, {"win33": 0, "win2": 0}),
            "다른 파일 수가 그대로다": facts.get("after") == facts["before"]}


def judge(facts: dict) -> dict[str, bool]:
    makers = {i["pc"] for i in (facts.get("record") or {}).get("images", {}).values()}
    return {**verdict(facts, "probe1530_two", 4), "두 PC 가 한 장 이상씩 만들었다": makers == {"win33", "win2"}}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, PCS, lambda: run("probe1530_two", 4), judge, done="K1 통과"))
