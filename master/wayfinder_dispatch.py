"""웨이파인더에서 이번 사이클에 발주할 노드와 워커를 고른다."""
from __future__ import annotations

import functools
import time
from concurrent.futures import ThreadPoolExecutor

from pathlib import Path
from typing import NamedTuple

from . import auth, issue_lock, map_block, plan_block, plan_start, spec_block, wayfinder
from . import wayfinder_branches as WB
from . import wayfinder_project as WP
from .work import runner

OPS_REPO = Path(__file__).resolve().parents[1]     # 운영 체크아웃 — origin 이 Gitea 정본 (대역·CLI 기본값)


def _root_project(root_id: int, rm=None, *, require_mount: bool = True) -> WP.RootProject:
    """`#1095` Root 일감의 프로젝트 — 발주·검수·마감·정리가 쓰는 워커·작업 저장소·검수 검사·리뷰 트윈의 출처.

    종전의 `runner.SELF_PROJECT`·Redmine 프로젝트 id 3 고정을 대신한다. 못 풀면 `WP.RootProjectRefused`.
    """
    return WP.for_root(root_id, rm=wayfinder._port(rm), require_mount=require_mount)


def _project_check(project: WP.RootProject):
    """선언된 검수 검사(`wayfinder.checks`)로 `check(tree) -> dict` 를 만든다."""
    from .wayfinder_checks import declared_check
    return declared_check(project.checks)


class GitBranches:
    """`#1068` 발주·검수가 쓰는 브랜치 표면. 검사는 대역으로 바꿔 끼운다(실물 계약은 test_wayfinder_branches)."""

    def __init__(self, repo=OPS_REPO, remote: str = WB.DEFAULT_REMOTE):
        self.repo, self.remote = repo, remote

    def ensure_root(self, root_id: int):
        return WB.ensure_root(self.repo, root_id, remote=self.remote)

    def ensure_child(self, root_id: int, cycle: int, issue_id: int):
        return WB.ensure_child(self.repo, root_id, cycle, issue_id, remote=self.remote)

    def merge_into_root(self, root_id: int, child: str, *, check, confirm: bool):
        return WB.merge_into_root(self.repo, root_id, child, remote=self.remote, check=check, confirm=confirm)

    def promote_to_main(self, root_id: int, *, check, confirm: bool):
        return WB.promote_to_main(self.repo, root_id, remote=self.remote, check=check, confirm=confirm)

    def prune_remote(self, root_id: int, *, confirm: bool, base_tip: str = ""):
        return WB.prune_remote(self.repo, root_id, remote=self.remote, base_tip=base_tip, confirm=confirm)

    def reachable(self, tip: str, base_tip: str) -> bool:
        """마스터 저장소에서 `tip` 이 `base_tip` 에 들어 있나. 마스터에 없는 커밋(그 기계에만 있다)은 False."""
        return WB._git(self.repo, "merge-base", "--is-ancestor", tip, base_tip, check=False)[0] == 0


def plan_problem(issue: dict, *, rework: bool) -> str:
    body = issue.get("description") or ""
    try:
        spec = spec_block.parse(body)
        if not spec or spec_block.missing(spec):
            return "확정된 명세가 필요하다"
        plan = plan_block.parse(body)
    except (spec_block.SpecError, plan_block.PlanError) as error:
        return str(error)
    if not plan or not plan.tasks or not plan.checklist:
        return "승인된 태스크와 개발 완료 체크리스트가 필요하다"
    verdict = plan_start.assess(body)
    allowed = {"next", "resume", "plan_done"} if rework else {"next"}
    if verdict.verdict not in allowed:
        return f"플랜 {verdict.verdict} — {verdict.next_action}"
    return ""


def candidates(root_id: int, node_ids, *, rm=None, lock_root=None, registered_workers=None) -> dict:
    """요청 대상만 대조하고 발주 가능 여부와 대기 사유를 돌려준다."""
    root_id = wayfinder._issue_id(root_id, "Root")
    node_ids = list(dict.fromkeys(wayfinder._node_ref(node, "노드") for node in node_ids))
    if not node_ids:
        raise wayfinder.WayfinderError("이번 사이클에서 발주할 노드를 지정한다")
    lock_root = issue_lock.default_root() if lock_root is None else lock_root
    rm = wayfinder._port(rm)
    block = wayfinder.compute_states(wayfinder.load(root_id, rm=rm))
    differences = wayfinder._differences(rm, root_id, block)
    if differences:
        return {"ok": False, "root_id": root_id, "why": "지도와 Redmine 대조 결과에 차이가 있다",
                "differences": differences}
    if block.pending:                              # 🔴 #1096 — 영향 판정 전에는 발주하지 않는다
        return {"ok": False, "root_id": root_id, "why": wayfinder.pending_gate_why(block),
                "pending": [map_block.pending_text(p) for p in block.pending]}

    active, paused, assignments = issue_lock.snapshot(lock_root)
    cycle = issue_lock.wayfinder_cycle(lock_root, root_id)
    if cycle["state"] != "open":
        return {"ok": False, "root_id": root_id, "cycle": cycle,
                "why": f"사이클 r{cycle['cycle']} 이 마감됐다 — 다음 사이클 결정 뒤 발주한다"}
    ready, waiting = [], []
    for node_id in node_ids:
        node = block.node(node_id)
        assignment = assignments.get(node_id)
        rework = bool(assignment and assignment["root_id"] == root_id
                      and assignment["state"] == issue_lock.NODE_REWORK)
        if node is None:
            why = "Root 지도에 없는 노드다"
        elif map_block.is_planned(node_id):
            why = "티켓을 준비하고 착수 전 인터뷰를 진행해야 한다"
        elif assignment and not rework:
            why = "실행 중이거나 검수 대기인 배정이 있다"
        elif rework and assignment.get("cycle") == cycle["cycle"]:
            # `#1068` — 미흡한 노드는 사이클 판정 뒤 전진한 Root 에서 새 자식 브랜치로 다시 맡긴다
            why = f"이번 사이클 r{cycle['cycle']} 에 이미 발주했다 — 사이클 판정(다음 사이클) 뒤 재배정한다"
        elif (active and active["issue_id"] == node_id) or node_id in paused:
            why = "단독 일감 잠금으로 관리 중이다"
        elif node.state != wayfinder.FRONTIER and not (rework and node.state == wayfinder.WORKING):
            why = f"발주 가능한 지도 상태가 아니다 ({node.state})"
        else:
            issue = wayfinder._get(rm, node_id)
            deps_done = all(
                block.node(dep).state == wayfinder.DONE
                and wayfinder._get(rm, dep).get("status") == wayfinder.DONE for dep in node.deps
            )
            if not deps_done:
                why = "완료되지 않은 선행 일감이 있다"
            elif issue.get("status") == wayfinder.DONE:
                why = "이미 마감된 일감이다"
            else:
                why = plan_problem(issue, rework=rework)
        if why:
            waiting.append({"id": node_id, "why": why})
        else:
            ready.append({"id": node_id, "title": node.title})
    result = {"ok": True, "root_id": root_id, "cycle": cycle["cycle"], "ready": ready, "waiting": waiting}
    if registered_workers is not None:
        busy = {rec["worker"].casefold() for rec in assignments.values()
                if rec["state"] == issue_lock.NODE_RUNNING}
        available = []
        for host in registered_workers:
            key = host.casefold()
            if key not in busy:
                available.append(host)
                busy.add(key)
        result["worker_candidates"] = [
            {"id": node["id"], "worker": host} for node, host in zip(ready, available)
        ]
        result["awaiting_worker"] = [
            {"id": node["id"], "why": "현재 배정 기록상 비어 있는 등록 워커가 없다"}
            for node in ready[len(available):]
        ]
    return result


