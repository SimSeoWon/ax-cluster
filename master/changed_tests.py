"""변경 기준 국소 검사 선택 (`#1205`) — 바뀐 파일로 돌릴 `master/test_*.py` 를 고른다.

`python -m master.sweep --changed [--base REV]` 가 쓴다. 작업 중 검사를 전수 대신 국소로 돌려
같은 검사를 거듭 돌리며 출력이 세션 문맥에 쌓이는 것을 줄인다. 전수는 마감 때 한 번 돈다(`#1466`).

고르는 규칙(정적 — 실행하지 않는다):

- 기준은 `base`(기본: `origin/main` 과의 갈림점)다. 커밋된 변경·미커밋 변경·추적 안 되는 새 파일을 모두 센다.
- 바뀐 `master/test_*.py` 는 그대로 고른다.
- 바뀐 `.py` 모듈을 **직접** import 하는 `master/test_*.py` 를 고른다(`#1466`) — `master/`·`client/` 아래
  파이썬 파일의 `import`·`from … import` 를 `ast` 로 읽는다. 직접 쓰는 검사가 없는 모듈은 `bare` 로 알린다. 패키지 `__init__.py` 가
  바뀌면 그 패키지 아래 모듈을 import 하는 쪽도 영향으로 본다.

[주의] 한계 — `importlib`·`__import__`·`sys.path` 조작 뒤의 import·`python -m` 서브프로세스·데이터 파일
(`checks.json` 등) 의존과 다른 모듈을 거친 영향은 못 잡는다. 그것은 마감 때 전수(`master.sweep`)가 잡는다.
"""
from __future__ import annotations

import ast
import subprocess
from pathlib import Path

SCAN_DIRS = ("master", "client")
SKIP_PARTS = {"__pycache__", ".ax-issues", ".venv", "node_modules"}


