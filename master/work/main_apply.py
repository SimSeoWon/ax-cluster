"""분산작업 브랜치를 메인 브랜치에 적용한다 — 합친 결과를 검사해 보이고, 사용자가 승인하면 마감 기록까지 잇는다 (`#1439`).

    show    메인 브랜치와 옆의 임시 폴더에서 합쳐, 들어갈 티켓과 파일을 보이고 전수 검사와 Root 티켓의 실측 케이스를 돌린다
            → 모두 통과했을 때만 확인 값을 준다. 메인 브랜치와 티켓은 바꾸지 않는다
    apply   두 브랜치가 사용자가 본 것과 같을 때만 메인 브랜치에 push 한다
            → 운영 저장소를 맞추고, 마감 추적에 올려 자동 리뷰를 잇고, Root 티켓을 닫는다

apply 는 도중에 끊기면 같은 명령을 다시 불러 남은 것만 한다. 원격 브랜치는 지우지 않는다(`branch_clean`). 재기동 · 실물 시험 ·
배달은 이어서 부르는 `master.issue_wrapup` 이 한다. 실행:

    python -m master.work.main_apply show <work_id> --repo <운영 저장소>
    python -m master.work.main_apply apply <work_id> --repo <운영 저장소> --seen <확인 값> --opinion "<사용자의 말>"
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from master import case_preview as CP
from master import case_run
from master import cycle_block as CB
from master import issue_record as REC
from master import ticket_block as TB
from master import tickets as TK
from master.issue_common import Log

from . import prefill_close as PC
from . import review, work_tickets
from .prefill_close import REMOTE, CloseError, _git, _has

PROJECT = "AXCluster"
AGAIN = "같은 명령을 다시 부르면 이어서 한다"
SWEEP_TIMEOUT = 3600


@dataclass(frozen=True)
class Plan:
    """메인 브랜치에 넣을 분산작업 하나."""

    work: dict
    tasks: tuple
    parent: int
    section: CB.Section
    issue: dict                 # Root 티켓
    cases: tuple                # Root 티켓의 실측 케이스
    main: str                   # 넣기 전의 메인 브랜치
    end: str                    # 분산작업 브랜치의 끝
    merge: str = ""             # 이미 들어갔으면 그 머지 커밋

    @property
    def work_id(self) -> str:
        return str(self.work["work_id"])

    @property
    def seen(self) -> str:
        """확인 값 — 두 브랜치와 실측 케이스가 같으면 같다."""
        return hashlib.sha256("\n".join([self.main, self.end, CP.cases_digest(self.cases)]).encode()).hexdigest()[:12]

    @property
    def key(self) -> dict:
        """통과 기록을 찾는 열쇠."""
        return {"issue_id": self.parent, "clean": True, "main_apply": self.seen}

    def tickets(self) -> tuple[list[str], list[str]]:
        """들어갈 티켓과, 버리거나 되돌려 들어가지 않는 티켓."""
        go, out = [], []
        for c in self.section.cycles:
            for w in c.works:
                dropped = w.result.startswith(PC.DROPPED)
                line = f"- 사이클 {c.no} #{w.issue} `{w.branch}`"
                if c.state == CB.DONE and not dropped:
                    go.append(line)
                else:
                    out.append(f"{line} — {w.result if dropped else c.state}")
        return go, out


def _log(stage: str, msg: str) -> None:
    print(f"[main_apply] {stage} — {msg}", file=sys.stderr, flush=True)


def _merged_at(repo, main: str, end: str) -> tuple[str, str]:
    """분산작업 브랜치의 끝이 들어간 머지 커밋과 그 직전의 메인 브랜치. 아직이면 빈 값."""
    if not _has(repo, "merge-base", "--is-ancestor", end, main):
        return "", ""
    for line in _git(repo, "rev-list", "--first-parent", "--parents", main).splitlines():
        commit, *parents = line.split()
        if end in parents[1:]:
            return commit, parents[0]
    raise CloseError(f"분산작업 브랜치의 끝 {end[:12]} 이 메인 브랜치에 있는데 머지 커밋을 찾지 못했다 — 사람이 확인한다")


def load(repo, work_id: str, *, api, rm, approved=None) -> Plan:
    """큐 · Root 티켓 · 원격을 읽는다. 적용할 수 없는 작업이면 `CloseError`."""
    work, tasks = review.fetch_work(work_id, api=api)
    issue = int(work.get("redmine_issue_id") or 0)
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    try:
        parent, section = work_tickets._load_parent(rm, issue, work_id)
    except (work_tickets.WorkTicketError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    last = section.cycles[-1]
    if last.state not in CB.FINISHED or int(work.get("round") or 1) != last.no:
        raise CloseError(f"사이클 {last.no} 이 「{last.state}」이고 큐는 {work.get('round')} 다 — 모두 끝난 뒤에 적용한다")
    end = CB.end_of(section, parent.start_rev)
    if end == parent.start_rev:
        raise CloseError("머지한 사이클이 없다 — 메인 브랜치에 넣을 것이 없다")
    _git(repo, "fetch", "-q", REMOTE, f"+refs/heads/{review.BASE_BRANCH}:refs/remotes/{REMOTE}/{review.BASE_BRANCH}")
    main = _git(repo, "rev-parse", f"{REMOTE}/{review.BASE_BRANCH}").strip()
    if not _has(repo, "cat-file", "-e", f"{end}^{{commit}}"):
        _git(repo, "fetch", "-q", REMOTE, f"refs/heads/{section.main_branch}")
    merge, before = _merged_at(repo, main, end)
    if not merge:
        tip = PC._tip(repo, section.main_branch)
        if tip != end:
            raise CloseError(f"분산작업 브랜치가 마지막 사이클 뒤에 바뀌었다 — 끝 {end[:12]} · 지금 {tip[:12] or '없음'}")
    got = rm.get_issue(issue)
    body = got.get("description") or ""
    cases, why = case_run.from_body(body)
    if not why and not merge:
        why = (approved or _approved)(issue, body, got.get("journals"))
    if why:
        raise CloseError(f"Root 티켓 #{issue} 에 돌릴 수 있는 실물 시험이 없다 — {why}. 시험을 사용자와 정해 티켓에 적은 뒤 다시 한다")
    return Plan(work, tuple(tasks), issue, section, got, tuple(cases), before or main, end, merge)


def _approved(issue: int, body: str, journals) -> str:
    return case_run.spec_approval(issue, body, journals, ledger_auto=True)


def _ready(repo, root) -> None:
    """메인 브랜치를 옮겨도 되는 때인가. 아니면 `CloseError`."""
    from master import issue_lock
    busy = issue_lock.current(root)
    if busy:
        raise CloseError(f"#{busy['issue_id']} 일감이 진행 중이다 — 마치거나 보류한 뒤 다시 한다")
    _on_main(repo)
    head, main = (_git(repo, "rev-parse", r).strip() for r in ("HEAD", f"{REMOTE}/{review.BASE_BRANCH}"))
    if head != main:
        raise CloseError(f"운영 저장소 {head[:12]} 가 메인 브랜치 {main[:12]} 와 다르다 — 먼저 맞춘다")


def _on_main(repo) -> None:
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch != review.BASE_BRANCH:
        raise CloseError(f"운영 저장소가 {review.BASE_BRANCH} 에 있지 않다 — 지금 {branch}")
    dirty = _git(repo, "status", "--porcelain").splitlines()
    if dirty:
        raise CloseError(f"운영 저장소가 깨끗하지 않다 — {len(dirty)}개: {', '.join(d.strip() for d in dirty[:5])}")


def _twin(project: str) -> Path:
    from master import issue_lock
    return issue_lock.default_root(project)


def sweep(tree, repo) -> dict:
    """합친 폴더에서 전수 검사를 돌린 결과 한 줄."""
    cmd = [sys.executable, "-B", "-m", "master.sweep"]
    try:
        r = subprocess.run(cmd, cwd=tree, env={**os.environ, "AX_PROJECTS_ROOT": str(repo)}, capture_output=True,
                           text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=SWEEP_TIMEOUT)
        rc, said = r.returncode, (r.stdout + r.stderr).rstrip().splitlines()
    except subprocess.TimeoutExpired:
        rc, said = None, [f"시간 초과({SWEEP_TIMEOUT}초)"]
    return {"id": "전수 검사", "level": "통합", "command": "python -m master.sweep", "expect": "rc=0", "rc": rc,
            "ok": rc == 0, "tail": said[-case_run.TAIL:]}


def _line(r: dict) -> str:
    last = (r["tail"] or [""])[-1][:200]
    return f"- {r['id']} [{r['level']}] {'통과' if r['ok'] else '실패'} — {last}"


def show(repo, work_id: str, *, api=None, rm=None, root=None, project: str = PROJECT, sweep_fn=sweep, approved=None) -> dict:
    """합쳐서 검사하고 보일 글을 만든다 → `{ok, seen, text}`. 통과했을 때만 `seen` 이 있다."""
    api, rm, root = _defaults(api, rm, root, project)
    p = load(repo, work_id, api=api, rm=rm, approved=approved)
    head = f"## 메인 브랜치 적용 — Root #{p.parent}"
    if p.merge:
        return {"ok": True, "seen": p.seen, "text": f"{head}\n\n확인 값 `{p.seen}`\n\n이미 메인 브랜치에 있다(`{p.merge[:12]}`). "
                                                    "apply 를 부르면 남은 일만 한다"}
    _ready(repo, root)
    d = review.finalize_work(Path(repo), work_id=work_id, work=p.work, tasks=list(p.tasks), confirm=False, api=api,
                             logf=_log, expect=(p.main, p.end))
    if not d.ok:
        raise CloseError(f"메인 브랜치와 합치지 못했다 — {d.error}")
    try:
        cells = _git(d.tree, "diff", "--name-status", "--no-renames", "-z", p.main, "HEAD").split("\0")
        files = [f"{kind} {path}" for kind, path in zip(cells[::2], cells[1::2])]
        _log("검사", f"{work_id} 전수 검사와 실측 케이스 {len(p.cases)}개 · {d.tree}")
        results = [sweep_fn(d.tree, repo), *case_run.run(p.cases, cwd=d.tree)]
    finally:
        PC._clean(repo, d.tree)
    ok = all(r["ok"] for r in results)
    if ok and not CP.save(root, p.key, results):
        raise CloseError("검사 결과를 적지 못했다")
    go, left = p.tickets()
    out = [head, "", f"확인 값 `{p.seen}`" if ok else "검사가 실패해 적용할 수 없다", "", "### 들어갈 티켓", "", *go,
           *(["", "### 들어가지 않는 티켓", "", *left] if left else []), "", f"### 바뀌는 파일 {len(files)}개", "", *(f"- {f}" for f in files),
           "", "### 합친 상태의 검사", "", *map(_line, results)]
    for r in results:
        if not r["ok"]:
            out += ["", f"#### {r['id']} 끝부분", "", *("    " + t for t in r["tail"])]
    return {"ok": ok, "seen": p.seen if ok else "", "text": "\n".join(out)}


def _defaults(api, rm, root, project: str) -> tuple:
    if rm is None:
        from master import redmine as rm
    return api or review._default_api, rm, root if root is not None else _twin(project)


def _hooks(repo) -> dict:
    """보통 일감의 마감이 부르는 것과 같은 뒤처리."""
    from master import issue_flow
    return {"map_hook": issue_flow._default_map_hook, "health_hook": REC.default_health_hook,
            "fixes_hook": issue_flow._default_fixes_hook(repo)}


def _push(repo, p: Plan, *, api) -> None:
    """메인 브랜치에 넣고 큐를 바꾼다. 이미 들어갔으면 큐만 바꾼다."""
    if p.merge and p.work.get("merge_status") == "merged":
        return
    d = review.finalize_work(Path(repo), work_id=p.work_id, work=p.work, tasks=list(p.tasks), reviewer="사용자", confirm=True,
                             api=api, logf=_log, expect=() if p.merge else (p.main, p.end))
    if not d.ok:
        raise CloseError(d.error)


def _sync(repo) -> None:
    """운영 저장소를 메인 브랜치로 앞으로만 옮긴다."""
    _on_main(repo)
    _git(repo, "merge", "-q", "--ff-only", f"{REMOTE}/{review.BASE_BRANCH}")
    _log("운영", f"{repo} → {_git(repo, 'rev-parse', 'HEAD').strip()[:12]}")


def _recorded(root, p: Plan) -> bool:
    """마감 추적과 티켓 닫기가 모두 끝났나."""
    from master.context_synth import issue_track
    now = issue_track.current(root, p.parent) or {}
    return (now.get("base"), now.get("end")) == (p.main, p.merge) and p.issue.get("status") == TK.CLOSED


def _record(repo, root, p: Plan, *, opinion: str, project: str, rm, hooks: dict) -> None:
    """워커 커밋까지 마감 추적에 올리고 Root 티켓을 닫는다."""
    commits = _git(repo, "log", "--reverse", "--format=%H %s", f"{p.main}..{p.merge}").splitlines()
    problems: list[str] = []
    got = REC.finish_record(
        p.parent, project=project, track_root_fn=lambda: root, lroot=root, lock_held=False, base=p.main, end=p.merge,
        commits=commits, branch=p.section.main_branch, deleted=" 안 함 — 원격 브랜치는 정리를 시킬 때 한 번에 지운다",
        register=REC.default_register, link=REC.default_link, noter=rm.update_issue,
        log=Log("apply", p.parent, logf=lambda line: print(line, file=sys.stderr, flush=True), tag="main_apply"),
        done=[], problems=problems, by="main_apply", structure={"text": f"사용자: {opinion}"}, **hooks)
    if not (got["registered"] and got["closed"]):
        raise CloseError("마감 기록을 끝내지 못했다 — " + " · ".join(problems))
    for line in problems:
        _log("주의", line)


def apply(repo, work_id: str, *, seen: str, opinion: str, api=None, rm=None, root=None, project: str = PROJECT,
          hooks: dict | None = None, approved=None) -> dict:
    """승인된 대로 적용한다 → `{ok, commit, parent, already, why}`.

    `seen` 은 `show` 가 준 확인 값, `opinion` 은 사용자가 한 말이다.
    """
    out = {"ok": False, "commit": "", "parent": 0, "already": False, "why": ""}
    opinion = " ".join(opinion.split())

    def stop(why: str) -> dict:
        _log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    if not opinion:
        return stop("사용자의 말이 비었다 — 결과를 보이고 받은 답을 적는다")
    api, rm, root = _defaults(api, rm, root, project)
    try:
        p = load(repo, work_id, api=api, rm=rm, approved=approved)
        out["parent"] = p.parent
        if seen != p.seen:
            return stop(f"사용자가 본 것과 다르다 (본 것 {seen or '없음'} · 지금 {p.seen}) — 다시 보이고 승인받는다")
        if not p.merge:
            _ready(repo, root)
            if not CP.match(root, p.key):
                return stop("이 확인 값으로 통과한 검사 기록이 없다 — show 부터 다시 한다")
    except CloseError as e:
        return stop(str(e))
    try:
        _push(repo, p, api=api)
        p = load(repo, work_id, api=api, rm=rm, approved=approved)
        out["commit"] = p.merge
        _sync(repo)
        out["already"] = _recorded(root, p)
        if not out["already"]:
            _record(repo, root, p, opinion=opinion, project=project, rm=rm, hooks=_hooks(repo) if hooks is None else hooks)
    except CloseError as e:
        return stop(f"{e} · {AGAIN}")
    CP.clear(root, p.parent)
    _log("끝남", f"{work_id} Root #{p.parent} · 메인 브랜치 {p.merge[:12]}")
    return {**out, "ok": True}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.work.main_apply", description="분산작업 브랜치를 메인 브랜치에 적용")
    ap.add_argument("step", choices=("show", "apply"))
    ap.add_argument("work_id")
    ap.add_argument("--repo", required=True, help="운영 저장소")
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--seen", default="", help="show 가 준 확인 값")
    ap.add_argument("--opinion", default="", help="결과를 본 사용자의 말 그대로")
    ns = ap.parse_args(argv)
    if ns.step == "show":
        try:
            got = show(ns.repo, ns.work_id, project=ns.project)
        except CloseError as e:
            print(f"적용할 수 없다 — {e}")
            return 1
        print(got["text"])
        return 0 if got["ok"] else 1
    got = apply(ns.repo, ns.work_id, seen=ns.seen, opinion=ns.opinion, project=ns.project)
    if not got["ok"]:
        print(f"멈췄다 — {got['why']}")
        return 1
    print(f"{'이미 적용했다' if got['already'] else '적용했다'} — Root #{got['parent']} · 메인 브랜치 {got['commit'][:12]}\n"
          "이어서 인수인계서를 갱신할지 묻고 마감 명령을 부른다. 거절하면 --no-handoff 를 붙인다:\n"
          f"    AX_PROJECTS_ROOT={ns.repo} .venv/bin/python -m master.issue_wrapup {got['parent']} --project {ns.project}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
