"""일감 잠금(`#883` T1) 계약 테스트 — [중요] **활성 일감이 있으면 다른 일감을 시작하지 않는가,
보류가 잠금을 푸는가, 깨진 상태 파일을 덮어쓰지 않는가, 동시 시작에서 이기는 쪽이 하나인가.**

임시 디렉토리만 쓴다 — 실 트윈 루트·Redmine·git 을 건드리지 않는다.
실행: .venv/bin/python master/test_issue_lock.py
"""
from __future__ import annotations

import json
import multiprocessing as mp
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import issue_lock as IL    # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def t_note_author(tmp):
    """`#920` — 작성 계열은 활성 기록에 중복 없이 쌓이고 보류·재개를 넘는다."""
    acq(tmp, 7)
    r = IL.note_author(tmp, 7, "agy", client="antigravity-client")
    check("계열 기록", r["ok"] and r["authors"] == ["agy"], str(r))
    IL.note_author(tmp, 7, "agy")
    IL.note_author(tmp, 7, "claude")
    check("중복 없이 순서대로", IL.current(tmp)["authors"] == ["agy", "claude"], str(IL.current(tmp)))
    IL.pause(tmp, 7)
    acq(tmp, 7)
    check("보류·재개 뒤에도 유지", IL.current(tmp)["authors"] == ["agy", "claude"], str(IL.current(tmp)))
    check("활성 아닌 일감은 거절", not IL.note_author(tmp, 8, "agy")["ok"])


def run(fn):
    with tempfile.TemporaryDirectory() as d:
        try:
            fn(Path(d))
        except Exception as e:                          # noqa: BLE001
            check(fn.__name__, False, f"예외 {type(e).__name__}: {e}")


def acq(root, n, **kw):
    return IL.acquire(root, n, branch=f"issue/{n}", start_rev=f"rev{n}" * 4, **kw)


def t_acquire_free(tmp):
    logs = []
    r = acq(tmp, 7, by="t", why="시작", logf=logs.append)
    check("빈 자리 → ok", r["ok"] and not r.get("already") and not r.get("resumed"), str(r))
    cur = IL.current(tmp)
    check("current = #7 active", cur and cur["issue_id"] == 7 and cur["state"] == "active"
          and cur["branch"] == "issue/7", str(cur))
    check("is_tracked #7", IL.is_tracked(tmp, 7) and not IL.is_tracked(tmp, 8))
    check("로그 한 줄", logs and logs[0].startswith("[issue_lock] #7 acquire:"), str(logs))
    data = json.loads((tmp / IL.STATE_NAME).read_text(encoding="utf-8"))
    check("이력 기록", data["history"][-1]["op"] == "acquire" and data["history"][-1]["by"] == "t")
    check("빈 루트 current → None", IL.current(tmp / "none") is None)


def t_same_issue_already(tmp):
    acq(tmp, 7)
    r = acq(tmp, 7)
    check("같은 일감 → already", r["ok"] and r.get("already"), str(r))


def t_busy_names_holder(tmp):
    acq(tmp, 7)
    logs = []
    r = acq(tmp, 8, logf=logs.append)
    check("다른 일감 → busy", not r["ok"] and r["reason"] == "busy" and r["holder"] == 7
          and r["state"] == "active", str(r))
    check("사유에 #7·보류·취소", "#7" in r["why"] and "보류" in r["why"] and "취소" in r["why"], r["why"])
    check("거절도 로그", logs and "거절(busy)" in logs[0], str(logs))
    check("거절은 상태를 안 바꿈", IL.current(tmp)["issue_id"] == 7 and not IL.is_tracked(tmp, 8))


