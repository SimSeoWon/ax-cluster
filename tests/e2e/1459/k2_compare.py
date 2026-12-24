"""`#1459` K2 — 티켓을 쓰지 않는 요청은 전과 같은 내용을 보내고 같은 답을 받는다.

이 일감을 시작한 리비전의 도구와 지금 도구에 같은 입력을 주고, 마스터로 나가는 요청과 돌려받는 답과 거절하는 말을
비교한다. AXCluster 처럼 요청자가 마스터인 프로젝트의 부모 티켓 글도 비교한다. 아무 데도 쓰지 않는다.

실행: .venv/bin/python tests/e2e/1459/k2_compare.py
"""
from __future__ import annotations

import importlib.util
import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
START = "8de6bb831fd7fa32e4c77f6987a83f8293d1c55e"
SPECS = [
    [{"stem": "A"}],
    [{"stem": "A", "contracts": "고정", "target_files": ["Source/A.h", "Source/A.cpp"], "depends_on": []}],
    [{"stem": "A", "classes": ["AA"], "requires": ["ue5"], "priority": 2, "skeleton": "// x"},
     {"stem": "B", "depends_on": ["A"], "source_files": ["Source/A.h"], "ontology_nodes": ["n"]}],
    [], None, "글",
]
MORE = {"original_request": [None, "", "고쳐줘"], "target_branch": [None, "", "task/x/base"],
        "worker_mode": [None, "codex"], "fixed_version": [None, "M10"]}
NEXT = {"round": [None, 2, "2"], "target_branch": [None, "task/x/base"], "worker_mode": [None, "claude"],
        "rework": [None, [], [{"task_id": "t"}], "false"], "expected_base_commit": [None, "a" * 40]}
REPLIES = [{"ok": True, "work_id": "W1", "round": 1}, {"ok": False, "error": "거절"}]


def load(root: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, root / "client/runtime/client_mcp.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run(mod, tool: str, args: dict, reply: dict) -> str:
    sent = []

    def api(method, path, body=None):
        sent.append([method, path, body])
        return dict(reply)

    with patch.object(mod, "projects_write_api", lambda root=None: api), \
            patch.object(mod, "_wait_command", lambda *a, **k: ("wait", [])):
        try:
            got = getattr(mod, tool)(None, json.loads(json.dumps(args)))
        except Exception as e:                                # noqa: BLE001
            got = f"{type(e).__name__}: {e}"
    return json.dumps([sent, got], ensure_ascii=False)


def grid(base: dict, more: dict):
    for values in itertools.product(*more.values()):
        yield {**base, **{k: v for k, v in zip(more, values) if v is not None}}


def cases():
    for specs in SPECS:
        for title in ("제목", ""):
            for args in grid({"title": title, "specs": specs}, MORE):
                yield "tool_register_work", args
        for args in grid({"work_id": "W1", "specs": specs}, NEXT):
            yield "tool_improve_work", args
    yield "tool_register_work", {"title": "t", "specs": SPECS[0], "work_id": "W1"}


def ticket(root: Path) -> str:
    """그 코드로 만든, 요청자가 마스터인 프로젝트의 부모 티켓."""
    code = """import inspect, types
from master.work import work_tickets as W
from master import ticket_block as TB
who = types.SimpleNamespace(name="AXCluster", requester="master", requester_is_master=True, requester_hosts=lambda: [])
third = who if "cfg" in inspect.signature(W._parent).parameters else who.name
from dataclasses import replace
print(TB.render(replace(W._parent("w", "요청", third, "a" * 40, [], []), plan="1. a")))"""
    r = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    return r.stdout or r.stderr


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ax-1459-k2-") as td:
        old = Path(td) / "old"
        subprocess.run(["git", "-C", str(REPO), "worktree", "add", "-q", "--detach", str(old), START], check=True)
        try:
            before, after = load(old, "client_before"), load(REPO, "client_after")
            bad = total = 0
            for tool, args in cases():
                for reply in REPLIES:
                    total += 1
                    a, b = run(before, tool, args, reply), run(after, tool, args, reply)
                    if a != b:
                        bad += 1
                        if bad <= 3:
                            print(f"다름: {tool} {args}\n  전 {a}\n  뒤 {b}")
            a, b = ticket(old), ticket(REPO)
            total += 1
            if a != b or "마스터" not in a:
                bad += 1
                print(f"다름: 부모 티켓\n{a}\n---\n{b}")
        finally:
            subprocess.run(["git", "-C", str(REPO), "worktree", "remove", "--force", str(old)], check=True)
    print(f"{total}가지 비교 · 차이 {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