def preview(root_id: int, node_ids, *, project: WP.RootProject | None = None) -> dict:
    """레지스트리와 잠금 장부로 예상 배정을 계산한다. 워커 연결 상태는 발주 시 확인한다."""
    from .work import mode

    if project is None:
        try:
            project = _root_project(root_id)
        except WP.RootProjectRefused as error:
            return {"ok": False, "dry_run": True, "root_id": root_id, "why": str(error)}
    config = project.config
    selected, _ = mode.current()
    registered = [shop.host for shop in config.workshops.values() if shop.drivable and shop.user and shop.path]
    result = candidates(root_id, node_ids, registered_workers=registered if selected in runner.SESSION1_MODES else ())
    result.update(dry_run=True, worker_mode=selected, project=project.name)
    if selected not in runner.SESSION1_MODES:
        result["worker_reason"] = f"티켓 발주를 지원하는 워커 지휘자 모드가 아니다 ({selected})"
    return result


def _worker_pool(lock_root, facts, mode: str) -> list:
    """발주 후보 워커 — 실행 중 배정이 없고 SSH 로 닿으며 지휘자 모드를 지원하는 워커(예약·가용 확인 공용)."""
    running = {rec["worker"].casefold() for rec in issue_lock.node_assignments(lock_root).values()
               if rec["state"] == issue_lock.NODE_RUNNING}
    return [worker for worker in facts if worker.host.casefold() not in running
            and worker.driven == "ssh" and getattr(worker, mode)]


def available_worker(lock_root, facts, *, mode: str, clean=None) -> dict:
    """🔴 `#1094` — 예약 없이 지금 배정할 수 있는 워커가 있는지 본다(판정은 `reserve_worker` 와 같다).

    자식 브랜치를 만들기 전에 부른다 — 워커가 없어 대기로 갈 노드에 빈 원격 브랜치를 남기지 않는다.
    """
    pool = _worker_pool(lock_root, facts, mode)
    if not pool:
        return {"ok": False, "why": "배정 가능한 등록 워커가 없다"}
    pick = runner.pick_worker(pool, clean=clean, need_agent=False)
    if pick.chosen is None:
        return {"ok": False, "why": pick.summary}
    return {"ok": True, "worker": pick.chosen}


def reserve_worker(lock_root, root_id: int, issue_id: int, facts, *, mode: str, clean=None, child=None,
                   cycle: int = 0) -> dict:
    """가용 워커를 고르고 P2의 원자 예약을 사용한다. 경쟁으로 찬 워커는 다음 후보로 넘긴다."""
    if mode not in runner.SESSION1_MODES:
        return {"ok": False, "why": f"티켓 발주를 지원하는 워커 지휘자 모드가 아니다 ({mode})"}
    pool = _worker_pool(lock_root, facts, mode)
    while pool:
        pick = runner.pick_worker(pool, clean=clean, need_agent=False)
        if pick.chosen is None:
            return {"ok": False, "why": pick.summary}
        worker = pick.chosen
        extra = ({"cycle": cycle, "child_branch": child.branch, "child_base": child.tip}
                 if child is not None and cycle else {})
        result = issue_lock.reserve_node(lock_root, issue_id, root_id=root_id, worker=worker.host, family=mode,
                                         **extra)
        if result.get("ok"):
            return {"ok": True, "worker": worker, "record": result["record"]}
        if result.get("reason") != "worker_busy":
            return result
        pool = [other for other in pool if other.host.casefold() != worker.host.casefold()]
    return {"ok": False, "why": "배정 가능한 등록 워커가 없다"}


def run_assignment(lock_root, record: dict, worker, *, mode: str) -> dict:
    """현재 예약에만 티켓 권한을 발급하고 배정된 워커를 실행한다."""
    issue_id = record["issue_id"]
    current = issue_lock.node_assignments(lock_root).get(issue_id)
    if current != record or record["state"] != issue_lock.NODE_RUNNING or worker.host != record["worker"]:
        return {"rc": 1, "termination_confirmed": False, "why": "현재 배정과 실행 요청이 일치하지 않는다"}
    try:
        grant = auth.issue_node_ticket_grant(auth.load_token(), issue_id, worker.host,
                                            assignment_id=record["assignment_id"],
                                            expires_at=int(time.time()) + runner.DEFAULT_TIMEOUT)
    except (auth.AuthError, ValueError, OSError) as error:
        return {"rc": 1, "termination_confirmed": True,
                "why": f"권한 발급 실패로 워커를 실행하지 않았다 ({type(error).__name__})"}

    termination_confirmed = False

    def confirm_exit():
        nonlocal termination_confirmed
        termination_confirmed = True

    try:
        rc, _ = runner.run_node_ticket(worker, issue_id, assignment_id=record["assignment_id"],
                                       grant=grant, mode=mode, on_exit=confirm_exit)
    except Exception as error:  # 실행을 시작했을 수 있으므로 종료 근거를 확인한다.
        return {"rc": 1, "termination_confirmed": termination_confirmed,
                "why": f"워커 실행 경로 오류 ({type(error).__name__})"}
    return {"rc": rc, "termination_confirmed": termination_confirmed,
            "why": f"워커 실행 종료 확인 (rc={rc})" if termination_confirmed else "원격 종료 미확인"}


