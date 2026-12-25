"""`#1499` K2 — 실제 게임 파일에서 읽지 못하는 줄이 고치기 전 코드보다 늘어난 파일이 없다.

일감을 시작한 리비전의 cpp_ticket.py 와 지금 것으로 NS 와 ModularStage 의 C++ 파일을 모두 읽어 견준다. 게임 파일에는 쓰지 않는다.
실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1499/k2_files.py
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from master import source_text                          # noqa: E402
from master.work import cpp_ticket as NOW               # noqa: E402

START = "24d6ec0158d0e5cb15a969ef4c3cf4ec774fe008"       # 일감을 시작한 리비전
TWINS = Path("/home/sim/ax-cluster")
OLD = None


def load(path: str) -> None:
    """시작 리비전의 cpp_ticket.py 를 같은 묶음의 다른 이름으로 읽는다."""
    global OLD
    spec = importlib.util.spec_from_file_location("master.work.cpp_ticket_old", path)
    OLD = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(OLD)


def one(path: Path) -> tuple[str, int, int]:
    text = source_text.read(path).text
    return path.name, len(OLD.read(text).bad), len(NOW.read(text).bad)


def main() -> int:
    worse = 0
    with tempfile.TemporaryDirectory(prefix="ax-1499-") as td:
        old = Path(td) / "cpp_ticket_old.py"
        old.write_bytes(subprocess.run(["git", "-C", str(REPO), "show", f"{START}:master/work/cpp_ticket.py"], check=True,
                                       capture_output=True).stdout)
        for name in ("NS", "ModularStage"):
            files = sorted(p for p in (TWINS / name / "repo/Source").rglob("*") if NOW.is_cpp(str(p)))
            if len(files) < 100:
                print(f"{name}: 파일을 찾지 못했다")
                return 1
            with ProcessPoolExecutor(8, initializer=load, initargs=(str(old),)) as pool:
                rows = list(pool.map(one, files, chunksize=8))
            up, down = [r for r in rows if r[2] > r[1]], [r for r in rows if r[2] < r[1]]
            worse += len(up)
            print(f"{name}: 파일 {len(rows)} · 읽지 못한 줄이 있는 파일 {sum(r[1] > 0 for r in rows)} → {sum(r[2] > 0 for r in rows)}"
                  f" · 줄어든 파일 {len(down)} · 늘어난 파일 {len(up)}")
            for r in (*up, *down):
                print(f"  {r[0]}: {r[1]} → {r[2]}")
    print(f"늘어난 파일 {worse}")
    return 1 if worse else 0


if __name__ == "__main__":
    sys.exit(main())
