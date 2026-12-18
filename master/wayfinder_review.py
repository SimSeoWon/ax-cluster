"""웨이파인더 노드 검수 — 요청자 검수(통과·재작업)를 단계별로 한다 (`#1050`·`#1068`, `#1278` 분리).

사용자 결정(#1050 노트, 「1번으로 가자.」): 도구 하나 · 기본 미리보기 · confirm=True + 사용자 원문일 때만 쓴다.
pass 순서 = (작업 노드) Root 머지 → 사이클 기록 → 배정 「승인됨」 → 티켓 「완료」·100(이 배정에 한해 완료 관문 통과)
→ 맵 갱신 → 배정 해제. 각 단계는 끝났는지 먼저 보고 건너뛰므로, 중간 실패 뒤 같은 호출을 다시 부르면 남은 단계부터
이어 간다. rework = 근거 노트 → 같은 티켓 재작업 상태(재배정은 사이클 판정 뒤 사람이 정한다, #1068).
공개 진입점은 `wayfinder_dispatch.review`(MCP·검사 계약)이고 이 모듈은 그 본체다.
"""
from __future__ import annotations

import functools

from . import issue_lock, map_block, wayfinder
from . import wayfinder_dispatch as D
from . import wayfinder_project as WP

VERDICTS = ("pass", "rework")
NEEDS_RESULT = ("작업",)          # 제출 결과(커밋 범위)가 있어야 통과하는 노드 타입
RETRY = "같은 호출을 다시 부르면 끝난 단계는 건너뛰고 이어 간다"


class _ReviewStop(Exception):
    def __init__(self, step: str, why: str):
        super().__init__(why)
        self.step, self.why = step, why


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
        return _review_locked(issue_id, verdict, why, confirm=confirm, user_answer=user_answer, rm=rm,
                              lock_root=lock_root, map_hook=map_hook, branches=branches, check=check,
                              project=project)


def _review_problem(verdict: str, marker, record: dict | None, node_type: str) -> str:
    """노드 표지·배정 상태 관문. 검수할 수 있으면 빈 문자열."""
    allowed = (issue_lock.NODE_REVIEW, issue_lock.NODE_ACCEPTED) if verdict == "pass" else (issue_lock.NODE_REVIEW,)
    if marker is None:
        return "웨이파인더 노드 표지가 없는 일감이다"
    if record is None:
        return "분산 배정이 없다 — 이미 해제됐거나 발주되지 않았다"
    if record["root_id"] != marker.root:
        return "배정의 Root 와 노드 표지의 Root 가 다르다"
    if record["state"] not in allowed:
        return (f"검수할 수 있는 상태가 아니다 ({record['state']}) — 원격 종료가 확인돼 검수 대기인 배정만 "
                "받는다")
    if verdict == "pass" and node_type in NEEDS_RESULT and not record.get("result"):
        return f"{node_type} 노드는 제출된 결과(커밋 범위)가 있어야 통과한다 — 재작업으로 돌리거나 제출을 확인한다"
    if verdict == "pass" and node_type in NEEDS_RESULT and not record.get("child_branch"):
        return "Root 에서 갈라진 자식 브랜치가 없는 배정이다(#1068 이전 발주) — Root 머지 대상이 없다"
    return ""


def _review_locked(issue_id: int, verdict: str, why: str, *, confirm: bool, user_answer: str, rm, lock_root,
                   map_hook, branches, check, project) -> dict:
    """node_guard 안 — 관문 → (#1095 Root 프로젝트 해석) → 미리보기 또는 확정."""
    record = issue_lock.node_assignments(lock_root).get(issue_id)
    issue = wayfinder._get(rm, issue_id)
    try:
        marker = map_block.parse_node(issue.get("description") or "")
    except map_block.MapError:
        marker = None
    node_type = marker.type if marker else ""
    view = _review_view(issue_id, record, issue, node_type)
    problem = _review_problem(verdict, marker, record, node_type)
    if problem:
        return {"ok": False, "why": problem, "node": view}
    merge_needed = verdict == "pass" and node_type in NEEDS_RESULT
    if merge_needed and (branches is None or check is None):
        # `#1095` — Root 의 프로젝트 작업 저장소·선언 검수 검사로 머지·검사한다.
        if project is None:
            try:
                project = D._root_project(record["root_id"], rm)
            except WP.RootProjectRefused as error:
                return {"ok": False, "why": str(error), "node": view}
        branches = D.GitBranches(project.checkout) if branches is None else branches
        check = D._project_check(project) if check is None else check
    if not confirm:
        return _review_preview(verdict, record, view, merge_needed, branches, check)
    if not why.strip() or not user_answer.strip():
        return {"ok": False, "why": "검수 근거와 사용자 승인 원문이 필요하다", "node": view}
    steps = []
    try:
        if verdict == "rework":
            _rework(issue_id, record, why, user_answer, rm=rm, lock_root=lock_root, steps=steps)
        else:
            _pass(issue_id, issue, record, why, user_answer, merge_needed=merge_needed, branches=branches,
                  check=check, rm=rm, lock_root=lock_root, map_hook=map_hook, steps=steps)
    except _ReviewStop as stop:
        return {"ok": False, "verdict": verdict, "step": stop.step, "why": stop.why, "steps": steps,
                "retry": RETRY, "node": view}
    return {"ok": True, "verdict": verdict, "steps": steps, "node": view}