def _run_and_handoff(lock_root, rm, reservation: dict, mode: str) -> dict:
    record, worker = reservation["record"], reservation["worker"]
    issue_id = record["issue_id"]
    result = run_assignment(lock_root, record, worker, mode=mode)
    result.update(id=issue_id, worker=record["worker"], assignment_id=record["assignment_id"],
                  branch=record.get("child_branch", ""))
    if not result["termination_confirmed"]:
        result["state"] = issue_lock.NODE_RUNNING
        return result
    transition = issue_lock.record_node_exit(
        lock_root, issue_id, assignment_id=record["assignment_id"], why=result["why"])
    if not transition["ok"]:
        result.update(why=transition["why"], reason=transition.get("reason"))
        return result
    result.update(state=transition["record"]["state"], why=transition["why"])
    needs_review = result["state"] == issue_lock.NODE_REVIEW
    label = "검수 대기" if needs_review else "재작업 대기"
    note = (f"웨이파인더 배정 {label} — Root #{record['root_id']} · 워커 {record['worker']} · "
            f"배정 {record['assignment_id']} · {result['why']}.")
    if needs_review:
        note += " 같은 티켓의 워커 작업·검증 노트를 확인한다."
    try:
        written = rm.update_issue(issue_id, notes=note)
    except Exception as error:
        written = f"[주의] Redmine 기록 실패 ({type(error).__name__})"
    result["redmine"] = written
    return result


def dispatch_cycle(root_id: int, node_ids, user_answer: str, *, rm=None, lock_root=None,
                   workers=None, worker_mode=None, clean=None, branches=None, project=None) -> dict:
    """승인된 사이클을 실행하고 확인된 종료를 착수 여부에 따라 인계한다."""
    if not user_answer.strip():
        return {"ok": False, "why": "사용자의 실제 발주 요청 원문이 필요하다"}
    lock_root = issue_lock.default_root() if lock_root is None else lock_root
    rm = wayfinder._port(rm)
    checked = candidates(root_id, node_ids, rm=rm, lock_root=lock_root)
    if not checked["ok"] or not checked["ready"]:
        return checked

    if worker_mode is None:
        from .work import mode

        worker_mode, _ = mode.current()
    if worker_mode not in runner.SESSION1_MODES:
        return {"ok": False, "root_id": checked["root_id"],
                "why": f"티켓 발주를 지원하는 워커 지휘자 모드가 아니다 ({worker_mode})"}
    injected = workers is not None
    if workers is None:
        from .client import bundle
        from .projects.config import Registry
        from .work import conductor

        # `#1095` — Root 일감의 프로젝트로 해석한다(비마운트·requester≠master·작업 저장소/검수 검사 없음은 거절).
        registry = Registry.load()
        if project is None:
            try:
                project = WP.for_root(checked["root_id"], rm=rm, registry=registry)
            except WP.RootProjectRefused as error:
                return {"ok": False, "root_id": checked["root_id"], "why": str(error)}
        config = project.config
        probed = {}

        def probe(*registration):
            facts = bundle.probe(*registration)
            probed[facts.host] = facts
            return facts

        readiness = conductor.worker_mode_readiness(
            worker_mode, project.name, registry=registry, prober=probe)
        configured = {shop.host for shop in config.workshops.values() if shop.drivable and shop.user and shop.path}
        workers = [probed[row["host"]] for row in readiness["hosts"] if row["ok"] and row["host"] in configured]
        clean = runner.cleanliness(project.name)
    if not workers:
        return {"ok": False, "root_id": checked["root_id"], "why": "발주할 수 있는 등록 워커가 없다",
                "waiting": checked["waiting"]}

    # `#1068` ① Root 원격 브랜치 → ④ 이번 사이클 자식 브랜치(지금 Root tip 에서). 이름·기준은 서버가 정한다.
    if branches is None:
        if injected:
            # 검사가 대역 워커로 부르면서 브랜치 대역을 빠뜨리면 운영 Gitea 에 push 된다(실측 #1068) — 막는다
            return {"ok": False, "root_id": checked["root_id"], "why": "대역 워커에는 branches 대역이 필요하다"}
        branches = GitBranches(project.checkout)
    cycle = checked["cycle"]
    try:
        root_made = branches.ensure_root(checked["root_id"])
    except WB.BranchError as error:
        return {"ok": False, "root_id": checked["root_id"], "why": f"Root 브랜치를 만들지 못했다 — {error}"}
    checked["root_branch"] = {"branch": root_made.branch, "tip": root_made.tip, "created": root_made.created}
    reservations = []
    for node in checked["ready"]:
        # `#1094` 가용 워커를 먼저 본다 — 예약 못 할 노드에 빈 자식 브랜치를 만들지 않는다.
        free = available_worker(lock_root, workers, mode=worker_mode, clean=clean)
        if not free["ok"]:
            checked["waiting"].append({"id": node["id"], "why": free["why"]})
            continue
        try:
            child = branches.ensure_child(checked["root_id"], cycle, node["id"])
        except WB.BranchError as error:
            checked["waiting"].append({"id": node["id"], "why": f"자식 브랜치를 만들지 못했다 — {error}"})
            continue
        reserved = reserve_worker(lock_root, checked["root_id"], node["id"], workers, mode=worker_mode, clean=clean,
                                  child=child, cycle=cycle)
        if reserved["ok"]:
            reservations.append(reserved)
        else:
            checked["waiting"].append({"id": node["id"], "why": reserved["why"]})
    results = []
    if reservations:
        with ThreadPoolExecutor(max_workers=len(reservations)) as pool:
            jobs = [pool.submit(_run_and_handoff, lock_root, rm, reserved, worker_mode) for reserved in reservations]
            results = [job.result() for job in jobs]
    return {"ok": bool(results) and all(r.get("state") == issue_lock.NODE_REVIEW and r["rc"] == 0
                                       and not r["redmine"].startswith("[주의]") for r in results),
            "root_id": checked["root_id"], "cycle": cycle, "root_branch": checked["root_branch"],
            "waiting": checked["waiting"], "results": results}


# ── 검수 (`#1050` T3) ───────────────────────────────────────────────────────
#
# 사용자 결정(#1050 노트, 「1번으로 가자.」): 도구 하나 · 기본 미리보기 · confirm=True + 사용자 원문일 때만 쓴다.
# pass 순서 = 배정 「승인됨」 → 티켓 「완료」·100(이 배정에 한해 완료 관문 통과) → 맵 갱신 → 배정 해제.
# 각 단계는 끝났는지 먼저 보고 건너뛰므로, 중간 실패 뒤 같은 호출을 다시 부르면 남은 단계부터 이어 간다.
# rework = 근거 노트 → 같은 티켓 재작업 상태. Root 브랜치 머지는 하지 않는다(범위 밖).

VERDICTS = ("pass", "rework")
NEEDS_RESULT = ("작업",)          # 제출 결과(커밋 범위)가 있어야 통과하는 노드 타입


def _review_view(issue_id: int, record: dict | None, issue: dict, node_type: str) -> dict:
    view = {"id": issue_id, "status": issue.get("status"), "type": node_type}
    if record:
        view.update(worker=record["worker"], assignment_id=record["assignment_id"], state=record["state"],
                    family=record.get("family", ""), branch=record.get("branch", ""))
        result = record.get("result")
        if result:
            view["result"] = {k: result[k] for k in ("base", "end", "hashes", "subjects", "authors", "summary")}
    return view


