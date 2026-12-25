"""요청자가 만든 커밋을 분산작업 브랜치에 올린다 (`#1498`) — 에셋 · 설정, 그리고 사람이 고친 소스.

    show     올릴 커밋과 파일을 보인다. 소스가 있으면 옆의 임시 폴더에서 빌드한다. 브랜치와 티켓은 바꾸지 않는다
    apply    사용자가 본 것과 같을 때만 push 하고 Root 티켓에 적는다

사이클 사이에만 올린다. 여러 번 올릴 수 있고, 다음 사이클은 올린 커밋에서 시작한다. 분산작업 브랜치에 그 커밋에 없는
것이 있으면 먼저 합친다. 충돌하면 올리지 않는다. 올린 것은 `cycle_revert` 가 되돌린다. 체크아웃의 작업 폴더는 바꾸지
않는다. 도중에 끊기면 같은 명령을 다시 불러 이어서 한다. 실행:

    python -m master.work.requester_commit show <work_id> --repo <체크아웃> [--commit <커밋>]
    python -m master.work.requester_commit apply <work_id> --repo <체크아웃> [--commit <커밋>] --seen <확인 값> \\
        --said <입력 번호> [--tested <입력 번호>]
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .. import cycle_block as CB
from .. import ticket_block as TB
from . import coordinator, review
from . import prefill_close as PC
from .prefill_close import REMOTE, CloseError, _git, _has, _tip

TREE_PREFIX = "ax-push"
LONG = 1800                           # 에셋을 풀거나 올리는 git 의 제한 시간(초)
AGAIN = "같은 명령을 다시 부르면 이어서 한다"
UNTESTED = "확인 안 함"
CODE = {".c", ".cc", ".cpp", ".cs", ".h", ".hpp", ".inl", ".py", ".uplugin", ".uproject"}
SHOWN = 10                            # Root 티켓에 제목까지 적을 커밋의 수


def is_source(path: str) -> bool:
    """빌드해야 하는 파일인가."""
    p = PurePosixPath(path)
    return "Source" in p.parts[:-1] or p.suffix.lower() in CODE


@dataclass(frozen=True)
class Push:
    """올릴 것 하나."""

    work: dict
    parent: int
    branch: str                 # 분산작업 브랜치
    end: str                    # 올리기 전의 끝
    head: str                   # 요청자의 커밋
    commits: tuple[str, ...]    # 짧은 해시와 제목. 오래된 것부터
    files: tuple[tuple[str, str], ...]          # (바뀐 종류, 경로)
    dirty: int                  # 커밋하지 않아 올라가지 않는 파일의 수
    after: int                  # 앞 사이클
    behind: bool                # 분산작업 브랜치에 요청자의 커밋에 없는 것이 있나
    done: str = ""              # 이미 올라간 커밋. 끊긴 것을 이어서 할 때만 있다

    @property
    def work_id(self) -> str:
        return str(self.work["work_id"])

    @property
    def project(self) -> str:
        return str(self.work.get("project") or "")

    @property
    def seen(self) -> str:
        """확인 값 — 올리기 전의 끝과 요청자의 커밋에서 나온다."""
        return hashlib.sha256(f"{self.work_id} {self.end} {self.head}".encode()).hexdigest()[:12]

    @property
    def key(self) -> str:
        """보인 기록을 찾는 열쇠."""
        return f"push:{self.work_id}:{self.seen}"

    @property
    def source(self) -> tuple[str, ...]:
        return tuple(f for _kind, f in self.files if is_source(f))

    def what(self) -> str:
        """Root 티켓에 적을 요약."""
        more = [f"외 {len(self.commits) - SHOWN}개"] if len(self.commits) > SHOWN else []
        return "\n".join([f"커밋 {len(self.commits)}개 · 파일 {len(self.files)}개", *self.commits[-SHOWN:], *more])

    def text(self) -> str:
        """사용자에게 보일 글."""
        said = {"A": "새로 생김", "D": "지움"}
        out = [f"## 분산작업 브랜치에 올리기 — Root #{self.parent}", "",
               f"확인 값 `{self.seen}`" + (" · 커밋은 이미 올라갔고 기록이 남았다" if self.done else ""), "",
               f"사이클 {self.after} 뒤의 `{self.branch}` 에 올린다. 다음 사이클은 여기서 시작한다."]
        if self.behind:
            out += ["분산작업 브랜치에 이 커밋에 없는 것이 있어 먼저 합친다. 충돌은 없다."]
        out += ["", f"### 올릴 커밋 {len(self.commits)}개", "", *(f"- {c}" for c in self.commits)]
        for title, source in (("소스 — 사람이 고친 것인지 확인한다", True), ("에셋 · 설정 · 그 밖", False)):
            rows = [f"- `{f}` {said.get(kind, '고침')}" for kind, f in self.files if is_source(f) is source]
            out += ["", f"### {title} {len(rows)}개", "", *rows] if rows else []
        if self.dirty:
            out += ["", f"커밋하지 않은 파일 {self.dirty}개는 올라가지 않는다."]
        return "\n".join(out)


def tree_path(repo, work_id: str) -> Path:
    """합치고 빌드할 임시 폴더."""
    return Path(repo).parent / f"{TREE_PREFIX}-{work_id}"


def _mark(repo, work_id: str) -> Path:
    """보인 확인 값과 올릴 커밋을 적는 파일. 소스가 있으면 빌드를 통과했을 때만 적는다."""
    return Path(repo) / _git(repo, "rev-parse", "--git-common-dir").strip() / f"{TREE_PREFIX}-{work_id}"


def _made(repo, tip: str, end: str, head: str) -> bool:
    """`tip` 이 이 명령이 올리다 만 커밋인가. 사용자가 손으로 먼저 올린 것도 이어서 적는다."""
    if _git(repo, "log", "-1", "--format=%P", tip).split() == [end, head]:
        return True
    return tip == head and _has(repo, "merge-base", "--is-ancestor", end, tip)


def load(repo, work_id: str, commit: str = "HEAD", *, api, rm) -> Push:
    """큐 · Root 티켓 · 원격을 읽어 올릴 것을 정한다. 올릴 수 없으면 `CloseError`."""
    work, _ = review.fetch_work(work_id, api=api)
    issue = int(work.get("redmine_issue_id") or 0)
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    if work.get("merge_status") == "merged":
        raise CloseError("이미 메인 브랜치에 적용한 작업이다")
    try:
        parent, section = CB.load(rm, issue, work_id)
        last = section.cycles[-1]
        if int(work.get("round") or 1) != last.no:
            raise CloseError(f"Root 티켓 #{issue} 은 사이클 {last.no}, 큐는 {work.get('round')} 다")
        CB.between(section)
    except (CB.ParentError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    if not _has(repo, "rev-parse", "--verify", "-q", f"{commit}^{{commit}}"):
        raise CloseError(f"커밋을 찾지 못했다 — {commit}")
    head = _git(repo, "rev-parse", f"{commit}^{{commit}}").strip()
    end, tip = CB.end_of(section, parent.start_rev), _tip(repo, section.main_branch)
    if not tip:
        raise CloseError(f"원격에 {section.main_branch} 가 없다")
    _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{section.main_branch}")
    done = tip if tip != end and _made(repo, tip, end, head) else ""
    if tip != end and not done:
        raise CloseError(f"분산작업 브랜치가 마지막 기록 뒤에 바뀌었다 — 끝 {end[:12]} · 지금 {tip[:12]}. "
                         "앞서 올리다 멈췄으면 그때의 커밋을 --commit 에 적는다")
    _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{review.BASE_BRANCH}")
    if _has(repo, "merge-base", "--is-ancestor", head, end):
        raise CloseError(f"올릴 커밋이 없다 — {head[:12]} 은 분산작업 브랜치에 이미 있다")
    if _has(repo, "merge-base", "--is-ancestor", head, "FETCH_HEAD"):
        raise CloseError(f"메인 브랜치의 커밋이다 — {head[:12]}. 분산작업 브랜치에서 만든 커밋을 올린다")
    if not _has(repo, "merge-base", head, end):
        raise CloseError(f"{head[:12]} 은 분산작업 브랜치와 이어지지 않는 커밋이다")
    commits = _git(repo, "log", "--reverse", "--format=%h %s", f"{end}..{head}").splitlines()
    cells = _git(repo, "diff", "--name-status", "--no-renames", "-z", f"{end}...{head}").split("\0")
    dirty = [r for r in _git(repo, "status", "--porcelain", "-z").split("\0") if r]
    return Push(work, issue, section.main_branch, end, head, tuple(commits), tuple(zip(cells[::2], cells[1::2])), len(dirty),
                last.no, not _has(repo, "merge-base", "--is-ancestor", end, head), done)


def _rc(repo, *args: str) -> tuple[int, str]:
    return coordinator._git_rc(Path(repo), *args, timeout=LONG)


def _join(repo, p: Push, tree: Path) -> str:
    """올릴 커밋. 분산작업 브랜치가 앞서 있으면 임시 폴더에서 합친 커밋이다."""
    PC._clean(repo, str(tree))
    rc, said = _rc(repo, "worktree", "add", "--detach", str(tree), p.done or (p.end if p.behind else p.head))
    if rc != 0:
        raise CloseError(f"임시 폴더를 만들지 못했다 — {said[:200]}")
    if p.behind and not p.done:
        rc, said = _rc(tree, "merge", "--no-ff", "--no-edit", "-m", f"요청자 커밋 {len(p.commits)}개를 올린다", p.head)
        if rc != 0:
            files = [f for f in _git(tree, "diff", "--name-only", "--diff-filter=U", "-z").split("\0") if f]
            PC._clean(repo, str(tree))
            raise CloseError("분산작업 브랜치와 충돌해 올리지 않는다 — " + (", ".join(files) or said[:200])
                             + " · 최신 분산작업 브랜치에서 다시 커밋한다")
    return _git(tree, "rev-parse", "HEAD").strip()


def show(repo, work_id: str, commit: str = "HEAD", *, api=None, rm=None, build_fn=None) -> tuple[bool, str]:
    """올릴 것을 보인다 → (올릴 수 있나, 보일 글). 충돌이나 빌드 실패면 올릴 수 없다."""
    api, rm = api or review._default_api, CB.port(rm)
    p, tree = load(repo, work_id, commit, api=api, rm=rm), tree_path(repo, work_id)
    mark, ready, out, ok = _mark(repo, work_id), p.done or p.head, [p.text()], True
    mark.unlink(missing_ok=True)
    if p.source or (p.behind and not p.done):
        ready = _join(repo, p, tree)
        try:
            if p.source:
                PC._log("빌드", f"{work_id} {ready[:12]} · 소스 {len(p.source)}개 · {tree}")
                ok, note = review.build_verdict((build_fn or PC._build_fn(repo, p))(tree))
                out += ["", f"소스가 있어 빌드했다 — {'통과' if ok else '실패'}: {note}"]
        except BaseException:
            PC._clean(repo, str(tree))
            raise
        if ok:
            PC._clean(repo, str(tree))
        else:
            out += [f"이대로는 올리지 않는다. 빌드한 폴더를 남겼다: `{tree}`"]
    if ok:
        mark.write_text(f"{p.seen} {ready}", encoding="utf-8")
        PC.tell(api, p.project, p.parent, p.key)
        out += ["", "사용자에게 묻는다: 이대로 올릴까? 에디터에서 확인했으면 결과도 묻는다."]
    return ok, "\n".join(out)


def apply(repo, work_id: str, commit: str = "HEAD", *, seen: str, said: str, tested: str = "", api=None, rm=None) -> dict:
    """승인된 대로 올리고 적는다 → `{ok, commit, parent, why}`.

    `seen` 은 `show` 가 준 확인 값, `said` 는 그것을 본 사용자가 한 말의 입력 번호다. `tested` 는 확인한 결과를 말한
    입력 번호이고, 비우면 「확인 안 함」으로 적는다.
    """
    api, rm = api or review._default_api, CB.port(rm)
    out = {"ok": False, "commit": "", "parent": 0, "why": ""}

    def stop(why: str) -> dict:
        PC._log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    if not said:
        return stop("사용자가 한 말의 입력 번호가 없다 — 올릴 것을 보이고 받은 답의 번호를 적는다")
    try:
        p = load(repo, work_id, commit, api=api, rm=rm)
        out["parent"] = p.parent
        if seen != p.seen:
            return stop(f"사용자가 본 것과 다르다 (본 것 {seen or '없음'} · 지금 {p.seen}) — 다시 보이고 승인받는다")
        mark = _mark(repo, work_id)
        shown, _, ready = (mark.read_text(encoding="utf-8") if mark.exists() else "").partition(" ")
        if shown != p.seen or p.done not in ("", ready):
            return stop("이 확인 값으로 보인 기록이 없다 — show 부터 다시 한다")
        checked = PC.heard(api, p.project, p.parent, tested, p.key, "test", earlier=True) if tested else UNTESTED
        opinion = PC.heard(api, p.project, p.parent, said, p.key, "apply")
        note = f"승인: {opinion}\n확인: {checked}"
        CB.render(CB.push(CB.load(rm, p.parent, work_id)[1], ready, p.what(), note))      # 적지 못할 글이면 올리기 전에 멈춘다
        if not p.done:
            rc, wrote = _rc(repo, "push", REMOTE, f"{ready}:refs/heads/{p.branch}")
            if rc != 0:
                return stop(f"올리지 못했다 — {wrote[-300:]}")
            PC._log("올리기", f"{p.branch} {p.end[:12]} → {ready[:12]} · 커밋 {len(p.commits)}개 · 파일 {len(p.files)}개")
    except (CloseError, CB.ParentError, TB.TicketError) as e:
        return stop(str(e))
    out["commit"] = ready
    saved = CB.save(p.parent, lambda old: CB.push(old, ready, p.what(), note), rm=rm)
    if not saved["ok"]:
        return stop(f"커밋은 올라갔지만 Root 티켓 #{p.parent} 에 적지 못했다 — {saved['why']} · {AGAIN}")
    mark.unlink(missing_ok=True)
    PC._log("끝남", f"{work_id} Root #{p.parent} · {p.branch} {ready[:12]} · 확인: {checked[:80]}")
    return {**out, "ok": True}


def main(argv=None, *, api=None, rm=None, build_fn=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.work.requester_commit", description="요청자 커밋을 분산작업 브랜치에 올리기")
    ap.add_argument("step", choices=("show", "apply"))
    ap.add_argument("work_id")
    ap.add_argument("--repo", required=True, help="커밋이 있는 체크아웃. 작업 폴더는 건드리지 않는다")
    ap.add_argument("--commit", default="HEAD", help="올릴 커밋. 그 앞의 커밋도 함께 올라간다. 비우면 지금 HEAD")
    ap.add_argument("--seen", default="", help="show 가 준 확인 값")
    ap.add_argument("--said", default="", help="올릴 것을 본 사용자가 한 말의 입력 번호")
    ap.add_argument("--tested", default="", help="확인한 결과를 말한 입력 번호. --said 와 같아도 된다")
    ns = ap.parse_args(argv)
    if ns.step == "apply":
        got = apply(ns.repo, ns.work_id, ns.commit, seen=ns.seen, said=ns.said, tested=ns.tested, api=api, rm=rm)
        print(f"올렸다 — Root #{got['parent']} · 분산작업 브랜치 {got['commit'][:12]}" if got["ok"] else f"멈췄다 — {got['why']}")
        return 0 if got["ok"] else 1
    try:
        ok, text = show(ns.repo, ns.work_id, ns.commit, api=api, rm=rm, build_fn=build_fn)
    except CloseError as e:
        print(f"보일 수 없다 — {e}")
        return 1
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
