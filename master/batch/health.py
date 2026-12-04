"""주말 건강도 검사의 커밋 범위와 프로젝트별 재개 상태."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import fcntl
import json
import os
import tempfile
from uuid import uuid4

from .. import diagnostic_store, health_check
from ..context_search.paths import ProjectPaths

STATE_FILE = "health_batch.json"


@dataclass
class Window:
    run_id: str
    rule_version: str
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
    item = data["window"]
    window = None
    if item is not None:
        window = Window(item["run_id"], item["rule_version"], health_check.Scope(**item["scope"]))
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
            json.dump({"version": 1, **asdict(progress)}, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def select_window(paths: ProjectPaths, progress: Progress, now: datetime, *,
                  git=health_check._git) -> Window:
    if progress.window is not None:
        return progress.window

    repo = paths.repo
    head = git(repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    base = progress.completed_revision
    if base:
        if git(repo, "merge-base", base, head).strip() != base:
            raise health_check.HealthError("마지막 완료 리비전이 현재 HEAD의 조상이 아니다")
    else:
        since = int((now - timedelta(days=7)).timestamp())
        base = git(repo, "rev-list", "--first-parent", "-1", f"--before=@{since}", head).strip()

    # 저장소 전체 이력이 최근 한 주에 생겼다면 최초 커밋의 파일도 변경분이다.
    scope = health_check.resolve_scope(paths, rev=head, base=base,
                                       only=() if base else (".",), git=git)
    version = health_check.load_rules(paths.root / health_check.RULES_FILE).version(llm=True)
    return Window(f"weekly-health-{uuid4().hex}", version, scope)


def remaining(paths: ProjectPaths, window: Window) -> list[str]:
    checked = set()
    failures: Counter[str] = Counter()
    for attempt in diagnostic_store.history(paths, window.run_id):
        checked.update(attempt["checked"])
        failures.update(attempt["failed"].keys())
    # 새 파일부터 검사해 반복 실패 파일이 뒤의 대상을 가로막지 않게 한다.
    return sorted((p for p in window.scope.targets if p not in checked),
                  key=lambda p: (failures[p], p))


def save_completion(paths: ProjectPaths, window: Window) -> bool:
    if remaining(paths, window):
        return False
    save_progress(paths, Progress(completed_revision=window.scope.revision))
    return True