def _pass_note(record: dict, why: str, user_answer: str) -> str:
    result = record.get("result")
    if result:
        commits = "\n".join(f"- `{h[:12]}` {s}" for h, s in zip(result["hashes"], result["subjects"]))
        span = (f"범위 `{result['base'][:12]}..{result['end'][:12]}` (커밋 {len(result['hashes'])}건) · "
                f"브랜치 `{result['branch']}` · 작성 계열 {', '.join(result['authors'])}\n{commits}")
    else:
        span = f"제출된 커밋 범위 없음 · 작성 계열 {record.get('family') or '기록 없음'}"
    return (f"웨이파인더 검수 통과 — 워커 {record['worker']} · 배정 {record['assignment_id']}\n{span}\n\n"
            f"검수 근거: {why}\n사용자 승인: {user_answer}")


def review(issue_id: int, verdict: str, why: str = "", *, confirm: bool = False, user_answer: str = "",
           rm=None, lock_root=None, map_hook=None, branches=None, check=None, project=None) -> dict:
    """요청자 검수 — 통과(Root 머지·마감·해제) 또는 문제 지적(재작업 대기). 기본은 미리보기(쓰기 0).

    `#1068` — 작업 노드의 pass 는 자식 브랜치를 Root 위에 시험 머지하고 요청자 검사(`check`, 기본 공식 통합)를
    돌린다. 미리보기는 그 결과만 보이고(push 0), confirm 이면 통과일 때만 Root 에 push 한 뒤 마감한다.
    rework 는 지적 노트를 남기고 재작업 대기로 둔다 — 재배정은 사이클 판정(다음 사이클) 뒤 사람이 정한다.
    """
    if type(issue_id) is not int or issue_id <= 0:
        return {"ok": False, "why": "노드 일감 번호가 필요하다"}
    if verdict not in VERDICTS:
        return {"ok": False, "why": f"판정은 {'/'.join(VERDICTS)} 중 하나다"}
    lock_root = issue_lock.default_root() if lock_root is None else lock_root
    rm = wayfinder._port(rm)
    # `#1093` — 마감 반영은 node_guard 안에서 같은 lock_root 의 Root 잠금을 잡는다(순서 node → Root).
    map_hook = functools.partial(wayfinder.on_node_closed, lock_root=lock_root) if map_hook is None else map_hook
    with issue_lock.node_guard(lock_root, issue_id):
        record = issue_lock.node_assignments(lock_root).get(issue_id)
        issue = wayfinder._get(rm, issue_id)
        try:
            marker = map_block.parse_node(issue.get("description") or "")
        except map_block.MapError:
            marker = None
        node_type = marker.type if marker else ""
        view = _review_view(issue_id, record, issue, node_type)
        allowed = (issue_lock.NODE_REVIEW, issue_lock.NODE_ACCEPTED) if verdict == "pass" else (issue_lock.NODE_REVIEW,)
        problem = ""
        if marker is None:
            problem = "웨이파인더 노드 표지가 없는 일감이다"
        elif record is None:
            problem = "분산 배정이 없다 — 이미 해제됐거나 발주되지 않았다"
        elif record["root_id"] != marker.root:
            problem = "배정의 Root 와 노드 표지의 Root 가 다르다"
        elif record["state"] not in allowed:
            problem = (f"검수할 수 있는 상태가 아니다 ({record['state']}) — 원격 종료가 확인돼 검수 대기인 배정만 "
                       "받는다")
        elif verdict == "pass" and node_type in NEEDS_RESULT and not record.get("result"):
            problem = f"{node_type} 노드는 제출된 결과(커밋 범위)가 있어야 통과한다 — 재작업으로 돌리거나 제출을 확인한다"
        elif verdict == "pass" and node_type in NEEDS_RESULT and not record.get("child_branch"):
            problem = "Root 에서 갈라진 자식 브랜치가 없는 배정이다(#1068 이전 발주) — Root 머지 대상이 없다"
        if problem:
            return {"ok": False, "why": problem, "node": view}
        merge_needed = verdict == "pass" and node_type in NEEDS_RESULT
        if merge_needed and (branches is None or check is None):
            # `#1095` — Root 의 프로젝트 작업 저장소·선언 검수 검사로 머지·검사한다.
            if project is None:
                try:
                    project = _root_project(record["root_id"], rm)
                except WP.RootProjectRefused as error:
                    return {"ok": False, "why": str(error), "node": view}
            branches = GitBranches(project.checkout) if branches is None else branches
            check = _project_check(project) if check is None else check
        if not confirm:
            out = {"ok": True, "dry_run": True, "verdict": verdict, "node": view}
            if merge_needed and record["state"] == issue_lock.NODE_REVIEW:
                trial = branches.merge_into_root(record["root_id"], record["child_branch"], check=check,
                                                 confirm=False)
                out["merge"] = trial.as_dict()
                out["ok"] = trial.ok
            return out
        if not why.strip() or not user_answer.strip():
            return {"ok": False, "why": "검수 근거와 사용자 승인 원문이 필요하다", "node": view}
        aid, steps = record["assignment_id"], []

        def advance(to):
            got = issue_lock._advance_node_assignment(lock_root, issue_id, assignment_id=aid, to=to,
                                                      by="master", why=why)
            if not got["ok"]:
                raise _ReviewStop("ledger", got["why"])
            steps.append(to)

        try:
            if verdict == "rework":
                written = rm.update_issue(issue_id, notes=(
                    f"웨이파인더 검수 — 문제 지적 · 워커 {record['worker']} · 배정 {aid}\n\n"
                    f"지적 내용: {why}\n사용자 승인: {user_answer}\n\n"
                    f"재배정은 사이클 판정(다음 사이클) 뒤 사람이 정한다 — 전진한 Root 에서 새 자식 브랜치로 시작한다."))
                if str(written).startswith("[주의]"):
                    raise _ReviewStop("redmine", written)
                steps.append("note")
                advance(issue_lock.NODE_REWORK)
                return {"ok": True, "verdict": verdict, "steps": steps, "node": view}
            if merge_needed:
                merged = branches.merge_into_root(record["root_id"], record["child_branch"], check=check,
                                                  confirm=True)
                if not merged.ok or not (merged.pushed or merged.already):
                    why_merge = merged.error or merged.conflict or f"검사 불통과 {merged.check}"
                    raise _ReviewStop("merge", f"Root 머지 안 함 — {why_merge}")
                steps.append("merged" if merged.pushed else "merged_already")
            if merge_needed:
                # `#1071` — 배정 기록은 아래 `finished` 에서 지워진다. 그 전에 작성 계열·커밋 범위를 사이클 기록에
                #    남긴다 — 사이클 close 가 이것으로 노드마다 마감 추적을 등록해야 리뷰가 실제 작성 계열을 본다.
                noted = note_node(lock_root, record)
                if not noted["ok"]:
                    raise _ReviewStop("cycle_node", noted.get("why") or str(noted))
                steps.append("cycle_node")
            if record["state"] == issue_lock.NODE_REVIEW:
                advance(issue_lock.NODE_ACCEPTED)
            if issue.get("status") != wayfinder.DONE:
                def gate(n):
                    current = issue_lock.node_assignments(lock_root).get(int(n))
                    ok = bool(current and current["assignment_id"] == aid
                              and current["state"] == issue_lock.NODE_ACCEPTED)
                    return {"apply": not ok, "ok": ok,
                            "why": "검수 통과한 배정의 마감" if ok else "검수 통과 기록과 배정이 맞지 않는다"}

                written = rm.update_issue(issue_id, notes=_pass_note(record, why, user_answer),
                                          status_name=wayfinder.DONE, done_ratio=100, completion_gate=gate)
                if str(written).startswith("[주의]") or wayfinder._get(rm, issue_id).get("status") != wayfinder.DONE:
                    raise _ReviewStop("redmine", str(written))
                steps.append("closed")
            mapped = map_hook(issue_id, rm=rm)
            if not mapped.get("ok"):
                raise _ReviewStop("map", str(mapped.get("why") or mapped))
            steps.append("map")
            advance("finished")
        except _ReviewStop as stop:
            return {"ok": False, "verdict": verdict, "step": stop.step, "why": stop.why, "steps": steps,
                    "retry": "같은 호출을 다시 부르면 끝난 단계는 건너뛰고 이어 간다", "node": view}
        return {"ok": True, "verdict": verdict, "steps": steps, "node": view}


