"""`#1479` — 승인은 사용자가 실제로 친 말로만 된다.

보인 뒤에 같은 창에서 친 말인지, 이미 쓴 말인지를 입력 기록으로 가리고, 승인이 필요한 여덟 자리가 모두 그 말을
받는지 본다. 배달본을 요청자의 토큰 범위로 돌린다. 임시 큐와 임시 Git 원격, 메모리 Redmine 을 쓴다.
실행: .venv/bin/python master/test_user_said.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master")]

import test_requester_apply as RA                   # noqa: E402
import test_requester_close as RC                   # noqa: E402
import test_requester_tickets as RT                 # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import distribute_ask as DA             # noqa: E402
from master import interview_ledger as IL           # noqa: E402
from master import plan_block as PB                 # noqa: E402
from master import user_said as US                  # noqa: E402

T, RIG, check = RC.T, RC.RIG, RC.check
DONE = set()                                        # 말을 받는 것까지 본 자리


def why(run) -> str:
    try:
        run()
    except US.SaidError as e:
        return str(e)
    return "거절하지 않았다"


# ── 규칙 ────────────────────────────────────────────────────────────────

def test_rules():
    with tempfile.TemporaryDirectory(prefix="ax-1479-") as td:
        root = Path(td)

        def typed(text, window="창", **kw):
            return IL.record_prompt(root, text, session=window, **kw)["id"]

        early = typed("1")
        check("번호가 없으면 거절", "입력 번호" in why(lambda: US.said(root, "", "a", "x")))
        check("기록에 없는 번호", "확인할 수 없다" in why(lambda: US.said(root, "0" * 32, "a", "x")))
        check("보인 적이 없다", "보인 기록이 없다" in why(lambda: US.said(root, early, "a", "x")))
        check("창을 모르면 보였다고 적지 못한다", "창" in why(lambda: US.shown(root, "a")))
        US.shown(root, "a", session="창")
        check("보이기 전에 한 말", "보이기 전" in why(lambda: US.said(root, early, "a", "x")))
        check("다른 창에서 한 말", "다른 창" in why(lambda: US.said(root, typed("좋다", "옆 창"), "a", "x")))
        check("선택지 창의 답", "채팅" in why(lambda: US.said(root, typed("좋다", kind="choice"), "a", "x")))
        old, now = typed("잠깐"), typed("좋다, 머지하자")
        check("가장 최근의 말이 아니다", "현재 사용자 입력" in why(lambda: US.said(root, old, "a", "x")))
        got = US.said(root, now, "a", "drop [2]")
        check("원문을 그대로 돌려준다", got["text"] == "좋다, 머지하자" and not got["again"], str(got))
        US.shown(root, "b", session="창")
        US.shown(root, "a 다음", after="a")
        check("한 화면에서 이어진 것에는 함께 쓴다", US.said(root, now, "a 다음", "merge")["text"] == "좋다, 머지하자")
        for what in ("drop [3]", "drop [2, 3]", "revert", "apply", "test"):
            check(f"같은 화면이어도 그 말로 다른 일은 못 한다 — {what}",
                  "이미 다른 승인" in why(lambda what=what: US.said(root, now, "a", what)))
        later = typed("이것도 하자")
        check("끊긴 명령은 뒤에 다시 불러도 받는다", US.said(root, now, "a", "drop [2]")["again"])
        US.said(root, later, "b", "apply")
        US.shown(root, "a", session="창")
        check("한 번 쓴 말은 다른 승인에 못 쓴다", "이미 다른 승인" in why(lambda: US.said(root, later, "a", "clean")))
        check("다시 보여도 처음 보인 때를 지킨다", US.said(root, typed("그래"), "a", "clean")["text"] == "그래")
        US.shown(root, "c", session="창")
        tested, go = typed("시험은 잘 됐다"), typed("넣자")
        check("시험 결과는 승인보다 먼저 말해도 된다", US.said(root, tested, "c", "test", earlier=True)["text"] == "시험은 잘 됐다"
              and US.said(root, go, "c", "apply")["text"] == "넣자")
        US.shown(root, "d", session="창")
        both = typed("시험 잘 됐다, 넣자")
        check("시험 결과와 적용은 한 번에 말해도 된다", US.said(root, both, "d", "test", earlier=True)["text"]
              == US.said(root, both, "d", "apply")["text"] == "시험 잘 됐다, 넣자")
        check("그 말로 정리까지는 못 한다", "이미 다른 승인" in why(lambda: US.said(root, both, "d", "clean")))
        US.shown(root, "e", session="창")
        merged = typed("머지하자")
        US.said(root, merged, "e", "merge")
        check("머지에 쓴 말로 버리지 못한다", "이미 다른 승인" in why(lambda: US.said(root, merged, "e", "drop [2]")))
        check("그래도 보이기 전의 말은 안 된다", "보이기 전" in why(lambda: US.said(root, early, "c", "test", earlier=True)))


# ── 여덟 자리 ────────────────────────────────────────────────────────────

def guarded(name: str, rig, call, ready, same, text: str) -> tuple[int, str]:
    """`call(입력 번호)` 이 거절할 때 거절하고 `text` 를 받는지 본다. `ready()` 는 사용자에게 보인다."""
    before = T.typed(rig, "다른 이야기")
    ready()
    for case, said in (("번호 없음", ""), ("없는 번호", "f" * 32), ("보이기 전에 한 말", before),
                       ("다른 창에서 한 말", T.typed(rig, "좋다", "옆 창"))):
        rc, out = call(said)
        check(f"{name} — {case}", rc != 0 and same() and any(w in out for w in ("입력", "보이기 전", "다른 창")), out)
    rc, out = call(T.typed(rig, text))
    check(f"{name} — 답을 받는다", rc == 0, out)
    if rc == 0:
        DONE.add(name)
    return rc, out


def test_close():
    with RC.ready() as (rig, rm, wid):
        me = RC.Requester(rig)
        start, seen, both = rig.heads(), "", "103번은 버리고 나머지는 머지하자"

        def show():
            nonlocal seen
            seen = me.seen(wid)

        def same():
            return rig.heads() == start and rm.issues[103].get("status") != "완료"

        def drop(said):
            return me.run("drop", wid, "--ticket", "103", "--seen", seen, "--reason", "안 쓴다", *(("--said", said) if said else ()))
        rc, out = guarded("버리기", rig, drop, show, same, both)
        check("버린 까닭에 원문이 남는다", any(i == 103 and both in n for i, n in rm.said))
        now = out.partition("확인 값 `")[2].partition("`")[0]
        last = IL._load(rig.tmp / RIG.PROJECT)["prompts"][-1]["id"]
        rc, out = me.run("merge", wid, "--seen", now, "--said", last)
        cycle = CB.read(T.body(rm, 101)).cycles[-1]
        check("한 화면을 보고 한 말로 머지까지 한다", rc == 0 and cycle.state == CB.DONE and cycle.opinion == both, out)
        rc, out = me.run("merge", wid, "--seen", now, "--said", last)
        check("같은 명령은 다시 불러도 된다", rc == 0, out)
    with RC.ready() as (rig, rm, wid):
        me, start = RC.Requester(rig), rig.heads()
        box = []
        guarded("머지", rig, lambda said: me.run("merge", wid, "--seen", box[0], *(("--said", said) if said else ())),
                lambda: box.append(me.seen(wid)), lambda: rig.heads() == start, "머지하자")
        check("원문이 Root 티켓에 남는다", CB.read(T.body(rm, 101)).cycles[-1].opinion == "머지하자")


def test_after_merge():
    with RA.ready(cycles=2) as me:
        rig, box = me.rig, {}

        def step(name, what, text, *more, show=()):
            world = me.world()
            return guarded(name, rig, lambda said: me.run(what, "apply", me.wid, "--seen", box[what], *more,
                                                         *(("--said", said) if said else ())),
                           lambda: box.update({what: me.show(what, *show)}), lambda: me.world() == world, text)
        step("되돌리기", "revert", "되돌리자", "--to", "1", "--reason", "느리다", show=("--to", "1"))
        check("되돌린 말이 Root 티켓에 남는다", "되돌리자" in T.body(me.rm, 101))
        with me.undeletable():
            step("메인 브랜치 적용", "main", "넣자")
        check("적용한 말이 Root 티켓에 남는다", any(i == 101 and "넣자" in n for i, n in me.rm.said))
        step("정리", "clean", "지우자")
        check("정리한 말이 Root 티켓에 남는다", "지우자" in T.body(me.rm, 101))


def test_register():
    with RT.running() as (rig, rm, me):
        ask, box = {"title": "아이템 값", "specs": [RT.piece()]}, {}

        def confirm(tool, given):
            def call(said):
                got = me.call(tool, **given, draft=box["draft"], prompt_id=said)
                box["got"] = got
                return (0 if got.get("ok") else 1), str(got)
            return call

        def show(tool, given):
            def run():
                box["draft"] = me.call(tool, **given)["draft"]
            return run
        got = me.call("register_work", **ask, prompt_id="")
        check("입력 번호 없이는 초안도 주지 않는다", got.get("ok") is False and "draft" not in got and RT.nothing(rig, rm), str(got))
        guarded("등록", rig, confirm("register_work", ask), show("register_work", ask), lambda: RT.nothing(rig, rm), "이대로 등록하자")
        check("등록한 말이 Root 티켓에 남는다", any(i == 101 and "이대로 등록하자" in n for i, n in rm.said), str(rm.said))
        wid = box["got"]["work_id"]
        rig.idx.works[wid]["merge_status"] = "ready_for_review"
        RT.close_cycle(rig, rm, wid, RT.advance(rig, f"task/{wid}/base"))
        more = {"work_id": wid, "round": 2, "specs": [RT.piece(todo="3 을 돌려준다")]}
        guarded("다음 사이클", rig, confirm("improve_work", more), show("improve_work", more),
                lambda: rig.work(wid)["round"] == 1, "둘째 사이클 열자")
        check("다음 사이클을 연 말이 Root 티켓에 남는다", any(i == 101 and "둘째 사이클 열자" in n for i, n in rm.said))


def test_distribute():
    with T.running() as (rig, _rm):
        from master import issue_remote
        notes, started = [], []
        body = PB.append("본문", [PB.IssuePlanTask("T1", "대기", "만들기", "pkg/a.py · pkg/b.py")])

        def begin(project, issue, *, check_only, **_kw):
            if not check_only:
                started.append(issue)
            return {"ok": True, "lock_state": "free"}

        def start(said, issue=7):
            got = rig._call("POST", "/api/v1/issue/start", {"project": RIG.PROJECT, "issue_id": issue, "prompt_id": said})
            return (0 if got.get("ok") else 1), str(got)
        with patch.object(issue_remote, "infra_start", begin), \
                patch.object(issue_remote, "default_getter", lambda i: {"description": body}), \
                patch.object(issue_remote, "default_noter", lambda i, **kw: notes.append(kw["notes"]) or "ok"):
            asked = T.typed(rig, "이 플랜으로 하자")
            rc, out = start(asked, 8)
            check("분산 — 묻지 않았으면 물을 말을 준다", rc == 1 and "분산 작업으로 할까요" in out and not started, out)
            guarded("분산", rig, start, lambda: DA.shown(rig.tmp / RIG.PROJECT, 7, DA.ask(["pkg/a.py · pkg/b.py"]),
                                                      T.typed(rig, "이 플랜으로 하자")),
                    lambda: not started, "여기서 하자")
        check("분산하지 않겠다는 말이 일감에 남는다", started == [7] and "여기서 하자" in "".join(notes), str(notes))


def test_distribute_master():
    """AXCluster 일감을 마스터에서 바로 시작해도 같다."""
    from types import SimpleNamespace

    from master import issue_flow, issue_lock, issue_remote
    from master.projects.mcp_tools import issue as MI
    body = PB.append("본문", [PB.IssuePlanTask("T1", "대기", "만들기", "pkg/a.py · pkg/b.py")])
    ctx = SimpleNamespace(session=SimpleNamespace(client_params=SimpleNamespace(client_info=SimpleNamespace(name="claude-code"))))
    with tempfile.TemporaryDirectory(prefix="ax-1479-") as td:
        root, notes, started = Path(td), [], []

        def start(said, issue=7):
            got = json.loads(MI.issue_start_tool(issue, ctx, prompt_id=said))
            return got, str(got)
        with patch.object(IL, "default_root", lambda _p="": root), \
                patch.object(issue_flow, "start", lambda i, client: started.append((i, client)) or {"ok": True}), \
                patch.object(issue_remote, "default_getter", lambda i: {"description": body}), \
                patch.object(issue_remote, "default_noter", lambda i, **kw: notes.append(kw["notes"]) or "ok"):
            asked = IL.record_prompt(root, "#7 진행하자", session="창")["id"]
            got, out = start(asked)
            check("마스터 — 묻지 않고 시작하지 못한다", got.get("step") == "distribute" and not started, out)
            check("마스터 — 묻기 전의 말로는 안 된다", start(asked)[0].get("step") == "distribute" and not started)
            got, out = start(IL.record_prompt(root, "여기서 하자", session="창")["id"])
            check("마스터 — 답을 받으면 시작한다", got["ok"] and started == [(7, "claude-code")] and "여기서 하자" in notes[0], out)
            issue_lock.acquire(root, 7, branch="issue/7", start_rev="a" * 40)
            check("마스터 — 하던 일감은 다시 묻지 않는다", start("")[0]["ok"] and len(started) == 2 and len(notes) == 1)


def test_offline():
    """마스터와 끊기면 승인이 필요한 명령은 멈춘다."""
    with RC.ready() as (rig, rm, wid):
        me = RC.Requester(rig)
        seen, start = me.seen(wid), rig.heads()
        me.cut = "/interview/"
        rc, out = me.run("merge", wid, "--seen", seen, "--said", T.typed(rig, "머지하자"))
        check("끊기면 머지하지 않는다", rc == 1 and "닿지 못했다" in out and rig.heads() == start, out)
        rc, out = me.run("show", wid)
        check("보인 기록을 못 남기면 알린다", rc == 1 and "승인을 받을 수 없다" in out, out)
        me.cut = ""
        with patch.dict(os.environ):
            os.environ.pop("CLAUDE_CODE_SESSION_ID")
            os.environ.pop("CODEX_THREAD_ID", None)
            rc, out = me.run("show", wid)
        check("창을 모르면 알린다", rc == 1 and "창" in out, out)


def test_all():
    want = {"분산", "등록", "다음 사이클", "버리기", "머지", "되돌리기", "메인 브랜치 적용", "정리"}
    check("여덟 자리를 모두 봤다", DONE == want, str(want - DONE))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception as e:                       # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} 이 끝까지 돈다", False, f"{type(e).__name__}: {e}")
    print(f"{'OK' if not T.FAIL else 'FAIL'} test_user_said: {T.PASS}/{T.PASS + T.FAIL} 통과")
    sys.exit(1 if T.FAIL else 0)