def t_pause_cycle(tmp):
    acq(tmp, 7)
    r = IL.pause(tmp, 7, why="급한 일")
    check("pause ok", r["ok"] and r["record"]["state"] == "paused", str(r))
    check("pause → 활성 비움", IL.current(tmp) is None)
    check("pause → 추적 유지", IL.is_tracked(tmp, 7) and 7 in IL.paused(tmp))
    r = acq(tmp, 8)
    check("보류 중 다른 일감 시작 ok", r["ok"], str(r))
    r = acq(tmp, 7)
    check("#8 활성 동안 #7 재개 → busy", not r["ok"] and r["holder"] == 8, str(r))
    r = IL.release(tmp, 8, op="complete")
    check("#8 완료", r["ok"] and r["was"] == "active", str(r))
    check("#8 추적 해제", not IL.is_tracked(tmp, 8))
    r = acq(tmp, 7)
    check("#7 재개 → resumed", r["ok"] and r.get("resumed") and r["record"]["state"] == "active"
          and "paused_at" not in r["record"], str(r))
    check("재개는 원래 시작 리비전 유지", r["record"]["start_rev"] == "rev7" * 4)
    check("재개 → 보류 목록 비움", IL.paused(tmp) == {})
    ops = [h["op"] for h in json.loads((tmp / IL.STATE_NAME).read_text())["history"]]
    check("이력 순서", ops == ["acquire", "pause", "acquire", "complete", "resume"], str(ops))


def t_pause_refusals(tmp):
    r = IL.pause(tmp, 7)
    check("활성 없음 pause → 거절", not r["ok"] and r["reason"] == "not_active", str(r))
    acq(tmp, 7)
    r = IL.pause(tmp, 8)
    check("다른 일감 pause → 거절(holder)", not r["ok"] and r["holder"] == 7, str(r))


def t_release(tmp):
    r = IL.release(tmp, 9, op="complete")
    check("모르는 일감 release → 거절", not r["ok"] and r["reason"] == "not_tracked", str(r))
    acq(tmp, 9)
    r = IL.release(tmp, 9, op="close")
    check("op 잘못 → 거절", not r["ok"] and r["reason"] == "bad_op", str(r))
    check("op 잘못 → 상태 유지", IL.is_tracked(tmp, 9))
    r = IL.release(tmp, 9, op="finish", by="issue_flow.finish")
    check("finish op → 활성 해제 (#884 T5)", r["ok"] and r["was"] == "active" and r["op"] == "finish"
          and not IL.is_tracked(tmp, 9), str(r))
    check("finish 이력", IL._load(tmp)["history"][-1]["op"] == "finish")
    acq(tmp, 9)
    IL.pause(tmp, 9)
    r = IL.release(tmp, 9, op="cancel")
    check("보류 일감 cancel ok", r["ok"] and r["was"] == "paused", str(r))
    check("cancel 뒤 추적 없음", not IL.is_tracked(tmp, 9) and IL.current(tmp) is None)


def t_corrupt_not_overwritten(tmp):
    p = tmp / IL.STATE_NAME
    for body in ("{깨짐", json.dumps({"schema": 99, "active": None, "paused": {}, "history": []}),
                 json.dumps({"schema": 1, "active": {"issue_id": "x"}, "paused": {}, "history": []}),
                 json.dumps([1, 2])):
        p.write_text(body, encoding="utf-8")
        for name, fn in (("acquire", lambda: acq(tmp, 7)), ("current", lambda: IL.current(tmp)),
                         ("release", lambda: IL.release(tmp, 7, op="cancel"))):
            try:
                fn()
                raised = False
            except IL.IssueLockError:
                raised = True
            check(f"깨진 파일 {name} → IssueLockError ({body[:12]})", raised)
        check(f"깨진 파일 안 덮어씀 ({body[:12]})", p.read_text(encoding="utf-8") == body)


def _proc_acquire(root, n, q):
    q.put((n, acq(Path(root), n)["ok"]))


def t_concurrent_processes(tmp):
    ctx = mp.get_context("fork")
    q = ctx.Queue()
    ps = [ctx.Process(target=_proc_acquire, args=(str(tmp), 100 + i, q)) for i in range(8)]
    for p in ps:
        p.start()
    res = [q.get(timeout=30) for _ in ps]
    for p in ps:
        p.join(timeout=30)
    winners = [n for n, ok in res if ok]
    check("프로세스 8개 동시 → 승자 하나", len(winners) == 1, str(res))
    cur = IL.current(tmp)
    check("승자 = current", cur and winners and cur["issue_id"] == winners[0], str(cur))