def note_node(lock_root, record: dict) -> dict:
    """`#1071` 검수 통과한 배정의 {family·base·end·해시}를 그 사이클 기록에 남긴다(멱등)."""
    result = record.get("result") or {}
    cycle = record.get("cycle") or issue_lock.wayfinder_cycle(lock_root, record["root_id"])["cycle"]
    return issue_lock.note_cycle_node(lock_root, record["root_id"], cycle=int(cycle), issue_id=record["issue_id"],
                                      family=record.get("family") or "", base=result.get("base") or "",
                                      end=result.get("end") or "", hashes=result.get("hashes") or ())


REVIEW_PROJECT = "AXCluster"        # 대역 branches 경로의 기본 트윈 — 실경로는 Root 프로젝트(#1095)


def track_cycle_nodes(root_id: int, cycle: int, *, lock_root, review_root=None, register=None, link=None,
                      logf=None, include_previous: bool = False, project: str = REVIEW_PROJECT) -> dict:
    """`#1071` 사이클 close 의 main push 뒤 — 노드마다 마감 추적 라운드(authors=[family])를 등록하고 잇는다.

    최종 마감(`#1092`)은 그 사이클까지의 노드를 모두 처리한다. 연결은 해당 노드의 최신 라운드를 읽으므로
    각각의 등록 직후 연결한다(`issue_track.register` → `issue_link.link_round`).
    기존 리뷰 경로가 작성 계열·노드 일감 컨텍스트·해시별 진행 노트·종합(범위) 리뷰를 그대로 한다.
    실패는 모아서 돌려준다 — 마감은 이미 끝났으므로 되돌리지 않는다.
    """
    from .context_synth import issue_link, issue_track
    log = logf or (lambda m: None)
    review_root = lock_root if review_root is None else review_root
    register = register or (lambda root, n, **kw: issue_track.register(root, n, **kw))
    link = link or (lambda root, n, **kw: issue_link.link_round(root, n, **kw))
    rows, errors = [], []
    if include_previous:
        records = issue_lock.cycle_nodes_through(lock_root, root_id, cycle)
    else:
        records = [(cycle, node) for node in issue_lock.cycle_nodes(lock_root, root_id, cycle)]
    for node_cycle, node in records:
        n = node["issue_id"]
        try:
            got = register(review_root, n, project=project, base=node["base"], end=node["end"],
                           hashes=node["hashes"], by="wayfinder-cycle", authors=[node["family"]])
        except Exception as error:                                    # noqa: BLE001 — 한 노드가 나머지를 막지 않는다
            got = {"ok": False, "why": f"{type(error).__name__}: {error}"}
        row = {"issue_id": n, "cycle": node_cycle, "family": node["family"], "hashes": len(node["hashes"]),
               "registered": bool(got.get("ok")), "already": bool(got.get("already")), "why": got.get("why", "")}
        if got.get("ok"):
            try:
                linked = link(review_root, n, logf=logf)
                row["linked"] = linked.get("linked", linked.get("ok")) if isinstance(linked, dict) else linked
            except Exception as error:                                # noqa: BLE001 — 다음 동기화 회차가 잇는다
                row["linked"] = f"[주의] {type(error).__name__}: {error}"
        else:
            errors.append(f"#{n}: r{node_cycle} 추적 등록 실패 — {row['why']}")
        log(f"[wayfinder-track] Root #{root_id} r{node_cycle} 노드 #{n} 작성 계열 {node['family']} · 해시 {row['hashes']} · "
            f"{'등록' if row['registered'] else '등록 실패'}{' (이미)' if row['already'] else ''}")
        rows.append(row)
    scope = f"r{cycle}까지" if include_previous else f"r{cycle}"
    log(f"[wayfinder-track] Root #{root_id} {scope} 노드 {len(rows)}건 마감 추적 — 실패 {len(errors)}")
    return {"ok": not errors, "nodes": rows, "errors": errors}


class _ReviewStop(Exception):
    def __init__(self, step: str, why: str):
        super().__init__(why)
        self.step, self.why = step, why


# ── 사이클 판정 (`#1068`) ────────────────────────────────────────────────────
#
# 사용자 정본(2026-11-29): 발주 → 워커 자식 브랜치 → 요청자 검수·Root 머지 → 원격 작업 모두 완료 체크 = 한 사이클.
# 사이클 끝에 사람이 정한다 — 다음 사이클(미흡 노드는 전진한 Root 에서 새 자식으로 재배정) 또는 마감(Root → main).

DECISIONS = ("status", "next", "close")
_OPEN = (issue_lock.NODE_RUNNING, issue_lock.NODE_REVIEW, issue_lock.NODE_ACCEPTED)


