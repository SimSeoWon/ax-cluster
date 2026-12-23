"""`#1375` K3 — 요청자 배달 파일만 담은 폴더에서 `review` 가 import 되는가.

    k3_payload.py [--without <배달 경로>]     한 파일을 빼면 실패해야 한다
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from master.client import bundle                                  # noqa: E402

PROBE = ("import sys; sys.path.insert(0, sys.argv[1]); from axmaster.work import review as r; "
         "print(r.__file__); print(r.git_branches.__file__)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--without", default="")
    skip = ap.parse_args().without
    with tempfile.TemporaryDirectory(prefix="ax-1375-") as td:
        lib = Path(td) / "axmaster"
        pairs = [p for p in bundle.payload_pairs("requester") if p[0] != skip]
        for dest, src in pairs:
            path = lib / dest
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(bundle.payload_text(src), encoding="utf-8")
            (path.parent / "__init__.py").touch()
        (lib / "__init__.py").touch()
        p = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE, td], cwd=td, capture_output=True, text=True)
        inside = [line for line in p.stdout.split() if line.startswith(td)]
    ok = p.returncode == 0 and len(inside) == 2
    print(f"배달 파일 {len(pairs)}개 · import {'성공' if ok else '실패'}")
    if not ok:
        print((p.stdout + p.stderr)[-800:])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
