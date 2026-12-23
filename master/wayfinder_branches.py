"""웨이파인더 분산 사이클의 git 브랜치 (`#1068`) — Root 원격 브랜치 · 사이클별 자식 · 시험 머지 · Root 머지 · main 반영.

사용자 정본 사이클(2026-11-29):

    ① Root 작업용 원격 브랜치를 만든다                      ensure_root
    ④ 워커는 Root 에서 갈라진 자식 원격 브랜치에 올린다       ensure_child (이름·기준은 서버가 정한다)
    ⑥ 요청자가 검수 검사 뒤 자식을 Root 에 머지한다          trial_merge → merge_into_root
    사이클 마감이면 Root 를 개발 main 에 반영한다             promote_to_main
    다음 사이클이면 전진한 Root 에서 새 자식(r<k+1>)을 만든다

[중요] **이 모듈은 분산작업(work)·Redmine·일감 잠금을 import 하지 않는다** — 사용자 결정(2026-11-29):
웨이파인더 경로는 work 를 참조해 따로 만들고, 나중에 분산작업이 브랜치 처리를 import 만 해서 쓴다.
대상 저장소·원격·검사 함수는 전부 인자로 받는다.

[중요] **덮어쓰지 않는다** — 브랜치 생성은 이미 있으면 손대지 않고, push 는 `--force` 없이 한다. Root 가 그새
움직였으면 push 가 거절되고 머지 결과는 버려진다(아무것도 잃지 않는다 — 다시 부르면 새 tip 위에서 한다).
[주의] 이름 규약은 리포트 220 Q7 실측: Root 잎 `wayfinder/<R>/root` 와 형제 계층 `wayfinder/<R>/r<k>/n<N>` 은
공존한다. `wayfinder/<R>/root/…` 처럼 잎 아래 계층은 ref 충돌이라 쓰지 않는다.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import git_branches, temp_worktree

PREFIX = "wayfinder"
DEFAULT_REMOTE = "origin"
DEFAULT_BASE = "main"
_CHILD = re.compile(r"^wayfinder/(\d+)/r(\d+)/n(\d+)$")


class BranchError(RuntimeError):
    pass


def _log(msg: str) -> None:
    print(f"[wayfinder-branch] {msg}", file=sys.stderr, flush=True)


def _pos(value, what: str) -> int:
    if type(value) is not int or value <= 0:
        raise BranchError(f"{what} 는 양의 정수다 — {value!r}")
    return value


def root_branch(root_id: int) -> str:
    return f"{PREFIX}/{_pos(root_id, 'Root 번호')}/root"


def child_branch(root_id: int, cycle: int, issue_id: int) -> str:
    return f"{PREFIX}/{_pos(root_id, 'Root 번호')}/r{_pos(cycle, '사이클')}/n{_pos(issue_id, '노드 번호')}"


def parse_child(name: str) -> dict | None:
    m = _CHILD.match((name or "").removeprefix("refs/heads/"))
    if not m:
        return None
    return {"root_id": int(m.group(1)), "cycle": int(m.group(2)), "issue_id": int(m.group(3))}


def _git(repo, *args, check: bool = True) -> tuple[int, str]:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if check and p.returncode != 0:
        raise BranchError(f"git {' '.join(args[:3])} 실패(rc={p.returncode}) — {out.strip()[-300:]}")
    return p.returncode, out.strip()


def remote_tip(repo, branch: str, *, remote: str = DEFAULT_REMOTE) -> str:
    """원격 브랜치 tip. 없으면 `""`."""
    _, out = _git(repo, "ls-remote", "--heads", remote, f"refs/heads/{branch}")
    for line in out.splitlines():
        parts = line.split()
        if parts and len(parts[0]) == 40:
            return parts[0]
    return ""


def remote_branches(repo, prefix: str, *, remote: str = DEFAULT_REMOTE) -> dict[str, str]:
    """`prefix` 아래 원격 브랜치 {이름: tip}."""
    _, out = _git(repo, "ls-remote", "--heads", remote, f"refs/heads/{prefix}/*")
    found = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            found[parts[1].removeprefix("refs/heads/")] = parts[0]
    return found


@dataclass
class Made:
    branch: str
    tip: str
    created: bool


def _create(repo, branch: str, sha: str, remote: str) -> Made:
    def bring_base() -> None:
        _git(repo, "fetch", "--quiet", remote)
        _git(repo, "cat-file", "-e", f"{sha}^{{commit}}")

    made = git_branches.create_branch(
        lambda *args: _git(repo, *args), remote, branch, sha, quiet=True,
        tip=lambda: remote_tip(repo, branch, remote=remote), before_push=bring_base)
    if made.created:
        _log(f"{branch} 만들었다 (기준 {sha[:12]})")
    else:
        _log(f"{branch} 이미 있다 (tip {made.tip[:12]}) — 손대지 않는다")
    return Made(branch, made.tip, made.created)


def ensure_root(repo, root_id: int, *, remote: str = DEFAULT_REMOTE, base: str = DEFAULT_BASE) -> Made:
    """Root 원격 브랜치 — 없으면 원격 `base` tip 에서 만든다. 멱등·덮어쓰지 않음."""
    branch = root_branch(root_id)
    tip = remote_tip(repo, branch, remote=remote)
    if tip:
        return Made(branch, tip, False)
    base_tip = remote_tip(repo, base, remote=remote)
    if not base_tip:
        raise BranchError(f"원격 {remote}/{base} 가 없다 — Root 를 어디서 갈라야 할지 모른다")
    return _create(repo, branch, base_tip, remote)


def ensure_child(repo, root_id: int, cycle: int, issue_id: int, *, remote: str = DEFAULT_REMOTE) -> Made:
    """이번 사이클 자식 브랜치 — 없으면 **지금 Root tip** 에서 만든다. 이미 있으면 그대로 돌려준다."""
    branch = child_branch(root_id, cycle, issue_id)
    tip = remote_tip(repo, branch, remote=remote)
    if tip:
        return Made(branch, tip, False)
    root_tip = remote_tip(repo, root_branch(root_id), remote=remote)
    if not root_tip:
        raise BranchError(f"Root 브랜치 {root_branch(root_id)} 가 없다 — ensure_root 를 먼저 부른다")
    return _create(repo, branch, root_tip, remote)


def child_base(repo, root_id: int, child: str, *, remote: str = DEFAULT_REMOTE) -> str:
    """자식과 Root 의 갈림점(자식이 출발한 Root 커밋)."""
    _git(repo, "fetch", "--quiet", remote)
    _, out = _git(repo, "merge-base", f"{remote}/{root_branch(root_id)}", f"{remote}/{child}")
    return out.strip()


@dataclass
class Trial:
    target: str
    child: str
    target_tip: str = ""
    child_tip: str = ""
    merged: str = ""                # 시험 머지 커밋 (push 전)
    already: bool = False           # 자식이 이미 대상에 들어 있다
    conflict: str = ""
    check: dict = field(default_factory=dict)
    pushed: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and not self.conflict and (self.already or bool(self.merged)) \
            and self.check.get("ok", True)

    def as_dict(self) -> dict:
        return {"target": self.target, "child": self.child, "target_tip": self.target_tip,
                "child_tip": self.child_tip, "merged": self.merged, "already": self.already,
                "conflict": self.conflict, "check": self.check, "pushed": self.pushed,
                "error": self.error, "ok": self.ok}


def _merge(repo, target: str, child: str, *, remote: str, check, push: bool, message: str) -> Trial:
    """원격 `target` tip 위에 원격 `child` 를 `--no-ff` 로 머지하고 검사한다. `push` 면 `HEAD:target` 으로 민다.

    [중요] 사람의 워킹트리를 건드리지 않는다 — 임시 detached worktree 에서 하고 끝나면 지운다.
    """
    t = Trial(target=target, child=child)
    t.target_tip = remote_tip(repo, target, remote=remote)
    t.child_tip = remote_tip(repo, child, remote=remote)
    if not t.target_tip or not t.child_tip:
        t.error = f"원격 브랜치가 없다 — {target}={t.target_tip[:12] or '없음'} · {child}={t.child_tip[:12] or '없음'}"
        return t
    try:                                                    # `#1304` R560-3 — fetch 실패도 Trial(error)
        _git(repo, "fetch", "--quiet", remote)
    except BranchError as error:
        t.error = str(error)
        return t
    rc, _ = _git(repo, "merge-base", "--is-ancestor", t.child_tip, t.target_tip, check=False)
    if rc == 0:
        t.already = True
        _log(f"{child} 는 이미 {target} 에 들어 있다")
        return t
    tree = temp_worktree.mkdtemp("ax-wayfinder-merge-")         # #1194 — /tmp 가 아니다(격리 유닛 prune)
    try:
        _git(repo, "worktree", "add", "--quiet", "--detach", str(tree), t.target_tip)
        rc, out = git_branches.merge_one(
            lambda *args: _git(tree, "-c", "user.name=AX Master", "-c", "user.email=ax-master@localhost",
                               *args, check=False), t.child_tip, message)
        if rc != 0:
            t.conflict = out[-400:]
            _log(f"{child} → {target} 머지 충돌")
            return t
        t.merged = _git(tree, "rev-parse", "HEAD")[1]
        if check is not None:
            got = check(tree) or {}
            t.check = {"ok": bool(got.get("ok")), **{k: v for k, v in got.items() if k != "ok"}}
            _log(f"{child} → {target} 시험 머지 {t.merged[:12]} · 검사 {'통과' if t.check['ok'] else '실패'}")
        if push and t.ok:
            _git(tree, "push", "--quiet", remote, f"HEAD:refs/heads/{target}")
            t.pushed = True
            _log(f"{target} ← {t.merged[:12]} push")
    except BranchError as error:
        t.error = str(error)
    finally:
        _git(repo, "worktree", "remove", "--force", str(tree), check=False)
        shutil.rmtree(tree, ignore_errors=True)
    return t


def trial_merge(repo, root_id: int, child: str, *, remote: str = DEFAULT_REMOTE, check=None) -> Trial:
    """자식을 Root 위에 시험 머지하고 검사만 한다(push 0)."""
    return _merge(repo, root_branch(root_id), child, remote=remote, check=check, push=False,
                  message=f"wayfinder #{root_id}: merge {child}")


def merge_into_root(repo, root_id: int, child: str, *, remote: str = DEFAULT_REMOTE, check=None,
                    confirm: bool = False) -> Trial:
    """요청자 검수 — 시험 머지·검사, `confirm` 이고 통과면 Root 에 push."""
    return _merge(repo, root_branch(root_id), child, remote=remote, check=check, push=confirm,
                  message=f"wayfinder #{root_id}: merge {child}")


def promote_to_main(repo, root_id: int, *, remote: str = DEFAULT_REMOTE, base: str = DEFAULT_BASE, check=None,
                    confirm: bool = False) -> Trial:
    """사이클 마감 — Root 를 개발 `base` 위에 머지·검사, `confirm` 이고 통과면 push."""
    return _merge(repo, base, root_branch(root_id), remote=remote, check=check, push=confirm,
                  message=f"wayfinder #{root_id}: close — merge {root_branch(root_id)}")


_OLD_CHILD = re.compile(r"^wayfinder/(\d+)/n(\d+)$")       # #1068 이전 노드 브랜치(r<k> 없음)


def is_ours(branch: str, root_id: int) -> bool:
    """이 Root 가 만든 브랜치인가 — Root 잎 · 사이클 자식 · 옛 노드 브랜치만. 그 밖의 이름은 건드리지 않는다."""
    if branch == root_branch(root_id):
        return True
    child = parse_child(branch)
    if child:
        return child["root_id"] == root_id
    m = _OLD_CHILD.match(branch)
    return bool(m) and int(m.group(1)) == root_id


@dataclass
class Pruned:
    """`#1070` 원격 정리 결과. planned = 지울 것(main 도달 가능) · kept = 남긴 것과 이유."""
    root_id: int
    base: str = ""
    base_tip: str = ""
    planned: list = field(default_factory=list)     # [(branch, tip)]
    deleted: list = field(default_factory=list)     # [(branch, tip)]
    kept: list = field(default_factory=list)        # [(branch, tip, why)]
    errors: list = field(default_factory=list)
    confirmed: bool = False

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"root_id": self.root_id, "base": self.base, "base_tip": self.base_tip,
                "planned": [list(x) for x in self.planned], "deleted": [list(x) for x in self.deleted],
                "kept": [list(x) for x in self.kept], "errors": list(self.errors),
                "confirmed": self.confirmed, "ok": self.ok}


def prune_remote(repo, root_id: int, *, remote: str = DEFAULT_REMOTE, base: str = DEFAULT_BASE,
                 base_tip: str = "", confirm: bool = False) -> Pruned:
    """`#1070` 사이클 마감 뒤 Root 의 원격 브랜치를 지운다 — **main 에서 도달 가능한 것만**.

    도달 불가는 남기고 이유를 적는다(잃는 커밋 0). 기본은 미리보기(쓰기 0). `base_tip` 을 주면 그 커밋을
    기준으로 판정한다 — close 미리보기가 push 전 시험 머지 커밋으로 「마감하면 지워질 것」을 보일 때 쓴다.
    삭제는 `--force-with-lease=<ref>:<tip>` 로 한다: 판정 뒤 그 브랜치가 움직였으면 git 이 거절한다.
    """
    root_id = _pos(root_id, "Root 번호")
    p = Pruned(root_id=root_id, base=base, confirmed=confirm)
    try:
        found = remote_branches(repo, f"{PREFIX}/{root_id}", remote=remote)
        p.base_tip = base_tip or remote_tip(repo, base, remote=remote)
        if not p.base_tip:
            p.errors.append(f"원격 {remote}/{base} 가 없다 — 도달 가능을 판정할 기준이 없다")
            return p
        _git(repo, "fetch", "--quiet", remote)
    except BranchError as error:
        p.errors.append(str(error))
        return p
    for branch, tip in sorted(found.items()):
        if not is_ours(branch, root_id):
            p.kept.append((branch, tip, "이 Root 의 브랜치 이름 규약 밖 — 건드리지 않는다"))
            continue
        rc, _ = _git(repo, "merge-base", "--is-ancestor", tip, p.base_tip, check=False)
        if rc == 0:
            p.planned.append((branch, tip))
        else:
            p.kept.append((branch, tip, f"{base} 에 병합되지 않았다 — 지우면 커밋을 잃을 수 있다"))
    if confirm:
        for branch, tip in p.planned:
            rc, out = git_branches.delete_branch(
                lambda *args: _git(repo, *args, check=False), remote, branch, tip, quiet=True)
            if rc == 0:
                p.deleted.append((branch, tip))
                _log(f"{branch} 원격 삭제 (tip {tip[:12]} · {base} 도달 가능)")
            else:
                p.errors.append(f"{branch} 삭제 실패 — {out[-200:]}")
                _log(f"{branch} 원격 삭제 실패 — {out[-120:]}")
    _log(f"Root #{root_id} 원격 정리 {'적용' if confirm else '미리보기'} — 지울 것 {len(p.planned)} · "
         f"지움 {len(p.deleted)} · 남김 {len(p.kept)} · 오류 {len(p.errors)}")
    for branch, tip, why in p.kept:
        _log(f"  남김 {branch} ({tip[:12]}) — {why}")
    return p


def _main(argv=None) -> int:
    """사람용 표면: `python -m master.wayfinder_branches status|root|merge|promote|prune <R> [브랜치] [--confirm]`."""
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="python -m master.wayfinder_branches")
    ap.add_argument("op", choices=("status", "root", "merge", "promote", "prune"))
    ap.add_argument("root_id", type=int)
    ap.add_argument("branch", nargs="?", default="")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--remote", default=DEFAULT_REMOTE)
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--no-check", action="store_true", help="검사 없이(시험 머지만)")
    a = ap.parse_args(argv)
    check = None
    if a.op in ("merge", "promote") and not a.no_check:
        from .wayfinder_checks import integration_check
        check = integration_check
    if a.op == "status":
        out = {"root": root_branch(a.root_id),
               "root_tip": remote_tip(a.repo, root_branch(a.root_id), remote=a.remote),
               "branches": remote_branches(a.repo, f"{PREFIX}/{a.root_id}", remote=a.remote)}
    elif a.op == "root":
        made = ensure_root(a.repo, a.root_id, remote=a.remote) if a.confirm else None
        out = made.__dict__ if made else {"dry_run": True, "root": root_branch(a.root_id),
                                          "root_tip": remote_tip(a.repo, root_branch(a.root_id), remote=a.remote)}
    elif a.op == "merge":
        if not a.branch:
            ap.error("merge 는 자식 브랜치 이름이 필요하다")
        out = merge_into_root(a.repo, a.root_id, a.branch, remote=a.remote, check=check,
                              confirm=a.confirm).as_dict()
    elif a.op == "prune":            # 원격만 — 워커 정리까지는 `python -m master.wayfinder_dispatch prune`
        out = prune_remote(a.repo, a.root_id, remote=a.remote, confirm=a.confirm).as_dict()
    else:
        out = promote_to_main(a.repo, a.root_id, remote=a.remote, check=check, confirm=a.confirm).as_dict()
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get("ok", True) and not out.get("error") else 1


if __name__ == "__main__":
    sys.exit(_main())
