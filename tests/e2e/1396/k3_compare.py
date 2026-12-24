"""`#1396` K3 — 0단계가 아닌 등록 · 파견 · 워커 실행이 이 일감의 시작 커밋과 같은가.

티켓 없는 시나리오는 `tests/e2e/1386/k3_compare.py` 를 그대로 쓰고, 티켓 있는 등록 · 하위 티켓 발행 · 워커 실행을
더한다. Redmine 은 메모리이고 일감 본문과 상태까지 대조한다. 인자도 같다.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("k3_compare_1386", REPO / "tests/e2e/1386/k3_compare.py")
BEFORE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BEFORE)

K = BEFORE.K
K.BASELINE = "c340691ee9725ec7e32a99c8d90653e2ec738819"
K.MIN_SCENARIOS = 34


class Redmine:
    """메모리 Redmine. 옛 코드와 새 코드가 같은 것을 쓰도록 여기에 둔다."""

    def __init__(self):
        self.issues, self.log = {}, []

    def find_issues(self, text, *, project=""):
        return {"issues": [dict(i) for i in self.issues.values()
                           if text in i["description"] and i["project"] == project]}

    def create_issue(self, title, body, *, fixed_version="", parent_issue_id=None, project=""):
        iid = 101 + len(self.issues)
        self.issues[iid] = {"id": iid, "subject": title, "description": body, "parent": parent_issue_id,
                            "project": project, "version": fixed_version, "closed": False}
        return {"id": iid}

    def get_issue(self, iid, **_kw):
        return dict(self.issues[iid])

    def update_issue(self, iid, **kw):
        if kw.get("description"):
            self.issues[iid]["description"] = kw["description"]
        self.log.append([iid, kw.get("status_name", ""), kw.get("notes", "")])
        return "ok"


def item(name: str, **kw) -> dict:
    return {"id": "A1", "type": "수정", "kind": "함수", "files": [f"pkg/{name}.py"], "target": f"def {name}()",
            "todo": f"{name}() 는 1 을 돌려준다.", "code": f"def {name}():\n    ...", **kw}


def with_tickets(rig, body):
    """`body(rig, rm)` 의 결과와 Redmine 에 남은 것."""
    import rig as R                                 # noqa: PLC0415
    from master import redmine                      # noqa: PLC0415
    rm = Redmine()
    with patch.object(redmine, "get_issue", rm.get_issue), patch.object(redmine, "update_issue", rm.update_issue), \
            patch("master.auth.load_token", return_value=R.TOKEN):
        try:
            got = body(rig, rm)
        except Exception as e:                      # noqa: BLE001 — 예외도 결과다
            got = f"{type(e).__name__}: {e}"
    return got, rm.issues, rm.log, rig.heads()


def pieces() -> list[dict]:
    """a 와 a 를 쓰는 b 는 한 태스크, c 는 따로다."""
    import rig as R                                 # noqa: PLC0415
    return [R.spec("a", items=[item("a")]), R.spec("b", items=[item("b")], depends_on=["a"]),
            R.spec("c", items=[item("c")])]


def registered(rig, rm, specs=None, **kw):
    got = rig.register(specs or pieces(), redmine=rm, **kw)
    return got.work_id, got.summary(), got.notices


def dispatched(rig, rm):
    wid = registered(rig, rm, fixed_version="M10")[0]
    return rig.dispatch(wid, redmine=rm), rig.dispatch(wid, redmine=rm)


def executed(agent, judge=None):
    def body(rig, rm):
        wid = registered(rig, rm)[0]
        return rig.execute(wid, agent, judge=judge, redmine=rm), rig.commands, rig.notes
    return body


def fill(home, _cmd) -> str:
    for name in "abc":
        (home / f"pkg/{name}.py").write_text(f"def {name}():\n    return 1\n", encoding="utf-8")
    return "RESULT: DONE"


def alone(rig, rm):
    """클래스 하나를 새로 만든다 — 0단계를 묻지 않는 등록이다."""
    import rig as R                                 # noqa: PLC0415
    one = R.spec("n", classes=["N"], items=[item("n", type="신규", kind="클래스", target="class N")])
    return registered(rig, rm, [one])


def missed(rig, rm):
    rig.graph({"c": "a"})
    return registered(rig, rm)


def extra(run) -> None:
    BEFORE.extra(run)
    run("티켓 — 등록", lambda r: with_tickets(r, registered))
    run("티켓 — 클래스 하나", lambda r: with_tickets(r, alone))
    run("티켓 — 빠뜨린 관계", lambda r: with_tickets(r, missed))
    run("티켓 — 요청자가 마스터 아님", lambda r: with_tickets(r, registered), requester="")
    run("티켓 — 파견 두 번", lambda r: with_tickets(r, dispatched))
    run("티켓 — 실행", lambda r: with_tickets(r, executed(fill)))
    run("티켓 — 실행, 안 고침", lambda r: with_tickets(r, executed(BEFORE.idle)))
    run("티켓 — 실행, 층2 거절", lambda r: with_tickets(r, executed(fill, BEFORE.refuse)))


K.EXTRA = extra
K.ENTRY = __file__

if __name__ == "__main__":
    sys.exit(K.main())
