"""요청 하나 — 컨셉 그림을 만들고(`#1530`), 고치고, 고르고, 3D 모델로 만든다(`#1531`).

결과는 마스터의 요청 폴더에 보관하고 보여 줄 PC 의 한 폴더에 모은다. 요청 기록(`request.json`)의 `shown` 과
`problems` 는 마지막 명령의 것이다.
"""
from __future__ import annotations

import copy
import fcntl
import io
import json
import logging
import re
import secrets
import shutil
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml
from PIL import Image

from .. import json_state
from .pc import PC, PCError

log = logging.getLogger("ax-comfy")
CONFIG = Path(__file__).with_name("pcs.yaml")
NAME = re.compile(r"[a-z0-9][a-z0-9_]{1,39}")
WORK = "_work"                                      # 만드는 동안만 쓰는 폴더. 요청 이름은 밑줄로 시작할 수 없다


class Refused(RuntimeError):
    """시작하지 않는다."""


@dataclass
class Config:
    keep: Path
    show: str
    folder: str
    share_from: int
    flows: dict[str, Path]
    pcs: list[PC]

    @property
    def screen(self) -> PC:
        """결과를 보여 줄 PC."""
        return next(p for p in self.pcs if p.name == self.show)


def load(path: Path = CONFIG) -> Config:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Config(Path(raw["keep"]).expanduser(), raw["show"], raw["folder"], raw["share_from"],
                  {k: Path(v) for k, v in raw["flows"].items()}, [PC(**p) for p in raw["pcs"]])


@contextmanager
def alone(keep: Path):
    """이 기능을 한 번에 하나만 돌린다. 이미 돌고 있으면 기다리지 않고 거절한다."""
    keep.mkdir(parents=True, exist_ok=True)
    with open(keep / ".lock", "a+") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise Refused("다른 요청을 처리하는 중이다") from e
        yield


def spot(flow: dict, kind: str, title: str = "") -> str:
    """워크플로에서 종류와 제목 앞부분이 맞는 하나뿐인 노드의 번호."""
    found = [i for i, n in flow.items() if n["class_type"] == kind and n.get("_meta", {}).get("title", "").startswith(title)]
    if len(found) != 1:
        raise Refused(f"워크플로에서 {title or kind} 자리를 찾지 못했다 ({len(found)}곳)")
    return found[0]


def fill(flow: dict, *values: tuple) -> dict:
    """워크플로 사본의 `(종류, 제목, 입력 이름)` 자리에 값을 넣는다."""
    flow = copy.deepcopy(flow)
    for kind, title, key, value in values:
        inputs = flow[spot(flow, kind, title)]["inputs"]
        if key not in inputs:
            raise Refused(f"워크플로의 {title or kind} 에 {key} 입력이 없다")
        inputs[key] = value
    return flow