def cycle_status(root_id: int, *, lock_root=None) -> dict:
    """이번 사이클의 배정 현황과 완료 여부(쓰기 0)."""
    lock_root = issue_lock.default_root() if lock_root is None else lock_root
    cur = issue_lock.wayfinder_cycle(lock_root, root_id)
    _, _, assignments = issue_lock.snapshot(lock_root)
    mine = [{"id": n, "worker": r["worker"], "state": r["state"], "cycle": r.get("cycle"),
             "branch": r.get("child_branch", "")}
            for n, r in sorted(assignments.items()) if r["root_id"] == root_id]
    open_ = [a for a in mine if a["state"] in _OPEN]
    rework = [a for a in mine if a["state"] == issue_lock.NODE_REWORK]
    return {"ok": True, "root_id": root_id, "cycle": cur["cycle"], "state": cur["state"],
            "assignments": mine, "all_done": not open_, "unfinished": open_, "rework": rework}


def _ff_ops_main(repo=OPS_REPO) -> str:
    """main 반영 뒤 운영 체크아웃을 따라 세운다 — main 이고 깨끗할 때만 fast-forward. 사유를 돌려준다."""
    _, branch = WB._git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    _, dirty = WB._git(repo, "status", "--porcelain", "--untracked-files=no", check=False)
    if branch != "main" or dirty:
        return f"운영 체크아웃은 그대로 둔다(브랜치 {branch} · 변경 {'있음' if dirty else '없음'}) — 사람이 맞춘다"
    WB._git(repo, "fetch", "--quiet", WB.DEFAULT_REMOTE)
    rc, out = WB._git(repo, "merge", "--ff-only", f"{WB.DEFAULT_REMOTE}/main", check=False)
    return "운영 main fast-forward" if rc == 0 else f"운영 main fast-forward 실패 — {out[-200:]}"


def cycle_decide(root_id: int, decision: str = "status", *, confirm: bool = False, user_answer: str = "",
                 why: str = "", lock_root=None, branches=None, check=None, rm=None, targets=None,
                 ssh=None, review_root=None, register=None, link=None, project=None) -> dict:
    """사이클 판정. 기본은 미리보기(쓰기 0) — `next`·`close` 는 confirm + 사용자 원문 + 근거로만 쓴다.

    next  — 이번 사이클이 모두 끝났을 때 사이클 번호를 올린다. 재작업 대기 노드는 다음 발주에서 전진한 Root 의
            새 자식(r<k+1>)으로 재배정된다.
    close — 이번 사이클이 끝났고 재작업 대기가 없을 때, Root 를 main 위에 시험 머지·검사하고 confirm 이면 push 한 뒤
            사이클을 마감한다(운영 체크아웃은 main·깨끗할 때만 따라 세운다).
            `#1070` — 이어서 브랜치를 정리한다(prune_cycle): 미리보기는 시험 머지 커밋 기준으로 지울 목록만 보이고,
            confirm 은 push·마감 기록 뒤 Gitea → 워커 순으로 지운 뒤 Root 노트를 남긴다. 정리 실패는 마감을 되돌리지
            않는다(`cleanup.errors` 로 보고). 대역 branches 에 워커 대상(targets)을 주지 않으면 워커 정리는 건너뛴다.
    """
    root_id = wayfinder._issue_id(root_id, "Root")
    if decision not in DECISIONS:
        return {"ok": False, "why": f"판정은 {'/'.join(DECISIONS)} 중 하나다"}
    lock_root = issue_lock.default_root() if lock_root is None else lock_root
    status = cycle_status(root_id, lock_root=lock_root)
    if decision == "status":
        return status
    refused = _cycle_refusal(status, decision)
    if refused:
        return {**status, "ok": False, "why": refused}
    out = {**status, "decision": decision}
    if decision == "next":
        return _cycle_next(root_id, status, out, lock_root, confirm=confirm, user_answer=user_answer, why=why)
    return _cycle_close(root_id, status, out, lock_root, confirm=confirm, user_answer=user_answer, why=why,
                        rm=rm, branches=branches, check=check, targets=targets, ssh=ssh,
                        review_root=review_root, register=register, link=link, project=project)


# `#1277` — cycle_decide 를 판정·단계별로 나눈 내부 함수. 외부 계약(인자·응답 키·거절 문구)은 그대로다.

APPROVAL_NEEDED = "사용자 승인 원문과 판정 근거가 필요하다"


class _CloseTrial(NamedTuple):
    """close 시험 머지 결과 — 해석된 작업 저장소·검수 검사·프로젝트와 시험 머지."""

    branches: object
    check: object
    project: object
    promote: object


def _cycle_refusal(status: dict, decision: str) -> str:
    """next·close 공용 관문. 진행할 수 있으면 빈 문자열."""
    if status["state"] != "open":
        return f"사이클 r{status['cycle']} 은 이미 마감됐다"
    if not status["all_done"]:
        return "실행 중이거나 검수가 끝나지 않은 배정이 있다 — 사이클이 끝나지 않았다"
    if decision == "close" and status["rework"]:
        return "재작업 대기 노드가 있다 — 다음 사이클로 재배정하거나 정리한 뒤 마감한다"
    return ""


def _approved(user_answer: str, why: str) -> bool:
    """확정에는 사용자 승인 원문과 판정 근거가 둘 다 있어야 한다."""
    return bool(user_answer.strip() and why.strip())


def _cycle_next(root_id: int, status: dict, out: dict, lock_root, *, confirm: bool, user_answer: str,
                why: str) -> dict:
    """next — 미리보기는 쓰기 0, 확정은 사이클 번호를 올린다."""
    if not confirm:
        return {**out, "dry_run": True}
    if not _approved(user_answer, why):
        return {**out, "ok": False, "why": APPROVAL_NEEDED}
    got = issue_lock.set_wayfinder_cycle(lock_root, root_id, cycle=status["cycle"] + 1, state="open",
                                         by="master", why=f"{why} · 사용자: {user_answer}")
    return {**out, "ok": got["ok"], "cycle": status["cycle"] + 1, "why": got.get("why", "")}


def _close_trial(root_id: int, out: dict, *, rm, branches, check, project):
    """close 시험 머지(push 0). (거절 응답 또는 None, _CloseTrial 또는 None) 을 돌려준다.

    `#1095` — 대역(branches·check)을 주지 않으면 Root 의 프로젝트 작업 저장소·선언 검수 검사로 마감한다.
    """
    if project is None and (branches is None or check is None):
        try:
            project = _root_project(root_id, rm)
        except WP.RootProjectRefused as error:
            return {**out, "ok": False, "why": str(error)}, None
    branches = GitBranches(project.checkout) if branches is None else branches
    check = _project_check(project) if check is None else check
    promote = branches.promote_to_main(root_id, check=check, confirm=False)
    out["promote"] = promote.as_dict()
    if not promote.ok:
        return {**out, "ok": False, "why": "Root → main 시험 머지·검사가 통과하지 않았다"}, None
    return None, _CloseTrial(branches, check, project, promote)


