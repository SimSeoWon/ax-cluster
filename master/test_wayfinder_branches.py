"""`#1068` — 웨이파인더 Root·자식 브랜치 (실물 git: bare 원격 + 작업 클론).

지키는 계약: Root 생성 멱등·덮어쓰지 않음 · 자식은 **지금 Root tip** 에서 · 시험 머지는 push 0 ·
confirm 이고 검사 통과일 때만 Root 에 push · 검사 실패·충돌이면 Root 그대로 · main 반영도 같은 규약 ·
이 모듈은 work·Redmine·일감 잠금을 import 하지 않는다.

`python3 master/test_wayfinder_branches.py`
"""
from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import wayfinder_branches as WB                       # noqa: E402

PASS = FAIL = 0
R = 1008


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def sh(cwd: Path, *args: str) -> str:
    r = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} → rc={r.returncode} {r.stderr[:200]}")
    return r.stdout.strip()


def world(tmp: Path) -> tuple[Path, Path]:
    bare, repo = tmp / "origin.git", tmp / "repo"
    sh(tmp, "git", "init", "-q", "--bare", "-b", "main", str(bare))
    sh(tmp, "git", "clone", "-q", str(bare), str(repo))
    for k, v in (("user.name", "t"), ("user.email", "t@t")):
        sh(repo, "git", "config", k, v)
    (repo / "a.txt").write_text("a\n")
    sh(repo, "git", "add", "a.txt")
    sh(repo, "git", "commit", "-q", "-m", "init")
    sh(repo, "git", "push", "-q", "origin", "HEAD:main")
    return bare, repo


def commit_on(repo: Path, branch: str, name: str, text: str) -> str:
    sh(repo, "git", "fetch", "-q", "origin")
    sh(repo, "git", "checkout", "-q", "-B", "w", f"origin/{branch}")
    (repo / name).write_text(text)
    sh(repo, "git", "add", name)
    sh(repo, "git", "commit", "-q", "-m", f"edit {name}")
    sh(repo, "git", "push", "-q", "origin", f"HEAD:{branch}")
    sh(repo, "git", "checkout", "-q", "--detach")
    return sh(repo, "git", "rev-parse", "HEAD")


def test_names() -> None:
    check("Root 이름", WB.root_branch(R) == "wayfinder/1008/root")
    check("자식 이름", WB.child_branch(R, 2, 1063) == "wayfinder/1008/r2/n1063")
    check("자식 해석", WB.parse_child("refs/heads/wayfinder/1008/r2/n1063")
          == {"root_id": 1008, "cycle": 2, "issue_id": 1063})
    check("옛 노드 브랜치는 자식이 아니다", WB.parse_child("wayfinder/1008/n1063") is None)
    try:
        WB.child_branch(R, 0, 1063)
        check("사이클 0 거절", False)
    except WB.BranchError:
        check("사이클 0 거절", True)


