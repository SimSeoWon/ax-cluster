"""`#1363` K1 — 같은 키면 확정에서 케이스를 다시 돌리지 않고, 마감 뒤 기록을 지운다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1363/k1_reuse.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Run                           # noqa: E402

with tempfile.TemporaryDirectory() as d:
    r = Run(Path(d))
    pre = r.finish(False)
    after_pre, saved = r.runs(), r.stored()
    fin = r.finish(True)
    reused = any("미리보기 결과 재사용" in x for x in fin.get("log") or [])
    print(f"미리보기 ok={pre['ok']} 실행={after_pre} 저장={saved} · 확정 ok={fin['ok']} 실행={r.runs()} "
          f"재사용={reused} 기록 남음={r.stored()}")
    if pre["ok"] and fin["ok"] and after_pre == 1 and saved and r.runs() == 1 and reused and not r.stored():
        print("실행 1회 · 미리보기 결과 재사용 · 기록 삭제")
        sys.exit(0)
    print("불일치 —", pre.get("why"), fin.get("why"))
    sys.exit(1)
