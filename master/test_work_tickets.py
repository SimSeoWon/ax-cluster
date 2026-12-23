"""`#1381` 분산 작업 티켓 — 등록이 부모 하나, 파견 직전이 조각마다 하위 하나를 만들고 못 만들면 파견하지 않는다.

임시 큐와 임시 Git 원격, 메모리 Redmine 으로 돈다. 실행: .venv/bin/python master/test_work_tickets.py
"""
from __future__ import annotations

import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381")]

import rig as RIG                                   # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master.task_queue.persistence import TaskIndex  # noqa: E402
from master.work import register as R               # noqa: E402
from test_tickets import FakeRM                     # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Redmine(FakeRM):
    """본문 쓰기까지 되는 메모리 Redmine. `broken` 이면 쓰기가 실패한다."""

    broken = False

    def update_issue(self, iid, *, notes="", description=""):
        if self.broken:
            return "[주의] HTTP 500"
        if description:
            self.issues[iid]["description"] = TB._lf(description).replace("\n", "\r\n")
        return f"레드마인 #{iid} 갱신"


def item(name: str, **kw) -> dict:
    return {"id": "A1", "type": "수정", "kind": "함수", "files": [f"pkg/{name}.py"], "target": f"def {name}()",
            "todo": f"{name}() 는 1 을 돌려준다.", "code": f"def {name}():\n    ...", **kw}


def specs() -> list[dict]:
    return [RIG.spec("a", items=[item("a")]), RIG.spec("b", items=[item("b")], depends_on=["a"])]


@contextmanager
def running(**kw):
    with tempfile.TemporaryDirectory(prefix="ax-1381-") as td, RIG.Rig(Path(td), **kw).running() as rig:
        yield rig, Redmine()


def body(rm, iid: int) -> str:
    return rm.issues[iid]["description"]


def test_register():
    with running() as (rig, rm):
        got = rig.register(specs(), redmine=rm, fixed_version="M10")
        work = rig.work(got.work_id)
        check("부모 하나", got.ok and list(rm.issues) == [101], str(rm.issues))
        parent, section = TB.parse(body(rm, 101)), CB.read(body(rm, 101))
        check("부모 티켓", (parent.key, parent.request, parent.start_rev) == (got.work_id, "원 요청", rig.main), str(parent))
        check("계획에 조각과 항목", "2. b (먼저 끝낼 조각: a)" in parent.plan and "A1 수정 함수: `def a()`" in parent.plan,
              parent.plan)
        check("사이클 1 준비", section == CB.Section(got.base_branch, (CB.Cycle(1),)), str(section))
        check("큐가 부모를 안다", work["redmine_issue_id"] == 101 and work["tickets"] is True, str(work))
        check("큐는 따로 만들지 않는다", rig.posted == [], str(rig.posted))
        again = TaskIndex(rig.idx.root)
        again.rebuild()
        data = [again.task_data[t.task_id] for t in got.tasks]
        check("재기동 뒤에도 남는다", again.works[got.work_id]["tickets"] is True
              and [d["items"] for d in data] == [s["items"] for s in specs()], str(data))


def refuse(name: str, needle: str, change=None, *, rig_kw=None, setup=None, **kw) -> None:
    """거절하고 큐와 Redmine 에 아무것도 남기지 않는다."""
    with running(**(rig_kw or {})) as (rig, rm):
        if setup:
            setup(rig)
        given = specs()
        if change:
            change(given)
        try:
            rig.register(given, **{"redmine": rm, **kw})
        except R.RegisterError as e:
            said = str(e)
        else:
            said = "거절하지 않았다"
        check(name, needle in said and not rig.idx.works and not rm.issues, said)


def test_refusals():
    def each(**kw):
        return lambda given: given[1]["items"][0].update(kw)

    def no_project(rig):
        path = rig.tmp / RIG.PROJECT / "config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("ax-cluster", "''"), encoding="utf-8")

    refuse("섞인 조각", "항목이 없는 조각: b", lambda g: g[1].pop("items"))
    refuse("조각 밖 파일", "이 조각의 파일이 아니다 — pkg/a.py", each(files=["pkg/b.py", "pkg/a.py"]))
    refuse("모르는 칸", "모르는 칸: note", each(note="x"))
    refuse("빈 칸과 다른 형", "todo, files", each(todo=" ", files="pkg/b.py"))
    refuse("모르는 타입", "모르는 타입", each(type="이동"))
    refuse("겹친 번호", "항목 번호가 겹친다", lambda g: g[1]["items"].append(item("b")))
    refuse("구획과 겹치는 글", "구획 제목", lambda g: g[1].update(contracts="## 배경"))
    refuse("부모로 못 쓰는 요청", "부모 티켓으로 쓸 수 없다", original_request="## 요청")
    refuse("요청자가 마스터 아님", "요청자가 마스터인", rig_kw={"requester": ""})
    refuse("Redmine 프로젝트 없음", "redmine.project", setup=no_project)
    refuse("시험 큐에 실제 Redmine", "시험용 Redmine", redmine=None)


def test_parent_failure():
    for name, broken, issues in (("부모 생성 실패", False, 0), ("섹션 쓰기 실패", True, 1)):
        with running() as (rig, rm):
            rm.fail_at, rm.broken = (0, True) if broken else (1, False)
            try:
                rig.register(specs(), redmine=rm)
                said = "거절하지 않았다"
            except R.RegisterError as e:
                said = str(e)
            work = next(iter(rig.idx.works.values()))
            check(name, "부모 일감" in said and len(rm.issues) == issues, said)
            check(f"{name} — 등록 취소", work["merge_status"] == "cancelled" and not rig.idx.tasks, str(work))
            check(f"{name} — 생긴 번호를 알린다", not issues or "#101" in said, said)