def _review_preview(verdict: str, record: dict, view: dict, merge_needed: bool, branches, check) -> dict:
    """미리보기(쓰기 0) — 작업 노드 pass 는 자식을 Root 위에 시험 머지·검사만 한다(push 0)."""
    out = {"ok": True, "dry_run": True, "verdict": verdict, "node": view}
    if merge_needed and record["state"] == issue_lock.NODE_REVIEW:
        trial = branches.merge_into_root(record["root_id"], record["child_branch"], check=check, confirm=False)
        out["merge"] = trial.as_dict()
        out["ok"] = trial.ok
    return out


def _advance(lock_root, issue_id: int, aid: str, to: str, why: str, steps: list) -> None:
    got = issue_lock._advance_node_assignment(lock_root, issue_id, assignment_id=aid, to=to, by="master", why=why)
    if not got["ok"]:
        raise _ReviewStop("ledger", got["why"])
    steps.append(to)


def _rework(issue_id: int, record: dict, why: str, user_answer: str, *, rm, lock_root, steps: list) -> None:
    """문제 지적 — 근거 노트 → 재작업 대기. 재배정은 하지 않는다(#1068)."""
    aid = record["assignment_id"]
    written = rm.update_issue(issue_id, notes=(
        f"웨이파인더 검수 — 문제 지적 · 워커 {record['worker']} · 배정 {aid}\n\n"
        f"지적 내용: {why}\n사용자 승인: {user_answer}\n\n"
        f"재배정은 사이클 판정(다음 사이클) 뒤 사람이 정한다 — 전진한 Root 에서 새 자식 브랜치로 시작한다."))
    if str(written).startswith("[주의]"):
        raise _ReviewStop("redmine", written)
    steps.append("note")
    _advance(lock_root, issue_id, aid, issue_lock.NODE_REWORK, why, steps)


def _merge_and_note(record: dict, *, branches, check, lock_root, steps: list) -> None:
    """작업 노드 — 자식을 Root 에 머지(검사 통과일 때만 push)하고 사이클 기록에 남긴다."""
    merged = branches.merge_into_root(record["root_id"], record["child_branch"], check=check, confirm=True)
    if not merged.ok or not (merged.pushed or merged.already):
        why_merge = merged.error or merged.conflict or f"검사 불통과 {merged.check}"
        raise _ReviewStop("merge", f"Root 머지 안 함 — {why_merge}")
    steps.append("merged" if merged.pushed else "merged_already")
    # `#1071` — 배정 기록은 `finished` 에서 지워진다. 그 전에 작성 계열·커밋 범위를 사이클 기록에 남긴다 —
    #    사이클 close 가 이것으로 노드마다 마감 추적을 등록해야 리뷰가 실제 작성 계열을 본다.
    noted = D.note_node(lock_root, record)
    if not noted["ok"]:
        raise _ReviewStop("cycle_node", noted.get("why") or str(noted))
    steps.append("cycle_node")


def _close_ticket(issue_id: int, record: dict, why: str, user_answer: str, *, rm, lock_root) -> str:
    """노드 티켓 「완료」·100 — 이 배정이 승인됨일 때만 완료 관문이 연다(#1050). 실패면 _ReviewStop."""
    aid = record["assignment_id"]

    def gate(n):
        current = issue_lock.node_assignments(lock_root).get(int(n))
        ok = bool(current and current["assignment_id"] == aid and current["state"] == issue_lock.NODE_ACCEPTED)
        return {"apply": not ok, "ok": ok,
                "why": "검수 통과한 배정의 마감" if ok else "검수 통과 기록과 배정이 맞지 않는다"}

    written = rm.update_issue(issue_id, notes=_pass_note(record, why, user_answer),
                              status_name=wayfinder.DONE, done_ratio=100, completion_gate=gate)
    if str(written).startswith("[주의]") or wayfinder._get(rm, issue_id).get("status") != wayfinder.DONE:
        raise _ReviewStop("redmine", str(written))
    return "closed"


def _pass(issue_id: int, issue: dict, record: dict, why: str, user_answer: str, *, merge_needed: bool, branches,
          check, rm, lock_root, map_hook, steps: list) -> None:
    """통과 — 끝난 단계는 건너뛴다: 머지·사이클 기록 → 승인됨 → 티켓 마감 → 맵 → 배정 해제."""
    aid = record["assignment_id"]
    if merge_needed:
        _merge_and_note(record, branches=branches, check=check, lock_root=lock_root, steps=steps)
    if record["state"] == issue_lock.NODE_REVIEW:
        _advance(lock_root, issue_id, aid, issue_lock.NODE_ACCEPTED, why, steps)
    if issue.get("status") != wayfinder.DONE:
        steps.append(_close_ticket(issue_id, record, why, user_answer, rm=rm, lock_root=lock_root))
    mapped = map_hook(issue_id, rm=rm)
    if not mapped.get("ok"):
        raise _ReviewStop("map", str(mapped.get("why") or mapped))
    steps.append("map")
    _advance(lock_root, issue_id, aid, "finished", why, steps)