def _cycle_close(root_id: int, status: dict, out: dict, lock_root, *, confirm: bool, user_answer: str,
                 why: str, rm, branches, check, targets, ssh, review_root, register, link, project) -> dict:
    """close — 시험 머지 → (미리보기: 정리 목록) → 확정: push · 마감 기록 · 운영 main 따라 세우기 · 마감 뒤 처리."""
    refused, trial = _close_trial(root_id, out, rm=rm, branches=branches, check=check, project=project)
    if refused is not None:
        return refused
    branches, check, project, promote = trial
    real = isinstance(branches, GitBranches)     # 대역/실경로 판정은 여기 한 곳이다
    if targets is None and not real:
        targets = []                 # 대역 브랜치로 부르면 실제 워커에 SSH 하지 않는다(#1068 대역 사고와 같은 부류)
    if not confirm:
        out["cleanup"] = prune_cycle(root_id, confirm=False, branches=branches, targets=targets, ssh=ssh,
                                     base_tip=promote.merged if promote and not promote.already else "",
                                     project=project)
        return {**out, "dry_run": True}
    if not _approved(user_answer, why):
        return {**out, "ok": False, "why": APPROVAL_NEEDED}
    pushed = branches.promote_to_main(root_id, check=check, confirm=True)
    out["promote"] = pushed.as_dict()
    if not pushed.ok or not (pushed.pushed or pushed.already):
        return {**out, "ok": False, "why": "Root → main push 안 함 — " + (pushed.error or pushed.conflict or "검사")}
    got = issue_lock.set_wayfinder_cycle(lock_root, root_id, cycle=status["cycle"], state="closed",
                                         by="master", why=f"{why} · 사용자: {user_answer}")
    out["ops"] = _ff_ops_main(project.checkout if project else OPS_REPO) if pushed.pushed and real else ""
    if got["ok"]:
        _after_close(root_id, status["cycle"], out, lock_root, real=real, rm=rm, branches=branches,
                     targets=targets, ssh=ssh, review_root=review_root, register=register, link=link,
                     project=project)
    return {**out, "ok": got["ok"], "state": "closed", "why": got.get("why", "")}


def _after_close(root_id: int, cycle: int, out: dict, lock_root, *, real: bool, rm, branches, targets, ssh,
                 review_root, register, link, project) -> None:
    """마감 기록 뒤 — 마감 추적 등록 · 브랜치 정리 · Root 노트. 여기 실패는 마감을 되돌리지 않는다(#1070)."""
    # `#1071` — 노드 커밋이 이제 main 에 있다. 대역 branches 로 부르면 주입한 register 가 있을 때만 등록한다
    #    (#1068·#1070 대역 사고 부류 — 검사가 운영 트윈의 마감 추적에 쓰지 않게).
    if real or register is not None:
        out["tracked"] = track_cycle_nodes(root_id, cycle, lock_root=lock_root, review_root=review_root,
                                           register=register, link=link, logf=_tlog, include_previous=True,
                                           project=project.name if project else REVIEW_PROJECT)
    else:
        out["tracked"] = {"ok": True, "skipped": "대역 branches — 마감 추적 등록 생략", "nodes": [], "errors": []}
    try:
        out["cleanup"] = prune_cycle(root_id, confirm=True, branches=branches, targets=targets, ssh=ssh,
                                     project=project)
    except Exception as error:                                   # noqa: BLE001 — 마감은 이미 끝났다
        out["cleanup"] = {"ok": False, "confirmed": True, "errors": [f"{type(error).__name__}: {error}"],
                          "remote": {"deleted": [], "kept": []}, "workers": []}
    if rm is not None or real:
        try:
            out["cleanup"]["redmine"] = str(wayfinder._port(rm).update_issue(
                root_id, notes=prune_note(out["cleanup"]) + "\n" + track_note(out["tracked"])))
        except Exception as error:                               # noqa: BLE001
            out["cleanup"]["redmine"] = f"[주의] Root 노트 실패 — {type(error).__name__}: {error}"


# ── `#1070` 사이클 마감 뒤 브랜치 정리 ─────────────────────────────────────────────────────────
#
# 규칙: 브랜치는 tip 이 main 에서 도달 가능할 때만 지운다 · 워커 체크아웃은 임시 저장소다(push 뒤 조각
# 브랜치·원격추적 캐시를 지운다) · 워커는 브랜치를 지우지 않는다 — 서버가 SSH 로 한다.
# 원격(Gitea)을 먼저 지우고 워커에서 `fetch --prune` 해야 원격추적 캐시가 걷힌다.

PRUNE_TIMEOUT = 90


def prune_targets(project: str, registry=None) -> list:
    """그 프로젝트의 등록 워커 체크아웃 전부 — [(host, user, path)]. 파견 가용성(dispatch)과 무관하다."""
    from .projects.config import DRIVEN_SSH, ROLE_WORKER, Registry

    config = (registry or Registry.load()).config_of(project)
    return [(shop.host, shop.user, shop.path) for shop in config.workshops.values()
            if shop.role == ROLE_WORKER and shop.driven == DRIVEN_SSH and shop.user and shop.path]


def _plog(msg: str) -> None:
    import sys
    print(f"[wayfinder-prune] {msg}", file=sys.stderr, flush=True)