def test_next_round_refused():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        rig.push_base(wid)
        rig.idx.works[wid]["merge_status"] = "ready_for_review"
        for name, spec, needle in (("다음 라운드", RIG.spec("c"), "다음 사이클은 아직"),
                                   ("개선요청의 항목", RIG.spec("c", items=[item("c")]), "등록에서만")):
            try:
                got = rig.route({"work_id": wid, "round": 2, "specs": [spec]}, improve=True)["error"]
            except RuntimeError as e:
                got = str(e)
            check(f"{name} 거절", needle in got and rig.work(wid)["round"] == 1, got)
        got = rig.route({"title": "t", "specs": [RIG.spec("a", items="x")]})
        check("통로 — 항목 형", "items 는 배열" in got["error"], str(got))


def dispatched(rig, rm, wid: str) -> dict:
    return rig.dispatch(wid, redmine=rm)


def test_dispatch():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm, fixed_version="M10").work_id
        got = dispatched(rig, rm, wid)
        check("골조 전에는 만들지 않는다", not got["dispatched"] and len(rm.issues) == 1
              and CB.read(body(rm, 101)).cycles[0].state == CB.READY, str(got))
        base = rig.push_base(wid)
        got = dispatched(rig, rm, wid)
        check("파견한다", got["dispatched"] and len(rig.ran) == 1, str(got))
        check("조각마다 하위 하나", [rm.issues[i]["parent"] for i in rm.issues] == [None, 101, 101], str(rm.issues))
        kids = [TB.parse(body(rm, i)) for i in (102, 103)]
        ids = [t["task_id"] for t in rig.tasks()]
        check("작업 위치", [(k.cycle, k.base_branch, k.base_rev, k.work_branch) for k in kids]
              == [(1, f"task/{wid}/base", base, f"task/{wid}/r1/{t}") for t in ids], str(kids))
        check("지킬 것 · 배경 · 항목", (kids[0].keep, kids[0].background, kids[0].items[0].todo)
              == ("a 의 이름을 바꾸지 않는다", "a 를 채운다", "a() 는 1 을 돌려준다."), str(kids[0]))
        want = CB.Cycle(1, CB.RUNNING, base, works=tuple(
            CB.Work(i, f"task/{wid}/r1/{t}") for i, t in zip((102, 103), ids)))
        check("사이클 1 진행 중", CB.read(body(rm, 101)).cycles == (want,), body(rm, 101))
        got = dispatched(rig, rm, wid)
        check("다시 파견해도 늘지 않는다", got["dispatched"] and len(rm.issues) == 3, str(got))

        rig.push_base(wid, start=base)
        got = dispatched(rig, rm, wid)
        check("골조가 바뀌면 멈춘다", not got["dispatched"] and "뒤에 바뀌었다" in got["reason"] and len(rig.ran) == 2,
              str(got))


def test_dispatch_resume():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        rig.push_base(wid)
        rm.fail_at = 3
        got = dispatched(rig, rm, wid)
        note = rig.work(wid).get("dispatch_note") or ""
        check("하나라도 못 만들면 파견 0", not got["dispatched"] and not rig.ran and len(rm.issues) == 2, str(got))
        check("사유가 큐에 남는다", note.startswith("안 걸림 — 티켓 — 하위 티켓을 만들지 못했다"), note)
        check("사이클은 준비 그대로", CB.read(body(rm, 101)).cycles[0].state == CB.READY)
        got = dispatched(rig, rm, wid)
        check("다시 부르면 빠진 것만", got["dispatched"] and len(rm.issues) == 3 and len(rig.ran) == 1, str(got))

    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        base = rig.push_base(wid)
        rm.fail_at = 3
        dispatched(rig, rm, wid)
        rig.push_base(wid, start=base)
        got = dispatched(rig, rm, wid)
        check("먼저 만든 티켓의 기준이 다르면 멈춘다", "작업 위치가 지금과 다르다" in got.get("reason", ""), str(got))


def test_dispatch_refusals():
    def stops(name: str, needle: str, change, **kw):
        with running() as (rig, rm):
            wid = rig.register(specs(), redmine=rm).work_id
            args = {"redmine": rm, **kw}
            change(rig, rm, wid)
            got = rig.dispatch(wid, **args)
            check(name, not got["dispatched"] and needle in got["reason"] and not rig.ran
                  and not any(i["parent"] for i in rm.issues.values()), str(got))

    def unrelated(rig, rm, wid):
        RIG.git(rig.repo, "checkout", "-q", "--orphan", "other")
        RIG.git(rig.repo, "push", "-q", "origin", f"{rig.commit('다른 뿌리')}:refs/heads/task/{wid}/base")

    def broken(rig, rm, wid):
        rig.push_base(wid)
        rm.issues[101]["description"] = body(rm, 101).replace("ax:cycles:end", "x")

    def unread(rig, rm, wid):
        rig.push_base(wid)
        rm.get_issue = lambda iid: {"error": "HTTP 500"}

    stops("골조가 시작 리비전 위에 없음", "시작 리비전", unrelated)
    stops("깨진 섹션", "티켓 —", broken)
    stops("부모를 못 읽음", "읽지 못했다", unread)
    stops("시험 큐에 실제 Redmine", "시험용 Redmine", lambda rig, rm, wid: rig.push_base(wid), redmine=None)


def test_cancelled_piece():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        rig.push_base(wid)
        list(rig.idx.tasks.values())[1]["status"] = "cancelled"
        got = dispatched(rig, rm, wid)
        check("취소한 조각은 티켓이 없다", got["dispatched"] and len(rm.issues) == 2, str(got))


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_tickets: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
