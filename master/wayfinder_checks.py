"""웨이파인더 요청자 검수 검사 (`#1068`) — 시험 머지 트리에서 프로젝트가 선언한 검수 검사를 돌린다.

`#1095` — 검사는 Root 프로젝트 `config.yaml` 의 `wayfinder.checks`(`declared_check`)다. AXCluster 는 종전과 같은
공식 통합 한 벌을 선언한다. `integration_check` 는 그 한 벌의 고정판으로 남는다(사람용 CLI·검사).

사용자 결정(2026-11-29): 검수 검사는 워커가 아니라 작업 요청자가 한다. AXCluster 의 요청자는 마스터다.
`wayfinder_branches` 의 `check(tree) -> dict` 자리에 꽂는다(그 모듈은 이 파일을 모른다).

[주의] `AX_PROJECTS_ROOT` 는 운영 루트여야 한다 — 시험 트리(`$PWD`)를 주면 test_sandbox 가 실패한다(#910).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

TIMEOUT = 1800
BLOCK_LINES = 30
_FAIL_HEAD = re.compile(r"^(?:FAIL|ERROR): (\S+)", re.M)


def _ops_root() -> Path:
    env = (os.environ.get("AX_PROJECTS_ROOT") or "").strip()
    return Path(env) if env else Path(__file__).resolve().parents[1]


def failure_detail(text: str, lines: int = BLOCK_LINES) -> tuple[list[str], str]:
    """unittest 출력에서 실패 검사 이름(`FAIL:`/`ERROR:` 머리줄)과 첫 실패 블록(`lines` 줄)을 뽑는다 (`#1069`).

    요약 4줄만으로는 어느 검사가 깨졌는지 몰라 서비스 안 실패를 따로 재현해야 했다.
    """
    names = list(dict.fromkeys(_FAIL_HEAD.findall(text or "")))
    m = _FAIL_HEAD.search(text or "")
    block = "\n".join((text or "")[m.start():].splitlines()[:lines]) if m else ""
    return names, block


def integration_check(tree, *, runner=subprocess.run) -> dict:
    """`tree` 에서 공식 통합(`tests/integration` · test_axcluster.py)을 돌린다. 판정은 종료코드.

    실패면 `failed`(검사 이름)·`detail`(첫 실패 블록)을 함께 싣는다 (`#1069`).
    """
    ops = _ops_root()
    python = ops / ".venv" / "bin" / "python"
    if not python.exists():
        return {"ok": False, "name": "integration", "why": f"운영 venv 가 없다 — {python}"}
    env = {**os.environ, "AX_PROJECTS_ROOT": str(ops)}
    print(f"[wayfinder-check] 공식 통합 시작 — {tree}", file=sys.stderr, flush=True)
    try:
        p = runner([str(python), "-B", "-m", "unittest", "discover", "-s", "tests/integration",
                    "-p", "test_axcluster.py", "-f"], cwd=str(tree), env=env, capture_output=True,
                   text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "name": "integration", "why": f"{TIMEOUT}초 초과"}
    tail = [line for line in ((p.stdout or "") + (p.stderr or "")).splitlines()
            if line.startswith(("Ran ", "OK", "FAILED")) or "실패" in line][-4:]
    print(f"[wayfinder-check] 공식 통합 rc={p.returncode} — {' | '.join(tail)}", file=sys.stderr, flush=True)
    got = {"ok": p.returncode == 0, "name": "integration", "rc": p.returncode, "summary": tail}
    if p.returncode != 0:
        names, block = failure_detail((p.stderr or "") + "\n" + (p.stdout or ""))
        got["failed"] = names
        got["detail"] = block
        print(f"[wayfinder-check] 실패 검사 {len(names)}건 — {', '.join(names) or '(이름 못 읽음)'}",
              file=sys.stderr, flush=True)
    return got


def _run_one(tree, name: str, argv: list, *, runner) -> dict:
    """선언 검사 하나 — 판정은 종료코드. 실패면 실패 검사 이름·첫 실패 블록을 싣는다(`#1069` 와 같은 모양)."""
    env = {**os.environ, "AX_PROJECTS_ROOT": str(_ops_root())}
    print(f"[wayfinder-check] {name} 시작 — {tree} · {' '.join(argv[:8])}", file=sys.stderr, flush=True)
    try:
        p = runner(argv, cwd=str(tree), env=env, capture_output=True, text=True, encoding="utf-8",
                   errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "name": name, "why": f"{TIMEOUT}초 초과"}
    except OSError as error:
        return {"ok": False, "name": name, "why": f"실행 실패 — {type(error).__name__}: {error}"}
    tail = [line for line in ((p.stdout or "") + (p.stderr or "")).splitlines()
            if line.startswith(("Ran ", "OK", "FAILED")) or "실패" in line][-4:]
    print(f"[wayfinder-check] {name} rc={p.returncode} — {' | '.join(tail)}", file=sys.stderr, flush=True)
    got = {"ok": p.returncode == 0, "name": name, "rc": p.returncode, "summary": tail}
    if p.returncode != 0:
        names, block = failure_detail((p.stderr or "") + "\n" + (p.stdout or ""))
        got["failed"] = names
        got["detail"] = block
    return got


def declared_check(checks, *, runner=subprocess.run):
    """`#1095` — 프로젝트 선언 검사([{name, args}])로 `check(tree) -> dict` 를 만든다.

    `args` 의 `{python}` 은 마스터 운영 venv 의 python 으로 바꾼다. 차례로 돌리고 첫 실패에서 멈춘다.
    결과는 단일 검사면 그 결과 그대로(종전 `integration_check` 와 같은 모양), 여럿이면 `checks` 에 모두 싣는다.
    선언이 비어 있으면 통과로 치지 않는다 — 검사 없이 머지하지 않는다.
    """
    from .projects.config import PYTHON_PLACEHOLDER

    rows = [dict(c) for c in (checks or ())]

    def check(tree) -> dict:
        if not rows:
            return {"ok": False, "name": "declared", "why": "선언된 검수 검사가 없다(wayfinder.checks)"}
        python = _ops_root() / ".venv" / "bin" / "python"
        if any(PYTHON_PLACEHOLDER in row["args"] for row in rows) and not python.exists():
            return {"ok": False, "name": rows[0]["name"], "why": f"운영 venv 가 없다 — {python}"}
        results = []
        for row in rows:
            argv = [str(python) if a == PYTHON_PLACEHOLDER else a for a in row["args"]]
            got = _run_one(tree, row["name"], argv, runner=runner)
            results.append(got)
            if not got["ok"]:
                break
        if len(rows) == 1:
            return results[0]
        failed = next((r for r in results if not r["ok"]), None)
        return {"ok": failed is None and len(results) == len(rows), "name": "declared",
                "checks": results, **({"failed_check": failed["name"]} if failed else {})}

    return check
