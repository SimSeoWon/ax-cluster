"""#1524 K3 — 새던 두 검사를 신호 폴더 지정 없이 돌려도 운영 파견이 깨어나지 않는지 본다.

운영 신호 폴더와 `ax-dispatch.service` 는 읽기만 한다. 도는 동안 실제 작업이 파견되면 실패로 나온다 —
그때는 출력의 신호 이름과 기동 시각으로 가린다.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from master.integration_checks import load_checks, run_check  # noqa: E402

SPOOL = Path.home() / "ax-spool" / "dispatch"
CHECKS = ("master/test_requester_tickets.py", "master/test_user_said.py")


def state() -> dict:
    started = subprocess.run(["systemctl", "show", "ax-dispatch.service", "--value", "-p", "ExecMainStartTimestampMonotonic"],
                             capture_output=True, text=True, check=True).stdout.strip()
    return {"폴더 변경 시각": SPOOL.stat().st_mtime_ns, "신호": sorted(f.name for f in SPOOL.iterdir()), "서비스 기동": started}


def main() -> int:
    os.environ.pop("AX_DISPATCH_SPOOL", None)
    listed = {e["path"]: e for e in load_checks(ROOT / "tests/integration/checks.json", ROOT)}
    before, ok = state(), True
    print(f"앞 {before}", flush=True)
    for path in CHECKS:
        rc = subprocess.run([sys.executable, "-B", str(ROOT / path)], cwd=ROOT, capture_output=True).returncode
        got = run_check(ROOT, listed[path])
        time.sleep(2)                       # 신호가 갔다면 서비스가 깨어날 틈을 준다
        now = state()
        same = now == before
        print(f"{path} · 직접 rc {rc} · run_check {got['ok']} · 운영 그대로 {same}" + ("" if same else f" {now}"), flush=True)
        ok = ok and rc == 0 and got["ok"] and same
    print("K3 통과" if ok else "K3 실패")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
