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
진입점: `collect()` — `conductor.snapshot(leftovers=True)` 가 부른다. 응답의 `proposal` 은 정리 순서 제안이다.
`recheck(targets)`(`#1196`) — 스냅샷은 한 순간이다. 정리하려는 시점에 대상마다 지금 있는지 다시 본다.

[DOC] #1193 C4 실측(12-09)에서 고친 두 오판:
      ① `get_orchestration_tool` 은 `ax-projects.service`(`PrivateTmp=true`) 안에서 돈다 — 진짜 /tmp 의
         worktree(예: ax-indexer 의 pinned 트리)가 이 프로세스엔 안 보여 git 이 `prunable` 을 붙인다.
         마스터의 /tmp·/var/tmp 아래 「죽은 등록」은 「지울 것 후보」가 아니라 「사람이 볼 것」(경로 확인 불가)이다.
      ② 로컬 `issue/N` 승격은 잠금 장부의 **보류** 일감을 건너뛴다 — #333 이 「보류 중일 수 있다」로 둔 보호.
         보류 브랜치를 지우면 재개가 「보류 기록이 있는데 issue/N 이 없다」로 거절된다.
"""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import time

from .. import temp_worktree

SAFE = "지워도 잃는 것 없음"
CANDIDATE = "지울 것 후보"
REVIEW = "사람이 볼 것"
FAILED = "잔재 열거 실패 — `python -m master.work.cleanup machines` 와 `git stash list` 로 직접 본다"
MASTER = "마스터(.57)"
GIT_TIMEOUT = 20
_MKTEMP_RE = re.compile(r"^[A-Za-z0-9][\w-]*\.[A-Za-z0-9]{8}$")
_WORKTREE_RE = re.compile(r"^worktree (\S+) @ ")
_ISOLATED_PREFIXES = ("/tmp/", "/var/tmp/")             # systemd PrivateTmp 가 가리는 자리
UNSEEN = ("이 프로세스에서 경로 확인 불가 — 서비스(PrivateTmp)는 진짜 /tmp 를 못 본다 · 다른 실행이 쓰는 중일 수 있다 · "
          "지우기 전에 셸에서 `git worktree list -v` 로 prunable 인지 본다")
TEMP_TREE = ("자동 제거되는 임시 트리(`.ax-worktrees/`, #1194) — 다른 실행이 쓰는 중일 수 있다 · "
             "오래 남았으면 셸에서 `git worktree list -v` 로 본다")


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
                reason = f"{where} — {why}"
                if verdict == CANDIDATE and r.machine == MASTER and _unseen_temp_worktree(what, why):
                    verdict_now, reason = REVIEW, f"{reason} · {UNSEEN}"
                elif verdict == CANDIDATE and r.machine == MASTER and _live_temp_worktree(what):
                    verdict_now, reason = REVIEW, f"{reason} · {TEMP_TREE}"
                else:
                    verdict_now = verdict
                rows.append(_row(kind, r.machine, what, reason, verdict_now))
    return rows, errors


def _unseen_temp_worktree(what: str, why: str) -> bool:
    """마스터 /tmp·/var/tmp 아래 worktree 가 「죽은 등록(gitdir … non-existent)」으로 나왔나 — PrivateTmp 로 안 보일 수 있다."""
    m = _WORKTREE_RE.match(what)
    return bool(m and m.group(1).startswith(_ISOLATED_PREFIXES) and "non-existent" in why)


def _live_temp_worktree(what: str) -> bool:
    """마스터 `.ax-worktrees/` 아래 worktree 인가 — 고정 트리 등은 쓰는 동안만 있고 스스로 지워진다(#1194)."""
    m = _WORKTREE_RE.match(what)
    return bool(m and temp_worktree.is_temp_worktree(m.group(1)))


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


def promote_merged_issue_branches(rows, repo, *, base="origin/main", paused=(), git=_git):
    """마스터의 로컬 `issue/N` 이 base 에 닿으면 SAFE 로 올린다 — 활성 일감은 이미 빠져 있다.

    `paused` 는 잠금 장부의 보류 일감 번호 — 그 브랜치는 재개에 쓰이므로 올리지 않는다(#333 보호).
    """
    held = {int(n) for n in paused}
    for row in rows:
        m = _LOCAL_ISSUE_RE.match(row["target"]) if row["machine"] == MASTER else None
        if m and row["verdict"] == REVIEW:
            if int(m.group(1)) in held:
                row["reason"] += " · 보류 중인 일감 — 재개에 쓰는 브랜치라 지우지 않는다"
                continue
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


def _paused_issues():
    """잠금 장부의 보류 일감 번호. 못 읽으면 None — 그때는 승격을 하지 않는다(모르면 「볼 것」)."""
    try:
        from .. import issue_lock
        return {int(n) for n in issue_lock.paused(issue_lock.default_root())}
    except Exception:                                         # noqa: BLE001
        return None


def proposal(items):
    """정리 순서 제안 — `[{"step", "do", "why", "targets"}]`. 사람이 1·2·3 순서로 결정하게 한다."""
    groups = ((SAFE, "일괄 삭제 승인", "main 에 도달·고유 내용 없음 — 승인 한 번이면 끝나고 다음 보고의 소음이 준다"),
              (CANDIDATE, "사유를 읽고 하나씩 삭제 여부 결정", "cleanup 이 지울 것으로 본 것 — 사유를 확인해야 한다"),
              (REVIEW, "하나씩 보관·삭제 결정", "고유 내용이 있거나 판정 못 함 — 사람이 내용을 봐야 한다"))
    out = []
    for verdict, do, why in groups:
        targets = [i["target"] for i in items if i["verdict"] == verdict]
        if targets:
            out.append({"step": len(out) + 1, "do": f"{verdict} {len(targets)}건 — {do}",
                        "why": why, "targets": targets})
    return out


GONE = "이미 없음"
PRESENT = "있음"
UNKNOWN = "확인 불가"


def _key(target: str) -> str:
    """대조 열쇠 — worktree 는 경로(`@ <sha>` 는 바뀔 수 있다), 나머지는 target 문자열 그대로."""
    m = _WORKTREE_RE.match(target or "")
    return f"worktree {m.group(1)}" if m else (target or "")


def recheck(targets, *, current=None, **collect_kw):
    """`#1196` — 정리 시점 재확인. 스냅샷 대상들을 지금의 `collect()` 와 대조한다.

    `targets`: 스냅샷의 target 문자열 또는 항목 dict(`target`·`machine`). `current` 는 검사 주입점(없으면 `collect()`).
    항목마다 `{"target", "now"}` — `now` 가 「있음」이면 지금의 `verdict`·`reason` 을 싣고, 「이미 없음」이면 목록에서
    뺄지 사람에게 묻는 자리다. 그 기계 열거가 실패했으면 「이미 없음」 대신 「확인 불가」(`errors`) — 없다고 단정하지 않는다.
    """
    cur = collect(**collect_kw) if current is None else current
    if "error" in cur:
        return {"error": cur["error"]}
    errors = list(cur.get("errors") or [])
    now = {}
    for i in cur.get("items") or []:
        now.setdefault(_key(i["target"]), i)
    out = []
    for t in targets:
        target, machine = (t.get("target", ""), t.get("machine", "")) if isinstance(t, dict) else (str(t), "")
        hit = now.get(_key(target))
        if hit:
            out.append({"target": target, "now": PRESENT, "current": hit["target"], "machine": hit["machine"],
                        "verdict": hit["verdict"], "reason": hit["reason"]})
            continue
        blind = [e for e in errors if not machine or e.startswith(machine)]
        if blind:
            out.append({"target": target, "now": UNKNOWN, "errors": blind})
        else:
            out.append({"target": target, "now": GONE})
    return {"items": out, "errors": errors}


def collect(*, scans=None, repo=None, home=None, active_issue=None, paused=None, git=_git, log=None):
    """잔재 목록 `{"items", "errors", "counts", "proposal"}`. 부분 실패는 errors 에 남기고 나머지는 계속 연다.

    주입점: scans(`survey_machines` 결과) · repo(마스터 저장소) · home · active_issue · paused(보류 번호) · git.
    전체가 죽으면 `{"error": FAILED}` — 스냅샷은 그래도 성공이다.
    """
    log = log or (lambda m: print(m, file=sys.stderr))
    t0 = time.monotonic()
    try:
        repo = Path(repo) if repo else Path(__file__).resolve().parents[2]
        home = Path(home) if home else Path.home()
        if active_issue is None:
            active_issue = _active_issue()
        if paused is None:
            paused = _paused_issues()
        items, errors = [], []
        try:
            if scans is None:
                from .cleanup import survey_machines
                scans = survey_machines()
            rows, errs = from_scans(scans, active_issue=active_issue)
            if paused is None:
                errors.append("잠금 장부 보류 목록 조회 실패 — 로컬 issue/* 를 승격하지 않았다")
                items += rows
            else:
                items += promote_merged_issue_branches(rows, repo, paused=paused, git=git)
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
        return {"items": items, "errors": errors, "counts": counts, "proposal": proposal(items)}
    except Exception as exc:                                  # noqa: BLE001 — 조회 표면은 살아 있어야 한다
        log(f"[leftovers] 열거 실패 — {type(exc).__name__}: {exc}")
        return {"error": FAILED}
