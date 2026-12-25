"""워커가 하위 티켓을 읽고 일한다 (`#1386`) — 파견부터 커밋, 티켓 상태까지.

임시 큐 앱 · 임시 Git 원격 · 메모리 Redmine 으로 실제 파견 코드를 돌린다. 워커의 AI 는 대역이고, 받은 권한으로 워커의
MCP 도구를 부른다. 실행: .venv/bin/python master/test_work_ticket_run.py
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
from client.runtime import client_mcp               # noqa: E402
from client.runtime import session1_conductor as S1  # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import redmine                          # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master.client import bundle                    # noqa: E402
from master.work import followup, infer, lanes, layer1, runner  # noqa: E402
from test_work_tickets import Redmine, item         # noqa: E402

PASS = FAIL = 0
DONE, BLOCKED = "RESULT: DONE", "RESULT: BLOCKED"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail[:700]}" if detail else ""))


class Board(Redmine):
    """상태와 노트까지 받는 메모리 Redmine. `down` 이면 쓰기가 실패하고, `closed_to` 상태로는 바꾸지 못한다."""

    def __init__(self):
        super().__init__()
        self.log, self.down, self.closed_to = [], False, ""

    def update_issue(self, iid, *, notes="", description="", status_name="", **_kw):
        if description:
            return super().update_issue(iid, description=description)
        if self.down:
            return "[주의] 레드마인에 닿지 않는다"
        if status_name and status_name == self.closed_to:
            return f"[주의] 레드마인 #{iid} 요청했으나 반영 안 됨 — status_id: 요청 5, 실제 2."
        self.log.append((iid, status_name, notes))
        return "ok"

    def statuses(self, iid: int) -> list[str]:
        return [s for i, s, _ in self.log if i == iid and s]

    def notes(self, iid: int) -> list[str]:
        return [n for i, _, n in self.log if i == iid and n]


@contextmanager
def running():
    rm = Board()
    with tempfile.TemporaryDirectory(prefix="ax-1386-") as td, RIG.Rig(Path(td)).running() as rig, \
            patch.object(redmine, "get_issue", lambda iid, **kw: rm.get_issue(iid)), \
            patch.object(redmine, "update_issue", rm.update_issue), \
            patch("master.auth.load_token", return_value=RIG.TOKEN):
        yield rig, rm


def tool(rig, name: str, **args):
    """워커의 MCP 도구를 받은 권한으로 부른다."""
    def api(method, path, payload):
        res = rig.client.request(method, path, json=payload, headers={"Authorization": f"Bearer {rig.grant}"})
        return {"status": res.status_code, **(res.json() if res.status_code != 401 else {})}
    return client_mcp.dispatch_tool(name, args, api=api)


def ticket_no(rig) -> int:
    """지금 배정된 태스크의 티켓 번호."""
    return next(t["ticket_id"] for t in rig.tasks() if t["status"] == "claimed")


def write(home, name: str, text: str) -> None:
    (home / f"pkg/{name}.py").write_text(text, encoding="utf-8")


def register(rig, rm, *given) -> str:
    return rig.register(list(given), redmine=rm).work_id


def one(name: str = "a", **kw) -> dict:
    return RIG.spec(name, items=[item(name, **kw)])


def new(name: str) -> dict:
    return one(name, type=TB.NEW)


def test_run():
    """a 는 고치고 n 은 새로 만든다. a 를 쓰는 b 와 a 는 한 티켓이다."""
    with running() as (rig, rm):
        wid = register(rig, rm, one("a"), RIG.spec("b", items=[item("b")], depends_on=["a"]), new("n"))
        seen = []

        def agent(home, cmd):
            no = ticket_no(rig)
            seen.append((no, str(tool(rig, "work_get_ticket", issue_id=no)), cmd))
            tool(rig, "work_start_ticket", issue_id=no)
            for t in rig.tasks():
                if t.get("ticket_id") == no:
                    for f in t["target_files"]:
                        name = Path(f).stem
                        write(home, name, f"def {name}():\n    return 1\n")
            return DONE

        got = rig.execute(wid, agent, redmine=rm)
        tasks = rig.tasks()
        check("둘 다 커밋", (got["ok"], got["failed"]) == (2, 0) and {t["status"] for t in tasks} == {"verified"}, str(got))
        check("워커가 자기 티켓을 읽었다", [n for n, _, _ in seen] == [102, 103]
              and "A2" in seen[0][1] and "def n()" in seen[1][1], str(seen))
        check("지시문은 티켓을 가리킨다", all(f"ticket {n}" in cmd and "[PSEUDO]" not in cmd for n, _, cmd in seen))
        check("권한은 명령줄에 없다", rig.grant and all(rig.grant not in c for c, _ in rig.commands))
        heads = rig.heads()
        rev = heads[f"task/{wid}/r1/{tasks[1]['task_id']}"]
        made = RIG.git(rig.bare, "show", f"{rev}:pkg/n.py")
        check("새 파일이 서브 브랜치에 있다", made == "def n():\n    return 1", made)
        check("상태 진행 → 해결", rm.statuses(102) == rm.statuses(103) == ["진행", "해결"], str(rm.log))
        cycle = CB.read(rm.issues[101]["description"]).cycles[-1]
        check("사이클 진행 중", cycle.state == CB.RUNNING and len(cycle.works) == 2, str(cycle))


def test_no_check():
    """워커가 쓴 것은 검사하지 않고 태스크 브랜치에 커밋한다 — 0단계 티켓도 같다."""
    def never(*_a, **_kw):
        raise AssertionError("커밋 전에 검사했다")

    made = {"a": "def a(count):\n    return count\n", "c": "def c(:\n", "n": "from pkg.a import a\n"}
    with running() as (rig, rm), patch.object(layer1, "check", never), \
            patch("master.work.declarations.from_commit", never):
        wid = register(rig, rm, one("a"), one("c"), new("n"))
        read, notes = [], []

        def agent(home, _cmd):
            no = ticket_no(rig)
            name = {102: "a", 103: "c", 104: "n"}[no]
            write(home, name, made[name])
            return DONE

        with patch.object(infer, "_log", lambda m: notes.append(m)), \
                patch.object(bundle, "_remote_read", lambda f, p: read.append(p) or ""):
            got = rig.execute(wid, agent, judge=never, redmine=rm)
        check("인자 변경 · 구문 오류 · 새 파일이 모두 커밋된다", got["ok"] == 3
              and {t["status"] for t in rig.tasks()} == {"verified"}, f"{got} {notes[-3:]}")
        heads = rig.heads()
        texts = [RIG.git(rig.bare, "show", heads[f"task/{wid}/r1/" + t["task_id"]] + ":" + t["target_files"][0]) + "\n"
                 for t in rig.tasks()]
        check("쓴 그대로다", texts == [made["a"], made["c"], made["n"]], str(texts))
        check("파일을 가져오지 않는다", not [p for p in read if p.endswith(".py")], str(read))
        check("로그에 남는다", sum("검사 없이 커밋" in m for m in notes) == 3 and not any("[layer1]" in m for m in notes), str(notes))

    with running() as (rig, rm):
        given = [RIG.spec("n", classes=["N"], items=[item("n", type=TB.NEW, kind="클래스", target="class N")])]
        args = {"redmine": rm, "prefill": True, "parent_issue": rm.root("## 문제\n\n클래스 하나")}
        wid = rig.register(given, draft=rig.register(given, **args).draft.id, **args).work_id
        seen = []

        def filled(home, _cmd):
            seen.append(str(tool(rig, "work_get_ticket", issue_id=ticket_no(rig))))
            write(home, "n", "class N:\n    def f(self):\n        return 1\n")
            return DONE

        got = rig.execute(wid, filled, redmine=rm)
        check("0단계도 커밋한다", got["ok"] == 1 and "이 티켓은 0단계다" in seen[0], str(got))


def test_missing_file():
    """맡은 파일 하나를 만들지 않아도 나머지는 커밋한다. 머지할 때 그것을 본다."""
    with running() as (rig, rm):
        wid = register(rig, rm, RIG.spec("n", target_files=["pkg/n.py", "pkg/m.py"], items=[item("n", type=TB.NEW)]))

        def agent(home, _cmd):
            write(home, "n", "def n():\n    return 1\n")
            return DONE

        got = rig.execute(wid, agent, redmine=rm)
        head = rig.heads()[f"task/{wid}/r1/{rig.tasks()[0]['task_id']}"]
        names = RIG.git(rig.bare, "diff", "--name-only", "-z", rig.main, head).split("\0")
        check("만든 것만 커밋", got["ok"] == 1 and names == ["pkg/n.py", ""], f"{got} {names}")


def test_unchanged():
    with running() as (rig, rm):
        wid = register(rig, rm, one("a"))
        got = rig.execute(wid, lambda home, cmd: DONE, redmine=rm)
        task = rig.tasks()[0]
        check("바뀐 것이 없으면 실패", got["ok"] == 0 and task["status"] != "verified", str(got))
        check("사유가 티켓에 남는다", any("바뀐 파일이 없다" in n for _, _, n in rm.log), str(rm.log))
        check("해결로 바꾸지 않는다", "해결" not in rm.statuses(102), str(rm.log))


def test_retry():
    """바뀐 것이 없으면 사유를 티켓에 적고, 다시 맡은 워커가 그것을 읽는다."""
    with running() as (rig, rm):
        wid = register(rig, rm, one("a"))
        seen = []

        def agent(home, _cmd):
            no = ticket_no(rig)
            seen.append(str(tool(rig, "work_get_ticket", issue_id=no)))
            tool(rig, "work_start_ticket", issue_id=no)
            if len(seen) == 2:
                write(home, "a", "def a():\n    return 2\n")
            return DONE

        rig.execute(wid, agent, redmine=rm)
        if rig.tasks()[0]["status"] == "needs_revision":
            rig.execute(wid, agent, redmine=rm)
        task = rig.tasks()[0]
        check("두 번째에 끝난다", len(seen) == 2 and task["status"] == "verified" and task["attempt_count"] == 2, str(task))
        check("다시 맡은 워커가 사유를 읽는다", "바뀐 파일이 없다" not in seen[0] and "바뀐 파일이 없다" in seen[1], seen[-1])
        rev = rig.heads()[f"task/{wid}/r1/{task['task_id']}"]
        text = RIG.git(rig.bare, "show", f"{rev}:pkg/a.py")
        check("파일에는 사유를 적지 않는다", text == "def a():\n    return 2"
              and RIG.git(rig.bare, "rev-list", "--count", f"{rig.main}..{rev}") == "1", text)


def test_refused():
    """「이 티켓대로는 할 수 없다」 — 그 태스크만 멈추고 나머지는 끝난다."""
    with running() as (rig, rm):
        wid = register(rig, rm, one("a"), one("c"))
        ran = []

        def agent(home, _cmd):
            no = ticket_no(rig)
            ran.append(no)
            write(home, "a" if no == 102 else "c", "def a():\n    return 1\n" if no == 102 else "def c():\n    return 1\n")
            if no == 102:
                tool(rig, "work_report_blocked", issue_id=no, reason="A1 의 a() 가 이미 1 을 돌려준다")
                return BLOCKED
            return DONE

        rig.execute(wid, agent, redmine=rm)
        rig.execute(wid, agent, redmine=rm)
        a, c = rig.tasks()
        check("재시도하지 않는다", ran == [102, 103] and a["status"] == "failed" and a["attempt_count"] == 1, f"{ran} {a}")
        check("다른 태스크는 끝난다", c["status"] == "verified", str(c))
        check("티켓은 검토와 사유", rm.statuses(102) == ["검토"] and "이미 1 을" in rm.notes(102)[0], str(rm.log))
        check("손댄 파일은 커밋하지 않는다", rig.heads()[f"task/{wid}/r1/{a['task_id']}"] == rig.main, str(rig.heads()))
        from master.work import workmodel as WM
        t = WM.Work.from_record(rig.work(wid), rig.tasks()).round_tasks()[0]
        check("실패 종류", WM.ACTION_OF[WM.REFUSED] == WM.NOTIFY_HUMAN and t.classify()[0] == WM.REFUSED,
              str(t.classify()))


def test_status_not_allowed():
    """Redmine 이 그 상태를 받지 않아도 노트는 한 번만 남는다."""
    with running() as (rig, rm):
        wid = register(rig, rm, one("a"))
        rm.closed_to = "해결"

        def agent(home, _cmd):
            write(home, "a", "def a():\n    return 1\n")
            return DONE

        rig.execute(wid, agent, redmine=rm)
        for _ in range(2):
            followup._sync_tickets(rig.api, RIG.PROJECT, [rig.work(wid)], lambda *a: None)
        notes = rm.notes(102)
        check("노트 한 번과 못 바꾼 상태", len(notes) == 1 and "커밋했다" in notes[0] and "「해결」" in notes[0]
              and rm.statuses(102) == [], str(rm.log))


def test_no_ticket():
    """하위 티켓이 없으면 손으로 돌린 파견도 보내지 않는다."""
    with running() as (rig, rm):
        wid = register(rig, rm, one("a"))
        got = rig.api("POST", "/api/v1/tasks/claim", {"worker_id": "w1", "project": RIG.PROJECT, "work_id": wid})
        check("집히지 않는다", not (got or {}).get("task_id") and rig.tasks()[0]["status"] == "pending", str(got))


def test_missed_write():
    """Redmine 이 안 될 때 못 쓴 것을 후속 타이머가 다시 쓴다."""
    with running() as (rig, rm):
        wid = register(rig, rm, one("a"))

        def agent(home, _cmd):
            rm.down = True
            write(home, "a", "def a():\n    return 1\n")
            return DONE

        got = rig.execute(wid, agent, redmine=rm)
        check("티켓에 못 써도 작업은 끝난다", got["ok"] == 1 and not [x for x in rm.log if x[0] == 102], f"{got} {rm.log}")
        lines, works = [], [rig.work(wid)]
        for down in (True, False, False):
            rm.down = down
            followup._sync_tickets(rig.api, RIG.PROJECT, works, lambda tag, m: lines.append(m))
        check("다음 주기에 한 번만 쓴다", rm.statuses(102) == ["해결"], str(rm.log))
        check("실패와 다시 씀이 로그에 남는다", len(lines) == 2 and "쓰지 못했다" in lines[0] and "다시 썼다" in lines[1], str(lines))
        followup._sync_tickets(None, RIG.PROJECT, [{"work_id": "x"}], lines.append)
        check("티켓 작업이 없으면 부르지 않는다", len(lines) == 2)


def test_lane():
    """레인은 마스터가 티켓을 읽어 지시문에 넣는다."""
    with running() as (rig, rm):
        wid = register(rig, rm, new("n"))
        asked = []

        def chain(facts, skeleton, *, ticket="", **kw):
            asked.append(lanes.build_prompt(skeleton, ticket=ticket))
            write(Path(facts.path), "n", "def n():\n    return 1\n")
            return lanes.LaneRun(lane="agy", ok=True), []

        with patch.object(lanes, "run_chain", chain):
            got = rig.execute(wid, None, mode="lane", redmine=rm)
        check("커밋과 상태", got["ok"] == 1 and rm.statuses(102) == ["진행", "해결"], f"{got} {rm.log}")
        check("지시문에 티켓과 새 파일", "n() 는 1 을 돌려준다." in asked[0] and "does not exist yet" in asked[0]
              and "[PSEUDO]" not in asked[0], asked[0])

    with running() as (rig, rm):
        wid = register(rig, rm, one("a"))
        with patch.object(lanes, "run_chain", side_effect=AssertionError("불렀다")), \
                patch.object(redmine, "get_issue", lambda iid, **kw: {"error": "HTTP 500"}):
            got = rig.execute(wid, None, mode="lane", redmine=rm)
        check("못 읽으면 만들지 않는다", got["ok"] == 0 and rig.tasks()[0]["status"] != "verified", str(got))


def test_instruction():
    facts = bundle.HostFacts(host="w1", user="u", path="D:/t", driven="ssh", os="windows", claude="claude", codex="codex",
                             checkout_ok=True)
    check("런처와 같은 글자", S1.WORK_TICKET_INSTRUCTION == runner.WORK_TICKET_INSTRUCTION
          and runner.WORK_TICKET_INSTRUCTION.isascii())
    check("git 금지와 끝 표시가 있다", "Do not run any git command" in runner.WORK_TICKET_INSTRUCTION
          and "RESULT: DONE" in runner.WORK_TICKET_INSTRUCTION)
    for refused in (lambda: S1.build_argv(Path("/t"), ["pkg/a.py"], mode="codex"),
                    lambda: runner.worker_command(facts, "t", ["pkg/a.py"], mode="codex")):
        try:
            refused()
            check("티켓 번호 없이는 지시를 만들지 않는다", False, "만들었다")
        except (ValueError, TypeError):
            check("티켓 번호 없이는 지시를 만들지 않는다", True)
    cmd = runner.worker_command(facts, "t", ["pkg/a.py"], mode="codex", ticket_id=7)
    check("codex 는 티켓 도구만 승인", all(f".tools.{t}.approval_mode" in cmd for t in bundle.WORK_TICKET_TOOLS)
          and cmd.count("approval_mode") == len(bundle.WORK_TICKET_TOOLS), cmd)
    check("쓰기 범위는 그대로", "workspace-write" in cmd and "danger-full-access" not in cmd)
    argv = S1.build_argv(Path("/t"), ["pkg/a.py"], mode="codex", work_ticket_id=7)
    check("런처의 지시문", any("ticket 7" in str(a) for a in argv) and "danger-full-access" not in str(argv), str(argv))


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_ticket_run: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
