"""AX 작업 큐와 요청자 API를 제공한다.

HTTP 모드는 작업 큐, 프로젝트 도구 대행, 리뷰·플랜·건강도 번호의 `/fixes`를 제공한다.
MCP stdio 모드는 큐 도구를 제공하고, CLI에는 큐 상태·작업 목록 조회도 있다.
"""
import sys
import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .models import (
    _VALID_DIRECTIVES, WorkRegisterReq, TaskRegisterReq,
    ClaimReq, HeartbeatReq, SubmitReq, SubmitFailReq, VerifyReq, CancelReq,
    AdminResetReq,
    WorkerPollReq, DirectiveReq, WorkPatchReq, AntiPatternNotifyReq, RedmineNoteReq,
    NodeTicketNoteReq, NodeTicketStartReq, NodeTicketSubmitReq, RedmineIssueReq, RedmineLinkCommitReq, RedmineVersionReq, RedmineWikiReq,
    RedmineVersionPatchReq, RedmineVersionDeleteReq,
    WriterSignalReq, HistoryReq, AliasReq, NotAClassReq, RecipeSearchReq, \
    HistorySearchReq, FixStatusReq, FixCandidatesDismissReq, UsageReq
)
from . import tagging                      # 라우트별 태그 정책 (#257)
from .persistence import (
    TaskIndex, _project_root, _tasks_dir, _tq_log,
    _bootstrap_log_rotation, _slugify
)
from .logic import (
    register_work, register_task, reopen_work, claim_task, heartbeat, poll_worker,
    submit_result, submit_fail, verify_task, cancel_task, admin_reset,
    push_worker_directive, update_work_meta, get_work_summary,
    rebase_pending_tasks_in_work, recover_stuck_works, reverify_task,
    find_active_duplicates, submission,
)
from ..auth import BearerAuthMiddleware, auth_headers, load_token
from .reclaim import _verify_loop, _reclaim_loop

from pydantic import BaseModel, ConfigDict
from .ontology_proxy import (
    ProjectReq, CreateDomainReq, EditItemReq, RemoveItemReq, LockItemReq,
    DomainReq, UnassignedReq, SyncReq, ResolveTermsReq,
    RequiredDomainReq, EditDomainFieldReq, RemoveLogTagReq, SetLogTagReq,
    RenameDomainReq, RenameClassReq,
)


# ─────────────────────────────────────────
# 일감 흐름·플랜 대행 요청 (`#884` T6) — `.33` 요청자가 `ax-client` 로 부른다
# ─────────────────────────────────────────
# [중요] 본체는 `master/issue_infra.py`(잠금·마감 추적·노트)와 `master/plan_tools.py` 다 — 마스터
#    로컬 흐름(`issue_flow`)과 **같은 함수**를 부른다. git 은 요청자의 worktree 몫이라 여기 없다.
# [주의] 모델을 `models.py` 가 아니라 여기 둔 것은 이 대행 표면 하나에만 쓰기 때문이다. 셋 다
#    `project` 를 받는다(태그 계약 · `test_tagging` 이 따로 확인한다). 모르는 키는 422 다.

class _IssueReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    issue_id: int


class FixReviewTicketsReq(BaseModel):
    """고른 R 항목 → 리뷰 문서당 Redmine 일감 하나 (`#1177`). 기본은 미리보기다.

    [중요] `confirm` 은 형 변환 없이 받는다 — JSON 불리언 `true` 만 쓰기이고 `"true"`·`1` 은
    미리보기다(코어 `create_review_tickets` 가 `is True` 로 판정한다). 모르는 키는 422 다.
    `#1183` — `milestone` 은 생성 때 필수다(코어가 열린 버전인지 대조해 아니면 쓰기 0 거절).
    """
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    items: list[str]
    confirm: object = False
    by: str = ""
    milestone: str = ""


class IssueStartReq(_IssueReq):
    branch: str = ""
    start_rev: str = ""
    check_only: bool = False


class IssueFinishReq(_IssueReq):
    # `#933` — end 만 필수. base 생략 = 잠금의 시작 리비전, hashes 생략 = 서버가 git 에서 구한다.
    end: str
    base: str = ""
    hashes: list[str] = []
    subjects: list[str] = []
    check_only: bool = False


class IssuePauseReq(_IssueReq):
    end: str = ""


class IssueCancelReq(_IssueReq):
    confirm: bool = False
    delete_branch: bool = False
    branch_exists: bool = True
    commits: list[str] = []
    local_only: list[str] = []


class PlanStartReq(_IssueReq):
    pass


class PlanSetReq(_IssueReq):
    tasks: list[dict]
    why: str
    user_answer: str = ""
    divergence: str = ""             # #1040 — 관문이 켜진 프로젝트의 동의 답 판정
    divergence_reason: str = ""
    answer_context: dict | None = None


class PlanTransitionReq(_IssueReq):
    task_id: str
    to: str
    note: str = ""
    user_answer: str = ""


class PlanProposeReq(_IssueReq):
    tasks: list[dict]
    checklist: list = []
    why: str
    autonomy: float | None = None
    strategy: dict | None = None     # #1107 — 코드베이스 의심 기록이 있을 때 사용자가 고른 전략


class PlanAutonomyReq(_IssueReq):
    value: float
    why: str
    tasks: list[dict] | None = None


class InterviewStepReq(_IssueReq):
    step: str
    result: str
    user_answer: str
    category: str = ""
    divergence: str = ""             # #1040
    divergence_reason: str = ""
    answer_context: dict | None = None


class InterviewSpecReq(_IssueReq):
    content: str
    user_answer: str
    divergence: str = ""             # #1040
    divergence_reason: str = ""
    answer_context: dict | None = None


class InterviewPromptReq(BaseModel):
    """`#1040` — `UserPromptSubmit` 훅이 사용자 입력 원문을 입력 장부에 적는다(일감과 무관)."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    text: str
    session: str = ""
    source: str = ""


class InterviewStopReq(BaseModel):
    """`#1040` — Stop 훅이 「지금 턴을 끝내도 되나」를 묻는다."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    session: str = ""
    stop_hook_active: bool = False


class InterviewAnswerReq(_IssueReq):
    """`#1057` — 진행 중 결정(decision) 질문의 답 기록."""
    user_answer: str
    divergence: str = ""
    divergence_reason: str = ""
    answer_context: dict | None = None


class InterviewAskReq(_IssueReq):
    """`#1040` — 묻기 전에 질문 장부에 등록한다."""
    stage: str
    question: str
    recommended: str
    confidence: int
    alternatives: list[str] = []
    gaps: str = ""
    prompt_id: str = ""




# ─────────────────────────────────────────
# HTTP 서버 (--serve)
# ─────────────────────────────────────────

