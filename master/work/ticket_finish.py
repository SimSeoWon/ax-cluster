"""요청자가 메인 브랜치에 적용한 티켓 작업의 마감을 대신 기록한다 (`#1467`).

적용과 push 는 요청자 기계에서 끝났다. 여기서는 프로젝트의 Gitea 저장소를 읽어 정말 올라갔는지 확인하고, 마감 추적에
올려 자동 리뷰를 잇고, Root 티켓을 닫는다. 기록하는 코드는 마스터의 적용 명령(`main_apply`)과 같다.

두 번 불러도 한 번만 기록한다. 부를 때마다 워커 PC 의 브랜치 정리를 부탁한다(`worker_clean`, `#1498`).
"""
from __future__ import annotations

import threading

from .. import cycle_block as CB
from .. import issue_record as REC
from .. import ticket_block as TB
from ..issue_span import SpanError, span_source, verify_span
from . import main_apply, worker_clean
from .prefill_close import CloseError

_one = threading.Lock()                         # 같은 마감을 두 번 적지 않게 한 줄로 세운다


def _applied(project: str, end: str, commit: str) -> tuple[str, list[str], str]:
    """Gitea 저장소에서 확인한 직전 커밋, 들어간 커밋들, 저장소 경로."""
    git, repo, branch = span_source(project)
    rc, rows = git("rev-list", "--first-parent", "--parents", f"refs/heads/{branch}")
    if rc != 0:
        raise CloseError(f"메인 브랜치를 읽지 못했다 — {rows[:200]}")
    merge, before = main_apply.merge_of(rows, end)
    if not merge or merge != commit:
        raise CloseError(f"메인 브랜치에 적용된 것을 확인하지 못했다 — 분산작업 브랜치의 끝 {end[:12]} · "
                         f"보고한 커밋 {commit[:12] or '없음'} · 저장소 {merge[:12] or '없음'}")
    got = verify_span(git, base=before, end=merge, branch=branch)
    return before, [f"{h} {s}".rstrip() for h, s in zip(got["hashes"], got["subjects"])], repo


def finish(work: dict, *, project: str, commit: str, opinion: str, rm=None) -> dict:
    """마감을 기록한다 → `{ok, already, issue_id, why}`. 받을 수 없으면 `CloseError`."""
    from ..issue_infra import project_root, requester_is_master
    from ..issue_remote import infra_fixes_hook

    work_id, issue, opinion = str(work.get("work_id") or ""), int(work.get("redmine_issue_id") or 0), " ".join(opinion.split())
    if not project or project != work.get("project"):
        raise CloseError(f"다른 프로젝트의 작업이다 — 요청 {project or '없음'} · 작업 {work.get('project') or '없음'}")
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    if work.get("merge_status") != "merged":
        raise CloseError("아직 메인 브랜치에 적용하지 않은 작업이다")
    if not opinion:
        raise CloseError("사용자의 말이 비었다")
    if requester_is_master(project):
        raise CloseError(f"{project} 는 마스터에서 적용하는 프로젝트다")
    rm = CB.port(rm)
    with _one:
        try:
            parent, section = CB.load(rm, issue, work_id)
            before, commits, repo = _applied(project, CB.end_of(section, parent.start_rev), commit)
        except (CB.ParentError, TB.TicketError, SpanError) as e:
            raise CloseError(str(e)) from e
        root, out = project_root(project), {"ok": True, "already": False, "issue_id": issue, "why": ""}
        if main_apply.recorded(root, rm.get_issue(issue), issue, before, commit):
            worker_clean.ask(root, project, work_id, issue)
            return {**out, "already": True}
        main_apply.record(root, issue, base=before, end=commit, commits=commits, branch=section.main_branch,
                          opinion=opinion, project=project, rm=rm,
                          hooks={"health_hook": REC.default_health_hook, "fixes_hook": infra_fixes_hook(repo)})
        worker_clean.ask(root, project, work_id, issue)
        return out
