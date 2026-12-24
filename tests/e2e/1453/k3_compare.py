"""`#1453` K3 — 파이썬 티켓은 고치기 전 코드와 지금 코드의 결과가 같다.

이 저장소의 실제 커밋에서 바뀐 파이썬 파일을 티켓의 결과로 보고, 같은 항목으로 두 코드의 판정을 뽑아 견준다.
파이썬도 C++ 도 아닌 파일도 섞는다. 0단계가 받는 파일을 알리는 문장은 이번에 바꾼 것이라 맞춰 놓고 견준다.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
START = "da9ab68c30cbadc722f58dcdeb430a3df8047fda"       # 일감을 시작한 리비전
COMMITS = 60
BIGGEST = 40_000            # 이보다 큰 파일은 뺀다. 두 코드로 여러 번 읽느라 오래 걸린다

PROBE = r'''
import ast, json, sys
sys.path.insert(0, sys.argv[1])
from master.work import prefill, ticket_check as T
assert prefill.__file__.startswith(sys.argv[1]), prefill.__file__

def names(text):
    try:
        return sorted(prefill._named(prefill._scopes(ast.parse(text)), T.NODES))
    except (SyntaxError, ValueError):
        return []

def item(i, type_, kind, target, files, code=""):
    return {"id": f"A{i}", "type": type_, "kind": kind, "target": target, "files": files, "todo": "x", "code": code}

out = []
for case in json.load(open(sys.argv[2], encoding="utf-8")):
    old, new = case["old"], case["new"]
    base = lambda p, old=old: old.get(p) or ""
    items = []
    for f in new:
        if not f.endswith(".py"):
            items.append(item(len(items), "수정", "함수", "main", [f]))
            continue
        had, have = names(base(f)), names(new[f] or "")
        items += [item(len(items), t, "함수", n, [f]) for t, ns in (("신규", [n for n in have if n not in had]), ("제거", [n for n in had if n not in have]),
                  ("수정", [n for n in had if n in have][::3])) for n in ns[:4]]
        line = next((x for x in base(f).splitlines() if len(x) > 30), "")
        items.append(item(len(items), "수정", "구간", line, [f]))
        items.append(item(len(items), "수정", "함수", (had or ["none"])[0], [f], "def f(a):"))
    got = [repr(T.unusable(items, base))]
    texts = {f: t for f, t in new.items() if t is not None}
    for its in (items, items[:2], items[1::2]):
        for zero in (False, True):
            found = T.compare(new, its, base, zero=zero)
            got += [repr((found.lines, found.problems, found.extra, found.gone, found.unread)), T.render(found),
                    repr(T.callers(texts, found.gone))]
    for call in (lambda: prefill.check(texts, base), lambda: prefill.render(prefill.declared({f: t for f, t in texts.items() if f.endswith(".py")}, base)),
                 lambda: prefill.empty(texts), lambda: prefill.missed(texts, items), lambda: prefill.filled(texts, base),
                 lambda: prefill.unfilled(texts, items, base)):
        try:
            got.append(repr(call()))
        except ValueError as e:
            got.append(f"ValueError {e}")
    out.append(got)
json.dump([prefill.RULES, prefill.WORK_RULES, out], open(sys.argv[3], "w", encoding="utf-8"), ensure_ascii=False)
'''


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def body(rev: str, path: str) -> str | None:
    r = subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:{path}"], capture_output=True)
    return None if r.returncode else r.stdout.decode("utf-8", "replace")


def cases() -> list[dict]:
    out = []
    for rev in git("log", "--no-merges", f"-{COMMITS}", "--format=%H", START, "--", "*.py").split():
        files = [f for f in git("diff-tree", "--no-commit-id", "--name-only", "-r", rev).split("\n")
                 if f.endswith((".py", ".md", ".json"))][:8]
        old, new = ({f: body(r, f) for f in files} for r in (f"{rev}^", rev))
        files = [f for f in files if len(old[f] or "") + len(new[f] or "") < 2 * BIGGEST]
        if files:
            out.append({"old": {f: old[f] for f in files}, "new": {f: new[f] for f in files}})
    broken = {"pkg/a.py": "def f(:\n"}
    return [*out, {"old": {"pkg/a.py": "def f():\n    raise NotImplementedError\n"}, "new": broken},
            {"old": broken, "new": {"pkg/a.py": "def f():\n    ...\n"}}]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ax-1453-k3-") as td:
        tmp = Path(td)
        data = subprocess.run(["git", "-C", str(REPO), "archive", START, "master"], check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp / "old", filter="data")
        rows = cases()
        (tmp / "cases.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        (tmp / "probe.py").write_text(PROBE, encoding="utf-8")
        got, both = [], (("old", tmp / "old"), ("new", REPO))
        jobs = [subprocess.Popen([sys.executable, "-B", str(tmp / "probe.py"), str(root), str(tmp / "cases.json"), str(tmp / name) + ".json"],
                                 cwd=td) for name, root in both]
        if any([j.wait() for j in jobs]):
            return 1
        for name, _ in both:
            got.append(json.loads((tmp / f"{name}.json").read_text(encoding="utf-8")))
    old = json.loads(json.dumps(got[0], ensure_ascii=False).replace("파이썬 파일만 받는다", "파이썬과 C++ 파일만 받는다"))
    count = sum(len(r) for r in old[2])
    off = sum(a != b for x, y in zip(old[2], got[1][2]) for a, b in zip(x, y)) + (old[:2] != got[1][:2])
    if "-v" in sys.argv:
        for a, b in [(a, b) for x, y in zip(old[2], got[1][2]) for a, b in zip(x, y) if a != b][:6]:
            at = next((i for i, (p, q) in enumerate(zip(a, b)) if p != q), min(len(a), len(b)))
            print("전", a[max(0, at - 150):at + 200], "\n뒤", b[max(0, at - 150):at + 200], "\n")
    empty = sum(not r["new"] for r in rows)
    print(f"실제 커밋과 깨진 파일 {len(rows)}건 · 판정 {count}개 · 차이 {off}")
    return 1 if off or count < 500 or empty or len(old[2]) != len(got[1][2]) else 0


if __name__ == "__main__":
    sys.exit(main())
