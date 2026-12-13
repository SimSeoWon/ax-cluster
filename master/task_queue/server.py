"""AX 작업 큐와 요청자 API를 제공한다.

HTTP 모드는 작업 큐, 프로젝트 도구 대행, 리뷰·플랜·건강도 번호의 `/fixes`를 제공한다.
MCP stdio 모드는 큐 도구를 제공하고, CLI에는 큐 상태·작업 목록 조회도 있다.
"""
import sys
import json
import threading
from pathlib import Path

from .models import (
    _VALID_DIRECTIVES, TaskRegisterReq,
    ClaimReq, HeartbeatReq, SubmitReq, SubmitFailReq, VerifyReq, CancelReq,
    AdminResetReq,
    WorkerPollReq, DirectiveReq,
    AliasReq, NotAClassReq,
)
from .persistence import (
    TaskIndex, _project_root, _tasks_dir, _tq_log,
    _bootstrap_log_rotation, _tasks_snapshot
)
from .logic import (
    register_task, claim_task, heartbeat, poll_worker,
    submit_result, submit_fail, verify_task, cancel_task, admin_reset,
    push_worker_directive, recover_stuck_works, reverify_task,
    submission,
)
from ..auth import BearerAuthMiddleware, auth_headers, load_token
from .reclaim import _verify_loop, _reclaim_loop

from .ontology_proxy import (
    ProjectReq, CreateDomainReq, EditItemReq, RemoveItemReq, LockItemReq,
    DomainReq, UnassignedReq, SyncReq, ResolveTermsReq,
    RequiredDomainReq, EditDomainFieldReq, RemoveLogTagReq, SetLogTagReq,
    RenameDomainReq, RenameClassReq,
)



# ─────────────────────────────────────────
# HTTP 서버 (--serve)
# ─────────────────────────────────────────

