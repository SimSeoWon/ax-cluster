"""메인 브랜치에 적용한 티켓 작업의 브랜치를 워커 PC 에서 지운다 (`#1498`).

적용한 자리가 `ask` 로 할 일을 트윈의 `worker_clean.json` 에 적고, 파견 서비스가 `run` 으로 SSH 를 걸어 지운다. 신호를
받아 바로 한 번 하고, 꺼져 있어 닿지 못한 PC 는 10분 타이머(`autodispatch --drain --catchup`)가 이어서 한다. 결과는 Root
티켓에 노트로 남긴다. 마운트된 프로젝트만 한다. 워커에 상주하는 것은 없다.

원격 브랜치 정리(`branch_clean`)가 Root 티켓에 적힌 뒤에만 시작한다. 지우는 것은 그 작업의 로컬 브랜치와 추적 참조 중에서
메인 브랜치에 들어 있거나, Root 티켓의 보관 기록에 브랜치와 커밋이 함께 적힌 것뿐이다(`#1510`). 다른 작업 폴더가 쓰는 것과
나머지는 남기고 까닭을 적는다.
"""
from __future__ import annotations

import fcntl
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import cycle_block as CB
from .. import json_state as JS
from .. import ticket_block as TB
from ..client import bundle
from .cleanup import _git, fmt_arg

STATE, LOCK, RUNNING = "worker_clean.json", ".worker_clean.lock", ".worker_clean.run.lock"
MAIN = "main"
_ROW = re.compile(r"(refs/\S+):([0-9a-f]{40})")
_KEPT_LINE = re.compile(r"메인 브랜치에 없는 커밋 \d+개는 \S.*?에 보관했다: (.+)")     # `branch_clean._remove` 가 적는 줄
_KEPT = re.compile(r"(\S+) ([0-9a-f]{40})")


def _log(msg: str) -> None:
    print(f"[worker_clean] {msg}", flush=True)


def _load(root) -> dict:
    import json
    p = Path(root) / STATE
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _change(root, change) -> None:
    """장부를 잠그고 고친다."""
    with JS.locked(root, LOCK):
        data = _load(root)
        change(data)
        JS.write_json(Path(root) / STATE, data)


def _live(root, project: str) -> bool:
    """운영 중인 프로젝트의 자리인가. 시험이 운영 파견 서비스를 깨우지 않게 한다."""
    from ..context_search.paths import resolve
    try:
        twin = Path(resolve(project).root).resolve()
    except Exception:                                        # noqa: BLE001 — 등록되지 않은 프로젝트다
        return False
    return twin == Path(root).resolve() and twin.parent == Path(__file__).resolve().parents[2]


def ask(root, project: str, work_id: str, issue: int) -> None:
    """워커를 정리해 달라고 적고 파견 서비스를 깨운다. 이미 끝낸 작업이면 아무것도 하지 않는다.

    적용은 끝난 뒤라 예외를 내지 않는다.
    """
    def add(data: dict) -> None:
        data.setdefault(work_id, {"issue": issue, "done": [], "told": [], "finished": False})
    try:
        _change(root, add)
        if not _load(root)[work_id]["finished"] and _live(root, project):
            from .autodispatch import note_trigger
            note_trigger(work_id, project, ref="worker-clean")
    except (OSError, ValueError) as e:
        _log(f"[주의] {project}/{work_id} 정리할 일을 적지 못했다 — {type(e).__name__}: {e}")


def kept_in(cleaned: str) -> set[tuple[str, str]]:
    """Root 티켓의 정리 기록에서 보관한 (브랜치, 커밋)을 읽는다 (`#1510`).

    보관 기록은 늘 마지막 줄이다. 그 앞의 줄에는 승인한 사용자의 말이 있어 읽지 않는다.
    """
    line = _KEPT_LINE.fullmatch((cleaned.splitlines() or [""])[-1])
    rows = [_KEPT.fullmatch(part) for part in line[1].split(", ")] if line else []
    return {(m[1], m[2]) for m in rows if m}


@dataclass
class Result:
    """워커 한 대의 결과. `error` 가 있으면 다음 차례에 다시 한다."""

    host: str
    deleted: int = 0
    kept: list[str] = field(default_factory=list)
    error: str = ""

    def line(self) -> str:
        return f"- {self.host}: {self.deleted}개 지움" + (f" · 남긴 것: {', '.join(self.kept)}" if self.kept else "")


def hosts(project: str) -> list[bundle.HostFacts]:
    """이 프로젝트의 워커들. 켜져 있지 않으면 `os` 가 비어 있다."""
    out = []
    for host, user, path, driven, role, _dispatch in bundle.workshops(project):
        if role != "worker" or driven != "ssh":
            continue
        f = bundle.HostFacts(host=host, user=user, path=path, driven=driven, role=role)
        _rc, said = bundle._ssh(host, user, "uname -s 2>/dev/null || ver")
        f.os = "windows" if "Windows" in said or "Microsoft" in said else "linux" if "Linux" in said else ""
        out.append(f)
    return out


