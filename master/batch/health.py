"""주말 건강도 검사 — 일감 마감 때 쌓은 주간 목록(`#1137`).

- 일감 마감(마감 추적 등록 성공)이 그 커밋 범위를 트윈 루트 `health_week.json` 에 적는다(`add_range`).
  범위는 배치가 마스터 저장소에서 파일 목록으로 푼다 — 마감 쪽에는 git 을 부르지 않는다.
- 토요일 첫 회차가 기준선(그 시각)을 적고 기준선 전에 들어온 파일만 검사한다. 검사한 파일과 이미 같은 내용으로
  검사된 파일은 목록에서 지운다. 못 끝낸 것은 남아 다음 토요일에 이어 가고, 기준선 뒤에 들어온 것은 다음 주 몫이다.
- 그 주 기준선 전 파일을 다 끝내면 `last_checked` 에 그 날짜를 적고 그 주에는 다시 돌지 않는다.
- 일감을 거치지 않은 커밋은 대상이 아니다. 목록이 비면 검사 0 — 전체 검사로 대신하지 않는다.
- AXCluster의 주간 배치는 Python 파일을 LLM 없이 정적 선별한다.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import tempfile
import time

from .. import health_check, health_common
from ..context_search.paths import ProjectPaths

LEDGER = "health_week.json"
FILES_PER_RUN = 3
CALLS_PER_RUN = 6
SECONDS_PER_RUN = 600
SECONDS_PER_CALL = 90
HOLD_AFTER = 24          # #1303 — 못 푼 범위를 이만큼(평일 매시간 ≈ 하루) 실패하면 재시도에서 빼 held 로 보류


def log(msg: str) -> None:
    health_common.log(f"[주간] {msg}")


def _now(now: datetime | None = None) -> datetime:
    from . import gates
    return gates.health_time(now)


def empty() -> dict:
    return {"version": 1, "week": "", "baseline": "", "last_checked": "", "ranges": [], "files": {}, "held": []}


def read_ledger(root: Path) -> dict:
    path = Path(root) / LEDGER
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty()
    if not isinstance(data, dict) or data.get("version") != 1:   # R633-1 — 객체 아닌 장부도 형식 오류
        raise ValueError(f"지원하지 않는 주간 목록 형식: {path}")
    return {**empty(), **data}


def save_ledger(root: Path, data: dict) -> None:
    path = Path(root) / LEDGER
    fd, tmp = tempfile.mkstemp(prefix=".health_week-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=1)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@contextmanager
def ledger_lock(root: Path):
    """목록 읽기·쓰기 잠금 — 짧게만 잡는다(마감이 기다린다)."""
    with (Path(root) / ".health_week.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextmanager
def run_lock(root: Path):
    """검사 회차는 하나만 — 겹치면 바로 실패한다."""
    with (Path(root) / ".health_week_run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def add_range(root: Path, *, issue: int, base: str, end: str, now: datetime | None = None) -> dict:
    """일감 마감 훅 — 그 범위를 목록에 적는다. 같은 일감·같은 범위면 시각만 새로 한다."""
    at = _now(now).isoformat(timespec="seconds")
    with ledger_lock(root):
        data = read_ledger(root)
        ranges = [r for r in data["ranges"] if (r["issue"], r["base"], r["end"]) != (int(issue), base, end)]
        ranges.append({"issue": int(issue), "base": base, "end": end, "at": at})
        data["ranges"] = ranges
        save_ledger(root, data)
    log(f"#{issue} 범위 {base[:12]}..{end[:12]} 수집 · 풀지 않은 범위 {len(ranges)}")
    return {"ok": True, "ranges": len(ranges)}


def expand(paths: ProjectPaths, data: dict, *, git=health_common._git) -> bool:
    """쌓인 범위를 검사 대상 파일로 푼다. 저장소에 아직 없는 범위는 남긴다. 바뀌었으면 참.

    `#1303` R673-3 — 못 푼 범위는 실패 횟수(`fails`)를 세고 첫 실패만 경고한다. `HOLD_AFTER` 를 넘으면
    재시도 목록에서 빼 `held` 로 옮긴다(지우지 않는다 · [중요] 한 번).
    """
    left, changed = [], False
    for r in data["ranges"]:
        try:
            names = git(paths.repo, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=d",
                        r["base"], r["end"]).split("\0")
        except health_common.HealthError as e:
            r["fails"] = r.get("fails", 0) + 1
            changed = True
            where = f"#{r['issue']} 범위 {r['base'][:12]}..{r['end'][:12]}"
            if r["fails"] > HOLD_AFTER:
                data.setdefault("held", []).append(r)
                log(f"[중요] {where} 를 {r['fails']}회 풀지 못해 보류(held)로 옮겼다 — 지우지 않는다 · {e}")
            else:
                if r["fails"] == 1:
                    log(f"[주의] {where} 를 아직 풀지 못했다 — {e}")
                left.append(r)
            continue
        changed = True
        for name in names:
            if name and health_common.in_scope(paths, name):
                t = health_common.target_of(name)
                cur = data["files"].get(t)
                if cur is None or cur["at"] < r["at"]:
                    data["files"][t] = {"at": r["at"], "issue": r["issue"]}
    data["ranges"] = left
    return changed


def due(data: dict, cutoff: str) -> list[str]:
    """기준선 전에 들어온 파일 — 실패 횟수가 적은 것부터, 같으면 들어온 순서대로.

    `#1298` R673-1·R674-1 — 실패한 파일이 회차 상한의 앞자리를 계속 차지하지 않게 뒤로 민다(버리지 않는다).
    실패 횟수(`fails`)가 없는 옛 항목은 0 이다.
    """
    files = data["files"]
    return sorted((t for t, f in files.items() if f["at"] < cutoff),
                  key=lambda t: (files[t].get("fails", 0), files[t]["at"], t))


def _python_due(data: dict, cutoff: str) -> list[str]:
    return [name for name in due(data, cutoff) if name.endswith(".py")]


def screening_input(paths: ProjectPaths, *, now: datetime | None = None,
                    git=health_common._git) -> tuple[str, list[str]]:
    """Read the weekly Python targets without consuming or updating the ledger."""
    now = _now(now)
    data = read_ledger(paths.root)
    expand(paths, data, git=git)
    cutoff = data["baseline"] if data["week"] == now.date().isoformat() else now.isoformat(timespec="seconds")
    revision = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    # R789-1 — HEAD 에서 지운 파일은 대상이 아니다(배치 execute 의 gone 과 같은 기준 · 장부는 그대로)
    tree = set(git(paths.repo, "ls-tree", "-rz", "--name-only", revision).split("\0"))
    return revision, [t for t in _python_due(data, cutoff) if t in tree]


def week_done(root: Path, now: datetime | None = None) -> bool:
    try:
        return read_ledger(root)["last_checked"] == _now(now).date().isoformat()
    except (OSError, ValueError):
        return False


def _key(r: dict) -> tuple:
    return (r["issue"], r["base"], r["end"])


def resolve_ranges(paths: ProjectPaths, *, git=health_common._git) -> dict:
    """쌓인 범위를 풀어 장부에 반영하고 그 장부를 돌려준다 (`#1303` R673-4).

    잠금 안에서는 장부를 읽고 합쳐 저장만 한다 — git 은 잠금 밖에서 돈다. 그 사이 마감 훅(`add_range`)이
    넣은 범위·파일은 병합 때 그대로 남는다.
    """
    root = paths.root
    with ledger_lock(root):
        data = read_ledger(root)
    if not data["ranges"]:
        return data
    work = {"ranges": [dict(r) for r in data["ranges"]], "files": {}, "held": []}
    if not expand(paths, work, git=git):
        return data
    taken = {_key(r) for r in data["ranges"]}
    with ledger_lock(root):
        data = read_ledger(root)
        data["ranges"] = [r for r in data["ranges"] if _key(r) not in taken] + work["ranges"]
        data["held"] = data.get("held", []) + work["held"]
        for t, f in work["files"].items():
            cur = data["files"].get(t)
            if cur is None or cur["at"] < f["at"]:
                data["files"][t] = f
        save_ledger(root, data)
    return data


def count_input(paths: ProjectPaths, *, now: datetime | None = None, git=health_common._git) -> int:
    """검사할 파일 수. 평일에도 매시간 불리므로 쌓인 범위를 여기서 푼다(LLM 0)."""
    now = _now(now)
    data = resolve_ranges(paths, git=git)
    cutoff = data["baseline"] if data["week"] == now.date().isoformat() else now.isoformat(timespec="seconds")
    pending = _python_due if paths.name == health_check.STATIC_PROJECT else due
    return len(pending(data, cutoff))


def execute_local(paths: ProjectPaths) -> dict:
    if paths.name == health_check.STATIC_PROJECT:
        return execute(paths)

    from .. import layer2_verify

    deadline = time.monotonic() + SECONDS_PER_RUN
    with tempfile.TemporaryDirectory(prefix="ax-weekly-health-") as workdir:
        def codex(prompt):
            timeout = min(SECONDS_PER_CALL, max(1, int(deadline - time.monotonic())))
            body, _, why = layer2_verify.call_codex_why(prompt, workdir=workdir, timeout=timeout)
            return body, why

        def claude(prompt):
            # `#1135` — codex 한도 소진 뒤에만 열린다(llm_policy). workdir 면 도구가 Read·Grep·Glob 로 좁혀진다.
            timeout = min(SECONDS_PER_CALL, max(1, int(deadline - time.monotonic())))
            return layer2_verify.call_claude_why(prompt, workdir=workdir, timeout=timeout)

        # workdir가 지정되면 기존 호출기가 -s read-only를 쓰고 원격 폴백을 막는다. agy 는 읽기 전용 강제가 없어 주지 않는다.
        return execute(paths, callers={"codex": codex, "claude": claude}, deadline=deadline)


def execute(paths: ProjectPaths, *, callers: dict | None = None, file_limit: int = FILES_PER_RUN,
            call_limit: int = CALLS_PER_RUN, deadline: float | None = None, now: datetime | None = None,
            git=health_common._git) -> dict:
    """기준선 전 파일을 상한까지 검사하고, 검사한 것을 목록에서 지운다."""
    static = paths.name == health_check.STATIC_PROJECT
    pending_files = _python_due if static else due
    if file_limit < 1 or (not static and call_limit < 1):
        raise ValueError("건강도 배치의 파일·호출 상한은 양수여야 한다")
    now = _now(now)
    today = now.date().isoformat()
    root = paths.root
    with run_lock(root):
        resolve_ranges(paths, git=git)                       # #1303 R673-4 — git 은 잠금 밖
        with ledger_lock(root):
            data = read_ledger(root)
            if data["week"] != today:
                data["week"], data["baseline"] = today, now.isoformat(timespec="seconds")
                log(f"{today} 기준선 {data['baseline']} — 그 전에 들어온 {len(pending_files(data, data['baseline']))}개")
                save_ledger(root, data)
            baseline = data["baseline"]
            pending = pending_files(data, baseline)
            seen = {t: data["files"][t]["at"] for t in pending}
        head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
        if static:
            tree = {
                name for name in git(paths.repo, "ls-tree", "-rz", "--name-only", head).split("\0")
                if name and health_common.in_scope(paths, name)
            }
            # #1215 — 정적도 같은 내용으로 이미 hc-static 검사된 것은 다시 보지 않는다
            fresh = health_check.checked_unchanged(paths, [t for t in pending if t in tree], git=git,
                                                   rule_version=health_check.STATIC_RULE_VERSION)
        else:
            tree = health_common._tree(paths, head, git)
            fresh = health_check.checked_unchanged(paths, [t for t in pending if t in tree], git=git)
        gone = [t for t in pending if t not in tree]
        with ledger_lock(root):
            data = read_ledger(root)
            for t in [*gone, *fresh]:
                f = data["files"].get(t)
                if f is not None and f["at"] == seen[t]:     # 그 사이 다시 들어온 것은 남긴다
                    data["files"].pop(t)
            if gone or fresh:
                log(f"지운 대상 {len(gone)} · 이미 같은 내용으로 검사됨 {len(fresh)}")
            pending = pending_files(data, baseline)
            if not pending:
                data["last_checked"] = today
            save_ledger(root, data)
        entries = len(pending)
        if not pending:
            return {"ok": True, "complete": True, "entries": 0, "baseline": baseline, "revision": head,
                    "checked": 0, "failed": {}, "deferred": {}, "remaining": [], "calls": 0}

        # #1215 — 정적 채점은 LLM 0 · 전체 311개 23.7초라 회당 파일 상한을 두지 않는다
        targets = list(pending) if static else pending[:file_limit]
        if static:
            result = health_check.run_static(paths, head, targets, git=git)
        else:
            scope = health_common.Scope(revision=head, base="", targets=targets, excluded={}, deleted=[],
                                       label=f"주간 목록 {today} · 기준선 {baseline}")
            budget = health_check.CallBudget(call_limit, deadline if deadline is not None
                                             else time.monotonic() + SECONDS_PER_RUN)
            result = health_check.run_scope(paths, scope, callers=callers,
                                            run_id=f"weekly-health-{today}-{head[:12]}", budget=budget)
        with ledger_lock(root):
            data = read_ledger(root)
            for t in result.checked:
                f = data["files"].get(t)
                if f is not None and f["at"] < baseline:       # 기준선 뒤 다시 들어온 것은 다음 주 몫
                    data["files"].pop(t)
            # #1298 — 시도해 실패한 것만 센다. 상한·시간으로 미룬 것(deferred)은 시도하지 않았으니 그대로다
            for t in result.failed:
                f = data["files"].get(t)
                if f is not None:
                    f["fails"] = f.get("fails", 0) + 1
            if result.failed:
                log(f"실패 {len(result.failed)}개는 실패 횟수를 올려 뒤로 민다 — "
                    + ", ".join(f"{t}({data['files'][t]['fails']})" for t in sorted(result.failed) if t in data["files"]))
            pending = pending_files(data, baseline)
            if not pending:
                data["last_checked"] = today
            save_ledger(root, data)
        return {"ok": True, "complete": not pending, "entries": entries, "baseline": baseline,
                "revision": head, "checked": len(result.checked), "failed": result.failed,
                "deferred": result.deferred, "remaining": pending, "calls": len(result.calls)}