def _run_http_server(root: Path, port: int, host: str, lease_seconds: int = 1200):
    from fastapi import FastAPI, HTTPException, Request
    import uvicorn

    from .gates import ServerContext

    # 데몬 부팅 — 기존 동일-날짜 로그가 있으면 _N 접미사로 백업 후 새 파일 생성
    _bootstrap_log_rotation(root)

    app = FastAPI(title="task_queue")

    # [중요] 인증 (PLAN §9.5.6). 토큰이 없으면 여기서 예외가 나고 데몬이 뜨지 않는다.
    #    `/api/v1/health` 는 work/task 개수를 드러내므로 **인증 뒤에** 둔다.
    _auth_token = load_token()

    @app.get("/livez")
    def livez():
        """인증 없이 열린 유일한 경로. 살아 있다는 것 외에는 아무것도 알려주지 않는다."""
        return {"ok": True}

    idx = TaskIndex(root)
    idx.rebuild()
    ctx = ServerContext(root, idx)
    _tq_log(f"[serve] starting on {host}:{port}, root={root}, indexed works={len(idx.works)} tasks={len(idx.tasks)}", root)

    # 부팅 시 stuck work 자동 복구 — 이전 버전이 failed task 때문에 ready_for_review 로
    # flip 못했던 work 들을 새 terminal-카운트 로직으로 회복. 1회성, lock 안에서 빠르게.
    recovered = recover_stuck_works(idx)
    if recovered:
        _tq_log(f"[boot-recover] {len(recovered)}개 stuck work 자동 복구 트리거: {recovered}", root)

    stop_event = threading.Event()
    reclaim_thread = threading.Thread(
        target=_reclaim_loop, args=(idx, lease_seconds, 30, stop_event), daemon=True
    )
    reclaim_thread.start()
    # 자동 verify 데몬 — submitted 가 쌓이면 30초마다 master_orch --verify-all 호출
    verify_thread = threading.Thread(
        target=_verify_loop, args=(idx, 30, stop_event), daemon=True
    )
    verify_thread.start()

    @app.get("/api/v1/health")
    def health():
        return {"ok": True, "service": "task_queue", "works": len(idx.works), "tasks": len(idx.tasks)}

    # `#1227` — works·history·usage·signals 라우트 12개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_works
    routes_works.register(app, ctx)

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

    # `#1225` — redmine 대행 라우트 11개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_redmine
    routes_redmine.register(app, ctx)

    # `#1222` — 웨이파인더 노드 티켓 라우트 4개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_wayfinder
    routes_wayfinder.register(app, ctx)

    # `#1226` — 일감 흐름·플랜·인터뷰 대행 라우트 15개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_issue_plan
    routes_issue_plan.register(app, ctx)

    @app.post("/api/v1/ontology/create-domain")
    def create_domain_ep(req: CreateDomainReq):
        return ctx._ontology_proxy(req, "create-domain")

    @app.post("/api/v1/ontology/edit-item")
    def edit_ontology_item_ep(req: EditItemReq):
        return ctx._ontology_proxy(req, "edit-item")

    @app.post("/api/v1/ontology/remove-item")
    def remove_ontology_item_ep(req: RemoveItemReq):
        return ctx._ontology_proxy(req, "remove-item")

    @app.post("/api/v1/ontology/lock-item")
    def lock_ontology_item_ep(req: LockItemReq):
        return ctx._ontology_proxy(req, "lock-item")

    @app.post("/api/v1/ontology/list-locked")
    def list_locked_ep(req: DomainReq):
        return ctx._ontology_proxy(req, "list-locked")

    @app.post("/api/v1/ontology/unassigned-classes")
    def unassigned_classes_ep(req: UnassignedReq):
        return ctx._ontology_proxy(req, "unassigned-classes")

    @app.post("/api/v1/ontology/sync")
    def sync_ontology_ep(req: SyncReq):
        return ctx._ontology_proxy(req, "sync")

    @app.post("/api/v1/workshops/list")
    def list_workshops_ep(req: ProjectReq):
        return ctx._workshops_proxy(req, check=False)

    @app.post("/api/v1/workshops/check-clean")
    def check_workshops_clean_ep(req: ProjectReq):
        return ctx._workshops_proxy(req, check=True)

    @app.post("/api/v1/thesaurus/resolve")
    def resolve_terms_ep(req: ResolveTermsReq):
        return ctx._ontology_proxy(req, "resolve-terms")

    @app.post("/api/v1/ontology/edit-domain-field")
    def edit_domain_field_ep(req: EditDomainFieldReq):
        return ctx._ontology_proxy(req, "edit-domain-field")

    @app.post("/api/v1/ontology/list-log-tags")
    def list_log_tags_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "list-log-tags")

    @app.post("/api/v1/ontology/set-log-tag")
    def set_log_tag_ep(req: SetLogTagReq):
        return ctx._ontology_proxy(req, "set-log-tag")

    @app.post("/api/v1/ontology/remove-log-tag")
    def remove_log_tag_ep(req: RemoveLogTagReq):
        return ctx._ontology_proxy(req, "remove-log-tag")

    @app.post("/api/v1/ontology/staging-begin")
    def staging_begin_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "staging-begin")

    @app.post("/api/v1/ontology/staging-commit")
    def staging_commit_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "staging-commit")

    @app.post("/api/v1/ontology/staging-discard")
    def staging_discard_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "staging-discard")

    @app.post("/api/v1/ontology/staging-status")
    def staging_status_ep(req: DomainReq):
        return ctx._ontology_proxy(req, "staging-status")

    @app.post("/api/v1/ontology/rename-domain")
    def rename_domain_ep(req: RenameDomainReq):
        return ctx._ontology_proxy(req, "rename-domain")

    @app.post("/api/v1/ontology/rename-class")
    def rename_class_ep(req: RenameClassReq):
        return ctx._ontology_proxy(req, "rename-class")

    @app.post("/api/v1/thesaurus/alias")
    def thesaurus_alias_ep(req: AliasReq):
        """사용자가 확인해 준 별칭을 등록한다 — 요청자(`.33`) 대행 (2026-08-20).

        [중요] **판정을 여기서 다시 하지 않는다.** 범용어 가드(#213)는
        `thesaurus.register` 안에 있고, 두 벌이 되면 다음에 갈라진다 —
        `redmine/note`·`signals` 와 같은 얇은 대행이다.
        [주의] 거부도 **200 + ok:false** 로 말한다. 조용히 무시하면 사용자는 등록된 줄 안다.
        """
        from ..context_search import thesaurus as th
        from ..projects.config import ConfigError
        bad, _ = ctx._mount_gate(req.project, require=True)     # 태그 없음도 거절 (사용자 2026-08-22)
        if bad:
            _tq_log(f"[thesaurus] 거부 — {bad['status']}", root)
            return {**bad, "class": req.class_name, "term": req.term}
        try:
            paths = ctx._mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[thesaurus] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "class": req.class_name, "term": req.term, "project": req.project}
        # 별칭은 라이브 패키지를 직접 쓰므로 세션 교체로 유실되지 않게 먼저 거절한다.
        from ..ontology import staging
        try:
            sessions = staging.status(paths).get("sessions")
        except Exception as e:
            return {"ok": False, "status": "session_check_failed", "reason": str(e),
                    "project": paths.name}
        if sessions:
            return {"ok": False, "status": "editing_session_active",
                    "reason": "편집 세션이 있다 — commit/discard 후 별칭을 등록할 것",
                    "project": paths.name}
        status = th.register(paths, req.class_name, req.term)
        ok = status.startswith("added") or status == "noop"
        _tq_log(f"[thesaurus] alias {req.class_name} ← '{req.term}' "
                f"→ {status.split(':')[0]} ({paths.name})", root)
        return {"ok": ok, "status": status, "class": req.class_name,
                "term": req.term, "project": paths.name}

    @app.post("/api/v1/thesaurus/not-a-class")
    def thesaurus_not_a_class_ep(req: NotAClassReq):
        """`그건 클래스가 아니다` 를 기억한다 — 다음부터 묻지 않는다."""
        from ..context_search import thesaurus as th
        from ..projects.config import ConfigError
        bad, _ = ctx._mount_gate(req.project, require=True)     # 태그 없음도 거절 (사용자 2026-08-22)
        if bad:
            _tq_log(f"[thesaurus] 거부 — {bad['status']}", root)
            return {**bad, "term": req.term}
        try:
            paths = ctx._mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[thesaurus] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "term": req.term, "project": req.project}
        status = th.ignore(paths, req.term)
        _tq_log(f"[thesaurus] not-a-class '{req.term}' → {status} ({paths.name})", root)
        return {"ok": status != "not_found", "status": status,
                "term": req.term, "project": paths.name}

    # `#1223` — fixes·anti_patterns·recipes 라우트 8개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_fixes
    routes_fixes.register(app, ctx)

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

    print(f"task_queue serving at http://{host}:{port} (root={root})")
    try:
        # [중요] 라우트를 전부 등록한 **뒤** 감싼다.
        # 역할 스코프 토큰 (소 3.8.2) — requester 토큰 파일이 있으면 그 스코프의 경로가
        # 열린다. 없으면 닫힌 것이다(fail-closed) — 서비스는 그대로 뜬다(뷰 토큰과 같은 결).
        from ..auth import REQUESTER_SCOPE, WORKER_SCOPE, load_role_token
        _scoped = []
        for _role, _scope in (("requester", REQUESTER_SCOPE), ("worker", WORKER_SCOPE)):
            _tok = load_role_token(_role)
            if _tok:
                _scoped.append((_tok, _scope))
        uvicorn.run(BearerAuthMiddleware(app, _auth_token, scoped=tuple(_scoped), node_ticket_grants=True),
                    host=host, port=port, log_level="info")
    finally:
        stop_event.set()


