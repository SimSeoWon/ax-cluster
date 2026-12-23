"""분산 작업 하위 티켓의 권한과 서버 경로 (`#1386` T2).

실제 큐 앱과 워커의 MCP 호출을 통과시키고 Redmine 만 메모리 대역으로 둔다.
실행: .venv/bin/python master/test_work_ticket_access.py
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from client.runtime import client_mcp                                          # noqa: E402
from master import redmine                                                     # noqa: E402
from master import ticket_block as TB                                          # noqa: E402
from master.auth import auth_headers, issue_node_ticket_grant, issue_work_ticket_grant   # noqa: E402
from master.test_tagging import _live_queue                                    # noqa: E402

PASS, FAIL = 0, []
WORK, ISSUE = "w-1386", 9001


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(name)
    print(f"  [{'OK' if cond else 'FAIL'}] {name}" + (f" — {detail[:300]}" if detail and not cond else ""))


class Board:
    """메모리 Redmine — 본문, 노트, 상태. down 이면 쓰기가 실패한다."""

    def __init__(self):
        self.body, self.writes, self.down, self._status = {}, [], False, {}

    def get(self, issue_id, **_kw):
        if issue_id not in self.body:
            return {"error": f"#{issue_id} 없음 (404)"}
        return {"id": issue_id, "description": self.body[issue_id],
                "journals": [{"notes": n} for i, n, _ in self.writes if i == issue_id]}

    def update(self, issue_id, *, notes="", status_name="", **_kw):
        if self.down:
            return "[주의] 레드마인에 닿지 않는다"
        if status_name:
            self._status[issue_id] = status_name
        if notes:                               # 상태가 먼저 오고 노트가 뒤따른다 — 한 줄로 모은다
            self.writes.append((issue_id, notes, self._status.pop(issue_id, "")))
        return "ok"


def ticket(task_id: str) -> str:
    return TB.render(TB.Child(f"{WORK}:r1:{task_id}", 1, f"task/{WORK}/base", "a" * 40, f"task/{WORK}/{task_id}",
                              (TB.Item("A1", TB.TYPES[0], "함수", ("pkg/a.py",), "add", "두 수를 더한다"),)))


def main() -> int:
    board = Board()
    with tempfile.TemporaryDirectory(prefix="ax-work-ticket-") as tmp, \
            patch.object(redmine, "get_issue", side_effect=board.get), \
            patch.object(redmine, "update_issue", side_effect=board.update), \
            patch("master.task_queue.gates.ServerContext._mount_gate", return_value=(None, "AXCluster")):
        client, master, requester, worker = _live_queue(Path(tmp))
        idx = _index(client)
        M = auth_headers(master)

        def add(task_id: str, issue: int, *, epoch: int = 1, host: str = "w1") -> None:
            path = Path(tmp) / "queue" / f"{task_id}.md"
            idx.works.setdefault(WORK, {"work_id": WORK, "project": "AXCluster", "merge_status": "open"})
            idx.tasks[task_id] = {"task_id": task_id, "work_id": WORK, "status": "claimed", "worker_id": host,
                                  "assignee": host, "epoch": epoch, "attempt_count": 1, "round": 1}
            idx.task_paths[task_id] = path
            board.body[issue] = ticket(task_id)
            got = client.post(f"/api/v1/tasks/{task_id}/ticket", headers=M, json={"ticket_id": issue})
            check(f"태스크 {task_id} 에 티켓을 잇는다 · 티켓에는 아직 쓰지 않는다",
                  got.status_code == 200 and got.json()["wrote"] == "", got.text)

        def grant(task_id: str, issue: int, *, epoch: int = 1, host: str = "w1", key: str = master, life: int = 60):
            return auth_headers(issue_work_ticket_grant(key, issue, host, task_id=task_id, epoch=epoch,
                                                        expires_at=int(time.time()) + life))

        def tool(name: str, headers, **args):
            def api(method, path, payload):
                res = client.request(method, path, headers=headers, json=payload)
                return {"status": res.status_code, **(res.json() if res.status_code != 401 else {})}
            return client_mcp.dispatch_tool(name, args, api=api)

        print("[읽기와 권한]")
        add("t1", ISSUE)
        H, base = grant("t1", ISSUE), f"/api/v1/work-tickets/{ISSUE}"
        got = tool("work_get_ticket", H, issue_id=ISSUE)
        check("배정된 티켓을 도구로 읽는다", got["status"] == 200 and "두 수를 더한다" in got["description"]
              and got["task_id"] == "t1" and got["last_feedback"] == "", str(got))
        board.body[ISSUE + 1] = ticket("t9")
        for why, method, path, headers, code in (
                ("다른 티켓", "GET", f"/api/v1/work-tickets/{ISSUE + 1}", H, 403),
                ("허용하지 않은 동작", "POST", base + "/note", H, 403),
                ("다른 표면", "POST", "/api/v1/redmine/note", H, 403),
                ("태스크 경로", "POST", "/api/v1/tasks/t1/ticket", H, 403),
                ("웨이파인더 경로", "GET", f"/api/v1/wayfinder/issue/{ISSUE}", H, 403),
                ("전체 맞춤", "POST", "/api/v1/work-tickets/sync", H, 403),
                ("워커 공용 토큰", "GET", base, auth_headers(worker), 403),
                ("서명 없는 전권 토큰", "GET", base, M, 403),
                ("다른 워커", "GET", base, grant("t1", ISSUE, host="w2"), 403),
                ("지난 배정", "GET", base, grant("t1", ISSUE, epoch=2), 403),
                ("없는 태스크", "GET", base, grant("t8", ISSUE), 403),
                ("위조한 서명", "GET", base, grant("t1", ISSUE, key=worker), 401)):
            got = client.request(method, path, headers=headers, json={} if method == "POST" else None)
            check(f"거절 {code}: {why}", got.status_code == code, f"{got.status_code} {got.text}")
        check("노드 권한으로는 작업 티켓을 읽지 못한다", client.get(base, headers=auth_headers(issue_node_ticket_grant(
            master, ISSUE, "w1", assignment_id="a" * 32, expires_at=int(time.time()) + 60))).status_code == 403)
        old = grant("t1", ISSUE, life=5)
        with patch("master.auth.time.time", return_value=time.time() + 60):
            check("만료된 권한은 거절한다", client.get(base, headers=old).status_code == 401)
        saved, board.body[ISSUE] = board.body[ISSUE], ticket("t9")
        check("표지의 태스크가 다르면 거절한다", client.get(base, headers=H).status_code == 403)
        board.body[ISSUE] = saved
        for bad in ({"worker": "w~1"}, {"task_id": ""}, {"epoch": 0}, {"expires_at": 1}, {"issue_id": 0}):
            args = {"issue_id": ISSUE, "worker": "w1", "task_id": "t1", "epoch": 1,
                    "expires_at": int(time.time()) + 60, **bad}
            try:
                issue_work_ticket_grant(master, args.pop("issue_id"), args.pop("worker"), **args)
                check(f"잘못된 발급을 거절한다 {bad}", False)
            except ValueError:
                check(f"잘못된 발급을 거절한다 {bad}", True)
        check("여기까지 티켓에 쓴 것이 없다", board.writes == [], str(board.writes))

        print("[착수와 커밋]")
        got = tool("work_start_ticket", H, issue_id=ISSUE)
        check("착수하면 「진행」으로 바꾸고 노트를 남긴다", got["status"] == 200 and board.writes[-1][2] == "진행"
              and "착수 — 워커 w1" in board.writes[-1][1], str(board.writes))
        tool("work_start_ticket", H, issue_id=ISSUE)
        check("같은 배정의 재착수는 다시 쓰지 않는다", len(board.writes) == 1)
        board.down = True
        sent = client.post("/api/v1/tasks/t1/submit", headers=M, json={
            "branch": "task/w/t1", "head_commit": "b" * 40, "self_check": {}, "epoch": 1, "worker_id": "w1"})
        got = client.post("/api/v1/tasks/t1/ticket", headers=M, json={}).json()
        check("Redmine 이 멈춰도 큐는 커밋으로 남고 못 썼다고 답한다",
              idx.tasks["t1"]["status"] == "submitted" and not got["ok"] and "닿지" in got["why"], sent.text)
        got = client.post("/api/v1/work-tickets/sync", headers=M, json={}).json()
        check("못 쓴 것이 남으면 맞춤이 실패를 말한다", not got["ok"] and "t1" in got["failed"], str(got))
        board.down = False
        got = client.post("/api/v1/work-tickets/sync", headers=M, json={}).json()
        check("다음 맞춤이 「해결」과 커밋을 쓴다", got["ok"] and got["wrote"] == {"t1": "done:1"}
              and board.writes[-1][2] == "해결" and "b" * 12 in board.writes[-1][1], str(got))
        got = client.post("/api/v1/work-tickets/sync", headers=M, json={}).json()
        check("맞은 뒤에는 다시 쓰지 않는다", got == {"ok": True, "wrote": {}, "failed": {}} and len(board.writes) == 2)
        check("커밋한 뒤에는 그 권한으로 읽지 못한다", client.get(base, headers=H).status_code == 403)

        print("[티켓대로는 할 수 없다]")
        add("t2", ISSUE + 2)
        add("t3", ISSUE + 3)
        H2, reason = grant("t2", ISSUE + 2), "항목 1: add 는 pkg/a.py 에 이미 있다\n인자 수가 다르다"
        check("빈 이유는 거절한다", client.post(f"/api/v1/work-tickets/{ISSUE + 2}/blocked", headers=H2,
                                      json={"reason": "  "}).status_code == 422)
        try:
            tool("work_report_blocked", H2, issue_id=ISSUE + 2, reason=" ")
            check("도구도 빈 이유를 보내지 않는다", False)
        except client_mcp.ClientError as e:
            check("도구도 빈 이유를 보내지 않는다", "비었다" in str(e))
        got = tool("work_report_blocked", H2, issue_id=ISSUE + 2, reason=reason)
        t2 = idx.tasks["t2"]
        check("그 태스크만 실패로 끝난다", got["status"] == 200 and t2["status"] == "failed"
              and idx.tasks["t3"]["status"] == "claimed" and idx.works[WORK]["merge_status"] == "open", str(got))
        check("티켓은 「검토」이고 노트에 이유 전문이 있다",
              board.writes[-1][0] == ISSUE + 2 and board.writes[-1][2] == "검토" and reason in board.writes[-1][1])
        check("큐에 사유가 남는다", t2["fail_detail"] == reason and "할 수 없다" in t2["fail_reason"])
        check("같은 보고를 두 번 받지 않는다", client.post(f"/api/v1/work-tickets/{ISSUE + 2}/blocked", headers=H2,
                                             json={"reason": "또"}).status_code == 403)

        print("[검사가 막은 뒤 다시]")
        long = "층2: 반환값이 다르다\n" + "가" * 900
        client.post("/api/v1/tasks/t3/submit-fail", headers=M, json={
            "reason": "revise", "detail": long, "epoch": 1, "worker_id": "w1", "result": "revise"})
        got = client.post("/api/v1/tasks/t3/ticket", headers=M, json={}).json()
        check("재시도 사유 전문이 티켓 노트로 간다 · 상태는 그대로", got["wrote"] == "revise:1"
              and long in board.writes[-1][1] and board.writes[-1][2] == "", str(got))
        idx.tasks["t3"].update(status="claimed", worker_id="w2", assignee="w2", epoch=2, attempt_count=2)
        H3 = grant("t3", ISSUE + 3, epoch=2, host="w2")
        check("다시 맡은 워커가 지난 사유 전문을 읽는다",
              tool("work_get_ticket", H3, issue_id=ISSUE + 3)["last_feedback"] == long)
        check("앞 배정의 권한은 끝났다", client.get(f"/api/v1/work-tickets/{ISSUE + 3}",
                                          headers=grant("t3", ISSUE + 3)).status_code == 403)
        got = client.post("/api/v1/tasks/t3/ticket", headers=M, json={"started": True}).json()
        check("마스터가 대신 착수를 적을 수 있다", got["wrote"] == "start:2" and board.writes[-1][2] == "진행", str(got))
        check("이미 이은 티켓을 다른 번호로 바꾸지 않는다", client.post(
            "/api/v1/tasks/t3/ticket", headers=M, json={"ticket_id": 7}).status_code == 409)
        check("요청자·워커 토큰으로는 잇지 못한다", all(client.post(
            "/api/v1/tasks/t3/ticket", headers=auth_headers(t), json={}).status_code == 403 for t in (requester, worker)))
        check("「완료」는 쓰지 않는다", all(s != "완료" for _, _, s in board.writes))
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_ticket_access: {PASS}/{PASS + len(FAIL)} 통과")
    return 1 if FAIL else 0


def _index(client):
    """앱이 쓰는 큐 상태 — 라우트 함수의 닫힌 변수에서 꺼낸다."""
    for route in client.app.app.routes:
        if getattr(route, "path", "") == "/api/v1/tasks/{task_id}/ticket":
            names = route.endpoint.__code__.co_freevars
            return route.endpoint.__closure__[names.index("ctx")].cell_contents.idx
    raise AssertionError("티켓 경로가 없다")


if __name__ == "__main__":
    raise SystemExit(main())