def _run_http_server(root: Path, port: int, host: str, lease_seconds: int = 1200):
    from fastapi import FastAPI, HTTPException, Request
    import uvicorn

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

    @app.post("/api/v1/works")
    def register_work_ep(req: WorkRegisterReq):
        # [중요] **비마운트 프로젝트의 work 는 등재되지 않는다** (§5.5.2 · `#257`).
        #    이 관문이 없던 동안 요청 표면이 열려 있었다 — 등재까지는 다 됐고 훅·색인에서만
        #    막혔다(그래서 「다 막힌다」는 서술이 거짓이었다).
        bad = _mount_gate(req.project, require=True)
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
            fixed_version=req.fixed_version,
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
        return {"work": w, "tasks": tasks}

    def _paths_for(work_meta=None, work_id: str = ""):
        """트윈 해석 — [중요] 활성이 아니라 **work 의 프로젝트 스탬프**로 푼다 (#210).

        원전 데몬은 프로젝트 안에 살아 귀속이 물리적이었다. 중앙 큐에서 활성으로 풀면
        미종결 work 를 둔 채 활성을 바꿨을 때 산출물이 다른 프로젝트 트윈에 착지한다.
        스탬프 없는 옛 work 는 활성으로 (호환).

        [중요] **여기는 `#243` 의 마운트 강제를 적용하지 않는다 — 의도된 예외다.** `#210` 이
        *"활성이 아니라 work 의 스탬프로 푼다"* 를 명시적으로 정했고, 그 이유가 정확히 이 함수의
        존재 이유다: 미종결 work 를 둔 채 활성을 바꿨을 때 산출물이 **원래 프로젝트로** 가야 한다.
        [주의] 요청 표면(`thesaurus/*`)과 다른 축이다 — 그쪽은 **요청자가 태그를 고른다**(우회 가능)
        이고, 이쪽은 **큐가 등록 시점에 스탬프한 값**이다. 전자만 강제한다.
        """
        from ..context_search.paths import resolve
        proj = ""
        if work_meta:
            proj = work_meta.get("project") or ""
        elif work_id:
            proj = (idx.works.get(work_id) or {}).get("project") or ""
        return resolve(proj or "")

    @app.patch("/api/v1/works/{work_id}")
    def patch_work_ep(work_id: str, req: WorkPatchReq):
        bad = _stamp_gate(req.project, work_id=work_id)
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
                             worker_mode=req.worker_mode)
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
                    _paths_for(r.get("work")), r.get("work") or {}, tasks, req.merge_status)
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
                    _paths_for(r.get("work")), r.get("work") or {}, tasks)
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
        bad = _stamp_gate(req.project, work_id=req.work_id)
        if bad:
            return bad
        # [중요] work 가 없으면 스탬프가 없다 → **마운트를 강제한다**. 그러지 않으면 태그만으로
        #    남의 트윈에 기록이 쌓인다(`#243` 이 시소러스에서 막은 것과 같은 구멍).
        if not req.work_id:
            bad = _mount_gate(req.project, require=True)
            if bad:
                return bad
        try:
            target = _paths_for(work_id=req.work_id)
            link = _history_issue_link(target, req.issue_id)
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

    def _history_issue_link(target, issue_id) -> dict:
        """🔴 `#979` — 기록의 일감 연결: 준 번호(`provided`) → 그 프로젝트의 진행 중 일감 잠금(`issue_lock`)
        → 없음. 연결되면 그 시점 스냅샷을 붙인다. 잠금·스냅샷 실패는 기록을 막지 않는다."""
        n, source = int(issue_id or 0), "provided"
        if n <= 0:
            try:
                from .. import issue_lock
                cur = issue_lock.current(target.root)
                n, source = int((cur or {}).get("issue_id") or 0), "issue_lock"
            except Exception as e:                           # noqa: BLE001 — 연결 없음으로 둔다
                _tq_log(f"[history] 일감 잠금 조회 실패 — 연결 없음 ({type(e).__name__})", root)
                n = 0
        if n <= 0:
            return {}
        try:
            from .. import issue_snapshot
            snap = issue_snapshot.snapshot(n)
        except Exception as e:                               # noqa: BLE001
            snap = {"issue_id": n, "status": "fetch_failed", "why": f"{type(e).__name__}: {str(e)[:120]}"}
        return {"issue_id": n, "issue_id_source": source, "issue_snapshot": snap}

    @app.post("/api/v1/usage")
    def usage_ep(req: UsageReq):
        """사용량 한 줄 (`#763`) — 요청자(`.33`) 의 `ax-gemini` 실행을 마스터 트윈 `usage_log` 에 남긴다.

        `history` 와 같은 대행 구조·같은 관문(STAMP, work 가 없으면 마운트 강제)이다.
        [중요] **기록 실패에 500 을 내지 않는다** — `usage.record` 의 비차단 계약을 따르되 조용히
        넘기지 않고 `ok:false` + 사유로 돌려준다(발신자가 결과 JSON 에 싣는다).
        """
        from ..work import usage as U
        bad = _stamp_gate(req.project, work_id=req.work_id)
        if bad:
            return bad
        if not req.work_id:                     # 스탬프가 없으면 마운트를 강제한다 (history 와 같은 규칙)
            bad = _mount_gate(req.project, require=True)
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
            paths = _paths_for(work_id=req.work_id)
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
                        rework=(payload or {}).get("rework") is True)
        if not r.get("ok"):
            # [중요] 409 다 — 요청은 멀쩡하고 **상태가 안 맞는 것**이다(400 이 아니다).
            raise HTTPException(409, r)
        return r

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
        bad = _mount_gate(req.project, require=True)
        if bad:
            return bad
        eff_project = (req.project or "").strip() or getattr(_mount_gate, "last", "")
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
        bad = _mount_gate(req.project, require=True)          # claim 과 같은 파견 축이다 (`#248`)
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

    @app.post("/api/v1/redmine/note")
    def redmine_note_ep(req: RedmineNoteReq):
        """[중요] 검수 흐름의 Redmine 갱신을 **마스터가 대신** 한다.

        원전은 리더 PC 의 `config.json` 에 API 키를 두고 직접 쓴다. 우리 키는 마스터의
        컨테이너 DB 에만 있으므로(§10.1) 요청자는 본문만 만들고 이 자리를 부른다.
        [중요] **키 값은 응답·로그 어디에도 나가지 않는다** — 결과 문장만 돌려준다.
        """
        from ..redmine import AX_PROJECT_ID, project_of, update_issue
        # [중요] 버전은 **프로젝트에 속한다** (`#303`) — 태그가 조회 대상을 정한다. 태그가
        #    없으면 AX 프로젝트다(읽기 폴백과 같은 방향이고, 무엇을 봤는지 응답에 적는다).
        target = project_of(req.project) if (req.project or "").strip() else AX_PROJECT_ID
        if (req.project or "").strip() and not target:
            return {"ok": False, "issue_id": req.issue_id,
                    "result": f"[주의] `{req.project}` 의 config.yaml 에 `redmine.project` 가 없다"}
        result = update_issue(req.issue_id, notes=req.notes,
                              status_name=req.status_name, done_ratio=req.done_ratio,
                              fixed_version=req.fixed_version,
                              parent_issue_id=req.parent_issue_id,
                              priority_name=req.priority_name, subject=req.subject,
                              description=req.description,
                              clear_parent=req.clear_parent, project=target)
        _tq_log(f"[redmine] #{req.issue_id} work={req.work_id or '-'} → {result}", root)
        # [주의] 실패해도 200 이다 — 검수 흐름을 막지 않는다. [중요] 다만 `ok` 로 **말은 한다**
        #    (조용한 실패 금지). 호출자가 사람에게 그대로 보여 준다.
        # `#883` — 갱신은 됐지만 뒤처리(완료 뒤 일감 잠금 해제 등)가 실패하면 문장 **안에** `[주의]`
        #    가 붙는다. `ok` 는 Redmine 반영 여부 그대로 두고, 그 경고를 `warn` 으로 따로 말한다.
        ok = not result.startswith("[주의]")
        return {"ok": ok, "result": result, "issue_id": req.issue_id,
                "warn": ok and "[주의]" in result}

    # ── Redmine 조회·생성·연결 (#226 위임 구멍 ①) ─────────────────────
    # [중요] **읽기를 8103 에 두지 않았다.** 그 포트의 `/api/v1/*` 는 무인증 공개라(실측
    #    2026-08-20: 토큰 없이 200) 일감 본문·검수 이력이 LAN 아무에게나 열린다. 원전은
    #    리더 PC 가 키를 갖고 직접 읽었고, 우리는 키가 마스터에만 있으니 대행이 그 자리다.
    # [주의] 실패해도 200 + `error` 문장이다 — `redmine/note` 와 같은 관례(조용한 실패 금지,
    #    다만 흐름을 막지 않는다). 호출자가 사람에게 사유를 그대로 보여 준다.

    @app.get("/api/v1/redmine/wiki")
    def redmine_wiki_get_ep(title: str, project: str = ""):
        from ..redmine import get_wiki_page, project_of
        target = project_of(project)
        if not target:
            return {"ok": False, "error": f"`{project}` 의 redmine.project가 없다 — 폴백하지 않는다"}
        return get_wiki_page(title, project=target)

    @app.put("/api/v1/redmine/wiki")
    def redmine_wiki_put_ep(req: RedmineWikiReq):
        from ..redmine import put_wiki_page, project_of
        target = project_of(req.project)
        if not target:
            return {"ok": False, "error": f"`{req.project}` 의 redmine.project가 없다 — 폴백하지 않는다"}
        return put_wiki_page(req.title, req.text, project=target, mode=req.mode,
                             version=req.version, comments=req.comments)

    @app.get("/api/v1/redmine/issues")
    def redmine_issues_ep(status: str = "open", tracker: str = "", fixed_version: str = "",
                          limit: int = 25, offset: int = 0,
                          sort: str = "updated_on:desc", project: str = ""):
        """이슈 목록 (원전 `list_issues`). 기본 `status=open` — 우리 규약에서 「해결」도 열린 것.

        [중요] **읽기도 프로젝트 축을 받는다** (`#293`). 안 주면 AX 인프라 프로젝트를 본다 —
        읽기는 오염이 아니므로 폴백해도 되지만, **무엇을 봤는지 응답에 적는다.**
        """
        from ..redmine import AX_PROJECT_ID, list_issues, project_of
        target = project_of(project) if (project or "").strip() else AX_PROJECT_ID
        if (project or "").strip() and not target:
            return {"error": f"`{project}` 의 config.yaml 에 `redmine.project` 가 없다"}
        out = list_issues(status=status, tracker=tracker, fixed_version=fixed_version,
                          limit=limit, offset=offset, sort=sort, project=target)
        if isinstance(out, dict):
            out["redmine_project"] = target      # 무엇을 봤는지 말한다
        return out

    @app.get("/api/v1/redmine/meta")
    def redmine_meta_ep(project: str = ""):
        """상태·트래커·우선순위·버전 카탈로그 (원전 `list_statuses`+`list_trackers` 를 한 번에).

        🔴 [중요] **버전은 프로젝트에 속한다** (`#652`). 종전에는 이 함수가 인자를 아예 안 받아
        늘 AX 인프라 프로젝트의 마일스톤을 돌려줬다 — `ns` 작업장의 `.33` 이 「마일스톤이 뭐가
        있나」를 물으면 **남의 것 6개**가 오고 자기 것 1개는 안 보였다(실측 2026-09-20).
        [주의] **클라이언트는 그때도 `project=` 를 보내고 있었다** (`queue_api` 가 모든 GET 에
        붙인다) — 고장은 받는 쪽 한 줄이었다. 읽기라 폴백해도 오염은 아니지만(`redmine/issues`
        와 같은 판단) **무엇을 봤는지는 응답이 말한다**(`versions_project`).
        """
        from ..redmine import AX_PROJECT_ID, meta, project_of
        target = project_of(project) if (project or "").strip() else AX_PROJECT_ID
        if (project or "").strip() and not target:
            return {"error": f"`{project}` 의 config.yaml 에 `redmine.project` 가 없다"}
        return meta(project=target)

    @app.get("/api/v1/redmine/issue/{issue_id}")
    def redmine_issue_ep(issue_id: int):
        """이슈 1건 + 노트 이력 (원전 `get_issue`). 없는 번호는 `error` 로 **말한다**."""
        from ..redmine import get_issue
        return get_issue(issue_id)

    @contextmanager
    def node_ticket(request: Request, issue_id: int):
        from .. import issue_lock, map_block, redmine

        grant = getattr(request.state, "node_ticket_grant", None)
        if grant is None or grant.issue_id != issue_id:
            raise HTTPException(403, "node ticket assignment required")
        lock_root = issue_lock.default_root()
        with issue_lock.node_guard(lock_root, issue_id):
            assignment = issue_lock.node_assignments(lock_root).get(issue_id)
            if (assignment is None or assignment["assignment_id"] != grant.assignment_id
                    or assignment["worker"] != grant.worker or assignment["state"] != issue_lock.NODE_RUNNING
                    or grant.expires_at <= time.time()):
                raise HTTPException(403, "node ticket assignment is no longer active")
            issue = redmine.get_issue(issue_id, include_private=False)
            if "error" in issue:
                raise HTTPException(502, "node ticket lookup failed")
            try:
                marker = map_block.parse_node(issue.get("description") or "")
            except map_block.MapError:
                marker = None
            if (marker is None or issue.get("id") != issue_id or issue.get("parent") != marker.root
                    or marker.root != assignment["root_id"]):
                raise HTTPException(403, "assigned issue is not a Wayfinder node ticket")
            yield lock_root, assignment, issue

    @app.get("/api/v1/wayfinder/issue/{issue_id}")
    def node_ticket_get_ep(request: Request, issue_id: int):
        with node_ticket(request, issue_id) as (_, _, issue):
            # `#1133` — 플랜 대상 파일의 확정 H(사실 기록). 조회 실패는 응답을 막지 않는다
            from .. import health_check
            return {**issue, **health_check.ticket_warnings(issue.get("description") or "")}

    @app.post("/api/v1/wayfinder/issue/{issue_id}/note")
    def node_ticket_note_ep(request: Request, issue_id: int, req: NodeTicketNoteReq):
        from ..redmine import update_issue

        notes = req.notes.strip()
        if not notes:
            raise HTTPException(422, "notes must not be blank")
        with node_ticket(request, issue_id) as (_, assignment, _):
            worker = assignment["worker"]
            result = update_issue(issue_id, notes=f"[Wayfinder worker: {worker}]\n{notes}")
            if result.startswith("[주의]"):
                raise HTTPException(502, "node ticket note update failed")
            return {"ok": True, "issue_id": issue_id, "worker": worker}

    # `#1050` T2 — 현재 배정의 원격 착수·결과 제출. 작성 계열은 발주 기록(배정의 family), 범위는 Gitea 에서
    # 서버가 직접 구한다(`#933` 과 같은 이유 — 보고된 해시를 믿지 않는다). 둘 다 노드 잠금 안에서 쓴다.
    def node_git():
        from .. import issue_infra
        from ..work.runner import SELF_PROJECT

        try:
            git, _, main = issue_infra.span_source(SELF_PROJECT)
        except issue_infra.SpanError:
            raise HTTPException(502, "node repository lookup failed")
        return git, main

    @app.post("/api/v1/wayfinder/issue/{issue_id}/start")
    def node_ticket_start_ep(request: Request, issue_id: int, req: NodeTicketStartReq):
        from .. import issue_lock, wayfinder_dispatch
        from ..redmine import update_issue

        with node_ticket(request, issue_id) as (lock_root, assignment, issue):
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
            git, _ = node_git()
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
        from .. import issue_infra, issue_lock
        from ..redmine import update_issue

        summary = req.summary.strip()
        if not summary:
            raise HTTPException(422, "summary must not be blank")
        with node_ticket(request, issue_id) as (lock_root, assignment, _):
            if not assignment.get("start_rev"):
                raise HTTPException(409, "node work has not been started")
            git, _ = node_git()
            branch = assignment["branch"]
            rc, end = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
            end = end.strip().lower()
            if rc != 0 or len(end) != 40:
                raise HTTPException(409, f"branch {branch} is not pushed")
            try:
                span = issue_infra.verify_span(git, base=assignment["start_rev"], end=end, branch=branch)
            except issue_infra.SpanError as error:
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

    @app.post("/api/v1/redmine/issue")
    def redmine_create_issue_ep(req: RedmineIssueReq):
        """이슈 생성 대행 (원전 `create_issue`).

        [중요] **등재 대상은 요청의 프로젝트 태그가 정한다** (`#293`, 사용자 지적 2026-08-24).
        종전 주석은 *"프로젝트는 고정 — 새 프로젝트를 만들지 않는다"* 였는데, 사용자가 정한 것은
        「**AX 인프라 이슈**를 게임 프로젝트와 분리하지 않는다」이고(2026-08-09) 「레드마인
        프로젝트는 하나다」가 아니었다. 게임 프로젝트가 늘면 그 일감의 자리도 늘어난다.
        [주의] **폴백하지 않는다** — `config.yaml` 에 `redmine.project` 가 없으면 거부한다.
        조용히 남의 프로젝트에 쓰면 그것이 오염이다(`#257` 과 같은 판단).
        """
        from ..redmine import create_issue, project_of
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        r = create_issue(req.subject, req.description, tracker_name=req.tracker_name,
                         priority_name=req.priority_name, project=target,
                         fixed_version=req.fixed_version,
                         parent_issue_id=req.parent_issue_id)
        _tq_log(f"[redmine] 이슈 생성 project={target} → {r}", root)
        return r

    @app.post("/api/v1/redmine/version")
    def redmine_create_version_ep(req: RedmineVersionReq):
        """마일스톤(버전) 생성 대행 (`#652`).

        🔴 [중요] **이 경로가 없어서 `.33` 이 마일스톤을 만들 수 없었다** (사용자 지적
        2026-09-20). 이슈 생성(`#226`)·사후 스탬프(`#303`)는 이미 있었는데 **붙일 대상을
        만드는 자리**만 비어 있었고, 그래서 마일스톤 관리가 통째로 멈췄다.
        [주의] **폴백하지 않는다** — `config.yaml` 에 `redmine.project` 가 없으면 거부한다.
        이슈 생성과 같은 판단이다: 조용히 남의 프로젝트에 만들면 그것이 오염이다(`#257`).
        """
        from ..redmine import create_version, project_of
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        r = create_version(req.name, project=target, due_date=req.due_date,
                           description=req.description, status=req.status)
        # [중요] **성공도 찍는다** — 「만들었다는데 왜 없나」를 쫓을 수 있어야 한다
        #    (사용자 요구: 작업마다 로그). `existing` 은 실패가 아니라 **중복 방지**다.
        _tq_log(f"[redmine] 마일스톤 생성 project={target} name={req.name!r} "
                f"due={req.due_date or '-'} → {r}", root)
        return r

    @app.patch("/api/v1/redmine/version")
    def redmine_update_version_ep(req: RedmineVersionPatchReq):
        """마일스톤(버전) 수정 — 이름·설명·마감일 (`#652` 후속, 사용자 요청 2026-09-20).

        🔴 [중요] **`PATCH` 인 것이 의도다.** 스코프 판정은 `(METHOD, 접두어)` 라
        `POST /api/v1/redmine/version/...` 같은 하위 경로를 만들면 기존 POST 스코프가
        **조용히 딸려 온다.** 메서드를 나누면 스코프를 새로 고르지 않고는 열 수 없다.
        [주의] 생성과 같이 **폴백하지 않는다** — 태그가 없으면 거부한다.
        """
        from ..redmine import project_of, update_version
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        r = update_version(req.name, project=target, new_name=req.new_name,
                           description=req.description, due_date=req.due_date,
                           status=req.status)
        # [중요] **무엇을 바꿨는지 찍는다** — 이름 변경은 되돌릴 근거가 로그밖에 없다
        #    (레드마인 버전에는 이슈 같은 변경 이력이 없다).
        _tq_log(f"[redmine] 마일스톤 수정 project={target} name={req.name!r} → {r}", root)
        return r

    @app.delete("/api/v1/redmine/version")
    def redmine_delete_version_ep(req: RedmineVersionDeleteReq):
        """마일스톤(버전) 삭제 (`#652` 후속, 사용자 요청 2026-09-20). **되돌릴 수 없다.**

        🔴 [중요] **`confirm=false`(기본)면 지우지 않고 무엇이 지워질지만 말한다.**
        [중요] 붙은 이슈가 있으면 **세어서 거절한다** — 레드마인도 422 로 막지만 그 응답은
        **본문이 비어 있어**(실측 2026-09-20) 사유를 하나도 주지 않는다.
        [주의] 메서드를 `DELETE` 로 나눈 것은 `PATCH` 와 같은 이유다 — 스코프가
        `(METHOD, 접두어)` 매칭이라 POST 하위 경로를 만들면 기존 스코프가 조용히 딸려 온다.
        """
        from ..redmine import delete_version, project_of
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        r = delete_version(req.name, project=target, confirm=req.confirm)
        # 🔴 [중요] **삭제는 로그가 유일한 기록이다** — 레드마인 버전에는 이력이 없다.
        _tq_log(f"[redmine] 마일스톤 삭제 project={target} name={req.name!r} "
                f"confirm={req.confirm} → {r}", root)
        return r

    @app.post("/api/v1/redmine/link-commit")
    def redmine_link_commit_ep(req: RedmineLinkCommitReq):
        """커밋 해시 연결 (원전 `link_commit` — 같은 노트 문구 형식)."""
        from ..redmine import link_commit
        result = link_commit(req.issue_id, req.commit_hash, req.message)
        _tq_log(f"[redmine] #{req.issue_id} 커밋 연결 {req.commit_hash[:12]} → {result}", root)
        return {"ok": not result.startswith("[주의]"), "result": result,
                "issue_id": req.issue_id}

    # ── 일감 흐름·플랜 대행 (`#884` T6) ───────────────────────────────────────
    # [중요] 잠금·마감 추적은 **프로젝트 트윈**에 쓴다 → 정책 `MOUNT` + 태그 필수(`_mount_gate(require=True)`).
    #    거절은 200 + ok:false(`no_project_tag`·`not_mounted`) 이고, 흐름 거절(플랜·잠금)도 200 + ok:false 다.
    # [주의] 여기 오는 것은 기록뿐이다 — 요청자 저장소의 git 은 만지지 않는다(그쪽 worktree 몫).
    #    `#933` — 마감만은 프로젝트의 Gitea 저장소(`track.bare_path`)를 **읽어** 범위를 확인한 뒤 등록한다.
    # 🔴 `#931` — `requester: master` 프로젝트(AXCluster)의 issue 넷은 `issue_infra._remote_setup` 이 거절한다
    #    (200 + ok:false · `step: requester`). 작성 계열은 `ax-projects` 도구에서만 기록된다. plan 셋은 그대로다.
    def _issue_gate(op: str, req):
        bad = _mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[issue] {op} #{req.issue_id} 거절 {bad.get('status')} project={req.project or '-'}", root)
        return bad

    def _issue_done(op: str, req, got: dict) -> dict:
        _tq_log(f"[issue] {op} #{req.issue_id} project={req.project} → ok={got.get('ok')}"
                + (f" step={got.get('step')} why={str(got.get('why') or '')[:200]}" if not got.get("ok") else "")
                + (f" done={','.join(got.get('done') or [])}" if got.get("done") else ""), root)
        return got

    def _issue_call(op: str, req, fn):
        bad = _issue_gate(op, req)
        if bad:
            return bad
        try:
            got = fn(getattr(_mount_gate, "last", "") or req.project.strip())
        except Exception as e:                               # noqa: BLE001 — 500 이 아니라 사유
            got = {"ok": False, "issue_id": req.issue_id, "step": "error",
                   "why": f"{type(e).__name__}: {e}"}
        return _issue_done(op, req, got)

    @app.post("/api/v1/issue/start")
    def issue_start_ep(req: IssueStartReq):
        """요청자 일감 시작 기록 — 플랜 판정 · 잠금 · 시작 노트 (`check_only` 는 쓰기 0)."""
        from .. import issue_infra as INF
        return _issue_call("start", req, lambda p: INF.infra_start(
            p, req.issue_id, branch=req.branch, start_rev=req.start_rev, check_only=req.check_only))

    @app.post("/api/v1/issue/finish")
    def issue_finish_ep(req: IssueFinishReq):
        """요청자 일감 종료 기록 — 마감 추적 등록 · 리뷰 연결 · 잠금 해제 · 「리뷰 요청」 노트."""
        from .. import issue_infra as INF
        return _issue_call("finish", req, lambda p: INF.infra_finish(
            p, req.issue_id, base=req.base, end=req.end, hashes=req.hashes, subjects=req.subjects,
            check_only=req.check_only))

    @app.post("/api/v1/issue/pause")
    def issue_pause_ep(req: IssuePauseReq):
        """요청자 일감 보류 기록 — 잠금 보류 · 「보류」 노트."""
        from .. import issue_infra as INF
        return _issue_call("pause", req, lambda p: INF.infra_pause(p, req.issue_id, end=req.end))

    @app.post("/api/v1/issue/cancel")
    def issue_cancel_ep(req: IssueCancelReq):
        """요청자 일감 취소 — `confirm=false` 는 미리보기, 승인 시 잠금 해제 · 「취소」 노트."""
        from .. import issue_infra as INF
        return _issue_call("cancel", req, lambda p: INF.infra_cancel(
            p, req.issue_id, confirm=req.confirm, delete_branch=req.delete_branch,
            branch_exists=req.branch_exists, commits=req.commits, local_only=req.local_only))

    def _plan_call(op: str, req, fn):
        """플랜 도구 — 규칙 거절(`PlanError`)은 200 + ok:false + 사유(`plan_refused`)."""
        from .. import interview as IV
        from .. import interview_categories as IC
        from .. import interview_ledger as IL
        from .. import plan_block as PB
        bad = _issue_gate(f"plan.{op}", req)
        if bad:
            return bad
        try:
            got = fn(getattr(_mount_gate, "last", "") or req.project.strip())
        except PB.PlanError as e:
            got = {"ok": False, "issue_id": req.issue_id, "status": "plan_refused", "why": str(e)}
        except (IV.InterviewError, IC.CategoryError, IL.LedgerError) as e:   # #960·#1040 — 같은 모양
            got = {"ok": False, "issue_id": req.issue_id, "status": "interview_refused", "why": str(e)}
        except Exception as e:                               # noqa: BLE001
            got = {"ok": False, "issue_id": req.issue_id, "status": "error",
                   "why": f"{type(e).__name__}: {e}"}
        if not isinstance(got, dict):
            got = {"ok": False, "issue_id": req.issue_id, "status": "error", "why": f"반환 형식 오류 {got!r}"[:200]}
        got.setdefault("ok", "error" not in got)
        return _issue_done(f"plan.{op}", req, got)

    @app.post("/api/v1/plan/start")
    def plan_start_ep(req: PlanStartReq):
        """시작 판정 + 그 프로젝트의 7단계 표 (읽기)."""
        from .. import plan_tools
        return _plan_call("start", req, lambda p: plan_tools.start(req.issue_id, project=p))

    @app.post("/api/v1/plan/set")
    def plan_set_ep(req: PlanSetReq):
        """플랜 등록·태스크 추가/편집 — 상태·근거는 못 바꾼다(`plan_tools.set_plan`)."""
        from .. import plan_tools
        return _plan_call("set", req, lambda p: plan_tools.set_plan(
            req.issue_id, req.tasks, req.why, user_answer=req.user_answer, caller=f"8101:{p}",
            divergence=req.divergence, divergence_reason=req.divergence_reason, project=p,
            answer_context=req.answer_context))

    @app.post("/api/v1/plan/propose")
    def plan_propose_ep(req: PlanProposeReq):
        """플랜 제안 노트(`#963`) — 등록은 동의 뒤 plan/set."""
        from .. import plan_proposal
        return _plan_call("propose", req, lambda p: plan_proposal.propose(
            req.issue_id, req.tasks, req.checklist, req.why, autonomy=req.autonomy, project=p, strategy=req.strategy))

    @app.post("/api/v1/plan/autonomy")
    def plan_autonomy_ep(req: PlanAutonomyReq):
        """자율성 변경 + 대기 태스크 재제안(`#963`) — 본문은 동의 뒤 plan/set 이 바꾼다."""
        from .. import plan_proposal
        return _plan_call("autonomy", req, lambda p: plan_proposal.change_autonomy(
            req.issue_id, req.value, req.why, tasks=req.tasks))

    @app.post("/api/v1/plan/transition")
    def plan_transition_ep(req: PlanTransitionReq):
        """태스크 상태 전이 — 「작업중」은 그 프로젝트 트윈의 일감 잠금을 본다."""
        from .. import plan_tools
        return _plan_call("transition", req, lambda p: plan_tools.transition(
            req.issue_id, req.task_id, req.to, req.note, user_answer=req.user_answer, caller=f"8101:{p}",
            project=p))

    @app.post("/api/v1/interview/step")
    def interview_step_ep(req: InterviewStepReq):
        """착수 전 인터뷰 단계 기록(`#960`) — 순서·빈칸 규칙은 `interview.record`."""
        from .. import interview
        return _plan_call("interview_step", req, lambda p: interview.record(
            req.issue_id, req.step, req.result, req.user_answer, category=req.category,
            divergence=req.divergence, divergence_reason=req.divergence_reason, project=p,
            answer_context=req.answer_context))

    @app.post("/api/v1/interview/ask")
    def interview_ask_ep(req: InterviewAskReq):
        """질문 장부 등록(`#1040`) — 그 프로젝트 트윈의 장부에 쓴다."""
        from .. import interview_ledger
        return _plan_call("interview_ask", req, lambda p: interview_ledger.ask(
            interview_ledger.default_root(p), req.issue_id, req.stage, req.question, req.recommended,
            req.alternatives, req.confidence, req.gaps, prompt_id=req.prompt_id,
            require_prompt=interview_ledger.gate_enabled(p)))

    @app.post("/api/v1/interview/answer")
    def interview_answer_ep(req: InterviewAnswerReq):
        """결정 질문 답 기록(`#1057`) — 그 프로젝트 트윈의 장부를 닫고 일감에 결정 기록 노트."""
        from .. import interview
        return _plan_call("interview_answer", req, lambda p: interview.record_decision(
            req.issue_id, req.user_answer, answer_context=req.answer_context, divergence=req.divergence,
            divergence_reason=req.divergence_reason, project=p))

    @app.post("/api/v1/interview/prompt")
    def interview_prompt_ep(req: InterviewPromptReq):
        """입력 장부 한 건(`#1040`). [주의] 로그에는 길이만 — 원문은 장부에만 남는다."""
        from .. import interview_ledger
        bad = _mount_gate(req.project, require=True)
        if bad:
            return bad
        p = getattr(_mount_gate, "last", "") or req.project.strip()
        try:
            got = interview_ledger.record_prompt(interview_ledger.default_root(p), req.text,
                                                 session=req.session, source=req.source)
        except Exception as e:                               # noqa: BLE001
            got = {"ok": False, "why": f"{type(e).__name__}: {e}"}
        _tq_log(f"[ledger] prompt project={p} source={req.source or '-'} len={len(req.text)} → ok={got.get('ok')}",
                root)
        return got

    @app.post("/api/v1/interview/stop")
    def interview_stop_ep(req: InterviewStopReq):
        """멈춤 판정(`#1040` ②) — 잠금 활성 + 판정 resume/next + 정당 사유 없음이면 block. 오류는 막지 않는다."""
        from .. import interview_ledger, issue_lock, plan_tools
        bad = _mount_gate(req.project, require=True)
        if bad:
            return {**bad, "block": False}
        p = getattr(_mount_gate, "last", "") or req.project.strip()
        if not interview_ledger.gate_enabled(p):
            return {"ok": True, "block": False, "reason": f"{p} 관문 꺼짐(interview_gate)"}
        try:
            active = issue_lock.current(issue_lock.default_root(p))
            n = active["issue_id"] if active else None
            verdict = plan_tools.start(n, project=p, materials=False) if n else None
            got = interview_ledger.stop_check(interview_ledger.default_root(p), active_issue=n, verdict=verdict,
                                              session=req.session)
        except Exception as e:                               # noqa: BLE001 — fail-open
            got = {"block": False, "reason": f"판정 실패 {type(e).__name__}: {e}"[:200], "error": True}
        _tq_log(f"[ledger] stop project={p} session={req.session[:12] or '-'} → block={got.get('block')} "
                f"{str(got.get('reason') or '')[:160]}", root)
        return {"ok": True, **got}

    @app.post("/api/v1/interview/spec")
    def interview_spec_ep(req: InterviewSpecReq):
        """착수 전 인터뷰의 스펙 영역 기록(`#960`) — 모든 단계 뒤에만."""
        from .. import interview
        return _plan_call("interview_spec", req, lambda p: interview.write_spec(
            req.issue_id, req.content, req.user_answer, divergence=req.divergence,
            divergence_reason=req.divergence_reason, project=p, answer_context=req.answer_context))

    @app.post("/api/v1/signals")
    def writer_signal_ep(req: WriterSignalReq):
        """code-writer 신호 적재 (#206) — 요청자(`.33`) 직접 작업의 과정 휴리스틱을 받는다.

        신호 파일은 마스터의 트윈 디렉토리(`recipes/_signals.jsonl`)에 있으므로 마스터가
        대행한다 (`redmine/note` 와 같은 구조·같은 requester 스코프). 파이프라인 쪽 신호는
        work 의 merged 종결 훅(`patch_work_ep`, `#383`)이 직접 적재하므로 이 자리를 지나지 않는다.
        """
        from ..context_synth import signals as SG
        bad = _stamp_gate(req.project, work_id=req.work_id)
        if bad:
            return bad
        if not req.work_id:                     # 스탬프가 없으면 마운트를 강제한다 (위와 같은 규칙)
            bad = _mount_gate(req.project, require=True)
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
            stored = SG.append_signal(_paths_for(work_id=req.work_id), record)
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

    def _mount_gate(project: str, *, require: bool = False):
        """`MOUNT` 정책 표면의 관문 — 태그가 마운트와 다르면 **거부 응답**을 돌려준다.

        [중요] 경로를 풀지 않는다 — 트윈을 만지지 않는 표면(`claim`·`poll`·`works` 등재)도
        같은 판정을 써야 하므로, 판정과 경로 해석을 갈랐다. 통과면 `None`.
        [주의] 통과하면 해석된 마운트 이름을 `_mount_gate.last` 에 남긴다 — 태그를 안 보낸
        요청의 유효 프로젝트가 그 값이다(레지스트리를 두 번 읽지 않는다).
        [주의] 실측 2026-08-22 — 이 관문이 없어 **요청 표면이 열려 있었다**: 비마운트 프로젝트로
        work 를 등재하고 태스크를 넣을 수 있었다(막힌 것은 훅·색인 쪽뿐이었다).
        """
        from ..context_search.paths import resolve_mounted_only
        from ..projects.config import ConfigError
        if require and not (project or "").strip():
            # [중요] 태그 없음도 거절이다 (사용자 2026-08-22) — 마운트로 「가정」하는 순간
            #    판정 근거 없는 요청이 마운트 트윈에 쌓인다.
            try:
                mounted = resolve_mounted_only("").name
            except ConfigError:
                mounted = ""
            return tagging.reject_untagged(mounted)
        try:
            _mount_gate.last = resolve_mounted_only(project or "").name
            return None
        except ConfigError as e:
            _mount_gate.last = ""
            return tagging.reject(str(e), project=(project or "").strip())

    def _stamp_gate(project: str, work_id: str = "", work_meta=None):
        """`STAMP` 정책 표면의 대조 — 태그가 그 work 의 스탬프와 다르면 거부.

        [중요] **마운트와 비교하지 않는다** (`#210`) — 미종결 work 를 둔 채 활성을 바꿔도
        그 work 의 요청은 계속 처리돼야 한다. 통과면 `None`.
        """
        stamped = ""
        if work_meta:
            stamped = work_meta.get("project") or ""
        elif work_id:
            stamped = (idx.works.get(work_id) or {}).get("project") or ""
        why = tagging.check_stamp(project or "", stamped)
        if why:
            return {"ok": False, "status": "project_mismatch", "reason": why,
                    "project": (project or "").strip(), "work_project": stamped}
        return None

    def _mounted_paths(project: str):
        """요청의 태그를 **마운트와 대조**해 푼다 (`#243`). 거부는 예외로 올린다.

        [중요] **거부 형태는 200 + `ok:false` + 사유**다 (§12.5-c 확정). 409 를 쓰지 않는 이유는
        실측이다 — `ax-client` 는 [미연결] 시 지난 스냅샷으로 폴백하도록 되어 있어 **거절을
        장애로 오인해 낡은 결과를 돌려준다.** 그리고 500 은 더 나쁘다: 사유가 없다.
        [주의] 실측 2026-08-22 — 배선 전에는 `resolve(req.project or "")` 가 태그를 검사 없이
        따라, `project=NS`(비마운트) 요청이 `thesaurus.register` 까지 진입해 `open()` 에서
        **500** 으로 죽었다. 막은 것은 우리 코드가 아니라 systemd 샌드박스였다 —
        **의도된 방어가 아니다.**
        """
        from ..context_search.paths import resolve_mounted_only
        return resolve_mounted_only(project or "")

    def _ontology_proxy(req, operation: str):
        from .ontology_proxy import process
        bad = _mount_gate(req.project, require=True)
        if bad:
            return bad
        try:
            return process(_mounted_paths(req.project), operation, req)
        except Exception as e:                       # 코어의 거절 사유를 그대로 전달한다
            _tq_log(f"[ontology] {operation} 거부: {e}", root)
            return {"ok": False, "error": str(e), "project": req.project}

    @app.post("/api/v1/ontology/create-domain")
    def create_domain_ep(req: CreateDomainReq):
        return _ontology_proxy(req, "create-domain")

    @app.post("/api/v1/ontology/edit-item")
    def edit_ontology_item_ep(req: EditItemReq):
        return _ontology_proxy(req, "edit-item")

    @app.post("/api/v1/ontology/remove-item")
    def remove_ontology_item_ep(req: RemoveItemReq):
        return _ontology_proxy(req, "remove-item")

    @app.post("/api/v1/ontology/lock-item")
    def lock_ontology_item_ep(req: LockItemReq):
        return _ontology_proxy(req, "lock-item")

    @app.post("/api/v1/ontology/list-locked")
    def list_locked_ep(req: DomainReq):
        return _ontology_proxy(req, "list-locked")

    @app.post("/api/v1/ontology/unassigned-classes")
    def unassigned_classes_ep(req: UnassignedReq):
        return _ontology_proxy(req, "unassigned-classes")

    @app.post("/api/v1/ontology/sync")
    def sync_ontology_ep(req: SyncReq):
        return _ontology_proxy(req, "sync")

    def _workshops_proxy(req, *, check: bool):
        bad = _mount_gate(req.project, require=True)
        if bad:
            return bad
        try:
            # 태그를 다시 해석해, 조회 도중 마운트가 바뀌어도 다른 프로젝트로 접히지 않는다.
            paths = _mounted_paths(req.project)
            from ..projects.logic import list_workshops
            from ..projects.workshop_check import check_project_workshops
            return check_project_workshops(paths.name) if check else list_workshops(paths.name)
        except Exception as e:
            return {"ok": False, "error": str(e), "project": req.project}

    @app.post("/api/v1/workshops/list")
    def list_workshops_ep(req: ProjectReq):
        return _workshops_proxy(req, check=False)

    @app.post("/api/v1/workshops/check-clean")
    def check_workshops_clean_ep(req: ProjectReq):
        return _workshops_proxy(req, check=True)

    @app.post("/api/v1/thesaurus/resolve")
    def resolve_terms_ep(req: ResolveTermsReq):
        return _ontology_proxy(req, "resolve-terms")

    @app.post("/api/v1/ontology/edit-domain-field")
    def edit_domain_field_ep(req: EditDomainFieldReq):
        return _ontology_proxy(req, "edit-domain-field")

    @app.post("/api/v1/ontology/list-log-tags")
    def list_log_tags_ep(req: RequiredDomainReq):
        return _ontology_proxy(req, "list-log-tags")

    @app.post("/api/v1/ontology/set-log-tag")
    def set_log_tag_ep(req: SetLogTagReq):
        return _ontology_proxy(req, "set-log-tag")

    @app.post("/api/v1/ontology/remove-log-tag")
    def remove_log_tag_ep(req: RemoveLogTagReq):
        return _ontology_proxy(req, "remove-log-tag")

    @app.post("/api/v1/ontology/staging-begin")
    def staging_begin_ep(req: RequiredDomainReq):
        return _ontology_proxy(req, "staging-begin")

    @app.post("/api/v1/ontology/staging-commit")
    def staging_commit_ep(req: RequiredDomainReq):
        return _ontology_proxy(req, "staging-commit")

    @app.post("/api/v1/ontology/staging-discard")
    def staging_discard_ep(req: RequiredDomainReq):
        return _ontology_proxy(req, "staging-discard")

    @app.post("/api/v1/ontology/staging-status")
    def staging_status_ep(req: DomainReq):
        return _ontology_proxy(req, "staging-status")

    @app.post("/api/v1/ontology/rename-domain")
    def rename_domain_ep(req: RenameDomainReq):
        return _ontology_proxy(req, "rename-domain")

    @app.post("/api/v1/ontology/rename-class")
    def rename_class_ep(req: RenameClassReq):
        return _ontology_proxy(req, "rename-class")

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
        bad = _mount_gate(req.project, require=True)     # 태그 없음도 거절 (사용자 2026-08-22)
        if bad:
            _tq_log(f"[thesaurus] 거부 — {bad['status']}", root)
            return {**bad, "class": req.class_name, "term": req.term}
        try:
            paths = _mounted_paths(req.project)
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
        bad = _mount_gate(req.project, require=True)     # 태그 없음도 거절 (사용자 2026-08-22)
        if bad:
            _tq_log(f"[thesaurus] 거부 — {bad['status']}", root)
            return {**bad, "term": req.term}
        try:
            paths = _mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[thesaurus] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "term": req.term, "project": req.project}
        status = th.ignore(paths, req.term)
        _tq_log(f"[thesaurus] not-a-class '{req.term}' → {status} ({paths.name})", root)
        return {"ok": status != "not_found", "status": status,
                "term": req.term, "project": paths.name}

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
            paths = _mounted_paths(req.project)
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

    @app.post("/api/v1/recipes/search")
    def recipes_ep(req: RecipeSearchReq):
        """합성된 레시피 검색 — 요청자(`.33`) 대행 (`#267`).

        [중요] **경로 권위는 마스터다.** 레시피는 마스터 트윈(`<프로젝트>/recipes/`)에 있고
        요청자 기계엔 그 디렉토리가 없다 — `signals`·`history` 와 같은 대행 구조다.
        [주의] 읽기인데 마운트를 대조하는 이유: **답의 정확성이 프로젝트에 달렸다.** 남의
        프로젝트 레시피를 돌려주면 빈 결과보다 나쁘다.
        [중요] **읽기인데 POST 인 이유는 질의가 한글이기 때문이다** (사용자 지적 2026-08-23).
        URL 에 넣으면 퍼센트 인코딩으로 저널이 못 읽게 되고 손으로 curl 하면 깨진다 —
        이 저장소 관례도 이미 본문이다(`POST /api/v1/search/combined`).
        """
        from ..context_synth import recipes_read as RR
        from ..projects.config import ConfigError
        try:
            paths = _mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[recipes] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "project": req.project}
        out = RR.find(paths, req.query, req.n)
        _tq_log(f"[recipes] '{req.query[:40]}' → {len(out.get('matches') or [])}건 "
                f"(총 {out.get('total_recipes')}) ({paths.name})", root)
        return {**out, "project": paths.name}

    @app.get("/api/v1/anti_patterns")
    def anti_patterns_ep(project: str = ""):
        """안티패턴 카탈로그 — *"이 프로젝트에서 거절당한 접근"* (`#267`).

        [중요] `exists=False` 로 **「없음」을 명시**한다 — 빈 값만 돌려주면 부르는 쪽이
        고장과 구분할 수 없다(원전 규약 그대로).
        """
        from ..context_synth import recipes_read as RR
        from ..projects.config import ConfigError
        try:
            paths = _mounted_paths(project)
        except ConfigError as e:
            _tq_log(f"[anti-pattern] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "project": project}
        out = RR.anti_patterns(paths)
        _tq_log(f"[anti-pattern] 카탈로그 조회 exists={out.get('exists')} ({paths.name})", root)
        return {**out, "project": paths.name}

    # ── 수정 항목 (`#629`, 사용자 요청 2026-09-16) ────────────────────────────
    #    `.33` 이 번호(`R12`·`P3`·`H12`)로 리뷰·플랜·건강도를 받아 가고 사람의 결정을 되돌린다.
    #    [중요] 경로가 `/api/v1` 밖이다 — 본문·수정 행이 실린다(`auth.REQUESTER_SCOPE` 주석).
    #    [중요] 거부는 다른 대행과 같이 **200 + `ok:false` + 사유**다(§12.5-c).
    @app.get("/fixes")
    def fixes_list_ep(project: str = "", issue: int = 0, serial: str = "", since: str = "",
                      until: str = "", open_only: bool = False, author: str = ""):
        """번호 붙은 리뷰·플랜과 건강도 요약을 돌려준다.

        `#1180` — 쿼리 필터(일감·번호·기간·미결만 · `#1181` 작성자)는 `fix_index.filter_docs` 하나가 건다. 없으면 전체다.
        """
        from .. import health_check
        from ..context_synth import fix_index as FX
        from ..projects.config import ConfigError
        try:
            paths = _mounted_paths(project)
        except ConfigError as e:
            _tq_log(f"[fix] 목록 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e), "project": project}
        try:
            out = FX.list_docs(paths.root, candidate_details=True,
                               logf=lambda m: _tq_log(f"{m} ({paths.name})", root))
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 목록 실패 — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        if paths.diagnostic_db.is_file():
            try:
                health = health_check.suspects(paths)
                out["docs"].extend(
                    {"serial": f["label"], "kind": "health", "items": 1, "path": x["path"],
                     "unit": f["unit"], "score": f["score"], "states": {f["status"]: 1}, "stale": x["stale"],
                     "review": f.get("review")}
                    for x in health["files"] for f in x["findings"]
                )
            except Exception as e:                           # noqa: BLE001 — 리뷰·플랜 목록은 내보낸다
                _tq_log(f"[fix] 건강도 목록 실패 — {e} ({paths.name})", root)
                out["health_error"] = "건강도 목록을 읽지 못했다. 마스터 로그를 확인한다."
        flt = {k: v for k, v in (("issue", issue), ("serial", serial), ("since", since),
                                 ("until", until), ("open_only", open_only), ("author", author)) if v}
        if flt:
            total = len(out["docs"])
            try:
                out["docs"] = FX.filter_docs(paths.root, out["docs"], **flt)
            except ValueError as e:
                _tq_log(f"[fix] 목록 필터 거부 — {e} ({paths.name})", root)
                return {"ok": False, "status": "bad_filter", "reason": str(e), "project": paths.name}
            out["filter"] = flt
            _tq_log(f"[fix] 목록 필터 {flt} — {total}건 중 {len(out['docs'])}건 ({paths.name})", root)
        _tq_log(f"[fix] 목록 {len(out['docs'])}건 ({paths.name})", root)
        return {"ok": True, **out, "project": paths.name}

    @app.get("/fixes/{serial}")
    def fixes_get_ep(serial: str, project: str = ""):
        """문서 하나 — 항목(파일·라인·설명·권장 수정)과 본문 전체. `.33` 이 내려받는 자리."""
        from .. import health_check
        from ..context_synth import fix_index as FX
        from ..projects.config import ConfigError
        try:
            paths = _mounted_paths(project)
        except ConfigError as e:
            _tq_log(f"[fix] 내려받기 거부 {serial} — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e), "project": project}
        is_health = serial.strip().upper().startswith("H")
        try:
            if is_health:
                out = health_check.get(paths, serial)
            else:
                out = FX.get_doc(paths.root, serial)
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 내려받기 실패 {serial} — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        except Exception as e:                               # noqa: BLE001
            if not is_health:
                raise
            _tq_log(f"[fix] 건강도 내려받기 실패 {serial} — {e} ({paths.name})", root)
            return {"ok": False, "status": "health_error", "reason": "건강도 기록을 읽지 못했다", "project": paths.name}
        _tq_log(f"[fix] 내려받기 {serial} → "
                f"{'항목 ' + str(out.get('items')) + '건' if out.get('ok') else out.get('reason')} "
                f"({paths.name})", root)
        return {**out, "project": paths.name}

    @app.post("/fixes/candidates/dismiss")
    def fixes_candidates_dismiss_ep(req: FixCandidatesDismissReq):
        """기각 후보 일괄 기각 (`#967`) — 사람이 고른 뒤에만 온다. 태그 없음도 거절(쓰기 대행 공통).

        [주의] `/fixes/{item}/status` 보다 **먼저** 선언한다 — 경로 모양이 달라 겹치지는 않지만
        고정 경로를 앞에 두는 것이 이 파일의 관례다.
        """
        from ..context_synth import dismissal_candidates as DC
        from ..context_synth import fix_index as FX
        bad = _mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[fix] 일괄 기각 거부 — {bad.get('reason')}", root)
            return bad
        paths = _mounted_paths(req.project)
        _tq_log(f"[fix] 일괄 기각 요청 {len(req.items)}건 by={req.by or '-'} ({paths.name})", root)
        try:
            out = DC.dismiss_candidates(paths.root, req.items, by=req.by,
                                        logf=lambda m: _tq_log(f"{m} ({paths.name})", root))
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 일괄 기각 실패 — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        return {**out, "project": paths.name}

    @app.post("/fixes/review-tickets")
    def fixes_review_tickets_ep(req: FixReviewTicketsReq):
        """고른 리뷰 항목을 리뷰 문서별로 묶어 Redmine 일감을 만든다 (`#1177`) — 기본은 미리보기.

        [중요] 사람이 미리보기를 보고 승인한 뒤에만 `confirm: true` 로 다시 온다. 태그 없음·비마운트는
        다른 쓰기 대행과 같이 200 + `ok:false` 로 거절한다. 일감 쓰기는 `redmine.create_issue` 하나다.
        """
        from ..context_synth import fix_index as FX
        from ..context_synth import review_tickets as RT
        bad = _mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[fix] 리뷰 대응 일감 거부 — {bad.get('reason')}", root)
            return bad
        paths = _mounted_paths(req.project)
        mode = "생성" if req.confirm is True else "미리보기"
        _tq_log(f"[fix] 리뷰 대응 일감 {mode} 요청 {len(req.items)}건 by={req.by or '-'} "
                f"마일스톤={req.milestone or '-'} ({paths.name})", root)
        try:
            out = RT.create_review_tickets(paths, req.items, confirm=req.confirm is True, by=req.by,
                                           milestone=req.milestone)
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 리뷰 대응 일감 실패 — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        for g in out.get("groups", []):
            _tq_log(f"[fix] 리뷰 대응 일감 {g.get('review')} {g.get('status')}"
                    f"{' #' + str(g['issue']) if g.get('issue') else ''}"
                    f" 항목 {len(g.get('items') or [])}건"
                    f"{' — ' + str(g['reason']) if g.get('reason') else ''} ({paths.name})", root)
        if out.get("reason") or out.get("rejected"):
            _tq_log(f"[fix] 리뷰 대응 일감 {mode} ok={out.get('ok')} 거절 {len(out.get('rejected') or [])}건"
                    f"{' — ' + str(out['reason']) if out.get('reason') else ''} ({paths.name})", root)
        return {**out, "project": paths.name}

    @app.post("/fixes/{item}/status")
    def fixes_status_ep(item: str, req: FixStatusReq):
        """사람이 정한 상태 또는 H 번호 검토를 기록한다. 요청 프로젝트 태그가 필요하다."""
        from .. import health_check
        from ..context_synth import fix_index as FX
        bad = _mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[fix] 상태 거부 {item} — {bad.get('reason')}", root)
            return bad
        paths = _mounted_paths(req.project)
        is_health = item.strip().upper().startswith("H")
        try:
            if is_health and req.state == "review":
                if req.review is None:
                    return {"ok": False, "reason": "검토 결과(review)가 필요하다", "project": paths.name}
                out = health_check.record_review(paths, item, **req.review.model_dump())
            elif is_health:
                out = health_check.set_state(paths, item, req.state, note=req.note, by=req.by,
                                             branch=req.branch, commit=req.commit)
            else:
                out = FX.set_status(paths.root, item, req.state, note=req.note, by=req.by,
                                    branch=req.branch, commit=req.commit,
                                    logf=lambda m: _tq_log(f"{m} ({paths.name})", root))
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 상태 기록 실패 {item} — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        except Exception as e:                               # noqa: BLE001
            if not is_health:
                raise
            _tq_log(f"[fix] 건강도 상태 기록 실패 {item} — {e} ({paths.name})", root)
            return {"ok": False, "status": "health_error", "reason": "건강도 상태를 기록하지 못했다", "project": paths.name}
        if not out.get("ok"):
            _tq_log(f"[fix] 상태 거절 {item} {req.state} — {out.get('reason')} ({paths.name})", root)
        return {**out, "project": paths.name}

    @app.post("/api/v1/anti_patterns/notify")
    def anti_patterns_notify_ep(req: AntiPatternNotifyReq):
        """리더가 머지한 _distribute_failures.md 신규 엔트리 알림.

        finalize_work_impl 가 머지 commit 에서 .claude/recipes/_distribute_failures.md
        변경 감지 시 호출. 서버는 audit log + tasks 폴더의 누적 노트 파일에 한 줄 append.
        """
        from datetime import datetime as _dt
        ts = _dt.now().isoformat(timespec='seconds')
        titles_join = ", ".join(req.titles) if req.titles else "(헤더 없음)"
        _tq_log(f"[anti-pattern] work={req.work_id} commit={req.commit_sha[:8] if req.commit_sha else '-'} "
                f"titles={titles_join} summary={req.summary[:120]!r}", root)
        # audit log 파일에 한 줄 누적
        try:
            audit_fp = _tasks_dir(root) / "_anti_patterns_audit.md"
            header = ""
            if not audit_fp.exists():
                header = ("# Anti-Pattern Audit Log\n\n"
                         "리더가 review 단계에서 발견·수정 후 메인 머지한 분산 워커 함정 기록.\n"
                         "각 줄은 work_id, commit, 추가 엔트리 제목.\n\n")
            line = (f"- `{ts}` work=`{req.work_id}` commit=`{req.commit_sha[:8] if req.commit_sha else '-'}` "
                    f"entries={titles_join}"
                    + (f" — {req.summary}" if req.summary else "")
                    + "\n")
            with open(audit_fp, 'a', encoding='utf-8') as f:
                if header:
                    f.write(header)
                f.write(line)
        except Exception as e:
            _tq_log(f"[anti-pattern] audit log write 실패: {e}", root)
        return {"ok": True, "work_id": req.work_id, "logged_at": ts,
                "titles_count": len(req.titles)}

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

def _tasks_snapshot(idx, work_id: str | None = None) -> list:
    """`#970` D15 — 큐 잠금 안에서 만든 태스크 목록 사본. 요청 스레드가 잠금 없이 `idx.tasks.values()` 를
    돌면 다른 요청의 변경과 겹쳐 「dictionary changed size during iteration」 이 날 수 있다."""
    with idx.lock:
        return [t for t in idx.tasks.values() if work_id is None or t.get("work_id") == work_id]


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
