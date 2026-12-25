"""`#1500` K1 — 분산 작업의 Root 티켓 상태를 경우마다 본다. 임시 큐와 임시 Git 원격, 메모리 Redmine 으로 돈다."""
from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stderr
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master")]
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

import test_work_tickets as T                       # noqa: E402

ROOT, rows = 101, []


def see(name: str, want, got) -> None:
    rows.append(want == got)
    print(f"{'됨' if want == got else '안 됨'} · {name} · 기대 {want} · 실제 {got}")


def opened(rig, rm) -> str:
    return rig.register(T.specs(), redmine=rm).work_id


def status(rm) -> str:
    return rm.issues[ROOT]["status"]


def main() -> int:
    with T.running() as (rig, rm):
        wid = opened(rig, rm)
        see("등록만 했다", "신규", status(rm))
        got = T.dispatched(rig, rm, wid)
        see("첫 파견", (True, "진행"), (got["dispatched"], status(rm)))
        see("하위 티켓은 그대로", ["신규", "신규"], [rm.issues[i]["status"] for i in (102, 103)])
    with T.running() as (rig, rm):
        wid = opened(rig, rm)
        rm.fail_at = 3
        got = T.dispatched(rig, rm, wid)
        see("하위 티켓을 못 만들었다", (False, "신규"), (got["dispatched"], status(rm)))
    for kept in ("검토", "해결"):
        with T.running() as (rig, rm):
            wid = opened(rig, rm)
            rm.issues[ROOT]["status"] = kept
            T.dispatched(rig, rm, wid)
            see(f"사람이 「{kept}」로 옮겼다", kept, status(rm))
    with T.running() as (rig, rm):
        wid, real = opened(rig, rm), rm.update_issue
        rm.update_issue = lambda iid, **kw: "[주의] HTTP 500" if kw.get("status_name") else real(iid, **kw)
        err = io.StringIO()
        with redirect_stderr(err):
            got = T.dispatched(rig, rm, wid)
        see("Redmine 이 상태를 받지 않았다(파견함 · 상태 · 까닭이 로그에 있음)", (True, "신규", True),
            (got["dispatched"], status(rm), "바꾸지 못했다 — [주의] HTTP 500" in err.getvalue()))
        rm.update_issue = real
        T.dispatched(rig, rm, wid)
        see("다시 파견하면 재시도한다", "진행", status(rm))
    with T.running() as (rig, rm):
        wid = T.built(rig, rm)
        rm.issues[ROOT]["status"] = "신규"
        T.improve(rig, rm, wid, draft=T.improve(rig, rm, wid).draft.id)
        see("다음 사이클을 등록만 했다", "신규", status(rm))
        T.dispatched(rig, rm, wid)
        see("다음 사이클의 첫 파견", "진행", status(rm))
    print(f"{sum(rows)}/{len(rows)}")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
