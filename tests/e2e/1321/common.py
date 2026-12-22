"""`#1321` 실측 공용 — 일감 저장소(이 worktree)를 가리키는 AXCluster 경로와 시작 리비전 선별기.

운영 트윈(진단 DB·설정)은 그대로 읽고 git 은 이 저장소에서 읽는다. 시작 리비전의 `health_static` 을
`git show` 로 꺼내 같은 패키지 안 다른 이름으로 불러 hc-static:1 기준선으로 쓴다. 아무것도 쓰지 않는다.
"""
from __future__ import annotations

import dataclasses
import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from master.context_search.paths import resolve  # noqa: E402

BASE = "e62e19e34a9c85f35e9b6d9e8461e219be89d1d7"     # #1321 시작 리비전(hc-static:1)
_KEEP = tempfile.mkdtemp(prefix="ax1321-base-")


def paths():
    """운영 AXCluster 트윈 경로 — git 만 이 저장소로 바꾼다."""
    return dataclasses.replace(resolve("AXCluster"), clone_dir=str(ROOT))


def head() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout.strip()


def base_static():
    """시작 리비전의 `master/health_static.py` — `master` 패키지 안 다른 이름으로 불러 상대 import 를 그대로 쓴다."""
    src = subprocess.run(["git", "show", f"{BASE}:master/health_static.py"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
    f = Path(_KEEP) / "health_static_base1321.py"
    f.write_text(src, encoding="utf-8")
    name = "master.health_static_base1321"
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod
