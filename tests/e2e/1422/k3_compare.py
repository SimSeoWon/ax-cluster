"""`#1422` K3 — 티켓 없는 작업의 등록 · 개선 요청 · 전진 · 메인 브랜치 적용이 이 일감의 시작 커밋과 같은가.

시나리오는 `tests/e2e/1412/k3_compare.py` 를 그대로 쓰고, 원격 브랜치를 지우는 자리(전진 · 마감)를 더한다.
Redmine 은 메모리다. 인자도 같다.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("k3_compare_1412", REPO / "tests/e2e/1412/k3_compare.py")
BEFORE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BEFORE)

K = BEFORE.K
WHEN = "2026-12-24T00:00:00+0900"
K.BASELINE = "d1bcd9c3224062769a71b410ca8e2c32073b18fa"
K.MIN_SCENARIOS = 43


def built(passed: bool):
    return lambda tree: {"passed": passed, "summary": "통과" if passed else "깨짐"}


def called(rig, wid: str, name: str, **kw):
    """`advance_work` 나 `finalize_work` 를 부른 결과."""
    import rig as R                                 # noqa: PLC0415
    from master.work import review                  # noqa: PLC0415
    work, tasks = review.fetch_work(wid, api=rig.api)
    repo = rig.paths().repo
    if name == "finalize_work":                     # 메인 브랜치는 요청자 체크아웃에서만 올린다
        repo = rig.tmp / "requester"
        if not repo.exists():
            R.git(rig.tmp, "clone", "-q", str(rig.bare), str(repo))
            R.git(repo, "config", "user.name", "r")
            R.git(repo, "config", "user.email", "r@example.invalid")
            R.git(repo, "branch", f"task/{wid}/base", f"origin/task/{wid}/base")
    got = getattr(review, name)(repo, work_id=wid, work=work, tasks=tasks, api=rig.api, **kw)
    return {k: v for k, v in vars(got).items() if k != "question"}


def closing(rig, *steps):
    """조각 하나를 끝낸 뒤 `steps` 를 차례로 부른다. 부를 때마다 원격 브랜치를 함께 적는다."""
    import rig as R                                 # noqa: PLC0415

    def body(rig, _rm):
        wid = rig.register([R.spec("a")]).work_id
        rig.push_base(wid)
        rig.execute(wid, BEFORE.RUNS.fill)
        return [(called(rig, wid, name, **kw), rig.heads()) for name, kw in steps]

    with patch.dict(os.environ, {"GIT_AUTHOR_DATE": WHEN, "GIT_COMMITTER_DATE": WHEN}):
        return BEFORE.BEFORE.BEFORE.with_tickets(rig, body)


def extra(run) -> None:
    BEFORE.extra(run)
    advance = ("advance_work", {"build_fn": built(True), "confirm": True})
    finalize = ("finalize_work", {"reviewer": "사람", "confirm": True})
    run("전진 — 승인", lambda r: closing(r, advance))
    run("전진 — 보기만", lambda r: closing(r, ("advance_work", {"build_fn": built(True)})))
    run("전진 — 검사 실패", lambda r: closing(r, ("advance_work", {"build_fn": built(False), "confirm": True})))
    run("마감 — 전진 뒤", lambda r: closing(r, advance, finalize))
    run("마감 — 전진 없이", lambda r: closing(r, finalize, finalize))


K.EXTRA = extra
K.ENTRY = __file__

if __name__ == "__main__":
    sys.exit(K.main())
