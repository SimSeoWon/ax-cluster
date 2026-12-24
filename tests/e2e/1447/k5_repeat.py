"""`#1447` K5 — `test_runner` 를 공식 통합과 같은 환경에서 동시에 40개씩 200번 돌린다.

고치기 전에는 120번 중 2번 실패했다. 강제 종료한 프로세스가 사라지기 전에 확인했기 때문이다.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from master import integration_checks as IC         # noqa: E402

RUNS, JOBS = 200, 40


def main() -> int:
    checks = json.loads((ROOT / "tests/integration/checks.json").read_text(encoding="utf-8"))
    entry = next(c for c in checks if c["path"] == "master/test_runner.py")
    with ThreadPoolExecutor(JOBS) as pool:
        got = list(pool.map(lambda _n: IC.run_check(ROOT, entry), range(RUNS)))
    bad = [r for r in got if not r["ok"]]
    for r in bad:
        print(r["reason"], [ln.strip() for ln in r["stdout"].splitlines() if "[실패]" in ln][:5])
    print(f"실패 {len(bad)} / {RUNS}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
