"""`#1511` K3 — 전체 검사를 더해도 #1363·#1466 의 실물 시험이 그대로 통과한다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1511/k3_old.py
"""
import subprocess
import sys
from pathlib import Path

E2E = Path(__file__).resolve().parents[1]
OLD = ("1363/k1_reuse.py", "1363/k2_key_change.py", "1363/k3_failed_preview.py",
       "1466/k1_once.py", "1466/k2_changed.py", "1466/k3_after_restart.py")
ok = 0
for name in OLD:
    p = subprocess.run([sys.executable, "-B", str(E2E / name)], capture_output=True, text=True, cwd=E2E.parents[1])
    last = (p.stdout + p.stderr).strip().splitlines()[-1:]
    print(f"{name}: rc={p.returncode} · {last}")
    ok += p.returncode == 0
print(f"옛 실물 시험 {ok}/{len(OLD)}")
sys.exit(0 if ok == len(OLD) else 1)