# ─────────────────────────────────────────
# CLI
# ─────────────────────────────────────────

def _cli_status(root: Path):
    idx = TaskIndex(root)
    idx.rebuild()
    print(f"Root: {root}")
    print(f"Works: {len(idx.works)}, Tasks: {len(idx.tasks)}")
    by_status: dict[str, int] = {}
    for t in idx.tasks.values():
        s = t.get("status", "unknown")
        by_status[s] = by_status.get(s, 0) + 1
    for s in ("pending", "claimed", "submitted", "verified", "failed",
              "awaiting_dependency", "cancelled", "stuck"):
        print(f"  {s:24s}: {by_status.get(s, 0)}")


def _cli_reset(root: Path, purge: bool = False, port: int = 8101, cleanup_branches: bool = False):
    """task_queue 비우기 + (선택) feature/worker 브랜치 삭제. 데몬 떠있으면 HTTP, 아니면 직접."""
    payload = {"purge": purge, "cleanup_branches": cleanup_branches}
    try:
        import urllib.request as _ur
        body = json.dumps(payload).encode("utf-8")
        req = _ur.Request(f"http://localhost:{port}/api/v1/admin/reset",
                          data=body, headers={"Content-Type": "application/json", **auth_headers()},
                          method="POST")
        with _ur.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            print(f"[via daemon @{port}] {json.dumps(result, ensure_ascii=False, indent=2)}")
            return
    except Exception:
        pass
    print(f"[direct] daemon not responding on :{port}, performing file ops directly")
    idx = TaskIndex(root)
    idx.rebuild()
    result = admin_reset(idx, purge=purge, cleanup_branches=cleanup_branches)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _cli_reverify(root: Path, task_id: str, port: int = 8101):
    """failed → submitted flip. 데몬 떠있으면 HTTP, 아니면 직접 디스크."""
    try:
        import urllib.request as _ur
        body = json.dumps({}).encode("utf-8")
        req = _ur.Request(f"http://localhost:{port}/api/v1/tasks/{task_id}/reverify",
                          data=body, headers={"Content-Type": "application/json", **auth_headers()},
                          method="POST")
        with _ur.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            print(f"[via daemon @{port}] {json.dumps(result, ensure_ascii=False, indent=2)}")
            return
    except Exception:
        pass
    print(f"[direct] daemon not responding on :{port}, performing file ops directly")
    idx = TaskIndex(root)
    idx.rebuild()
    result = reverify_task(idx, task_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _cli_send_directive(worker_id: str, directive: str, port: int = 8101):
    """관리자 → 데몬 → 워커 directive push. 데몬 떠있어야 함 (in-memory 큐)."""
    if directive not in _VALID_DIRECTIVES:
        print(f"invalid directive: {directive} (allowed: {','.join(_VALID_DIRECTIVES)})")
        sys.exit(2)
    try:
        import urllib.request as _ur
        body = json.dumps({"directive": directive}).encode("utf-8")
        req = _ur.Request(f"http://localhost:{port}/api/v1/admin/workers/{worker_id}/directive",
                          data=body, headers={"Content-Type": "application/json", **auth_headers()},
                          method="POST")
        with _ur.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as e:
        print(f"daemon not responding on :{port} or push failed: {e}")
        print("note: directive 큐는 in-memory 라 데몬 떠있어야 동작함 · "
              "그 워커에 도는 조각이 없으면 409 로 거절된다(#344)")
        sys.exit(1)


def _cli_list_workers(port: int = 8101):
    try:
        import urllib.request as _ur
        _req = _ur.Request(f"http://localhost:{port}/api/v1/admin/workers",
                           headers=auth_headers())
        with _ur.urlopen(_req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        rows = result.get("workers") or []
        if not rows:
            print("(no known workers)")
            return
        print(f"{'worker_id':<32s} {'last_seen':<26s} {'active':<10s} pending")
        for r in rows:
            print(f"{r['worker_id']:<32s} {(r.get('last_seen') or '-'):<26s} "
                  f"{','.join(r.get('active_tasks') or []) or '-':<10s} "
                  f"{','.join(r.get('directives_pending') or []) or '-'}")
    except Exception as e:
        print(f"daemon not responding on :{port}: {e}")
        sys.exit(1)


def _cli_list(root: Path, status: str = ""):
    idx = TaskIndex(root)
    idx.rebuild()
    tasks = list(idx.tasks.values())
    if status:
        tasks = [t for t in tasks if t.get("status") == status]
    if not tasks:
        print("(no tasks)")
        return
    tasks.sort(key=lambda t: (t.get("work_id", ""),
                              int(t.get("hierarchy_level", 0)),
                              t.get("created", "")))
    for t in tasks:
        target = t.get("target_file") or t.get("header_file") or "-"
        print(f"  {t.get('task_id','-'):10s} {t.get('status','-'):20s} "
              f"L{t.get('hierarchy_level',0)} work={t.get('work_id','-'):28s} "
              f"target={target}")


def main():
    args = sys.argv[1:]
    if not args:
        # MCP stdio 모드 — Claude Code 가 자식 프로세스로 spawn
        # 부팅 시 1회 rotate (기존 동일-날짜 로그를 _N 으로 백업)
        _bootstrap_log_rotation(_project_root())
        # cold boot 진단용 부팅 완료 로그
        _tq_log(f"[boot] stdio MCP ready (exe={sys.executable})", _project_root())
        # 지연 import — `mcp` 패키지는 stdio 모드에서만 필요하다. systemd 로 도는
        # 주 모드(--serve)가 MCP SDK 미설치로 기동 실패하지 않게 한다.
        from .mcp_server import run_stdio
        run_stdio()
        return
    cmd = args[0]
    if cmd == "--serve":
        if len(args) < 2:
            print("usage: task_queue --serve <project_root> [port=8101] [host=0.0.0.0]")
            sys.exit(1)
        root = Path(args[1]).resolve()
        port = int(args[2]) if len(args) > 2 else 8101
        host = args[3] if len(args) > 3 else "0.0.0.0"
        _run_http_server(root, port, host)
    elif cmd == "--status":
        if len(args) < 2:
            print("usage: task_queue --status <project_root>")
            sys.exit(1)
        _cli_status(Path(args[1]).resolve())
    elif cmd == "--list":
        if len(args) < 2:
            print("usage: task_queue --list <project_root> [status]")
            sys.exit(1)
        root = Path(args[1]).resolve()
        st = args[2] if len(args) > 2 else ""
        _cli_list(root, st)
    elif cmd == "--reset":
        if len(args) < 2:
            print("usage: task_queue --reset <project_root> [--purge] [--cleanup-branches] [--port <port>]")
            print("  기본: <project_root>/.claude/tasks/<work>/* 를 _archive/_purge_<ts>/ 로 이동")
            print("  --purge: archive 없이 완전 삭제")
            print("  --cleanup-branches: archive 대상 work 들의 feature 브랜치 + 모든 worker/* 브랜치 삭제 (로컬 + 원격)")
            print("  --port: 데몬이 8101 외 포트면 명시 (기본 8101)")
            sys.exit(1)
        root = Path(args[1]).resolve()
        purge = "--purge" in args[2:]
        cleanup_branches = "--cleanup-branches" in args[2:]
        port = 8101
        if "--port" in args[2:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_reset(root, purge=purge, port=port, cleanup_branches=cleanup_branches)
    elif cmd == "--reverify":
        if len(args) < 3:
            print("usage: task_queue --reverify <project_root> <task_id> [--port <port>]")
            print("  failed task 를 submitted 로 flip — verify-loop 가 다음 사이클에 재검증.")
            print("  데몬이 떠있으면 HTTP, 아니면 디스크 직접 (이 경우 데몬 재기동 필요).")
            sys.exit(1)
        root = Path(args[1]).resolve()
        task_id = args[2]
        port = 8101
        if "--port" in args[3:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_reverify(root, task_id, port=port)
    elif cmd == "--send-directive":
        if len(args) < 3:
            print("usage: task_queue --send-directive <worker_id> <directive> [--port <port>]")
            print(f"  directive: {' | '.join(_VALID_DIRECTIVES)}")
            sys.exit(1)
        worker_id = args[1]
        directive = args[2]
        port = 8101
        if "--port" in args[3:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_send_directive(worker_id, directive, port=port)
    elif cmd == "--list-workers":
        port = 8101
        if "--port" in args[1:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_list_workers(port=port)
    else:
        print(f"unknown command: {cmd}")
        print("commands: --serve, --status, --list, --reset, --reverify, --send-directive, --list-workers  (no args = MCP stdio)")
        sys.exit(1)


if __name__ == "__main__":
    main()
