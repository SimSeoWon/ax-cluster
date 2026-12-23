"""`#1375` K4 (E2E) — 웨이파인더 명령을 임시 원격에서 끝까지 돌리고, 운영 Gitea 는 미리보기만 한다.

임시 bare 원격: Root 만들기 → 자식 만들기 → 워커 커밋 → Root 머지 → main 반영 → 원격 정리.
운영 Gitea: `#1314` 정리 미리보기(--confirm 없음) 전후의 브랜치 목록이 같아야 한다.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROOT, NODE, LIVE_ROOT = 1008, 7, 1314
CHILD = (f"from master import wayfinder_branches as W; import sys; "
         f"print(W.ensure_child(sys.argv[1], {ROOT}, 1, {NODE}).branch)")


def git(cwd, *args) -> str:
    return subprocess.run(["git", "-c", "user.name=w", "-c", "user.email=w@w", "-C", str(cwd), *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def tool(*args) -> dict:
    p = subprocess.run([sys.executable, "-B", "-m", "master.wayfinder_branches", *map(str, args)],
                       cwd=REPO, capture_output=True, text=True, timeout=300)
    print(p.stderr.strip())
    if p.returncode != 0:
        raise SystemExit(f"{args} rc={p.returncode}\n{p.stdout}")
    return json.loads(p.stdout)


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"실패: {what}")


def cycle(tmp: Path) -> None:
    bare, repo = tmp / "origin.git", tmp / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "clone", "-q", str(bare), str(repo)], check=True, capture_output=True)
    (repo / "a.txt").write_text("a\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "push", "-q", "origin", "HEAD:refs/heads/main")
    need(tool("root", ROOT, "--repo", repo, "--confirm")["created"], "Root 만들기")
    child = subprocess.run([sys.executable, "-B", "-c", CHILD, str(repo)], cwd=REPO, check=True,
                           capture_output=True, text=True).stdout.strip()
    git(repo, "fetch", "-q", "origin")
    git(repo, "checkout", "-q", "--detach", f"origin/{child}")
    (repo / "b.txt").write_text("b\n")
    git(repo, "add", "b.txt")
    git(repo, "commit", "-q", "-m", "work")
    git(repo, "push", "-q", "origin", f"HEAD:refs/heads/{child}")
    need(tool("merge", ROOT, child, "--repo", repo, "--no-check", "--confirm")["pushed"], "Root 머지")
    need(tool("promote", ROOT, "--repo", repo, "--no-check", "--confirm")["pushed"], "main 반영")
    need(len(tool("prune", ROOT, "--repo", repo, "--confirm")["deleted"]) == 2, "원격 정리")
    need(git(bare, "for-each-ref", "--format=%(refname:short)", "refs/heads") == "main", "main 만 남는다")
    need(git(bare, "show", "main:b.txt") == "b", "워커 내용이 main 에 있다")
    need(git(bare, "log", "-1", "--format=%an <%ae>", "main") == "AX Master <ax-master@localhost>", "머지 신원")
    print("사이클 완료")


def live() -> None:
    before = git(REPO, "ls-remote", "--heads", "origin")
    need(bool(before), "운영 원격 목록이 비었다")
    seen = tool("prune", LIVE_ROOT)
    need(not seen["confirmed"] and not seen["deleted"] and not seen["errors"], "미리보기만 한다")
    after = git(REPO, "ls-remote", "--heads", "origin")
    changed = len(set(before.splitlines()) ^ set(after.splitlines()))
    print(f"운영 원격 브랜치 {len(before.splitlines())}개")
    need(changed == 0, f"운영 브랜치 변화 {changed}")
    print("운영 브랜치 변화 0")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ax-1375-") as td:
        cycle(Path(td))
    live()
