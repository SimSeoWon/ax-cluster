"""`#1372` K3 — 예약은 원격 종료가 확인될 때만 풀린다(사람 해제 포함).

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1372/k3_release.py
"""
import contextlib
import io
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import IL, R, RUN, WR, busy, main, run_many, worker      # noqa: E402

CHILD = """
import os, sys
from pathlib import Path
sys.path.insert(0, {here!r})
from common import RUN, WR, worker
hold = WR.reserve(worker('w'), project='P', root=Path({root!r}))
if {claimed}:
    hold.took({{'task_id': 't1', 'work_id': 'w1'}})
    hold.watch()['on_start'](RUN)
os._exit(9)
"""


class Proc:
    """끝나지 않는 ssh."""
    returncode = 0

    def communicate(self, timeout=None, **kw):
        raise subprocess.TimeoutExpired("ssh", timeout)

    def kill(self):
        pass


def ssh_run(answer, **kw):
    """조각 하나를 실제 `_ssh_stoppable` 로 돌린다 — 원격 응답만 대역이다."""
    def dispatch(f, task, watch):
        with patch.object(R.bundle, "_ssh", lambda *a, **k: (0, answer)):
            R._ssh_stoppable(f.host, "u", "x", task_id="t1", poll=0.01, popen=lambda *a, **k: Proc(), **kw, **watch)
    return dispatch


def die(root, claimed):
    code = CHILD.format(here=str(Path(__file__).resolve().parent), root=str(root), claimed=claimed)
    return subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 9


def recheck(root, answer):
    with patch.object(R.bundle, "_ssh", lambda *a, **k: (0, answer)), contextlib.redirect_stdout(io.StringIO()):
        WR.recheck(root)
    return busy(root)


def cases(root):
    task = [{"task_id": "t1"}]

    def normal(f, t, watch):
        watch["on_start"](RUN)
        watch["on_exit"]()
    run_many(root, ["w"], task, dispatch=normal)
    ok = busy(root) == set()
    run_many(root, ["w"], task, dispatch=ssh_run("ALIVE", timeout=0, stop=lambda: False))
    late = busy(root) == {"w"} and recheck(root, "ALIVE") == {"w"} and recheck(root, "GONE") == set()
    run_many(root, ["w"], task, dispatch=ssh_run("ALIVE", timeout=60, stop=lambda: True))
    kept = busy(root) == {"w"} and recheck(root, "GONE") == set()
    run_many(root, ["w"], task, dispatch=ssh_run("GONE", timeout=60, stop=lambda: True))
    cancel = kept and busy(root) == set()
    before = die(root, False) and busy(root) == {"w"} and recheck(root, "ALIVE") == set()
    # 큐가 리스를 회수해 조각이 대기로 돌아가도(장부는 큐를 보지 않는다) 원격이 남아 있으면 다시 집지 않는다
    after = die(root, True) and recheck(root, "ALIVE") == {"w"}
    with patch.object(R, "remote_ended", lambda f, r: (False, "남아 있다")):
        hand, claims = run_many(root, ["w"], task)
    after = after and claims == [] and recheck(root, "NOSID") == set()
    hand_free = die(root, True) and recheck(root, "ALIVE") == {"w"}
    rid = IL.piece_reservations(root)["w"]["reservation_id"]
    with patch.object(WR, "default_root", lambda: root), contextlib.redirect_stdout(io.StringIO()):
        refused = WR.main(["release", "w", rid, " "]) == 1 and busy(root) == {"w"}
        human = hand_free and refused and WR.main(["release", "w", rid, "직접 확인"]) == 0 and busy(root) == set()
    return [("정상 종료 → 해제", ok), ("시간 초과 미확인 → 유지, 확인 뒤 해제", late),
            ("취소 → 종료 확인일 때만 해제", cancel), ("claim 전 프로세스 사망 → 해제", before),
            ("claim 뒤 프로세스 사망·리스 회수 → 확인까지 유지", after), ("사람 해제 → 사유 필수", human)]


main(cases, "해제 판정")
