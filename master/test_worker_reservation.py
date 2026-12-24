"""조각 워커 예약(`#1372` T3) — 집기 전에 잡고, 원격 종료가 확인될 때만 풀고, 장부를 못 읽으면 멈추는가.

임시 장부만 쓴다 — 운영 장부·큐·SSH·LLM 을 건드리지 않는다.
실행: .venv/bin/python master/test_worker_reservation.py
"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import issue_lock as IL                      # noqa: E402
from master.work import infer as I                       # noqa: E402
from master.work import runner as R                      # noqa: E402
from master.work import worker_reservation as WR         # noqa: E402

PASS = FAIL = 0
RUN = {"run_id": "a" * 32, "kind": "ssh", "task_id": "t1"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def worker(host):
    return SimpleNamespace(host=host, user="u", path="/c", windows=False, driven="ssh", role="worker", claude="x",
                           checkout_ok=True, capabilities=[], dispatch="", dispatchable=True)


def dead_owner():
    """이미 끝난 프로세스의 신원."""
    p = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    who = {"pid": p.pid, "start": WR._start_ticks(p.pid), "boot": WR._boot_id()}
    p.communicate(b"\n")
    return who


def t_owner(tmp):
    me = {"owner": WR.owner()}
    check("도는 프로세스는 산 것", WR.owner_alive(me))
    check("끝난 프로세스는 죽은 것", not WR.owner_alive({"owner": dead_owner()}))
    check("pid 가 재사용됐으면 죽은 것", not WR.owner_alive({"owner": {**me["owner"], "start": "1"}}))
    check("재부팅 뒤면 죽은 것", not WR.owner_alive({"owner": {**me["owner"], "boot": "x"}}))
    check("신원을 못 읽으면 산 것으로 본다", WR.owner_alive({"owner": {"pid": 1}}))


def t_hold(tmp):
    logs = []
    kw = {"project": "P", "root": tmp, "logf": logs.append}
    hold = WR.reserve(worker("w"), **kw)
    check("이미 잡힌 워커는 None", WR.reserve(worker("W"), **kw) is None)
    check("띄운 실행이 없으면 해제", hold.finish() and IL.busy_workers(tmp) == {})
    hold = WR.reserve(worker("w"), **kw)
    hold.took({"task_id": "t1", "work_id": "w1"})
    watch = hold.watch()
    watch["on_start"](RUN)
    rec = IL.piece_reservations(tmp)["w"]
    check("띄우기 전에 실행 번호·접속 정보가 장부에 있다", rec["task_id"] == "t1" and rec["runs"]
          == [{**RUN, "user": "u", "path": "/c", "windows": False}], str(rec))
    watch["on_exit"]()
    check("종료 확인 뒤 해제", hold.finish() and IL.busy_workers(tmp) == {})
    hold = WR.reserve(worker("w"), **kw)
    hold.watch()["on_start"](RUN)
    check("종료 미확인이면 유지하고 사유를 남긴다", not hold.finish()
          and "종료 미확인" in IL.piece_reservations(tmp)["w"]["note"])
    check("예약·해제·유지마다 로그", all(any(k in m for m in logs) for k in ("reserve", "release", "유지")), str(logs))
    IL.release_piece(tmp, "w", hold.id, by="t", why="t")
    try:
        hold.watch()["on_start"](RUN)
        check("예약이 없어졌으면 띄우지 못한다", False)
    except IL.IssueLockError:
        check("예약이 없어졌으면 띄우지 못한다", True)


def t_recheck(tmp):
    asked = []

    def answer(done):
        return lambda facts, run: (asked.append((facts.host, facts.path, run["run_id"])) or done, "사유")

    def seed(who, runs=(), note=""):
        rid = IL.reserve_piece(tmp, "w", project="P", owner=who)["record"]["reservation_id"]
        for r in runs:
            IL.note_piece(tmp, "w", rid, run={**r, "path": "/other"})
        if note:
            IL.note_piece(tmp, "w", rid, note=note)
        return rid

    quiet = {"logf": lambda _m: None}
    rid = seed(WR.owner(), [RUN])
    check("산 파견 프로세스의 예약은 묻지도 풀지도 않는다", WR.recheck(tmp, ended=answer(True), **quiet) == []
          and not asked and "w" in IL.busy_workers(tmp))
    IL.release_piece(tmp, "w", rid, by="t", why="t")
    seed(dead_owner())
    WR.recheck(tmp, ended=answer(False), **quiet)
    check("띄우기 전에 죽은 예약은 해제", not asked and IL.busy_workers(tmp) == {})
    rid = seed(dead_owner(), [RUN, {**RUN, "run_id": "b" * 32}])
    left = WR.recheck(tmp, ended=lambda f, r: (r["run_id"][0] == "a", "사유"), **quiet)
    check("하나라도 미확인이면 유지하고 돌려준다", len(left) == 1 and "bbbbbbbb" in left[0]["note"]
          and "aaaaaaaa" not in left[0]["note"], str(left))
    WR.recheck(tmp, ended=answer(True), **quiet)
    check("모두 확인되면 해제 — 적힌 체크아웃으로 묻는다", IL.busy_workers(tmp) == {}
          and asked[0] == ("w", "/other", "a" * 32), str(asked))
    seed(WR.owner(), [RUN], note="원격 종료 미확인")
    WR.recheck(tmp, ended=answer(True), **quiet)
    check("프로세스가 살아 있어도 손 뗀 예약은 다시 묻는다", IL.busy_workers(tmp) == {})


def t_by_hand(tmp):
    rid = IL.reserve_piece(tmp, "w", project="P", owner=WR.owner())["record"]["reservation_id"]
    quiet = {"root": tmp, "logf": lambda _m: None}
    check("쓰는 중인 예약은 사람도 못 푼다", WR.release_by_hand("w", rid, "사유", **quiet)["reason"] == "in_use")
    IL.note_piece(tmp, "w", rid, note="원격 종료 미확인")
    out = io.StringIO()
    with patch.object(WR, "default_root", lambda: tmp), contextlib.redirect_stdout(out):
        listed = WR.main(["list"])
        empty = WR.main(["release", "w", rid, " "])
        wrong = WR.main(["release", "w", "x", "사유"])
        done = WR.main(["release", "w", rid, "직접", "확인함"])
        usage = WR.main([])
    text = out.getvalue()
    check("목록에 워커·예약 번호·사유가 보인다", listed == 0 and rid in text and "종료 미확인" in text, text)
    check("사유 없음·다른 번호는 거절", (empty, wrong, usage) == (1, 1, 2))
    check("사유를 적으면 해제하고 이력에 남는다", done == 0 and IL.busy_workers(tmp) == {}
          and "직접 확인함" in IL._load(tmp)["history"][-1]["why"])


def many(tmp, hosts, tasks, *, dispatch=None, parallel=True, reserve=None):
    """`run_many` 를 임시 장부로 돌린다. `(인계 묶음, 사건 목록)`."""
    events, left = [], list(tasks)

    def claim(host, caps, **kw):
        events.append(("claim", host, dict(IL.busy_workers(tmp)).get(host)))
        return left.pop(0) if left else None

    def run(paths, f, task, **kw):
        events.append(("dispatch", f.host, task["task_id"]))
        if dispatch:
            dispatch(f, task, kw["watch"])
        return I.Response(task_id=task["task_id"], worker=f.host, status=R.DONE)

    with contextlib.ExitStack() as st:
        for ctx in (patch.object(WR, "default_root", lambda: tmp), patch.object(R, "claim", claim),
                    patch.object(R, "waiting_summary", lambda *a, **k: {"reclaimed": 0}),
                    patch.object(R, "remote_ended", lambda f, r: (False, "모름")),
                    patch.object(I, "dispatch_task", run), patch.object(WR, "reserve", reserve or WR.reserve),
                    contextlib.redirect_stdout(io.StringIO())):
            st.enter_context(ctx)
        hand = I.run_many(SimpleNamespace(name="P"), limit=4, facts=[worker(h) for h in hosts], clean=None,
                          parallel=parallel)
    return hand, events


def t_run_many(tmp):
    hand, ev = many(tmp, ["a"], [{"task_id": "t1"}, {"task_id": "t2"}])
    check("집기 전에 예약돼 있다", [e[2]["kind"] for e in ev if e[0] == "claim"] == ["piece"] * 3, str(ev))
    check("두 조각을 돌리고 빈 claim 까지 예약이 남지 않는다", len(hand.items) == 2 and IL.busy_workers(tmp) == {})
    IL.reserve_node(tmp, 7, root_id=1, worker="a")
    hand, ev = many(tmp, ["a"], [{"task_id": "t1"}])
    check("노드가 쓰는 워커뿐이면 집지 않고 사유를 남긴다", ev == [] and "노드 #7" in hand.note, hand.note)
    hand, ev = many(tmp, ["a", "b"], [{"task_id": "t1"}])
    check("남은 워커로만 돈다", {e[1] for e in ev} == {"b"} and len(hand.items) == 1, str(ev))

    real = WR.reserve

    def late(f, **kw):
        return None if f.host == "b" else real(f, **kw)
    hand, ev = many(tmp, ["b", "c"], [{"task_id": "t1"}], parallel=False, reserve=late)
    check("직렬 — 먼저 잡힌 워커면 다음 워커로", {e[1] for e in ev} == {"c"} and len(hand.items) == 1, str(ev))
    hand, ev = many(tmp, ["b"], [{"task_id": "t1"}], reserve=late)
    check("모두 먼저 잡혔으면 집지 않고 물러난다", ev == [] and "먼저 예약" in hand.note, hand.note)

    hand, ev = many(tmp, ["d"], [{"task_id": "t1"}, {"task_id": "t2"}], dispatch=lambda f, t, w: w["on_start"](RUN))
    check("종료 미확인이면 그 워커로 더 집지 않는다", [e[0] for e in ev] == ["claim", "dispatch"]
          and "종료 미확인" in IL.piece_reservations(tmp)["d"]["note"], str(ev))


def t_broken_ledger(tmp):
    IL.state_path(tmp).write_text("{깨짐", encoding="utf-8")
    hand, ev = many(tmp, ["a"], [{"task_id": "t1"}])
    check("장부를 못 읽으면 집지 않는다", ev == [] and "장부" in hand.note, hand.note)
    calls = []
    with patch.object(WR, "default_root", lambda: tmp):
        got = R.run_once(SimpleNamespace(name="P"), facts=[worker("a")], clean=None, api=lambda *a: calls.append(a))
    check("run_once 도 멈춘다", calls == [] and got["task"] is None and "멈췄다" in got["note"], str(got))
    check("장부 바이트 그대로", IL.state_path(tmp).read_text(encoding="utf-8") == "{깨짐")


def t_run_once(tmp):
    seen = []

    def api(method, path, body=None):
        seen.append((path.rsplit("/", 1)[-1], dict(IL.busy_workers(tmp))))
        return {}
    real = WR.reserve

    def late(f, **kw):
        return None if f.host == "a" else real(f, **kw)
    with patch.object(WR, "default_root", lambda: tmp), patch.object(WR, "reserve", late), \
            contextlib.redirect_stdout(io.StringIO()):
        R.run_once(SimpleNamespace(name="P"), facts=[worker("a"), worker("b")], clean=None, api=api)
    check("run_once — 경합이면 다음 워커를 예약한 뒤 집는다", seen and list(seen[0][1]) == ["b"], str(seen))
    check("run_once — 빈 claim 뒤 예약이 남지 않는다", IL.busy_workers(tmp) == {})


def main() -> int:
    for fn in (t_owner, t_hold, t_recheck, t_by_hand, t_run_many, t_broken_ledger, t_run_once):
        with tempfile.TemporaryDirectory() as d:
            try:
                # 로그인 확인(`#1435`)은 여기서 보지 않는다 — 예약만 본다
                with patch("master.work.conductor_auth.check_claude_auth", return_value={"ok": True, "reason": ""}):
                    fn(Path(d))
            except Exception as e:                       # noqa: BLE001
                check(fn.__name__, False, f"예외 {type(e).__name__}: {e}")
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_worker_reservation: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
