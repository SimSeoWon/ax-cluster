"""`#1443` K2 — 초안이 늘어난 것 말고는 등록이 이 일감의 시작 커밋과 같은가.

티켓 없는 작업과 게임 프로젝트, 확정한 첫 등록이 만드는 티켓과 브랜치는 `tests/e2e/1439/k2_compare.py` 를 그대로 쓴다.
0단계와 다음 사이클의 초안과 확정을 더한다. 첫 등록은 시험 틀이 초안을 바로 확정한다. Redmine 은 메모리다. 인자도 같다.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("k2_compare_1439", REPO / "tests/e2e/1439/k2_compare.py")
BEFORE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BEFORE)

K = BEFORE.K
K.BASELINE = "6ef5c68af639c94a4b9b2ecfa5178450c95fa803"
K.MIN_SCENARIOS = 51


def with_root(body, **kw):
    """`test_work_tickets` 의 임시 큐와 Root 일감에서 `body(T, rig, rm, args)` 를 돈다 → 결과와 남은 것 전부."""
    import rig as R                                 # noqa: PLC0415, F401 — 검사 모듈이 같은 이름으로 찾는다
    sys.path.append(str(REPO / "master"))
    import test_work_tickets as T                   # noqa: PLC0415
    when = BEFORE.BEFORE.WHEN
    with patch.dict(os.environ, {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}), T.running(**kw) as (rig, rm):
        got = body(T, rig, rm, T.rooted(rm))
        return got, rm.issues, rm.said, rig.calls, rig.tasks(), rig.heads()


def zero(T, rig, _rm, args):
    shown = rig.register(T.zero(), **args)
    kept = rig.heads(), len(rig.calls)
    got = rig.register(T.zero(), draft=shown.draft.id, **args)
    return shown.draft_reply(), kept, got.summary(), got.notices


def zero_changed(T, rig, _rm, args):
    given, shown = T.zero(), rig.register(T.zero(), **args)
    given[0]["contracts"] += " 하나 더"
    return T.said_by(lambda: rig.register(given, draft=shown.draft.id, **args))


def next_cycle(T, rig, rm, _args):
    rm.issues.clear()                               # `built` 이 Root 를 새로 만든다
    wid = T.built(rig, rm)
    shown = T.improve(rig, rm, wid)
    got = T.improve(rig, rm, wid, draft=shown.draft.id)
    return shown.draft_reply(), got.summary(), rig.dispatch(wid, redmine=rm)


def undecided(T, rig, rm, _args):
    return T.said_by(lambda: rig.register(T.zero(), redmine=rm))


def extra(run) -> None:
    BEFORE.extra(run)
    run("0단계 — 초안과 확정", lambda _r: with_root(zero))
    run("0단계 — 확정한 뒤 바뀜", lambda _r: with_root(zero_changed))
    run("0단계 — 정하지 않음", lambda _r: with_root(undecided))
    run("다음 사이클 — 초안과 확정", lambda _r: with_root(next_cycle))


K.EXTRA = extra
K.ENTRY = __file__

if __name__ == "__main__":
    sys.exit(K.main())
