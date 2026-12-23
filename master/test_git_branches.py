"""`#1375` — 원격 브랜치 공용 동작 (실물 git: bare 원격 + 클론).

지키는 계약: 있는 브랜치는 손대지 않는다 · 거절 사유가 있으면 push 0 · 충돌하면 트리를 되돌린다 ·
팁이 움직인 브랜치는 지우지 않는다 · 프로젝트의 다른 모듈을 import 하지 않는다.

`python3 master/test_git_branches.py`
"""
from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import git_branches as GB                             # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Repo:
    def __init__(self, tmp: Path):
        self.bare, self.path = tmp / "origin.git", tmp / "repo"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.bare)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.bare), str(self.path)], check=True,
                       capture_output=True)
        self.base = self.commit("a.txt", "a\n")
        self.git("push", "-q", "origin", "HEAD:refs/heads/main")

    def rc(self, *args) -> tuple:
        p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(self.path),
                            *args], capture_output=True, text=True)
        return p.returncode, (p.stdout + p.stderr).strip()

    def git(self, *args) -> str:
        rc, out = self.rc(*args)
        if rc != 0:
            raise RuntimeError(out)
        return out

    def commit(self, name: str, text: str) -> str:
        (self.path / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", name)
        return self.git("rev-parse", "HEAD")

    def side(self, name: str, text: str) -> str:
        self.git("checkout", "-q", "--detach", self.base)
        return self.commit(name, text)

    def tip(self, branch: str) -> str:
        out = self.git("ls-remote", "--heads", "origin", f"refs/heads/{branch}")
        return out.split()[0] if out else ""


def test_create() -> None:
    with tempfile.TemporaryDirectory() as td:
        r = Repo(Path(td))
        steps: list = []

        def make(sha, refuse=""):
            return GB.create_branch(r.git, "origin", "x/1", sha, tip=lambda: r.tip("x/1"),
                                    before_push=lambda: steps.append(1) or refuse, quiet=True)
        no = make(r.base, "가드 없음")
        check("거절 사유가 있으면 만들지 않는다", no.refused == "가드 없음" and not no.created
              and r.tip("x/1") == "", str(no))
        made = make(r.base)
        check("만든다", made.created and made.tip == r.base == r.tip("x/1"), str(made))
        other, before = r.side("b.txt", "b\n"), len(steps)
        again = make(other)
        check("있으면 손대지 않고 그 팁을 준다", not again.created and again.tip == r.base == r.tip("x/1"))
        check("있으면 push 준비도 부르지 않는다", len(steps) == before)
        try:
            GB.create_branch(r.git, "origin", "x/2", "f" * 40, tip=lambda: "", before_push=lambda: None)
            check("push 실패는 넘긴 함수의 예외로 나온다", False)
        except RuntimeError:
            check("push 실패는 넘긴 함수의 예외로 나온다", r.tip("x/2") == "")


def test_merge() -> None:
    with tempfile.TemporaryDirectory() as td:
        r = Repo(Path(td))
        one, clash = r.side("n.txt", "1\n"), r.side("n.txt", "2\n")
        r.git("checkout", "-q", "--detach", r.base)
        rc, _ = GB.merge_one(r.rc, one, "제목", "본문")
        head = r.git("rev-parse", "HEAD")
        check("빨리감기 대신 머지 커밋을 만든다", rc == 0
              and r.git("log", "-1", "--format=%P").split() == [r.base, one])
        check("글은 문단으로 들어간다", r.git("log", "-1", "--format=%B").strip() == "제목\n\n본문")
        rc, out = GB.merge_one(r.rc, clash, "충돌")
        check("충돌은 rc 와 출력으로 알린다", rc != 0 and bool(out))
        check("충돌하면 트리를 되돌린다", r.git("rev-parse", "HEAD") == head
              and r.git("status", "--porcelain") == ""
              and r.rc("rev-parse", "-q", "--verify", "MERGE_HEAD")[0] != 0)


def test_delete() -> None:
    with tempfile.TemporaryDirectory() as td:
        r = Repo(Path(td))
        moved = r.side("m.txt", "m\n")
        r.git("push", "-q", "origin", f"{moved}:refs/heads/x/1")
        rc, out = GB.delete_branch(r.rc, "origin", "x/1", r.base)
        check("팁이 다르면 지우지 않는다", rc != 0 and r.tip("x/1") == moved, out)
        rc, out = GB.delete_branch(r.rc, "origin", "x/1", moved, quiet=True)
        check("팁이 같으면 지운다", rc == 0 and r.tip("x/1") == "", out)
        check("다른 브랜치는 그대로다", r.tip("main") == r.base)


def test_standalone() -> None:
    tree = ast.parse(Path(GB.__file__).read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    froms = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    names |= {(n.module or "").split(".")[0] for n in froms}
    check("표준 라이브러리만 쓴다", names <= {"__future__", "dataclasses", "typing"}
          and not any(n.level for n in froms), str(names))


if __name__ == "__main__":
    for fn in (test_create, test_merge, test_delete, test_standalone):
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_git_branches: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
