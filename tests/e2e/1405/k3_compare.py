"""`#1405` K3 — 항목이 없는 개선 요청이 이 일감의 시작 커밋과 같은가.

등록 · 파견 · 워커 실행 시나리오는 `tests/e2e/1396/k3_compare.py` 를 그대로 쓰고, 다음 라운드를 여는 시나리오를
더한다. 인자도 같다.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("k3_compare_1396", REPO / "tests/e2e/1396/k3_compare.py")
BEFORE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BEFORE)

K = BEFORE.K
K.BASELINE = "aa4340e7b0b82d59f4c26244574e287f92afb4da"
K.MIN_SCENARIOS = 43


def improve(rig, wid: str, specs=None, **kw):
    import rig as R                                 # noqa: PLC0415
    from master.work.register import TaskSpec, improve_work  # noqa: PLC0415
    given = [R.spec("b")] if specs is None else specs
    try:
        got = improve_work(wid, [TaskSpec(**s) for s in given], paths=rig.paths(), queue_url=R.QUEUE, poster=rig.post,
                           patch=rig.patch_, **{"round": 2, **kw})
    except Exception as e:                          # noqa: BLE001 — 예외도 결과다
        return f"{type(e).__name__}: {e}"
    return got.summary(), got.base_branch, got.round


def finished(rig) -> str:
    """한 라운드를 끝내고 메인 작업 브랜치를 그 결과로 옮긴다."""
    import rig as R                                 # noqa: PLC0415
    wid = rig.register([R.spec("a")]).work_id
    rig.push_base(wid)
    rig.execute(wid, BEFORE.BEFORE.fill)
    task = rig.tasks()[0]["task_id"]
    rig.set_head(f"task/{wid}/base", rig.heads()[f"task/{wid}/r1/{task}"])
    return wid


def opened(rig, **kw):
    wid = finished(rig)
    return improve(rig, wid, **kw), rig.dispatch(wid), rig.heads()


def refused(rig):
    """다시 열지 못하는 요청들 — 라운드 번호 · 빈 조각 · 1라운드 · 없는 작업."""
    wid = finished(rig)
    return [improve(rig, wid, round=5), improve(rig, wid, []), improve(rig, wid, round=1), improve(rig, "없는작업"),
            improve(rig, "")]


def running(rig):
    import rig as R                                 # noqa: PLC0415
    wid = rig.register([R.spec("a")]).work_id
    rig.push_base(wid)
    return improve(rig, wid)


def twice(rig):
    """연 라운드에 다시 요청하면 거절된다."""
    wid = finished(rig)
    return improve(rig, wid), improve(rig, wid), improve(rig, wid, round=3)


def retried(rig):
    """큐만 열리고 등록이 실패한 뒤 같은 요청을 다시 부른다."""
    wid = finished(rig)
    real = rig.post

    def broken(url, payload):
        if url.endswith("/tasks"):
            raise RuntimeError("등록이 끊겼다")
        return real(url, payload)

    rig.post = broken
    first = improve(rig, wid)
    rig.post = real
    return first, improve(rig, wid)


def no_base(rig):
    import rig as R                                 # noqa: PLC0415
    wid = finished(rig)
    R.git(rig.bare, "update-ref", "-d", f"refs/heads/task/{wid}/base")
    return improve(rig, wid)


def routed(rig):
    import rig as R                                 # noqa: PLC0415
    wid = finished(rig)
    return [rig.route({"work_id": wid, "round": n, "specs": [R.spec("b")]}, improve=True) for n in (4, 2)]


def extra(run) -> None:
    BEFORE.extra(run)
    run("개선 — 다음 라운드", opened)
    run("개선 — 지휘자 지정", lambda r: opened(r, worker_mode="codex"))
    run("개선 — 브랜치 지정", lambda r: opened(r, target_branch="main"))
    run("개선 — 거절", refused)
    run("개선 — 도는 중", running)
    run("개선 — 두 번", twice)
    run("개선 — 이어 하기", retried)
    run("개선 — 브랜치 없음", no_base)
    run("개선 — 통로", routed)


K.EXTRA = extra
K.ENTRY = __file__

if __name__ == "__main__":
    sys.exit(K.main())
