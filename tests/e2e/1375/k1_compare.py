"""`#1375` K1 — 동작 보존: 기준선 커밋의 코드와 지금 코드를 같은 시나리오로 돌려 대조한다.

    k1_compare.py                 기준선 1347cf5 ↔ 이 저장소
    k1_compare.py --new <트리>     기준선 ↔ 지정한 트리(도구가 차이를 잡는지 볼 때)

다르면 rc 1 과 다른 항목. 임시 폴더에서만 돌고 운영 저장소·원격은 읽지도 쓰지도 않는다(기준선 추출만 읽기).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BASELINE = "1347cf57c7474f6ebb6948fc7dec2bb8d24030c6"
MIN_SCENARIOS = 35
STAMP = "2026-12-23T00:00:00+0000"
TMP_TREE = re.compile(r"ax-wayfinder-merge-[A-Za-z0-9_]+")
DECIDED = re.compile(r'"decided_at": "[^"]+"')


def extract(dest: Path) -> Path:
    dest.mkdir()
    tar = subprocess.run(["git", "-C", str(REPO), "archive", BASELINE, "master"], check=True,
                         capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(dest)], input=tar, check=True)
    return dest


def run(tree: Path, room: Path) -> dict:
    """두 번 다 같은 경로(room)에서 돈다 — 경로 길이가 다르면 잘린 오류 글이 달라진다."""
    shutil.rmtree(room, ignore_errors=True)
    room.mkdir()
    (room / "work").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "AX_"))}
    env.update(PYTHONPATH=str(tree), PYTHONDONTWRITEBYTECODE="1", AX_WORKTREE_BASE=str(room / "trees"),
               GIT_AUTHOR_DATE=STAMP, GIT_COMMITTER_DATE=STAMP, GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_SYSTEM="/dev/null", LC_ALL="C.UTF-8")
    out = room / "out.json"
    p = subprocess.run([sys.executable, str(HERE / "scenarios.py"), str(room / "work"), str(out)],
                       cwd=str(room), env=env, capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        raise SystemExit(f"시나리오 실행 실패 rc={p.returncode} ({tree})\n{p.stdout}{p.stderr[-3000:]}")
    head = p.stdout.strip()
    if f"code={tree.resolve() / 'master'} " not in head:
        raise SystemExit(f"다른 트리의 코드를 돌렸다 — {head}")
    print(head)
    text = TMP_TREE.sub("<TREE>", out.read_text(encoding="utf-8"))
    return json.loads(DECIDED.sub('"decided_at": "<시각>"', text))


def differences(a, b, at: str = "") -> list:
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b))
                for d in differences(a.get(k, "<없음>"), b.get(k, "<없음>"), f"{at}/{k}")]
    return [] if a == b else [f"{at}\n    옛: {str(a)[:300]}\n    새: {str(b)[:300]}"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", type=Path, default=REPO)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="ax-1375-") as td:
        tmp = Path(td)
        old = run(extract(tmp / "old"), tmp / "room")
        new = run(a.new.resolve(), tmp / "room")
    if len(old) < MIN_SCENARIOS:
        print(f"시나리오가 {len(old)}개뿐이다 (최소 {MIN_SCENARIOS})")
        return 1
    found = differences(old, new)
    for line in found:
        print("차이", line)
    print(f"시나리오 {len(old)}개 · 차이 {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
