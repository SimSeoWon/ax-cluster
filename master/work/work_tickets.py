"""분산 작업의 티켓 (`#1381`) — 등록이 부모 일감을, 파견 직전이 조각마다 하위 티켓을 만든다.

조각 명세에 작업 항목(`items`)이 있는 등록만 쓴다. 부모 일감 하나가 분산작업용 Root 이고, 그 본문의 전용
섹션(`cycle_block`)에 사이클의 상태 · 시작 리비전 · 하위 일감 · 작업 브랜치가 쌓인다.

    등록        부모 일감 → 섹션 사이클 1 「준비」 → 큐에 번호 기록
    파견 직전   골조가 시작 리비전 위에 있는지 확인 → 하위 티켓 → 섹션 「진행 중」

[중요] 티켓을 못 만들면 파견하지 않는다. 다시 부르면 이미 만든 티켓을 쓰고 이어 간다.
[중요] 조각의 배정과 재시도 상태는 큐가 기준이다. 하위 티켓 닫기와 다음 사이클은 여기 없다(`#1314` N6).
"""
from __future__ import annotations

from master import cycle_block as CB
from master import ticket_block as TB
from master import tickets as TK

from ..projects.config import ProjectConfig
from . import attempt, twin_base
from .branch_names import durable_branch

ITEM_TEXT = ("id", "type", "kind", "target", "todo")
ITEM_FIELDS = (*ITEM_TEXT, "files", "code")
REQUESTER = "마스터"
_CLOSED = ("submitted", "verified", "failed", "cancelled")


class WorkTicketError(RuntimeError):
    """티켓을 만들 수 없다 — 사유 문장을 담는다."""


def _rel(path: str) -> str:
    s = path.strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def items_of(stem: str, raw) -> tuple[TB.Item, ...]:
    """명세의 작업 항목(dict 목록)을 티켓 항목으로 바꾼다."""
    out = []
    for i, d in enumerate(raw):
        at = f"{stem}: items[{i}]"
        if not isinstance(d, dict):
            raise WorkTicketError(f"{at} 가 객체가 아니다")
        unknown = [str(k) for k in d if k not in ITEM_FIELDS]
        if unknown:
            raise WorkTicketError(f"{at} 의 모르는 칸: {', '.join(unknown)} (받는 칸 {', '.join(ITEM_FIELDS)})")
        bad = [k for k in ITEM_TEXT if not isinstance(d.get(k), str) or not d[k].strip()]
        files = d.get("files")
        if not isinstance(files, list) or not files or not all(isinstance(f, str) and f.strip() for f in files):
            bad.append("files")
        if not isinstance(d.get("code", ""), str):
            bad.append("code")
        if bad:
            raise WorkTicketError(f"{at} 의 칸이 비었거나 형이 다르다: {', '.join(bad)}")
        out.append(TB.Item(files=tuple(map(_rel, files)), code=d.get("code", ""),
                           **{k: d[k].strip() for k in ITEM_TEXT}))
    return tuple(out)


def _child(key: str, no: int, base: str, rev: str, branch: str, data: dict) -> TB.Child:
    return TB.Child(key, no, base, rev, branch, items_of(str(data.get("stem") or key), data.get("items") or []),
                    data.get("contracts") or "", data.get("instruction") or "")


def _parent(work_id: str, request: str, project: str, rev: str, specs) -> TB.Parent:
    plan = []
    for i, s in enumerate(specs, 1):
        after = f" (먼저 끝낼 조각: {', '.join(map(str, s.depends_on))})" if s.depends_on else ""
        plan.append(f"{i}. {s.stem}{after}")
        plan += [f"   - {it.id} {it.type} {it.kind}: {TB._span(' '.join(it.target.split()))}"
                 for it in items_of(s.stem, s.items)]
    return TB.Parent(work_id, request, project, REQUESTER, rev, "\n".join(plan))


# ── 등록 ────────────────────────────────────────────────────────────────

