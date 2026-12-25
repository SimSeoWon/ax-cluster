"""`#1511` K1 — 스펙에 전체 검사가 없으면 더해 한 번만 돌리고, 있으면 더하지 않고, 실패하면 마감하지 않는다.

임시 저장소에서 실제 `finish_check.run` 과 `issue_flow.finish` 를 부른다. 전체 검사는 횟수만 세는 짧은 명령이다(#1363 의 도구).

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1511/k1_sweep.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1363"))
from common import Run, spec                     # noqa: E402
from master import finish_check as FC            # noqa: E402

FULL = f"- K2 [통합] 전체 · 기대: 실패 파일 0개 · 명령: {sys.executable} -m master.sweep"
PART = f"- K2 [통합] 일부 · 기대: 실패 파일 0개 · 명령: {sys.executable} -m master.sweep --only a"


def go(line: str = "", fail: bool = False):
    """먼저 돌린 검사 · 미리보기 · 확정의 결과와 그때마다의 전체 검사 누계."""
    with tempfile.TemporaryDirectory() as d:
        r = Run(Path(d))
        if line:
            r.set_spec(spec(r.count).replace("\n\n## 열린 결정", f"\n{line}\n\n## 열린 결정"))
        if fail:
            r.sweep_fail.write_text("x")
        first = FC.run(7, repo=r.repo, getter=r.get, lock_root=r.lk, out=lambda m: None)
        counts = [r.sweeps()]
        steps = [first["ok"]]
        for confirm in (False, True):
            steps.append(r.finish(confirm)["ok"])
            counts.append(r.sweeps())
        return steps, counts


ok = 0
for name, args, want in (
        ("스펙에 없다", {}, ([True] * 3, [1, 1, 1])),
        ("이미 있다", {"line": FULL}, ([True] * 3, [1, 1, 1])),
        ("일부만 있다(--only)", {"line": PART}, ([True] * 3, [2, 2, 2])),
        ("전체 검사가 실패한다", {"fail": True}, ([False] * 3, [1, 2, 3]))):
    got = go(**args)
    print(f"{name}: 통과 {got[0]} · 전체 검사 명령 누계 {got[1]} · {'맞음' if got == want else '틀림'}")
    ok += got == want
print(f"전체 검사 네 경우 {ok}/4")
sys.exit(0 if ok == 4 else 1)
