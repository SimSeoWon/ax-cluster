"""분산작업 브랜치를 메인 브랜치에 적용한다 — 합친 결과를 검사해 보이고, 사용자가 승인하면 마감 기록까지 잇는다 (`#1439`).

    show    메인 브랜치와 옆의 임시 폴더에서 합쳐, 들어갈 티켓과 파일을 보이고 전수 검사와 Root 티켓의 실측 케이스를 돌린다
            → 모두 통과했을 때만 확인 값을 준다. 메인 브랜치와 티켓은 바꾸지 않는다. Root 의 플랜에 안 끝난 것이 있으면 함께 보인다
    apply   두 브랜치가 사용자가 본 것과 같고 플랜이 끝났을 때만 메인 브랜치에 push 한다 (`#1474`)
            → 운영 저장소를 맞추고, 마감 추적에 올려 자동 리뷰를 잇고, Root 티켓을 닫는다
            → show 가 보인 그 작업의 브랜치를 지운다(`branch_clean`, `#1498`). 다 지우지 못해도 적용한 것은 그대로다

apply 는 도중에 끊기면 같은 명령을 다시 불러 남은 것만 한다. 재기동 · 실물 시험 ·
배달은 이어서 부르는 `master.issue_wrapup` 이 한다. 실행:

    python -m master.work.main_apply show <work_id> --repo <운영 저장소>
    python -m master.work.main_apply apply <work_id> --repo <운영 저장소> --seen <확인 값> --said <입력 번호>
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import cycle_block as CB
from .. import plan_block as PB
from .. import ticket_block as TB
from .. import tickets as TK
from . import branch_clean as BC
from . import prefill_close as PC
from . import review
from .prefill_close import REMOTE, CloseError, _git, _has

try:
    from .. import case_preview as CP
    from .. import case_run
    from .. import issue_record as REC
    from ..issue_common import Log
    from . import worker_clean
except ImportError:                     # 요청자 기계에는 없다. `Master` 대신 부르는 쪽이 넣은 것을 쓴다
    CP = case_run = REC = Log = worker_clean = None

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
    mark: str                   # 그 케이스들의 해시
    main: str                   # 넣기 전의 메인 브랜치
    end: str                    # 분산작업 브랜치의 끝
    merge: str = ""             # 이미 들어갔으면 그 머지 커밋
    open: tuple = ()            # Root 의 플랜에서 안 끝난 태스크와 확인하지 않은 완료 조건

    @property
    def work_id(self) -> str:
        return str(self.work["work_id"])

    @property
    def seen(self) -> str:
        """확인 값 — 두 브랜치와 실측 케이스가 같으면 같다."""
        return hashlib.sha256("\n".join([self.main, self.end, self.mark]).encode()).hexdigest()[:12]

    @property
    def key(self) -> dict:
        """통과 기록을 찾는 열쇠."""
        return {"issue_id": self.parent, "clean": True, "main_apply": self.seen}

    @property
    def shown(self) -> str:
        """보인 기록을 찾는 열쇠."""
        return f"apply:{self.work_id}:{self.seen}"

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

    def pushed(self) -> list[str]:
        """요청자가 사이클 사이에 올린 커밋과, 그때 사용자가 한 말."""
        return [f"- 사이클 {x.after} 뒤 `{x.commit[:12]}` — {' · '.join([*x.what.splitlines(), *x.said.splitlines()])}"
                + ("" if x.state == CB.KEPT else f" — {x.state}") for x in self.section.pushes]


def _log(stage: str, msg: str) -> None:
    print(f"[main_apply] {stage} — {msg}", file=sys.stderr, flush=True)


def _merged_at(repo, main: str, end: str) -> tuple[str, str]:
    """분산작업 브랜치의 끝이 들어간 머지 커밋과 그 직전의 메인 브랜치. 아직이면 빈 값."""
    if not _has(repo, "merge-base", "--is-ancestor", end, main):
        return "", ""
    got = merge_of(_git(repo, "rev-list", "--first-parent", "--parents", main), end)
    if not got[0]:
        raise CloseError(f"분산작업 브랜치의 끝 {end[:12]} 이 메인 브랜치에 있는데 머지 커밋을 찾지 못했다 — 사람이 확인한다")
    return got


def merge_of(rows: str, end: str) -> tuple[str, str]:
    """`rev-list --first-parent --parents` 의 출력에서 `end` 를 넣은 머지 커밋과 그 직전 커밋. 없으면 빈 값."""
    for line in rows.splitlines():
        commit, *parents = line.split()
        if end in parents[1:]:
            return commit, parents[0]
    return "", ""


def load(repo, work_id: str, *, api, rm, place) -> Plan:
    """큐 · Root 티켓 · 원격을 읽는다. 적용할 수 없는 작업이면 `CloseError`."""
    work, tasks = review.fetch_work(work_id, api=api)
    issue = int(work.get("redmine_issue_id") or 0)
    if not work.get("tickets") or not issue:
        raise CloseError(f"{work_id} 는 티켓으로 도는 분산 작업이 아니다")
    try:
        parent, section = CB.load(rm, issue, work_id)
    except (CB.ParentError, TB.TicketError) as e:
        raise CloseError(str(e)) from e
    last = section.cycles[-1]
    if last.state not in CB.FINISHED or int(work.get("round") or 1) != last.no:
        raise CloseError(f"사이클 {last.no} 이 「{last.state}」이고 큐는 {work.get('round')} 다 — 모두 끝난 뒤에 적용한다")
    end = CB.end_of(section, parent.start_rev)
    if end == parent.start_rev:
        raise CloseError("머지한 사이클도 올린 커밋도 없다 — 메인 브랜치에 넣을 것이 없다")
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
    try:
        left = () if merge else tuple(PB.open_items(PB.parse(got.get("description") or "")))
    except PB.PlanError as e:
        raise CloseError(f"Root 티켓 #{issue} 의 플랜을 읽지 못했다 — {e}") from e
    cases, mark = place.cases(issue, got, bool(merge))
    return Plan(work, tuple(tasks), issue, section, got, tuple(cases), mark, before or main, end, merge, left)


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


def _leaving(repo, work_id: str, *, api, rm, place, main: str = "") -> list[str]:
    """적용하면 지울 브랜치를 보일 줄들. 이미 정리했으면 없다."""
    try:
        c = BC.load(repo, work_id, api=api, rm=rm, place=place.name, main=main)
    except CloseError as e:
        if not main:                                    # 이미 적용한 작업이다. 정리까지 끝났거나 apply 가 까닭을 알린다
            return ["", f"브랜치 정리 — {e}"]
        raise
    return ["", f"### 적용하면 지울 브랜치 {sum(not b.gone for b in c.branches)}개", "", *(b.line(c.place) for b in c.branches),
            *(["", "Root 티켓에 없어 지우지 않는 브랜치: " + ", ".join(f"`{n}`" for n in c.others)] if c.others else []), "",
            "적용하라는 말은 이 정리까지 뜻한다. 이 PC 와 워커에 남은 같은 이름의 브랜치도 지운다."]


def show(repo, work_id: str, *, api=None, rm=None, root=None, project: str = PROJECT, sweep_fn=sweep, approved=None,
         place=None) -> dict:
    """합쳐서 검사하고 보일 글을 만든다 → `{ok, seen, text}`. 통과했을 때만 `seen` 이 있다."""
    api, rm = api or review._default_api, CB.port(rm)
    place = place or Master(repo, rm, root, project, sweep_fn=sweep_fn, approved=approved)
    p = load(repo, work_id, api=api, rm=rm, place=place)
    head = f"## 메인 브랜치 적용 — Root #{p.parent}"
    if p.merge:
        PC.tell(api, str(p.work.get("project") or ""), p.parent, p.shown)
        text = [f"{head}\n\n확인 값 `{p.seen}`\n\n이미 메인 브랜치에 있다(`{p.merge[:12]}`). apply 를 부르면 남은 일만 한다",
                *_leaving(repo, work_id, api=api, rm=rm, place=place)]
        return {"ok": True, "seen": p.seen, "text": "\n".join(text)}
    place.ready(p)
    d = review.finalize_work(Path(repo), work_id=work_id, work=p.work, tasks=list(p.tasks), confirm=False, api=api,
                             logf=_log, expect=(p.main, p.end))
    if not d.ok:
        raise CloseError(f"메인 브랜치와 합치지 못했다 — {d.error}")
    try:
        cells = _git(d.tree, "diff", "--name-status", "--no-renames", "-z", p.main, "HEAD").split("\0")
        files = [f"{kind} {path}" for kind, path in zip(cells[::2], cells[1::2])]
        leaving = _leaving(repo, work_id, api=api, rm=rm, place=place, main=_git(d.tree, "rev-parse", "HEAD").strip())
        results = place.check(p, d.tree)
    finally:
        if not place.keeps:
            PC._clean(repo, d.tree)
    ok = all(r["ok"] for r in results)
    if ok:
        place.passed(p, results)
    go, left = p.tickets()
    out = [head, "", f"확인 값 `{p.seen}`" if ok else "검사가 실패해 적용할 수 없다", "", "### 들어갈 티켓", "", *go,
           *(["", "### 들어가지 않는 티켓", "", *left] if left else []),
           *(["", "### 요청자가 올린 커밋", "", *p.pushed()] if p.section.pushes else []), "", f"### 바뀌는 파일 {len(files)}개", "", *(f"- {f}" for f in files),
           *leaving, "", "### 합친 상태의 검사", "", *map(_line, results)]
    if p.open:
        out += ["", "### 플랜에서 안 끝난 것", "", *(f"- {line}" for line in p.open), "",
                "사용자에게 하나씩 묻고 답을 플랜에 적은 뒤에 적용할 수 있다. 적어도 확인 값은 그대로다."]
    for r in results:
        if not r["ok"]:
            out += ["", f"#### {r['id']} 끝부분", "", *("    " + t for t in r["tail"])]
    if ok:
        PC.tell(api, str(p.work.get("project") or ""), p.parent, p.shown)
    return {"ok": ok, "seen": p.seen if ok else "", "text": "\n".join(out + place.more(p, d.tree, ok))}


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


def recorded(root, issue: dict, parent: int, base: str, end: str) -> bool:
    """마감 추적과 티켓 닫기가 모두 끝났나."""
    from master.context_synth import issue_track
    now = issue_track.current(root, parent) or {}
    return (now.get("base"), now.get("end")) == (base, end) and issue.get("status") == TK.CLOSED


def record(root, parent: int, *, base: str, end: str, commits: list, branch: str, opinion: str, project: str, rm,
           hooks: dict) -> None:
    """워커 커밋까지 마감 추적에 올리고 Root 티켓을 닫는다."""
    problems: list[str] = []
    got = REC.finish_record(
        parent, project=project, track_root_fn=lambda: root, lroot=root, lock_held=False, base=base, end=end,
        commits=commits, branch=branch, deleted=" 이어서 한다 — 결과는 이 일감의 「브랜치 정리」에 적는다",
        register=REC.default_register, link=REC.default_link, noter=rm.update_issue,
        log=Log("apply", parent, logf=lambda line: print(line, file=sys.stderr, flush=True), tag="main_apply"),
        done=[], problems=problems, by="main_apply", structure={"text": f"사용자: {opinion}"}, **hooks)
    if not (got["registered"] and got["closed"]):
        raise CloseError("마감 기록을 끝내지 못했다 — " + " · ".join(problems))
    for line in problems:
        _log("주의", line)


class Master:
    """마스터에서 AXCluster 의 작업을 적용할 때의 검사와 마감. 요청자 기계는 같은 이름의 메서드를 가진 것을 넣는다."""

    keeps = False                       # 검사한 임시 폴더를 남기나
    name = "마스터"                     # 지운 커밋을 남기는 곳

    def __init__(self, repo, rm, root, project: str, *, sweep_fn=sweep, approved=None, hooks: dict | None = None):
        self.repo, self.rm, self.project = repo, rm, project
        self.root = root if root is not None else _twin(project)
        self.sweep_fn, self.approved, self.hooks = sweep_fn, approved or _approved, hooks

    def cases(self, issue: int, got: dict, merged: bool) -> tuple:
        """돌릴 실측 케이스와 그 해시. 없으면 적용하지 않는다."""
        body = got.get("description") or ""
        cases, why = case_run.from_body(body)
        if not why and not merged:
            why = self.approved(issue, body, got.get("journals"))
        if why:
            raise CloseError(f"Root 티켓 #{issue} 에 돌릴 수 있는 실물 시험이 없다 — {why}. 시험을 사용자와 정해 티켓에 적은 뒤 다시 한다")
        return cases, CP.cases_digest(cases)

    def ready(self, p: Plan) -> None:
        """합치기 전에 볼 것."""
        _ready(self.repo, self.root)

    def check(self, p: Plan, tree) -> list[dict]:
        """합친 폴더에서 돌린 검사의 결과."""
        _log("검사", f"{p.work_id} 전수 검사와 실측 케이스 {len(p.cases)}개 · {tree}")
        return [self.sweep_fn(tree, self.repo), *case_run.run(p.cases, cwd=tree)]

    def passed(self, p: Plan, results: list[dict]) -> None:
        """통과한 것을 적어 둔다."""
        if not CP.save(self.root, p.key, results):
            raise CloseError("검사 결과를 적지 못했다")

    def more(self, p: Plan, tree, ok: bool) -> list[str]:
        """보일 글의 뒤에 붙일 줄."""
        return []

    def allow(self, p: Plan) -> None:
        """올리기 직전에 볼 것."""
        self.ready(p)
        if not CP.match(self.root, p.key):
            raise CloseError("이 확인 값으로 통과한 검사 기록이 없다 — show 부터 다시 한다")

    def settle(self, p: Plan, opinion: str) -> bool:
        """올린 뒤의 일을 끝낸다. 할 일이 없었으면 참."""
        _sync(self.repo)
        already = recorded(self.root, p.issue, p.parent, p.main, p.merge)
        if not already:
            commits = _git(self.repo, "log", "--reverse", "--format=%H %s", f"{p.main}..{p.merge}").splitlines()
            record(self.root, p.parent, base=p.main, end=p.merge, commits=commits, branch=p.section.main_branch,
                   opinion=opinion, project=self.project, rm=self.rm,
                   hooks=_hooks(self.repo) if self.hooks is None else self.hooks)
        CP.clear(self.root, p.parent)
        return already

    def tidy(self, p: Plan) -> str:
        """이 체크아웃에 남은 브랜치를 지우고 워커 정리를 부탁한다 → 알릴 말."""
        worker_clean.ask(self.root, self.project, p.work_id, p.parent)
        return BC.local(self.repo, p.work_id) + "\n워커 PC 는 마스터가 이어서 정리하고 Root 티켓에 적는다"

    def after(self, parent: int) -> str:
        """적용한 뒤 이어서 할 일."""
        return ("이어서 인수인계서를 갱신할지 묻고 마감 명령을 부른다. 거절하면 --no-handoff 를 붙인다:\n"
                f"    AX_PROJECTS_ROOT={self.repo} .venv/bin/python -m master.issue_wrapup {parent} --project {self.project}")


def apply(repo, work_id: str, *, seen: str, said: str, api=None, rm=None, root=None, project: str = PROJECT,
          hooks: dict | None = None, approved=None, place=None) -> dict:
    """승인된 대로 적용한다 → `{ok, commit, parent, already, cleaned, why}`.

    `seen` 은 `show` 가 준 확인 값, `said` 는 그것을 본 사용자가 한 말의 입력 번호다.
    """
    out = {"ok": False, "commit": "", "parent": 0, "already": False, "cleaned": "", "why": ""}

    def stop(why: str) -> dict:
        _log("중단", f"{work_id} {why}")
        return {**out, "why": why}

    if not said:
        return stop("사용자가 한 말의 입력 번호가 없다 — 결과를 보이고 받은 답의 번호를 적는다")
    api, rm = api or review._default_api, CB.port(rm)
    place = place or Master(repo, rm, root, project, approved=approved, hooks=hooks)
    try:
        p = load(repo, work_id, api=api, rm=rm, place=place)
        out["parent"] = p.parent
        if seen != p.seen:
            return stop(f"사용자가 본 것과 다르다 (본 것 {seen or '없음'} · 지금 {p.seen}) — 다시 보이고 승인받는다")
        if p.open:
            return stop(f"Root 티켓 #{p.parent} 의 플랜에 안 끝난 것이 있다 — {' · '.join(p.open)}. 사용자에게 묻고 답을 플랜에 적은 뒤 다시 한다")
        if not p.merge:
            place.allow(p)
        opinion = " ".join(PC.heard(api, str(p.work.get("project") or ""), p.parent, said, p.shown, "apply").split())
    except CloseError as e:
        return stop(str(e))
    try:
        _push(repo, p, api=api)
        p = load(repo, work_id, api=api, rm=rm, place=place)
        out["commit"] = p.merge
        out["already"] = place.settle(p, opinion)
    except CloseError as e:
        return stop(f"{e} · {AGAIN}")
    _log("끝남", f"{work_id} Root #{p.parent} · 메인 브랜치 {p.merge[:12]}")
    cleaned = [BC.sweep(repo, work_id, opinion, api=api, rm=rm, place=place.name), place.tidy(p)]
    out["cleaned"] = "\n".join(s for s in cleaned if s)
    return {**out, "ok": True}


def main(argv=None, *, api=None, rm=None, place=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.work.main_apply", description="분산작업 브랜치를 메인 브랜치에 적용")
    ap.add_argument("step", choices=("show", "apply"))
    ap.add_argument("work_id")
    ap.add_argument("--repo", required=True, help="운영 저장소")
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--seen", default="", help="show 가 준 확인 값")
    ap.add_argument("--said", default="", help="결과를 본 사용자가 한 말의 입력 번호")
    ns = ap.parse_args(argv)
    if ns.step == "show":
        try:
            got = show(ns.repo, ns.work_id, project=ns.project, api=api, rm=rm, place=place)
        except CloseError as e:
            print(f"적용할 수 없다 — {e}")
            return 1
        print(got["text"])
        return 0 if got["ok"] else 1
    got = apply(ns.repo, ns.work_id, seen=ns.seen, said=ns.said, project=ns.project, api=api, rm=rm, place=place)
    if not got["ok"]:
        print(f"멈췄다 — {got['why']}")
        return 1
    print(f"{'이미 적용했다' if got['already'] else '적용했다'} — Root #{got['parent']} · 메인 브랜치 {got['commit'][:12]}\n"
          + "\n".join(filter(None, [got["cleaned"], (place or Master(ns.repo, rm, "", ns.project)).after(got["parent"])])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
