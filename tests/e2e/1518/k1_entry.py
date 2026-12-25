"""`#1518` K1 — 작업 항목 없는 등록과 다음 사이클은 두 도구 경로에서 거절되고, 항목이 있는 등록은 그대로 된다.

마스터 도구(master/projects/mcp_tools/registry.py)와 요청자 도구가 부르는 곳(master/projects/register_route.py)을 실제로
지난다. 큐·Git 원격·Redmine 은 시험용이다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1518/k1_entry.py
"""
import json
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381"), str(REPO / "client/runtime")]

import rig as RIG                                             # noqa: E402
import test_requester_tickets as TR                           # noqa: E402
import test_work_tickets as TW                                # noqa: E402
from master.projects.mcp_tools import registry as M           # noqa: E402

NEEDLE = "작업 항목(items)을 적어"
bad = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[통과] " if ok else "[실패] ") + name + ("" if ok else f" — {str(detail)[:400]}"))
    if not ok:
        bad.append(name)


def state(rig, rm) -> str:
    """큐 · 티켓 · 원격 브랜치의 지금 모습."""
    return json.dumps([rig.idx.works, rig.idx.tasks, rm.issues, rm.said, rig.posted, rig.heads()],
                      ensure_ascii=False, sort_keys=True, default=str)


def without(given: list[dict]) -> list[dict]:
    return [{k: v for k, v in s.items() if k != "items"} for s in given]


def go(name: str, rig, rm, given: list[dict], register, improve) -> None:
    """한 경로에서 거절 셋과 정상 등록을 본다."""
    before = state(rig, rm)
    for what, call in (("등록", lambda: register(without(given))),
                       ("다음 사이클(없는 작업)", lambda: improve("W", without(given)))):
        said = call()
        check(f"{name} — 항목 없는 {what}은 거절하고 아무것도 쓰지 않는다",
              said.get("ok") is False and NEEDLE in str(said) and state(rig, rm) == before, said)
    shown = register(given)
    check(f"{name} — 항목이 있으면 초안이 나오고 아직 쓰지 않는다",
          shown.get("registered") is False and bool(shown.get("tickets")) and state(rig, rm) == before, shown)
    got = register(given, draft=shown.get("draft", ""))
    check(f"{name} — 확정하면 작업과 Root 티켓과 분산작업 브랜치가 생긴다",
          got.get("ok") is True and got.get("work_id") in rig.idx.works and list(rm.issues) == [101]
          and f"task/{got['work_id']}/base" in rig.heads(), got)
    after = state(rig, rm)
    said = improve(got.get("work_id", ""), without(given))
    check(f"{name} — 있는 작업의 항목 없는 다음 사이클도 거절하고 아무것도 쓰지 않는다",
          said.get("ok") is False and NEEDLE in str(said) and state(rig, rm) == after, said)


def master_tools() -> None:
    with TW.running() as (rig, rm):
        def wired(real):
            return lambda *a, **kw: real(*a, **{**kw, "poster": rig.post, "patch": rig.patch_,
                                                "queue_url": RIG.QUEUE, "redmine": rm})

        def register(given, draft=""):
            return json.loads(M.register_work_tool("시험 작업", "Sim/demo", json.dumps(given), original_request="원 요청",
                                                   draft=draft, prompt_id=TW.typed(rig, "이대로 하자")))

        def improve(wid, given):
            return json.loads(M.improve_work_tool(wid, 2, json.dumps(given), prompt_id=TW.typed(rig, "더 고치자")))

        with patch.object(M, "register_work", wired(M.register_work)), \
                patch.object(M, "improve_work", wired(M.improve_work)), \
                patch.object(M, "resolve", lambda _p: rig.paths()):
            go("마스터 도구", rig, rm, TW.specs(), register, improve)


def requester_tools() -> None:
    with TR.running() as (rig, rm, me):
        ask = {"title": "아이템 값", "original_request": "아이템 값을 고쳐줘"}
        go("요청자 도구", rig, rm, [TR.piece()],
           lambda given, **kw: me.call("register_work", specs=given, **ask, **kw),
           lambda wid, given: me.call("improve_work", work_id=wid, round=2, specs=given))
        check("요청자 도구 — 요청이 마스터의 통로까지 갔다", len(me.sent) == 5, [p for p, _ in me.sent])


if __name__ == "__main__":
    master_tools()
    requester_tools()
    print("K1 실패 — " + ", ".join(bad) if bad else "K1 통과")
    sys.exit(1 if bad else 0)
