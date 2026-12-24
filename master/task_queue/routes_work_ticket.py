"""분산 작업 하위 티켓의 서버 경로 (`#1386`).

워커는 배정된 티켓 한 장을 읽고, 착수를 알리고, 「이 티켓대로는 할 수 없다」를 보고한다. 마스터는 태스크에
티켓을 잇고 상태를 맞춘다.

    발행 신규 · 착수 진행 · 커밋 해결 · 할 수 없음 검토      (「완료」는 여기서 쓰지 않는다)

실행 상태의 기준은 큐다. 태스크의 지금 상태에서 티켓에 쓸 것 하나를 정하고, 썼으면 그 표를 태스크에 남긴다
(`ticket_synced`). Redmine 쓰기가 실패하면 표가 남지 않으므로 후속 타이머가 다시 쓴다. 사람이 티켓 상태를
바꿔도 되읽지 않는다.
"""

from __future__ import annotations

import threading

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from ..work.workmodel import REFUSED_REASON as REPORTED
from .gates import ServerContext
from .logic import cancel_task, submission, submit_fail
from .logic_persist import _save_task
from .models import TaskTicketReq, WorkTicketBlockedReq, WorkTicketStartReq, WorkTicketSyncReq
from .persistence import _read_md, _tq_log

STARTED, DONE, BLOCKED = "진행", "해결", "검토"
NOT_ALLOWED = "요청했으나 반영 안 됨"             # `redmine.update_issue` 의 문구 — 다시 써도 같은 답이다


class TicketDropReq(BaseModel):
    """`#1461` — 머지 전에 티켓 하나를 버린다. `project` 는 작업의 프로젝트와 같아야 한다."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    reason: str = ""


class TicketFinishReq(BaseModel):
    """`#1467` — 요청자가 적용한 티켓 작업의 마감. `project` 는 작업의 프로젝트와 같아야 한다."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    commit: str = ""                    # 메인 브랜치의 머지 커밋
    opinion: str = ""                   # 결과를 본 사용자의 말


_writing = threading.Lock()                     # 같은 노트를 두 번 쓰지 않게 티켓 쓰기를 한 줄로 세운다


def _said(ctx: ServerContext, task: dict, head: str, end: str = "") -> str:
    """태스크 파일에서 마지막 절의 전문을 읽는다. 레코드에는 앞부분만 남아 있다."""
    path = ctx.idx.task_paths.get(task["task_id"])
    text = (_read_md(path)[1] if path else "").rpartition(head)[2]
    return (text.rpartition(end)[0] if end else text).strip()


def _feedback(ctx: ServerContext, task: dict) -> str:
    return _said(ctx, task, "\n## feedback\n") or str(task.get("last_feedback") or "")


def _event(ctx: ServerContext, task: dict) -> tuple[str, str, str] | None:
    """태스크의 지금 상태 → (표, 티켓 상태, 노트). 티켓에 쓸 것이 없으면 None."""
    epoch, status = int(task.get("epoch") or 0), task.get("status")
    who = f"워커 {task.get('assignee') or '?'} · 시도 {task.get('attempt_count') or 0}"
    if status in ("submitted", "verified"):
        got = submission(ctx.idx, task["task_id"])
        at = f" · 브랜치 `{got['branch']}` · 커밋 `{got['head_commit'][:12]}`" if got.get("submitted") else ""
        return f"done:{epoch}", DONE, f"커밋했다 — {who}{at}"
    if status == "failed":
        why = _said(ctx, task, "\ndetail: ", "\nat: ") or str(task.get("fail_detail") or "")
        if task.get("fail_reason") == REPORTED:
            return f"blocked:{epoch}", BLOCKED, f"{REPORTED} — {who}\n\n{why}"
        return f"failed:{epoch}", "", f"실패로 끝났다 — {who}\n\n{task.get('fail_reason')}\n{why}"
    if status == "needs_revision":
        return f"revise:{epoch}", "", f"검사가 막아 다시 맡긴다 — {who}\n\n{_feedback(ctx, task)}"
    if status == "claimed" and int(task.get("ticket_started") or 0) == epoch:
        return f"start:{epoch}", STARTED, f"착수 — {who}"
    return None


