"""티켓 분산 작업의 원격 브랜치를 한 번에 정리한다 (`#1422`).

작업하는 동안에는 분산작업 브랜치와 태스크 브랜치를 지우지 않는다. 메인 브랜치에 적용하면 `main_apply` 가 이어서 Root
티켓에 적힌 브랜치를 버린 것까지 모두 지운다(`sweep`, `#1498`). 적용 화면이 지울 브랜치를 보이고, 적용 승인이 정리 승인이다.
여기 명령은 그 정리가 끊겼을 때 따로 부른다.

    show     지울 브랜치를 보인다. 아무것도 바꾸지 않는다
    apply    사용자가 본 것과 같을 때만 지우고 Root 티켓에 적는다

지우기 전에 커밋을 명령을 돌린 체크아웃의 `refs/ax/pruned` 에 남긴다. 도중에 끊기면 같은 명령을 다시 불러 이어서 한다. 실행:

    python -m master.work.branch_clean show <work_id> --repo <정본 체크아웃>
    python -m master.work.branch_clean apply <work_id> --repo <정본 체크아웃> --seen <확인 값> --said <입력 번호>
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass, replace
from typing import Callable

from .. import cycle_block as CB
from .. import git_branches
from .. import ticket_block as TB
from . import coordinator, review
from . import prefill_close as PC
from .prefill_close import REMOTE, CloseError, _git, _has, _tip

DELETE_TIMEOUT = 90


@dataclass(frozen=True)
class Branch:
    """원격 브랜치 하나."""

    name: str
    tip: str                    # 끝 커밋. 이미 지웠으면 남겨 둔 것, 만들어진 적이 없으면 빈 값
    gone: bool                  # 원격에 없나
    applied: bool               # 메인 브랜치에 들어 있나
    about: str

    def line(self, place: str) -> str:
        if not self.tip:
            return f"- `{self.name}` — {self.about} · 원격에 없다"
        state = "메인 브랜치에 있음" if self.applied else f"메인 브랜치에 없음 — 커밋을 {place}에 보관한다"
        return f"- `{self.name}` `{self.tip[:12]}` — {self.about} · {state}" + (" · 이미 지움" if self.gone else "")


@dataclass(frozen=True)
class Clean:
    """정리할 작업 하나."""

    work_id: str
    parent: int
    branches: tuple[Branch, ...]            # 분산작업 브랜치가 마지막이다
    others: tuple[str, ...]                 # Root 티켓에 없는 이 작업의 브랜치
    place: str = "마스터"                   # 지운 커밋을 남기는 곳의 이름
    project: str = ""

    @property
    def seen(self) -> str:
        """확인 값 — 지울 브랜치와 그 커밋에서 나온다."""
        return hashlib.sha256(repr([(b.name, b.tip) for b in self.branches]).encode()).hexdigest()[:12]

    @property
    def key(self) -> str:
        """보인 기록을 찾는 열쇠."""
        return f"clean:{self.work_id}:{self.seen}"

    def text(self) -> str:
        """사용자에게 보일 글."""
        out = [f"## 원격 브랜치 정리 — Root #{self.parent}", "", f"확인 값 `{self.seen}`", "",
               f"### 지울 브랜치 {sum(not b.gone for b in self.branches)}개", "", *(b.line(self.place) for b in self.branches)]
        if self.others:
            out += ["", "### Root 티켓에 없어 지우지 않는 브랜치", "", *(f"- `{n}`" for n in self.others)]
        return "\n".join(out)


def _branch(repo, name: str, about: str, main: str) -> Branch:
    tip, kept = _tip(repo, name), f"{git_branches.PRUNED_NS}/{name}"
    gone = not tip
    if tip:
        _git(repo, "fetch", "-q", "--no-tags", REMOTE, f"refs/heads/{name}")
    elif _has(repo, "rev-parse", "--verify", kept):
        tip = _git(repo, "rev-parse", kept).strip()
    return Branch(name, tip, gone, bool(tip) and _has(repo, "merge-base", "--is-ancestor", tip, main), about)


def load(repo, work_id: str, *, api, rm, place: str = "마스터", main: str = "") -> Clean:
    """Root 티켓과 원격을 읽어 지울 브랜치를 모은다. 정리할 수 없으면 `CloseError`.

    적용하기 전에 미리 보일 때는 적용하면 메인 브랜치가 될 커밋을 `main` 에 준다.
    """
    work, _ = review.fetch_work(work_id, api=api)
    issue = int(work.get("redmine_issue_id") or 0)
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    try:
        parent, section = CB.load(rm, issue, work_id)
    except (CB.ParentError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    if section.cleaned:
        raise CloseError(f"이미 정리한 작업이다 — {section.cleaned.splitlines()[0]}")
    last = section.cycles[-1]
    if last.state not in CB.FINISHED or int(work.get("round") or 1) != last.no:
        raise CloseError(f"사이클 {last.no} 이 「{last.state}」이고 큐는 {work.get('round')} 다 — 모두 끝난 뒤에 정리한다")
    if not main:
        _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{review.BASE_BRANCH}")
        main = _git(repo, "rev-parse", "FETCH_HEAD").strip()
    end = CB.end_of(section, parent.start_rev)
    if end == parent.start_rev or not _has(repo, "merge-base", "--is-ancestor", end, main):
        raise CloseError(f"아직 메인 브랜치에 적용하지 않은 작업이다 — 분산작업 브랜치의 끝 {end[:12]} 이 메인 브랜치에 없다")
    found = []
    for c in section.cycles:
        for w in c.works:
            state = "버림" if w.result.startswith(PC.DROPPED) else c.state
            found.append(_branch(repo, w.branch, f"사이클 {c.no} #{w.issue} {state}", main))
    top = _branch(repo, section.main_branch, "분산작업 브랜치", main)
    if top.tip not in (end, ""):
        raise CloseError(f"분산작업 브랜치가 마지막 사이클 뒤에 바뀌었다 — 끝 {end[:12]} · 지금 {top.tip[:12]}")
    known = {b.name for b in found} | {top.name}
    rows = _git(repo, "ls-remote", "--heads", REMOTE, f"refs/heads/task/{work_id}/*").splitlines()
    there = [ln.split("\t")[1].removeprefix("refs/heads/") for ln in rows if "\t" in ln]
    return Clean(work_id, issue, (*found, top), tuple(n for n in there if n not in known), place,
                 str(work.get("project") or ""))


def push_delete(cmd: Callable, remote: str, ref: str, tip: str, *, allow_work: str = "") -> tuple[int, str]:
    """원격 브랜치 하나를 지운다. 훅의 예외 변수는 **그 push 의 환경에만** 싣는다.

    `cmd(*args)` 는 git 명령줄을 돌려준다.
    """
    env = {k: v for k, v in os.environ.items() if k != git_branches.TERMINAL_WORK_ENV}
    if allow_work:
        env[git_branches.TERMINAL_WORK_ENV] = allow_work

    def run(*args) -> tuple[int, str]:
        r = subprocess.run(cmd(*args), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=DELETE_TIMEOUT, env=env)
        return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()
    return git_branches.delete_branch(run, remote, ref, tip)


def _delete(repo, work_id: str, b: Branch) -> None:
    """커밋을 남긴 뒤 원격에서 지운다. 그사이 브랜치가 움직였으면 원격이 거절한다."""
    kept = f"{git_branches.PRUNED_NS}/{b.name}"
    _git(repo, "fetch", "-q", "--no-tags", REMOTE, f"+refs/heads/{b.name}:{kept}")
    if _git(repo, "rev-parse", kept).strip() != b.tip:
        raise CloseError(f"{b.name} 이 보여 준 뒤에 바뀌었다")
    rc, said = push_delete(lambda *a: coordinator._git_cmd(repo, *a), REMOTE, b.name, b.tip, allow_work=work_id)
    if rc != 0:
        raise CloseError(f"{b.name} 를 지우지 못했다 — {said[:200]}")
    PC._log("정리", f"{b.name} {b.tip} 삭제 · {kept} 에 남김")


def _remove(repo, c: Clean, words: str, *, rm) -> tuple[int, int]:
    """지우고 Root 티켓에 적는다 → (지운 수, 보관한 수). `words` 는 승인한 말이다. 끝내지 못하면 `CloseError`."""
    again = "같은 명령을 다시 부르면 이어서 한다"
    real = [b for b in c.branches if b.tip]
    alone = [b for b in real if not b.applied]
    note = "\n".join([f"원격 브랜치 {len(real)}개를 지웠다", words,
                      *([f"메인 브랜치에 없는 커밋 {len(alone)}개는 {c.place}에 보관했다: "
                         + ", ".join(f"{b.name} {b.tip}" for b in alone)] if alone else [])])
    try:
        section = CB.load(rm, c.parent, c.work_id)[1]
        CB.render(replace(section, cleaned=note))             # 적지 못할 글이면 지우기 전에 멈춘다
    except (CB.ParentError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    try:
        for b in real:
            if not b.gone:
                _delete(repo, c.work_id, b)
    except CloseError as e:
        raise CloseError(f"{e} · {again}") from e
    saved = CB.save(c.parent, lambda old: replace(old, cleaned=note), rm=rm)
    if not saved["ok"]:
        raise CloseError(f"브랜치는 지웠지만 Root 티켓 #{c.parent} 에 적지 못했다 — {saved['why']} · {again}")
    PC._log("끝남", f"{c.work_id} Root #{c.parent} · 원격 브랜치 {len(real)}개 정리 · 보관 {len(alone)}개")
    return len(real), len(alone)


def sweep(repo, work_id: str, opinion: str, *, api, rm, place: str = "마스터") -> str:
    """메인 브랜치에 적용한 뒤 이어서 정리한다 (`#1498`) → 알릴 말. 적용은 이미 끝났으므로 예외를 내지 않는다.

    `opinion` 은 지울 브랜치까지 보고 적용을 승인한 사용자의 말이다.
    """
    try:
        work, _ = review.fetch_work(work_id, api=api)
        cleaned = CB.load(rm, int(work.get("redmine_issue_id") or 0), work_id)[1].cleaned
        if cleaned:
            return f"원격 브랜치는 이미 정리했다 — {cleaned.splitlines()[0]}"
        c = load(repo, work_id, api=api, rm=rm, place=place)
        deleted, kept = _remove(repo, c, f"사용자(적용과 함께 승인): {opinion}", rm=rm)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
        PC._log("정리 중단", f"{work_id} {e}")
        return f"[주의] 메인 브랜치에는 적용했지만 원격 브랜치를 다 정리하지 못했다 — {str(e)[:400]}"
    said = f"원격 브랜치 {deleted}개를 지웠다" + (f" · 메인 브랜치에 없는 커밋 {kept}개는 {place}에 보관했다" if kept else "")
    return said + ("" if not c.others else f" · Root 티켓에 없는 브랜치는 남겼다: {', '.join(c.others)}")


def local(repo, work_id: str) -> str:
    """이 체크아웃에 남은 그 작업의 로컬 브랜치와 추적 참조를 지운다 (`#1498`) → 알릴 말. 예외를 내지 않는다.

    체크아웃 중이거나, 메인 브랜치와 보관한 곳 어디에도 없는 커밋이 있으면 남기고 까닭을 알린다.
    """
    deleted, kept, main = 0, [], f"refs/remotes/{REMOTE}/{review.BASE_BRANCH}"
    heads, tracking = f"refs/heads/task/{work_id}/", f"refs/remotes/{REMOTE}/task/{work_id}/"
    try:
        _git(repo, "fetch", "-q", "--no-tags", REMOTE, f"+refs/heads/{review.BASE_BRANCH}:{main}")
        there = {ln.split("\t")[1].removeprefix("refs/heads/")
                 for ln in _git(repo, "ls-remote", "--heads", REMOTE, f"refs/heads/task/{work_id}/*").splitlines() if "\t" in ln}
        used = {ln.removeprefix("branch ") for ln in _git(repo, "worktree", "list", "--porcelain").splitlines()}
        for row in _git(repo, "for-each-ref", "--format=%(objectname) %(refname)", heads, tracking).splitlines():
            tip, _, ref = row.partition(" ")
            name = ref.removeprefix("refs/heads/").removeprefix(f"refs/remotes/{REMOTE}/")
            alone = _git(repo, "rev-list", "--count", tip, "--not", main,
                         f"--glob={git_branches.PRUNED_NS}/task/{work_id}/*").strip()
            why = ("체크아웃 중이다" if ref in used else "원격에 아직 있다" if ref.startswith(tracking) and name in there
                   else f"올리지 않은 커밋이 {alone}개 있다" if alone != "0" else "")
            if why:
                kept.append(f"{'추적 참조 ' if ref.startswith(tracking) else ''}{name}({why})")
                continue
            _git(repo, "update-ref", "-d", ref, tip)
            deleted += 1
            PC._log("정리", f"{ref} {tip} 삭제 — {repo}")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return f"[주의] 이 PC 의 브랜치를 다 정리하지 못했다 — {str(e)[:300]}"
    return f"이 PC 의 브랜치와 추적 참조 {deleted}개를 지웠다" + (f" · 남긴 것: {', '.join(kept)}" if kept else "")


def apply(repo, work_id: str, *, seen: str, said: str, api=None, rm=None, place: str = "마스터") -> dict:
    """승인된 대로 지우고 Root 티켓에 적는다 → `{ok, deleted, kept, why}`.

    `seen` 은 `show` 가 준 확인 값, `said` 는 그것을 본 사용자가 한 말의 입력 번호다.
    """
    api = api or review._default_api
    rm = CB.port(rm)
    out = {"ok": False, "deleted": 0, "kept": 0, "why": ""}

    def stop(why: str) -> dict:
        PC._log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    if not said:
        return stop("사용자가 한 말의 입력 번호가 없다 — 지울 브랜치를 보이고 받은 답의 번호를 적는다")
    try:
        c = load(repo, work_id, api=api, rm=rm, place=place)
        if seen != c.seen:
            return stop(f"사용자가 본 것과 다르다 (본 것 {seen or '없음'} · 지금 {c.seen}) — 다시 보이고 승인받는다")
        opinion = PC.heard(api, c.project, c.parent, said, c.key, "clean")
        deleted, kept = _remove(repo, c, f"사용자: {opinion}", rm=rm)
    except CloseError as e:
        return stop(str(e))
    return {**out, "ok": True, "deleted": deleted, "kept": kept}


def main(argv=None, *, api=None, rm=None, place: str = "마스터") -> int:
    ap = argparse.ArgumentParser(prog="python -m master.work.branch_clean", description="티켓 작업의 원격 브랜치 정리")
    ap.add_argument("step", choices=("show", "apply"))
    ap.add_argument("work_id")
    ap.add_argument("--repo", required=True, help="정본 체크아웃. 지운 커밋을 여기에 남긴다")
    ap.add_argument("--seen", default="", help="show 가 준 확인 값")
    ap.add_argument("--said", default="", help="지울 브랜치를 본 사용자가 한 말의 입력 번호")
    ns = ap.parse_args(argv)
    if ns.step == "apply":
        got = apply(ns.repo, ns.work_id, seen=ns.seen, said=ns.said, api=api, rm=rm, place=place)
        print(f"정리했다 — 원격 브랜치 {got['deleted']}개 · 보관한 커밋 {got['kept']}개" if got["ok"] else f"멈췄다 — {got['why']}")
        return 0 if got["ok"] else 1
    api = api or review._default_api
    try:
        c = load(ns.repo, ns.work_id, api=api, rm=CB.port(rm), place=place)
        print(c.text())
        PC.tell(api, c.project, c.parent, c.key)
    except CloseError as e:
        print(f"보일 수 없다 — {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