def start_revision(paths, specs, request: str) -> str:
    """항목이 있는 등록을 큐보다 먼저 검사한다 → 시작 리비전(원격 main). 항목이 없으면 빈 글."""
    having = [s for s in specs if s.items]
    if not having:
        return ""
    if len(having) != len(specs):
        raise WorkTicketError("작업 항목이 있는 조각과 없는 조각이 섞였다 — 항목이 없는 조각: "
                              + ", ".join(s.stem for s in specs if not s.items))
    cfg = ProjectConfig.load(paths.config)
    if not cfg.requester_is_master:
        raise WorkTicketError(f"작업 항목은 요청자가 마스터인 프로젝트만 받는다 — `{paths.name}` 은 아니다")
    if not cfg.redmine_project:
        raise WorkTicketError(f"`{paths.name}` 의 `redmine.project` 가 비었다 — 다른 프로젝트로 대신하지 않는다")
    rev = twin_base.remote_heads(paths).get(cfg.branch, "")
    if not rev:
        raise WorkTicketError(f"원격에 `{cfg.branch}` 이 없어 시작 리비전을 정할 수 없다")
    for s in specs:
        files = {_rel(f) for f in [*s.target_files, s.target_file, s.header_file] if f}
        for it in items_of(s.stem, s.items):
            outside = [f for f in it.files if f not in files]
            if outside:
                raise WorkTicketError(f"{s.stem}: {it.id} 의 파일이 이 조각의 파일이 아니다 — {', '.join(outside)}")
        try:                                              # 파견 때 깨질 글을 등록 때 거절한다
            TB.render(_child("check", 1, "base", rev, "work", vars(s)))
        except TB.TicketError as e:
            raise WorkTicketError(f"{s.stem}: 티켓으로 쓸 수 없다 — {e}") from e
    try:
        TB.render(_parent("check", request, paths.name, rev, specs))
    except TB.TicketError as e:
        raise WorkTicketError(f"부모 티켓으로 쓸 수 없다 — {e}") from e
    return rev


def open_work(paths, work_id: str, *, title: str, request: str, specs, main_branch: str, start_rev: str,
              version: str = "", rm=None) -> int:
    """부모 일감을 만들고 섹션에 사이클 1 「준비」를 적는다 → 일감 번호."""
    got = TK.publish(_parent(work_id, request, paths.name, start_rev, specs), title=f"[분산 작업] {title}",
                     project=ProjectConfig.load(paths.config).redmine_project, version=version, rm=rm)
    if not got["ok"]:
        raise WorkTicketError(f"부모 일감을 만들지 못했다 ({got['step']}) — {got['why']}"
                              + (f" · 이미 생긴 일감 #{got['id']}" if got["id"] else ""))
    first = CB.Section(main_branch, (CB.Cycle(1),))
    saved = CB.save(got["id"], lambda old: old or first, rm=rm)
    if not saved["ok"]:
        raise WorkTicketError(f"부모 일감 #{got['id']} 에 사이클 섹션을 쓰지 못했다 — {saved['why']}")
    return got["id"]


# ── 파견 직전 ───────────────────────────────────────────────────────────

def _load_parent(rm, issue: int, work_id: str) -> tuple[TB.Parent, CB.Section]:
    got = rm.get_issue(issue)
    if not isinstance(got, dict) or got.get("error"):
        raise WorkTicketError(f"부모 일감 #{issue} 을 읽지 못했다 — {(got or {}).get('error')}")
    body = got.get("description") or ""
    parent, section = TB.parse(body), CB.read(body)
    if not isinstance(parent, TB.Parent) or parent.key != work_id:
        raise WorkTicketError(f"#{issue} 은 이 작업의 부모 티켓이 아니다")
    if section is None:
        raise WorkTicketError(f"부모 일감 #{issue} 에 사이클 섹션이 없다")
    return parent, section


def _check_descends(paths, branch: str, start: str, base: str) -> None:
    try:
        attempt._git(paths.repo, "fetch", "origin", f"refs/heads/{branch}")
        attempt._git(paths.repo, "merge-base", "--is-ancestor", start, base)
    except attempt.GitError as e:
        raise WorkTicketError(f"골조 {base[:8]} 가 시작 리비전 {start[:8]} 위에 있는지 확인되지 않았다 — "
                              f"{str(e)[:120]}") from e


def _publish_child(rm, child: TB.Child, *, title: str, project: str, version: str, parent: int) -> int:
    got = TK.publish(child, title=title, project=project, version=version, parent_id=parent, rm=rm)
    if not got["ok"]:
        raise WorkTicketError(f"하위 티켓을 만들지 못했다 ({got['step']}) — {got['why']}")
    if got["reused"]:                                     # 발행은 옛 본문을 고치지 않는다 — 위치가 같은지 본다
        old = TB.parse(rm.get_issue(got["id"]).get("description") or "")
        for name in ("cycle", "base_branch", "base_rev", "work_branch"):
            if getattr(old, name) != getattr(child, name):
                raise WorkTicketError(f"이미 있는 하위 티켓 #{got['id']} 의 작업 위치가 지금과 다르다 — "
                                      f"{getattr(old, name)} · 지금 {getattr(child, name)}")
    return got["id"]