def sync(ctx: ServerContext, task_id: str) -> dict:
    """티켓 하나를 큐에 맞춘다 → {ok, wrote, why}. 이미 썼으면 아무것도 하지 않는다."""
    from ..redmine import update_issue

    with _writing:
        with ctx.idx.lock:
            task = dict(ctx.idx.tasks.get(task_id) or {})
        ticket = int(task.get("ticket_id") or 0)
        event = _event(ctx, task) if ticket else None
        if event is None or event[0] == task.get("ticket_synced"):
            return {"ok": True, "wrote": "", "why": ""}
        key, status, note = event
        # 상태를 먼저, 노트를 나중에 쓴다. 한 번에 쓰면 Redmine 이 상태만 거절해도 노트가 남아, 다시 쓸 때마다 늘어난다
        said = update_issue(ticket, status_name=status) if status else ""
        if NOT_ALLOWED in said:
            _tq_log(f"[ticket] #{ticket} 「{status}」 로 바꾸지 못한다 — {said[:160]}", ctx.root)
            note, status, said = f"{note}\n\nRedmine 이 상태를 「{status}」 로 바꾸는 것을 받지 않았다.", "", ""
        if not said.startswith("[주의]"):
            said = update_issue(ticket, notes=note)
        if said.startswith("[주의]"):
            _tq_log(f"[ticket] #{ticket} ← {task_id} {key} 쓰지 못했다 — {said[:160]} · 후속 타이머가 다시 쓴다",
                    ctx.root)
            return {"ok": False, "wrote": "", "why": said}
        with ctx.idx.lock:
            if task_id in ctx.idx.tasks:
                ctx.idx.tasks[task_id]["ticket_synced"] = key
                _save_task(ctx.idx, task_id)
        _tq_log(f"[ticket] #{ticket} ← {task_id} {key}" + (f" 「{status}」" if status else ""), ctx.root)
        return {"ok": True, "wrote": key, "why": ""}


def _mark(ctx: ServerContext, task_id: str, **fields) -> None:
    with ctx.idx.lock:
        ctx.idx.tasks[task_id].update(fields)
        _save_task(ctx.idx, task_id)


