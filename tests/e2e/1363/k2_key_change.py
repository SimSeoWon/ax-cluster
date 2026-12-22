"""`#1363` K2 — 키(끝 커밋·작업 트리·스펙 해시·케이스 목록)가 하나라도 다르면 확정에서 다시 돈다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1363/k2_key_change.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Run, T, spec                  # noqa: E402


def new_commit(r):
    (r.repo / "c.txt").write_text("c")
    T.sh(r.repo, "add", "c.txt")
    T.sh(r.repo, "commit", "-q", "-m", "add c")


def dirty(r):
    (r.repo / "untracked.txt").write_text("x")


def spec_text(r):
    r.set_spec(spec(r.count, extra=" — 보강"))


def case_list(r):
    r.set_spec(spec(r.count, word="ok-1363-b"))


ok = 0
for name, change in (("끝 커밋", new_commit), ("작업 트리", dirty), ("스펙 해시", spec_text), ("케이스 목록", case_list)):
    with tempfile.TemporaryDirectory() as d:
        r = Run(Path(d))
        pre = r.finish(False)
        change(r)
        fin = r.finish(True)
        rerun = r.runs() == 2 and not any("미리보기 결과 재사용 —" in x for x in fin.get("log") or [])
        print(f"{name}: 미리보기 ok={pre['ok']} · 확정 실행 누계={r.runs()} · 재실행={rerun} · 확정 ok={fin['ok']}"
              f"{'' if fin['ok'] else ' (' + str(fin.get('step')) + ')'}")
        ok += bool(pre["ok"] and rerun)
print(f"재실행 {ok}/4")
sys.exit(0 if ok == 4 else 1)
