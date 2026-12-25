"""머지한 사이클을 되돌린다 (`#1422`) — 분산작업 브랜치를 고른 사이클이 끝난 때의 내용으로 되돌린다.

    show     되돌릴 사이클과 티켓, 바뀔 파일을 보인다. 아무것도 바꾸지 않는다
    apply    사용자가 본 것과 같을 때만 되돌리는 커밋을 분산작업 브랜치에 push 한다
             → Root 티켓의 사이클을 「되돌림」으로 바꾸고, 하위 티켓은 닫힌 채 노트를 붙인다

고른 사이클 뒤에 머지한 사이클과 요청자가 올린 커밋을 모두 되돌린다. 0 은 첫 사이클 전이다. 브랜치는 되감지 않고 커밋을 더한다.
메인 브랜치와 태스크 브랜치는 건드리지 않는다. 도중에 끊기면 같은 명령을 다시 불러 이어서 한다. 실행:

    python -m master.work.cycle_revert show <work_id> --repo <정본 체크아웃> --to <사이클>
    python -m master.work.cycle_revert apply <work_id> --repo <정본 체크아웃> --to <사이클> --seen <확인 값> \\
        --reason "<되돌리는 이유>" --said <입력 번호>
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass

from .. import cycle_block as CB
from .. import ticket_block as TB
from . import prefill_close as PC
from . import review
from .prefill_close import REMOTE, CloseError, _git, _has

TRAILER = "AX-Revert"                 # 되돌린 커밋의 글에 남기는 표지 — 끊긴 뒤 이어서 할 때 알아본다
AGAIN = "같은 명령을 다시 부르면 이어서 한다"


@dataclass(frozen=True)
class Undo:
    """되돌릴 것 하나."""

    work_id: str
    to: int
    parent: int
    branch: str                 # 분산작업 브랜치
    end: str                    # 되돌리기 전의 끝
    target: str                 # 돌아갈 내용의 커밋
    cycles: tuple[CB.Cycle, ...]
    files: tuple[str, ...]
    commit: str = ""            # 이미 push 한 되돌린 커밋. 끊긴 것을 이어서 할 때만 있다
    recorded: bool = False      # Root 티켓에는 이미 적었나
    project: str = ""
    pushes: tuple[CB.Push, ...] = ()        # 함께 되돌릴 요청자 커밋

    @property
    def gone(self) -> str:
        """되돌릴 것의 이름."""
        return " · ".join([*([f"사이클 {', '.join(str(c.no) for c in self.cycles)}"] if self.cycles else []),
                           *([f"요청자 커밋 {len(self.pushes)}번"] if self.pushes else [])])

    @property
    def seen(self) -> str:
        """확인 값 — 되돌리기 전의 끝과 돌아갈 사이클에서 나온다."""
        return hashlib.sha256(f"{self.work_id} {self.end} {self.to}".encode()).hexdigest()[:12]

    @property
    def key(self) -> str:
        """보인 기록을 찾는 열쇠."""
        return f"revert:{self.work_id}:{self.seen}"

    @property
    def name(self) -> str:
        return f"사이클 {self.to} 이 끝난 때" if self.to else "첫 사이클 전"

    @property
    def works(self) -> tuple[CB.Work, ...]:
        """머지됐던 하위 티켓. 머지 전에 버린 것은 뺀다."""
        return tuple(w for c in self.cycles for w in c.works if not w.result.startswith(PC.DROPPED))

    def text(self) -> str:
        """사용자에게 보일 글."""
        out = [f"## {self.name}로 되돌리기 — Root #{self.parent}", "",
               f"확인 값 `{self.seen}`" + (" · 되돌린 커밋은 이미 올라갔고 기록이 남았다" if self.commit else ""), "",
               *(["### 되돌릴 사이클", ""] if self.cycles else [])]
        for c in self.cycles:
            out.append(f"- 사이클 {c.no} — {c.result or '결과 없음'} · 티켓 {', '.join(f'#{w.issue}' for w in c.works)}")
        if self.pushes:
            out += [*([""] if self.cycles else []), "### 함께 되돌릴 요청자 커밋", ""]
            out += [f"- 사이클 {p.after} 뒤 `{p.commit[:12]}` — {' · '.join(p.what.splitlines())}" for p in self.pushes]
        return "\n".join([*out, "", f"### 바뀔 파일 {len(self.files)}개", "", *(f"- {f}" for f in self.files)])


def _marks(repo, commit: str) -> tuple[str, str]:
    """그 커밋의 (부모, 되돌리기 표지). 표지가 없으면 빈 값."""
    said = _git(repo, "log", "-1", f"--format=%P%x00%(trailers:key={TRAILER},valueonly)", commit)
    parent, _, mark = said.partition("\0")
    return parent.strip(), mark.strip()


def load(repo, work_id: str, to: int, *, api, rm) -> Undo:
    """큐 · Root 티켓 · 원격을 읽어 되돌릴 것을 정한다. 되돌릴 수 없으면 `CloseError`."""
    work, _ = review.fetch_work(work_id, api=api)
    issue = int(work.get("redmine_issue_id") or 0)
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    try:
        parent, section = CB.load(rm, issue, work_id)
    except (CB.ParentError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    last = section.cycles[-1]
    if int(work.get("round") or 1) != last.no:
        raise CloseError(f"Root 티켓 #{issue} 은 사이클 {last.no}, 큐는 {work.get('round')} 다")
    _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{section.main_branch}")
    tip = _git(repo, "rev-parse", "FETCH_HEAD").strip()
    _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{review.BASE_BRANCH}")
    applied = _git(repo, "rev-parse", "FETCH_HEAD").strip()
    end, mark = CB.end_of(section, parent.start_rev), f"{work_id} {to}"
    before, made = _marks(repo, tip)
    recorded = tip == section.reverted == end and made == mark
    commit = tip if recorded or (before == end and made == mark) else ""
    if recorded:                                    # Root 에는 적었다. 하위 티켓에 빠진 노트가 있을 때만 이어서 한다
        end, gone = before, tuple(c for c in section.cycles if c.state == CB.REVERTED and commit in c.decision)
        pushes = tuple(p for p in section.pushes if p.after >= to and p.state == CB.REVERTED)
    else:
        try:
            gone, pushes = CB.undone_by(section, to), CB.pushed_after(section, to)
        except TB.TicketError as e:
            raise CloseError(str(e)) from e
        if tip not in (end, commit):
            raise CloseError(f"분산작업 브랜치가 마지막으로 머지한 뒤에 바뀌었다 — 끝 {end[:8]} · 지금 {tip[:8]}")
    if work.get("merge_status") == "merged" or any(_has(repo, "merge-base", "--is-ancestor", rev, applied)
                                                   for rev in [*(c.end_rev for c in gone), *(p.commit for p in pushes)]):
        raise CloseError("이미 메인 브랜치에 적용한 작업이다 — 여기서는 되돌리지 않는다")
    target = next((c.end_rev for c in section.cycles if c.no == to), parent.start_rev)
    names = _git(repo, "diff", "--name-status", "--no-renames", "-z", end, target).split("\0")
    said = {"A": "다시 생김", "D": "사라짐"}
    files = tuple(f"`{f}` {said.get(kind, '이전 내용으로')}" for kind, f in zip(names[::2], names[1::2]))
    out = Undo(work_id, to, issue, section.main_branch, end, target, gone, files, commit, recorded,
               str(work.get("project") or ""), pushes)
    if recorded and not _unsaid(rm, out):
        raise CloseError(f"이미 {out.name}로 되돌렸다 — 되돌릴 것이 없다")
    return out


def _unsaid(rm, u: Undo) -> list[int]:
    """되돌렸다는 노트가 아직 없는 하위 티켓."""
    left = []
    for w in u.works:
        got = rm.get_issue(w.issue)
        if got.get("error"):
            raise CloseError(f"하위 티켓 #{w.issue} 을 읽지 못했다 — {str(got['error'])[:160]}")
        if not any(u.commit in (j.get("notes") or "") for j in got.get("journals") or []):
            left.append(w.issue)
    return left


def _push(repo, u: Undo, reason: str) -> str:
    """되돌리는 커밋 하나를 만들어 올린다 → 그 커밋. 그사이 브랜치가 움직였으면 원격이 거절한다."""
    commit = _git(repo, "commit-tree", f"{u.target}^{{tree}}", "-p", u.end, "-m",
                  f"{u.gone} 되돌림 — {u.name}의 내용으로", "-m", reason, "-m",
                  f"{TRAILER}: {u.work_id} {u.to}").strip()
    _git(repo, "push", REMOTE, f"{commit}:refs/heads/{u.branch}")
    PC._log("되돌리기", f"{u.branch} {u.end[:12]} → {commit[:12]} · {u.gone}")
    return commit


def apply(repo, work_id: str, to: int, *, seen: str, reason: str, said: str, api=None, rm=None) -> dict:
    """승인된 대로 되돌리고 기록한다 → `{ok, commit, cycles, gone, why}`.

    `seen` 은 `show` 가 준 확인 값, `said` 는 그것을 본 사용자가 한 말의 입력 번호다.
    """
    api = api or review._default_api
    rm = CB.port(rm)
    reason, opinion = " ".join(reason.split()), ""
    out = {"ok": False, "commit": "", "cycles": [], "gone": "", "why": ""}

    def stop(why: str) -> dict:
        PC._log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    def mark(old: CB.Section, commit: str) -> CB.Section:
        return CB.revert(old, to, commit, f"{u.name}로 되돌렸다 — {reason}\n사용자: {opinion}\n커밋 {commit}")

    if not reason or not said:
        return stop("되돌리는 이유와 사용자가 한 말의 입력 번호를 모두 적는다")
    try:
        u = load(repo, work_id, to, api=api, rm=rm)
        if seen != u.seen:
            return stop(f"사용자가 본 것과 다르다 (본 것 {seen or '없음'} · 지금 {u.seen}) — 다시 보이고 승인받는다")
        opinion = PC.heard(api, u.project, u.parent, said, u.key, "revert")
        if not u.recorded:                                    # 적지 못할 글이면 올리기 전에 멈춘다
            CB.render(mark(CB.load(rm, u.parent, work_id)[1], u.commit or u.end))
        commit = u.commit or _push(repo, u, reason)
    except (CloseError, CB.ParentError, TB.TicketError) as e:
        return stop(str(e))
    out.update(commit=commit, cycles=[c.no for c in u.cycles], gone=u.gone)
    if not u.recorded:
        saved = CB.save(u.parent, lambda old: mark(old, commit), rm=rm)
        if not saved["ok"]:
            return stop(f"되돌린 커밋은 올라갔지만 Root 티켓 #{u.parent} 에 적지 못했다 — {saved['why']} · {AGAIN}")
    note = "\n".join([f"분산작업 브랜치에서 되돌렸다 — {reason}", "", f"- 사용자: {opinion}", f"- 되돌린 커밋 `{commit}`",
                      "- 태스크 브랜치는 그대로 있다"])
    try:
        for issue in _unsaid(rm, Undo(**{**vars(u), "commit": commit})):
            wrote = rm.update_issue(issue, notes=note)
            if wrote.startswith("[주의]"):
                return stop(f"되돌렸지만 하위 티켓 #{issue} 에 적지 못했다 — {wrote[:160]} · {AGAIN}")
    except CloseError as e:
        return stop(f"되돌렸지만 {e} · {AGAIN}")
    PC._log("끝남", f"{work_id} Root #{u.parent} · {u.gone} · {commit[:12]}")
    return {**out, "ok": True}


def main(argv=None, *, api=None, rm=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.work.cycle_revert", description="머지한 사이클 되돌리기")
    ap.add_argument("step", choices=("show", "apply"))
    ap.add_argument("work_id")
    ap.add_argument("--repo", required=True, help="정본 체크아웃. 작업 폴더는 건드리지 않는다")
    ap.add_argument("--to", type=int, required=True, help="돌아갈 사이클. 0 은 첫 사이클 전")
    ap.add_argument("--seen", default="", help="show 가 준 확인 값")
    ap.add_argument("--reason", default="", help="되돌리는 이유")
    ap.add_argument("--said", default="", help="되돌릴 것을 본 사용자가 한 말의 입력 번호")
    ns = ap.parse_args(argv)
    if ns.step == "apply":
        got = apply(ns.repo, ns.work_id, ns.to, seen=ns.seen, reason=ns.reason, said=ns.said, api=api, rm=rm)
        print(f"되돌렸다 — {got['gone']} · 커밋 {got['commit']}" if got["ok"]
              else f"멈췄다 — {got['why']}")
        return 0 if got["ok"] else 1
    api = api or review._default_api
    try:
        u = load(ns.repo, ns.work_id, ns.to, api=api, rm=CB.port(rm))
        print(u.text())
        PC.tell(api, u.project, u.parent, u.key)
    except CloseError as e:
        print(f"보일 수 없다 — {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
