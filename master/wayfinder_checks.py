"""웨이파인더 요청자 검수 검사 (`#1068`) — 시험 머지 트리에서 AXCluster 공식 통합 검사를 돌린다.

사용자 결정(2026-11-29): 검수 검사는 워커가 아니라 작업 요청자가 한다. AXCluster 의 요청자는 마스터다.
`wayfinder_branches` 의 `check(tree) -> dict` 자리에 꽂는다(그 모듈은 이 파일을 모른다).

[주의] `AX_PROJECTS_ROOT` 는 운영 루트여야 한다 — 시험 트리(`$PWD`)를 주면 test_sandbox 가 실패한다(#910).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TIMEOUT = 1800


def _ops_root() -> Path:
    env = (os.environ.get("AX_PROJECTS_ROOT") or "").strip()
    return Path(env) if env else Path(__file__).resolve().parents[1]


def integration_check(tree) -> dict:
    """`tree` 에서 공식 통합(`tests/integration` · test_axcluster.py)을 돌린다. 판정은 종료코드."""
    ops = _ops_root()
    python = ops / ".venv" / "bin" / "python"
    if not python.exists():
        return {"ok": False, "name": "integration", "why": f"운영 venv 가 없다 — {python}"}
    env = {**os.environ, "AX_PROJECTS_ROOT": str(ops)}
    print(f"[wayfinder-check] 공식 통합 시작 — {tree}", file=sys.stderr, flush=True)
    try:
        p = subprocess.run([str(python), "-B", "-m", "unittest", "discover", "-s", "tests/integration",
                            "-p", "test_axcluster.py", "-f"], cwd=str(tree), env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "name": "integration", "why": f"{TIMEOUT}초 초과"}
    tail = [line for line in ((p.stdout or "") + (p.stderr or "")).splitlines()
            if line.startswith(("Ran ", "OK", "FAILED")) or "실패" in line][-4:]
    print(f"[wayfinder-check] 공식 통합 rc={p.returncode} — {' | '.join(tail)}", file=sys.stderr, flush=True)
    return {"ok": p.returncode == 0, "name": "integration", "rc": p.returncode, "summary": tail}