def open_cycle(paths, work_id: str, *, call, rm) -> str:
    """하위 티켓을 만들고 사이클을 「진행 중」으로 바꾼다 → 한 줄 결과. 못 하면 `WorkTicketError`."""
    got = call("GET", f"/api/v1/works/{work_id}") or {}
    work, data = got.get("work") or {}, got.get("task_data") or {}
    if work and not work.get("tickets"):
        return "티켓 작업이 아니다"
    if rm is None:
        raise WorkTicketError("시험용 큐에는 시험용 Redmine 을 함께 준다")
    no, issue = int(work.get("round") or 1), int(work.get("redmine_issue_id") or 0)
    if not issue:
        raise WorkTicketError("큐에 부모 일감 번호가 없다")
    parent, section = _load_parent(rm, issue, work_id)
    cycle, base = section.cycles[-1], twin_base.resolve(paths, work_id)
    if not base.commit:
        raise WorkTicketError(f"골조 브랜치를 확인하지 못했다 — {base.error or base.branch}")
    if (section.main_branch, cycle.no) != (base.branch, no):
        raise WorkTicketError(f"#{issue} 의 섹션이 큐와 다르다 — 섹션 {section.main_branch} 사이클 {cycle.no} · "
                              f"큐 {base.branch} 라운드 {no}")
    tasks = {durable_branch(work_id, t["task_id"], no): t for t in got.get("tasks") or []
             if int(t.get("round") or 1) == no and t.get("status") != "cancelled"}
    if cycle.state == CB.RUNNING:
        if cycle.start_rev != base.commit:
            raise WorkTicketError(f"골조가 티켓을 만든 뒤에 바뀌었다 — 티켓 {cycle.start_rev[:8]} · "
                                  f"지금 {base.commit[:8]}")
        known = {w.branch for w in cycle.works}
        missing = [b for b, t in tasks.items() if b not in known and t.get("status") not in _CLOSED]
        if missing:
            raise WorkTicketError(f"하위 티켓이 없는 조각이 있다 — {', '.join(missing)}")
        return f"부모 #{issue} · 사이클 {no} 이어 감 · 하위 {len(cycle.works)}건"
    if cycle.state != CB.READY:
        raise WorkTicketError(f"사이클 {no} 이 「{cycle.state}」다 — 파견할 수 있는 상태가 아니다")
    _check_descends(paths, base.branch, parent.start_rev, base.commit)
    project = ProjectConfig.load(paths.config).redmine_project
    works = []
    for branch, t in tasks.items():
        d = data.get(t["task_id"]) or {}
        child = _child(f"{work_id}:r{no}:{t['task_id']}", no, base.branch, base.commit, branch, d)
        iid = _publish_child(rm, child, title=f"[분산 작업] {work.get('title') or work_id} · {d.get('stem') or ''}",
                             project=project, version=str(work.get("fixed_version") or ""), parent=issue)
        works.append(CB.Work(iid, branch))
    saved = CB.save(issue, lambda old: CB.revise(old, state=CB.RUNNING, start_rev=base.commit, works=tuple(works)),
                    rm=rm)
    if not saved["ok"]:
        raise WorkTicketError(f"부모 일감 #{issue} 의 사이클을 고치지 못했다 — {saved['why']}")
    return f"부모 #{issue} · 사이클 {no} 시작 · 하위 {len(works)}건"


def before_dispatch(paths, work_id: str, *, api=None, rm=None) -> tuple[bool, str]:
    """파견해도 되나 → (그런가, 사유). 무엇이 실패해도 예외 대신 사유를 준다."""
    from . import runner
    if rm is None and api is None:
        from master import redmine as rm
    try:
        return True, open_cycle(paths, work_id, call=api or runner._api, rm=rm)
    except Exception as e:                                # noqa: BLE001 — 사유를 큐에 남기고 다음 회차에 다시 한다
        said = str(e) if isinstance(e, (WorkTicketError, TB.TicketError)) else f"{type(e).__name__}: {e}"
        return False, f"티켓 — {said}"
