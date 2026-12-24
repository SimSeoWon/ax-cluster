"""Work, history, usage and signal routes for the task queue HTTP server (`#1227`).

Work registration and lookup, history records and search, usage and writer
signals. Methods, paths, request models, responses and status codes are those
of the routes formerly declared in `server.py`; only the registration point
moved (`#1218` D2).
"""

from fastapi import FastAPI, HTTPException

from .gates import ServerContext
from .logic import (
    find_active_duplicates, get_work_summary, rebase_pending_tasks_in_work,
    register_work, reopen_work, update_work_meta,
)
from .models import (
    HistoryReq, HistorySearchReq, UsageReq, WorkPatchReq, WorkRegisterReq,
    WriterSignalReq,
)
from .persistence import _slugify, _tasks_snapshot, _tq_log


def register(app: FastAPI, ctx: ServerContext) -> None:
    """Declare the twelve work, history, usage and signal routes on `app`."""
    # 옮겨 온 본문이 글자 그대로 쓰는 이름 — 로그 기록 위치·큐 색인(#1227)
    root = ctx.root
    idx = ctx.idx

    @app.post("/api/v1/works")
    def register_work_ep(req: WorkRegisterReq):
        # [중요] **비마운트 프로젝트의 work 는 등재되지 않는다** (§5.5.2 · `#257`).
        #    이 관문이 없던 동안 요청 표면이 열려 있었다 — 등재까지는 다 됐고 훅·색인에서만
        #    막혔다(그래서 「다 막힌다」는 서술이 거짓이었다).
        bad, _ = ctx._mount_gate(req.project, require=True)
        if bad:
            return bad
        return register_work(idx,
            title=req.title, target_repo=req.target_repo, project=req.project,
            reference_repo=req.reference_repo, target_branch=req.target_branch,
            branch_isolation=req.branch_isolation, created_branch_at=req.created_branch_at,
            original_request=req.original_request, decomposition=req.decomposition,
            max_extensions_per_work=req.max_extensions_per_work, slug=req.slug,
            review_scheduled=req.review_scheduled,
            distribution_mode=req.distribution_mode,
            worker_mode=req.worker_mode,
            fixed_version=req.fixed_version, tickets=req.tickets,
            force_duplicate=req.force_duplicate)

    @app.get("/api/v1/works/duplicates")
    def find_duplicates_ep(slug: str = "", title: str = "", target_repo: str = ""):
        """동일 slug + target_repo 의 active work 사전 조회 — /distribute Step 0.5 용.
        slug 가 비었으면 title 로부터 산출."""
        eff_slug = slug or _slugify(title)
        if not eff_slug or not target_repo:
            raise HTTPException(400, "slug (or title) and target_repo are required")
        dups = find_active_duplicates(idx, slug=eff_slug, target_repo=target_repo)
        return {"slug": eff_slug, "target_repo": target_repo, "duplicates": dups}

    @app.get("/api/v1/works")
    def list_works(project: str = ""):
        """[중요] `project` 로 거른다 (`#257` · 정책 `TAG`) — 거부하지 않고 **걸러 준다.**

        [주의] 스탬프 없는 옛 work 는 어느 태그로도 빠지지 않는다 — 필터가 그것을 숨기면
        옛 work 가 조회에서 사라진다(같은 호환 규칙: `_paths_for`·claim 필터).
        """
        works = list(idx.works.values())
        want = (project or "").strip()
        if not want:
            return works
        return [w for w in works
                if not (w.get("project") or "").strip()
                or (w.get("project") or "").strip() == want]

    @app.get("/api/v1/works/{work_id}")
    def get_work(work_id: str):
        w = idx.works.get(work_id)
        if not w:
            raise HTTPException(404, "work not found")
        tasks = _tasks_snapshot(idx, work_id)
        if w.get("tickets"):            # 파견이 하위 티켓을 쓸 재료 (`#1381`)
            return {"work": w, "tasks": tasks,
                    "task_data": {t["task_id"]: idx.task_data.get(t["task_id"]) or {} for t in tasks}}
        return {"work": w, "tasks": tasks}

    @app.patch("/api/v1/works/{work_id}")
    def patch_work_ep(work_id: str, req: WorkPatchReq):
        bad = ctx._stamp_gate(req.project, work_id=work_id)
        if bad:
            return bad
        # [DOC] #392 ②: worker_mode 를 코어에 그대로 넘긴다. 코어의 **거절**(reason 이 있는 ok:false —
        #       invalid_worker_mode · terminal_work)은 404 로 바꾸지 않고 **200 + 그 dict** 로 돌려준다
        #       (요청 태그 거절과 같은 모양 — 호출자가 reason 을 읽는다). reason 없는 실패(work 없음)는 종전대로 404.
        r = update_work_meta(idx, work_id,
                             merge_status=req.merge_status,
                             redmine_issue_id=req.redmine_issue_id,
                             review_decision=req.review_decision,
                             target_branch=req.target_branch,
                             worker_mode=req.worker_mode,
                             dispatch_note=(req.dispatch_note
                                            if (idx.works.get(work_id) or {}).get("tickets") else None))
        if not r.get("ok") and r.get("reason"):
            return r
        if not r.get("ok"):
            raise HTTPException(404, r.get("error", "patch failed"))
        # 생산자③ (#207) — 종결(merged/rejected)의 사실 기록. [중요] fail-soft: 기록이
        # 죽어도 종결은 성립한다 — 다만 조용히 넘기지 않고 응답과 로그로 말한다.
        if req.merge_status in ("merged", "rejected") and \
                any(c.startswith("merge_status=") for c in r.get("changed", ())):
            try:
                from ..context_synth import history_gen as HG
                tasks = _tasks_snapshot(idx, work_id)
                r["history_written"] = HG.record_work_terminal(
                    ctx._paths_for(r.get("work")), r.get("work") or {}, tasks, req.merge_status)
                _tq_log(f"[history] {work_id} {req.merge_status} → "
                        f"{r['history_written']}", root)
                if req.merge_status == "rejected":
                    # `#943` — 큐 내부 종결 기록과 같은 표시를 남겨 같은 라운드에 두 번 쓰지 않는다
                    from .logic_cleanup import mark_history_recorded
                    mark_history_recorded(idx, work_id, int((r.get("work") or {}).get("round") or 1))
            except Exception as e:                           # noqa: BLE001
                r["history_error"] = f"작업 기록 실패: {e}"
                _tq_log(f"[history] [주의] {work_id} 기록 실패: {e}", root)
        # 생산자② 파이프라인 쪽 (#383) — merged 종결 work 당 신호 1건. 통합자 삭제 뒤 호출부가
        # 0곳이라 분산 작업은 레시피 재료를 한 건도 남기지 않았다. [중요] 히스토리와 같은
        # fail-soft: 적재가 죽어도 종결은 성립하고, 응답과 로그로 말한다. rejected 는 적재하지 않는다.
        if req.merge_status == "merged" and \
                any(c.startswith("merge_status=") for c in r.get("changed", ())):
            try:
                from ..context_synth import signals as SG
                tasks = _tasks_snapshot(idx, work_id)
                r["signal_written"] = SG.record_work_merged(
                    ctx._paths_for(r.get("work")), r.get("work") or {}, tasks)
                _tq_log(f"[signal] {work_id} merged → pipeline 신호 1건 "
                        f"(파일 {len(SG.work_files(tasks))}개 · 라운드 "
                        f"{(r.get('work') or {}).get('round', 1)}) → {r['signal_written']}", root)
            except Exception as e:                           # noqa: BLE001
                r["signal_error"] = f"신호 적재 실패: {e}"
                _tq_log(f"[signal] [주의] {work_id} pipeline 신호 적재 실패: {e}", root)
        return r

    @app.post("/api/v1/history")
    def history_ep(req: HistoryReq):
        """작업 기록 (#207) — 요청자(`.33`) 세션의 비자명한 결정을 받는다.

        `signals` 와 같은 마스터 대행 구조·같은 requester 스코프. 파이프라인 종결 기록은
        위 PATCH 훅이 자동으로 하므로 이 자리는 **사람 주도 작업의 결정**만 온다.
        """
        from ..context_synth import history_gen as HG
        bad = ctx._stamp_gate(req.project, work_id=req.work_id)
        if bad:
            return bad
        # [중요] work 가 없으면 스탬프가 없다 → **마운트를 강제한다**. 그러지 않으면 태그만으로
        #    남의 트윈에 기록이 쌓인다(`#243` 이 시소러스에서 막은 것과 같은 구멍).
        if not req.work_id:
            bad, _ = ctx._mount_gate(req.project, require=True)
            if bad:
                return bad
        try:
            target = ctx._paths_for(work_id=req.work_id)
            link = ctx._history_issue_link(target, req.issue_id)
            content = HG.render(
                title=req.title, decision_type=req.decision_type,
                work_id=req.work_id, session_id=req.session_id,
                affected_classes=req.affected_classes,
                affected_domains=req.affected_domains, supersedes=req.supersedes,
                alternatives_considered=req.alternatives_considered,
                tags=req.tags, user_quote=req.user_quote, body=req.body, **link)
            stored = HG.write(target, content, title=req.title)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except Exception as e:                               # noqa: BLE001
            _tq_log(f"[history] 저장 실패: {e}", root)
            return {"ok": False, "error": f"작업 기록 저장 실패: {e}"}
        snap = link.get("issue_snapshot") or {}
        _tq_log(f"[history] '{req.title[:60]}' type={req.decision_type} "
                f"work={req.work_id or '-'} issue={link.get('issue_id') or '-'}"
                f"({link.get('issue_id_source') or '연결 없음'}"
                f"{' · ' + snap['status'] if snap.get('status') else ''})", root)
        return {"ok": True, "stored_at": stored, "title": req.title,
                "issue_id": link.get("issue_id") or None,
                "issue_id_source": link.get("issue_id_source") or None,
                "issue_status": snap.get("status")}

    @app.post("/api/v1/usage")
    def usage_ep(req: UsageReq):
        """사용량 한 줄 (`#763`) — 요청자(`.33`) 의 `ax-gemini` 실행을 마스터 트윈 `usage_log` 에 남긴다.

        `history` 와 같은 대행 구조·같은 관문(STAMP, work 가 없으면 마운트 강제)이다.
        [중요] **기록 실패에 500 을 내지 않는다** — `usage.record` 의 비차단 계약을 따르되 조용히
        넘기지 않고 `ok:false` + 사유로 돌려준다(발신자가 결과 JSON 에 싣는다).
        """
        from ..work import usage as U
        bad = ctx._stamp_gate(req.project, work_id=req.work_id)
        if bad:
            return bad
        if not req.work_id:                     # 스탬프가 없으면 마운트를 강제한다 (history 와 같은 규칙)
            bad, _ = ctx._mount_gate(req.project, require=True)
            if bad:
                return bad
        meta = {}
        inner = req.usage.model_dump(exclude_none=True) if req.usage else {}
        if inner:
            meta["usage"] = inner
        if req.total_cost_usd is None:
            meta["cost_unknown"] = True         # 🔴 0 으로 접지 않는다 (usage.meta_from_usage 와 같은 규약)
        else:
            meta["total_cost_usd"] = float(req.total_cost_usd)
        if req.session_id.strip():
            meta["session_id"] = req.session_id.strip()
        try:
            paths = ctx._paths_for(work_id=req.work_id)
            rec = U.record(paths.usage_log, meta, lane=req.lane, task_id=req.task_id,
                           work_id=req.work_id, worker=req.worker, rc=req.rc,
                           seconds=req.seconds, mode=req.mode, source=req.source,
                           model=req.model, note=req.note)
        except Exception as e:                               # noqa: BLE001
            _tq_log(f"[usage] [주의] 기록 실패: {type(e).__name__}: {e}", root)
            return {"ok": False, "status": "record_error", "reason": f"{type(e).__name__}: {e}"}
        if rec.get("error"):
            _tq_log(f"[usage] [주의] 기록 실패 source={req.source} worker={req.worker or '-'}: "
                    f"{rec['error']} ({paths.name})", root)
            return {"ok": False, "status": "record_error", "reason": rec["error"],
                    "project": paths.name}
        _tq_log(f"[usage] source={rec['source']} lane={rec['lane'] or '-'} "
                f"worker={rec['worker'] or '-'} rc={rec['rc']} 입력 {rec['input_tokens']} / "
                f"출력 {rec['output_tokens']} · {rec['seconds']}초 ({paths.name})", root)
        return {"ok": True, "record": rec, "project": paths.name}

    @app.get("/api/v1/works/{work_id}/summary")
    def work_summary_ep(work_id: str):
        r = get_work_summary(idx, work_id)
        if not r.get("ok"):
            raise HTTPException(404, r.get("error", "summary failed"))
        return r

    @app.post("/api/v1/works/{work_id}/rebase-pending")
    def rebase_pending_ep(work_id: str, payload: dict):
        """매 verify-merge 후 master_orchestrator 가 호출.
        body: {"base_commit": "<hash>"} — pending/needs_revision task 들의 base 갱신."""
        new_base = (payload or {}).get("base_commit") or ""
        r = rebase_pending_tasks_in_work(idx, work_id, new_base)
        if not r.get("ok"):
            raise HTTPException(400, r.get("error", "rebase failed"))
        return r

    @app.post("/api/v1/works/{work_id}/reopen")
    def reopen_work_ep(work_id: str, payload: dict):
        """🔴 **개선요청** — 끝난 라운드의 work 을 다음 라운드로 연다 (사용자 결정 2026-09-05).

        body: `{"round": N}` — N 은 **확인용**이다(현재+1 이어야 한다). 어긋나면 409 로 거절하고
        맞추지 않는다. 승격이 여기 하나로 모였으므로 `register_task` 는 이제 **거절만** 한다.
        """
        r = reopen_work(idx, work_id=work_id,
                        expected_round=int((payload or {}).get("round") or 0),
                        worker_mode=str((payload or {}).get("worker_mode") or ""),
                        rework=(payload or {}).get("rework") is True,
                        tickets=(payload or {}).get("tickets") is True)
        if not r.get("ok"):
            # [중요] 409 다 — 요청은 멀쩡하고 **상태가 안 맞는 것**이다(400 이 아니다).
            raise HTTPException(409, r)
        return r

    @app.post("/api/v1/signals")
    def writer_signal_ep(req: WriterSignalReq):
        """code-writer 신호 적재 (#206) — 요청자(`.33`) 직접 작업의 과정 휴리스틱을 받는다.

        신호 파일은 마스터의 트윈 디렉토리(`recipes/_signals.jsonl`)에 있으므로 마스터가
        대행한다 (`redmine/note` 와 같은 구조·같은 requester 스코프). 파이프라인 쪽 신호는
        work 의 merged 종결 훅(`patch_work_ep`, `#383`)이 직접 적재하므로 이 자리를 지나지 않는다.
        """
        from ..context_synth import signals as SG
        bad = ctx._stamp_gate(req.project, work_id=req.work_id)
        if bad:
            return bad
        if not req.work_id:                     # 스탬프가 없으면 마운트를 강제한다 (위와 같은 규칙)
            bad, _ = ctx._mount_gate(req.project, require=True)
            if bad:
                return bad
        try:
            record = SG.make_record(
                intent=req.intent, queries=req.queries, files_read=req.files_read,
                files_modified=req.files_modified, iterations=req.iterations,
                feedback_notes=req.feedback_notes,
                rejected_approaches=req.rejected_approaches,
                error_recoveries=req.error_recoveries,
                session_id=req.session_id, work_id=req.work_id, source="requester")
            stored = SG.append_signal(ctx._paths_for(work_id=req.work_id), record)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except Exception as e:                               # noqa: BLE001
            # [중요] 조용한 실패 금지 — 신호는 한 번 놓치면 그 작업의 패턴은 다시 안 온다
            _tq_log(f"[signal] 저장 실패: {e}", root)
            return {"ok": False, "error": f"신호 저장 실패: {e}"}
        _tq_log(f"[signal] intent='{record['intent'][:60]}' work={req.work_id or '-'} "
                f"read={len(record['files_read'])} modified={len(record['files_modified'])} "
                f"errors={len(record['error_recoveries'])}", root)
        return {"ok": True, "stored_at": stored, "intent": record["intent"]}

    @app.post("/api/v1/history/search")
    def history_search_ep(req: HistorySearchReq):
        """작업 기록 **읽기** — 요청자·워커 대행 (`#306`).

        [중요] **쓰기(`POST /api/v1/history`)만 있었다.** 쓰기만 있는 기록은 다음 세션에게
        없는 것과 같다 — 실측 2026-08-24: `.33` 세션이 자기가 남긴 기록을 못 찾아 *"작업했는데
        히스토리가 없다"* 고 판단했다. 기록은 마스터 트윈에 멀쩡히 있었다.
        [주의] 읽기인데 마운트를 대조한다 — `recipes/search` 와 같은 판단이다: 남의 프로젝트
        결정 이력을 이 프로젝트 것으로 읽으면 **빈 결과보다 나쁘다**.
        [중요] 응답은 `dir`·`exists` 를 함께 싣는다 — **0건과 「디렉토리가 없다」는 다르다.**
        """
        from ..context_synth import history_harvest as HH
        from ..projects.config import ConfigError
        try:
            paths = ctx._mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[history] 조회 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "project": req.project}
        try:
            out = HH.search(paths, query=req.query, decision_type=req.decision_type,
                            classes=req.classes, tags=req.tags,
                            supersedes_only=req.supersedes_only,
                            limit=req.limit, excerpt_chars=req.excerpt_chars,
                            issue_id=req.issue_id)
        except Exception as e:                               # noqa: BLE001
            # [중요] 사유를 실어 보낸다 — 빈 목록으로 위장하지 않는다 (`#285` 축)
            _tq_log(f"[history] 조회 실패 — {type(e).__name__}: {e}", root)
            return {"ok": False, "error": f"작업 기록 조회 실패 — {type(e).__name__}: {e}"}
        _tq_log(f"[history] 조회 '{(req.query or '(전체)')[:40]}' → {out['count']}건 "
                f"(총 {out['total']}) ({paths.name})", root)
        out["ok"] = True
        out["project"] = paths.name
        return out
