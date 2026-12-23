"""`#1381` · `#1387` 분산 작업 티켓 — 등록이 조각을 묶어 메인 작업 브랜치와 부모 하나를, 파견 직전이 태스크마다 하위
하나를 만든다. 워커에는 아직 파견하지 않는다(`#1386`).

임시 큐와 임시 Git 원격, 메모리 Redmine 으로 돈다. 실행: .venv/bin/python master/test_work_tickets.py
"""
from __future__ import annotations

import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381")]

import rig as RIG                                   # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master.task_queue.persistence import TaskIndex  # noqa: E402
from master.work import register as R               # noqa: E402
from master.work import work_tickets as WT          # noqa: E402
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
    """a 와 a 를 쓰는 b 는 한 태스크, c 는 따로다."""
    return [RIG.spec("a", items=[item("a")]), RIG.spec("b", items=[item("b")], depends_on=["a"]),
            RIG.spec("c", items=[item("c")])]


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
        check("계획에 묶음과 항목", parent.plan == "1. a → b\n   - A1 수정 함수: `def a()`\n   - A2 수정 함수: `def b()`\n"
              "2. c\n   - A1 수정 함수: `def c()`", parent.plan)
        check("골조 없이 메인 작업 브랜치", rig.heads() == {"main": rig.main, got.base_branch: rig.main}, str(rig.heads()))
        check("묶음마다 태스크 하나", [(t["target_files"], t["depends_on"]) for t in rig.tasks()]
              == [(["pkg/a.py", "pkg/b.py"], []), (["pkg/c.py"], [])], str(rig.tasks()))
        check("알릴 것이 없다", got.notices == [], str(got.notices))
        check("사이클 1 준비", section == CB.Section(got.base_branch, (CB.Cycle(1),)), str(section))
        check("큐가 부모를 안다", work["redmine_issue_id"] == 101 and work["tickets"] is True, str(work))
        check("큐는 따로 만들지 않는다", rig.posted == [], str(rig.posted))
        again = TaskIndex(rig.idx.root)
        again.rebuild()
        data = [again.task_data[t.task_id] for t in got.tasks]
        check("재기동 뒤에도 남는다", again.works[got.work_id]["tickets"] is True
              and [[i["id"] for i in d["items"]] for d in data] == [["A1", "A2"], ["A1"]], str(data))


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
        check(name, needle in said and not rig.idx.works and not rm.issues and list(rig.heads()) == ["main"], said)


def test_refusals():
    def each(**kw):
        return lambda given: given[1]["items"][0].update(kw)

    def no_project(rig):
        path = rig.tmp / RIG.PROJECT / "config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("ax-cluster", "''"), encoding="utf-8")

    def no_graph(rig):
        rig.paths().dependency_graph_db.unlink()

    def broken_graph(rig):
        rig.paths().dependency_graph_db.write_bytes(b"x" * 4096)

    refuse("빠뜨린 관계", "c 의 pkg/c.py 가 a 의 pkg/a.py 를 쓴다", setup=lambda rig: rig.graph({"c": "a"}))
    refuse("그래프 없음", "의존 그래프가 없어", setup=no_graph)
    refuse("그래프를 못 읽음", "의존 그래프를 읽지 못해", setup=broken_graph)
    refuse("서로 먼저", "서로를 먼저 끝낼 조각으로 적었다", lambda g: g[0].update(depends_on=["b"]))
    refuse("모르는 조각", "이 등록에 없다 — z", lambda g: g[2].update(depends_on=["z"]))
    refuse("브랜치 지정", "target_branch 를 비운다", target_branch="task/x/base")
    refuse("항목 없는 등록의 separate", "separate 는 작업 항목이 있는", lambda g: [s.pop("items") for s in g]
           and g[2].update(separate=["a"]))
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


