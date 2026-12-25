"""`#1381` · `#1387` 분산 작업 티켓 — 등록이 조각을 묶어 분산작업 브랜치와 부모 하나를, 파견 직전이 태스크마다 하위
하나를 만든다. 워커가 티켓으로 일하는 부분은 `test_work_ticket_run.py` 가 본다.

임시 큐와 임시 Git 원격, 메모리 Redmine 으로 돈다. 실행: .venv/bin/python master/test_work_tickets.py
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from contextlib import contextmanager, redirect_stderr
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381")]

import rig as RIG                                   # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import interview_ledger as IL           # noqa: E402
from master import redmine                          # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import user_said as US                  # noqa: E402
from master.task_queue.persistence import TaskIndex  # noqa: E402
from master.work import branch_clean as BC          # noqa: E402
from master.work import cycle_revert as CR          # noqa: E402
from master.work import followup as FU              # noqa: E402
from master.work import prefill_close as PC         # noqa: E402
from master.work import register as R               # noqa: E402
from master.work import work_tickets as WT          # noqa: E402
from test_tickets import FakeRM                     # noqa: E402

PASS = FAIL = 0
WINDOW = "시험 창"
os.environ["CLAUDE_CODE_SESSION_ID"] = WINDOW          # 명령이 도는 창


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def typed(rig, text: str, window: str = WINDOW) -> str:
    """사용자가 창에 친 말을 입력 기록에 남긴다 → 입력 번호. 빈 말은 번호가 없다."""
    return IL.record_prompt(rig.tmp / RIG.PROJECT, text, session=window).get("id", "")


def answered(rig, key: str, kw: dict) -> dict:
    """`key` 를 보인 뒤 `opinion` 을 치게 하고, 명령이 받는 입력 번호로 바꾼다."""
    US.shown(rig.tmp / RIG.PROJECT, key, session=WINDOW)
    return {**{k: v for k, v in kw.items() if k != "opinion"}, "said": typed(rig, kw["opinion"])}


class Redmine(FakeRM):
    """본문 쓰기까지 되는 메모리 Redmine. `broken` 이면 쓰기가 실패한다."""

    broken = False

    def __init__(self):
        super().__init__()
        self.said = []

    def update_issue(self, iid, *, notes="", description="", status_name="", **_kw):
        if notes:
            self.said.append((iid, notes))
        if self.broken:
            return "[주의] HTTP 500"
        if status_name:
            self.issues[iid].update(status=status_name, closed=status_name == "완료")
        return super().update_issue(iid, notes=notes, description=description)

    def get_issue(self, iid):
        return {**super().get_issue(iid), "journals": [{"notes": n} for i, n in self.said if i == iid]}


def item(name: str, **kw) -> dict:
    return {"id": "A1", "type": "수정", "kind": "함수", "files": [f"pkg/{name}.py"], "target": f"def {name}()",
            "todo": f"{name}() 는 1 을 돌려준다.", "code": f"def {name}():\n    ...", **kw}


def specs() -> list[dict]:
    """a 와 a 를 쓰는 b 는 한 태스크, c 는 따로다."""
    return [RIG.spec("a", items=[item("a")]), RIG.spec("b", items=[item("b")], depends_on=["a"]),
            RIG.spec("c", items=[item("c")])]


@contextmanager
def running(**kw):
    rm = Redmine()
    # 큐 서버도 이 모듈로 Redmine 에 쓴다. 바꿔 두지 않으면 시험 노트가 실제 일감에 남는다 (`#1396` 에서 겪었다)
    with tempfile.TemporaryDirectory(prefix="ax-1381-") as td, RIG.Rig(Path(td), **kw).running() as rig, \
            patch.object(redmine, "get_issue", lambda iid, **_kw: rm.get_issue(iid)), \
            patch.object(redmine, "update_issue", lambda iid, **kw: rm.update_issue(iid, **kw)), \
            patch.object(redmine, "create_issue", side_effect=AssertionError("실제 Redmine 에 일감을 만들려 했다")):
        yield rig, rm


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
        check("골조 없이 분산작업 브랜치", rig.heads() == {"main": rig.main, got.base_branch: rig.main}, str(rig.heads()))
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
    refuse("작업 항목 없는 등록", "작업 항목(items)을 적어", lambda g: [s.pop("items") for s in g])
    refuse("항목 없는 등록의 separate", "작업 항목(items)을 적어", lambda g: [s.pop("items") for s in g]
           and g[2].update(separate=["a"]))
    refuse("섞인 조각", "항목이 없는 조각: b", lambda g: g[1].pop("items"))
    refuse("조각 밖 파일", "이 조각의 파일이 아니다 — pkg/a.py", each(files=["pkg/b.py", "pkg/a.py"]))
    refuse("모르는 칸", "모르는 칸: note", each(note="x"))
    refuse("빈 칸과 다른 형", "todo, files", each(todo=" ", files="pkg/b.py"))
    refuse("모르는 타입", "모르는 타입", each(type="이동"))
    refuse("겹친 번호", "항목 번호가 겹친다", lambda g: g[1]["items"].append(item("b")))
    refuse("구획과 겹치는 글", "구획 제목", lambda g: g[1].update(contracts="## 배경"))
    refuse("부모로 못 쓰는 요청", "부모 티켓으로 쓸 수 없다", original_request="## 요청")
    refuse("없는 대상", "A2: 수정할 zz 이 시작 지점의 pkg/b.py 에 없다", each(target="def zz()", code=""))
    refuse("이미 있는 새 이름", "새로 만들 b 이 시작 지점에 이미 있다", each(type="신규"))
    refuse("읽을 수 없는 선언", "적힌 선언을 파이썬으로 읽지 못한다", each(code="def b(("))
    refuse("요청자 없음", "요청자가 정해지지 않았다", rig_kw={"requester": ""})
    refuse("모르는 요청자", "요청자가 정해지지 않았다", rig_kw={"requester": "someone"})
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
            given = {"title": "t", "specs": specs()}
            draft = rig.route({**given, "prompt_id": typed(rig, "나눠 줘")})["draft"]
            said = str(rig.route({**given, "draft": draft, "prompt_id": typed(rig, "이대로 하자")}))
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
        for name, spec, needle in (("항목 없는 개선요청", RIG.spec("c"), "작업 항목(items)을 적어"),
                                   ("앞 사이클이 끝나지 않음", RIG.spec("c", items=[item("c")]), "「준비」다")):
            try:
                got = rig.route({"work_id": wid, "round": 2, "specs": [spec]}, improve=True)["error"]
            except RuntimeError as e:
                got = str(e)
            check(f"{name} 거절", needle in got and rig.work(wid)["round"] == 1, got)
        got = rig.route({"title": "t", "specs": [RIG.spec("a", items="x")]})
        check("통로 — 항목 형", "items 는 배열" in got["error"], str(got))


def dispatched(rig, rm, wid: str) -> dict:
    return rig.dispatch(wid, redmine=rm)


def linked(rig, *issues: int) -> bool:
    """태스크마다 티켓 번호가 이어졌나."""
    return [t.get("ticket_id") for t in rig.tasks()] == list(issues)


def test_dispatch():
    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm, fixed_version="M10").work_id
        got = dispatched(rig, rm, wid)
        check("골조 없이 태스크마다 하위 하나", [rm.issues[i]["parent"] for i in rm.issues] == [None, 101, 101],
              str(rm.issues))
        check("티켓을 잇고 파견한다", got["dispatched"] and len(rig.ran) == 1 and linked(rig, 102, 103),
              f"{got} {rig.tasks()}")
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
        want = CB.Cycle(1, CB.RUNNING, rig.main, works=tuple(
            CB.Work(i, f"task/{wid}/r1/{t}") for i, t in zip((102, 103), ids)))
        check("사이클 1 에 하위 일감", CB.read(body(rm, 101)).cycles == (want,), body(rm, 101))
        got = dispatched(rig, rm, wid)
        check("다시 돌려도 늘지 않는다", got["dispatched"] and len(rm.issues) == 3 and linked(rig, 102, 103), str(got))

        rig.push_base(wid)
        got = dispatched(rig, rm, wid)
        check("브랜치가 바뀌면 알린다", "뒤에 바뀌었다" in got["reason"] and len(rig.ran) == 2, str(got))


ROOT = "## 문제\n\n클래스 셋이 서로 부른다.\n\n<!-- ax:spec:begin v=1 -->\n스펙\n<!-- ax:spec:end -->"


def zero() -> list[dict]:
    """n 과 n 을 쓰는 m 은 한 티켓, k 는 따로다. 셋 다 새 클래스다."""
    def one(name, **kw):
        it = item(name, type="신규", kind="클래스", target=f"class {name.upper()}")
        return RIG.spec(name, classes=[name.upper()], items=[it], **kw)
    return [one("n"), one("m", depends_on=["n"]), one("k")]


def rooted(rm, **kw) -> dict:
    return {"redmine": rm, "prefill": True, "parent_issue": rm.root(ROOT, fixed_version="M10", **kw)}


def test_prefill_draft():
    with running() as (rig, rm):
        args = rooted(rm)
        before = dict(rm.issues[101])
        got = rig.register(zero(), **args)
        d = got.draft
        check("초안은 아무것도 쓰지 않는다", not rig.idx.works and not rig.calls and rm.issues == {101: before}
              and list(rig.heads()) == ["main"], str(rig.calls))
        check("묶은 티켓 둘", [t["names"] for t in d.tickets] == [["n", "m"], ["k"]] and d.parent == 101, str(d))
        check("티켓에 규칙과 항목이 있다", all("이 티켓은 0단계다" in t["body"] for t in d.tickets)
              and "class M" in d.tickets[0]["body"] and "ax:ticket" not in d.tickets[0]["body"], d.tickets[0]["body"])
        reply = got.draft_reply()
        check("응답은 등록 전이라고 말한다", (reply["registered"], reply["draft"]) == (False, d.id), str(reply))
        check("같은 내용이면 같은 초안", rig.register(zero(), **args).draft.id == d.id)
        changed = zero()
        changed[2]["contracts"] += " 하나 더"
        try:
            rig.register(changed, draft=d.id, **args)
            said = "거절하지 않았다"
        except R.RegisterError as e:
            said = str(e)
        check("확정한 뒤 내용이 바뀌면 거절", "확정한 초안과 내용이 다르다" in said and not rig.idx.works, said)


def test_first_draft():
    """0단계 없이 처음 등록해도 초안부터 보이고, 확정한 것과 같을 때만 만든다 (`#1443`)."""
    from master.projects.mcp_tools import registry as M
    for name, given, tickets in (("여럿", specs(), [["a", "b"], ["c"]]), ("하나", specs()[2:], [["c"]])):
        with running() as (rig, rm):
            shown = rig.register(given, redmine=rm, confirm=False)
            d = shown.draft
            check(f"초안은 아무것도 쓰지 않는다 — {name}", not rig.idx.works and not rig.calls and not rm.issues
                  and list(rig.heads()) == ["main"], str(rig.calls))
            check(f"초안의 티켓 — {name}", [t["names"] for t in d.tickets] == tickets and not shown.work_id, str(d))
            check(f"새 Root 를 만든다고 알린다 — {name}", "Root 티켓도 새로 만든다" in shown.draft_reply()["note"])
            for what, change in (("할 일", lambda g: g[-1]["items"][0].update(todo="다르게 고친다.")),
                                 ("티켓 수", lambda g: g.append(RIG.spec("z", items=[item("z", type="신규")])))):
                other = json.loads(json.dumps(given))
                change(other)
                said = said_by(lambda: rig.register(other, redmine=rm, draft=d.id))
                check(f"확정한 뒤 {what} 가 바뀌면 거절 — {name}", "초안을 다시 보이고" in said and not rig.idx.works
                      and not rm.issues, said)
            got = rig.register(given, redmine=rm, draft=d.id)
            check(f"확정하면 만든다 — {name}", got.ok and not got.draft and len(got.tasks) == len(tickets)
                  and list(rm.issues) == [101] and got.base_branch in rig.heads(), str(got))
    with running() as (rig, rm):
        args, was = {**rooted(rm), "prefill": False}, dict(rm.issues[101])
        shown = rig.register(specs(), **args, confirm=False)
        check("쓸 일감이 있으면 새로 만든다고 하지 않는다", shown.draft.parent == 101
              and "Root" not in shown.draft_reply()["note"] and rm.issues == {101: was})
        said = said_by(lambda: rig.register([RIG.spec("a")], draft="x"))
        check("작업 항목이 없으면 초안을 받지 않는다", "items" in said and not rig.idx.works, said)
        reply = rig.route({"title": "시험 작업", "original_request": "원 요청", "specs": specs(), "prompt_id": typed(rig, "나눠 줘")})
        real = R.register_work

        def wired(title, given, **kw):
            return real(title, given, **{**kw, "poster": rig.post, "patch": rig.patch_, "queue_url": RIG.QUEUE, "redmine": rm})

        def call(given, **kw) -> dict:
            kw = {"original_request": "원 요청", "prompt_id": typed(rig, "이대로 하자"), **kw}
            return json.loads(M.register_work_tool("시험 작업", "Sim/demo", json.dumps(given), **kw))

        with patch.object(M, "register_work", wired), patch.object(M, "resolve", lambda _p: rig.paths()):
            tool = call(specs())
            check("도구와 통로가 같은 초안을 답한다", tool == reply and not tool["registered"] and not rig.idx.works, f"{tool} {reply}")
            done = call(specs(), draft=tool["draft"])
            check("도구 — 확정", done["ok"] and len(done["tasks"]) == 2 and done["work_id"] in done["wait"], str(done))
            before = len(rig.idx.works)
            said = call([RIG.spec("c")])
            check("도구 — 작업 항목 없는 등록은 거절한다", not said["ok"] and "작업 항목(items)을 적어" in str(said)
                  and len(rig.idx.works) == before, str(said))


def test_first_draft_main_moved():
    """초안을 보인 뒤 메인 브랜치가 바뀌면 고칠 대상을 다시 본다."""
    for name, files, needle in (("다른 파일", {"pkg/other.py": "x = 1\n"}, ""), ("대상이 사라짐", {"pkg/c.py": "y = 1\n"}, "맞지 않는다")):
        with running() as (rig, rm):
            given = specs()[2:]
            d = rig.register(given, redmine=rm, confirm=False).draft
            for path, text in files.items():
                (rig.repo / path).write_text(text, encoding="utf-8")
            rig.set_head("main", rig.commit("메인 브랜치가 앞서 나간다"))
            said = said_by(lambda: rig.register(given, redmine=rm, draft=d.id))
            check(f"메인 브랜치가 바뀜 — {name}", (needle in said and not rig.idx.works and not rm.issues) if needle
                  else len(rm.issues) == 1, said)


def test_prefill_register():
    with running() as (rig, rm):
        args = rooted(rm)
        got = rig.register(zero(), draft=rig.register(zero(), **args).draft.id, **args)
        text = TB._lf(body(rm, 101))
        check("새 부모를 만들지 않는다", got.ok and list(rm.issues) == [101] and rm.issues[101]["subject"] == "Root")
        check("Root 의 글은 그대로", text.startswith(ROOT + "\n\n"), text)
        check("사이클에 0단계", CB.read(text).cycles == (CB.Cycle(1, phase=TB.PREFILL),), text)
        check("Root 의 마일스톤을 따른다", rig.work(got.work_id)["fixed_version"] == "M10", str(rig.work(got.work_id)))
        done = dispatched(rig, rm, got.work_id)
        kids = {i: TB.parse(body(rm, i)) for i in rm.issues if i != 101}
        check("하위 티켓은 Root 바로 아래", done["dispatched"] and {rm.issues[i]["parent"] for i in kids} == {101}
              and len(kids) == 2, str(done))
        check("하위 티켓에 0단계와 규칙", all(k.phase == TB.PREFILL and k.keep.startswith("이 티켓은 0단계다") for k in kids.values()),
              str(kids))
        check("제목에 0단계", all(rm.issues[i]["subject"].startswith("[분산 작업 0단계] ") for i in kids))
        cycle = CB.read(body(rm, 101)).cycles[0]
        check("파견 뒤에도 0단계", (cycle.phase, cycle.state) == (TB.PREFILL, CB.RUNNING), str(cycle))
        try:
            rig.register(zero(), title="다른 작업", **{**args})
            said = "거절하지 않았다"
        except R.RegisterError as e:
            said = str(e)
        check("진행 중인 Root 는 거절", "이미 분산 작업이 있다 — 사이클 1 「진행 중」" in said, said)


def test_root_without_prefill():
    with running() as (rig, rm):
        args = {**rooted(rm), "prefill": False}
        got = rig.register(zero(), **args)
        check("0단계가 아니어도 Root 를 부모로 쓴다", got.ok and list(rm.issues) == [101]
              and CB.read(body(rm, 101)).cycles == (CB.Cycle(1),))


BODY = 'class {0}:\n    """{0} 다."""\n\n    def f(self) -> int:\n        """하나."""\n        raise NotImplementedError\n'


def finished(rig, rm, *, fill=BODY):
    """0단계를 등록하고 조각을 모두 커밋한 상태까지 간다 → work_id."""
    args = rooted(rm)
    wid = rig.register(zero(), draft=rig.register(zero(), **args).draft.id, **args).work_id

    def agent(home, _cmd):
        task = next(t for t in rig.tasks() if t["status"] == "claimed")
        for f in task["target_files"]:
            (home / f).write_text(fill.format(Path(f).stem.upper()), encoding="utf-8")
        return "RESULT: DONE"

    with patch("master.auth.load_token", return_value=RIG.TOKEN):
        rig.execute(wid, agent, redmine=rm)
    return wid


def test_prefill_close():
    def build(_tree):
        return {"passed": True, "summary": "통과"}

    with running() as (rig, rm):
        wid = finished(rig, rm)
        repo, base = rig.paths().repo, f"task/{wid}/base"

        def close(**kw):
            args = {"seen": r.seen, "opinion": "이름이 맞다", "build_fn": build, "api": rig.api, "rm": rm, **kw}
            return PC.merge(repo, wid, **answered(rig, r.key, args))

        r = PC.load(repo, wid, api=rig.api, rm=rm)
        before = body(rm, 101), rig.heads()
        text = r.text()
        check("선언을 보인다", "하위 2개" in text and "새로 만든 선언 6개" in text and "`class M` — M 다." in text
              and "`def f(self) -> int` — 하나." in text and r.seen in text, text)
        for name, kw, needle in (("본 것과 다름", {"seen": "x"}, "본 것과 조각이 다르다"),
                                 ("사용자의 말 없음", {"opinion": " "}, "입력 번호가 없다"),
                                 ("검사 실패", {"build_fn": lambda t: {"passed": False, "summary": "깨짐"}}, "머지하지 못했다")):
            got = close(**kw)
            check(f"머지하지 않는다 — {name}", not got["ok"] and needle in got["why"] and not got["merged"]
                  and (body(rm, 101), rig.heads()) == before, str(got))
        rm.broken = True
        got = close()
        tip = rig.heads()[base]
        check("기록이 실패해도 머지는 남는다", not got["ok"] and got["merged"] and got["end_rev"] == tip != rig.main
              and "다시 부르면" in got["why"] and CB.read(body(rm, 101)).cycles[0].state == CB.RUNNING, str(got))
        rm.broken = False
        with patch.object(PC.review, "advance_work", side_effect=AssertionError("다시 머지했다")):
            got = close()
            cycle = CB.read(body(rm, 101)).cycles[0]
            check("그때 「결과」 칸도 함께 적는다", [w.result for w in cycle.works]
                  == [f"머지 — 커밋 `{p.head[:12]}`" for p in r.pieces], str(cycle.works))
            check("다시 부르면 기록만", got["ok"] and rig.heads()[base] == tip and (cycle.state, cycle.end_rev, cycle.opinion)
                  == (CB.DONE, tip, "이름이 맞다"), f"{got} {cycle}")
            check("하위 티켓이 닫힌다", all(rm.issues[w.issue]["closed"] for w in cycle.works) and len(cycle.works) == 2)
            check("Root 는 닫지 않고 글도 그대로", not rm.issues[101]["closed"]
                  and TB._lf(body(rm, 101)).startswith(ROOT + "\n\n"))
            was = body(rm, 101)
            check("한 번 더 불러도 그대로", close()["ok"] and body(rm, 101) == was)
        check("머지한 브랜치에 선언이 다 있다", all("raise NotImplementedError" in RIG.git(rig.bare, "show", f"{tip}:pkg/{n}.py")
                                          for n in "nmk"))
        check("노트에 사용자의 말", any("0단계 승인 — 이름이 맞다" in n for i, n in rm.said if i == 101), str(rm.said))


def test_prefill_close_refusals():
    def why(rig, rm, wid) -> str:
        try:
            PC.load(rig.paths().repo, wid, api=rig.api, rm=rm)
            return "거절하지 않았다"
        except PC.CloseError as e:
            return str(e)

    with running() as (rig, rm):
        args = rooted(rm)
        wid = rig.register(zero(), draft=rig.register(zero(), **args).draft.id, **args).work_id
        check("파견 전", "「준비」다" in why(rig, rm, wid))
        dispatched(rig, rm, wid)
        check("끝나지 않은 조각", "끝나지 않은 조각" in why(rig, rm, wid), why(rig, rm, wid))
    with running() as (rig, rm):
        wid = finished(rig, rm)
        rig.push_base(wid)
        check("작업 브랜치가 바뀌었다", "뒤에 바뀌었다" in why(rig, rm, wid), why(rig, rm, wid))


def test_prefill_refusals():
    def stops(name: str, needle: str, change=None, **kw):
        with running() as (rig, rm):
            args, given = {**rooted(rm), **kw}, zero()
            was = body(rm, 101)
            if change:
                change(given, rm)
            now = body(rm, 101)
            try:
                rig.register(given, **args)
                said = "거절하지 않았다"
            except R.RegisterError as e:
                said = str(e)
            check(f"0단계 거절 — {name}", needle in said and not rig.idx.works and len(rm.issues) == 1
                  and body(rm, 101) in (was, now), said)

    def each(**kw):
        return lambda given, rm: given[2]["items"][0].update(kw)

    stops("클래스가 둘 이상인데 정하지 않음", "작업할 클래스가 둘 이상이다(N, M, K)", prefill=None)
    stops("항목의 클래스도 센다", "둘 이상이다(N, M, K)", lambda g, rm: [s.pop("classes") for s in g], prefill=None)
    stops("부모 일감 없음", "parent_issue", parent_issue=0)
    stops("닫힌 Root", "이미 닫혔다", lambda g, rm: rm.issues[101].update(status="완료"))
    stops("파이썬도 C++ 도 아닌 파일", "파이썬과 C++ 파일만", lambda g, rm: g[2].update(target_files=["pkg/k.md"]))
    stops("약속이 비었다", "contracts 가 비었다", lambda g, rm: g[2].update(contracts=" "))
    stops("제거 항목", "선언만 만든다", each(type="제거"))
    stops("구간 항목", "선언만 만든다", each(kind="구간"))
    stops("항목이 없는 등록", "items", lambda g, rm: [s.pop("items") for s in g])
    stops("확정하지 않은 초안", "확정한 초안과 내용이 다르다", prefill=False, draft="x")
    stops("시험 큐에 실제 Redmine", "시험용 Redmine", redmine=None)
    with running() as (rig, rm):
        one = [zero()[0]]
        check("클래스가 하나면 묻지 않는다", rig.register(one, redmine=rm).ok)


def test_prefill_failed_register():
    with running() as (rig, rm):
        args = rooted(rm)
        d = rig.register(zero(), **args).draft.id
        post = rig.post
        rig.post = lambda url, payload: {} if url.endswith("/tasks") else post(url, payload)
        try:
            rig.register(zero(), draft=d, **args)
            said = "거절하지 않았다"
        except R.RegisterError as e:
            said = str(e)
        rig.post = post
        check("실패하면 Root 의 사이클을 취소로", "「취소」로 적었다" in said
              and CB.read(body(rm, 101)).cycles[0].state == CB.CANCELLED, said)
        got = rig.register(zero(), draft=d, **args)
        text = TB._lf(body(rm, 101))
        check("같은 Root 로 다시 등록한다", got.ok and CB.read(text).cycles[0].state == CB.READY
              and TB.parse(text).key == got.work_id and text.startswith(ROOT + "\n\n") and text.count("ax:work:end") == 1, text)


def test_prefill_route():
    with running() as (rig, rm):
        for name, extra, needle in (("prefill 형", {"prefill": "yes"}, "true 나 false"),
                                    ("일감 번호 형", {"parent_issue": "101"}, "일감 번호"),
                                    ("phase 는 받지 않는다", {"specs": [{**zero()[0], "phase": "0단계"}]}, "phase"),
                                    ("정하지 않은 0단계", {}, "prefill 에 true 나 false")):
            got = rig.route({"title": "t", "specs": zero(), **extra})
            check(f"통로 — {name}", not got["ok"] and needle in got["error"], str(got))
        shown = R.Registered("", [], draft=WT.Draft("abc", 101, ({"names": ["n"]},), ()))
        with patch.object(R, "register_work", lambda *a, **kw: shown):
            got = rig.route({"title": "t", "specs": zero(), "prefill": True, "parent_issue": 101, "prompt_id": typed(rig, "나눠 줘")})
        check("통로가 초안을 돌려준다", (got["draft"], got["registered"]) == ("abc", False), str(got))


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
        check("다시 부르면 빠진 것만", got["dispatched"] and len(rm.issues) == 3, str(got))

    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        rm.fail_at = 3
        dispatched(rig, rm, wid)
        rig.push_base(wid)
        got = dispatched(rig, rm, wid)
        check("먼저 만든 티켓의 기준이 다르면 멈춘다", "작업 위치가 지금과 다르다" in got.get("reason", ""), str(got))


def test_root_status():
    """첫 파견 때 「신규」인 부모만 「진행」으로 바꾼다 (`#1500`)."""
    def root(rm) -> str:
        return rm.issues[101]["status"]

    with running() as (rig, rm):
        wid = rig.register(specs(), redmine=rm).work_id
        check("등록만 하면 신규", root(rm) == "신규", root(rm))
        rm.fail_at = 3
        dispatched(rig, rm, wid)
        check("하위 티켓을 못 만들면 신규", root(rm) == "신규", root(rm))
        dispatched(rig, rm, wid)
        check("첫 파견 때 진행", root(rm) == "진행", root(rm))
        check("하위 티켓의 상태는 그대로", [i["status"] for i in rm.issues.values() if i["parent"]] == ["신규", "신규"])
        rm.issues[101]["status"] = "검토"
        dispatched(rig, rm, wid)
        check("사람이 옮긴 상태는 덮지 않는다", root(rm) == "검토", root(rm))

    def refused(*_a, **_kw):
        return "[주의] HTTP 500"

    def broken(*_a, **_kw):
        raise OSError("끊김")

    for name, bad, needle in (("Redmine 이 거절", refused, "HTTP 500"), ("Redmine 이 끊김", broken, "OSError: 끊김")):
        with running() as (rig, rm):
            wid, real, err = rig.register(specs(), redmine=rm).work_id, rm.update_issue, io.StringIO()
            rm.update_issue = lambda iid, **kw: bad() if kw.get("status_name") else real(iid, **kw)
            with redirect_stderr(err):
                got = dispatched(rig, rm, wid)
            check(f"{name} — 파견은 계속한다", got["dispatched"] and root(rm) == "신규", str(got))
            check(f"{name} — 까닭이 로그에 남는다", needle in err.getvalue() and "파견은 계속한다" in err.getvalue(), err.getvalue())
            rm.update_issue = real
            dispatched(rig, rm, wid)
            check(f"{name} — 다음 파견이 다시 한다", root(rm) == "진행", root(rm))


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
        check("취소한 태스크는 티켓이 없다", got["dispatched"] and len(rm.issues) == 2 and linked(rig, 102, None),
              str(rig.tasks()))


# ── 머지 전에 보기와 폐기 (`#1412`) ──────────────────────────────────────

def worked(rig, rm, **bodies) -> str:
    """0단계 없이 a+b 와 c 두 티켓을 등록하고, 준 본문대로 커밋한 상태까지 간다. 본문이 None 이면 실패로 끝낸다."""
    wid = rig.register(specs(), redmine=rm).work_id

    def agent(home, _cmd):
        task = next(t for t in rig.tasks() if t["status"] == "claimed")
        for f in task["target_files"]:
            text = bodies.get(Path(f).stem, f"def {Path(f).stem}():\n    return 1\n")
            if text is None:
                return "할 수 없다\nRESULT: BLOCKED"
            (home / f).write_text(text, encoding="utf-8")
        return "RESULT: DONE"

    with patch("master.auth.load_token", return_value=RIG.TOKEN):
        rig.execute(wid, agent, redmine=rm)
        while any(t["status"] == "needs_revision" for t in rig.tasks()):      # 바뀐 것이 없으면 세 번까지 다시 맡긴다
            rig.execute(wid, agent, redmine=rm)
    return wid


def passing(_tree) -> dict:
    return {"passed": True, "summary": "통과"}


class Closer:
    """시험 틀에 맞춘 마무리 명령."""

    def __init__(self, rig, rm, wid: str):
        self.rig, self.rm, self.wid, self.repo = rig, rm, wid, rig.paths().repo

    def load(self):
        return PC.load(self.repo, self.wid, api=self.rig.api, rm=self.rm)

    def trial(self, build=passing):
        return PC.trial(self.repo, self.load(), build_fn=build, api=self.rig.api)

    def merge(self, **kw) -> dict:
        kw = {"seen": self.load().seen, "opinion": "좋다", "build_fn": passing, **kw}
        return PC.merge(self.repo, self.wid, api=self.rig.api, rm=self.rm, **answered(self.rig, self.load().key, kw))

    def drop(self, *tickets: int, **kw) -> dict:
        kw = {"seen": kw.pop("seen", None) or self.load().seen, "reason": "약속과 다르다", "opinion": "버리자", **kw}
        return PC.drop(self.repo, self.wid, tickets, api=self.rig.api, rm=self.rm, **answered(self.rig, self.load().key, kw))

    def undo(self, to: int, **kw) -> dict:
        seen = kw.pop("seen", None) or self.look(to).seen
        kw = answered(self.rig, f"revert:{self.wid}:{seen}", {"seen": seen, "reason": "느리다", "opinion": "되돌리자", **kw})
        return CR.apply(self.repo, self.wid, to, api=self.rig.api, rm=self.rm, **kw)

    def look(self, to: int):
        return CR.load(self.repo, self.wid, to, api=self.rig.api, rm=self.rm)

    def refusal(self, to: int) -> str:
        try:
            self.look(to)
        except PC.CloseError as e:
            return str(e)
        return "거절하지 않았다"

    def source(self, name: str) -> str:
        """분산작업 브랜치의 지금 본문. 없으면 빈 글."""
        base = f"task/{self.wid}/base"
        there = RIG.git(self.rig.bare, "ls-tree", "-z", "--name-only", base, f"pkg/{name}.py")
        return RIG.git(self.rig.bare, "show", f"{base}:pkg/{name}.py") if there else ""

    def folders(self) -> list[str]:
        """정본 옆에 남은 임시 폴더 — 확인·머지의 것과 타이머의 것."""
        return [ln for ln in RIG.git(self.repo, "worktree", "list").splitlines() if "ax-cycle" in ln or "ax-advance" in ln]

    def timer(self, build=passing):
        """1분 타이머가 하는 합치기 준비."""
        return FU.prepare_round(self.repo, self.wid, api=self.rig.api, project=RIG.PROJECT, build_fn=build)

    def cycles(self):
        return CB.read(body(self.rm, 101)).cycles


def test_first_cycle_close():
    """0단계 없이 시작한 첫 사이클도 보고 머지한다."""
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm))
        r, before = c.load(), (body(rm, 101), rig.heads())
        text = r.text()
        check("첫 사이클 보기", "사이클 1 결과" in text and "A1 됨 — 수정 `def a()`" in text and "A2 됨" in text
              and text.count("### #10") == 2 and not r.blocked, text)
        ok, said = c.trial()
        check("합친 검사 뒤 폴더를 지운다", ok and "통과" in said and not c.folders() and (body(rm, 101), rig.heads()) == before, said)
        ok, said = c.trial(lambda t: {"passed": False, "summary": "깨짐"})
        check("검사가 실패하면 폴더를 남긴다", not ok and "깨짐" in said and len(c.folders()) == 1, f"{said} {c.folders()}")
        got = c.merge(build_fn=lambda t: {"passed": False, "summary": "실패: test_x"})
        check("머지가 멈춘 까닭에 실패한 검사를 적는다", not got["ok"] and "실패: test_x" in got["why"], str(got))
        check("머지하지 못하면 「결과」 칸은 빈다", not any(w.result for w in c.cycles()[-1].works))
        got = c.merge()
        last = c.cycles()[-1]
        check("첫 사이클 머지", got["ok"] and last.state == CB.DONE and last.result == "하위 2개" and not c.folders()
              and "return 1" in RIG.git(rig.bare, "show", f"{last.end_rev}:pkg/a.py"), f"{got} {last}")


def test_shows_what_changed():
    """검사 없이 커밋된 것을 머지 전에 티켓과 대조해 보인다."""
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm, a="def a(x):\n    return 1\n", c="def c(:\n"))
        r = c.load()
        text = r.text()
        check("적힌 선언과 다르다", "A1 안 됨" in text and "적힌 선언과 다르다" in text, text)
        check("구문 오류는 머지할 수 없다", "이대로는 머지할 수 없는 것" in text and "구문 오류" in text
              and [p.issue for p in r.blocked] == [103], text)
        with patch.object(PC.review, "advance_work", side_effect=AssertionError("합쳤다")):
            ok, said = c.trial()
            got = c.merge()
        check("막힌 티켓이 있으면 합치지 않는다", not ok and "#103" in said and "#103" in got["why"] and not got["merged"], said)
    with running() as (rig, rm):
        given = specs()
        given[0]["items"].append(item("a", id="A2", type="제거", target="def old()", code=""))
        (rig.repo / "pkg/a.py").write_text("def a():\n    return None\n\n\ndef old():\n    return 2\n", encoding="utf-8")
        (rig.repo / "pkg/d.py").write_text("from pkg.a import old\n\nX = old()\n", encoding="utf-8")
        rig.main = rig.commit("old 를 쓴다")
        rig.set_head("main", rig.main)
        rig.graph()
        with patch.dict(globals(), specs=lambda: given):
            c = Closer(rig, rm, worked(rig, rm))
        ok, said = c.trial()
        check("지운 이름을 부르는 자리", ok and "지운 이름을 아직 부르는 자리" in said and "pkg/d.py" in said, said)


def test_timer_folder():
    """확인·머지와 1분 타이머가 서로의 폴더를 지우지 않는다 (`#1447`)."""
    with running() as (rig, rm), patch.dict("os.environ", {FU.STATE_ENV: str(rig.tmp / "state")}):
        c = Closer(rig, rm, worked(rig, rm))
        seen = {}

        def build(tree):
            (Path(tree) / "mark").write_text("1", encoding="utf-8")
            seen["trial"] = c.trial()
            seen["mark"] = (Path(tree) / "mark").exists()
            return passing(tree)

        fu = c.timer(build)
        check("타이머가 검사하는 중에 확인해도 된다", seen["trial"][0] and seen["mark"] and fu.state == "at_gate"
              and len(c.folders()) == 1, f"{seen} {fu.reason} {c.folders()}")
        key = FU.round_key_path(FU.state_dir(), c.repo, c.wid, 1).with_suffix(".lock")
        lock, logs = FU.RoundLock(key), []
        check("타이머가 잠근다", lock.acquire())
        with patch.object(PC, "_log", lambda *a: logs.append(" ".join(a))):
            got = c.merge()
        check("검사 중인 타이머의 폴더는 남기고 알린다", got["ok"] and len(c.folders()) == 1
              and any("타이머가 아직 검사 중" in s for s in logs), f"{got} {logs}")
        lock.release()
        check("같은 명령을 다시 부르면 지운다", c.merge()["ok"] and not c.folders() and not key.exists(), str(c.folders()))
    with running() as (rig, rm), patch.dict("os.environ", {FU.STATE_ENV: str(rig.tmp / "state")}):
        c = Closer(rig, rm, worked(rig, rm))
        c.timer()
        check("모두 버리면 타이머의 폴더도 지운다", len(c.folders()) == 1 and c.drop(102, 103)["ok"] and not c.folders())


def test_merge_words():
    """「머지 충돌」은 코드가 충돌했을 때만 쓴다 (`#1447`)."""
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm))
        real, left = PC.review._git_rc, []

        def gone(repo, *args, **kw):
            if args[0] == "merge" and not left:
                left.append(real(c.repo, "worktree", "remove", "--force", str(repo)))
            return real(repo, *args, **kw)

        with patch.object(PC.review, "_git_rc", gone):
            ok, said = c.trial()
        check("폴더가 사라진 것은 충돌이 아니다", left and not ok and "머지 명령이 실패했다" in said
              and "머지 충돌" not in said, said)
        RIG.git(c.repo, "checkout", "-q", "--detach", rig.main)
        (c.repo / "pkg/a.py").write_text("def a():\n    return 9\n", encoding="utf-8")
        rig.set_head(f"task/{c.wid}/base", rig.commit("같은 줄을 다르게"))
        got = PC.review.advance_work(c.repo, work_id=c.wid, work=rig.work(c.wid), tasks=rig.tasks(), build_fn=passing, api=rig.api)
        check("진짜 충돌은 파일 이름을 적는다", got.conflicts and "머지 충돌" in got.error and "pkg/a.py" in got.error, got.error)


def test_drop_one():
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm, c="def c(:\n"))
        r, before = c.load(), (body(rm, 101), rig.heads(), len(rm.said))
        bad = r.blocked[0]
        for name, kw, needle in (("본 것과 다름", {"seen": "x"}, "본 것과 조각이 다르다"), ("이유 없음", {"reason": " "}, "이유"),
                                 ("사용자의 말 없음", {"opinion": ""}, "입력 번호"), ("없는 티켓", {"n": 999}, "#999")):
            got = c.drop(kw.pop("n", bad.issue), **kw)
            check(f"버리지 않는다 — {name}", not got["ok"] and needle in got["why"]
                  and (body(rm, 101), rig.heads(), len(rm.said)) == before, str(got))
        rm.broken = True
        got = c.drop(bad.issue)
        check("기록이 끊기면 알린다", not got["ok"] and "다시 부르면" in got["why"] and rig.heads() == before[1], str(got))
        rm.broken = False
        check("끊긴 뒤에도 확인 값이 같다", c.load().seen == r.seen)
        got = c.drop(bad.issue, seen=r.seen)
        check("하나만 버리고 브랜치는 남긴다", got["ok"] and got["left"] == 1 and rig.heads() == before[1], str(got))
        note = [n for i, n in rm.said if i == bad.issue][-1]
        check("티켓에 커밋과 이유", bad.head in note and "약속과 다르다" in note and "버리자" in note
              and rm.issues[bad.issue]["closed"], note)
        check("사이클은 계속된다", c.cycles()[-1].state == CB.RUNNING and rig.work(c.wid)["merge_status"] == "ready_for_review",
              str(rig.work(c.wid)))
        check("다시 보면 버린 티켓", "버린 티켓" in c.load().text() and c.load().seen != r.seen, c.load().text())
        got, last = c.merge(), c.cycles()[-1]
        check("표의 모든 줄에 결과가 있다", [w.result for w in last.works]
              == [f"머지 — 커밋 `{next(p.head for p in r.pieces if p.issue == 102)[:12]}`", "폐기 — 약속과 다르다"], str(last.works))
        check("머지해도 태스크 브랜치가 남는다", {k: v for k, v in rig.heads().items() if "/r1/" in k}
              == {k: v for k, v in before[1].items() if "/r1/" in k}, str(rig.heads()))
        check("나머지를 머지한다", got["ok"] and last.state == CB.DONE and last.result == "하위 2개 · 폐기 1개"
              and "return 1" in RIG.git(rig.bare, "show", f"{last.end_rev}:pkg/a.py")
              and "return None" in RIG.git(rig.bare, "show", f"{last.end_rev}:pkg/c.py"), f"{got} {last}")
        check("머지한 것은 버릴 수 없다", "이미 머지한" in c.drop(102)["why"])


def test_drop_failed():
    """실패로 끝난 티켓도 버리고 나머지를 머지한다."""
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm, c=None))
        r = c.load()
        check("실패한 티켓을 보인다", rig.work(c.wid)["merge_status"] == "rejected" and "실패로 끝나" in r.text()
              and len(r.blocked) == 1, r.text())
        got = c.drop(r.blocked[0].issue)
        check("실패한 티켓을 버린다", got["ok"] and rig.work(c.wid)["merge_status"] == "ready_for_review", f"{got} {rig.work(c.wid)}")
        check("나머지 머지", c.merge()["ok"])


def test_drop_all():
    """모두 버리면 사이클을 취소하고, 다음 사이클은 분산작업 브랜치의 끝에서 연다."""
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm))
        base = f"task/{c.wid}/base"
        before = rig.heads()
        got, last = c.drop(102, 103), c.cycles()[-1]
        check("모두 버리면 취소", got["ok"] and got["left"] == 0 and last.state == CB.CANCELLED and last.opinion == "버리자"
              and rig.heads() == before and before[base] == rig.main, f"{got} {last} {rig.heads()}")
        again = specs()
        d = improve(rig, rm, c.wid, again).draft
        got = improve(rig, rm, c.wid, again, draft=d.id)
        dispatched(rig, rm, c.wid)
        now = c.cycles()
        check("다음 사이클을 연다", got.ok and len(now) == 2 and now[0] == last and now[1].start_rev == rig.main
              and now[1].state == CB.RUNNING, str(now))


# ── 다음 사이클 (`#1405`) ────────────────────────────────────────────────

def built(rig, rm, **kw) -> str:
    """0단계를 머지하고 끝낸 상태까지 간다 → work_id."""
    wid = finished(rig, rm, **kw)
    r = PC.load(rig.paths().repo, wid, api=rig.api, rm=rm)
    got = PC.merge(rig.paths().repo, wid, build_fn=lambda _t: {"passed": True, "summary": "통과"}, api=rig.api, rm=rm,
                   **answered(rig, r.key, {"seen": r.seen, "opinion": "맞다"}))
    assert got["ok"], got
    return wid


def fills() -> list[dict]:
    """클래스마다 하나씩 — n 과 m 은 이어져 있지만 선언이 이미 있어 따로 채운다."""
    def one(name, **kw):
        return RIG.spec(name, classes=[name.upper()], items=[item(name, target=f"{name.upper()}.f")], **kw)
    return [one("n"), one("m", separate=["n"]), one("k")]


def improve(rig, rm, wid: str, given=None, no: int = 2, **kw):
    args = {"poster": rig.post, "patch": rig.patch_, "queue_url": RIG.QUEUE, "redmine": rm,
            "getter": lambda url: rig._call("GET", url.removeprefix(RIG.QUEUE)), **kw}
    return R.improve_work(wid, [R.TaskSpec(**s) for s in given or fills()], round=no, paths=rig.paths(), **args)


def said_by(call) -> str:
    try:
        call()
    except R.RegisterError as e:
        return str(e)
    return "거절하지 않았다"


def test_next_cycle():
    with running() as (rig, rm):
        wid = built(rig, rm)
        tip, first = rig.heads()[f"task/{wid}/base"], CB.read(body(rm, 101)).cycles[0]
        before = dict(rm.issues[101]), rig.heads(), len(rig.idx.tasks), dict(rig.work(wid))
        d = improve(rig, rm, wid).draft
        check("초안은 아무것도 쓰지 않는다", (dict(rm.issues[101]), rig.heads(), len(rig.idx.tasks), dict(rig.work(wid))) == before)
        check("클래스마다 티켓 하나", [t["names"] for t in d.tickets] == [["n"], ["m"], ["k"]] and d.parent == 101, str(d.tickets))
        check("티켓에 다음 사이클 규칙", all("이미 있는 코드에 기능을 더하거나 고친다" in t["body"] and "이 티켓은 0단계다" not in t["body"]
                                  for t in d.tickets), d.tickets[0]["body"])
        reply = improve(rig, rm, wid).draft_reply()
        check("응답에 사이클과 빠진 함수", (reply["cycle"], reply["not_assigned"], reply["draft"]) == (2, [], d.id), str(reply))
        less = improve(rig, rm, wid, fills()[:2]).draft
        check("티켓에 없는 클래스의 빈 함수를 알린다", less.left == ("pkg/k.py K.f — 하나.",) and less.id != d.id, str(less.left))
        changed = fills()
        changed[0]["items"][0]["todo"] = "2 를 돌려준다."
        check("확정한 뒤 바뀌면 거절", "확정한 초안과 내용이 다르다" in said_by(lambda: improve(rig, rm, wid, changed, draft=d.id))
              and len(rig.idx.tasks) == before[2])
        got = improve(rig, rm, wid, draft=d.id)
        cycles = CB.read(body(rm, 101)).cycles
        check("사이클 2 준비", got.ok and got.round == 2 and cycles == (first, CB.Cycle(2)), str(cycles))
        check("큐도 라운드 2", (rig.work(wid)["round"], rig.work(wid)["merge_status"]) == (2, "in_progress"))
        done = dispatched(rig, rm, wid)
        last = CB.read(body(rm, 101)).cycles[-1]
        kids = [TB.parse(body(rm, w.issue)) for w in last.works]
        check("하위 셋을 동시에 낸다", done["dispatched"] and len(kids) == 3 and last.state == CB.RUNNING and last.start_rev == tip, str(last))
        check("하위 티켓은 사이클 2 이고 0단계가 아니다", all((k.cycle, k.phase, k.base_rev) == (2, "", tip) for k in kids), str(kids))
        check("Root 바로 아래", all(rm.issues[w.issue]["parent"] == 101 for w in last.works))
        check("앞 사이클 기록은 그대로", CB.read(body(rm, 101)).cycles[0] == first and TB._lf(body(rm, 101)).startswith(ROOT))
        check("이미 열린 사이클", "이미 열려 있다" in said_by(lambda: improve(rig, rm, wid)))


def fill(rig, rm, wid: str, body: str = "return 1") -> None:
    """사이클 2 의 조각을 모두 채워 커밋한다."""
    def agent(home, _cmd):
        task = next(t for t in rig.tasks() if t["status"] == "claimed")
        for f in task["target_files"]:
            p = home / f
            p.write_text(p.read_text(encoding="utf-8").replace("raise NotImplementedError", body), encoding="utf-8")
        return "RESULT: DONE"

    with patch("master.auth.load_token", return_value=RIG.TOKEN):
        rig.execute(wid, agent, redmine=rm)


def test_next_cycle_close():
    def build(_tree):
        return {"passed": True, "summary": "통과"}

    with running() as (rig, rm):
        wid = built(rig, rm)
        first = CB.read(body(rm, 101)).cycles[0]
        repo, base = rig.paths().repo, f"task/{wid}/base"
        improve(rig, rm, wid, draft=improve(rig, rm, wid).draft.id)
        dispatched(rig, rm, wid)
        try:
            PC.load(repo, wid, api=rig.api, rm=rm)
            said = "거절하지 않았다"
        except PC.CloseError as e:
            said = str(e)
        check("덜 끝난 사이클 2", "끝나지 않은 조각" in said, said)
        fill(rig, rm, wid)
        r = PC.load(repo, wid, api=rig.api, rm=rm)
        text, before = r.text(), (body(rm, 101), rig.heads())
        check("채운 함수를 보인다", "사이클 2 결과" in text and "채운 함수 3개" in text and "`M.f` — 하나." in text and r.seen in text, text)
        ok, said = PC.trial(repo, r, build_fn=build, api=rig.api)
        check("합쳐서 검사만 한다", ok and "통과" in said and (body(rm, 101), rig.heads()) == before, said)
        ok, said = PC.trial(repo, r, build_fn=lambda t: {"passed": False, "summary": "깨짐"}, api=rig.api)
        check("검사 실패를 알린다", not ok and "깨짐" in said, said)

        def close(**kw):
            kw = {"seen": r.seen, "opinion": "좋다", "build_fn": build, "api": rig.api, "rm": rm, **kw}
            return PC.merge(repo, wid, **answered(rig, r.key, kw))

        for name, kw in (("본 것과 다름", {"seen": "x"}), ("검사 실패", {"build_fn": lambda t: {"passed": False}})):
            got = close(**kw)
            check(f"사이클 2 를 머지하지 않는다 — {name}", not got["ok"] and (body(rm, 101), rig.heads()) == before, str(got))
        rm.broken = True
        got = close()
        tip = rig.heads()[base]
        check("기록 실패", not got["ok"] and got["merged"] and tip != r.tip, str(got))
        rm.broken = False
        with patch.object(PC.review, "advance_work", side_effect=AssertionError("다시 머지했다")):
            got = close()
        cycles = CB.read(body(rm, 101)).cycles
        check("사이클 2 완료", got["ok"] and cycles[0] == first and (cycles[1].state, cycles[1].end_rev, cycles[1].opinion,
              cycles[1].result) == (CB.DONE, tip, "좋다", "하위 3개 · 채운 함수 3개"), str(cycles))
        check("하위는 닫히고 Root 는 열려 있다", all(rm.issues[w.issue]["closed"] for w in cycles[1].works)
              and not rm.issues[101]["closed"])
        check("브랜치에 채운 코드", all("return 1" in RIG.git(rig.bare, "show", f"{tip}:pkg/{n}.py") for n in "nmk"))
        check("main 은 그대로", rig.heads()["main"] == rig.main)


# ── 되돌리기 (`#1422`) ────────────────────────────────────────────────────

def changes(text: str = "return 1", *names: str) -> list[dict]:
    """a · b · c 를 다시 고치는 조각. 서로 이어져 있지 않다."""
    return [RIG.spec(n, items=[item(n, todo=f"{text} 로 바꾼다.", code="")]) for n in names or "ac"]


def cycle(rig, rm, wid: str, no: int, text: str, given=None) -> None:
    """다음 사이클을 열어 파견하고 커밋까지 간다. 고친 파일마다 `text` 를 돌려주게 쓴다."""
    given = given or changes(text)
    improve(rig, rm, wid, given, no, draft=improve(rig, rm, wid, given, no).draft.id)

    def agent(home, _cmd):
        task = next(t for t in rig.tasks() if t["status"] == "claimed")
        for f in task["target_files"]:
            (home / f).write_text(f"def {Path(f).stem}():\n    {text}\n", encoding="utf-8")
        return "RESULT: DONE"

    with patch("master.auth.load_token", return_value=RIG.TOKEN):
        rig.execute(wid, agent, redmine=rm)


def grown(rig, rm, cycles: int = 2) -> Closer:
    """사이클을 `cycles` 개 머지한 상태까지 간다. 사이클 N 은 return N 이다."""
    c = Closer(rig, rm, worked(rig, rm))
    got = c.merge()
    assert got["ok"], got
    for no in range(2, cycles + 1):
        cycle(rig, rm, c.wid, no, f"return {no}")
        got = c.merge()
        assert got["ok"], got
    return c


def test_revert_one():
    with running() as (rig, rm):
        c = grown(rig, rm)
        base, first, before = f"task/{c.wid}/base", c.cycles()[0], (body(rm, 101), rig.heads(), len(rm.said))
        r = c.look(1)
        text = r.text()
        check("되돌릴 것을 보인다", "사이클 1 이 끝난 때로 되돌리기" in text and "- 사이클 2 — 하위 2개 · 티켓 #104, #105" in text
              and "바뀔 파일 2개" in text and "`pkg/a.py` 이전 내용으로" in text and r.seen in text, text)
        for name, kw, needle in (("본 것과 다름", {"seen": "x"}, "사용자가 본 것과 다르다"), ("이유 없음", {"reason": " "}, "이유"),
                                 ("사용자의 말 없음", {"opinion": ""}, "입력 번호"), ("적지 못할 글", {"opinion": "a<br>b"}, "달라진다")):
            got = c.undo(1, **kw)
            check(f"되돌리지 않는다 — {name}", not got["ok"] and needle in got["why"], str(got))
        check("보기와 거절은 아무것도 쓰지 않는다", (body(rm, 101), rig.heads(), len(rm.said)) == before)
        got, now = c.undo(1), c.cycles()
        tip = rig.heads()[base]
        check("사이클 1 의 내용", got["ok"] and got["cycles"] == [2] and got["commit"] == tip
              and RIG.git(rig.bare, "rev-parse", f"{tip}^{{tree}}") == RIG.git(rig.bare, "rev-parse", f"{first.end_rev}^{{tree}}")
              and "return 1" in c.source("a"), str(got))
        check("되감지 않고 커밋을 더한다", RIG.git(rig.bare, "rev-parse", f"{tip}^") == before[1][base])
        check("Root 에 되돌림과 이유", now[0] == first and now[1].state == CB.REVERTED and "느리다" in now[1].decision
              and "되돌리자" in now[1].decision and tip in now[1].decision, str(now))
        notes = {i: n for i, n in rm.said if tip in n}
        check("하위 티켓마다 노트", set(notes) == {104, 105} and "느리다" in notes[104] and all(rm.issues[i]["closed"] for i in notes),
              str(notes))
        check("다른 브랜치는 그대로", {k: v for k, v in rig.heads().items() if k != base}
              == {k: v for k, v in before[1].items() if k != base})
        said = len(rm.said)
        check("이미 되돌렸다", "이미 사이클 1 이 끝난 때로" in c.refusal(1) and "돌아갈 수 없다" in c.refusal(2) and len(rm.said) == said,
              c.refusal(1) + c.refusal(2))


def test_revert_many():
    with running() as (rig, rm):
        c = grown(rig, rm, 3)
        got = c.undo(0)
        check("첫 사이클 전으로 모두 되돌린다", got["ok"] and got["cycles"] == [1, 2, 3] and "return None" in c.source("a")
              and {x.state for x in c.cycles()} == {CB.REVERTED}, f"{got} {c.source('a')}")
        cycle(rig, rm, c.wid, 4, "return 4")
        last = c.cycles()[-1]
        check("되돌린 자리에서 다음 사이클", (last.no, last.start_rev, last.phase) == (4, got["commit"], ""), str(last))
        merged = c.merge()
        check("이어서 머지한다", merged["ok"] and "return 4" in c.source("a") and "return None" in c.source("b"), str(merged))
        cycle(rig, rm, c.wid, 5, "return 5")
        check("도는 중에는 되돌리지 않는다", "끝난 뒤에 되돌린다" in c.refusal(4), c.refusal(4))
        c.merge()
        got = c.undo(4)
        check("되돌린 뒤의 사이클도 되돌린다", got["ok"] and got["cycles"] == [5] and "return 4" in c.source("a"), str(got))


def test_revert_resume():
    """커밋을 올린 뒤 어디서 끊겨도 같은 명령이 이어서 하고, 커밋을 두 번 올리지 않는다."""
    with running() as (rig, rm):
        c = grown(rig, rm)
        seen, base = c.look(1).seen, f"task/{c.wid}/base"
        rm.broken = True
        got = c.undo(1, seen=seen)
        tip = rig.heads()[base]
        check("Root 에 못 적으면 알린다", not got["ok"] and got["commit"] == tip and "다시 부르면" in got["why"], str(got))
        rm.broken = False
        check("끊긴 뒤에도 확인 값이 같다", c.look(1).seen == seen and "이미 올라갔고" in c.look(1).text())
        real = rm.update_issue

        def lost(iid, **kw):
            return "[주의] HTTP 500" if iid == 105 else real(iid, **kw)

        with patch.object(rm, "update_issue", lost):
            got = c.undo(1, seen=seen)
        check("하위에 못 적으면 알린다", not got["ok"] and "#105" in got["why"] and c.cycles()[-1].state == CB.REVERTED, str(got))
        got = c.undo(1, seen=seen)
        check("이어서 끝낸다", got["ok"] and rig.heads()[base] == tip and [i for i, n in rm.said if tip in n].count(104) == 1
              and any(i == 105 and tip in n for i, n in rm.said), f"{got} {rm.said[-3:]}")


def test_revert_refusals():
    with running() as (rig, rm):
        c = grown(rig, rm)
        old = c.look(1).seen
        rig.set_head(f"task/{c.wid}/base", rig.main)
        check("보여 준 뒤 브랜치가 바뀌었다", "뒤에 바뀌었다" in c.undo(1, seen=old)["why"], c.refusal(1))
    with running() as (rig, rm):
        c = grown(rig, rm)
        rig.set_head("main", c.cycles()[-1].end_rev)
        check("메인 브랜치에 적용한 작업", "이미 메인 브랜치에 적용한" in c.refusal(1) and c.cycles()[-1].state == CB.DONE, c.refusal(1))
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm))
        check("머지하지 않은 사이클", "끝난 뒤에 되돌린다" in c.refusal(0), c.refusal(0))
        c.drop(102, 103)
        check("버린 사이클뿐이다", "되돌릴 것이 없다" in c.refusal(0), c.refusal(0))
    with running() as (rig, rm):
        c = Closer(rig, rm, rig.old_work())
        check("티켓 없는 작업", "티켓으로 도는 분산 작업이 아니다" in c.refusal(0), c.refusal(0))


def test_opinion():
    """다음 사이클의 티켓마다 어느 의견 때문인지 적는다."""
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm))
        c.merge()
        given = changes("return 2")
        given[0].update(opinion="a 가\n너무 느리다", instruction="목록을 한 번만 읽는다.")
        d = improve(rig, rm, c.wid, given).draft
        line = "이 일을 하게 된 사용자 의견: a 가 너무 느리다"
        check("초안에 보인다", line in d.tickets[0]["body"] and "사용자 의견" not in d.tickets[1]["body"], d.tickets[0]["body"])
        other = changes("return 2")
        other[0].update(opinion="다른 말", instruction="목록을 한 번만 읽는다.")
        check("의견이 바뀌면 초안도 다르다", improve(rig, rm, c.wid, other).draft.id != d.id)
        improve(rig, rm, c.wid, given, draft=d.id)
        dispatched(rig, rm, c.wid)
        kid = TB.parse(body(rm, c.cycles()[-1].works[0].issue))
        check("발행된 티켓에 적힌다", kid.background == f"{line}\n\n목록을 한 번만 읽는다.", kid.background)
    refuse("첫 등록에는 쓰지 않는다", "다음 사이클을 열 때만", lambda given: given[0].update(opinion="x"))
    with running() as (rig, rm):
        wid = rig.old_work()
        check("항목 없이 의견만", "작업 항목(items)을 적어" in said_by(lambda: improve(rig, rm, wid, [RIG.spec("a", opinion="x")])))


# ── 한 번에 정리 (`#1422`) ─────────────────────────────────────────────────

def cleaning(c: Closer, **kw) -> dict:
    r = sweepable(c)
    kw = answered(c.rig, r.key, {"seen": r.seen, "opinion": "정리하자", **kw})
    return BC.apply(c.repo, c.wid, api=c.rig.api, rm=c.rm, **kw)


def sweepable(c: Closer):
    return BC.load(c.repo, c.wid, api=c.rig.api, rm=c.rm)


def not_yet(c: Closer) -> str:
    try:
        sweepable(c)
    except PC.CloseError as e:
        return str(e)
    return "거절하지 않았다"


def applied(c: Closer):
    """요청자 체크아웃에서 메인 브랜치에 적용한다."""
    from master.work import review
    mine = c.rig.tmp / "requester"
    RIG.git(c.rig.tmp, "clone", "-q", str(c.rig.bare), str(mine))
    work, tasks = review.fetch_work(c.wid, api=c.rig.api)
    return review.finalize_work(mine, work_id=c.wid, work=work, tasks=tasks, confirm=True, reviewer="사람", api=c.rig.api)


def test_clean():
    """메인 브랜치에 적용한 뒤 버린 것과 되돌린 것까지 한 번에 지운다."""
    with running() as (rig, rm):
        c = Closer(rig, rm, worked(rig, rm))
        lost = c.load().pieces[1]
        c.drop(lost.issue)
        c.merge()
        check("적용 전에는 정리하지 않는다", "아직 메인 브랜치에 적용하지 않은" in not_yet(c), not_yet(c))
        cycle(rig, rm, c.wid, 2, "return 2")
        check("도는 중", "모두 끝난 뒤에" in not_yet(c), not_yet(c))
        c.merge()
        c.undo(1)
        before = rig.heads()
        done = applied(c)
        check("메인 브랜치에 적용해도 브랜치가 남는다", done.ok and not done.deleted_branches
              and {k: v for k, v in rig.heads().items() if k != "main"} == {k: v for k, v in before.items() if k != "main"}, str(done))
        check("되돌린 내용이 적용된다", "return 1" in RIG.git(rig.bare, "show", "main:pkg/a.py")
              and "return None" in RIG.git(rig.bare, "show", "main:pkg/c.py"))
        check("Root 는 새 명령이 닫는다", not rm.issues[101].get("closed") and not done.redmine_posted
              and rig.work(c.wid)["merge_status"] == "merged", str(done))
        extra = f"task/{c.wid}/r9/extra"
        rig.set_head(extra, rig.main)
        r, now = sweepable(c), rig.heads()
        text = r.text()
        check("지울 것을 보인다", "지울 브랜치 5개" in text and "메인 브랜치에 없음 — 커밋을 마스터에 보관한다" in text and "버림" in text
              and "되돌림" in text and extra in text.split("지우지 않는 브랜치")[1], text)
        wrote = body(rm, 101)
        for name, kw, needle in (("본 것과 다름", {"seen": "x"}, "사용자가 본 것과 다르다"), ("사용자의 말 없음", {"opinion": " "}, "입력 번호"),
                                 ("적지 못할 글", {"opinion": "a<br>b"}, "달라진다")):
            got = cleaning(c, **kw)
            check(f"정리하지 않는다 — {name}", not got["ok"] and needle in got["why"] and rig.heads() == now
                  and body(rm, 101) == wrote, str(got))
        real = BC._delete

        def once(repo, wid, b):
            if b.name == r.branches[2].name:
                raise PC.CloseError("끊겼다")
            real(repo, wid, b)

        with patch.object(BC, "_delete", once):
            got = cleaning(c, seen=r.seen)
        check("도중에 끊기면 알린다", not got["ok"] and "다시 부르면" in got["why"] and len(rig.heads()) == len(now) - 2, str(got))
        check("끊긴 뒤에도 확인 값이 같다", sweepable(c).seen == r.seen and "이미 지움" in sweepable(c).text())
        rm.broken = True
        got = cleaning(c, seen=r.seen)
        check("Root 에 못 적으면 알린다", not got["ok"] and "브랜치는 지웠지만" in got["why"], str(got))
        rm.broken = False
        got = cleaning(c, seen=r.seen)
        check("한 번에 정리한다", got["ok"] and (got["deleted"], got["kept"]) == (5, 1) and set(rig.heads()) == {"main", extra},
              f"{got} {rig.heads()}")
        check("머지 안 된 커밋은 마스터에 있다", RIG.git(c.repo, "rev-parse", f"refs/ax/pruned/{lost.branch}") == lost.head)
        said = CB.read(body(rm, 101)).cleaned
        check("Root 에 정리 결과", "원격 브랜치 5개" in said and "정리하자" in said and f"{lost.branch} {lost.head}" in said, said)
        check("두 번 정리하지 않는다", "이미 정리한" in not_yet(c), not_yet(c))
        said = said_by(lambda: improve(rig, rm, c.wid, changes("return 3"), 3))
        check("적용한 뒤에는 다음 사이클이 없다", "큐 상태 merged" in said, said)
    with running() as (rig, rm):
        c = Closer(rig, rm, rig.old_work())
        check("티켓 없는 작업은 정리하지 않는다", "티켓으로 도는" in not_yet(c), not_yet(c))


def test_improve_tool():
    """마스터 도구 — 초안과 확정을 나누고, 거절은 사유로 돌려준다."""
    from master.projects.mcp_tools import registry as M
    with running() as (rig, rm):
        wid, real = built(rig, rm), R.improve_work

        def wired(work_id, given, **kw):
            return real(work_id, given, **{**kw, "poster": rig.post, "patch": rig.patch_, "queue_url": RIG.QUEUE, "redmine": rm,
                                           "getter": lambda url: rig._call("GET", url.removeprefix(RIG.QUEUE))})

        def call(**kw) -> dict:
            kw = {"round": 2, "specs_json": json.dumps(fills()), "prompt_id": typed(rig, "이대로 하자"), **kw}
            return json.loads(M.improve_work_tool(wid, **kw))

        with patch.object(M, "improve_work", wired), patch.object(M, "resolve", lambda _p: rig.paths()):
            shown = call()
            check("도구 — 초안", shown["ok"] and not shown["registered"] and shown["cycle"] == 2 and len(shown["tickets"]) == 3
                  and rig.work(wid)["round"] == 1, str(shown))
            bad = call(round=5)
            check("도구 — 거절 사유", not bad["ok"] and "다음 사이클은 2" in str(bad), str(bad))
            check("도구 — 배열이 아님", not call(specs_json="{}")["ok"])
            done = call(draft=shown["draft"])
            check("도구 — 확정", done["ok"] and done["round"] == 2 and len(done["tasks"]) == 3 and wid in done["wait"], str(done))


def test_next_cycle_resume():
    """큐를 연 뒤 어디서 끊겨도 같은 요청이 이어서 한다."""
    with running() as (rig, rm):
        wid = built(rig, rm)
        d, n = improve(rig, rm, wid).draft.id, len(rig.idx.tasks)

        def lost(url, payload):
            if url.endswith("/tasks") and payload["stem"] == "m":
                raise RuntimeError("끊겼다")
            return rig.post(url, payload)

        said = said_by(lambda: improve(rig, rm, wid, draft=d, poster=lost))
        check("등록이 끊기면 알린다", "끊겼다" in said and "이어서" in said and len(rig.idx.tasks) == n + 1, said)
        check("덜 등록된 채로 파견하지 않는다", "섹션이 큐와 다르다" in dispatched(rig, rm, wid)["reason"], str(rm.issues))
        other = fills()
        other[0]["items"][0]["todo"] = "다르다."
        check("다른 내용으로는 이어 하지 않는다", "이미 등록된 조각과 내용이 다르다" in said_by(lambda: improve(rig, rm, wid, other)))
        rm.broken = True
        said = said_by(lambda: improve(rig, rm, wid, draft=d))
        check("일감에 못 적어도 알린다", "사이클 2 을 더하지 못했다" in said and len(rig.idx.tasks) == n + 3, said)
        rm.broken = False
        got = improve(rig, rm, wid, draft=d)
        check("이어서 끝낸다", got.ok and len(rig.idx.tasks) == n + 3 and CB.read(body(rm, 101)).cycles[-1] == CB.Cycle(2))
        check("그 뒤 파견한다", dispatched(rig, rm, wid)["dispatched"])


def test_next_cycle_refusals():
    with running() as (rig, rm):
        wid = finished(rig, rm)
        check("머지하지 않았다", "「진행 중」다" in said_by(lambda: improve(rig, rm, wid)))
    with running() as (rig, rm):
        wid = built(rig, rm)

        def why(change=None, **kw) -> str:
            given = fills()
            if change:
                change(given)
            return said_by(lambda: improve(rig, rm, wid, given, **kw))

        check("사이클 번호", "다음 사이클은 2" in why(no=3), why(no=3))
        check("파이썬도 C++ 도 아닌 파일", "파이썬과 C++ 파일만" in why(lambda g: g[2].update(target_files=["a.txt"], items=[item("k", files=["a.txt"])])))
        check("메인 브랜치에 없는 대상", "수정할 N.g 이 시작 지점의" in why(lambda g: g[0]["items"][0].update(target="N.g")))
        check("항목 없는 조각", "섞였다" in why(lambda g: g[2].pop("items")))
        check("브랜치 지정", "target_branch 를 비운다" in why(target_branch="main"))
        check("rework", "rework 로 열지 않는다" in why(rework=True))
        check("시험용 큐에 실제 Redmine", "시험용 Redmine" in why(redmine=None))
        check("같은 파일의 두 조각은 한 티켓", [t["names"] for t in improve(rig, rm, wid, [
            fills()[0], RIG.spec("x", target_files=["pkg/n.py"], items=[item("n", type="신규", target="def g()")])]).draft.tickets] == [["n", "x"]])
        rig.set_head(f"task/{wid}/base", rig.main)
        check("머지한 뒤 브랜치가 바뀜", "끝낸 뒤에 바뀌었다" in why(), why())
        check("아무것도 쓰지 않았다", rig.work(wid)["round"] == 1 and len(CB.read(body(rm, 101)).cycles) == 1)
    with running() as (rig, rm):
        wid = rig.old_work()
        check("티켓 없는 작업", "티켓으로 시작한 작업이 아니다" in said_by(lambda: improve(rig, rm, wid)))
        r = rig.client.post(f"/api/v1/works/{wid}/reopen", json={"project": RIG.PROJECT, "round": 2, "tickets": True})
        check("큐도 거절", r.status_code == 409 and "티켓으로 시작한 작업이 아니다" in r.text, r.text)


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_tickets: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
