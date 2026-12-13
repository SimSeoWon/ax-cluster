"""Core task queue routes for the HTTP server (`#1229`).

Liveness and health, task registration, claim, heartbeat, submission,
verification, lookup, listing, status, cancel and reverify, queue reset, and
worker poll, directives and listing. Methods, paths, request models, responses
and status codes are those of the routes formerly declared in `server.py`;
only the registration point moved (`#1218` D2).
"""

from fastapi import FastAPI, HTTPException

from .gates import ServerContext
from .logic import (
    admin_reset, cancel_task, claim_task, heartbeat, poll_worker,
    push_worker_directive, register_task, reverify_task, submission,
    submit_fail, submit_result, verify_task,
)
from .models import (
    AdminResetReq, CancelReq, ClaimReq, DirectiveReq, HeartbeatReq, SubmitFailReq,
    SubmitReq, TaskRegisterReq, VerifyReq, WorkerPollReq,
)
from .persistence import _tasks_snapshot


def register(app: FastAPI, ctx: ServerContext) -> None:
    """Declare the eighteen core task queue routes on `app`."""
    # 옮겨 온 본문이 글자 그대로 쓰는 이름 — 큐 색인(#1229)
    idx = ctx.idx

    @app.get("/livez")
    def livez():
        """인증 없이 열린 유일한 경로. 살아 있다는 것 외에는 아무것도 알려주지 않는다."""
        return {"ok": True}

    @app.get("/api/v1/health")
    def health():
        return {"ok": True, "service": "task_queue", "works": len(idx.works), "tasks": len(idx.tasks)}

    @app.post("/api/v1/tasks")
    def register_task_ep(req: TaskRegisterReq):
        result = register_task(idx,
            work_id=req.work_id, type=req.type, task_data=req.task_data,
            base_commit=req.base_commit, target_file=req.target_file,
            header_file=req.header_file, depends_on=req.depends_on,
            target_files=req.target_files,           # `#719`
            hierarchy_level=req.hierarchy_level, priority=req.priority,
            stem=req.stem, origin=req.origin, parent_attempt=req.parent_attempt,
            requires=req.requires)
        if not result.get("ok"):
            raise HTTPException(400, result.get("error", "register failed"))
        return result

    @app.post("/api/v1/tasks/claim")
    def claim_ep(req: ClaimReq):
        # [중요] **워커는 자기 프로젝트의 태스크만 집는다** (`#248`). 태그가 마운트와 다르면
        #    거부하고, 통과하면 그 프로젝트로 후보를 거른다 — 한 기계에 두 프로젝트의
        #    claimer 가 돌아도 남의 태스크를 집지 않는 근거가 여기다.
        # [주의] 태그를 안 보내는 기존 claimer 는 **마운트로 해석된다**(하위 호환) — 스탬프가
        #    없는 옛 work 는 계속 후보다(`_paths_for` 와 같은 호환 규칙).
        bad, project = ctx._mount_gate(req.project, require=True)
        if bad:
            return bad
        eff_project = (req.project or "").strip() or project
        t = claim_task(idx, req.worker_id, verify_capable=req.verify_capable,
                       capabilities=req.capabilities, types=req.types,
                       project=eff_project, work_id=req.work_id)
        if t is None:
            raise HTTPException(204, "no available task")
        return t

    @app.post("/api/v1/tasks/{task_id}/heartbeat")
    def heartbeat_ep(task_id: str, req: HeartbeatReq):
        r = heartbeat(idx, task_id, req.worker_id, note=req.note)
        if not r.get("ok"):
            raise HTTPException(r.get("code", 409), r.get("error", "heartbeat failed"))
        return r

    @app.post("/api/v1/tasks/{task_id}/submit")
    def submit_ep(task_id: str, req: SubmitReq):
        r = submit_result(idx, task_id,
            branch=req.branch, head_commit=req.head_commit,
            self_check=req.self_check, escalation_questions=req.escalation_questions,
            metrics=req.metrics, epoch=req.epoch, worker_id=req.worker_id)
        if not r.get("ok"):
            raise HTTPException(409, r.get("error"))
        return r

    @app.post("/api/v1/tasks/{task_id}/submit-fail")
    def submit_fail_ep(task_id: str, req: SubmitFailReq):
        r = submit_fail(idx, task_id, req.reason, req.detail,
                        epoch=req.epoch, worker_id=req.worker_id,
                        result=req.result, new_base_commit=req.new_base_commit,
                        infra_undecided=req.infra_undecided)
        if not r.get("ok"):
            raise HTTPException(409, r.get("error"))
        return r

    @app.post("/api/v1/tasks/{task_id}/verify")
    def verify_ep(task_id: str, req: VerifyReq):
        r = verify_task(idx, task_id, passed=req.passed, feedback=req.feedback,
                        result=req.result, new_base_commit=req.new_base_commit,
                        verify_epoch=req.verify_epoch)
        if not r.get("ok"):
            raise HTTPException(409, r.get("error"))
        return r

    @app.get("/api/v1/tasks/{task_id}/submission")
    def get_task_submission_ep(task_id: str):
        """제출된 사실(`head_commit`·`self_check`) 읽기 — `#857` T4. 판정하지 않는다."""
        out = submission(idx, task_id)
        if not out.get("ok") and out.get("error") == "task not found":
            raise HTTPException(404, "task not found")
        return out

    @app.get("/api/v1/tasks/{task_id}")
    def get_task_ep(task_id: str):
        t = idx.tasks.get(task_id)
        if not t:
            raise HTTPException(404, "task not found")
        return t

    @app.get("/api/v1/tasks")
    def list_tasks_ep(status: str = "", work_id: str = "", limit: int = 200,
                      project: str = ""):
        tasks = _tasks_snapshot(idx)
        # [중요] 프로젝트 필터 (`#257` · 정책 `TAG`) — task 는 스탬프를 갖지 않으므로
        #    **그 task 가 속한 work 의 스탬프**로 판정한다. 스탬프 없는 옛 work 는 남긴다.
        want = (project or "").strip()
        if want:
            def _wp(t):
                return ((idx.works.get(t.get("work_id") or "") or {}).get("project") or "").strip()
            tasks = [t for t in tasks if not _wp(t) or _wp(t) == want]
        if status:
            tasks = [t for t in tasks if t.get("status") == status]
        if work_id:
            tasks = [t for t in tasks if t.get("work_id") == work_id]
        tasks.sort(key=lambda t: (t.get("work_id", ""), int(t.get("hierarchy_level", 0)), t.get("created", "")))
        return tasks[:limit]

    @app.get("/api/v1/status")
    def status_ep():
        out: dict[str, int] = {}
        for t in _tasks_snapshot(idx):
            s = t.get("status", "unknown")
            out[s] = out.get(s, 0) + 1
        body = {"tasks_by_status": out, "works": len(idx.works), "tasks": len(idx.tasks)}
        # [중요] **「왜 아무것도 안 도나」를 여기서 말한다** (사용자 지시 2026-09-01).
        #    자동 파견이 세션 한도로 멈추면 그 사실은 마스터 로컬 파일에만 있었고, 요청자
        #    (`.33`)의 세션 시작 훅은 큐만 읽으므로 *"태스크 claimed 4"* 까지만 말했다 —
        #    사람이 한도 때문인지 고장인지 구분할 수 없었다(오늘 이틀을 잃은 것과 같은 모양).
        #    [주의] 상태 표면이므로 **없으면 조용히 비운다** — 여기서 실패해도 큐는 답해야 한다.
        try:
            from ..work.autodispatch import hold_active, hold_state   # noqa: PLC0415
            st = hold_state()
            if st:
                blocked, line = hold_active()
                body["dispatch_hold"] = {
                    "state": str(st.get("state") or ""), "blocked": bool(blocked),
                    "until": st.get("until_str") or "", "work_id": st.get("work_id") or "",
                    "project": st.get("project") or "",
                    "reason": str(st.get("reason") or "")[:300], "line": line}
        except Exception:                                             # noqa: BLE001,S110
            pass
        return body

    @app.post("/api/v1/tasks/{task_id}/cancel")
    def cancel_ep(task_id: str, req: CancelReq | None = None):
        # [중요] 본문은 **선택**이다 — 종전 호출자(본문 없이 POST)를 그대로 받는다.
        #    새 필드 `no_work` 가 「취소」와 「할 일 없음(골조가 완성본)」을 가른다.
        r = cancel_task(idx, task_id,
                        reason=(req.reason if req else ""),
                        no_work=bool(req.no_work) if req else False,
                        requester_handoff=bool(req.requester_handoff) if req else False)
        if not r.get("ok"):
            # [주의] 플래그 충돌(`no_work`+`requester_handoff`, `#757`)은 「없는 조각」이 아니다
            raise HTTPException(400 if r.get("reason") == "conflicting_flags" else 404,
                                r.get("error"))
        return r

    @app.post("/api/v1/tasks/{task_id}/reverify")
    def reverify_ep(task_id: str):
        """failed → submitted flip. verify-loop 가 다음 사이클에 재검증."""
        r = reverify_task(idx, task_id)
        if not r.get("ok"):
            raise HTTPException(409, r.get("error"))
        return r

    @app.post("/api/v1/admin/reset")
    def admin_reset_ep(req: AdminResetReq):
        return admin_reset(idx, purge=req.purge, cleanup_branches=req.cleanup_branches)

    @app.post("/api/v1/workers/{worker_id}/poll")
    def worker_poll_ep(worker_id: str, req: WorkerPollReq):
        # URL path 의 worker_id 가 권위 — body 의 worker_id 는 검증용
        if req.worker_id and req.worker_id != worker_id:
            raise HTTPException(400, "worker_id mismatch (path vs body)")
        bad, _ = ctx._mount_gate(req.project, require=True)          # claim 과 같은 파견 축이다 (`#248`)
        if bad:
            return bad
        r = poll_worker(idx, worker_id)
        if not r.get("ok"):
            raise HTTPException(400, r.get("error", "poll failed"))
        return r

    @app.post("/api/v1/admin/workers/{worker_id}/directive")
    def push_directive_ep(worker_id: str, req: DirectiveReq):
        r = push_worker_directive(idx, worker_id, req.directive)
        if not r.get("ok"):
            # `#344` — 도는 조각이 없는 것은 형식 오류(400)가 아니라 상태 충돌(409)이다
            raise HTTPException(409 if r.get("reason") == "no_running_task" else 400,
                                r.get("error", "directive failed"))
        return r

    @app.get("/api/v1/admin/workers")
    def list_workers_ep():
        with idx.lock:
            # 최근 접촉 워커 (last_seen / 큐 잔여) + 현재 lease 보유 워커
            seen_ids = set(idx.worker_last_seen.keys()) | set(idx.worker_directives.keys())
            for t in idx.tasks.values():
                wid = t.get("worker_id")
                if wid:
                    seen_ids.add(wid)
            rows = []
            for wid in sorted(seen_ids):
                active_tasks = [t["task_id"] for t in idx.tasks.values()
                                if t.get("worker_id") == wid and t.get("status") == "claimed"]
                rows.append({
                    "worker_id": wid,
                    "last_seen": idx.worker_last_seen.get(wid),
                    "directives_pending": list(idx.worker_directives.get(wid) or []),
                    "active_tasks": active_tasks,
                    # PLAN §5.2-C — 마지막 claim 때 신고한 능력. "왜 이 잡을 아무도 안 집나"
                    # 를 진단하는 첫 단서다 (능력 미달 skip 은 로그에만 남는다).
                    "capabilities": idx.worker_capabilities.get(wid, []),
                })
            return {"workers": rows, "count": len(rows)}