def test_links_and_notices():
    with running() as (rig, rm):
        rig.graph({"c": "a"})
        given = specs()
        given[2]["separate"] = ["a"]
        check("따로 해도 된다고 적으면 진행", len(rig.register(given, redmine=rm).tasks) == 2)
    with running() as (rig, rm):
        rig.graph({"c": "a"})
        given = specs()
        given[2]["depends_on"] = ["a"]
        check("관계를 적으면 한 태스크", len(rig.register(given, redmine=rm).tasks) == 1)
    with running() as (rig, rm):
        new = [f"pkg/n{i}.py" for i in range(4)]
        given = specs()
        given[0]["target_files"] = ["pkg/a.py", *new]
        got = rig.register(given, redmine=rm)
        check("새 파일과 큰 묶음을 알린다", len(got.notices) == 2 and got.notices[0].endswith(", ".join(new))
              and "a 외 1개: 파일이 6개다" in got.notices[1], str(got.notices))
    with running() as (rig, rm):
        rig.set_head("main", rig.commit("색인 뒤의 커밋"))
        got = rig.register(specs(), redmine=rm)
        check("그래프가 뒤처졌으면 알린다", rig.main[:8] in got.notices[0], str(got.notices))


def test_route():
    with running() as (rig, rm):
        try:
            said = str(rig.route({"title": "t", "specs": specs()}))
        except AssertionError as e:
            said = str(e)
        check("시험의 통로는 실제 Redmine 에 쓰지 않는다", "실제 Redmine 으로 티켓을 내려 했다" in said, said)
        with patch.object(R, "register_work", lambda *a, **kw: R.Registered("w", [], notices=["알림"])):
            check("통로가 알릴 것을 전한다", rig.route({"title": "t", "specs": specs()})["summary"].endswith(" · [주의] 알림"))


def failed_register(rig, rm, **kw) -> str:
    try:
        rig.register(specs(), redmine=rm, **kw)
    except R.RegisterError as e:
        return str(e)
    return "거절하지 않았다"


def test_stops_halfway():
    def stopped(name: str, change, *needles):
        with running() as (rig, rm):
            change(rig)
            said = failed_register(rig, rm)
            work = next(iter(rig.idx.works.values()))
            check(name, work["merge_status"] == "cancelled" and "부모 일감 #101" in said
                  and all(n in said for n in needles) and list(rig.heads()) == ["main"], said)

    def no_tasks(rig):
        post = rig.post
        rig.post = lambda url, payload: {} if url.endswith("/tasks") else post(url, payload)

    def bad_push(rig):
        hook = rig.bare / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)

    stopped("태스크를 못 등록하면 취소", no_tasks, "태스크를 등록하지 못했다", "a 외 1개")
    stopped("쓰기 가드가 없으면 취소", lambda rig: (rig.repo / ".git/hooks/pre-push").unlink(), "쓰기 가드")
    stopped("push 가 실패하면 브랜치 이름을 알린다", bad_push, "/base 을 만들지 못했다(원격에 남았을 수 있다)")


def test_branch_comes_last():
    with running() as (rig, rm):
        seen = []

        def watch(paths, branch, rev):
            seen.append((len(rig.idx.tasks), len(rm.issues), next(iter(rig.idx.works.values()))["redmine_issue_id"]))

        with patch.object(WT, "open_branch", watch):
            rig.register(specs(), redmine=rm)
        check("파견 신호가 되는 브랜치는 태스크와 부모 일감 뒤에 만든다", seen == [(2, 1, 101)], str(seen))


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
            check(f"{name} — 브랜치를 만들지 않는다", list(rig.heads()) == ["main"], str(rig.heads()))


def test_next_round_refused():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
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


def held(got: dict) -> bool:
    """하위 티켓까지 만들고 멈췄나."""
    return not got["dispatched"] and got["reason"].startswith("티켓 — 부모 #101") and "#1386" in got["reason"]


