"""분산 작업의 티켓 (`#1381` · `#1387`) — 등록이 부모 일감을, 파견 직전이 태스크마다 하위 티켓을 만든다.

조각 명세에 작업 항목(`items`)이 있는 등록만 쓴다. 부모 일감 하나가 분산작업용 Root 이고(새로 만들거나, 인터뷰한 일감을 그대로 쓴다), 그 본문의 전용
섹션(`cycle_block`)에 사이클의 상태 · 시작 리비전 · 하위 일감 · 태스크 브랜치가 쌓인다.

    등록        관계 있는 조각을 한 태스크로 묶음 → 부모 일감 → 사이클 1 「준비」 → 태스크 → 분산작업 브랜치
    0단계       초안만 보인다 → 확정한 초안과 같으면 등록한다 (`#1396`, 판정은 `prefill`)
    파견 직전   하위 티켓 → 섹션에 시작 리비전과 하위 일감 → 태스크에 티켓 번호 → 사이클 「진행 중」 → 부모 일감 「진행」

[중요] 티켓을 못 만들면 파견하지 않는다. 다시 부르면 이미 만든 티켓을 쓰고 이어 간다.
[중요] 조각의 배정과 재시도 상태는 큐가 기준이다. 머지와 버리기는 `prefill_close`, 되돌리기는 `cycle_revert`, 정리는
`branch_clean` 이 한다.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from dataclasses import dataclass, replace

from master import cycle_block as CB
from master import git_branches
from master import ticket_block as TB
from master import tickets as TK

from ..graph import dependency
from ..projects.config import ProjectConfig
from . import attempt, cpp_ticket, prefill, ticket_check, twin_base, work_groups
from .branch_names import durable_branch
from .work_groups import rel as _rel

ITEM_TEXT = ("id", "type", "kind", "target", "todo")
ITEM_FIELDS = (*ITEM_TEXT, "files", "code")
OPINION_HEAD = "이 일을 하게 된 사용자 의견"
_CLOSED = ("submitted", "verified", "failed", "cancelled")
WAITING, STARTED = "신규", "진행"                        # 부모 일감의 Redmine 상태 (`#1500`)


class WorkTicketError(RuntimeError):
    """티켓을 만들 수 없다 — 사유 문장을 담는다."""


@dataclass(frozen=True)
class Plan:
    """등록할 내용 — 시작 리비전, 묶음, 묶음마다 명세 하나, 사람에게 알릴 것."""

    start_rev: str
    groups: list
    specs: list
    notices: list
    phase: str = ""             # 0단계면 `TB.PREFILL`
    parent: int = 0             # 부모로 쓸 이미 있는 일감. 0 이면 새로 만든다
    version: str = ""           # 그 일감의 마일스톤
    cycle: int = 1
    left: tuple = ()            # 비어 있는데 어느 티켓에도 없는 함수 (`#1405`)
    opened: bool = False        # 큐가 이미 이 사이클로 열려 있나 — 끊긴 요청을 이어서 한다
    have: tuple[str, ...] = ()  # 그때 이미 등록된 조각


@dataclass(frozen=True)
class Draft:
    """발행하기 전에 사람이 볼 하위 티켓들. `id` 는 내용에서 나온 값이라 내용이 바뀌면 달라진다."""

    id: str
    parent: int
    tickets: tuple[dict, ...]
    notices: tuple[str, ...]
    cycle: int = 1
    left: tuple[str, ...] = ()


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
                    data.get("contracts") or "", data.get("instruction") or "", data.get("phase") or "")


def _requested_by(cfg: ProjectConfig) -> str:
    """티켓의 「요청한 곳」 — 마스터이거나 요청자 기계(`.33` 처럼 끝자리만). 요청자가 없는 프로젝트면 빈 글이다."""
    if cfg.requester_is_master:
        return "마스터"
    if cfg.requester:                                     # 모르는 값은 작업장으로 짐작하지 않는다 (`#814`)
        return ""
    return " · ".join(re.sub(r"^\d+\.\d+\.\d+(?=\.\d+$)", "", h) for h in cfg.requester_hosts())


def _parent(work_id: str, request: str, cfg: ProjectConfig, rev: str, groups, specs) -> TB.Parent:
    plan = []
    for i, (g, s) in enumerate(zip(groups, specs), 1):
        plan.append(f"{i}. {' → '.join(g.names)}")
        plan += [f"   - {it.id} {it.type} {it.kind}: {TB._span(' '.join(it.target.split()))}"
                 for it in items_of(s.stem, s.items)]
    return TB.Parent(work_id, request, cfg.name, _requested_by(cfg), rev, "\n".join(plan))


# ── 등록 ────────────────────────────────────────────────────────────────

def _check_links(paths, groups) -> list[str]:
    """의존 그래프로 빠뜨린 관계를 찾는다. 있거나 그래프를 못 읽으면 `WorkTicketError`, 없으면 알릴 것."""
    try:
        if not dependency.exists(paths):
            raise WorkTicketError("의존 그래프가 없어 빠뜨린 관계를 확인할 수 없다")
        conn = dependency.connect(paths)
        try:
            known = {r["name"] for r in conn.execute("SELECT name FROM files")}
        finally:
            conn.close()
        if not known:
            raise WorkTicketError("의존 그래프가 비어 빠뜨린 관계를 확인할 수 없다")
        missed = work_groups.missed(groups, lambda f: dependency.dependencies(paths, f, depth=1))
    except (sqlite3.Error, OSError) as e:
        raise WorkTicketError(f"의존 그래프를 읽지 못해 빠뜨린 관계를 확인할 수 없다 — {type(e).__name__}: {e}") from e
    if missed:
        raise WorkTicketError("이어진 파일이 다른 태스크에 있다. 먼저 끝낼 조각을 depends_on 에 적거나, 따로 해도 되면 "
                              "separate 에 상대 조각을 적는다 — " + " · ".join(missed))
    unknown = [f for g in groups for f in g.files if f not in known]
    return [f"의존 그래프에 없어 관계를 확인하지 못한 파일: {', '.join(unknown)}"] if unknown else []


def classes_of(specs) -> tuple[str, ...]:
    """이 등록이 만들거나 고치는 클래스 이름. 조각의 `classes` 와 종류가 클래스인 항목에서 모은다."""
    names = [str(c).split(".")[-1].split("::")[-1].strip() for s in specs for c in s.classes]
    for s in specs:
        for d in s.items:
            if d.get("kind") == "클래스" and d.get("type") != TB.REMOVE:
                if any(map(cpp_ticket.is_cpp, d.get("files") or [])):
                    names += [n.split("::")[-1] for n in sorted(cpp_ticket.targets(d.get("target")))]
                    continue
                hit = re.search(r"(?:class\s+)?([^\W\d]\w*)", str(d.get("target") or ""))
                names.append(hit.group(1) if hit else "")
    return tuple(dict.fromkeys(n for n in names if n))


def _check_phase(specs, want: bool | None, parent: int) -> str:
    """0단계를 할지 정해졌나, 할 수 있는 등록인가 → 종류."""
    if want is None:
        names = classes_of(specs)
        if len(names) >= 2:
            raise WorkTicketError(f"작업할 클래스가 둘 이상이다({', '.join(names)}). 클래스와 서로 부르는 선언을 먼저 "
                                  "만드는 0단계를 쓸지 사용자와 정해 prefill 에 true 나 false 를 적는다")
        return ""
    if not want:
        return ""
    if not parent:
        raise WorkTicketError("0단계에는 인터뷰한 일감 번호(parent_issue)가 필요하다")
    for s in specs:
        other = [f for f in work_groups.files_of(s) if not prefill.supported(f)]
        if other:
            raise WorkTicketError(f"{s.stem}: 0단계는 파이썬과 C++ 파일만 받는다 — {', '.join(other)}")
        if not (s.contracts or "").strip():
            raise WorkTicketError(f"{s.stem}: contracts 가 비었다 — 다른 클래스에 요청하는 값과 돌려주는 값, 실패했을 때, "
                                  "하지 않을 것을 적는다")
        bad = [str(d.get("id")) for d in s.items if d.get("type") == TB.REMOVE or d.get("kind") == "구간"]
        if bad:
            raise WorkTicketError(f"{s.stem}: 0단계는 클래스와 함수의 선언만 만든다 — 제거와 구간 항목은 받지 않는다: "
                                  + ", ".join(bad))
    return TB.PREFILL


def prepare(paths, specs, request: str, target_branch: str = "", *, want_prefill: bool | None = None,
            parent_issue: int = 0, rm=None) -> Plan | None:
    """항목이 있는 등록을 큐 · 원격 · Redmine 에 쓰기 전에 검사하고 묶는다. 항목이 없으면 None."""
    early = [s.stem for s in specs if s.opinion.strip()]
    if early:
        raise WorkTicketError(f"opinion 은 다음 사이클을 열 때만 쓴다 — {', '.join(early)}")
    having = [s for s in specs if s.items]
    if not having:
        if want_prefill or parent_issue:
            raise WorkTicketError("prefill 과 parent_issue 는 작업 항목(items)이 있는 등록에서만 쓴다")
        lone = [s.stem for s in specs if s.separate]
        if lone:
            raise WorkTicketError(f"separate 는 작업 항목이 있는 등록에서만 쓴다 — {', '.join(lone)}")
        return None
    cfg = _usable(paths, specs, target_branch)
    phase, version = _check_phase(specs, want_prefill, parent_issue), ""
    if parent_issue:
        issue, why = TK.usable_parent(parent_issue, project=cfg.redmine_project, rm=rm)
        if why:
            raise WorkTicketError(f"이 일감을 부모로 쓸 수 없다 — {why}")
        version = issue.get("fixed_version") or ""
    rev = twin_base.remote_heads(paths).get(cfg.branch, "")
    if not rev:
        raise WorkTicketError(f"원격에 `{cfg.branch}` 이 없어 시작 리비전을 정할 수 없다")
    groups, merged = _grouped(specs, rev, rules=prefill.zero_rules if phase else None, phase=phase)
    try:
        TB.render(_parent("check", request, cfg, rev, groups, merged))
    except TB.TicketError as e:
        raise WorkTicketError(f"부모 티켓으로 쓸 수 없다 — {e}") from e
    _check_targets(merged, _base_files(paths, cfg.branch, rev, [f for g in groups for f in g.files]))
    notices = _check_links(paths, groups)
    if cfg.last_indexed_commit != rev:
        notices.append(f"의존 그래프는 {(cfg.last_indexed_commit or '모르는 리비전')[:8]} 기준이고 시작 리비전은 {rev[:8]} 이다")
    notices += _too_many(groups, merged)
    return Plan(rev, groups, merged, notices, phase, parent_issue, version)


def _queue_state(work_id: str, no: int, *, get) -> tuple[dict, dict[str, dict]]:
    """큐의 작업 레코드와, 이미 이 사이클로 열려 있으면 등록된 조각들(이름 → 명세)."""
    got = get(f"/api/v1/works/{work_id}") or {}
    work, data = got.get("work") or {}, got.get("task_data") or {}
    if not work:
        raise WorkTicketError(f"큐에 {work_id} 가 없다")
    if not work.get("tickets"):
        raise WorkTicketError(f"{work_id} 는 티켓으로 시작한 작업이 아니다 — 작업 항목은 쓸 수 없다")
    now, status = int(work.get("round") or 1), work.get("merge_status")
    if (now, status) == (no, "in_progress"):
        rows = [t for t in got.get("tasks") or [] if int(t.get("round") or 1) == no]
        return work, {str((data.get(t["task_id"]) or {}).get("stem") or t["task_id"]): data.get(t["task_id"]) or {} for t in rows}
    if now + 1 != no:
        raise WorkTicketError(f"사이클 번호가 어긋난다 — 받은 값 {no}, 다음 사이클은 {now + 1} 이다")
    if status != "ready_for_review":
        raise WorkTicketError(f"사이클 {now} 이 아직 끝나지 않았다 (큐 상태 {status or '없음'})")
    return work, {}


def _base_files(paths, branch: str, end: str, names, *, start: str = "") -> dict[str, str]:
    """원격 브랜치 `branch` 의 끝 `end` 에 있는 파이썬과 C++ 본문 — 이번 조각의 파일과, `start` 부터 바뀐 파일."""
    try:
        attempt._git(paths.repo, "fetch", "origin", f"refs/heads/{branch}")
        changed = attempt._git(paths.repo, "diff", "--name-only", "--no-renames", "-z", start, end).split("\0") if start else []
        there = set(attempt._git(paths.repo, "ls-tree", "-r", "--name-only", "-z", end).split("\0"))
        want = [f for f in dict.fromkeys([*changed, *names]) if f in there and prefill.supported(f)]
        return {f: cpp_ticket.show(paths.repo, end, f) if cpp_ticket.is_cpp(f)
                else attempt._git(paths.repo, "show", f"{end}:{f}") for f in want}
    except attempt.GitError as e:
        raise WorkTicketError(f"`{branch}` 의 파일을 읽지 못했다 — {str(e)[:200]}") from e


def _check_targets(merged, files: dict[str, str]) -> None:
    """고치거나 지울 대상이 시작 지점에 있고, 새로 만들 이름이 거기 없는지 본다 (`#1412`)."""
    bad = [f"{s.stem} {why}" for s in merged
           for why in ticket_check.unusable([{**d, "files": [_rel(f) for f in d["files"]]} for d in s.items],
                                            lambda f: files.get(f, ""))]
    if bad:
        raise WorkTicketError("작업 항목이 시작 지점의 코드와 맞지 않는다 — " + " · ".join(bad))


def prepare_next(paths, specs, work_id: str, no: int, *, target_branch: str = "", get, rm=None) -> tuple[dict, Plan]:
    """다음 사이클 요청을 쓰기 전에 검사하고 묶는다 (`#1405`) → (큐의 작업 레코드, 계획).

    앞 사이클이 끝났고(「완료」·「취소」·「되돌림」) 분산작업 브랜치가 마지막으로 머지하거나 되돌리거나 요청자 커밋을 올린
    자리 그대로일 때만 연다.
    그 끝에서 시작한다.
    """
    if rm is None:
        from master import redmine as rm
    _usable(paths, specs, target_branch)
    work, have = _queue_state(work_id, no, get=get)
    issue = int(work.get("redmine_issue_id") or 0)
    if not issue:
        raise WorkTicketError("큐에 부모 일감 번호가 없다")
    parent, section = _load_parent(rm, issue, work_id)
    opened = int(work.get("round") or 1) == no
    if opened and section.cycles[-1].no == no:
        raise WorkTicketError(f"사이클 {no} 은 이미 열려 있다 — 부모 일감 #{issue}")
    last = section.cycles[-1]
    if last.no != no - 1 or last.state not in CB.FINISHED:
        raise WorkTicketError(f"사이클 {last.no} 이 「{last.state}」다 — 끝난 뒤에 다음 사이클을 연다")
    end = CB.end_of(section, parent.start_rev)
    tip = twin_base.remote_heads(paths).get(section.main_branch, "")
    if tip != end:
        raise WorkTicketError(f"분산작업 브랜치가 사이클 {last.no} 을 끝낸 뒤에 바뀌었다 — 끝 {end[:8]} · 지금 {tip[:8] or '없음'}. "
                              "요청자가 만든 커밋이면 요청자 PC 의 `ticket_apply.py push` 로 올려 Root 티켓에 적는다")
    other = [f for s in specs for f in work_groups.files_of(s) if not prefill.supported(f)]
    if other:
        raise WorkTicketError(f"다음 사이클은 파이썬과 C++ 파일만 받는다 — {', '.join(other)}")
    groups, merged = _grouped([_with_opinion(s) for s in specs], tip, rules=prefill.work_rules)
    changed = [s.stem for s in merged if s.stem in have and have[s.stem].get("items") != s.items]
    extra = [n for n in have if n not in {s.stem for s in merged}]
    if changed or extra:
        raise WorkTicketError("이미 등록된 조각과 내용이 다르다 — " + ", ".join(changed + extra))
    files = _base_files(paths, section.main_branch, tip, [f for g in groups for f in g.files], start=parent.start_rev)
    _check_targets(merged, files)
    try:
        left = prefill.missed(files, [{**d, "files": [_rel(f) for f in d["files"]]} for s in merged for d in s.items])
    except ValueError as e:
        raise WorkTicketError(str(e)) from e
    notices = _check_links(paths, groups) + _too_many(groups, merged)
    return work, Plan(tip, groups, merged, notices, parent=issue, cycle=no, left=tuple(left), opened=opened, have=tuple(have))


def _with_opinion(spec):
    """어느 의견 때문에 하는 일인지를 티켓의 「배경」 맨 앞에 적는다 (`#1422`)."""
    said = " ".join(spec.opinion.split())
    return replace(spec, instruction=f"{OPINION_HEAD}: {said}\n\n{spec.instruction}".rstrip()) if said else spec


def _usable(paths, specs, target_branch: str) -> ProjectConfig:
    """작업 항목을 받을 수 있는 요청인가 → 프로젝트 설정."""
    if not all(s.items for s in specs):
        raise WorkTicketError("작업 항목이 있는 조각과 없는 조각이 섞였다 — 항목이 없는 조각: "
                              + ", ".join(s.stem for s in specs if not s.items))
    if target_branch.strip():
        raise WorkTicketError("작업 항목이 있는 등록은 분산작업 브랜치를 직접 만든다 — target_branch 를 비운다")
    cfg = ProjectConfig.load(paths.config)
    if not _requested_by(cfg):
        raise WorkTicketError(f"`{paths.name}` 의 요청자가 정해지지 않았다 — config.yaml 에 `requester: master` 나 "
                              "`role: requester` 작업장이 있어야 한다")
    if not cfg.redmine_project:
        raise WorkTicketError(f"`{paths.name}` 의 `redmine.project` 가 비었다 — 다른 프로젝트로 대신하지 않는다")
    return cfg


def _grouped(specs, rev: str, *, rules=None, phase: str = "") -> tuple[list, list]:
    """조각을 티켓으로 묶고, 티켓으로 쓸 수 있는 글인지 본다 → (묶음, 묶음마다 명세 하나).

    `rules` 는 파일들을 받아 「지킬 것」 맨 앞에 실을 글을 주는 함수다.
    """
    for s in specs:
        files = work_groups.files_of(s)
        for it in items_of(s.stem, s.items):
            outside = [f for f in it.files if f not in files]
            if outside:
                raise WorkTicketError(f"{s.stem}: {it.id} 의 파일이 이 조각의 파일이 아니다 — {', '.join(outside)}")
    try:
        groups = work_groups.group(specs)
    except work_groups.GroupError as e:
        raise WorkTicketError(str(e)) from e
    merged = [work_groups.merge(g) for g in groups]
    if rules:
        merged = [replace(s, contracts=f"{rules(work_groups.files_of(s))}\n\n{s.contracts}".rstrip()) for s in merged]
        for s in merged:
            s.phase = phase
    for s in [*specs, *merged]:                           # 조각마다 먼저 본다 — 합친 글에서는 어느 조각인지 모른다
        try:                                              # 파견 때 깨질 글을 등록 때 거절한다
            TB.render(_child("check", 1, "base", rev, "work", vars(s)))
        except TB.TicketError as e:
            raise WorkTicketError(f"{s.stem}: 티켓으로 쓸 수 없다 — {e}") from e
    return groups, merged


def _too_many(groups, merged) -> list[str]:
    return [f"{s.stem}: 파일이 {len(g.files)}개다. 비용을 재 본 묶음은 {work_groups.MEASURED_FILES}개까지다"
            for g, s in zip(groups, merged) if len(g.files) > work_groups.MEASURED_FILES]


def draft(title: str, request: str, plan: Plan) -> Draft:
    """확정받을 하위 티켓 초안. 작업 위치는 발행할 때 정해지므로 뺀다."""
    tickets = []
    for g, s in zip(plan.groups, plan.specs):
        body = TB.render(_child("draft", plan.cycle, "base", plan.start_rev, "work", vars(s)))
        body = body[body.index(TB.CHILD_HEADS[1]):body.rindex("<!-- ax:ticket")].rstrip()
        tickets.append({"names": list(g.names), "files": list(g.files), "body": body})
    left = tuple(f"{d.file} {d.name}" + (f" — {d.about}" if d.about else "") for d in plan.left)
    more = [plan.cycle, plan.start_rev, left] if plan.cycle > 1 else []
    seen = json.dumps([title, request, plan.parent, tickets, *more], ensure_ascii=False, sort_keys=True)
    return Draft(hashlib.sha256(seen.encode()).hexdigest()[:12], plan.parent, tuple(tickets), tuple(plan.notices),
                 plan.cycle, left)


def open_branch(paths, branch: str, rev: str) -> None:
    """원격에 분산작업 브랜치를 시작 리비전으로 만든다. 다른 리비전에 이미 있으면 거절한다.

    [중요] 이 push 가 파견 신호다(`events/post_receive_hook`) — 태스크를 다 등록한 뒤에 부른다.
    """
    repo, remote = paths.repo, attempt.WRITE_REMOTE

    def ready() -> str:
        said = attempt.guard_or_reason(paths)
        if not said and not attempt.has_commit(repo, rev):
            attempt._git(repo, "fetch", remote, f"refs/heads/{ProjectConfig.load(paths.config).branch}")
        return said

    try:
        made = git_branches.create_branch(lambda *args: attempt._git(repo, *args), remote, branch, rev,
                                          tip=lambda: attempt.remote_tip(repo, remote, branch), before_push=ready)
    except attempt.GitError as e:
        raise WorkTicketError(f"분산작업 브랜치 {branch} 을 만들지 못했다(원격에 남았을 수 있다) — {str(e)[:200]}") from e
    if made.refused or made.tip != rev:
        raise WorkTicketError(f"분산작업 브랜치 {branch} 을 만들지 못했다 — "
                              + (made.refused or f"이미 다른 리비전 {made.tip[:8]} 에 있다"))


def open_work(paths, work_id: str, *, title: str, request: str, plan: Plan, main_branch: str,
              version: str = "", rm=None) -> int:
    """부모 일감을 만들고 섹션에 사이클 1 「준비」를 적는다 → 일감 번호."""
    cfg = ProjectConfig.load(paths.config)
    parent, project = _parent(work_id, request, cfg, plan.start_rev, plan.groups, plan.specs), cfg.redmine_project
    if plan.parent:
        got = TK.adopt(parent, plan.parent, project=project, rm=rm)
    else:
        got = TK.publish(parent, title=f"[분산 작업] {title}", project=project, version=version, rm=rm)
    if not got["ok"]:
        raise WorkTicketError(f"부모 일감을 만들지 못했다 ({got['step']}) — {got['why']}"
                              + (f" · 이미 생긴 일감 #{got['id']}" if got["id"] else ""))
    first = CB.Section(main_branch, (CB.Cycle(1, phase=plan.phase),))
    saved = CB.save(got["id"], lambda old: old or first, rm=rm)
    if not saved["ok"]:
        raise WorkTicketError(f"부모 일감 #{got['id']} 에 사이클 섹션을 쓰지 못했다 — {saved['why']}")
    return got["id"]


def add_cycle(plan: Plan, *, rm=None) -> None:
    """부모 일감에 다음 사이클 「준비」를 더한다.

    [중요] 조각을 다 등록한 뒤에 부른다. 파견은 섹션과 큐의 사이클이 같을 때만 시작하므로(`open_cycle`), 이것이 없으면
    등록하는 도중에 깨어난 파견이 앞쪽 조각만 가지고 시작한다.
    """
    saved = CB.save(plan.parent, lambda old: old if old.cycles[-1].no == plan.cycle else CB.add(old), rm=rm)
    if not saved["ok"]:
        raise WorkTicketError(f"부모 일감 #{plan.parent} 에 사이클 {plan.cycle} 을 더하지 못했다 — {saved['why']}")


def release(issue: int, work_id: str, *, rm=None) -> str:
    """등록이 실패한 뒤 이미 있던 일감을 다시 쓸 수 있게 사이클을 「취소」로 적는다 → 알릴 말."""
    if rm is None:
        from master import redmine as rm
    try:
        body = rm.get_issue(issue).get("description") or ""
        section = CB.read(body)
        if TB.marker(body) != TB.Marker("parent", work_id) or section is None:
            return ""
        saved = CB.save(issue, lambda old: CB.revise(old, state=CB.CANCELLED), rm=rm)
        why = "" if saved["ok"] else saved["why"]
    except Exception as e:                                # noqa: BLE001 — 등록 실패의 원래 사유를 가리지 않는다
        why = f"{type(e).__name__}: {e}"
    if not why:
        return f"부모 일감 #{issue} 의 사이클은 「{CB.CANCELLED}」로 적었다"
    print(f"[work_tickets] #{issue} 사이클을 취소로 적지 못했다 — {why}", file=sys.stderr, flush=True)
    return f"부모 일감 #{issue} 의 사이클을 「{CB.CANCELLED}」로 적지 못했다 — {why}"


# ── 파견 직전 ───────────────────────────────────────────────────────────

def _load_parent(rm, issue: int, work_id: str) -> tuple[TB.Parent, CB.Section]:
    try:
        return CB.load(rm, issue, work_id)
    except CB.ParentError as e:
        raise WorkTicketError(str(e)) from e


def _check_descends(paths, branch: str, start: str, base: str) -> None:
    try:
        attempt._git(paths.repo, "fetch", "origin", f"refs/heads/{branch}")
        attempt._git(paths.repo, "merge-base", "--is-ancestor", start, base)
    except attempt.GitError as e:
        raise WorkTicketError(f"분산작업 브랜치 {base[:8]} 가 시작 리비전 {start[:8]} 위에 있는지 확인되지 않았다 — "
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


def _show_started(rm, issue: int) -> None:
    """부모 일감이 「신규」면 「진행」으로 바꾼다 (`#1500`). 보여 주는 상태일 뿐이라 못 바꿔도 파견을 막지 않는다.

    「신규」가 아니면 두어, 사람이 옮겨 둔 상태를 덮지 않는다. 못 바꾼 것은 다음 파견이 다시 한다.
    """
    try:
        got = rm.get_issue(issue)
        why = str(got.get("error") or "")
        if not why:
            if got.get("status") != WAITING:
                return
            said = str(rm.update_issue(issue, status_name=STARTED))
            why = said if said.startswith("[주의]") else ""
    except Exception as e:                                # noqa: BLE001 — 표시를 못 바꿔도 일은 시작한다
        why = f"{type(e).__name__}: {e}"
    print(f"[work_tickets] 부모 일감 #{issue} " + (f"상태를 「{STARTED}」으로 바꾸지 못했다 — {why} · 파견은 계속한다" if why
                                               else f"「{WAITING}」 → 「{STARTED}」"), file=sys.stderr, flush=True)


def _start(rm, call, issue: int, cycle: CB.Cycle, tasks: dict) -> None:
    """태스크마다 티켓 번호를 큐에 적고 사이클과 부모 일감을 진행 중으로 바꾼다. 이미 한 것은 건너뛴다."""
    for w in cycle.works:
        task = tasks.get(w.branch)
        if task and int(task.get("ticket_id") or 0) != w.issue:
            got = call("POST", f"/api/v1/tasks/{task['task_id']}/ticket", {"ticket_id": w.issue})
            if not (got or {}).get("ok"):
                raise WorkTicketError(f"태스크 {task['task_id']} 에 티켓 #{w.issue} 을 잇지 못했다 — {got}")
    if cycle.state != CB.RUNNING:
        saved = CB.save(issue, lambda old: CB.revise(old, state=CB.RUNNING), rm=rm)
        if not saved["ok"]:
            raise WorkTicketError(f"부모 일감 #{issue} 의 사이클을 「{CB.RUNNING}」으로 바꾸지 못했다 — {saved['why']}")
    _show_started(rm, issue)


def open_cycle(paths, work_id: str, *, call, rm) -> str | None:
    """하위 티켓을 만들고 사이클에 적는다 → 한 줄 결과. 티켓 작업이 아니면 None, 못 하면 `WorkTicketError`."""
    got = call("GET", f"/api/v1/works/{work_id}") or {}
    work, data = got.get("work") or {}, got.get("task_data") or {}
    if work and not work.get("tickets"):
        return None
    if rm is None:
        raise WorkTicketError("시험용 큐에는 시험용 Redmine 을 함께 준다")
    no, issue = int(work.get("round") or 1), int(work.get("redmine_issue_id") or 0)
    if not issue:
        raise WorkTicketError("큐에 부모 일감 번호가 없다")
    parent, section = _load_parent(rm, issue, work_id)
    cycle, base = section.cycles[-1], twin_base.resolve(paths, work_id)
    if not base.commit:
        raise WorkTicketError(f"분산작업 브랜치를 확인하지 못했다 — {base.error or base.branch}")
    if (section.main_branch, cycle.no) != (base.branch, no):
        raise WorkTicketError(f"#{issue} 의 섹션이 큐와 다르다 — 섹션 {section.main_branch} 사이클 {cycle.no} · "
                              f"큐 {base.branch} 라운드 {no}")
    tasks = {durable_branch(work_id, t["task_id"], no): t for t in got.get("tasks") or []
             if int(t.get("round") or 1) == no and t.get("status") != "cancelled"}
    if cycle.state not in (CB.READY, CB.RUNNING):
        raise WorkTicketError(f"사이클 {no} 이 「{cycle.state}」다 — 파견할 수 있는 상태가 아니다")
    if cycle.works:
        if cycle.start_rev != base.commit:
            raise WorkTicketError(f"분산작업 브랜치가 티켓을 만든 뒤에 바뀌었다 — 티켓 {cycle.start_rev[:8]} · "
                                  f"지금 {base.commit[:8]}")
        known = {w.branch for w in cycle.works}
        missing = [b for b, t in tasks.items() if b not in known and t.get("status") not in _CLOSED]
        if missing:
            raise WorkTicketError(f"하위 티켓이 없는 조각이 있다 — {', '.join(missing)}")
        _start(rm, call, issue, cycle, tasks)
        return f"부모 #{issue} · 사이클 {no} 이어 감 · 하위 {len(cycle.works)}건"
    _check_descends(paths, base.branch, parent.start_rev, base.commit)
    project = ProjectConfig.load(paths.config).redmine_project
    works = []
    for branch, t in tasks.items():
        d = data.get(t["task_id"]) or {}
        child = _child(f"{work_id}:r{no}:{t['task_id']}", no, base.branch, base.commit, branch, d)
        head = f"[분산 작업 {cycle.phase}]" if cycle.phase else "[분산 작업]"
        iid = _publish_child(rm, child, title=f"{head} {work.get('title') or work_id} · {d.get('stem') or ''}",
                             project=project, version=str(work.get("fixed_version") or ""), parent=issue)
        works.append(CB.Work(iid, branch))
    saved = CB.save(issue, lambda old: CB.revise(old, start_rev=base.commit, works=tuple(works)), rm=rm)
    if not saved["ok"]:
        raise WorkTicketError(f"부모 일감 #{issue} 의 사이클을 고치지 못했다 — {saved['why']}")
    _start(rm, call, issue, saved["section"].cycles[-1], tasks)
    return f"부모 #{issue} · 사이클 {no} 진행 중 · 하위 {len(works)}건"


def before_dispatch(paths, work_id: str, *, api=None, rm=None) -> tuple[bool, str]:
    """파견해도 되나 → (그런가, 사유). 무엇이 실패해도 예외 대신 사유를 준다."""
    from . import runner
    if rm is None and api is None:
        from master import redmine as rm
    try:
        said = open_cycle(paths, work_id, call=api or runner._api, rm=rm)
        return True, "티켓 작업이 아니다" if said is None else f"티켓 — {said}"
    except Exception as e:                                # noqa: BLE001 — 사유를 큐에 남기고 다음 회차에 다시 한다
        said = str(e) if isinstance(e, (WorkTicketError, TB.TicketError)) else f"{type(e).__name__}: {e}"
        return False, f"티켓 — {said}"
