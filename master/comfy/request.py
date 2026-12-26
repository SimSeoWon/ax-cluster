"""요청 하나 — 번호를 두 PC 에 나눠 만들고, 마스터에 보관하고, 보여 줄 PC 의 한 폴더에 모은다 (`#1530`)."""
from __future__ import annotations

import copy
import fcntl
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
    concept: Path
    pcs: list[PC]

    @property
    def screen(self) -> PC:
        """결과를 보여 줄 PC."""
        return next(p for p in self.pcs if p.name == self.show)


def load(path: Path = CONFIG) -> Config:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Config(Path(raw["keep"]).expanduser(), raw["show"], raw["folder"], Path(raw["concept"]),
                  [PC(**p) for p in raw["pcs"]])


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


def concept(flow: dict, text: str, seed: int, prefix: str) -> dict:
    """컨셉 워크플로에 설명·시드·저장 이름을 넣고 한 장만 만들게 한다."""
    flow = copy.deepcopy(flow)
    for kind, title, key, value in (("PrimitiveStringMultiline", "몬스터 설명", "value", text),
                                    ("RandomNoise", "", "noise_seed", seed),
                                    ("EmptyFlux2LatentImage", "", "batch_size", 1),
                                    ("SaveImage", "", "filename_prefix", prefix)):
        nodes = [n for n in flow.values() if n["class_type"] == kind
                 and n.get("_meta", {}).get("title", "").startswith(title) and key in n["inputs"]]
        if len(nodes) != 1:
            raise Refused(f"워크플로에서 {title or kind} 자리를 찾지 못했다 ({len(nodes)}곳)")
        nodes[0]["inputs"][key] = value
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


def _show(cfg: Config, name: str, files: dict[int, Path]) -> None:
    """그림을 보여 줄 PC 의 요청 폴더에 넣는다. 화면은 새것부터 보여 주므로 큰 번호부터 넣는다."""
    pc, folder = cfg.screen, f"{cfg.folder}/{name}"
    pc.open()
    if old := pc.listed(folder):
        raise PCError(f"{pc.name}: {folder} 에 이미 그림 {len(old)}장이 있다")
    for n in sorted(files, reverse=True):
        pc.put(folder, files[n].name, files[n].read_bytes())
    want = [files[n].name for n in sorted(files)]
    if (seen := pc.listed(folder)) != want:
        raise PCError(f"{pc.name}: 목록이 {want} 가 아니라 {seen} 이다")
    log.info("%s: %s 에 %d장을 넣었다", pc.name, folder, len(files))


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


def make(cfg: Config, name: str, text: str, count: int) -> dict:
    """컨셉 그림 `count` 장을 만들어 모은다 → 요청 기록. 못 한 것은 `problems` 에 있다."""
    if not NAME.fullmatch(name):
        raise Refused(f"요청 이름은 영어 소문자·숫자·밑줄 2~40자다: {name!r}")
    if not text.strip() or count < 1:
        raise Refused("설명과 한 장 이상의 장수가 필요하다")
    with alone(cfg.keep):
        box = cfg.keep / name
        if box.exists():
            raise Refused(f"같은 이름의 요청이 있다: {box}")
        flow = json.loads(cfg.concept.read_text(encoding="utf-8"))
        base = secrets.randbelow(2**32 - count)
        jobs = {n: concept(flow, text.strip(), base + n, f"{cfg.folder}/{WORK}/{name}/{name}")
                for n in range(1, count + 1)}
        used, record = [], {"name": name, "text": text.strip(), "count": count, "flow": cfg.concept.name,
                            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                            "images": {}, "shown": False, "problems": []}
        shown = False
        try:
            for pc in (p for p in cfg.pcs if "concept" in p.can):
                try:
                    why = pc.busy()
                except (PCError, OSError) as e:
                    why = str(e)
                log.info("%s: %s", pc.name, f"맡기지 않는다 — {why}" if why else "맡긴다")
                if not why:
                    used.append(pc)
            if not used:
                raise Refused("지금 만들 수 있는 PC 가 없다")
            box.mkdir()
            guard = threading.Lock()

            def work(pc: PC, n: int) -> None:
                began = time.monotonic()
                png = pc.make(jobs[n])
                if not png.startswith(b"\x89PNG"):
                    raise PCError(f"{pc.name}: 받은 것이 PNG 가 아니다")
                (box / f"{name}_{n}.png").write_bytes(png)
                with guard:
                    record["images"][str(n)] = {"seed": base + n, "pc": pc.name, "sec": round(time.monotonic() - began, 1)}
                    json_state.write_json(box / "request.json", record)
                log.info("%s: %d번 %.0f초", pc.name, n, time.monotonic() - began)

            if why := share(list(jobs), used, work):
                record["problems"].append(why)
            else:
                try:
                    _show(cfg, name, {n: box / f"{name}_{n}.png" for n in jobs})
                    shown = record["shown"] = True
                except (PCError, OSError, ValueError) as e:
                    record["problems"].append(f"{cfg.show} 에 넣지 못했다. 그림은 마스터에 있다 — {e}")
        finally:
            record["problems"] += _tidy(cfg, name, used, shown)
            if box.is_dir():
                record["images"] = dict(sorted(record["images"].items(), key=lambda x: int(x[0])))
                json_state.write_json(box / "request.json", record)
                if not record["images"]:            # 한 장도 없으면 같은 이름으로 다시 부탁할 수 있게 한다
                    shutil.rmtree(box)
        return record


def close(cfg: Config) -> list[str]:
    """사용자가 다 봤다 — 켜 둔 PC 의 ComfyUI 를 끈다 → 끈 PC."""
    with alone(cfg.keep):
        return [p.name for p in cfg.pcs if p.quit == "asked" and p.stop()]


def remove(cfg: Config, name: str) -> int:
    """보여 준 PC 에서 이 요청의 폴더만 지운다 → 지운 그림 수. 마스터 보관본은 그대로 둔다."""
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
