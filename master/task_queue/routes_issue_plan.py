"""Issue flow, plan and interview proxy routes for the task queue HTTP server (`#1226`).

The requester's issue start/finish/pause/cancel, plan and interview ledger
calls. Methods, paths, request models, responses and status codes are those of
the routes formerly declared in `server.py`; only the registration point and the
request models' home moved (`#1218` D2).
"""

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

from .gates import ServerContext
from .persistence import _tq_log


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


class IssueStartReq(_IssueReq):
    branch: str = ""
    start_rev: str = ""
    check_only: bool = False
    prompt_id: str = ""              # #1479 — 분산하지 않겠다고 답한 턴의 입력 번호


class IssueActiveReq(BaseModel):
    """`#1479` — 수정 전 훅이 시작한 일감의 번호를 묻는다. `work_id` 는 분산작업 브랜치에서만 준다(`#1498`)."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    work_id: str = ""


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
    open_decisions: list | None = None   # #1056 — 스펙 열린 결정의 미룬 줄(D1..Dn) 처리 지정
    prompt_id: str = ""              # #1479 — 지금 턴의 입력 번호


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
    inherited_constraints: list | str | None = None   # #1190 — 판정은 interview.record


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
    kind: str = "input"            # #1340 — "choice" = 선택지 창(AskUserQuestion) 선택
    master: bool = False           # #1493 — 마스터 세션의 입력. 마운트와 무관하게 AXCluster 장부에도 적는다


class InterviewStopReq(BaseModel):
    """`#1040` — Stop 훅이 「지금 턴을 끝내도 되나」를 묻는다."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    session: str = ""
    stop_hook_active: bool = False
    master: bool = False                    # #1493 — 마스터 세션. AXCluster 의 잠금·장부로 판정한다
    seen: list[str] = []                    # #1343 R1121-56 — Stop 훅이 출력한 가드 실패 고지 ID(표시 확인)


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
    content: str = ""                                     # #1273 — spec 질문의 스펙 본문(여섯 항목)


class InterviewShownReq(_IssueReq):
    """`#1479` — 결과나 초안을 사용자에게 보였다."""
    key: str
    session: str = ""
    prompt_id: str = ""
    after: str = ""


class InterviewSaidReq(_IssueReq):
    """`#1479` — 보인 것에 사용자가 한 말을 입력 번호로 찾는다."""
    prompt_id: str
    key: str
    what: str
    earlier: bool = False


def _not_between(work: dict, project: str, work_id: str) -> str:
    """이 분산작업이 사이클 사이가 아닌 까닭. 사이클 사이면 빈 글이다."""
    from .. import cycle_block as CB
    from ..ticket_block import TicketError
    if not work.get("tickets") or str(work.get("project") or "") != project:
        return "이 프로젝트의 티켓 분산 작업이 아니다"
    if work.get("merge_status") == "merged":
        return "이미 메인 브랜치에 적용한 작업이다"
    try:
        CB.between(CB.load(CB.port(), int(work.get("redmine_issue_id") or 0), work_id)[1])
    except (CB.ParentError, TicketError) as e:
        return str(e)
    return ""


