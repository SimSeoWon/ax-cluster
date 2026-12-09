"""세션 시작 잔재 열거 (`#1193`) — 인수인계 확인에서 맨 앞에 고지할 목록. **읽기 전용.**

[DOC] #1193: 12-03 Codex 가 인계서 초안용으로 만든 임시 worktree 가 「사용자 결정」 꼬리표만 달고
      6일간 인계서마다 옮겨졌다 — 잔재는 인계서 끝의 문장으로만 전달됐고 실물과 대조되지 않았다.
      여기서 실물을 연다: 기계 단위 worktree·브랜치(`cleanup.survey_machines`, #333 ⓐ 재사용) +
      마스터 stash + 홈 밑 mktemp형 폴더 + origin `issue/*` 원격 브랜치.
      🔴 아무것도 지우지 않는다 — 삭제는 사람 승인(파괴적 git 연산 규칙).

항목: `{"kind", "machine", "target", "reason", "verdict"}` — verdict 는 셋 중 하나:
    SAFE      main 에 도달 — 지워도 잃는 것 없음
    CANDIDATE cleanup 의 「지울 것 후보」(사유를 읽고 판단)
    REVIEW    사람이 볼 것(고유 내용이 있거나 판정 못 함)
진입점: `collect()` — `conductor.snapshot(leftovers=True)` 가 부른다.
"""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import time

SAFE = "지워도 잃는 것 없음"
CANDIDATE = "지울 것 후보"
REVIEW = "사람이 볼 것"
FAILED = "잔재 열거 실패 — `python -m master.work.cleanup machines` 와 `git stash list` 로 직접 본다"
MASTER = "마스터(.57)"
GIT_TIMEOUT = 20
_MKTEMP_RE = re.compile(r"^[A-Za-z0-9][\w-]*\.[A-Za-z0-9]{8}$")


def _git(repo, *args):
    """`git -C repo args` → (rc, stdout). 실패는 예외가 아니라 rc 로 돌려준다."""
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                       timeout=GIT_TIMEOUT)
    return p.returncode, (p.stdout or "")


def _row(kind, machine, target, reason, verdict):
    return {"kind": kind, "machine": machine, "target": target,
            "reason": reason, "verdict": verdict}


def from_scans(scans, *, active_issue=None):
    """`cleanup.RepoScan` 목록 → 항목·오류. 활성 일감의 브랜치·worktree 는 잔재가 아니다."""
    rows, errors = [], []
    mark = f"issue/{active_issue}" if active_issue else None
    for r in scans:
        where = f"{r.repo}" + (f" ({r.label})" if r.label else "")
        for e in r.errors:
            errors.append(f"{r.machine} {where}: {e}")
        for verdict, pairs in ((CANDIDATE, r.candidates), (REVIEW, r.review)):
            for what, why in pairs:
                if mark and (mark in what or mark in why):
                    continue
                kind = "worktree" if what.startswith("worktree") else "branch"
                rows.append(_row(kind, r.machine, what, f"{where} — {why}", verdict))
    return rows, errors


def stashes(repo, *, git=_git):
    """마스터 저장소의 stash — 커밋 밖 변경이라 늘 「사람이 볼 것」."""
    rc, out = git(repo, "stash", "list", "--format=%gd%x09%gs")
    if rc != 0:
        raise OSError(f"git stash list rc={rc}")
    rows = []
    for line in out.splitlines():
        if not line.strip():
            continue
        ref, _, subject = line.partition("\t")
        rows.append(_row("stash", MASTER, ref, subject.strip() or "(메시지 없음)", REVIEW))
    return rows


def temp_dirs(home, *, known=(), base="origin/main", git=_git):
    """홈 바로 밑 mktemp형 폴더(`이름.XXXXXXXX`). git worktree 면 HEAD 가 base 에 닿는지 본다.

    `known` 은 이미 다른 항목(worktree 열거)에 나온 경로 — 겹치면 뺀다.
    """
    rows = []
    for p in sorted(Path(home).iterdir()):
        if not p.is_dir() or p.is_symlink() or not _MKTEMP_RE.match(p.name):
            continue
        if any(str(p) in k for k in known):
            continue
        if (p / ".git").exists():
            rc, head = git(p, "rev-parse", "HEAD")
            reach = rc == 0 and git(p, "merge-base", "--is-ancestor", head.strip(), base)[0] == 0
            rc2, dirty = git(p, "status", "--porcelain")
            clean = rc2 == 0 and not dirty.strip()
            if reach and clean:
                rows.append(_row("tempdir", MASTER, str(p),
                                 f"임시 git 작업 트리 — HEAD {head.strip()[:8]} 가 {base} 에 도달 · 변경 없음", SAFE))
            else:
                why = "HEAD 가 main 에 없음" if not reach else "미커밋 변경 있음"
                rows.append(_row("tempdir", MASTER, str(p), f"임시 git 작업 트리 — {why}", REVIEW))
            continue
        n = sum(1 for f in p.rglob("*") if f.is_file())
        rows.append(_row("tempdir", MASTER, str(p), f"임시 폴더 — git 밖 파일 {n}개(저장소에 있는지 대조)", REVIEW))
    return rows