def t_concurrent_threads(tmp):
    res, lock = [], threading.Lock()

    def go(n):
        r = acq(tmp, n)
        with lock:
            res.append((n, r["ok"]))
    ts = [threading.Thread(target=go, args=(200 + i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check("스레드 8개 동시 → 승자 하나", sum(ok for _, ok in res) == 1, str(res))


def t_history_cap(tmp):
    for i in range(IL.HISTORY_CAP):
        acq(tmp, 1)
        IL.pause(tmp, 1)
    data = json.loads((tmp / IL.STATE_NAME).read_text(encoding="utf-8"))
    check("이력 상한", len(data["history"]) == IL.HISTORY_CAP, str(len(data["history"])))
    check("최근 것이 남음", data["history"][-1]["op"] == "pause")


def t_node_assignments(tmp):
    def reserve(n, worker):
        return IL.reserve_node(tmp, n, root_id=1008, worker=worker)

    def move(n, rec, to, why="종료·검수 확인"):
        return IL.advance_node_assignment(tmp, n, assignment_id=rec["assignment_id"],
                                          to=to, by="master", why=why)

    check("단독과 다른 노드는 공존", acq(tmp, 2000)["ok"])
    first = reserve(1037, "worker-a")["record"]
    check("독립 노드·워커는 동시에 배정", reserve(1038, "worker-b")["ok"])
    check("같은 워커는 대소문자와 무관하게 중복 배정 거절", reserve(1040, "Worker-A")["reason"] == "worker_busy")
    check("같은 노드 다른 워커도 거절", reserve(1037, "worker-c")["reason"] == "node_busy")
    check("분산과 단독 중복 방지", acq(tmp, 1037)["reason"] == "node_assigned"
          and reserve(2000, "worker-c")["reason"] == "local_tracked")
    check("확인 근거 없으면 워커 슬롯 유지", not move(1037, first, IL.NODE_REVIEW, "")["ok"]
          and reserve(1040, "worker-a")["reason"] == "worker_busy")
    check("종료 뒤 워커만 재사용", move(1037, first, IL.NODE_REVIEW)["ok"]
          and reserve(1040, "worker-a")["ok"] and reserve(1037, "worker-c")["reason"] == "node_busy")
    check("검수에서 재작업 승인", move(1037, first, IL.NODE_REWORK)["ok"])
    current = reserve(1037, "worker-c")["record"]
    check("같은 티켓 재배정 뒤 늦은 종료 거절", not move(1037, first, IL.NODE_REVIEW)["ok"]
          and IL.node_assignments(tmp)[1037] == current)
    check("검수 뒤 마감은 보호 기록 해제", move(1037, current, IL.NODE_REVIEW)["ok"]
          and move(1037, current, "finished")["ok"] and 1037 not in IL.node_assignments(tmp))


def t_node_assignment_races(tmp):
    from concurrent.futures import ThreadPoolExecutor

    def race(pairs):
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(lambda p: IL.reserve_node(tmp, p[0], root_id=1008, worker=p[1]), pairs))

    for pairs, reason in (([(1037, "a"), (1037, "b")], "node_busy"),
                          ([(1038, "c"), (1039, "c")], "worker_busy")):
        results = race(pairs)
        check(f"동시 배정 경쟁 {reason}", sum(r["ok"] for r in results) == 1
              and any(r.get("reason") == reason for r in results), str(results))


def t_node_write_guard(tmp):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event

    first = IL.reserve_node(tmp, 1037, root_id=1008, worker="a")["record"]
    entered = Event()

    def reassign():
        entered.set()
        for state in (IL.NODE_REVIEW, IL.NODE_REWORK):
            IL.advance_node_assignment(tmp, 1037, assignment_id=first["assignment_id"],
                                       to=state, by="master", why="검수")
        return IL.reserve_node(tmp, 1037, root_id=1008, worker="b")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with IL.node_guard(tmp, 1037):
            next_assignment = pool.submit(reassign)
            check("재배정 시도가 시작됨", entered.wait(2))
            try:
                next_assignment.result(timeout=0.1)
            except TimeoutError:
                check("같은 티켓 쓰기가 끝날 때까지 재배정 대기", True)
            else:
                check("같은 티켓 쓰기가 끝날 때까지 재배정 대기", False)
            check("독립 티켓은 계속 배정", IL.reserve_node(tmp, 1038, root_id=1008, worker="c")["ok"])
        second = next_assignment.result(timeout=2)
        check("쓰기 종료 뒤 새 배정으로 교체", second["ok"] and second["record"]["worker"] == "b")


def t_node_start_submit(tmp: Path):
    """`#1050` T2 — 착수·제출은 현재 실행 배정·같은 워커에만 쓰고, 계열은 배정에서만 온다."""
    check("알 수 없는 작성 계열 예약 거절",
          IL.reserve_node(tmp, 1050, root_id=1008, worker="a", family="agy")["reason"] == "invalid")
    rec = IL.reserve_node(tmp, 1050, root_id=1008, worker="a", family="claude")["record"]
    aid, rev = rec["assignment_id"], "1" * 40
    check("다른 워커 이름의 착수 거절",
          IL.start_node_work(tmp, 1050, assignment_id=aid, worker="b", start_rev=rev,
                             branch="wayfinder/1008/n1050")["reason"] == "stale_assignment")
    check("착수 전 제출 거절",
          IL.submit_node_result(tmp, 1050, assignment_id=aid, worker="a", end="2" * 40, hashes=["2" * 40],
                                subjects=["s"], summary="ok")["reason"] == "not_started")
    started = IL.start_node_work(tmp, 1050, assignment_id=aid, worker="a", start_rev=rev,
                                 branch="wayfinder/1008/n1050")
    again = IL.start_node_work(tmp, 1050, assignment_id=aid, worker="a", start_rev="3" * 40, branch="x")
    check("두 번째 착수는 처음 기록 유지", started["ok"] and again["already"]
          and again["record"]["start_rev"] == rev and again["record"]["branch"] == "wayfinder/1008/n1050")
    check("빈 요약 제출 거절",
          IL.submit_node_result(tmp, 1050, assignment_id=aid, worker="a", end="2" * 40, hashes=["2" * 40],
                                subjects=["s"], summary=" ")["reason"] == "invalid")
    for n in (1, 2):
        got = IL.submit_node_result(tmp, 1050, assignment_id=aid, worker="a", end=str(n + 1) * 40,
                                    hashes=[str(n + 1) * 40], subjects=["s"], summary=f"r{n}")
    stored = IL.node_assignments(tmp)[1050]
    check("다시 제출하면 마지막 제출이 기준 · 계열은 배정 값",
          got["ok"] and stored["submissions"] == 2 and stored["result"]["summary"] == "r2"
          and stored["result"]["authors"] == ["claude"] and stored["result"]["base"] == rev)
    IL.advance_node_assignment(tmp, 1050, assignment_id=aid, to=IL.NODE_REVIEW, by="master", why="종료")
    check("검수 대기로 넘어간 배정은 제출 거절",
          IL.submit_node_result(tmp, 1050, assignment_id=aid, worker="a", end="4" * 40, hashes=["4" * 40],
                                subjects=["s"], summary="late")["reason"] == "stale_assignment")



def t_wayfinder_cycle(tmp):
    """`#1068` — Root 사이클 상태와 배정의 자식 브랜치 기록."""
    check("기록 없으면 사이클 1 · open · 파일 생성 0",
          IL.wayfinder_cycle(tmp, 1008) == {"root_id": 1008, "cycle": 1, "state": "open"}
          and not list(Path(tmp).iterdir()))
    check("사이클 마감 기록", IL.set_wayfinder_cycle(tmp, 1008, cycle=1, state="closed", by="m", why="판정")["ok"]
          and IL.wayfinder_cycle(tmp, 1008)["state"] == "closed")
    check("다음 사이클 열기", IL.set_wayfinder_cycle(tmp, 1008, cycle=2, state="open", by="m", why="다음")["ok"]
          and IL.wayfinder_cycle(tmp, 1008) == {"root_id": 1008, "cycle": 2, "state": "open"})
    check("사이클은 줄지 않는다",
          IL.set_wayfinder_cycle(tmp, 1008, cycle=1, state="open", by="m", why="x")["reason"] == "invalid")
    check("다른 Root 는 따로", IL.wayfinder_cycle(tmp, 741)["cycle"] == 1)
    rec = IL.reserve_node(tmp, 1063, root_id=1008, worker="a", family="codex", cycle=2,
                          child_branch="wayfinder/1008/r2/n1063", child_base="c" * 40)["record"]
    check("예약에 사이클·자식 브랜치·기준이 실린다",
          rec["cycle"] == 2 and rec["child_branch"] == "wayfinder/1008/r2/n1063" and rec["child_base"] == "c" * 40)
    bad = IL.reserve_node(tmp, 1064, root_id=1008, worker="b", family="codex", cycle=2,
                          child_branch="wayfinder/1008/r2/n1064", child_base="zz")["record"]
    check("기준이 40자리 해시가 아니면 자식 기록을 싣지 않는다(착수에서 거절된다)", "child_branch" not in bad)
    check("사이클 기록이 있어도 장부를 다시 읽을 수 있다", IL.node_assignments(tmp)[1063]["cycle"] == 2)

def t_cycle_nodes_1071(tmp):
    """`#1071` — 검수 통과 노드의 작성 계열·커밋 범위를 사이클 기록에 남기고, 사이클 판정이 지우지 않는다."""
    b, e, h = "b" * 40, "e" * 40, "f" * 40
    check("#1071 기록 없으면 빈 목록 · 파일 생성 0", IL.cycle_nodes(tmp, 1008, 1) == [] and not list(Path(tmp).iterdir()))
    got = IL.note_cycle_node(tmp, 1008, cycle=1, issue_id=1063, family="codex", base=b, end=e, hashes=[h, e])
    check("#1071 기록", got["ok"] and not got["already"], str(got))
    again = IL.note_cycle_node(tmp, 1008, cycle=1, issue_id=1063, family="codex", base=b, end=e, hashes=[h, e])
    check("#1071 같은 값은 멱등", again["ok"] and again["already"], str(again))
    IL.note_cycle_node(tmp, 1008, cycle=1, issue_id=1064, family="claude", base=b, end=h, hashes=[h])
    IL.note_cycle_node(tmp, 1008, cycle=2, issue_id=1065, family="codex", base=e, end=h, hashes=[h])
    rows = IL.cycle_nodes(tmp, 1008, 1)
    check("#1071 조회 — 사이클 1 의 노드 둘(번호 순) · 값 그대로",
          [r["issue_id"] for r in rows] == [1063, 1064] and rows[0]["family"] == "codex"
          and rows[0]["hashes"] == [h, e] and rows[0]["base"] == b and rows[0]["end"] == e, str(rows))
    check("#1071 사이클별 구분", [r["issue_id"] for r in IL.cycle_nodes(tmp, 1008, 2)] == [1065])
    check("#1071 다른 Root 는 따로", IL.cycle_nodes(tmp, 741, 1) == [])
    IL.set_wayfinder_cycle(tmp, 1008, cycle=1, state="closed", by="m", why="마감")
    check("#1071 close 뒤에도 노드 기록 유지", [r["issue_id"] for r in IL.cycle_nodes(tmp, 1008, 1)] == [1063, 1064])
    IL.set_wayfinder_cycle(tmp, 1008, cycle=2, state="open", by="m", why="다음")
    check("#1071 next 뒤에도 유지(두 사이클 모두)", len(IL.cycle_nodes(tmp, 1008, 1)) == 2
          and len(IL.cycle_nodes(tmp, 1008, 2)) == 1 and IL.wayfinder_cycle(tmp, 1008)["cycle"] == 2)
    for kw, label in (({"family": "agy"}, "family 밖"), ({"base": "zz"}, "base 형식"),
                      ({"hashes": []}, "해시 없음"), ({"hashes": ["XYZ"]}, "해시 형식")):
        args = dict(cycle=1, issue_id=1066, family="codex", base=b, end=e, hashes=[e])
        args.update(kw)
        check(f"#1071 잘못된 값 거절 — {label}", IL.note_cycle_node(tmp, 1008, **args)["reason"] == "invalid")
    check("#1071 장부를 다시 읽을 수 있다(형식 검사 통과)", IL.wayfinder_cycle(tmp, 1008)["state"] == "open"
          and IL.node_assignments(tmp) == {})


def t_cycle_nodes_through_1092(tmp):
    check("#1092 장부가 없으면 빈 목록 · 파일 생성 0", IL.cycle_nodes_through(tmp, 1008, 10) == []
          and not list(tmp.iterdir()))
    IL.set_wayfinder_cycle(tmp, 1008, cycle=1, state="open", by="m", why="시작")
    check("#1092 노드가 없는 옛 사이클 장부는 빈 목록", IL.cycle_nodes_through(tmp, 1008, 10) == [])
    for root, cycle, issue in ((1008, 10, 1063), (1008, 1, 1064), (1008, 1, 1063), (1008, 11, 1065),
                               (741, 1, 1066)):
        IL.note_cycle_node(tmp, root, cycle=cycle, issue_id=issue, family="codex", base="b" * 40,
                           end="e" * 40, hashes=["e" * 40])
    records = IL.cycle_nodes_through(tmp, 1008, 10)
    check("#1092 희소 사이클·노드 번호순, 상한·Root 격리, 같은 노드 재통과",
          [(cycle, node["issue_id"]) for cycle, node in records] == [(1, 1063), (1, 1064), (10, 1063)], str(records))
    check("#1092 단일 사이클 조회는 지정한 사이클만", IL.cycle_nodes(tmp, 1008, 10) == [records[-1][1]],
          str(records))


def t_legacy_verify_no_block_1333(tmp):
    """`#1333` — 실측 점유를 없앴다: 옛 장부에 남은 verify·handover 칸이 다른 일감 시작을 막지 않는다."""
    acq(tmp, 1)
    IL.release(tmp, 1, op="finish")
    p = IL.state_path(tmp)
    data = json.loads(p.read_text(encoding="utf-8"))
    data["verify"] = {"1193": {"issue_id": 1193, "items": [{"id": "C4"}], "since": "x", "branch": "issue/1193"}}
    data["handover"] = {"1300": [{"issue_id": 1193, "id": "C4"}]}
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = acq(tmp, 1300)
    check("#1333 옛 실측 점유가 남아도 다른 일감 시작", r["ok"] and IL.current(tmp)["issue_id"] == 1300, str(r))
    check("#1333 실측 점유 API 없음", not any(hasattr(IL, x) for x in
          ("hold_verify", "clear_verify", "verifying", "note_handover", "take_handover", "peek_handover")))


def _piece(tmp, worker, **kw):
    return IL.reserve_piece(tmp, worker, project="P", owner={"pid": 1}, **kw)


def t_piece_reservations_1372(tmp):
    """`#1372` — 워커 하나에 실행 중 하나를 노드·조각 합쳐 판정하고, 근거 있는 해제만 받는다."""
    check("#1372 장부가 없으면 빈 조회 · 파일 생성 0", IL.busy_workers(tmp) == {} and IL.piece_reservations(tmp) == {}
          and not list(Path(tmp).iterdir()))
    logs = []
    got = _piece(tmp, "W-a", work_id="w1", logf=logs.append)
    rid = got["record"]["reservation_id"]
    check("#1372 조각 예약 · 로그 한 줄", got["ok"] and len(logs) == 1 and "reserve" in logs[0], str(logs))
    again = _piece(tmp, "w-A")
    check("#1372 같은 워커(대소문자 무관) 조각 중복 거절", again["reason"] == "worker_busy" and "w1" in again["label"], str(again))
    node = IL.reserve_node(tmp, 1037, root_id=1008, worker="W-A")
    check("#1372 조각이 쓰는 워커는 노드 예약 거절", node["reason"] == "worker_busy" and node["holder"] == rid, str(node))
    IL.reserve_node(tmp, 1038, root_id=1008, worker="w-b")
    check("#1372 노드가 쓰는 워커는 조각 예약 거절", _piece(tmp, "W-B")["holder"] == 1038)
    busy = IL.busy_workers(tmp)
    check("#1372 사용 중 워커는 노드·조각 합산", {k: v["kind"] for k, v in busy.items()} == {"w-a": "piece", "w-b": "node"},
          str(busy))
    IL.note_piece(tmp, "w-a", rid, task_id="t1", run={"run_id": "r1", "kind": "ssh"})
    IL.note_piece(tmp, "w-a", rid, note="종료 미확인")
    rec = IL.piece_reservations(tmp)["w-a"]
    check("#1372 조각·실행 번호·유지 사유 기록", rec["task_id"] == "t1" and rec["runs"][0]["run_id"] == "r1"
          and rec["note"] == "종료 미확인", str(rec))
    check("#1372 실행 번호 없는 실행 거절", IL.note_piece(tmp, "w-a", rid, run={})["reason"] == "invalid")
    check("#1372 다른 예약 번호의 기록·해제 거절",
          IL.note_piece(tmp, "w-a", "x", note="n")["reason"] == "stale_reservation"
          and IL.release_piece(tmp, "w-a", "x", by="m", why="y")["reason"] == "stale_reservation")
    check("#1372 근거 없는 해제 거절", IL.release_piece(tmp, "w-a", rid, by="m", why=" ")["reason"] == "invalid"
          and "w-a" in IL.busy_workers(tmp))
    check("#1372 신원 없는 예약 거절", IL.reserve_piece(tmp, "w-c", project="P", owner={})["reason"] == "invalid")
    check("#1372 단독 일감 잠금과 공존", acq(tmp, 2000)["ok"] and "w-a" in IL.piece_reservations(tmp))
    check("#1372 근거 있는 해제 뒤 노드 예약 가능", IL.release_piece(tmp, "W-A", rid, by="m", why="종료 확인")["ok"]
          and IL.reserve_node(tmp, 1040, root_id=1008, worker="w-a")["ok"])


def t_piece_corrupt_1372(tmp):
    """`#1372` — 형식이 깨진 조각 예약이 있으면 멈추고 장부를 바꾸지 않는다."""
    _piece(tmp, "w-a")
    p = IL.state_path(tmp)
    good = json.loads(p.read_text(encoding="utf-8"))
    rec = good["piece_reservations"]["w-a"]
    node = {"issue_id": 5, "root_id": 1, "worker": "W-A", "assignment_id": "a", "state": "running"}
    for label, extra in (("사전 아님", {"piece_reservations": []}),
                         ("키와 워커 불일치", {"piece_reservations": {"w-b": rec}}),
                         ("실행 번호 없음", {"piece_reservations": {"w-a": {**rec, "runs": [{}]}}}),
                         ("노드와 같은 워커", {"node_assignments": {"5": node}})):
        body = json.dumps({**good, **extra}, ensure_ascii=False)
        p.write_text(body, encoding="utf-8")
        raised = 0
        for call in (lambda: IL.busy_workers(tmp), lambda: _piece(tmp, "w-z")):
            try:
                call()
            except IL.IssueLockError:
                raised += 1
        check(f"#1372 깨진 조각 예약({label}) → 중단 · 바이트 동일",
              raised == 2 and p.read_text(encoding="utf-8") == body, str(raised))


def t_piece_race_1372(tmp):
    """`#1372` — 같은 워커를 노드와 조각이 동시에 잡으면 이기는 쪽은 하나다."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda i: _piece(tmp, "w") if i % 2 else
                            IL.reserve_node(tmp, 1100 + i, root_id=1008, worker="w"), range(8)))
    check("#1372 노드·조각 동시 예약 → 승자 하나", sum(r["ok"] for r in got) == 1
          and all(r["ok"] or r["reason"] == "worker_busy" for r in got), str(got))


def main() -> int:
    for fn in (t_acquire_free, t_same_issue_already, t_busy_names_holder, t_pause_cycle,
               t_pause_refusals, t_release, t_corrupt_not_overwritten,
               t_concurrent_processes, t_concurrent_threads, t_history_cap, t_note_author,
               t_node_assignments, t_node_assignment_races, t_node_write_guard,
               t_node_start_submit, t_wayfinder_cycle, t_cycle_nodes_1071, t_cycle_nodes_through_1092,
               t_legacy_verify_no_block_1333, t_piece_reservations_1372, t_piece_corrupt_1372,
               t_piece_race_1372):
        run(fn)
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_issue_lock: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
