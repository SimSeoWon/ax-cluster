"""`#1363` K3 — 미리보기에서 실패한 결과는 저장하지 않아, 같은 키의 확정에서 다시 돈다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1363/k3_failed_preview.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Run, spec                     # noqa: E402

with tempfile.TemporaryDirectory() as d:
    r = Run(Path(d))
    r.set_spec(spec(r.count, fail=True))
    pre = r.finish(False)
    saved = r.stored()
    fin = r.finish(True)
    print(f"미리보기 ok={pre['ok']} step={pre.get('step')} 저장={saved} · 확정 ok={fin['ok']} step={fin.get('step')} "
          f"실행 누계={r.runs()}")
    if not pre["ok"] and pre.get("step") == "cases" and not saved and fin.get("step") == "cases" and r.runs() == 2:
        print("확정에서 다시 실행")
        sys.exit(0)
    sys.exit(1)
