"""`#1375` K2 — 옮긴 7곳이 공용 함수를 부르고, 같은 git 명령을 따로 들고 있지 않은가 (AST).

    k2_sites.py [--tree <저장소>]
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SHARED = "git_branches"
MERGE, DELETE = ("--no-ff", "--abort"), ("--force-with-lease",)
SITES = (
    ("master/wayfinder_branches.py", "_create", "create_branch", ("push",)),
    ("master/work/subbranch.py", "create", "create_branch", ("push",)),
    ("master/wayfinder_branches.py", "_merge", "merge_one", MERGE),
    ("master/work/review.py", "integrate_durables", "merge_one", MERGE),
    ("master/wayfinder_branches.py", "prune_remote", "delete_branch", DELETE),
    ("master/work/review.py", "prune_merged_subbranches", "delete_branch", DELETE),
    ("master/work/cleanup.py", "_push_delete", "delete_branch", DELETE),
)


def judge(tree: Path, rel: str, func: str, shared: str, own: tuple) -> str:
    """빈 글이면 통과, 아니면 사유."""
    found = [n for n in ast.parse((tree / rel).read_text(encoding="utf-8")).body
             if isinstance(n, ast.FunctionDef) and n.name == func]
    if len(found) != 1:
        return f"함수가 {len(found)}개다"
    node = found[0]
    calls = [n for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name)
             and (n.func.value.id, n.func.attr) == (SHARED, shared)]
    if not calls:
        return f"{SHARED}.{shared} 를 부르지 않는다"
    doc = ast.get_docstring(node, clean=False)
    texts = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
             and n.value != doc]
    left = [w for w in own if any(t == w or t.startswith(w + "=") for t in texts)]
    return f"같은 git 명령이 남아 있다: {left}" if left else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", type=Path, default=REPO)
    tree = ap.parse_args().tree
    good = 0
    for rel, func, shared, own in SITES:
        why = judge(tree, rel, func, shared, own)
        good += not why
        print(f"{'통과' if not why else '실패'} {rel}:{func} → {shared}" + (f" — {why}" if why else ""))
    print(f"공용 호출 {good}/{len(SITES)}")
    return 0 if good == len(SITES) else 1


if __name__ == "__main__":
    sys.exit(main())
