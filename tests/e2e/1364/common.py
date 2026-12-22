"""`#1364` 동작 보존 검사 공용 — 시작 리비전의 모듈을 git 에서 불러와 지금 코드와 나란히 돌린다.

분할 전 코드(`BASE`)를 임시 파일로 꺼내 다른 이름으로 import 한다. 두 모듈의 시각·난수(`_now`·`uuid4`)는
같은 순서로 같은 값을 내도록 바꿔 반환값·장부 바이트를 그대로 비교할 수 있게 한다.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

BASE = "4949f32a32b8db206f911428b8d28e60e567724c"     # #1364 시작 리비전(분할 전)
_KEEP = tempfile.mkdtemp(prefix="ax1364-old-")


def old_module(path: str, name: str):
    """`BASE` 의 `path` 를 `name` 모듈로 불러온다."""
    src = subprocess.run(["git", "show", f"{BASE}:{path}"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
    f = Path(_KEEP) / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class _Id:
    def __init__(self, n: int):
        self.hex = f"{n:032x}"


def make_deterministic(mod) -> None:
    """`mod` 의 `_now`·`uuid4` 를 순서대로 같은 값을 내는 가짜로 바꾼다."""
    state = {"t": 0, "u": 0}
    start = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=9)))

    def now() -> str:
        state["t"] += 1
        return (start + timedelta(seconds=state["t"])).isoformat(timespec="microseconds")

    def uuid4():
        state["u"] += 1
        return _Id(state["u"])

    mod._now = now
    mod.uuid4 = uuid4
