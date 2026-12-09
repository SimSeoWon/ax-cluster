"""임시 worktree 의 부모 디렉터리 (`#1194`).

마스터의 여러 유닛이 같은 저장소에 임시 worktree 를 만들고 `git worktree prune` 을 부른다.
`ax-projects`·`ax-task-queue` 는 `PrivateTmp=true` 라 진짜 `/tmp` 를 못 보고, `ax-indexer`·
`ax-review-queue`·`ax-batch` 는 그 유닛들의 `/tmp` 를 못 본다. 그래서 `/tmp` 에 만든 트리는 다른 쪽의
prune 에 「gitdir 없음」으로 보여 **사용 중인데** 등록이 지워진다(11-15 운영 관측 · 재현은 검사).

모든 유닛이 같은 경로로 보는 곳은 AX 루트(`/home/sim/ax-cluster`) 밑이다 — 두 상주 유닛의
`ReadWritePaths` 안이라 유닛 파일을 바꾸지 않는다. `.ax-issues/` 와 같은 방식이다(`.gitignore`).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

ENV = "AX_WORKTREE_BASE"
DIR_NAME = ".ax-worktrees"
_CODE_ROOT = Path(__file__).resolve().parent.parent


def base_dir() -> Path:
    """임시 worktree 들의 부모 — `AX_WORKTREE_BASE` 가 있으면 그것, 없으면 `<코드 루트>/.ax-worktrees`."""
    raw = os.environ.get(ENV, "").strip()
    base = Path(raw) if raw else _CODE_ROOT / DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def mkdtemp(prefix: str) -> Path:
    """`base_dir()` 밑에 새 빈 디렉터리를 만든다 — `tempfile.mkdtemp` 와 같지만 `/tmp` 가 아니다."""
    return Path(tempfile.mkdtemp(prefix=prefix, dir=base_dir()))


def is_temp_worktree(path) -> bool:
    """`path` 가 `.ax-worktrees/` 아래인가 — 잔재·분류가 「자동 제거되는 임시 트리」를 알아보는 데 쓴다."""
    return f"/{DIR_NAME}/" in str(path).replace("\\", "/")
