"""Request gates and shared state for the task queue HTTP server."""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request

from . import tagging
from .persistence import TaskIndex, _tq_log


@dataclass(frozen=True)
class ServerContext:
    """Shared queue state for HTTP route registration."""

    root: Path
    idx: TaskIndex

    def _paths_for(self, work_meta=None, work_id: str = ""):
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
            proj = (self.idx.works.get(work_id) or {}).get("project") or ""
        return resolve(proj or "")

    def _history_issue_link(self, target, issue_id) -> dict:
        """🔴 `#979` — 기록의 일감 연결: 준 번호(`provided`) → 그 프로젝트의 진행 중 일감 잠금(`issue_lock`)
        → 없음. 연결되면 그 시점 스냅샷을 붙인다. 잠금·스냅샷 실패는 기록을 막지 않는다."""
        n, source = int(issue_id or 0), "provided"
        if n <= 0:
            try:
                from .. import issue_lock
                cur = issue_lock.current(target.root)
                n, source = int((cur or {}).get("issue_id") or 0), "issue_lock"
            except Exception as e:                           # noqa: BLE001 — 연결 없음으로 둔다
                _tq_log(f"[history] 일감 잠금 조회 실패 — 연결 없음 ({type(e).__name__})", self.root)
                n = 0
        if n <= 0:
            return {}
        try:
            from .. import issue_snapshot
            snap = issue_snapshot.snapshot(n)
        except Exception as e:                               # noqa: BLE001
            snap = {"issue_id": n, "status": "fetch_failed", "why": f"{type(e).__name__}: {str(e)[:120]}"}
        return {"issue_id": n, "issue_id_source": source, "issue_snapshot": snap}

    @staticmethod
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

    def work_ticket(self, request: Request, issue_id: int) -> tuple[dict, dict]:
        """분산 작업 하위 티켓의 권한을 큐와 대조한다 (`#1386`) → (배정된 태스크, 일감).

        권한이 맞아도 그 태스크를 그 워커가 그 epoch 로 맡고 있을 때만 통과한다 — 배정이 끝나면 권한도 끝난다.
        """
        from .. import redmine
        from .. import ticket_block as TB

        grant = getattr(request.state, "work_ticket_grant", None)
        if grant is None or grant.issue_id != issue_id:
            raise HTTPException(403, "work ticket assignment required")
        with self.idx.lock:
            task = dict(self.idx.tasks.get(grant.task_id) or {})
        if (task.get("status") != "claimed" or task.get("worker_id") != grant.worker
                or int(task.get("epoch") or 0) != grant.epoch or int(task.get("ticket_id") or 0) != issue_id):
            raise HTTPException(403, "work ticket assignment is no longer active")
        issue = redmine.get_issue(issue_id, include_private=False)
        if "error" in issue:
            raise HTTPException(502, "work ticket lookup failed")
        try:
            marker = TB.marker(issue.get("description") or "")
        except TB.TicketError:
            marker = None
        if (marker is None or marker.kind != "child" or not marker.key.startswith(f"{task['work_id']}:")
                or not marker.key.endswith(f":{grant.task_id}")):
            raise HTTPException(403, "assigned issue is not the ticket of this task")
        return task, issue

    @staticmethod
    def node_git(root_id: int):
        """`#1095` — 배정 Root 일감의 프로젝트 저장소(종전 `SELF_PROJECT` 고정)."""
        from .. import issue_infra, redmine, wayfinder_project

        try:
            project = wayfinder_project.for_root(root_id, rm=redmine)
        except wayfinder_project.RootProjectRefused as error:
            raise HTTPException(409, f"node project refused: {error}")
        try:
            git, _, main = issue_infra.span_source(project.name)
        except issue_infra.SpanError:
            raise HTTPException(502, "node repository lookup failed")
        return git, main

    def _issue_gate(self, op: str, req):
        bad, project = self._mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[issue] {op} #{req.issue_id} 거절 {bad.get('status')} project={req.project or '-'}", self.root)
        return bad, project

    def _issue_done(self, op: str, req, got: dict) -> dict:
        _tq_log(f"[issue] {op} #{req.issue_id} project={req.project} → ok={got.get('ok')}"
                + (f" step={got.get('step')} why={str(got.get('why') or '')[:200]}" if not got.get("ok") else "")
                + (f" done={','.join(got.get('done') or [])}" if got.get("done") else ""), self.root)
        return got

    def _issue_call(self, op: str, req, fn):
        bad, project = self._issue_gate(op, req)
        if bad:
            return bad
        try:
            got = fn(project or req.project.strip())
        except Exception as e:                               # noqa: BLE001 — 500 이 아니라 사유
            got = {"ok": False, "issue_id": req.issue_id, "step": "error",
                   "why": f"{type(e).__name__}: {e}"}
        return self._issue_done(op, req, got)

    def _plan_call(self, op: str, req, fn):
        """플랜 도구 — 규칙 거절(`PlanError`)은 200 + ok:false + 사유(`plan_refused`)."""
        from .. import interview as IV
        from .. import interview_categories as IC
        from .. import interview_ledger as IL
        from .. import plan_block as PB
        bad, project = self._issue_gate(f"plan.{op}", req)
        if bad:
            return bad
        try:
            got = fn(project or req.project.strip())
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
        return self._issue_done(f"plan.{op}", req, got)

    @staticmethod
    def _mount_gate(project: str, *, require: bool = False) -> tuple[dict | None, str]:
        """Return the rejection or the resolved project for this request."""
        from ..context_search.paths import resolve_mounted_only
        from ..projects.config import ConfigError

        if require and not (project or "").strip():
            try:
                mounted = resolve_mounted_only("").name
            except ConfigError:
                mounted = ""
            return tagging.reject_untagged(mounted), ""
        try:
            return None, resolve_mounted_only(project or "").name
        except ConfigError as e:
            return tagging.reject(str(e), project=(project or "").strip()), ""

    def _stamp_gate(self, project: str, work_id: str = "", work_meta=None):
        """`STAMP` 정책 표면의 대조 — 태그가 그 work 의 스탬프와 다르면 거부.

        [중요] **마운트와 비교하지 않는다** (`#210`) — 미종결 work 를 둔 채 활성을 바꿔도
        그 work 의 요청은 계속 처리돼야 한다. 통과면 `None`.
        """
        stamped = ""
        if work_meta:
            stamped = work_meta.get("project") or ""
        elif work_id:
            stamped = (self.idx.works.get(work_id) or {}).get("project") or ""
        why = tagging.check_stamp(project or "", stamped)
        if why:
            return {"ok": False, "status": "project_mismatch", "reason": why,
                    "project": (project or "").strip(), "work_project": stamped}
        return None

    @staticmethod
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

    def _ontology_proxy(self, req, operation: str):
        from .ontology_proxy import process
        bad, _ = self._mount_gate(req.project, require=True)
        if bad:
            return bad
        try:
            return process(self._mounted_paths(req.project), operation, req)
        except Exception as e:                       # 코어의 거절 사유를 그대로 전달한다
            _tq_log(f"[ontology] {operation} 거부: {e}", self.root)
            return {"ok": False, "error": str(e), "project": req.project}

    def _workshops_proxy(self, req, *, check: bool):
        bad, _ = self._mount_gate(req.project, require=True)
        if bad:
            return bad
        try:
            # 태그를 다시 해석해, 조회 도중 마운트가 바뀌어도 다른 프로젝트로 접히지 않는다.
            paths = self._mounted_paths(req.project)
            from ..projects.logic import list_workshops
            from ..projects.workshop_check import check_project_workshops
            return check_project_workshops(paths.name) if check else list_workshops(paths.name)
        except Exception as e:
            return {"ok": False, "error": str(e), "project": req.project}
