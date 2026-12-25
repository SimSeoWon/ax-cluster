"""여러 PC 를 쓰는 긴 실물 시험의 공용 틀 (`#1509`).

시험 스크립트는 쓸 PC, 값을 모으는 긴 단계(`collect`), 모은 값으로 예/아니오를 내는 판정(`judge`)을 넘긴다.

    from master import live_test
    def collect() -> dict: ...                      값만 모은다. JSON 으로 남길 수 있는 것을 돌려준다
    def judge(facts: dict) -> dict[str, bool]: ...   모은 값만 보고 판정한다
    sys.exit(live_test.main(__file__, [live_test.PC("192.168.0.43", "sim", ports=(41509,))], collect, judge, done="끝줄"))

    tests/e2e/<일감>/k2.py            확인 → 긴 단계 → 판정
    tests/e2e/<일감>/k2.py --check    확인만 한다
    tests/e2e/<일감>/k2.py --judge    마지막에 모은 값으로 판정만 다시 한다. 마감의 근거는 아니다
    python -m master.live_test again <스크립트> --prompt-id <입력 번호>    두 번 이어 실패한 뒤 사용자 답으로 한 번 연다

확인은 긴 단계 전에 이름(스크립트가 쓰는 모듈의 이름이 있는가)과 연결(각 PC 의 SSH 와 시험 포트의 통로)을 본다.
로그와 모은 값은 AXCluster 트윈의 `live/<일감>/<스크립트>/` 에 남는다. 긴 단계나 판정이 두 번 이어 실패하면 세 번째는 거절한다.
"""
from __future__ import annotations

import argparse
import ast
import builtins
import json
import os
import re
import shutil
import subprocess
import symtable
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import ModuleType

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import json_state as JS                 # noqa: E402
from master.source_text import decode               # noqa: E402

CHECK_SEC = 60                                      # 확인 단계 전체의 상한
LIMIT = 2                                           # 이만큼 이어 실패하면 사용자에게 묻는다
KEEP = 10                                           # 스크립트마다 남기는 실행 기록
SINCE = 1509                                        # 이 일감부터 틀을 요구한다
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8")
CHILD = "AX_LIVE_RUN"
_E2E = re.compile(r"tests/e2e/(\d+)/[\w./-]+\.py")


class LiveError(RuntimeError):
    """시험을 시작할 수 없다."""


@dataclass(frozen=True)
class PC:
    """시험이 쓰는 PC. `ports` 는 그 PC 에서 이 기계로 이어질 통로의 포트다."""
    host: str
    user: str
    ports: tuple[int, ...] = ()
    ssh_port: int = 22


# ── 확인 ─────────────────────────────────────────────────────────────────────

def missing_names(source: str, names: dict) -> list[str]:
    """스크립트가 쓰는데 없는 이름. 모듈의 이름과 `patch.object` 로 바꿔 끼울 이름과 정의 없는 이름을 본다."""
    tree = ast.parse(source)
    local = {n.arg for n in ast.walk(tree) if isinstance(n, ast.arg)}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            local |= {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    put = {ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}

    def value(node):
        """노드가 가리키는 모듈이나 그 안의 값 → (찾았나, 값)."""
        if isinstance(node, ast.Name):
            return (node.id in names and node.id not in local), names.get(node.id)
        if isinstance(node, ast.Attribute):
            found, owner = value(node.value)
            if found and hasattr(owner, node.attr):
                return True, getattr(owner, node.attr)
        return False, None

    bad = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and ast.unparse(node) not in put:
            found, owner = value(node.value)
            if found and isinstance(owner, ModuleType) and not hasattr(owner, node.attr):
                bad.setdefault(ast.unparse(node), node.lineno)
        if (isinstance(node, ast.Call) and ast.unparse(node.func).endswith("patch.object") and len(node.args) > 1
                and isinstance(node.args[1], ast.Constant) and not any(k.arg == "create" for k in node.keywords)):
            found, owner = value(node.args[0])
            if found and not hasattr(owner, str(node.args[1].value)):
                bad.setdefault(f"{ast.unparse(node.args[0])}.{node.args[1].value}", node.lineno)
    tables = [symtable.symtable(source, "<live>", "exec")]
    while tables:
        table = tables.pop()
        tables += table.get_children()
        for s in table.get_symbols():
            name = s.get_name()
            if s.is_referenced() and s.is_global() and name not in names and not hasattr(builtins, name):
                bad.setdefault(name, 0)
    return [f"{name} 이 없다" + (f" ({line}행)" if line else "") for name, line in sorted(bad.items(), key=lambda x: x[1])]


def reach(pc: PC, timeout: float) -> str:
    """SSH 로 붙어 시험 포트의 통로를 열었다 닫는다 → 안 되는 까닭. 되면 빈 글."""
    doors = [a for p in pc.ports for a in ("-R", f"127.0.0.1:{p}:127.0.0.1:{p}")]
    argv = [*SSH, "-p", str(pc.ssh_port), "-o", "ExitOnForwardFailure=yes", *doors, f"{pc.user}@{pc.host}", "echo ax-live"]
    what = f"{pc.host}" + (f" 통로 {', '.join(map(str, pc.ports))}" if pc.ports else "")
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=max(timeout, 1))
    except subprocess.TimeoutExpired:
        return f"{what} — {timeout:.0f}초 안에 답이 없다"
    if r.returncode == 0 and b"ax-live" in r.stdout:
        return ""
    return f"{what} — rc {r.returncode} {decode(r.stderr or r.stdout).text.strip()[-300:]}"