def register(app: FastAPI, ctx: ServerContext) -> None:
    """워커의 경로 셋, 마스터의 경로 둘, 요청자도 쓰는 버리기와 마감을 선언한다."""

    @app.get("/api/v1/work-tickets/{issue_id}")
    def work_ticket_get_ep(request: Request, issue_id: int):
        task, issue = ctx.work_ticket(request, issue_id)
        # 노트를 아직 못 썼어도 다시 맡은 워커는 지난 시도의 사유를 본다
        again = _feedback(ctx, task) if task.get("last_result") == "revise" else ""
        _tq_log(f"[ticket] #{issue_id} 읽음 — {task['task_id']} @{task['worker_id']}", ctx.root)
        return {**issue, "task_id": task["task_id"], "attempt": task.get("attempt_count"), "last_feedback": again}

    @app.post("/api/v1/work-tickets/{issue_id}/start")
    def work_ticket_start_ep(request: Request, issue_id: int, req: WorkTicketStartReq):
        task, _ = ctx.work_ticket(request, issue_id)
        _mark(ctx, task["task_id"], ticket_started=int(task["epoch"]))
        return {"ok": True, "issue_id": issue_id, "ticket": sync(ctx, task["task_id"])}

    @app.post("/api/v1/work-tickets/{issue_id}/blocked")
    def work_ticket_blocked_ep(request: Request, issue_id: int, req: WorkTicketBlockedReq):
        reason = req.reason.strip()
        if not reason:
            raise HTTPException(422, "reason must not be blank")
        task, _ = ctx.work_ticket(request, issue_id)
        got = submit_fail(ctx.idx, task["task_id"], REPORTED, reason, epoch=int(task["epoch"]),
                          worker_id=task["worker_id"])
        if not got.get("ok"):
            raise HTTPException(409, got.get("error"))
        return {"ok": True, "issue_id": issue_id, "ticket": sync(ctx, task["task_id"])}

    @app.post("/api/v1/tasks/{task_id}/ticket")
    def task_ticket_ep(task_id: str, req: TaskTicketReq):
        task = ctx.idx.tasks.get(task_id)
        if not task:
            raise HTTPException(404, "task not found")
        bad = ctx._stamp_gate(req.project, work_id=task.get("work_id") or "")
        if bad:
            return bad
        have = int(task.get("ticket_id") or 0)
        if req.ticket_id is not None and have not in (0, req.ticket_id):
            raise HTTPException(409, f"task already has ticket #{have}")
        fields = {}
        if req.ticket_id is not None and not have:
            fields["ticket_id"] = req.ticket_id
        if req.started and task.get("status") == "claimed":
            fields["ticket_started"] = int(task.get("epoch") or 0)
        if fields:
            _mark(ctx, task_id, **fields)
        return sync(ctx, task_id)

    @app.post("/api/v1/tasks/{task_id}/ticket/drop")
    def task_ticket_drop_ep(task_id: str, req: TicketDropReq):
        """티켓으로 도는 태스크만 버린다. 골조 작업과 다른 프로젝트의 작업은 거절한다."""
        task = ctx.idx.tasks.get(task_id)
        if not task:
            raise HTTPException(404, "task not found")
        work = ctx.idx.works.get(task.get("work_id") or "") or {}
        if not req.project.strip() or req.project.strip() != work.get("project"):
            _tq_log(f"[ticket] {task_id} 버리기 거절 — 요청 {req.project!r} · 작업 {work.get('project')!r}", ctx.root)
            raise HTTPException(409, f"다른 프로젝트의 작업이다 — 요청 {req.project or '없음'} · 작업 {work.get('project') or '없음'}")
        if not work.get("tickets") or not task.get("ticket_id"):
            raise HTTPException(409, "티켓으로 도는 작업의 태스크가 아니다")
        if work.get("merge_status") == "merged":
            raise HTTPException(409, "이미 메인 브랜치에 적용한 작업이다")
        if not req.reason.strip():
            raise HTTPException(422, "reason must not be blank")
        # 인계 취소라야 작업 전체가 취소로 끝나지 않는다. 나머지 티켓은 그대로 머지할 수 있다
        got = cancel_task(ctx.idx, task_id, reason=req.reason, requester_handoff=True)
        _tq_log(f"[ticket] #{task['ticket_id']} 버림 — {task_id} · {req.reason[:160]}", ctx.root)
        return got

    @app.post("/api/v1/works/{work_id}/ticket/finish")
    def work_ticket_finish_ep(work_id: str, req: TicketFinishReq):
        """메인 브랜치에 실제로 올라간 티켓 작업만 마감한다."""
        from ..work import ticket_finish
        work = ctx.idx.works.get(work_id)
        if not work:
            raise HTTPException(404, "work not found")
        try:
            got = ticket_finish.finish(dict(work), project=req.project.strip(), commit=req.commit.strip(), opinion=req.opinion)
        except ticket_finish.CloseError as e:
            _tq_log(f"[ticket] {work_id} 마감 거절 — {str(e)[:300]}", ctx.root)
            raise HTTPException(409, str(e)) from e
        _tq_log(f"[ticket] {work_id} 마감 #{got['issue_id']}" + (" (이미 적음)" if got["already"] else ""), ctx.root)
        return got

    @app.post("/api/v1/work-tickets/sync")
    def work_ticket_sync_ep(req: WorkTicketSyncReq):
        with ctx.idx.lock:
            ids = [i for i, t in ctx.idx.tasks.items() if t.get("ticket_id")
                   and not ctx._stamp_gate(req.project, work_id=t.get("work_id") or "")]
        got = {i: sync(ctx, i) for i in ids}
        return {"ok": all(g["ok"] for g in got.values()), "wrote": {i: g["wrote"] for i, g in got.items() if g["wrote"]},
                "failed": {i: g["why"] for i, g in got.items() if not g["ok"]}}
