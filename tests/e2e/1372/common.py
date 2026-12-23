"""`#1372` 케이스 공용 — 임시 장부 · 대역 워커 · 운영 장부 불변 확인."""
import contextlib
import hashlib
import io
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import issue_lock as IL                      # noqa: E402
from master.work import infer as I                       # noqa: E402
from master.work import runner as R                      # noqa: E402
from master.work import worker_reservation as WR         # noqa: E402

RUN = {"run_id": "a" * 32, "kind": "ssh", "task_id": "t1"}


def worker(host):
    return SimpleNamespace(host=host, user="u", path="/c", windows=False, driven="ssh", role="worker", claude="x",
                           codex="x", checkout_ok=True, capabilities=[], dispatch="", dispatchable=True)


def busy(root):
    return set(IL.busy_workers(root))


def run_many(root, hosts, tasks, *, dispatch=None, reserve=None):
    """실제 `infer.run_many` 를 임시 장부로 돌린다. `(인계 묶음, claim 때 (워커, 그때 예약됐나))`."""
    claims, left = [], list(tasks)

    def claim(host, caps, **kw):
        claims.append((host, host in busy(root)))
        return left.pop(0) if left else None

    def run(paths, f, task, **kw):
        if dispatch:
            dispatch(f, task, kw["watch"])
        return I.Response(task_id=task["task_id"], worker=f.host, status=R.DONE)

    with contextlib.ExitStack() as st:
        for ctx in (patch.object(WR, "default_root", lambda: root), patch.object(R, "claim", claim),
                    patch.object(R, "waiting_summary", lambda *a, **k: {"reclaimed": 0}),
                    patch.object(I, "dispatch_task", run), patch.object(WR, "reserve", reserve or WR.reserve),
                    contextlib.redirect_stdout(io.StringIO())):
            st.enter_context(ctx)
        hand = I.run_many(SimpleNamespace(name="P"), limit=4, facts=[worker(h) for h in hosts], clean=None)
    return hand, claims


def live_digest():
    """운영 장부의 예약 칸 — 진행 중 일감 기록은 다른 세션이 바꿀 수 있어 예약만 본다."""
    data = IL._load(IL.default_root())
    return hashlib.sha256(repr((data.get("node_assignments"), data.get("piece_reservations"))).encode()).hexdigest()


def main(fn, label):
    """`fn(임시 루트) -> [(이름, 통과)]` 를 돌리고 `label 통과/전체` 를 찍는다. 운영 장부가 바뀌면 실패다."""
    before = live_digest()
    with tempfile.TemporaryDirectory(prefix="ax-1372-") as d:
        rows = fn(Path(d))
    for name, ok in rows:
        print(f"  [{'통과' if ok else '실패'}] {name}")
    same = live_digest() == before
    print(f"운영 장부 예약 칸 {'동일' if same else '🔴 바뀜'}")
    good = sum(ok for _, ok in rows)
    print(f"{label} {good}/{len(rows)}")
    sys.exit(0 if same and good == len(rows) else 1)
