"""`#1519` K2 — 지운 파일과 함수를 부르는 코드가 없고, 워커에 보내는 티켓 지시문은 지우기 전과 글자까지 같다.

지운 이름은 시작 리비전과 지금의 `master/work` 를 비교해 구한다. 같은 판정을 시작 리비전에도 돌려 실제로 잡는지 본다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1519/k2_removed.py
"""
import ast
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
START = "6eb2878f6528d418c642855b755011cf45e45054"      # 이 일감의 시작 리비전
GONE_FILES = [*(f"master/work/{n}.py" for n in ("decompose", "distribute", "batching", "norms", "failures", "heuristics",
                                                "porting")),
              "master/bench_skeleton.py", "master/bench_skeleton_codex.py", "master/bench_lane_codex.py",
              "master/client/skills/ax-infer/SKILL.md"]
PAST = ("tests/e2e/1386/",)                              # 지난 일감의 전후 비교. 그때의 두 리비전을 읽는다
PRINT = """
import json, sys
sys.path.insert(0, ".")
from client.runtime import session1_conductor as S
from master.work import runner as R
print(json.dumps([m.__dict__[n] for m in (R, S) for n in ("WORK_TICKET_INSTRUCTION", "NODE_TICKET_INSTRUCTION")]))
"""
bad = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[통과] " if ok else "[실패] ") + name + ("" if ok else f" — {detail}"))
    if not ok:
        bad.append(name)


def names(root: Path) -> dict[str, set]:
    """`master/work` 의 모듈마다 최상위 이름."""
    out = {}
    for p in sorted((root / "master/work").glob("*.py")):
        got = set()
        for node in ast.parse(p.read_text(encoding="utf-8")).body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                got.add(node.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                got |= {t.id for t in targets if isinstance(t, ast.Name)}
        out[p.stem] = got
    return out


def uses(path: Path, rel: str, modules: set) -> set:
    """그 파일이 부르는 `(모듈, 이름)`. 모듈째 가져온 것은 이름이 빈 문자열이다."""
    tree, alias, got = ast.parse(path.read_text(encoding="utf-8")), {}, set()
    inside = rel.startswith("master/work/")
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            package = mod in ("master.work", "work") or (inside and node.level == 1 and not mod)
            stem = mod.rsplit(".", 1)[-1]
            named = stem in modules and ("work." in mod or (inside and node.level == 1))
            for a in node.names:
                if package and a.name in modules:
                    alias[a.asname or a.name] = a.name
                    got.add((a.name, ""))
                elif named:
                    got |= {(stem, ""), (stem, a.name)}
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("master.work."):
                    got.add((a.name.rsplit(".", 1)[-1], ""))
    got |= {(alias[n.value.id], n.attr) for n in ast.walk(tree)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in alias}
    return got


def callers(root: Path, gone: set, modules: set) -> list[str]:
    out = []
    for top in ("master", "client", "tests"):
        for p in sorted((root / top).rglob("*.py")):
            rel = p.relative_to(root).as_posix()
            if not rel.startswith(PAST):
                out += [f"{rel} → {m}.{n}".rstrip(".") for m, n in sorted(uses(p, rel, modules) & gone)]
    return out


def instructions(root: Path) -> list[str]:
    run = subprocess.run([sys.executable, "-B", "-c", PRINT], cwd=root, capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp)
        packed = subprocess.run(["git", "archive", START, "master", "client", "tests"], cwd=REPO, capture_output=True,
                                check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
            tar.extractall(old, filter="data")
        before, after = names(old), names(REPO)
        gone = {(m, "") for m in before.keys() - after.keys()}
        gone |= {(m, n) for m, all_ in before.items() for n in all_ - after.get(m, set())}
        left = [f for f in GONE_FILES if (REPO / f).exists()]
        check(f"지우기로 한 파일 {len(GONE_FILES)}개가 없다", not left, left)
        hits = callers(REPO, gone, set(before))
        check(f"지운 이름 {len(gone)}개를 부르는 코드가 없다", not hits, " / ".join(hits))
        found = callers(old, gone, set(before))
        check(f"같은 판정이 지우기 전 코드에서는 잡는다 ({len(found)}곳)", len(found) > 50, len(found))
        check("마스터와 세션 1 실행기의 지시문이 지우기 전과 같다", instructions(REPO) == instructions(old))
    sys.path.insert(0, str(REPO))
    from master.client import bundle, spec                          # noqa: E402
    check("`ax-infer` 는 배달하지 않고 워커에서 지운다",
          "ax-infer" not in bundle.skills_for("worker") and "ax-infer" in spec.removals_for("worker")["skills"])
    print("K2 실패 — " + ", ".join(bad) if bad else "K2 통과")
    sys.exit(1 if bad else 0)