def share(numbers: list[int], pcs: list[PC], work) -> str:
    """번호를 PC 들이 하나씩 가져가 만든다 → 다 만들지 못한 까닭. 다 만들었으면 빈 글.

    `work(pc, n)` 이 예외를 내면 그 번호는 다른 PC 가 한 번만 다시 한다. PC 를 준비하지 못하거나 도중에 바빠지면
    그 PC 만 빠지고 번호는 남은 PC 가 만든다.
    """
    cond = threading.Condition()
    todo, tried, active = list(numbers), {n: set() for n in numbers}, {p.name for p in pcs}
    doing: set[int] = set()
    stop: list[str] = []

    def take(pc: PC) -> int | None:
        """이 PC 가 만들 번호. 더 할 일이 없으면 None."""
        with cond:
            while not stop:
                if n := next((n for n in todo if pc.name not in tried[n]), None):
                    todo.remove(n)
                    doing.add(n)
                    return n
                if not (todo or doing) or active == {pc.name}:
                    return None
                cond.wait()
            return None

    def give_back(pc: PC, n: int, why: str = "") -> None:
        """만들지 못한 번호를 돌려놓는다. `why` 는 만들다 실패한 까닭이고, 두 번째 실패면 멈춘다."""
        with cond:
            doing.discard(n)
            todo.insert(0, n)
            if why:
                tried[n].add(pc.name)
                if len(tried[n]) > 1:
                    stop.append(f"{n}번을 두 PC 가 모두 만들지 못했다 — {why}")
                elif active == {pc.name}:
                    stop.append(f"{n}번을 만들지 못했고 다시 맡길 PC 가 없다 — {why}")
            cond.notify_all()

    def loop(pc: PC) -> None:
        n = None
        try:
            pc.open()
            while n := take(pc):
                if why := pc.busy():
                    log.info("%s: 빠진다 — %s", pc.name, why)
                    give_back(pc, n)
                    return
                try:
                    work(pc, n)
                except Exception as e:              # noqa: BLE001 — 까닭을 남기고 다른 PC 에 넘긴다
                    log.warning("%s: %d번 실패 — %s", pc.name, n, e)
                    give_back(pc, n, f"{type(e).__name__}: {e}")
                    continue
                with cond:
                    doing.discard(n)
                    cond.notify_all()
        except Exception as e:                      # noqa: BLE001 — 이 PC 만 빠진다
            log.warning("%s: 빠진다 — %s", pc.name, e)
            if n:
                give_back(pc, n)
        finally:
            with cond:
                active.discard(pc.name)
                cond.notify_all()

    threads = [threading.Thread(target=loop, args=(p,), daemon=True) for p in pcs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if stop:
        return stop[0]
    return f"{sorted(todo)}번을 만들 PC 가 남지 않았다" if todo else ""


def spread(cfg: Config, numbers: list[int], pcs: list[PC], work) -> str:
    """`share_from` 장부터는 나눠 만든다. 그보다 적으면 앞의 PC 가 만들고, 못 한 것을 다음 PC 가 한 번 이어받는다."""
    if len(numbers) >= cfg.share_from:
        return share(numbers, pcs, work)
    left, why = list(numbers), ""

    def one(pc: PC, n: int) -> None:
        work(pc, n)
        left.remove(n)

    for pc in pcs[:2]:
        if not (why := share(list(left), [pc], one)):
            break
    return why


def _show(cfg: Config, name: str, files: list[Path]) -> None:
    """파일을 보여 줄 PC 의 요청 폴더에 넣는다. 화면은 새것부터 보여 주므로 뒤의 것부터 넣는다."""
    pc, folder, want = cfg.screen, f"{cfg.folder}/{name}", [f.name for f in files]
    pc.open()
    if old := set(want) & set(pc.listed(folder)):
        raise PCError(f"{pc.name}: {folder} 에 이미 {sorted(old)} 이 있다")
    for f in reversed(files):
        pc.put(folder, f.name, f.read_bytes())
    if (seen := pc.listed(folder)[:len(want)]) != want:
        raise PCError(f"{pc.name}: 목록 앞이 {want} 가 아니라 {seen} 이다")
    log.info("%s: %s 에 %s 을 넣었다", pc.name, folder, ", ".join(want))


def _tidy(cfg: Config, name: str, used: list[PC], shown: bool) -> list[str]:
    """만들 때 쓴 파일을 지우고, 켜 둘 까닭이 없는 ComfyUI 를 끈다 → 못 한 것."""
    problems = []

    def step(do, *args) -> None:
        try:
            do(*args)
        except Exception as e:                      # noqa: BLE001 — 하나가 안 돼도 나머지를 정리한다
            problems.append(f"정리하지 못했다 — {type(e).__name__}: {e}")

    for pc in cfg.pcs:
        mine = any(pc is p for p in used)
        if mine and pc.connected:
            step(pc.drop, f"{cfg.folder}/{WORK}/{name}")
        if mine and pc.quit == "done" or pc.started and not (shown and pc is cfg.screen):
            step(pc.stop)
        elif mine and pc.connected:
            step(pc.rest)
        step(pc.disconnect)
    return problems


def _ready(cfg: Config, can: str) -> list[PC]:
    """지금 `can` 을 맡길 수 있는 PC 들. 없으면 거절한다."""
    ready = []
    for pc in (p for p in cfg.pcs if can in p.can):
        try:
            why = pc.busy()
        except (PCError, OSError) as e:
            why = str(e)
        log.info("%s: %s", pc.name, f"맡기지 않는다 — {why}" if why else "맡길 수 있다")
        if not why:
            ready.append(pc)
    if not ready:
        for pc in cfg.pcs:
            pc.disconnect()
        raise Refused("지금 만들 수 있는 PC 가 없다")
    return ready


def _save(cfg: Config, record: dict) -> None:
    json_state.write_json(cfg.keep / record["name"] / "request.json", record)


def _record(cfg: Config, name: str) -> dict:
    """이미 만든 요청의 기록."""
    if not NAME.fullmatch(name) or not (path := cfg.keep / name / "request.json").is_file():
        raise Refused(f"그런 요청이 없다: {name!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def _picture(cfg: Config, record: dict, n: int) -> Path:
    if str(n) not in record["images"]:
        raise Refused(f"{record['name']} 에 {n}번 그림이 없다. 있는 번호: {', '.join(record['images'])}")
    return cfg.keep / record["name"] / f"{record['name']}_{n}.png"


def _flow(cfg: Config, kind: str) -> dict:
    return json.loads(cfg.flows[kind].read_text(encoding="utf-8"))


def _lay(cfg: Config, pc: PC, name: str, picture: Path) -> None:
    """재료 그림을 그 PC 의 만들기 폴더에 놓는다. 워크플로에는 `_laid` 의 이름으로 적는다."""
    pc.put(f"{cfg.folder}/{WORK}/{name}", f"{name}_from_{picture.name}", picture.read_bytes())


def _laid(cfg: Config, name: str, picture: Path) -> str:
    return f"{cfg.folder}/{WORK}/{name}/{name}_from_{picture.name} [output]"


def _png(made: dict[str, list[bytes]], node: str, count: int) -> list[bytes]:
    files = made.get(node, [])
    if len(files) != count or not all(f.startswith(b"\x89PNG") for f in files):
        raise PCError(f"그림 {count}장이 나와야 하는데 {len(files)}장이거나 PNG 가 아니다")
    return files


def _produce(cfg: Config, record: dict, pcs: list[PC], into: str, jobs: dict, files: list[Path]) -> None:
    """`jobs[번호](pc)` 로 만들어 `record[into]` 에 적고, 다 되면 `files` 를 보여 준다. 못 한 것은 `problems` 에 남긴다."""
    name, guard, shown = record["name"], threading.Lock(), False
    record["shown"], record["problems"] = False, []

    def work(pc: PC, n: int) -> None:
        began = time.monotonic()
        entry = jobs[n](pc)
        sec = round(time.monotonic() - began, 1)
        with guard:
            record[into][str(n)] = {**entry, "pc": pc.name, "sec": sec}
            _save(cfg, record)
        log.info("%s: %s %d번 %.0f초", pc.name, into, n, sec)

    try:
        if why := spread(cfg, list(jobs), pcs, work):
            record["problems"].append(why)
        else:
            try:
                _show(cfg, name, files)
                shown = record["shown"] = True
            except (PCError, OSError, ValueError) as e:
                record["problems"].append(f"{cfg.show} 에 넣지 못했다. 결과는 마스터에 있다 — {e}")
    finally:
        record["problems"] += _tidy(cfg, name, pcs, shown)
        record[into] = dict(sorted(record[into].items(), key=lambda x: int(x[0])))
        _save(cfg, record)


def make(cfg: Config, name: str, text: str, count: int) -> dict:
    """컨셉 그림 `count` 장을 만들어 모은다 → 요청 기록."""
    if not NAME.fullmatch(name):
        raise Refused(f"요청 이름은 영어 소문자·숫자·밑줄 2~40자다: {name!r}")
    if not text.strip() or count < 1:
        raise Refused("설명과 한 장 이상의 장수가 필요하다")
    with alone(cfg.keep):
        box = cfg.keep / name
        if box.exists():
            raise Refused(f"같은 이름의 요청이 있다: {box}")
        raw, base = _flow(cfg, "concept"), secrets.randbelow(2**32 - count)
        out = spot(raw, "SaveImage")

        def job(n: int):
            flow = fill(raw, ("PrimitiveStringMultiline", "몬스터 설명", "value", text.strip()),
                        ("RandomNoise", "", "noise_seed", base + n), ("EmptyFlux2LatentImage", "", "batch_size", 1),
                        ("SaveImage", "", "filename_prefix", f"{cfg.folder}/{WORK}/{name}/{name}"))

            def run(pc: PC) -> dict:
                (box / f"{name}_{n}.png").write_bytes(_png(pc.make(flow), out, 1)[0])
                return {"seed": base + n}
            return run

        jobs = {n: job(n) for n in range(1, count + 1)}
        record = {"name": name, "text": text.strip(), "count": count,
                  "at": datetime.now().astimezone().isoformat(timespec="seconds"), "images": {}, "picks": [], "models": {}}
        pcs = _ready(cfg, "concept")
        box.mkdir()
        try:
            _produce(cfg, record, pcs, "images", jobs, [box / f"{name}_{n}.png" for n in jobs])
        finally:
            if not record["images"]:                # 한 장도 없으면 같은 이름으로 다시 부탁할 수 있게 한다
                shutil.rmtree(box)
        return record


def edit(cfg: Config, name: str, n: int, text: str) -> tuple[int, dict]:
    """`n`번 그림에서 `text` 대로만 바꾼 그림을 다음 번호로 더한다 → (새 번호, 요청 기록)."""
    if not text.strip():
        raise Refused("고칠 내용이 필요하다")
    with alone(cfg.keep):
        record = _record(cfg, name)
        source = _picture(cfg, record, n)
        new = max(record["count"], *map(int, record["images"])) + 1
        raw, seed, target = _flow(cfg, "edit"), secrets.randbelow(2**32), source.with_name(f"{name}_{new}.png")
        out = spot(raw, "SaveImage")
        flow = fill(raw, ("PrimitiveStringMultiline", "고칠 내용", "value", text.strip()),
                    ("LoadImage", "", "image", _laid(cfg, name, source)), ("RandomNoise", "", "noise_seed", seed),
                    ("EmptyFlux2LatentImage", "", "batch_size", 1),
                    ("SaveImage", "", "filename_prefix", f"{cfg.folder}/{WORK}/{name}/{name}"))

        def run(pc: PC) -> dict:
            _lay(cfg, pc, name, source)
            target.write_bytes(_png(pc.make(flow), out, 1)[0])
            return {"seed": seed, "from": n, "edit": text.strip()}

        _produce(cfg, record, _ready(cfg, "concept"), "images", {new: run}, [target])
        return new, record


def pick(cfg: Config, name: str, n: int, why: str) -> dict:
    """사용자가 고른 번호와 이유를 적는다 → 요청 기록. 모델링은 마지막에 고른 것을 쓴다."""
    if not why.strip():
        raise Refused("고른 이유가 필요하다")
    with alone(cfg.keep):
        record = _record(cfg, name)
        _picture(cfg, record, n)
        record["picks"].append({"image": n, "why": why.strip(), "at": datetime.now().astimezone().isoformat(timespec="seconds")})
        _save(cfg, record)
        return record


def model(cfg: Config, name: str) -> tuple[int, dict]:
    """마지막에 고른 그림으로 3D 모델을 만든다 → (모델 번호, 요청 기록). 부를 때마다 다른 시드로 하나 더 만든다."""
    with alone(cfg.keep):
        record = _record(cfg, name)
        if not record["picks"]:
            raise Refused("고른 그림이 없다. 사용자가 고른 번호를 먼저 pick 으로 적는다")
        n = record["picks"][-1]["image"]
        source, box = _picture(cfg, record, n), cfg.keep / name
        k, seed, raw = len(record["models"]) + 1, secrets.randbelow(2**32), _flow(cfg, "model")
        work = f"{cfg.folder}/{WORK}/{name}/{name}"
        color, metal, glb = spot(raw, "SaveImage", "여덟 방향 색"), spot(raw, "SaveImage", "여덟 방향 금속"), spot(raw, "SaveGLB")
        flow = fill(raw, ("LoadImage", "", "image", _laid(cfg, name, source)), ("PrimitiveInt", "시드", "value", seed),
                    ("SaveImage", "여덟 방향 색", "filename_prefix", f"{work}_color"),
                    ("SaveImage", "여덟 방향 금속", "filename_prefix", f"{work}_metal"),
                    ("SaveGLB", "", "filename_prefix", f"{work}_model"))
        sheet, solid = box / f"{name}_model{k}.png", box / f"{name}_model{k}.glb"

        def run(pc: PC) -> dict:
            _lay(cfg, pc, name, source)
            made = pc.make(flow)
            views = {"color": _png(made, color, 8), "metal": _png(made, metal, 8)}
            if len(made.get(glb, [])) != 1 or not made[glb][0].startswith(b"glTF"):
                raise PCError("3D 모델 파일이 나오지 않았다")
            (box / f"model{k}").mkdir(exist_ok=True)
            for kind, pictures in views.items():
                for i, png in enumerate(pictures):
                    (box / f"model{k}" / f"{kind}_{i}.png").write_bytes(png)
            _gather(views["color"], sheet)
            solid.write_bytes(made[glb][0])
            return {"seed": seed, "image": n}

        _produce(cfg, record, _ready(cfg, "model"), "models", {k: run}, [sheet, solid])
        return k, record


def _gather(pictures: list[bytes], target: Path) -> None:
    """여덟 방향 그림을 네 장씩 두 줄로 모은다. 왼쪽 위부터 45도씩 돈다."""
    views = [Image.open(io.BytesIO(p)).convert("RGB") for p in pictures]
    w, h = views[0].size
    sheet = Image.new("RGB", (w * 4, h * 2))
    for i, view in enumerate(views):
        sheet.paste(view, (i % 4 * w, i // 4 * h))
    sheet.save(target)


def close(cfg: Config) -> list[str]:
    """사용자가 다 봤다 — 켜 둔 PC 의 ComfyUI 를 끈다 → 끈 PC."""
    with alone(cfg.keep):
        return [p.name for p in cfg.pcs if p.quit == "asked" and p.stop()]


def remove(cfg: Config, name: str) -> int:
    """보여 준 PC 에서 이 요청의 폴더만 지운다 → 지운 파일 수. 마스터 보관본은 그대로 둔다."""
    if not NAME.fullmatch(name):
        raise Refused(f"요청 이름이 아니다: {name!r}")
    with alone(cfg.keep):
        pc = cfg.screen
        try:
            pc.open()
            return pc.drop(f"{cfg.folder}/{name}")
        finally:
            if pc.started:
                pc.stop()
            pc.disconnect()