def check(source: str, names: dict, pcs, *, limit: float = CHECK_SEC) -> list[str]:
    """긴 단계 전에 틀린 것들. 이름이 틀리면 연결은 보지 않는다."""
    bad = missing_names(source, names)
    if bad:
        return [f"이름 · {b}" for b in bad]
    until = time.monotonic() + limit
    for pc in pcs:
        left = until - time.monotonic()
        why = reach(pc, left) if left > 0 else f"{pc.host} — 확인이 {limit:.0f}초를 넘었다"
        if why:
            bad.append(f"연결 · {why}")
    return bad


# ── 기록 ─────────────────────────────────────────────────────────────────────

def folder(script, root=None) -> Path:
    """그 스크립트의 기록 폴더. 작업 폴더가 달라도 일감과 이름이 같으면 같다."""
    p = Path(script).resolve()
    if not p.parent.name.isdigit():
        raise LiveError(f"실물 시험은 tests/e2e/<일감 번호>/ 에 둔다 — {p}")
    if root is None:
        from master import interview_ledger as IL
        root = IL.default_root()
    return Path(root) / "live" / p.parent.name / p.stem


def _state(box: Path) -> dict:
    try:
        return json.loads((box / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"fails": [], "open": None}


def _change(box: Path, change) -> dict:
    with JS.locked(box, ".lock"):
        data = _state(box)
        change(data)
        JS.write_json(box / "state.json", data)
    return data


def _begin(box: Path, run: Path) -> None:
    """긴 단계를 시작한다고 적는다. 끝까지 못 가고 죽은 것도 실패로 남는다."""
    def change(data):
        if len(data["fails"]) >= LIMIT:
            if not data["open"]:
                raise LiveError(f"이 시험이 {len(data['fails'])}번 이어 실패했다. 사용자에게 묻고 답을 받은 뒤 "
                                f"master.live_test again 으로 연다. 마지막 로그: {data['fails'][-1]['log']}")
            data["open"] = None
        data["fails"].append({"at": datetime.now().astimezone().isoformat(), "log": str(run / "log.txt")})
    _change(box, change)


def again(script, prompt_id: str, *, root=None, ledger=None) -> str:
    """두 번 이어 실패한 시험을 사용자의 답으로 한 번 연다 → 그 답."""
    from master import interview_ledger as IL
    ledger = ledger or IL.default_root()
    prompt = IL.current_prompt(ledger, prompt_id)
    said = " ".join(prompt["text"].split())

    def change(data):
        if len(data["fails"]) < LIMIT:
            raise LiveError("막힌 시험이 아니다")
        if datetime.fromisoformat(prompt["at"]) <= datetime.fromisoformat(data["fails"][-1]["at"]):
            raise LiveError("마지막 실패보다 먼저 한 말이다. 실패를 보이고 답을 새로 받는다")
        if prompt_id in data.setdefault("used", []):
            raise LiveError("이미 쓴 답이다. 답을 새로 받는다")
        data["used"].append(prompt_id)
        data["open"] = {"prompt_id": prompt_id, "said": said}
    _change(folder(script, root), change)
    return said


# ── 실행 ─────────────────────────────────────────────────────────────────────

def _plain(value):
    """JSON 에 없는 값 — 집합은 줄 세운 목록, 그 밖은 글로 남긴다."""
    return sorted(value, key=str) if isinstance(value, (set, frozenset)) else str(value)


def _verdict(judge, facts: dict, done: str) -> bool:
    rows = judge(facts)
    if not rows:
        raise LiveError("판정이 비었다")
    for name, ok in rows.items():
        print(f"{'예' if ok else '아니오'} · {name}")
    good = all(rows.values())
    print(done if good else "끝내지 못했다 — 아니오: " + " · ".join(n for n, ok in rows.items() if not ok))
    return good


def _child(run: Path, collect, judge, done: str) -> int:
    """긴 단계와 판정. 값은 판정 전에 저장하고, 판정은 늘 저장한 모양의 값으로 한다."""
    text = json.dumps(collect(), ensure_ascii=False, indent=1, default=_plain)
    (run / "facts.json").write_text(text, encoding="utf-8")
    return 0 if _verdict(judge, json.loads(text), done) else 1


def main(script, pcs, collect, judge, *, done: str, argv=None, root=None) -> int:
    """시험 스크립트의 입구. 0 통과 · 1 실패나 거절."""
    if os.environ.get(CHILD):
        return _child(Path(os.environ[CHILD]), collect, judge, done)
    ap = argparse.ArgumentParser(description="실물 시험 (#1509)")
    ap.add_argument("--check", action="store_true", help="확인만 한다")
    ap.add_argument("--judge", action="store_true", help="마지막에 모은 값으로 판정만 다시 한다")
    args = ap.parse_args(argv)
    try:
        box = folder(script, root)
        if args.judge:
            runs = sorted(box.glob("runs/*/facts.json"))
            if not runs:
                raise LiveError(f"모은 값이 없다 — {box}")
            print(f"[live] 판정만 다시 한다. 마감의 근거는 아니다 — {runs[-1]}")
            return 0 if _verdict(judge, json.loads(runs[-1].read_text(encoding="utf-8")), done) else 1
        t0 = time.monotonic()
        bad = check(Path(script).read_text(encoding="utf-8"), collect.__globals__, pcs)
        if bad:
            print("[live] 긴 단계를 시작하지 않는다", *bad, sep="\n  ")
            return 1
        print(f"[live] 확인 통과 {time.monotonic() - t0:.1f}초 · PC {len(pcs)}대", flush=True)
        if args.check:
            return 0
        run = box / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        _begin(box, run)
        run.mkdir(parents=True)
    except LiveError as e:
        print(f"[live] 거절 — {e}")
        return 1
    for old in sorted((box / "runs").iterdir())[:-KEEP]:
        shutil.rmtree(old, ignore_errors=True)
    print(f"[live] 전체 로그 {run / 'log.txt'}", flush=True)
    child = subprocess.Popen([sys.executable, "-u", *(["-B"] if sys.dont_write_bytecode else []), str(Path(script).resolve())],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env={**os.environ, CHILD: str(run)})
    with open(run / "log.txt", "wb") as log:
        for line in child.stdout:
            log.write(line)
            log.flush()
            sys.stdout.write(line.decode("utf-8", "replace"))
            sys.stdout.flush()
    rc = child.wait()
    if rc == 0:
        _change(box, lambda data: data.update(fails=[], open=None))
        return 0
    n = len(_state(box)["fails"])
    print(f"[live] {n}번 이어 실패 · 전체 로그 {run / 'log.txt'}"
          + (" · 모은 값이 있어 --judge 로 판정만 다시 할 수 있다" if (run / "facts.json").exists() else "")
          + (" · 다음 실행은 사용자의 답이 있어야 한다" if n >= LIMIT else ""))
    return 1


# ── 마감 검사 ────────────────────────────────────────────────────────────────

def _far(path: Path, e2e: Path, seen: set) -> bool:
    """다른 PC 를 쓰는 시험인가. 불러 쓰는 다른 시험까지 따라간다."""
    if path in seen or not path.is_file():
        return False
    seen.add(path)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    said = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    if any(s == "ssh" or s.startswith("ssh ") for s in said):
        return True
    used = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    used |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module and not n.level}
    near = [path.parent / f"{m}.py" for m in used]
    near += [base / s.removeprefix("tests/e2e/") for s in said if re.fullmatch(r"\w[\w./-]*\.py", s) for base in (path.parent, e2e)]
    return any(_far(p.resolve(), e2e, seen) for p in near)


def unframed(issue_id, commands, cwd) -> list[str]:
    """이번 일감의 시험 가운데 다른 PC 를 쓰면서 틀을 쓰지 않은 것."""
    if int(issue_id) < SINCE or not cwd:
        return []
    e2e, out = Path(cwd).resolve() / "tests/e2e", []
    for m in (m for c in commands for m in _E2E.finditer(c)):
        path = Path(cwd).resolve() / m[0]
        if int(m[1]) == int(issue_id) and m[0] not in out and _far(path, e2e, set()):
            calls = [ast.unparse(n.func) for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)]
            if "live_test.main" not in calls:
                out.append(m[0])
    return out


def cli(argv=None) -> int:
    """막힌 시험을 여는 명령."""
    ap = argparse.ArgumentParser(prog="python -m master.live_test", description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=["again"])
    ap.add_argument("script")
    ap.add_argument("--prompt-id", required=True)
    args = ap.parse_args(argv)
    try:
        print(f"[live] 한 번 연다 — 사용자: {again(args.script, args.prompt_id)}")
        return 0
    except (LiveError, ValueError) as e:
        print(f"[live] 거절 — {e}")
        return 1


if __name__ == "__main__":
    sys.exit(cli())