def clean(facts, work_id: str, kept_at: set[tuple[str, str]], *, runner=None) -> Result:
    """워커 한 대를 정리한다. `kept_at` 은 다른 곳에 보관한 (브랜치, 커밋)들이다."""
    out = Result(facts.host)

    def git(args: str) -> str:
        rc, said = _git(facts, args, runner=runner)
        if rc != 0:
            raise RuntimeError(f"git {args.split()[0]} 실패({rc}) — {said.strip()[-160:]}")
        return said.strip()

    if not facts.os:
        out.error = "닿지 못했다"
        return out
    heads, tracking = f"refs/heads/task/{work_id}/", f"refs/remotes/origin/task/{work_id}/"
    try:
        git("fetch -q --prune origin")
        there = {ln.split()[1] for ln in git(f"ls-remote --heads origin {heads}*").splitlines() if len(ln.split()) == 2}
        now = git("branch --show-current")
        if f"refs/heads/{now}".startswith(heads):
            if git("status --porcelain -uno"):
                out.kept.append(f"{now}(체크아웃 중이고 커밋하지 않은 변경이 있다)")
            else:
                git(f"checkout -q {MAIN}")
                now = MAIN
        trees = git("worktree list --porcelain").splitlines()
        used = {ln.removeprefix("branch ").strip() for ln in trees if ln.startswith("branch ")}
        rows = _ROW.findall(git(f"for-each-ref {fmt_arg(facts, '%(refname):%(objectname)')} {heads} {tracking}"))
        for ref, tip in rows:
            name = ref.removeprefix("refs/heads/").removeprefix("refs/remotes/")
            if name == now:
                continue
            if ref in used:
                out.kept.append(f"{name}(다른 작업 폴더가 쓰고 있다)")
                continue
            if ref.startswith(tracking) and ref.replace(tracking, heads) in there:
                out.kept.append(f"{name}(원격에 아직 있다)")
                continue
            kept = (name.removeprefix("origin/"), tip) in kept_at
            if not kept and _git(facts, f"merge-base --is-ancestor {tip} origin/{MAIN}", runner=runner)[0] != 0:
                out.kept.append(f"{name}(메인 브랜치에도 보관한 곳에도 없는 커밋 {tip[:12]})")
                continue
            git(f"update-ref -d {ref} {tip}")
            out.deleted += 1
            _log(f"{facts.host} {ref} {tip} 삭제")
    except RuntimeError as e:
        out.error = str(e)
    return out


def _one(root, project: str, work_id: str, item: dict, *, rm, facts, runner) -> bool:
    """작업 하나를 정리한다 → 모두 끝났나."""
    try:
        section = CB.load(rm, int(item["issue"]), work_id)[1]
    except (CB.ParentError, TB.TicketError) as e:
        _log(f"[주의] {project}/{work_id} Root 티켓을 읽지 못했다 — {e}")
        return False
    if not section.cleaned:
        _log(f"{project}/{work_id} 원격 브랜치 정리를 기다린다")
        return False
    kept_at = kept_in(section.cleaned)
    got = [clean(f, work_id, kept_at, runner=runner) for f in facts() if f.host not in item["done"]]
    fresh, left = [r for r in got if not r.error], [r for r in got if r.error]
    for r in left:
        _log(f"[주의] {project}/{work_id} {r.host} — {r.error}. 10분 타이머가 이어서 한다")
    lines = [r.line() for r in fresh] + [f"- {r.host}: {r.error} — 다음 차례에 이어서 한다" for r in left if r.host not in item["told"]]
    if lines:
        said = rm.update_issue(int(item["issue"]), notes="\n".join(["워커 PC 의 작업 브랜치 정리", "", *lines]))
        if said.startswith("[주의]"):
            _log(f"{project}/{work_id} 노트를 남기지 못했다 — {said[:200]}")
            return False                                     # 지운 것은 다시 봐도 0개다. 노트는 다음 차례에 남긴다

    def done(data: dict) -> None:
        data[work_id].update(done=[*item["done"], *(r.host for r in fresh)], told=[r.host for r in left], finished=not left)
    _change(root, done)
    _log(f"{project}/{work_id} 끝낸 워커 {len(fresh)} · 남은 워커 {len(left)}")
    return not left


def run(paths=None, *, rm=None, facts=None, runner=None) -> dict:
    """적어 둔 일을 한다 → `{finished, left}`. 다른 실행이 하고 있으면 그냥 끝낸다."""
    from ..context_search.paths import resolve
    paths = paths or resolve("")
    todo = {w: i for w, i in _load(paths.root).items() if not i["finished"]}
    out = {"finished": 0, "left": 0}
    if not todo:
        return out
    with open(Path(paths.root) / RUNNING, "a+", encoding="utf-8") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            _log(f"{paths.name} 다른 실행이 정리하고 있다")
            return out
        for work_id, item in todo.items():
            ok = _one(paths.root, paths.name, work_id, item, rm=CB.port(rm), runner=runner,
                      facts=facts or (lambda: hosts(paths.name)))
            out["finished" if ok else "left"] += 1
    return out
