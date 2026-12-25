"""`#1466` K1 — 먼저 돌린 마감 검사를 미리보기와 확정이 다시 돌리지 않는다.

임시 저장소에서 실제 `finish_check.run` 과 `issue_flow.finish` 를 부른다. Redmine 만 임시 것이다(#1363 의 도구).

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1466/k1_once.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1363"))
from common import Run                           # noqa: E402
from master import finish_check as FC            # noqa: E402

with tempfile.TemporaryDirectory() as d:
    r = Run(Path(d))
    first = FC.run(7, repo=r.repo, getter=r.get, lock_root=r.lk)
    counts = [r.runs()]
    pre = r.finish(False)
    counts.append(r.runs())
    fin = r.finish(True)
    counts.append(r.runs())
    print(f"먼저 ok={first['ok']} · 미리보기 ok={pre['ok']} · 확정 ok={fin['ok']} · 실행 누계 {counts} · "
          f"기록 남음={r.stored()}")
    if first["ok"] and pre["ok"] and fin["ok"] and counts == [1, 1, 1] and not r.stored():
        print("세 단계에서 실행 1회")
        sys.exit(0)
    print("불일치 —", first.get("why"), pre.get("why"), fin.get("why"))
    sys.exit(1)
