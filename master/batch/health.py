"""주말 건강도 검사의 커밋 범위와 프로젝트별 재개 상태.

처음에는 크기·중복 같은 수치가 기준을 넘은 파일을 심한 순서로, 그 뒤에는 바뀐 파일만 검사한다(`#1111`).
판단 기준(`health_check.RULE_VERSION`)이 바뀌면 처음부터 다시 시작한다.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import fcntl
import json
import os
import tempfile
import time
from uuid import uuid4

from .. import diagnostic_store, health_check
from ..context_search.paths import ProjectPaths

STATE_FILE = "health_batch.json"
FILES_PER_RUN = 3
CALLS_PER_RUN = 6
SECONDS_PER_RUN = 600
SECONDS_PER_CALL = 90


@dataclass
class Window:
    run_id: str
    scope: health_check.Scope


@dataclass
class Progress:
    completed_revision: str = ""
    window: Window | None = None


def read_progress(paths: ProjectPaths) -> Progress:
    path = paths.root / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Progress()
    if data.get("version") != 1:
        raise ValueError(f"지원하지 않는 건강도 배치 상태 형식: {path}")
    if data.get("rule_version") != health_check.RULE_VERSION:
        return Progress()
    item = data["window"]
    window = None
    if item is not None:
        window = Window(item["run_id"], health_check.Scope(**item["scope"]))
    return Progress(data["completed_revision"], window)


@contextmanager
def locked(paths: ProjectPaths):
    with (paths.root / ".health_batch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def save_progress(paths: ProjectPaths, progress: Progress) -> None:
    path = paths.root / STATE_FILE
    fd, tmp = tempfile.mkstemp(prefix=".health_batch-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"version": 1, "rule_version": health_check.RULE_VERSION, **asdict(progress)}, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def select_window(paths: ProjectPaths, progress: Progress, *, git=health_check._git) -> Window:
    if progress.window is not None:
        return progress.window

    repo = paths.repo
    head = git(repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    base = progress.completed_revision
    if base:
        if git(repo, "merge-base", base, head).strip() != base:
            raise health_check.HealthError("마지막 완료 리비전이 현재 HEAD의 조상이 아니다")
        scope = health_check.resolve_scope(paths, rev=head, base=base, git=git)
    else:
        scope = health_check.resolve_scope(paths, rev=head, only=(".",), git=git)
        scope.targets = health_check.worst_first(paths, head, git=git)
    return Window(f"weekly-health-{uuid4().hex}", scope)


def remaining(paths: ProjectPaths, window: Window) -> list[str]:
    checked = set()
    failures: Counter[str] = Counter()
    for attempt in diagnostic_store.history(paths, window.run_id):
        checked.update(attempt["checked"])
        failures.update(attempt["failed"].keys())
    # 새 파일부터 검사해 반복 실패 파일이 뒤의 대상을 가로막지 않게 한다.
    return sorted((p for p in window.scope.targets if p not in checked), key=lambda p: failures[p])


def save_completion(paths: ProjectPaths, window: Window) -> bool:
    if remaining(paths, window):
        return False
    save_progress(paths, Progress(completed_revision=window.scope.revision))
    return True


def count_input(paths: ProjectPaths) -> int:
    progress = read_progress(paths)
    if progress.window is not None:
        # 파일 기록 직후 중단됐으면 완료 리비전 기록을 마저 수행한다.
        return max(1, len(remaining(paths, progress.window)))
    # 첫 회차는 저장소 전체를 읽어야 대상을 안다. 검사가 꺼져 있어도 매시간 세므로 여기서는 읽지 않는다.
    return len(select_window(paths, progress).scope.targets) if progress.completed_revision else 1


def execute_local(paths: ProjectPaths) -> dict:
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


def execute(paths: ProjectPaths, *, callers: dict, file_limit: int = FILES_PER_RUN,
            call_limit: int = CALLS_PER_RUN, deadline: float | None = None) -> dict:
    """선택된 프로젝트를 검사하고 커밋 범위별 성공 및 미완료 대상을 보고한다."""
    if file_limit < 1 or call_limit < 1:
        raise ValueError("건강도 배치의 파일·호출 상한은 양수여야 한다")
    with locked(paths):
        progress = read_progress(paths)
        window = select_window(paths, progress)
        if progress.window is None:
            save_progress(paths, replace(progress, window=window))

        pending = remaining(paths, window)
        scope = replace(window.scope, targets=pending[:file_limit])
        budget = health_check.CallBudget(call_limit, deadline if deadline is not None
                                         else time.monotonic() + SECONDS_PER_RUN)
        result = health_check.run_scope(paths, scope, callers=callers, run_id=window.run_id,
                                        budget=budget)
        pending = remaining(paths, window)
        if not pending:
            save_progress(paths, Progress(completed_revision=scope.revision))
        return {"ok": True, "complete": not pending, "entries": len(window.scope.targets),
                "base": scope.base, "revision": scope.revision,
                "checked": len(window.scope.targets) - len(pending), "failed": result.failed,
                "deferred": result.deferred, "remaining": pending, "calls": len(result.calls)}
