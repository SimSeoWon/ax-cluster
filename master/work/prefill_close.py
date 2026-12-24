"""티켓 작업의 사이클을 마무리한다 — 결과를 보이고, 사용자가 승인하면 머지하고 끝났다고 적는다.

0단계(`#1396`)는 만든 선언을, 다음 사이클(`#1405`)은 채운 함수와 합쳐서 검사한 결과를 보인다.

    show    조각들의 결과를 모아 보인다. 원격과 일감은 바꾸지 않는다
    merge   사용자가 본 것과 같은 커밋일 때만 메인 작업 브랜치에 머지한다
            → 부모 일감의 사이클을 「완료」로, 하위 티켓을 「완료」로 바꾼다

머지는 되돌리지 않는다. 머지 뒤의 기록이 실패하면 같은 명령을 다시 불러 기록만 이어서 한다. 실행:

    python -m master.work.prefill_close show <work_id> --repo <정본 체크아웃>
    python -m master.work.prefill_close merge <work_id> --repo <정본 체크아웃> --seen <확인 값> --opinion "<사용자의 말>"
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

from master import cycle_block as CB
from master import ticket_block as TB
from master import tickets as TK

from . import attempt, prefill, review, work_tickets
from .branch_names import durable_branch

REMOTE = "origin"


class CloseError(RuntimeError):
    """사이클을 마무리할 수 없다. 사유는 사람이 읽는 문장이다."""


@dataclass(frozen=True)
class Ready:
    """마무리할 수 있는 사이클 하나."""

    work: dict
    tasks: tuple[dict, ...]
    parent: int
    cycle: CB.Cycle
    branch: str                 # 메인 작업 브랜치
    tip: str                    # 그 브랜치의 지금 끝
    merged: bool                # 조각이 모두 들어가 있나
    seen: str                   # 확인 값 — 시작 리비전과 조각 커밋에서 나온다
    declared: tuple[prefill.Declared, ...]
    filled: tuple[prefill.Declared, ...] = ()

    @property
    def name(self) -> str:
        return "0단계" if self.cycle.phase == TB.PREFILL else f"사이클 {self.cycle.no}"

    @property
    def result(self) -> str:
        made = f"선언 {len(self.declared)}개" if self.cycle.phase == TB.PREFILL else f"채운 함수 {len(self.filled)}개"
        return f"하위 {len(self.cycle.works)}개 · {made}"

    def _filled_text(self) -> str:
        out = [f"## {self.name} 결과 — 부모 #{self.parent} · 하위 {len(self.cycle.works)}개", "",
               f"채운 함수 {len(self.filled)}개 · 확인 값 `{self.seen}`" + (" · 이미 머지됨" if self.merged else "")]
        for path in dict.fromkeys(d.file for d in self.filled):
            out += ["", f"`{path}`", *(f"- `{d.name}`" + (f" — {d.about}" if d.about else "")
                                       for d in self.filled if d.file == path)]
        more = [d for d in self.declared if d.new]
        return "\n".join(out + (["", "새로 더한 것", "", prefill.render(more)] if more else []))

    def text(self) -> str:
        """사용자에게 보일 글."""
        if self.cycle.phase != TB.PREFILL:
            return self._filled_text()
        new = sum(d.new for d in self.declared)
        return "\n".join([f"## 0단계 선언 — 부모 #{self.parent} · 하위 {len(self.cycle.works)}개", "",
                          f"새로 만든 선언 {new}개 · 바뀐 선언 {len(self.declared) - new}개 · 확인 값 `{self.seen}`"
                          + (" · 이미 머지됨" if self.merged else ""), "", prefill.render(list(self.declared))])


def _log(stage: str, msg: str) -> None:
    print(f"[prefill] {stage} — {msg}", file=sys.stderr, flush=True)


def _git(repo, *args: str) -> str:
    try:
        return attempt._git(repo, *args)
    except attempt.GitError as e:
        raise CloseError(f"git {args[0]} 실패 — {str(e)[:200]}") from e


def _has(repo, *args: str) -> bool:
    try:
        attempt._git(repo, *args)
        return True
    except attempt.GitError:
        return False


def _files(repo, start: str, head: str, more=()) -> dict[str, str]:
    """조각이 바꾼 파일과 `more` 의 본문."""
    names = [f for f in _git(repo, "diff", "--name-only", "--no-renames", "-z", start, head).split("\0") if f]
    names = list(dict.fromkeys([*names, *more]))
    gone = [f for f in names if not _has(repo, "cat-file", "-e", f"{head}:{f}")]
    if gone:
        raise CloseError(f"조각이 파일을 지웠다 — {', '.join(gone)}")
    return {f: _git(repo, "show", f"{head}:{f}") for f in names}


def load(repo, work_id: str, *, api, rm) -> Ready:
    """큐 · 부모 일감 · 원격을 읽어 마무리할 수 있는지 본다. 못 하면 `CloseError`."""
    work, tasks = review.fetch_work(work_id, api=api)
    issue, no = int(work.get("redmine_issue_id") or 0), int(work.get("round") or 1)
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    try:
        section = work_tickets._load_parent(rm, issue, work_id)[1]
    except (work_tickets.WorkTicketError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    cycle = section.cycles[-1]
    zero = cycle.phase == TB.PREFILL
    if not zero and cycle.no < 2:
        raise CloseError(f"부모 일감 #{issue} 의 사이클 {cycle.no} 은 0단계가 아니다")
    if cycle.state not in (CB.RUNNING, CB.DONE):
        raise CloseError(f"{'0단계가' if zero else f'사이클 {cycle.no} 이'} 「{cycle.state}」다 — 마무리할 수 있는 상태가 아니다")
    now = {durable_branch(work_id, t["task_id"], no): t for t in tasks
           if int(t.get("round") or 1) == no and t.get("status") != "cancelled"}
    left = [f"{t.get('stem') or t['task_id']}({t.get('status')})" for t in now.values() if t.get("status") != "verified"]
    if left or set(now) != {w.branch for w in cycle.works}:
        raise CloseError("아직 끝나지 않은 조각이 있다 — " + (", ".join(left) or "큐의 조각과 하위 티켓이 다르다"))
    heads = {b: str((api("GET", f"/api/v1/tasks/{t['task_id']}/submission") or {}).get("head_commit") or "")
             for b, t in now.items()}
    if not all(heads.values()):
        raise CloseError("커밋을 확인하지 못한 조각이 있다 — " + ", ".join(b for b, h in heads.items() if not h))
    _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{section.main_branch}")
    tip = _git(repo, "rev-parse", "FETCH_HEAD").strip()
    for branch, head in heads.items():
        if not _has(repo, "cat-file", "-e", f"{head}^{{commit}}"):
            _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{branch}")
    merged = all(_has(repo, "merge-base", "--is-ancestor", h, tip) for h in heads.values())
    if not merged:
        if tip != cycle.start_rev:
            raise CloseError(f"메인 작업 브랜치가 티켓을 만든 뒤에 바뀌었다 — 티켓 {cycle.start_rev[:8]} · 지금 {tip[:8]}")
        for branch, head in heads.items():
            _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{branch}")
            if _git(repo, "rev-parse", "FETCH_HEAD").strip() != head:
                raise CloseError(f"{branch} 가 검사한 커밋 {head[:8]} 뒤에 바뀌었다")

    def before(path: str) -> str:
        at = f"{cycle.start_rev}:{path}"
        return _git(repo, "show", at) if _has(repo, "cat-file", "-e", at) else ""

    data = {} if zero else (api("GET", f"/api/v1/works/{work_id}") or {}).get("task_data") or {}
    declared, filled = [], []
    for branch, head in sorted(heads.items()):
        if zero:
            files = _files(repo, cycle.start_rev, head)
            bad = prefill.check(files, before)
        else:
            items = (data.get(now[branch]["task_id"]) or {}).get("items") or []
            if not items:
                raise CloseError(f"{branch} 의 작업 항목을 큐에서 읽지 못했다")
            files = _files(repo, cycle.start_rev, head, [f for it in items for f in it.get("files") or []])
            bad = prefill.unfilled(files, items, before)
        if bad:
            raise CloseError(f"{branch} 가 {'0단계' if zero else '채우기'} 검사를 통과하지 못한다 — " + " · ".join(bad[:3]))
        if not zero:
            filled += prefill.filled(files, before)
        declared += prefill.declared(files, before)
    seen = hashlib.sha256("\n".join([cycle.start_rev, *sorted(heads.values())]).encode()).hexdigest()[:12]
    return Ready(work, tuple(tasks), issue, cycle, section.main_branch, tip, merged, seen, tuple(declared), tuple(filled))


def trial(repo, r: Ready, *, build_fn=None, api=None) -> tuple[bool, str]:
    """옆의 임시 폴더에서 조각을 합쳐 검사한다 → (통과했나, 보일 문장). 원격에는 올리지 않는다."""
    got = review.advance_work(Path(repo), work_id=str(r.work["work_id"]), work=r.work, tasks=list(r.tasks),
                              build_fn=build_fn or _build_fn(repo, r), confirm=False,
                              api=api or review._default_api, logf=_log)
    if got.error:
        return False, f"합치지 못했다 — {got.error}"
    if got.build_passed is not True:
        return False, f"합친 검사가 통과하지 못했다 — {got.build_note} · 폴더 {got.tree}"
    return True, f"합친 검사 통과 — {got.build_note}"


def _close_children(r: Ready, end: str, *, rm) -> list[str]:
    """하위 티켓을 「완료」로 바꾼다 → 못 바꾼 것."""
    left = []
    for w in r.cycle.works:
        got = rm.get_issue(w.issue)
        if got.get("status") == TK.CLOSED:
            continue
        said = "" if not got.get("error") else str(got["error"])
        said = said or rm.update_issue(w.issue, status_name=TK.CLOSED, done_ratio=100,
                                       notes=f"{r.name} 머지 — `{r.branch}` {end[:12]}")
        if got.get("error") or said.startswith("[주의]"):
            left.append(f"#{w.issue}: {said[:160]}")
    return left


def merge(repo, work_id: str, *, seen: str, opinion: str, build_fn=None, api=None, rm=None) -> dict:
    """승인된 사이클을 머지하고 기록한다 → `{ok, merged, end_rev, recorded, why}`.

    `seen` 은 `show` 가 준 확인 값, `opinion` 은 사용자가 한 말이다. 이미 머지됐으면 기록만 이어서 한다.
    """
    api = api or review._default_api
    if rm is None:
        from master import redmine as rm
    out = {"ok": False, "merged": False, "end_rev": "", "recorded": False, "why": ""}

    def stop(why: str) -> dict:
        _log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    if not opinion.strip():
        return stop("사용자의 말이 비었다 — 선언을 보이고 받은 답을 적는다")
    try:
        r = load(repo, work_id, api=api, rm=rm)
        if seen != r.seen:
            return stop(f"사용자가 본 것과 조각이 다르다 (본 것 {seen or '없음'} · 지금 {r.seen}) — 선언을 다시 보이고 승인받는다")
        out.update(merged=r.merged, end_rev=r.cycle.end_rev or (r.tip if r.merged else ""))
        if not r.merged:
            _log("머지", f"{work_id} 조각 {len(r.cycle.works)}개 → {r.branch}")
            build_fn = build_fn or _build_fn(repo, r)
            got = review.advance_work(Path(repo), work_id=work_id, work=r.work, tasks=list(r.tasks), build_fn=build_fn,
                                      confirm=True, api=api, decision_note=f"{r.name} 승인 — {opinion.strip()}",
                                      logf=_log)
            if not got.pushed:
                return stop(f"머지하지 못했다 — {got.error or got.summary}")
            out.update(merged=True, end_rev=got.head)
            _log("머지", got.summary)
    except CloseError as e:
        return stop(str(e))
    if r.cycle.state != CB.DONE:
        saved = CB.save(r.parent, lambda old: CB.revise(old, state=CB.DONE, end_rev=out["end_rev"], result=r.result,
                                                        opinion=opinion.strip()), rm=rm)
        if not saved["ok"]:
            return stop(f"머지는 됐지만 부모 일감 #{r.parent} 에 적지 못했다 — {saved['why']} · 같은 명령을 다시 부르면 이어서 적는다")
    left = _close_children(r, out["end_rev"], rm=rm)
    if left:
        return stop(f"머지는 됐지만 하위 티켓을 닫지 못했다 — {' · '.join(left)} · 같은 명령을 다시 부르면 이어서 닫는다")
    _log("끝남", f"{work_id} 부모 #{r.parent} · {r.branch} {out['end_rev'][:12]} · 하위 {len(r.cycle.works)}개 닫힘")
    return {**out, "ok": True, "recorded": True, "name": r.name}


def _build_fn(repo, r: Ready):
    """프로젝트 종류에 맞는 통합 검사 — ⑦ 준비와 같은 것을 쓴다."""
    from . import followup
    project = str(r.work.get("project") or "")
    try:
        kind = followup.resolve_kind(repo, project)[0]
        return followup.build_fn_for(kind, repo=repo, project=project, base_ref=f"{REMOTE}/{r.branch}",
                                     python=sys.executable, logf=_log)
    except followup.FollowupError as e:
        raise CloseError(f"통합 검사를 정하지 못했다 — {e}") from e


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.work.prefill_close", description="티켓 작업의 사이클 마무리")
    ap.add_argument("step", choices=("show", "merge"))
    ap.add_argument("work_id")
    ap.add_argument("--repo", required=True, help="정본 체크아웃. 머지는 그 옆의 임시 폴더에서 한다")
    ap.add_argument("--seen", default="", help="show 가 준 확인 값")
    ap.add_argument("--opinion", default="", help="결과를 본 사용자의 말 그대로")
    ns = ap.parse_args(argv)
    if ns.step == "merge":
        got = merge(ns.repo, ns.work_id, seen=ns.seen, opinion=ns.opinion)
        print(f"{got['name']} 끝남 — {got['end_rev']}" if got["ok"] else f"멈췄다 — {got['why']}")
        return 0 if got["ok"] else 1
    from master import redmine
    try:
        r = load(ns.repo, ns.work_id, api=review._default_api, rm=redmine)
        print(r.text())
        if r.cycle.phase != TB.PREFILL and not r.merged:
            passed, said = trial(ns.repo, r)
            print(f"\n{said}" + ("" if passed else " · 이대로는 머지하지 않는다"))
            return 0 if passed else 1
    except CloseError as e:
        print(f"보일 수 없다 — {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