def test_dispatch():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm, fixed_version="M10").work_id
        got = dispatched(rig, rm, wid)
        check("골조 없이 태스크마다 하위 하나", [rm.issues[i]["parent"] for i in rm.issues] == [None, 101, 101],
              str(rm.issues))
        check("워커에는 보내지 않는다", held(got) and not rig.ran, str(got))
        note = rig.work(wid).get("dispatch_note") or ""
        check("사유가 큐에 남는다", note.startswith("안 걸림 — 티켓 — 부모 #101 · 사이클 1 준비 · 하위 2건"), note)
        kids = [TB.parse(body(rm, i)) for i in (102, 103)]
        ids = [t["task_id"] for t in rig.tasks()]
        check("작업 위치", [(k.cycle, k.base_branch, k.base_rev, k.work_branch) for k in kids]
              == [(1, f"task/{wid}/base", rig.main, f"task/{wid}/r1/{t}") for t in ids], str(kids))
        check("묶은 티켓의 순서와 지킬 것", kids[0].keep == "다음 순서로 처리한다. 뒤의 것은 앞의 결과를 쓴다.\n\n"
              "1. a (A1)\n2. b (A2)\n\n**a**\n\na 의 이름을 바꾸지 않는다\n\n**b**\n\nb 의 이름을 바꾸지 않는다", kids[0].keep)
        check("묶은 티켓의 항목", [(i.id, i.files) for i in kids[0].items]
              == [("A1", ("pkg/a.py",)), ("A2", ("pkg/b.py",))], str(kids[0]))
        check("혼자인 티켓", (kids[1].keep, kids[1].background, [i.id for i in kids[1].items])
              == ("c 의 이름을 바꾸지 않는다", "c 를 채운다", ["A1"]), str(kids[1]))
        want = CB.Cycle(1, CB.READY, rig.main, works=tuple(
            CB.Work(i, f"task/{wid}/r1/{t}") for i, t in zip((102, 103), ids)))
        check("사이클 1 에 하위 일감", CB.read(body(rm, 101)).cycles == (want,), body(rm, 101))
        got = dispatched(rig, rm, wid)
        check("다시 돌려도 늘지 않는다", held(got) and "이어 감" in got["reason"] and len(rm.issues) == 3, str(got))

        rig.push_base(wid)
        got = dispatched(rig, rm, wid)
        check("브랜치가 바뀌면 알린다", "뒤에 바뀌었다" in got["reason"] and not rig.ran, str(got))


def test_dispatch_resume():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        rm.fail_at = 3
        got = dispatched(rig, rm, wid)
        note = rig.work(wid).get("dispatch_note") or ""
        check("하나라도 못 만들면 멈춘다", not got["dispatched"] and not rig.ran and len(rm.issues) == 2, str(got))
        check("못 만든 사유가 큐에 남는다", note.startswith("안 걸림 — 티켓 — 하위 티켓을 만들지 못했다"), note)
        check("사이클에는 아직 적지 않는다", CB.read(body(rm, 101)).cycles == (CB.Cycle(1),))
        got = dispatched(rig, rm, wid)
        check("다시 부르면 빠진 것만", held(got) and len(rm.issues) == 3, str(got))

    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        rm.fail_at = 3
        dispatched(rig, rm, wid)
        rig.push_base(wid)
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
        rig.set_head(f"task/{wid}/base", rig.commit("다른 뿌리"))

    def broken(rig, rm, wid):
        rm.issues[101]["description"] = body(rm, 101).replace("ax:cycles:end", "x")

    def unread(rig, rm, wid):
        rm.get_issue = lambda iid: {"error": "HTTP 500"}

    stops("브랜치가 시작 리비전 위에 없음", "시작 리비전", unrelated)
    stops("깨진 섹션", "티켓 —", broken)
    stops("부모를 못 읽음", "읽지 못했다", unread)
    stops("시험 큐에 실제 Redmine", "시험용 Redmine", lambda rig, rm, wid: None, redmine=None)


def test_cancelled_piece():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        list(rig.idx.tasks.values())[1]["status"] = "cancelled"
        got = dispatched(rig, rm, wid)
        check("취소한 태스크는 티켓이 없다", held(got) and len(rm.issues) == 2, str(got))


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_tickets: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
