"""`#1466` K2 — 커밋·작업 폴더·스펙·케이스가 바뀌거나 검사가 실패했으면 먼저 돌린 결과를 쓰지 않는다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1466/k2_changed.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1363"))
from common import Run, T, spec                  # noqa: E402
from master import finish_check as FC            # noqa: E402


def new_commit(r):
    (r.repo / "c.txt").write_text("c")
    T.sh(r.repo, "add", "c.txt")
    T.sh(r.repo, "commit", "-q", "-m", "add c")


def dirty(r):
    (r.repo / "untracked.txt").write_text("x")


def spec_text(r):
    r.set_spec(spec(r.count, extra=" — 보강"))


def case_list(r):
    r.set_spec(spec(r.count, word="ok-1466-b"))


ok = 0
for name, change in (("끝 커밋", new_commit), ("작업 폴더", dirty), ("스펙", spec_text), ("케이스", case_list),
                     ("실패한 검사", None)):
    with tempfile.TemporaryDirectory() as d:
        r = Run(Path(d))
        if change is None:
            r.set_spec(spec(r.count, fail=True))
        first = FC.run(7, repo=r.repo, getter=r.get, lock_root=r.lk, out=lambda m: None)
        if change is not None:
            change(r)
        pre = r.finish(False)
        good = r.runs() == 2 and first["ok"] is (change is not None)
        if change is None:
            good = good and not pre["ok"] and pre.get("step") == "cases"
        print(f"{name}: 먼저 ok={first['ok']} · 미리보기 뒤 실행 누계={r.runs()} · step={pre.get('step')} · "
              f"{'맞음' if good else '틀림'}")
        ok += good
print(f"다시 실행 {ok}/5")
sys.exit(0 if ok == 5 else 1)
