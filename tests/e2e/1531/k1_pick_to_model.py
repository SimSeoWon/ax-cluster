"""`#1531` K1 — 만들고, 고치고, 고른 그림이 3D 모델까지 이어져 .33 화면과 마스터 기록에 남는가.

모델은 .33 이 바쁜 설정으로 돌려 .2 가 만들게 한다. 언리얼을 켜는 대신 늘 떠 있는 탐색기를 양보할 프로그램으로 적는다.
끝나면 .33 의 시험 폴더를 지우고 두 PC 를 끈다. 결과는 실행 기록 폴더에 남는다.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1530"))
from k1_two_pcs import PCS, WOLF, comfy, files, live_test, request  # noqa: E402

NAME = "probe1531"
EDIT = "Change the armor to dark polished gold. Keep the fur crimson red."
WHY = "금색 갑옷이 마음에 든다"
WANT = [f"{NAME}_model1.png", f"{NAME}_model1.glb", f"{NAME}_3.png", f"{NAME}_1.png", f"{NAME}_2.png"]


def collect() -> dict:
    box, cfg = Path(os.environ[live_test.CHILD]), request.load()
    before = {p.name: {**p.state(), "files": files(p)} for p in cfg.pcs}
    out: dict = {"idle": not any(s["busy"] or s["port"] for s in before.values()), "why": "", "rc": {},
                 "before": {k: s["files"] for k, s in before.items()}}
    if not out["idle"]:
        out["why"] = f"쓰는 중이라 시작하지 않는다: {before}"
        return out
    raw = yaml.safe_load(request.CONFIG.read_text(encoding="utf-8")) | {"keep": str(box / "keep")}
    paths = {k: box / k for k in ("normal.yaml", "busy33.yaml", "wolf.txt", "edit.txt", "why.txt")}
    paths["normal.yaml"].write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    next(p for p in raw["pcs"] if p["name"] == "win33")["yield_to"] = ["explorer"]
    paths["busy33.yaml"].write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    for key, text in (("wolf.txt", WOLF), ("edit.txt", EDIT), ("why.txt", WHY)):
        paths[key].write_text(text, encoding="utf-8")

    def step(what: str, *args: str, config: str = "normal.yaml") -> None:
        out["rc"][what] = comfy(paths[config], what, *args)[0]

    try:
        step("make", NAME, "--text-file", str(paths["wolf.txt"]), "--count", "2")
        out["rc"]["model_before_pick"] = comfy(paths["normal.yaml"], "model", NAME)[0]
        step("edit", NAME, "1", "--text-file", str(paths["edit.txt"]))
        step("pick", NAME, "3", "--why-file", str(paths["why.txt"]))
        step("model", NAME, config="busy33.yaml")
        kept = box / "keep" / NAME
        out["record"] = json.loads((kept / "request.json").read_text(encoding="utf-8"))
        out["kept"] = sorted(p.name for p in kept.iterdir() if p.is_file())
        out["views"] = len(list((kept / "model1").glob("*.png")))
        with Image.open(kept / f"{NAME}_model1.png") as sheet:
            out["sheet"] = [*sheet.size, round(ImageStat.Stat(sheet.convert("L")).stddev[0], 1)]
        out["glb"] = (kept / f"{NAME}_model1.glb").stat().st_size
        out["made"] = {p.name: p.state()["port"] for p in cfg.pcs}
        cfg.screen.connect()
        out["seen"] = cfg.screen.listed(f"{cfg.folder}/{NAME}")
        out["work"] = {p.name: p.run(rf"if exist {p.comfy}\output\{cfg.folder}\{request.WORK} echo yes") for p in cfg.pcs}
        print(f"목록 {out['seen']} · 켜짐 {out['made']} · 모음 {out['sheet']} · GLB {out['glb']}", flush=True)
    except Exception as e:                          # noqa: BLE001 — 무엇이 나든 지우고 끈 뒤 판정한다
        out["why"] = f"{type(e).__name__}: {e}"
        print(out["why"], flush=True)
    finally:
        cfg.screen.disconnect()
        step("remove", NAME)
        step("close")
        after = {p.name: {**p.state(), "files": files(p)} for p in cfg.pcs}
        out["left"] = {k: s["port"] + s["ours"] for k, s in after.items()}
        out["after"] = {k: s["files"] for k, s in after.items()}
        print(f"파일 수 {out['before']} → {out['after']} · 남은 ComfyUI {out['left']}", flush=True)
    return out


def judge(facts: dict) -> dict[str, bool]:
    record = facts.get("record") or {}
    images, models, picks = record.get("images", {}), record.get("models", {}), record.get("picks", [])
    fixed, solid = images.get("3", {}), models.get("1", {})
    return {"두 PC 가 비어 있었다": facts["idle"],
            "명령이 모두 됐고 고르기 전 모델링만 거절됐다": facts["rc"] == {
                "make": 0, "model_before_pick": 2, "edit": 0, "pick": 0, "model": 0, "remove": 0, "close": 0},
            "그림 둘은 한 PC 가 만들었다": {images.get(n, {}).get("pc") for n in "12"} == {"win33"},
            "고친 기록이 남았다": (fixed.get("from"), fixed.get("edit")) == (1, EDIT) and "seed" in fixed,
            "고른 번호와 이유가 남았다": [(p["image"], p["why"]) for p in picks] == [(3, WHY)],
            "모델은 고른 그림으로 .2 가 만들었다": (solid.get("image"), solid.get("pc")) == (3, "win2") and "seed" in solid,
            "마스터에 다 있다": facts.get("kept") == sorted([*WANT, "request.json"]) and facts.get("views") == 16,
            "모음 그림이 비어 있지 않다": facts.get("sheet", [0, 0, 0])[:2] == [2048, 1024] and facts["sheet"][2] > 5,
            ".33 목록에 새것부터 보인다": facts.get("seen") == WANT,
            "만들 때 쓴 폴더가 남지 않았다": facts.get("work") == {"win33": "", "win2": ""},
            ".2 는 바로 꺼지고 .33 은 켜져 있었다": facts.get("made") == {"win33": 1, "win2": 0},
            "지우기와 닫기 뒤 둘 다 꺼졌다": facts.get("left") == {"win33": 0, "win2": 0},
            "다른 파일 수가 그대로다": facts.get("after") == facts["before"]}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, PCS, collect, judge, done="K1 통과"))
