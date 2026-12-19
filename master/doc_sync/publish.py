"""승인 적용분의 쓰기 전 관문과 커밋·푸시 (#1186).

`apply --confirm` 은 문서를 쓰기 **전에** `preflight` 를 통과해야 한다 — 활성 일감 잠금이 있거나,
현재 브랜치가 `main` 이 아니거나, `main` 이 `origin/main` 과 다르거나, 적용 대상 문서에 미커밋
변경이 있으면 사유를 내고 아무것도 쓰지 않는다. 쓴 뒤에는 `publish` 가 적용 문서 경로만 커밋하고
`origin` 에 push 한다. 실패는 결과에 그대로 싣고 호출자가 rc 1 로 끝낸다(완료로 세지 않는다).
"""
from __future__ import annotations

import subprocess
import sys

from . import DocSyncError

BRANCH = "main"
REMOTE = "origin"


def _git(root, *args, timeout=120):
    """`(rc, 출력)` — stderr 를 합친다."""
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    return done.returncode, (done.stdout + done.stderr).strip()


def _active_lock(lock_root):
    from .. import issue_lock
    return issue_lock.current(lock_root if lock_root is not None else issue_lock.default_root())


def preflight(root, paths, *, lock_root=None, lock_reader=None, git=None):
    """쓰기 전 관문. 어긋나면 `DocSyncError` — 이 시점까지 쓴 파일은 없다."""
    git = git or _git
    active = (lock_reader or _active_lock)(lock_root)
    if active:
        raise DocSyncError(f'일감 #{active.get("issue_id")} 작업 중 — 문서 적용·자동 커밋 거절 '
                           "(일감 작업 중 문서 갱신은 그 일감 worktree 커밋으로 한다)")
    rc, branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if rc or branch != BRANCH:
        raise DocSyncError(f"현재 브랜치가 {BRANCH} 이 아니다: {branch}")
    rc, out = git(root, "fetch", "--quiet", REMOTE, BRANCH)
    if rc:
        raise DocSyncError(f"{REMOTE}/{BRANCH} 조회 실패: {out}")
    # `#1300` R729-1·R733-1 — rc 를 버리면 같은 오류 문자열끼리 「같다」로 관문이 열린다
    rc, local = git(root, "rev-parse", BRANCH)
    if rc:
        raise DocSyncError(f"git rev-parse {BRANCH} 실패(rc={rc}): {local}")
    rc, remote = git(root, "rev-parse", f"{REMOTE}/{BRANCH}")
    if rc:
        raise DocSyncError(f"git rev-parse {REMOTE}/{BRANCH} 실패(rc={rc}): {remote}")
    if not local or local != remote:
        raise DocSyncError(f"{BRANCH}({local[:10]}) 가 {REMOTE}/{BRANCH}({remote[:10]}) 와 다르다")
    rc, dirty = git(root, "status", "--porcelain", "--", *paths)
    if rc or dirty:
        raise DocSyncError(f"적용 대상 문서에 미커밋 변경이 있다: {dirty or rc}")
    print(f"[doc-sync] 쓰기 전 관문 통과: {BRANCH}={local[:10]} · 대상 {len(paths)}개", file=sys.stderr)


def publish(root, paths, message, *, git=None):
    """적용 문서 경로만 커밋하고 push 한다. `{ok, commit, branch, pushed, push, error}`."""
    git = git or _git
    result = {"ok": False, "commit": "", "branch": BRANCH, "pushed": False, "push": "", "error": ""}
    rc, out = git(root, "commit", "--quiet", "-m", message, "--", *paths)
    if rc:
        result["error"] = f"커밋 실패(문서는 적용됐고 미커밋이다): {out}"
        print(f'[doc-sync] {result["error"]}', file=sys.stderr)
        return result
    _, result["commit"] = git(root, "rev-parse", "HEAD")
    print(f'[doc-sync] 커밋: {result["commit"][:10]} ({len(paths)}개 문서)', file=sys.stderr)
    rc, out = git(root, "push", REMOTE, f"{BRANCH}:{BRANCH}")
    result["push"] = out
    if rc:
        result["error"] = f'push 실패 — 로컬 커밋 {result["commit"][:10]} 미푸시: {out}'
        print(f'[doc-sync] {result["error"]}', file=sys.stderr)
        return result
    result.update(ok=True, pushed=True)
    print(f'[doc-sync] push 완료: {REMOTE}/{BRANCH} = {result["commit"][:10]}', file=sys.stderr)
    return result