def prune_worker(host: str, user: str, path: str, root_id: int, *, confirm: bool, ssh=None,
                 base: str = WB.DEFAULT_BASE, reachable=None) -> dict:
    """워커 체크아웃 하나 — `fetch --prune` 뒤 `wayfinder/<R>/*` 로컬 브랜치 중 base 도달 가능·체크아웃 아님만 삭제.

    미리보기(confirm=False)는 fetch 도 하지 않는다(쓰기 0). 그 기계의 `origin/<base>` 는 낡았을 수 있으므로
    (실측: `.43` 이 마감 뒤 fetch 전이라 병합된 n1063 을 「미병합」으로 보였다) 미리보기 판정은 `reachable(tip)`
    — 마스터 저장소 기준 — 으로 한다. 적용은 fetch 뒤 그 기계에서 판정한다(그 기계에만 있는 커밋은 지우지 않는다).
    명령은 `--format` 없이 쓴다: 괄호 인용이 셸마다 달라 한쪽만 조용히 깨진 실측이 있다(cleanup.fmt_arg).
    """
    if ssh is None:
        from .client import bundle
        ssh = bundle._ssh
    out = {"host": host, "path": path, "planned": [], "deleted": [], "kept": [], "tracking": [], "errors": [],
           "fetched": False}

    def git(args: str) -> tuple:
        return ssh(host, user, f'git -C "{path}" {args}', timeout=PRUNE_TIMEOUT)

    prefix = f"{WB.PREFIX}/{root_id}/"
    if confirm:
        rc, text = git("fetch --prune --quiet origin")
        if rc != 0:
            out["errors"].append(f"fetch --prune 실패(rc={rc}) — {text[-160:]}")
            _plog(f"{host} fetch --prune 실패 — 아무것도 지우지 않았다")
            return out
        out["fetched"] = True
    rc, current = git("branch --show-current")
    if rc != 0:
        out["errors"].append(f"현재 브랜치를 읽지 못했다(rc={rc}) — {current[-160:]}")
        return out
    current = current.strip()
    rc, listing = git(f"for-each-ref refs/heads/{prefix} refs/remotes/origin/{prefix}")
    if rc != 0:
        out["errors"].append(f"브랜치 목록 실패(rc={rc}) — {listing[-160:]}")
        return out
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        tip, ref = parts[0], parts[-1]
        if ref.startswith("refs/remotes/"):
            out["tracking"].append(ref.removeprefix("refs/remotes/"))
            continue
        name = ref.removeprefix("refs/heads/")
        if not WB.is_ours(name, root_id):
            out["kept"].append([name, tip, "이 Root 의 브랜치 이름 규약 밖"])
        elif name == current:
            out["kept"].append([name, tip, "체크아웃 중 — 지우지 않는다"])
        elif (reachable(tip) if (reachable is not None and not confirm)
              else git(f"merge-base --is-ancestor {tip} origin/{base}")[0] == 0):
            out["planned"].append([name, tip])
        else:
            out["kept"].append([name, tip, f"origin/{base} 에 병합되지 않았다 — 그 기계에만 있는 커밋일 수 있다"])
    if confirm:
        for name, tip in out["planned"]:
            rc, text = git(f"branch -D {name}")
            if rc == 0:
                out["deleted"].append([name, tip])
            else:
                out["errors"].append(f"{name} 삭제 실패 — {text[-160:]}")
    _plog(f"{host} {'적용' if confirm else '미리보기'} — 지울 것 {len(out['planned'])} · 지움 {len(out['deleted'])} · "
          f"남김 {len(out['kept'])} · 원격추적 {len(out['tracking'])}{'(prune 뒤 남음)' if confirm else ''} · "
          f"오류 {len(out['errors'])}")
    return out


def prune_cycle(root_id: int, *, confirm: bool = False, branches=None, targets=None, ssh=None,
                base_tip: str = "", project=None) -> dict:
    """원격(Gitea) → 워커 순서로 정리한다. 기본은 미리보기(쓰기 0). 실패는 모아서 돌려주고 되돌리지 않는다."""
    root_id = wayfinder._issue_id(root_id, "Root")
    if project is None and (branches is None or targets is None):
        # `#1095` — Root 프로젝트의 작업 저장소·등록 워커. 못 풀면 아무것도 지우지 않는다.
        try:
            project = _root_project(root_id)
        except WP.RootProjectRefused as error:
            return {"ok": False, "confirmed": confirm, "root_id": root_id, "why": str(error),
                    "remote": {"deleted": [], "kept": []}, "workers": [], "errors": [str(error)]}
    branches = GitBranches(project.checkout) if branches is None else branches
    targets = prune_targets(project.name) if targets is None else targets
    remote = branches.prune_remote(root_id, confirm=confirm, base_tip=base_tip)
    judge = getattr(branches, "reachable", None)
    reachable = (lambda tip: judge(tip, remote.base_tip)) if judge and remote.base_tip else None
    workers = []
    for host, user, path in targets:
        try:
            workers.append(prune_worker(host, user, path, root_id, confirm=confirm, ssh=ssh, reachable=reachable))
        except Exception as error:                                   # noqa: BLE001 — 한 기계가 나머지를 막지 않는다
            workers.append({"host": host, "path": path, "planned": [], "deleted": [], "kept": [], "tracking": [],
                            "errors": [f"{type(error).__name__}: {error}"], "fetched": False})
    errors = list(remote.errors) + [f"{w['host']}: {e}" for w in workers for e in w["errors"]]
    return {"ok": not errors, "confirmed": confirm, "root_id": root_id, "remote": remote.as_dict(),
            "workers": workers, "errors": errors}


def prune_note(result: dict) -> str:
    """Root 노트 — 지운 것·남긴 것과 이유. 사실만 싣는다(자동 경로 글에 명령형을 쓰지 않는다)."""
    remote = result["remote"]
    lines = [f"[#1070] 사이클 마감 뒤 브랜치 정리 — {'적용' if result['confirmed'] else '미리보기'}"
             f" · 오류 {len(result['errors'])}",
             f"- Gitea: 지움 {len(remote['deleted'])} · 남김 {len(remote['kept'])}"]
    lines += [f"  - 지움 `{b}` {t[:12]}" for b, t in remote["deleted"]]
    lines += [f"  - 남김 `{b}` {t[:12]} — {why}" for b, t, why in remote["kept"]]
    for w in result["workers"]:
        lines.append(f"- {w['host']}: 지움 {len(w['deleted'])} · 남김 {len(w['kept'])} · "
                     f"원격추적 남음 {len(w['tracking'])}" + (" · fetch --prune 함" if w["fetched"] else ""))
        lines += [f"  - 남김 `{b}` {t[:12]} — {why}" for b, t, why in w["kept"]]
    lines += [f"- [주의] {e}" for e in result["errors"]]
    return "\n".join(lines)


def _tlog(msg: str) -> None:
    import sys
    print(msg, file=sys.stderr, flush=True)


def track_note(tracked: dict) -> str:
    """`#1071` Root 노트 — 노드별 마감 추적 등록 결과(사실만)."""
    if tracked.get("skipped"):
        return f"[#1071] 노드 마감 추적 — {tracked['skipped']}"
    lines = [f"[#1071] 노드 마감 추적 등록 — 노드 {len(tracked.get('nodes') or [])}건 · 실패 {len(tracked.get('errors') or [])}"]
    lines += [f"- #{r['issue_id']}: r{r['cycle']} · 작성 계열 {r['family']} · 해시 {r['hashes']} · "
              f"{'등록' if r['registered'] else '실패'}{' (이미)' if r.get('already') else ''}"
              for r in tracked.get("nodes") or ()]
    lines += [f"- [주의] {e}" for e in tracked.get("errors") or ()]
    return "\n".join(lines)


def _main(argv=None) -> int:
    """사람용 표면: `python -m master.wayfinder_dispatch prune <R> [--confirm]` — 기본은 미리보기(쓰기 0)."""
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="python -m master.wayfinder_dispatch")
    ap.add_argument("op", choices=("prune",))
    ap.add_argument("root_id", type=int)
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--note", action="store_true", help="결과를 Root 노트로 남긴다(적용일 때)")
    a = ap.parse_args(argv)
    result = prune_cycle(a.root_id, confirm=a.confirm)
    if a.confirm and a.note:
        from . import redmine
        result["redmine"] = str(redmine.update_issue(a.root_id, notes=prune_note(result)))
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    import sys
    sys.exit(_main())