def remote_issue_branches(repo, *, active_issue=None, base="origin/main", git=_git):
    """origin 의 `issue/*` 원격 브랜치 — 마감 뒤 남은 것. base 에 닿으면 SAFE."""
    rc, out = git(repo, "for-each-ref", "--format=%(refname:short) %(objectname)",
                  "refs/remotes/origin/issue/")
    if rc != 0:
        raise OSError(f"git for-each-ref rc={rc}")
    rows = []
    for line in out.splitlines():
        if not line.strip():
            continue
        ref, sha = line.split()
        if active_issue and ref == f"origin/issue/{active_issue}":
            continue
        reach = git(repo, "merge-base", "--is-ancestor", sha, base)[0] == 0
        rows.append(_row("remote-branch", MASTER, f"{ref} @ {sha[:8]}",
                         f"원격 일감 브랜치 — {base} 에 {'도달' if reach else '도달 안 함(고유 커밋)'}",
                         SAFE if reach else REVIEW))
    return rows


_LOCAL_ISSUE_RE = re.compile(r"^로컬 브랜치 issue/(\d+) @ ([0-9a-f]+)$")


def promote_merged_issue_branches(rows, repo, *, base="origin/main", git=_git):
    """마스터의 로컬 `issue/N` 이 base 에 닿으면 SAFE 로 올린다 — 활성 일감은 이미 빠져 있다."""
    for row in rows:
        m = _LOCAL_ISSUE_RE.match(row["target"]) if row["machine"] == MASTER else None
        if m and row["verdict"] == REVIEW:
            if git(repo, "merge-base", "--is-ancestor", m.group(2), base)[0] == 0:
                row["verdict"] = SAFE
                row["reason"] += f" · 끝 커밋이 {base} 에 도달"
    return rows


def _active_issue():
    try:
        from .. import issue_lock
        cur = issue_lock.current(issue_lock.default_root())
        return int(cur["issue_id"]) if cur else None
    except Exception:                                         # noqa: BLE001 — 없으면 거르지 않을 뿐
        return None


def collect(*, scans=None, repo=None, home=None, active_issue=None, git=_git, log=None):
    """잔재 목록 `{"items", "errors", "counts"}`. 부분 실패는 errors 에 남기고 나머지는 계속 연다.

    주입점: scans(`survey_machines` 결과) · repo(마스터 저장소) · home · active_issue · git.
    전체가 죽으면 `{"error": FAILED}` — 스냅샷은 그래도 성공이다.
    """
    log = log or (lambda m: print(m, file=sys.stderr))
    t0 = time.monotonic()
    try:
        repo = Path(repo) if repo else Path(__file__).resolve().parents[2]
        home = Path(home) if home else Path.home()
        if active_issue is None:
            active_issue = _active_issue()
        items, errors = [], []
        try:
            if scans is None:
                from .cleanup import survey_machines
                scans = survey_machines()
            rows, errs = from_scans(scans, active_issue=active_issue)
            items += promote_merged_issue_branches(rows, repo, git=git)
            errors += errs
        except Exception as exc:                              # noqa: BLE001
            errors.append(f"기계 단위 열거 실패 — {type(exc).__name__}")
        for name, fn in (("stash", lambda: stashes(repo, git=git)),
                         ("임시 폴더", lambda: temp_dirs(home, known=[i["target"] for i in items], git=git)),
                         ("원격 issue/*", lambda: remote_issue_branches(repo, active_issue=active_issue, git=git))):
            try:
                items += fn()
            except Exception as exc:                          # noqa: BLE001
                errors.append(f"{name} 열거 실패 — {type(exc).__name__}")
        counts = {v: sum(1 for i in items if i["verdict"] == v) for v in (SAFE, CANDIDATE, REVIEW)}
        log(f"[leftovers] 항목 {len(items)} (" + " · ".join(f"{k} {n}" for k, n in counts.items())
            + f") · 오류 {len(errors)} · {time.monotonic() - t0:.1f}초")
        return {"items": items, "errors": errors, "counts": counts}
    except Exception as exc:                                  # noqa: BLE001 — 조회 표면은 살아 있어야 한다
        log(f"[leftovers] 열거 실패 — {type(exc).__name__}: {exc}")
        return {"error": FAILED}