def register(app: FastAPI, ctx: ServerContext) -> None:
    """Declare the seventeen issue, plan and interview routes on `app`."""
    # 옮겨 온 본문이 글자 그대로 쓰는 이름 — 로그 기록 위치(#1226)
    root = ctx.root

    # ── 일감 흐름·플랜 대행 (`#884` T6) ───────────────────────────────────────
    # [중요] 잠금·마감 추적은 **프로젝트 트윈**에 쓴다 → 정책 `MOUNT` + 태그 필수(`ctx._mount_gate(require=True)`).
    #    거절은 200 + ok:false(`no_project_tag`·`not_mounted`) 이고, 흐름 거절(플랜·잠금)도 200 + ok:false 다.
    # [주의] 여기 오는 것은 기록뿐이다 — 요청자 저장소의 git 은 만지지 않는다(그쪽 worktree 몫).
    #    `#933` — 마감만은 프로젝트의 Gitea 저장소(`track.bare_path`)를 **읽어** 범위를 확인한 뒤 등록한다.
    # 🔴 `#931` — `requester: master` 프로젝트(AXCluster)의 issue 넷은 `issue_infra._remote_setup` 이 거절한다
    #    (200 + ok:false · `step: requester`). 작성 계열은 `ax-projects` 도구에서만 기록된다. plan 셋은 그대로다.
    @app.post("/api/v1/issue/start")
    def issue_start_ep(req: IssueStartReq):
        """요청자 일감 시작 기록 — 플랜 판정 · 분산 제안의 답 · 잠금 · 시작 노트 (`check_only` 는 쓰기 0)."""
        from .. import distribute_ask, interview_ledger, issue_remote
        return ctx._issue_call("start", req, lambda p: distribute_ask.start(
            req.issue_id, req.prompt_id, req.check_only,
            lambda only: issue_remote.infra_start(p, req.issue_id, branch=req.branch, start_rev=req.start_rev, check_only=only),
            root=interview_ledger.default_root(p), getter=issue_remote.default_getter, noter=issue_remote.default_noter))

    @app.post("/api/v1/issue/active")
    def issue_active_ep(req: IssueActiveReq):
        """시작한 일감의 번호(`#1479`, 읽기) — 요청자의 수정 전 훅이 묻는다. 없으면 0.

        `work_id` 를 주면 그 작업이 사이클 사이인지도 답한다(`#1498`). `config` 가 거짓이면 까닭은 `config_why` 다.
        """
        from .. import issue_lock
        bad, project = ctx._mount_gate(req.project, require=True)
        if bad:
            return bad
        try:
            active = issue_lock.current(issue_lock.default_root(project))
        except issue_lock.IssueLockError as e:
            return {"ok": False, "status": "lock_unreadable", "why": str(e)}
        out = {"ok": True, "issue_id": active["issue_id"] if active else 0}
        if req.work_id:
            why = _not_between(dict(ctx.idx.works.get(req.work_id) or {}), project, req.work_id)
            out.update(config=not why, config_why=why)
        return out

    @app.post("/api/v1/issue/finish")
    def issue_finish_ep(req: IssueFinishReq):
        """요청자 일감 종료 기록 — 마감 추적 등록 · 리뷰 연결 · 잠금 해제 · 「리뷰 요청」 노트."""
        from .. import issue_infra as INF
        return ctx._issue_call("finish", req, lambda p: INF.infra_finish(
            p, req.issue_id, base=req.base, end=req.end, hashes=req.hashes, subjects=req.subjects,
            check_only=req.check_only))

    @app.post("/api/v1/issue/pause")
    def issue_pause_ep(req: IssuePauseReq):
        """요청자 일감 보류 기록 — 잠금 보류 · 「보류」 노트."""
        from .. import issue_infra as INF
        return ctx._issue_call("pause", req, lambda p: INF.infra_pause(p, req.issue_id, end=req.end))

    @app.post("/api/v1/issue/cancel")
    def issue_cancel_ep(req: IssueCancelReq):
        """요청자 일감 취소 — `confirm=false` 는 미리보기, 승인 시 잠금 해제 · 「취소」 노트."""
        from .. import issue_infra as INF
        return ctx._issue_call("cancel", req, lambda p: INF.infra_cancel(
            p, req.issue_id, confirm=req.confirm, delete_branch=req.delete_branch,
            branch_exists=req.branch_exists, commits=req.commits, local_only=req.local_only))

    @app.post("/api/v1/plan/start")
    def plan_start_ep(req: PlanStartReq):
        """시작 판정 + 그 프로젝트의 7단계 표 (읽기)."""
        from .. import plan_tools
        return ctx._plan_call("start", req, lambda p: plan_tools.start(req.issue_id, project=p))

    @app.post("/api/v1/plan/set")
    def plan_set_ep(req: PlanSetReq):
        """플랜 등록·태스크 추가/편집 — 상태·근거는 못 바꾼다(`plan_tools.set_plan`)."""
        from .. import plan_tools
        return ctx._plan_call("set", req, lambda p: plan_tools.set_plan(
            req.issue_id, req.tasks, req.why, user_answer=req.user_answer, caller=f"8101:{p}",
            divergence=req.divergence, divergence_reason=req.divergence_reason, project=p,
            answer_context=req.answer_context))

    @app.post("/api/v1/plan/propose")
    def plan_propose_ep(req: PlanProposeReq):
        """플랜 제안 노트(`#963`) — 등록은 동의 뒤 plan/set."""
        from .. import plan_proposal
        return ctx._plan_call("propose", req, lambda p: plan_proposal.propose(
            req.issue_id, req.tasks, req.checklist, req.why, autonomy=req.autonomy, project=p, strategy=req.strategy,
            open_decisions=req.open_decisions, prompt_id=req.prompt_id))

    @app.post("/api/v1/plan/autonomy")
    def plan_autonomy_ep(req: PlanAutonomyReq):
        """자율성 변경 + 대기 태스크 재제안(`#963`) — 본문은 동의 뒤 plan/set 이 바꾼다."""
        from .. import plan_proposal
        return ctx._plan_call("autonomy", req, lambda p: plan_proposal.change_autonomy(
            req.issue_id, req.value, req.why, tasks=req.tasks))

    @app.post("/api/v1/plan/transition")
    def plan_transition_ep(req: PlanTransitionReq):
        """태스크 상태 전이 — 「작업중」은 그 프로젝트 트윈의 일감 잠금을 본다."""
        from .. import plan_tools
        return ctx._plan_call("transition", req, lambda p: plan_tools.transition(
            req.issue_id, req.task_id, req.to, req.note, user_answer=req.user_answer, caller=f"8101:{p}",
            project=p))

    @app.post("/api/v1/interview/step")
    def interview_step_ep(req: InterviewStepReq):
        """착수 전 인터뷰 단계 기록(`#960`) — 순서·빈칸 규칙은 `interview.record`."""
        from .. import interview
        return ctx._plan_call("interview_step", req, lambda p: interview.record(
            req.issue_id, req.step, req.result, req.user_answer, category=req.category,
            divergence=req.divergence, divergence_reason=req.divergence_reason, project=p,
            answer_context=req.answer_context, inherited_constraints=req.inherited_constraints))

    @app.post("/api/v1/interview/ask")
    def interview_ask_ep(req: InterviewAskReq):
        """질문 장부 등록(`#1040`) — 그 프로젝트 트윈의 장부에 쓴다. 인터뷰 단계 순서를 먼저 본다(`#1273`)."""
        from .. import interview, interview_ledger, spec_cases

        def ask(p):
            interview.ask_order(req.issue_id, req.stage)
            return interview_ledger.ask(
                interview_ledger.default_root(p), req.issue_id, req.stage, req.question, req.recommended,
                req.alternatives, req.confidence, req.gaps, prompt_id=req.prompt_id,
                require_prompt=interview_ledger.gate_enabled(p), content=req.content,
                executable=spec_cases.runs_cases(p))            # #1366
        return ctx._plan_call("interview_ask", req, ask)

    @app.post("/api/v1/interview/answer")
    def interview_answer_ep(req: InterviewAnswerReq):
        """결정 질문 답 기록(`#1057`) — 그 프로젝트 트윈의 장부를 닫고 일감에 결정 기록 노트."""
        from .. import interview
        return ctx._plan_call("interview_answer", req, lambda p: interview.record_decision(
            req.issue_id, req.user_answer, answer_context=req.answer_context, divergence=req.divergence,
            divergence_reason=req.divergence_reason, project=p))

    @app.post("/api/v1/interview/prompt")
    def interview_prompt_ep(req: InterviewPromptReq):
        """입력 장부 한 건(`#1040`). [주의] 로그에는 길이만 — 원문은 장부에만 남는다.

        `#1493` — 마스터 세션(`master`)의 입력은 AXCluster 장부에 늘 적고, 태그가 마운트와 맞는 게임 프로젝트면
        같은 번호로 그 장부에도 적는다. 게임 장부에만 적지 못했으면 `mounted_why` 로 까닭을 돌려준다.
        """
        from .. import interview_ledger as IL
        bad, project = ctx._mount_gate(req.project, require=True)
        if bad and not req.master:
            return bad

        def put(p, prompt_id=""):
            try:
                got = IL.record_prompt(IL.default_root(p), req.text, session=req.session, source=req.source,
                                       kind=req.kind, prompt_id=prompt_id)
            except Exception as e:                           # noqa: BLE001
                got = {"ok": False, "why": f"{type(e).__name__}: {e}"}
            _tq_log(f"[ledger] prompt project={p} source={req.source or '-'} kind={req.kind} len={len(req.text)} "
                    f"master={req.master} → ok={got.get('ok')}", root)
            return got

        if not req.master:
            return put(project or req.project.strip())
        got = put(IL.HOME_PROJECT)
        if bad:
            why = str(bad.get("status") or "not_mounted")
            _tq_log(f"[ledger] prompt tag={req.project.strip() or '-'} master=True → {why}", root)
            return {**got, "mounted_why": f"{req.project.strip() or '태그 없음'} {why}"}
        if project and project != IL.HOME_PROJECT:
            also = put(project, got.get("id", ""))
            if not also.get("ok"):
                got["mounted_why"] = f"{project} {also.get('why', '')}"
        return got

    def _said(op, req, fn):
        from .. import interview_ledger, user_said

        def run(p):
            try:
                return fn(user_said, interview_ledger.default_root(p))
            except user_said.SaidError as e:
                return {"ok": False, "issue_id": req.issue_id, "status": "said_refused", "why": str(e)}
        return ctx._plan_call(op, req, run)

    @app.post("/api/v1/interview/shown")
    def interview_shown_ep(req: InterviewShownReq):
        """보인 기록(`#1479`) — 그 프로젝트 트윈의 장부에 쓴다."""
        return _said("interview_shown", req, lambda us, r: us.shown(
            r, req.key, session=req.session, prompt_id=req.prompt_id, after=req.after))

    @app.post("/api/v1/interview/said")
    def interview_said_ep(req: InterviewSaidReq):
        """사용자가 한 말의 원문(`#1479`). 로그에는 되고 안 된 것과 사유만 남는다."""
        return _said("interview_said", req, lambda us, r: us.said(
            r, req.prompt_id, req.key, req.what, earlier=req.earlier))

    @app.post("/api/v1/interview/stop")
    def interview_stop_ep(req: InterviewStopReq):
        """멈춤 판정(`#1040` ②) — 잠금 활성 + 판정 resume/next + 정당 사유 없음이면 block. 오류는 막지 않는다."""
        from .. import interview_ledger, issue_lock, plan_tools
        if req.master:                                       # #1493 — 마스터 일감은 마운트와 무관하다
            p = interview_ledger.HOME_PROJECT
        else:
            bad, project = ctx._mount_gate(req.project, require=True)
            if bad:
                return {**bad, "block": False}
            p = project or req.project.strip()
        if req.seen:                                         # 표시 확인 — 판정 없이 보인 것으로만 적는다
            try:
                n_seen = interview_ledger.guard_seen(interview_ledger.default_root(p), req.session, req.seen)
            except Exception as e:                           # noqa: BLE001 — 못 적으면 다음 Stop 에 다시 실린다
                return {"ok": False, "block": False, "why": f"{type(e).__name__}: {e}"[:200]}
            _tq_log(f"[ledger] guard seen project={p} session={req.session[:12] or '-'} → {n_seen}", root)
            return {"ok": True, "block": False, "seen": n_seen}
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
        from .. import interview, spec_cases
        return ctx._plan_call("interview_spec", req, lambda p: interview.write_spec(
            req.issue_id, req.content, req.user_answer, divergence=req.divergence,
            divergence_reason=req.divergence_reason, project=p, answer_context=req.answer_context,
            executable=spec_cases.runs_cases(p)))           # #1366
