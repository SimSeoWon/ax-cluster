"""Wayfinder node ticket routes for the task queue HTTP server (`#1222`).

Workers holding a node ticket read their issue, leave notes, start the
assigned child branch and submit the result. Methods, paths, request models,
responses and status codes are those of the routes formerly declared in
`server.py`; only the registration point moved (`#1218` D2).
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request

from .gates import ServerContext
from .models import NodeTicketNoteReq, NodeTicketStartReq, NodeTicketSubmitReq


def register(app: FastAPI, ctx: ServerContext) -> None:
    """Declare the four node ticket routes on `app`."""
    @app.get("/api/v1/wayfinder/issue/{issue_id}")
    def node_ticket_get_ep(request: Request, issue_id: int):
        with ctx.node_ticket(request, issue_id) as (_, _, issue):
            # `#1133` — 플랜 대상 파일의 확정 H(사실 기록). 조회 실패는 응답을 막지 않는다
            from .. import health_warnings
            return {**issue, **health_warnings.ticket_warnings(issue.get("description") or "")}

    @app.post("/api/v1/wayfinder/issue/{issue_id}/note")
    def node_ticket_note_ep(request: Request, issue_id: int, req: NodeTicketNoteReq):
        from ..redmine import update_issue

        notes = req.notes.strip()
        if not notes:
            raise HTTPException(422, "notes must not be blank")
        with ctx.node_ticket(request, issue_id) as (_, assignment, _):
            worker = assignment["worker"]
            result = update_issue(issue_id, notes=f"[Wayfinder worker: {worker}]\n{notes}")
            if result.startswith("[주의]"):
                raise HTTPException(502, "node ticket note update failed")
            return {"ok": True, "issue_id": issue_id, "worker": worker}

    # `#1050` T2 — 현재 배정의 원격 착수·결과 제출. 작성 계열은 발주 기록(배정의 family), 범위는 Gitea 에서
    # 서버가 직접 구한다(`#933` 과 같은 이유 — 보고된 해시를 믿지 않는다). 둘 다 노드 잠금 안에서 쓴다.
    @app.post("/api/v1/wayfinder/issue/{issue_id}/start")
    def node_ticket_start_ep(request: Request, issue_id: int, req: NodeTicketStartReq):
        from .. import issue_lock, wayfinder_dispatch
        from ..redmine import update_issue

        with ctx.node_ticket(request, issue_id) as (lock_root, assignment, issue):
            if assignment.get("start_rev"):
                return {"ok": True, "already": True, "issue_id": issue_id, "branch": assignment["branch"],
                        "start_rev": assignment["start_rev"], "family": assignment.get("family", "")}
            problem = wayfinder_dispatch.plan_problem(issue, rework=bool(assignment.get("rework")))
            if problem:
                raise HTTPException(409, f"approved plan required: {problem}")
            if assignment.get("family") not in issue_lock.NODE_FAMILIES:
                raise HTTPException(409, "assignment has no conductor family")
            # `#1068` — 자식 브랜치와 기준은 발주 때 서버가 Root tip 에서 만들어 배정에 실어 둔다. 여기서는
            #    그 값이 저장소에 실제로 있는지만 확인한다(main 기준·옛 브랜치 이어쓰기는 폐기).
            branch, start_rev = assignment.get("child_branch") or "", assignment.get("child_base") or ""
            if not branch or not start_rev:
                raise HTTPException(409, "assignment has no child branch — dispatch must create it from the Root branch")
            git, _ = ctx.node_git(assignment["root_id"])
            rc, tip = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
            if rc != 0:
                raise HTTPException(409, f"child branch {branch} is missing")
            rc, _ = git("merge-base", "--is-ancestor", start_rev, tip.strip())
            if rc != 0:
                raise HTTPException(409, "child branch does not contain its recorded base")
            result = update_issue(issue_id, notes=(
                f"웨이파인더 원격 착수 — 워커 {assignment['worker']} · 배정 {assignment['assignment_id']} · "
                f"작성 계열 {assignment['family']} · 기준 `{start_rev[:12]}` · 브랜치 `{branch}`"))
            if result.startswith("[주의]"):
                raise HTTPException(502, "node ticket note update failed")
            got = issue_lock.start_node_work(lock_root, issue_id, assignment_id=assignment["assignment_id"],
                                             worker=assignment["worker"], start_rev=start_rev, branch=branch)
            if not got["ok"]:
                raise HTTPException(409, got["why"])
            rec = got["record"]
            return {"ok": True, "already": got["already"], "issue_id": issue_id, "branch": rec["branch"],
                    "start_rev": rec["start_rev"], "family": rec["family"]}

    @app.post("/api/v1/wayfinder/issue/{issue_id}/submit")
    def node_ticket_submit_ep(request: Request, issue_id: int, req: NodeTicketSubmitReq):
        from .. import issue_lock, issue_span
        from ..redmine import update_issue

        summary = req.summary.strip()
        if not summary:
            raise HTTPException(422, "summary must not be blank")
        with ctx.node_ticket(request, issue_id) as (lock_root, assignment, _):
            if not assignment.get("start_rev"):
                raise HTTPException(409, "node work has not been started")
            git, _ = ctx.node_git(assignment["root_id"])
            branch = assignment["branch"]
            rc, end = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
            end = end.strip().lower()
            if rc != 0 or len(end) != 40:
                raise HTTPException(409, f"branch {branch} is not pushed")
            try:
                span = issue_span.verify_span(git, base=assignment["start_rev"], end=end, branch=branch)
            except issue_span.SpanError as error:
                raise HTTPException(409 if error.kind == "mismatch" else 502, f"node range rejected: {error.why}")
            commits = "\n".join(f"- `{h[:12]}` {s}" for h, s in zip(span["hashes"], span["subjects"]))
            result = update_issue(issue_id, notes=(
                f"웨이파인더 결과 제출 — 워커 {assignment['worker']} · 배정 {assignment['assignment_id']} · "
                f"작성 계열 {assignment['family']} · 범위 `{assignment['start_rev'][:12]}..{end[:12]}` "
                f"(커밋 {len(span['hashes'])}건) · 브랜치 `{branch}`\n{commits}\n\n검증 요약(워커):\n{summary}"))
            if result.startswith("[주의]"):
                raise HTTPException(502, "node ticket note update failed")
            got = issue_lock.submit_node_result(
                lock_root, issue_id, assignment_id=assignment["assignment_id"], worker=assignment["worker"],
                end=end, hashes=span["hashes"], subjects=span["subjects"], summary=summary)
            if not got["ok"]:
                raise HTTPException(409, got["why"])
            return {"ok": True, "issue_id": issue_id, "branch": branch, "base": assignment["start_rev"],
                    "end": end, "hashes": span["hashes"], "family": assignment["family"]}