def _git(root: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 실패: {(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout


def default_base(root: Path) -> str:
    """`origin/main` 과의 갈림점. 없으면 `main` 과의 갈림점."""
    for ref in ("origin/main", "main"):
        try:
            return _git(root, "merge-base", "HEAD", ref).strip()
        except RuntimeError:
            continue
    raise RuntimeError("기준 리비전을 못 정했다 — --base 를 준다")


def changed_files(root: Path, base: str) -> list[str]:
    """`base` 이후 바뀐 파일(커밋·미커밋·삭제·추적 안 되는 새 파일) — 저장소 상대 경로."""
    # R781-1 — -z 로 NUL 분리(공백·비ASCII 경로가 쪼개지거나 따옴표·8진수가 되지 않는다)
    names = set(_git(root, "diff", "--name-only", "-z", base, "--").split("\0"))
    names |= set(_git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0"))
    return sorted(n for n in names if n)


def module_of(rel: str) -> str | None:
    """`master/a/b.py` → `master.a.b` · `master/a/__init__.py` → `master.a`. 범위 밖은 None."""
    p = Path(rel)
    if p.suffix != ".py" or not p.parts or p.parts[0] not in SCAN_DIRS:
        return None
    parts = list(p.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _py_files(root: Path):
    for d in SCAN_DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for f in base.rglob("*.py"):
            rel = f.relative_to(root)
            if SKIP_PARTS & set(rel.parts):
                continue
            yield rel.as_posix(), f


def _imports(path: Path, module: str, is_pkg: bool) -> set[str]:
    """그 파일이 import 하는 이름들(점 경로). 읽기·구문 오류면 빈 집합."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return set()
    package = module if is_pkg else module.rpartition(".")[0]
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                anchor = package.split(".") if package else []
                if node.level > 1:
                    anchor = anchor[:len(anchor) - (node.level - 1)]
                base = ".".join(anchor + ([node.module] if node.module else []))
            else:
                base = node.module or ""
            if not base:
                continue
            out.add(base)
            out.update(f"{base}.{a.name}" for a in node.names if a.name != "*")
    return out


def import_graph(root: Path) -> tuple[dict[str, str], dict[str, set[str]], dict[str, set[str]]]:
    """(모듈 → 경로, 모듈 → 의존하는 저장소 안 모듈들, 모듈 → import 한 이름 원문).

    원문은 지워진 모듈(그래프에 없다)을 import 하던 쪽을 찾을 때 쓴다.
    """
    files = {}
    for rel, path in _py_files(root):
        mod = module_of(rel)
        if mod:
            files[mod] = (rel, path)
    deps: dict[str, set[str]] = {}
    raw: dict[str, set[str]] = {}
    for mod, (rel, path) in files.items():
        targets = set()
        raw[mod] = _imports(path, mod, rel.endswith("__init__.py"))
        for name in raw[mod]:
            parts = name.split(".")
            # 가장 긴 저장소 안 모듈 하나 + 그 위 패키지(__init__ 이 함께 실행된다)
            for i in range(len(parts), 0, -1):
                cand = ".".join(parts[:i])
                if cand in files:
                    targets.add(cand)
                    for j in range(1, i):
                        pkg = ".".join(parts[:j])
                        if pkg in files:
                            targets.add(pkg)
                    break
        targets.discard(mod)
        deps[mod] = targets
    return {m: r for m, (r, _) in files.items()}, deps, raw


def _is_test(rel: str) -> bool:
    p = Path(rel)
    return len(p.parts) == 2 and p.parts[0] == "master" and p.name.startswith("test_") and p.suffix == ".py"


def select(root: Path, changed: list[str]) -> dict:
    """바뀐 파일 → 고른 검사.

    돌려주는 값: `tests`(경로 → 근거 한 줄) · `seeds`(바뀐 파이썬 모듈) · `other`(범위 밖·비파이썬 변경) ·
    `bare`(직접 쓰는 검사가 없는 모듈).
    """
    paths, deps, raw = import_graph(root)
    rdeps: dict[str, set[str]] = {}
    for mod, ts in deps.items():
        for t in ts:
            rdeps.setdefault(t, set()).add(mod)
    # 지워진 모듈은 그래프에 없다 — import 원문에 그 이름(또는 그 아래)이 있는 쪽을 역의존으로 잇는다
    for rel in changed:
        gone = module_of(rel)
        if gone and gone not in paths:
            for mod, names in raw.items():
                if any(n == gone or n.startswith(gone + ".") for n in names):
                    rdeps.setdefault(gone, set()).add(mod)
    tests: dict[str, str] = {}
    seeds, other = [], []
    for rel in changed:
        mod = module_of(rel)
        if mod is None:
            other.append(rel)
            continue
        seeds.append(mod)
        if _is_test(rel) and (root / rel).is_file():
            tests[rel] = "변경"
    # #1466 — 바뀐 모듈을 직접 import 하는 검사만. 사슬 끝까지 따라가면 #1498 에서 314개 중 224개였다
    bare = []
    for seed in sorted(set(seeds)):
        users = [paths[m] for m in rdeps.get(seed, ()) if m in paths and _is_test(paths[m])]
        for rel in users:
            tests.setdefault(rel, f"← {seed}")
        if not users and not _is_test(paths.get(seed, "")):
            bare.append(seed)
    return {"tests": dict(sorted(tests.items())), "seeds": sorted(set(seeds)), "other": other,
            "bare": bare}


def plan(root: Path, base: str | None = None) -> dict:
    """`base`(없으면 기본 갈림점) 기준으로 바뀐 파일을 모아 고른다."""
    root = Path(root)
    base = base or default_base(root)
    changed = changed_files(root, base)
    out = select(root, changed)
    out.update(base=base, changed=changed)
    return out


def summary_line(result: dict, limit: int = 12) -> str:
    """고른 결과 한 줄 — 검사 이름(근거)를 앞 `limit` 개만."""
    tests = result["tests"]
    shown = [f"{Path(p).stem}({why})" for p, why in list(tests.items())[:limit]]
    more = f" 외 {len(tests) - limit}" if len(tests) > limit else ""
    return (f"[sweep] 변경 기준 — 기준 {result['base'][:12]} · 바뀐 파일 {len(result['changed'])}"
            f"(파이썬 모듈 {len(result['seeds'])}) · 고른 검사 {len(tests)}"
            + (": " + ", ".join(shown) + more if shown else "")
            + (f" · 직접 쓰는 검사가 없는 모듈 {len(result['bare'])}: {', '.join(result['bare'][:5])}"
               if result.get("bare") else ""))