def test_root_and_children() -> None:
    with tempfile.TemporaryDirectory() as name:
        bare, repo = world(Path(name))
        main0 = WB.remote_tip(repo, "main")
        made = WB.ensure_root(repo, R)
        check("Root 를 main tip 에서 만든다", made.created and made.tip == main0
              and WB.remote_tip(repo, WB.root_branch(R)) == main0)
        sh(repo, "git", "checkout", "-q", "--detach")
        moved = commit_on(repo, WB.root_branch(R), "r.txt", "root moved\n")
        again = WB.ensure_root(repo, R)
        check("Root 가 있으면 덮어쓰지 않는다(멱등)", not again.created and again.tip == moved
              and WB.remote_tip(repo, WB.root_branch(R)) == moved)
        child = WB.ensure_child(repo, R, 1, 1063)
        check("자식은 지금 Root tip 에서 시작", child.created and child.tip == moved
              and child.branch == "wayfinder/1008/r1/n1063")
        work = commit_on(repo, child.branch, "b.txt", "child\n")
        same = WB.ensure_child(repo, R, 1, 1063)
        check("자식이 있으면 워커 커밋을 덮지 않는다", not same.created and same.tip == work)
        check("자식의 갈림점 = 출발한 Root 커밋", WB.child_base(repo, R, child.branch) == moved)

        # 시험 머지 — push 0
        calls = []
        trial = WB.trial_merge(repo, R, child.branch, check=lambda tree: calls.append(Path(tree)) or {"ok": True})
        check("시험 머지는 Root 를 움직이지 않는다", trial.ok and trial.merged and not trial.pushed
              and WB.remote_tip(repo, WB.root_branch(R)) == moved, str(trial.as_dict()))
        check("  검사는 머지된 트리에서 돈다", calls and not calls[0].exists())   # 끝난 뒤 트리는 지워진다
        bad = WB.merge_into_root(repo, R, child.branch, check=lambda tree: {"ok": False, "why": "x"}, confirm=True)
        check("검사 실패면 confirm 이어도 push 하지 않는다", not bad.ok and not bad.pushed
              and WB.remote_tip(repo, WB.root_branch(R)) == moved)
        good = WB.merge_into_root(repo, R, child.branch, check=lambda tree: {"ok": True}, confirm=True)
        root1 = WB.remote_tip(repo, WB.root_branch(R))
        check("통과 + confirm 이면 Root 에 push(--no-ff)", good.ok and good.pushed and root1 == good.merged)
        sh(repo, "git", "fetch", "-q", "origin")
        check("  Root 에 자식 커밋이 들어 있다",
              subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", work, root1]).returncode == 0)
        dup = WB.merge_into_root(repo, R, child.branch, confirm=True)
        check("이미 들어간 자식은 already", dup.ok and dup.already and not dup.pushed)

        # 다음 사이클 자식은 전진한 Root 에서
        nxt = WB.ensure_child(repo, R, 2, 1063)
        check("다음 사이클 자식은 전진한 Root tip 에서", nxt.created and nxt.tip == root1)

        # 충돌
        c1 = WB.ensure_child(repo, R, 2, 2001)
        c2 = WB.ensure_child(repo, R, 2, 2002)
        commit_on(repo, c1.branch, "a.txt", "one\n")
        commit_on(repo, c2.branch, "a.txt", "two\n")
        check("첫 자식 머지", WB.merge_into_root(repo, R, c1.branch, confirm=True).pushed)
        root2 = WB.remote_tip(repo, WB.root_branch(R))
        clash = WB.merge_into_root(repo, R, c2.branch, confirm=True)
        check("충돌이면 Root 그대로 · 사유", clash.conflict and not clash.pushed
              and WB.remote_tip(repo, WB.root_branch(R)) == root2)

        # main 반영
        prev = WB.promote_to_main(repo, R, check=lambda tree: {"ok": True})
        check("main 반영 미리보기는 push 0", prev.ok and not prev.pushed and WB.remote_tip(repo, "main") == main0)
        done = WB.promote_to_main(repo, R, check=lambda tree: {"ok": True}, confirm=True)
        check("confirm 이면 main 에 반영", done.pushed and WB.remote_tip(repo, "main") == done.merged)
        listed = WB.remote_branches(repo, "wayfinder/1008")
        check("원격 목록", WB.root_branch(R) in listed and "wayfinder/1008/r2/n2001" in listed)
        check("작업 클론에 남은 임시 worktree 없음",
              len(sh(repo, "git", "worktree", "list").splitlines()) == 1)


def heads(bare: Path) -> dict:
    out = sh(bare, "git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/")
    return dict(line.split() for line in out.splitlines() if line.strip())


def test_prune_remote() -> None:
    """`#1070` — main 도달 가능한 이 Root 의 브랜치만 지운다 · 도달 불가·규약 밖·다른 Root 는 남긴다."""
    with tempfile.TemporaryDirectory() as name:
        bare, repo = world(Path(name))
        WB.ensure_root(repo, R)
        merged = WB.ensure_child(repo, R, 1, 1063)
        commit_on(repo, merged.branch, "n.txt", "n\n")
        WB.merge_into_root(repo, R, merged.branch, confirm=True)
        old = "wayfinder/1008/n1064"                                   # #1068 이전 이름
        sh(repo, "git", "push", "-q", "origin", f"origin/{WB.root_branch(R)}:refs/heads/{old}")
        stray = WB.ensure_child(repo, R, 1, 1065)
        commit_on(repo, stray.branch, "s.txt", "unmerged\n")             # main 에 안 들어갈 커밋
        sh(repo, "git", "push", "-q", "origin", "origin/main:refs/heads/wayfinder/1008/human")   # 규약 밖
        sh(repo, "git", "push", "-q", "origin", "origin/main:refs/heads/wayfinder/999/root")     # 다른 Root
        promoted = WB.promote_to_main(repo, R, confirm=True)
        check("준비: Root 가 main 에 들어갔다", promoted.pushed, str(promoted.as_dict()))
        before = heads(bare)

        dry = WB.prune_remote(repo, R)
        check("미리보기는 쓰기 0", heads(bare) == before)
        planned = {b for b, _ in dry.planned}
        check("미리보기 — 도달 가능한 Root·사이클 자식·옛 노드 브랜치가 지울 것",
              planned == {WB.root_branch(R), merged.branch, old}, str(dry.as_dict()))
        kept = {b: why for b, _, why in dry.kept}
        check("도달 불가 자식은 남기고 이유", stray.branch in kept and "병합되지 않았다" in kept[stray.branch], str(kept))
        check("규약 밖 이름은 남긴다", "wayfinder/1008/human" in kept, str(kept))
        check("다른 Root 는 후보도 아니다", not any(b.startswith("wayfinder/999/") for b in planned | set(kept)))

        done = WB.prune_remote(repo, R, confirm=True)
        after = heads(bare)
        check("적용 — 지울 것만 지웠다", done.ok and {b for b, _ in done.deleted} == planned
              and not (planned & set(after)), str(done.as_dict()))
        check("적용 — 남길 것은 그대로", {stray.branch, "wayfinder/1008/human", "wayfinder/999/root", "main"}
              <= set(after), str(after))
        again = WB.prune_remote(repo, R, confirm=True)
        check("다시 불러도 멱등(지울 것 0)", again.ok and not again.planned and not again.deleted, str(again.as_dict()))

        sh(repo, "git", "push", "-q", "origin", f"origin/main:refs/heads/{WB.root_branch(R)}")
        seen = WB.prune_remote(repo, R)
        tip = dict(seen.planned).get(WB.root_branch(R), "")
        commit_on(repo, WB.root_branch(R), "late.txt", "late\n")          # 판정 뒤 Root 가 움직였다
        raced = WB.prune_remote(repo, R, base_tip=tip, confirm=True)
        check("판정 뒤 움직인 브랜치는 지우지 않는다(도달 불가로 남김)",
              WB.root_branch(R) in heads(bare) and WB.root_branch(R) not in {b for b, _ in raced.deleted},
              str(raced.as_dict()))
        empty = WB.prune_remote(repo, R, base="nope")
        check("기준 브랜치가 없으면 오류로 멈춘다(지움 0)", not empty.ok and not empty.deleted, str(empty.as_dict()))


def test_fetch_failure_is_trial_1304() -> None:
    """`#1304` R560-3 — fetch 실패도 예외가 아니라 Trial(error) 로 돌아온다(다른 git 실패와 같은 모양)."""
    orig_tip, orig_git = WB.remote_tip, WB._git

    def fake_git(repo, *args, check=True):
        if args[0] == "fetch":
            raise WB.BranchError("git fetch --quiet origin 실패(rc=128) — 대역")
        return orig_git(repo, *args, check=check)
    WB.remote_tip = lambda repo, branch, remote="origin": "c" * 40
    WB._git = fake_git
    try:
        try:
            t = WB.trial_merge(Path("/nonexistent"), R, WB.child_branch(R, 1, 7))
            check("#1304 fetch 실패 → Trial(error) · 머지·push 0", "fetch" in (t.error or "")
                  and not t.ok and not t.merged and not t.pushed, str(t.as_dict()))
        except WB.BranchError as e:
            check("#1304 fetch 실패 → Trial(error)", False, f"예외 전파: {e}")
    finally:
        WB.remote_tip, WB._git = orig_tip, orig_git


def test_independent_module() -> None:
    src = Path(WB.__file__).read_text(encoding="utf-8")
    names = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(("." * node.level) + (node.module or ""))
    banned = [n for n in names if any(b in n for b in ("work", "redmine", "issue_lock", "wayfinder_dispatch"))]
    check("work·Redmine·일감 잠금을 import 하지 않는다", not banned, str(banned))


def main() -> int:
    for fn in (test_names, test_root_and_children, test_prune_remote, test_fetch_failure_is_trial_1304,
               test_independent_module):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_wayfinder_branches: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
