"""티켓 작업의 사이클을 마무리한다 — 커밋된 결과를 보이고, 사용자가 고르고 승인한 대로 버리거나 머지한다.

태스크 브랜치에는 검사 없이 커밋돼 있다. 조각이 모두 끝나면 여기서 한 번에 대조한다 (`#1412`).

    show    티켓마다 항목이 됐는지, 티켓에 없는 것이 바뀌었는지 보이고, 임시 폴더에서 합쳐 검사한다. 아무것도 바꾸지 않는다
    drop    고른 티켓을 머지에서 빼고 하위 티켓에 커밋 번호와 이유를 적어 닫는다
            → 모두 버리면 사이클이 「취소」되고 분산작업 브랜치는 그대로다
    merge   사용자가 본 것과 같은 커밋일 때만 남은 태스크 브랜치를 분산작업 브랜치에 머지한다
            → Root 티켓의 사이클을 「완료」로, 하위 티켓을 「완료」로 바꾼다

태스크 브랜치는 머지해도 버려도 지우지 않는다. 메인 브랜치에 적용한 뒤 `branch_clean` 이 한 번에 지운다. 머지한 사이클은
`cycle_revert` 가 되돌린다 (`#1422`). drop 과 merge 는 도중에 끊기면 같은 명령을 다시 불러 이어서 한다. 실행:

    python -m master.work.prefill_close show <work_id> --repo <정본 체크아웃>
    python -m master.work.prefill_close drop <work_id> --repo <정본 체크아웃> --seen <확인 값> \\
        --ticket <번호> [--ticket <번호>] --reason "<버리는 이유>" --said <입력 번호>
    python -m master.work.prefill_close merge <work_id> --repo <정본 체크아웃> --seen <확인 값> --said <입력 번호>

입력 번호는 결과를 본 사용자가 같은 창에서 답한 채팅의 번호다. 원문은 마스터의 입력 기록에서 읽는다 (`#1479`).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from .. import cycle_block as CB
from .. import ticket_block as TB
from .. import tickets as TK
from . import coordinator, cpp_ticket, prefill, pyskel, review, ticket_check
from .branch_names import durable_branch
from .work_groups import rel

REMOTE = "origin"
TREE_PREFIX = "ax-cycle"
SESSIONS = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")     # 명령이 도는 창
DROPPED = "폐기"                      # 버린 하위 티켓의 「결과」 칸은 이 말로 시작한다
MERGED = "머지"                       # 머지한 하위 티켓의 「결과」 칸은 이 말로 시작한다 (`#1501`)


class CloseError(RuntimeError):
    """사이클을 마무리할 수 없다. 사유는 사람이 읽는 문장이다."""


@dataclass(frozen=True)
class Piece:
    """아직 버리지 않은 하위 티켓 하나."""

    issue: int
    branch: str
    task: dict
    head: str = ""                              # 커밋. 실패한 조각은 빈 값
    found: ticket_check.Found | None = None
    stuck: str = ""                             # 커밋 없이 끝난 사유

    @property
    def blocked(self) -> bool:
        """이대로는 머지할 수 없나."""
        return bool(self.stuck) or bool(self.found and self.found.problems)

    def text(self) -> str:
        head = f"### #{self.issue} `{self.branch}`" + (f" · 커밋 `{self.head[:12]}`" if self.head else "")
        return f"{head}\n\n" + (self.stuck or ticket_check.render(self.found))


@dataclass(frozen=True)
class Ready:
    """마무리할 수 있는 사이클 하나."""

    work: dict
    pieces: tuple[Piece, ...]
    parent: int
    cycle: CB.Cycle
    branch: str                 # 분산작업 브랜치
    tip: str                    # 그 브랜치의 지금 끝
    merged: bool                # 남은 조각이 모두 들어가 있나
    seen: str                   # 확인 값 — 시작 리비전과 남은 조각의 커밋에서 나온다
    declared: tuple[prefill.Declared, ...]
    filled: tuple[prefill.Declared, ...] = ()

    @property
    def name(self) -> str:
        return "0단계" if self.cycle.phase == TB.PREFILL else f"사이클 {self.cycle.no}"

    @property
    def key(self) -> str:
        """보인 기록을 찾는 열쇠."""
        return f"close:{self.work['work_id']}:{self.seen}"

    @property
    def project(self) -> str:
        return str(self.work.get("project") or "")

    @property
    def dropped(self) -> tuple[CB.Work, ...]:
        return tuple(w for w in self.cycle.works if w.result.startswith(DROPPED))

    @property
    def blocked(self) -> tuple[Piece, ...]:
        return tuple(p for p in self.pieces if p.blocked)

    @property
    def result(self) -> str:
        out = [f"하위 {len(self.cycle.works)}개"] + ([f"{DROPPED} {len(self.dropped)}개"] if self.dropped else [])
        if self.cycle.phase == TB.PREFILL:
            out.append(f"선언 {len(self.declared)}개")
        elif self.filled:
            out.append(f"채운 함수 {len(self.filled)}개")
        return " · ".join(out)

    def _made(self) -> list[str]:
        """만들거나 채운 것의 목록."""
        if self.cycle.phase == TB.PREFILL:
            new = sum(d.new for d in self.declared)
            return [f"새로 만든 선언 {new}개 · 바뀐 선언 {len(self.declared) - new}개", "",
                    prefill.render(list(self.declared))] if self.declared else []
        out = [f"채운 함수 {len(self.filled)}개"] if self.filled else []
        for path in dict.fromkeys(d.file for d in self.filled):
            out += ["", f"`{path}`", *(f"- `{d.name}`" + (f" — {d.about}" if d.about else "")
                                       for d in self.filled if d.file == path)]
        more = [d for d in self.declared if d.new]
        return out + ([""] * bool(out) + ["새로 더한 것", "", prefill.render(more)] if more else [])

    def text(self) -> str:
        """사용자에게 보일 글."""
        out = [f"## {self.name} 결과 — 부모 #{self.parent} · 하위 {len(self.cycle.works)}개", "",
               f"확인 값 `{self.seen}`" + (" · 이미 머지됨" if self.merged else "")]
        for p in self.pieces:
            out += ["", p.text()]
        if self.dropped:
            out += ["", "### 버린 티켓", "", *(f"- #{w.issue} `{w.branch}` — {w.result}" for w in self.dropped)]
        made = self._made()
        return "\n".join(out + (["", "### 만든 것", "", *made] if made else []))


def _ledger(api, path: str, body: dict) -> dict:
    """마스터의 입력 기록을 부른다 (`master/user_said.py`)."""
    try:
        got = api("POST", f"/api/v1/interview/{path}", body) or {}
    except (RuntimeError, OSError) as e:
        raise CloseError(f"마스터의 입력 기록에 닿지 못했다 — {str(e)[:200]}") from e
    if not got.get("ok"):
        raise CloseError(str(got.get("why") or got.get("reason") or got)[:300])
    return got


def tell(api, project: str, issue: int, key: str, *, after: str = "") -> None:
    """지금 창에 보였다고 적는다. 적지 못하면 `CloseError` 다."""
    session = next((os.environ[n] for n in SESSIONS if os.environ.get(n)), "")
    try:
        _ledger(api, "shown", {"project": project, "issue_id": issue, "key": key, "session": session, "after": after})
    except CloseError as e:
        raise CloseError(f"보였다고 적지 못해 승인을 받을 수 없다 — {e}") from e


def heard(api, project: str, issue: int, said: str, key: str, what: str, *, earlier: bool = False) -> str:
    """보인 것에 사용자가 한 말의 원문. 쓸 수 없는 말이면 `CloseError` 다."""
    try:
        return _ledger(api, "said", {"project": project, "issue_id": issue, "prompt_id": said, "key": key, "what": what,
                                     "earlier": earlier})["text"].strip()
    except CloseError as e:
        raise CloseError(f"사용자의 말을 확인하지 못했다 — {e}") from e


def _log(stage: str, msg: str) -> None:
    print(f"[prefill] {stage} — {msg}", file=sys.stderr, flush=True)


def _git(repo, *args: str) -> str:
    try:
        return coordinator._git(repo, *args)
    except coordinator.GitError as e:
        raise CloseError(f"git {args[0]} 실패 — {str(e)[:200]}") from e


def _has(repo, *args: str) -> bool:
    try:
        coordinator._git(repo, *args)
        return True
    except coordinator.GitError:
        return False


def _show(repo, rev: str, path: str) -> str | None:
    """그 리비전의 본문. 없는 파일이면 None."""
    if cpp_ticket.is_cpp(path):
        try:
            return cpp_ticket.show(repo, rev, path)
        except coordinator.GitError as e:
            raise CloseError(str(e)) from e
    return _git(repo, "show", f"{rev}:{path}") if _has(repo, "cat-file", "-e", f"{rev}:{path}") else None


def _files(repo, start: str, head: str, more=()) -> dict[str, str | None]:
    """조각이 바꾼 파일과 `more` 의 본문. 지운 파일은 None."""
    names = [f for f in _git(repo, "diff", "--name-only", "--no-renames", "-z", start, head).split("\0") if f]
    return {f: _show(repo, head, f) for f in dict.fromkeys([*names, *more])}


def _stuck(task: dict) -> str:
    """커밋 없이 끝난 조각의 사유. 커밋했으면 빈 값."""
    if task.get("status") == "failed":
        why = " · ".join(str(task[k]) for k in ("fail_reason", "fail_detail") if task.get(k))
        return f"실패로 끝나 머지할 커밋이 없다 — {why or '사유 없음'}"
    return "큐에서 취소돼 머지할 수 없다" if task.get("status") == "cancelled" else ""


def _pieces(cycle: CB.Cycle, tasks: dict[str, dict]) -> list[tuple[CB.Work, dict]]:
    """버리지 않은 하위 티켓과 그 조각. 덜 끝났거나 큐와 다르면 `CloseError`."""
    known = {w.branch for w in cycle.works}
    if known - set(tasks) or any(b not in known and t.get("status") != "cancelled" for b, t in tasks.items()):
        raise CloseError("아직 끝나지 않은 조각이 있다 — 큐의 조각과 하위 티켓이 다르다")
    now = [(w, tasks[w.branch]) for w in cycle.works if not w.result.startswith(DROPPED)]
    left = [f"{t.get('stem') or t['task_id']}({t.get('status')})" for _, t in now
            if t.get("status") not in ("verified", "failed", "cancelled")]
    if left:
        raise CloseError("아직 끝나지 않은 조각이 있다 — " + ", ".join(left))
    return now


def load(repo, work_id: str, *, api, rm) -> Ready:
    """큐 · 부모 일감 · 원격을 읽어 티켓마다 대조한다. 마무리할 수 없으면 `CloseError`."""
    work, tasks = review.fetch_work(work_id, api=api)
    issue, no = int(work.get("redmine_issue_id") or 0), int(work.get("round") or 1)
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    try:
        section = CB.load(rm, issue, work_id)[1]
    except (CB.ParentError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    cycle = section.cycles[-1]
    zero = cycle.phase == TB.PREFILL
    if cycle.state not in (CB.RUNNING, CB.DONE):
        raise CloseError(f"{'0단계가' if zero else f'사이클 {cycle.no} 이'} 「{cycle.state}」다 — 마무리할 수 있는 상태가 아니다")
    if cycle.no != no:
        raise CloseError(f"부모 일감 #{issue} 은 사이클 {cycle.no}, 큐는 {no} 다")
    now = _pieces(cycle, {durable_branch(work_id, t["task_id"], no): t for t in tasks if int(t.get("round") or 1) == no})
    commits = {w.branch: str((api("GET", f"/api/v1/tasks/{t['task_id']}/submission") or {}).get("head_commit") or "")
               for w, t in now}
    heads = {w.branch: commits[w.branch] for w, t in now if t.get("status") == "verified"}
    if not all(heads.values()):
        raise CloseError("커밋을 확인하지 못한 조각이 있다 — " + ", ".join(b for b, h in heads.items() if not h))
    _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{section.main_branch}")
    tip = _git(repo, "rev-parse", "FETCH_HEAD").strip()
    for branch, head in heads.items():
        if not _has(repo, "cat-file", "-e", f"{head}^{{commit}}"):
            _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{branch}")
    merged = len(heads) == len(now) > 0 and all(_has(repo, "merge-base", "--is-ancestor", h, tip) for h in heads.values())
    if not merged:
        if tip != cycle.start_rev:
            raise CloseError(f"분산작업 브랜치가 티켓을 만든 뒤에 바뀌었다 — 티켓 {cycle.start_rev[:8]} · 지금 {tip[:8]}")
        for branch, head in heads.items():
            _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{branch}")
            if _git(repo, "rev-parse", "FETCH_HEAD").strip() != head:
                raise CloseError(f"{branch} 가 검사한 커밋 {head[:8]} 뒤에 바뀌었다")

    def before(path: str) -> str:
        return _show(repo, cycle.start_rev, path) or ""

    data = (api("GET", f"/api/v1/works/{work_id}") or {}).get("task_data") or {}
    pieces, declared, filled = [], [], []
    for w, task in now:
        head = heads.get(w.branch, "")
        if not head:
            pieces.append(Piece(w.issue, w.branch, task, stuck=_stuck(task)))
            continue
        items = [{**it, "files": [rel(f) for f in it.get("files") or []]}
                 for it in (data.get(task["task_id"]) or {}).get("items") or []]
        if not items:
            raise CloseError(f"{w.branch} 의 작업 항목을 큐에서 읽지 못했다")
        files = _files(repo, cycle.start_rev, head, [f for it in items for f in it["files"]])
        pieces.append(Piece(w.issue, w.branch, task, head, ticket_check.compare(files, items, before, zero=zero)))
        code = {f: t for f, t in files.items() if t is not None and (cpp_ticket.is_cpp(f) or f.endswith(".py")
                and None not in (pyskel.parse(t)[0], pyskel.parse(before(f))[0]))}
        declared += prefill.declared(code, before)
        filled += [] if zero else prefill.filled(code, before)
    marks = sorted(head or f"{branch} 커밋 없음" for branch, head in commits.items())   # 버리다 끊겨도 값이 같다
    seen = hashlib.sha256("\n".join([cycle.start_rev, *marks]).encode()).hexdigest()[:12]
    _log("대조", f"{work_id} {cycle.no}번 사이클 · 조각 {len(pieces)}개 · 머지할 수 없는 것 {sum(p.blocked for p in pieces)}개")
    return Ready(work, tuple(pieces), issue, cycle, section.main_branch, tip, merged, seen, tuple(declared), tuple(filled))


def _refusal(r: Ready) -> str:
    """머지할 수 없는 사유. 없으면 빈 값."""
    if r.blocked:
        return ("이대로는 머지할 수 없는 티켓이 있다 — " + ", ".join(f"#{p.issue}" for p in r.blocked)
                + " · 그 티켓을 버리면(drop) 나머지를 머지할 수 있다")
    return "" if r.pieces else "머지할 티켓이 없다"


def tree_path(repo, work_id: str) -> Path:
    """합쳐 볼 임시 폴더. 1분 타이머(`ax-followup`)의 폴더와 달라야 서로 지우지 않는다 (`#1447`)."""
    return Path(repo).parent / f"{TREE_PREFIX}-{work_id}"


def _clean_timer(repo, r: Ready) -> None:
    """끝난 사이클에 타이머가 남긴 폴더를 지운다. 타이머가 검사 중이면 지우지 않고 알린다."""
    try:
        from . import followup
    except ImportError:                                   # 요청자 기계에는 타이머가 없다
        return
    work_id = str(r.work["work_id"])
    tree = review.advance_tree_path(Path(repo), work_id)
    if not tree.exists():
        return
    key = followup.round_key_path(followup.state_dir(), repo, work_id, int(r.work.get("round") or 1))
    lock = followup.RoundLock(key.with_suffix(".lock"), logf=_log)
    if not lock.acquire():
        _log("임시 폴더", f"{tree} 는 남겼다 — 타이머가 아직 검사 중이다. 끝나면 지워도 된다")
        return
    try:
        _clean(repo, str(tree))
    finally:
        lock.release()


def _clean(repo, tree: str) -> None:
    """합쳐 본 임시 폴더를 지운다."""
    if tree and Path(tree).exists():
        rc, said = review._git_rc(Path(repo), "worktree", "remove", "--force", tree)
        _log("임시 폴더", f"{tree} " + ("지웠다" if rc == 0 else f"지우지 못했다 — {said[:160]}"))


def _callers(r: Ready, tree: str) -> list[str]:
    """지운 이름을 합친 뒤에도 부르는 자리."""
    gone = [g for p in r.pieces if p.found for g in p.found.gone]
    if not gone:
        return []
    last, files = {name.rpartition(".")[2] for _, name in gone}, {}
    for f in filter(None, _git(tree, "ls-files", "-z", "*.py").split("\0")):
        path = Path(tree) / f
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        if any(n in text for n in last):
            files[f] = text
    return ticket_check.callers(files, gone)


def trial(repo, r: Ready, *, build_fn=None, api=None) -> tuple[bool, str]:
    """옆의 임시 폴더에서 남은 조각을 합쳐 검사한다 → (통과했나, 보일 문장). 원격에는 올리지 않는다.

    폴더는 합친 검사가 실패했을 때만 남긴다.
    """
    why = _refusal(r)
    if why:
        return False, why
    got = review.advance_work(Path(repo), work_id=str(r.work["work_id"]), work=r.work, tasks=[p.task for p in r.pieces],
                              build_fn=build_fn or _build_fn(repo, r), confirm=False,
                              api=api or review._default_api, logf=_log, tree=tree_path(repo, r.work["work_id"]))
    failed = not got.error and got.build_passed is not True
    try:
        if got.error:
            return False, f"합치지 못했다 — {got.error}"
        calls = _callers(r, got.tree)
        said = "\n".join(["지운 이름을 아직 부르는 자리:", *(f"- {c}" for c in calls), "", ""]) if calls else ""
        if failed:
            return False, f"{said}합친 검사가 통과하지 못했다 — {got.build_note} · 폴더 {got.tree}"
        return True, f"{said}합친 검사 통과 — {got.build_note}"
    finally:
        if not failed:
            _clean(repo, got.tree)


def _close_child(rm, issue: int, note: str) -> str:
    """하위 티켓을 「완료」로 바꾼다 → 못 바꾼 사유. 이미 닫혔으면 아무것도 쓰지 않는다."""
    got = rm.get_issue(issue)
    if got.get("error"):
        return f"#{issue}: {str(got['error'])[:160]}"
    if got.get("status") == TK.CLOSED:
        return ""
    said = rm.update_issue(issue, status_name=TK.CLOSED, done_ratio=100, notes=note)
    return f"#{issue}: {said[:160]}" if said.startswith("[주의]") else ""


def _close_children(r: Ready, end: str, *, rm) -> list[str]:
    """머지한 하위 티켓을 「완료」로 바꾼다 → 못 바꾼 것."""
    said = [_close_child(rm, p.issue, f"{r.name} 머지 — `{r.branch}` {end[:12]}") for p in r.pieces]
    return [s for s in said if s]


def _tip(repo, branch: str) -> str:
    """원격 브랜치의 지금 끝. 없으면 빈 값."""
    try:
        got = coordinator._git(repo, "ls-remote", "--heads", REMOTE, f"refs/heads/{branch}").split()
    except coordinator.GitError as e:
        raise CloseError(f"{branch} 를 원격에서 읽지 못했다 — {str(e)[:160]}") from e
    return got[0] if got else ""


def drop(repo, work_id: str, tickets, *, reason: str, seen: str, said: str, api=None, rm=None) -> dict:
    """고른 티켓을 버린다 → `{ok, dropped, left, seen, why}`. 도중에 끊기면 같은 값으로 다시 불러 이어서 한다.

    `tickets` 는 하위 티켓 번호들, `seen` 은 `show` 가 준 확인 값, `said` 는 그것을 본 사용자가 한 말의 입력 번호다.
    돌려주는 `seen` 은 남은 티켓의 확인 값이다. 버리면서 나머지를 머지하라고도 했으면 같은 입력 번호로 머지한다.
    모두 버리면 사이클을 「취소」로 적는다. 분산작업 브랜치는 건드리지 않는다.
    """
    api = api or review._default_api
    rm = CB.port(rm)
    want, reason, opinion = set(tickets), " ".join(reason.split()), ""
    out = {"ok": False, "dropped": [], "left": 0, "seen": "", "why": ""}

    def stop(why: str) -> dict:
        _log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    if not want or not reason or not said:
        return stop("버릴 티켓 번호와 이유, 사용자가 한 말의 입력 번호를 모두 적는다")

    def mark(old: CB.Section) -> CB.Section:
        works = tuple(replace(w, result=f"{DROPPED} — {reason}") if w.issue in want else w for w in old.cycles[-1].works)
        end = {} if rest else {"state": CB.CANCELLED, "result": f"모두 {DROPPED}", "opinion": opinion}
        return CB.revise(old, works=works, **end)

    try:
        r = load(repo, work_id, api=api, rm=rm)
        if seen != r.seen:
            return stop(f"사용자가 본 것과 조각이 다르다 (본 것 {seen or '없음'} · 지금 {r.seen}) — 결과를 다시 보이고 승인받는다")
        if r.merged or r.cycle.state == CB.DONE:
            return stop("이미 머지한 사이클이다 — 버릴 수 없다")
        chosen = [p for p in r.pieces if p.issue in want]
        if len(chosen) != len(want):
            return stop("이 사이클에 없거나 이미 버린 티켓이다 — "
                        + ", ".join(f"#{i}" for i in sorted(want - {p.issue for p in chosen})))
        rest = [p for p in r.pieces if p.issue not in want]
        opinion = heard(api, r.project, r.parent, said, r.key, f"drop {sorted(want)}")
        CB.render(mark(CB.load(rm, r.parent, work_id)[1]))      # 적지 못할 글이면 지우기 전에 멈춘다
    except (CloseError, CB.ParentError, TB.TicketError) as e:
        return stop(str(e))
    try:
        for p in chosen:
            got = api("POST", f"/api/v1/tasks/{p.task['task_id']}/ticket/drop",
                      {"project": str(r.work.get("project") or ""), "reason": f"{DROPPED} — {reason}"[:300]})
            if not (got or {}).get("ok"):
                return stop(f"큐에서 버리지 못했다 — {got} · 같은 명령을 다시 부르면 이어서 한다")
            tip = p.head or _tip(repo, p.branch)
            tip = "" if tip == r.cycle.start_rev else tip      # 커밋하지 못한 브랜치의 끝은 시작 리비전이다
            note = "\n".join([f"{DROPPED}했다 — {reason}", "", f"- 사용자: {opinion}",
                              f"- 태스크 브랜치 `{p.branch}` 는 머지하지 않고 그대로 둔다 · 커밋 " + (f"`{tip}`" if tip else "없음")])
            why = _close_child(rm, p.issue, note)
            if why:
                return stop(f"하위 티켓을 닫지 못했다 — {why} · 같은 명령을 다시 부르면 이어서 한다")
        if r.work.get("merge_status") in ("rejected", "cancelled") and not any(p.stuck for p in rest):
            got = api("PATCH", f"/api/v1/works/{work_id}", {"merge_status": "ready_for_review"})
            if not (got or {}).get("ok"):
                return stop(f"큐의 작업 상태를 되돌리지 못했다 — {got} · 같은 명령을 다시 부르면 이어서 한다")
    except (RuntimeError, OSError) as e:                  # CloseError 도 RuntimeError 다
        return stop(f"{e} · 같은 명령을 다시 부르면 이어서 한다")
    saved = CB.save(r.parent, mark, rm=rm)
    if not saved["ok"]:
        return stop(f"부모 일감 #{r.parent} 에 적지 못했다 — {saved['why']} · 같은 명령을 다시 부르면 이어서 적는다")
    if rest:
        try:
            now = load(repo, work_id, api=api, rm=rm)
            tell(api, r.project, r.parent, now.key, after=r.key)
            out["seen"] = now.seen
        except CloseError as e:                           # 버리기는 끝났다. 머지는 다시 보인 뒤에 한다
            _log("폐기", f"{work_id} 이어서 머지할 값을 적지 못했다 — {e}")
    else:
        _clean_timer(repo, r)
    _log("폐기", f"{work_id} 티켓 {len(chosen)}개 · 남은 티켓 {len(rest)}개" + ("" if rest else f" · 사이클 「{CB.CANCELLED}」"))
    return {**out, "ok": True, "dropped": sorted(want), "left": len(rest)}


def merge(repo, work_id: str, *, seen: str, said: str, build_fn=None, api=None, rm=None) -> dict:
    """승인된 사이클을 머지하고 기록한다 → `{ok, merged, end_rev, recorded, why}`.

    `seen` 은 `show` 가 준 확인 값, `said` 는 그것을 본 사용자가 한 말의 입력 번호다. 이미 머지됐으면 기록만 이어서 한다.
    """
    api = api or review._default_api
    rm = CB.port(rm)
    out = {"ok": False, "merged": False, "end_rev": "", "recorded": False, "why": ""}

    def stop(why: str) -> dict:
        _log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    if not said:
        return stop("사용자가 한 말의 입력 번호가 없다 — 결과를 보이고 받은 답의 번호를 적는다")
    try:
        r = load(repo, work_id, api=api, rm=rm)
        if seen != r.seen:
            return stop(f"사용자가 본 것과 조각이 다르다 (본 것 {seen or '없음'} · 지금 {r.seen}) — 결과를 다시 보이고 승인받는다")
        out.update(merged=r.merged, end_rev=r.cycle.end_rev or (r.tip if r.merged else ""))
        if not r.merged:
            why = _refusal(r)
            if why:
                return stop(why)
        opinion = heard(api, r.project, r.parent, said, r.key, "merge")
        if not r.merged:
            _log("머지", f"{work_id} 조각 {len(r.pieces)}개 → {r.branch}")
            build_fn = build_fn or _build_fn(repo, r)
            got = review.advance_work(Path(repo), work_id=work_id, work=r.work, tasks=[p.task for p in r.pieces],
                                      build_fn=build_fn, confirm=True, api=api, decision_note=f"{r.name} 승인 — {opinion}",
                                      logf=_log, tree=tree_path(repo, work_id))
            if not got.pushed:
                if got.build_passed is True or not got.build_note:
                    _clean(repo, got.tree)
                why = f" · {got.build_note}" if got.build_passed is False else ""
                return stop(f"머지하지 못했다 — {got.error or got.summary}{why}")
            out.update(merged=True, end_rev=got.head)
            _log("머지", got.summary)
    except CloseError as e:
        return stop(str(e))
    if r.cycle.state != CB.DONE:
        said_of = {p.issue: f"{MERGED} — 커밋 `{p.head[:12]}`" for p in r.pieces}

        def mark(old: CB.Section) -> CB.Section:
            works = tuple(replace(w, result=said_of.get(w.issue, w.result)) for w in old.cycles[-1].works)
            return CB.revise(old, state=CB.DONE, end_rev=out["end_rev"], result=r.result, opinion=opinion, works=works)

        saved = CB.save(r.parent, mark, rm=rm)
        if not saved["ok"]:
            return stop(f"머지는 됐지만 부모 일감 #{r.parent} 에 적지 못했다 — {saved['why']} · 같은 명령을 다시 부르면 이어서 적는다")
    left = _close_children(r, out["end_rev"], rm=rm)
    if left:
        return stop(f"머지는 됐지만 하위 티켓을 닫지 못했다 — {' · '.join(left)} · 같은 명령을 다시 부르면 이어서 닫는다")
    _clean_timer(repo, r)
    _log("끝남", f"{work_id} 부모 #{r.parent} · {r.branch} {out['end_rev'][:12]} · 하위 {len(r.pieces)}개 닫힘")
    return {**out, "ok": True, "recorded": True, "name": r.name}


def merged_text(got: dict) -> str:
    """머지한 뒤 보일 글 — 사용자에게 물을 것까지 (`#1474`)."""
    return "\n".join([
        f"{got['name']} 끝남 — {got['end_rev']}", "",
        "이어서 사용자에게 묻는다: 결과에 만족하나?",
        "- 더 할 일이 있으면 다음 사이클을 연다",
        "- 다 끝났으면 메인 브랜치에 적용한다",
        "- 마음에 안 들면 이 사이클을 되돌린다"])


def _build_fn(repo, r: Ready):
    """프로젝트 종류에 맞는 통합 검사 — ⑦ 준비와 같은 것을 쓴다."""
    try:
        from . import followup
    except ImportError as e:                              # 요청자 기계에서는 부르는 쪽이 검사를 넣는다
        raise CloseError("이 기계에서 돌릴 통합 검사를 받지 못했다") from e
    project = str(r.work.get("project") or "")
    try:
        kind = followup.resolve_kind(repo, project)[0]
        return followup.build_fn_for(kind, repo=repo, project=project, base_ref=f"{REMOTE}/{r.branch}",
                                     python=sys.executable, logf=_log)
    except followup.FollowupError as e:
        raise CloseError(f"통합 검사를 정하지 못했다 — {e}") from e


def main(argv=None, *, api=None, rm=None, build_fn=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.work.prefill_close", description="티켓 작업의 사이클 마무리")
    ap.add_argument("step", choices=("show", "drop", "merge"))
    ap.add_argument("work_id")
    ap.add_argument("--repo", required=True, help="정본 체크아웃. 머지는 그 옆의 임시 폴더에서 한다")
    ap.add_argument("--seen", default="", help="show 가 준 확인 값")
    ap.add_argument("--said", default="", help="결과를 본 사용자가 한 말의 입력 번호")
    ap.add_argument("--ticket", type=int, action="append", default=[], help="버릴 하위 티켓 번호. 여러 번 쓸 수 있다")
    ap.add_argument("--reason", default="", help="버리는 이유")
    ns = ap.parse_args(argv)
    if ns.step == "drop":
        got = drop(ns.repo, ns.work_id, ns.ticket, reason=ns.reason, seen=ns.seen, said=ns.said, api=api, rm=rm)
        more = (f"사용자가 머지도 함께 말했으면 확인 값 `{got['seen']}` 와 같은 입력 번호로 merge 를 부른다. 아니면 "
                if got["seen"] else "")
        print((f"버렸다 — {', '.join(f'#{i}' for i in got['dropped'])} · 남은 티켓 {got['left']}개 · "
               + (f"{more}show 로 다시 보이고 머지를 묻는다" if got["left"] else f"사이클을 「{CB.CANCELLED}」로 적었다"))
              if got["ok"] else f"멈췄다 — {got['why']}")
        return 0 if got["ok"] else 1
    if ns.step == "merge":
        got = merge(ns.repo, ns.work_id, seen=ns.seen, said=ns.said, build_fn=build_fn, api=api, rm=rm)
        print(merged_text(got) if got["ok"] else f"멈췄다 — {got['why']}")
        return 0 if got["ok"] else 1
    api, rm = api or review._default_api, CB.port(rm)
    try:
        r = load(ns.repo, ns.work_id, api=api, rm=rm)
        print(r.text())
        passed = True
        if not r.merged:
            passed, said = trial(ns.repo, r, build_fn=build_fn, api=api)
            print(f"\n{said}" + ("" if passed else " · 이대로는 머지하지 않는다"))
        tell(api, r.project, r.parent, r.key)
        return 0 if passed else 1
    except CloseError as e:
        print(f"보일 수 없다 — {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
