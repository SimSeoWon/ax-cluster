"""요청자 기계(`.33`)의 작업 폴더를 분산작업 브랜치나 메인 브랜치의 최신으로 바꾼다 (`#1498`).

    py .ax/lib/axmaster/clientside/ticket_folder.py work <work_id>     그 작업의 분산작업 브랜치로
    py .ax/lib/axmaster/clientside/ticket_folder.py main               메인 브랜치로

등록한 뒤에는 이 명령을 부르고, 머지 · 커밋 올리기 · 되돌리기 · 메인 브랜치 적용 뒤에는 그 명령이 `follow` 를 부른다.

사용자의 것을 잃지 않는 때에만 바꾼다. 커밋하지 않은 변경이 있거나 이 폴더로 언리얼 에디터가 켜져 있으면 그대로 두고 까닭을
알린다. 무시 대상인 파일이 덮이거나, 브랜치가 원격과 갈라졌거나, 다른 작업 폴더가 그 브랜치를 쓸 때도 같다(`#1510`). 정리한 뒤
같은 명령을 다시 부르면 된다. 앞으로만 옮기고, 올리지 않은 커밋은 그대로 둔다. git 설정은 바꾸지 않는다.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve()
REMOTE, MAIN = "origin", "main"
LONG = 1800                          # 에셋을 받는 git 의 제한 시간(초)
KEEP = "--no-overwrite-ignore"       # 무시 대상인 파일도 덮지 않고 멈춘다 (`#1510`)
SHOWN = 5                            # 까닭에 적을 파일의 수
EDITORS = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter "
           "\"Name LIKE 'UnrealEditor%'\" -ErrorAction Stop | ForEach-Object { 'editor ' + $_.CommandLine }")


class FolderError(RuntimeError):
    """작업 폴더를 바꿀 수 없다. 사유는 사람이 읽는 문장이다."""


def base_of(work_id: str) -> str:
    """그 작업의 분산작업 브랜치."""
    return f"task/{work_id}/base"


def editors() -> list[str]:
    """켜져 있는 언리얼 에디터의 명령줄. 알 수 없으면 `FolderError`."""
    if os.name != "nt":
        return []
    try:
        got = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", EDITORS], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise FolderError(f"언리얼 에디터가 켜져 있는지 확인하지 못했다 — {type(e).__name__}") from e
    if got.returncode:
        raise FolderError(f"언리얼 에디터가 켜져 있는지 확인하지 못했다 — {got.stderr.strip()[:160]}")
    return [ln.removeprefix("editor").strip() for ln in got.stdout.splitlines() if ln.startswith("editor")]


def opens(line: str, root: Path, project: str) -> bool:
    """그 명령줄의 에디터가 이 폴더를 열었나. 명령줄을 읽을 수 없거나 이름이 같은 상대 경로면 열었다고 본다."""
    said, here = line.replace("\\", "/").lower(), str(root).replace("\\", "/").rstrip("/").lower() + "/"
    if not said or here in said or re.search(rf"(?<![\w/.-]){re.escape(project.lower())}(?![\w-])", said):
        return True
    paths = [word.strip('"').rpartition("=")[2] for word in re.findall(r'"[^"]*"|[^\s"]+', said)]
    return any(p.rpartition("/")[2] == f"{project.lower()}.uproject" and not re.match(r"(?:[a-z]:)?/", p)
               for p in paths)                             # 상대 경로는 어느 폴더인지 알 수 없어 이름만 본다


class Folder:
    """작업 폴더 하나. `git_rc(폴더, *인자, timeout=)` 는 (종료 코드, 출력)을 준다."""

    def __init__(self, root: Path, git_rc):
        self.root, self._rc = Path(root), git_rc

    def ok(self, *args: str) -> bool:
        return self._rc(self.root, *args, timeout=LONG)[0] == 0

    def git(self, *args: str) -> str:
        rc, said = self._rc(self.root, *args, timeout=LONG)
        if rc != 0:
            raise FolderError(f"git {args[0]} 실패 — {said.strip()[-300:]}")
        return said.strip()

    def now(self) -> str:
        """지금 브랜치. 브랜치가 아니면 빈 글."""
        return self.git("branch", "--show-current")

    def check(self) -> None:
        """바꿔도 잃을 것이 없나. 아니면 `FolderError`."""
        rows = [r for r in self.git("-c", "core.quotepath=false", "status", "--porcelain").splitlines() if r.strip()]
        if rows:
            names = ", ".join(r.strip().partition(" ")[2].strip() for r in rows[:SHOWN])
            raise FolderError(f"커밋하지 않은 변경이 {len(rows)}개 있다 — {names}" + (" …" if len(rows) > SHOWN else ""))
        project = next((p.stem for p in self.root.glob("*.uproject")), "")
        if project and any(opens(ln, self.root, project) for ln in editors()):
            raise FolderError("이 폴더로 언리얼 에디터가 켜져 있다 — 에디터를 닫는다")
        if not self.now() and not self.git("for-each-ref", "--contains", "HEAD", "--count=1"):
            raise FolderError("어느 브랜치에도 없는 커밋 위에 있다 — 브랜치를 만들어 둔 뒤 바꾼다")

    def used(self, ref: str) -> str:
        """그 브랜치를 쓰는 작업 폴더. 없으면 빈 글."""
        path = ""
        for ln in self.git("worktree", "list", "--porcelain").splitlines():
            if ln.startswith("worktree "):
                path = ln.removeprefix("worktree ")
            elif ln == f"branch {ref}":
                return path
        return ""

    def move(self, branch: str, here: str, there: str) -> None:
        """있던 로컬 브랜치를 원격의 최신으로 맞추고 옮겨 간다. 옮기지 못하면 브랜치도 되돌린다."""
        other = self.used(here)
        if other:
            raise FolderError(f"다른 작업 폴더가 `{branch}` 를 쓰고 있다 — {other}")
        old, new = self.git("rev-parse", here), self.git("rev-parse", there)
        behind = self.ok("merge-base", "--is-ancestor", old, new)
        if not behind and not self.ok("merge-base", "--is-ancestor", new, old):
            raise FolderError(f"로컬 브랜치 `{branch}` 는 원격과 갈라졌다 — 원격에 올리지 않은 커밋이 "
                              f"{self.git('rev-list', '--count', f'{new}..{old}')}개 있고 원격에도 새 커밋이 있다")
        if behind:                                          # 옮겨 간 뒤에 다시 받지 않게 먼저 맞춘다
            self.git("update-ref", here, new, old)
        try:
            self.git("switch", "-q", KEEP, branch)
        except (FolderError, OSError, subprocess.TimeoutExpired):
            if behind and self.now() != branch:
                self.git("update-ref", here, old, new)
            raise

    def to(self, branch: str) -> str:
        """`branch` 의 최신으로 바꾼다 → 알릴 말."""
        self.check()
        there, here = f"refs/remotes/{REMOTE}/{branch}", f"refs/heads/{branch}"
        if not self.ok("fetch", "-q", REMOTE, f"+refs/heads/{branch}:{there}"):
            raise FolderError(f"원격에서 `{branch}` 를 받지 못했다")
        if not self.ok("rev-parse", "--verify", "-q", here):
            self.git("switch", "-q", KEEP, "--no-track", "-c", branch, there)
        elif self.now() != branch:
            self.move(branch, here, there)
        elif self.ok("merge-base", "--is-ancestor", "HEAD", there):
            self.git("merge", "-q", "--ff-only", KEEP, there)
        out = f"작업 폴더는 `{branch}` {self.git('rev-parse', 'HEAD')[:12]} 이다."
        mine = self.git("rev-list", "--count", f"{there}..HEAD")
        if mine == "0":
            return out
        return out + f" 원격에 올리지 않은 커밋이 {mine}개 있다." + (
            "" if self.ok("merge-base", "--is-ancestor", there, "HEAD") else " 원격의 새 커밋은 합치지 않았다.")


def follow(root, git_rc, work_id: str, *, home: bool = False) -> str:
    """명령이 끝난 뒤 작업 폴더를 맞춘다 → 알릴 말. 바꾸지 못해도 명령의 결과는 그대로라 예외를 내지 않는다.

    다른 일을 하던 브랜치면 그대로 둔다. `home` 이면 메인 브랜치로 돌아간다.
    """
    f, again = Folder(root, git_rc), f"ticket_folder.py {'main' if home else f'work {work_id}'}"
    try:
        now = f.now()
        if now not in ("", MAIN, base_of(work_id)):
            return f"작업 폴더는 다른 일을 하던 `{now}` 그대로 뒀다. 바꾸려면 `{again}` 을 부른다."
        return f.to(MAIN if home else base_of(work_id))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return f"작업 폴더는 바꾸지 않았다 — {str(e)[:400]}. 정리한 뒤 `{again}` 을 부르면 바뀐다."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ticket_folder.py", description="작업 폴더를 분산작업 브랜치나 메인 브랜치로 바꾸기")
    ap.add_argument("where", choices=("work", "main"))
    ap.add_argument("work_id", nargs="?", default="")
    ap.add_argument("--root", default=".", help="이 프로젝트의 체크아웃. 비우면 지금 폴더")
    ns = ap.parse_args(argv)
    spec = importlib.util.spec_from_file_location("ax_ticket_close", HERE.with_name("ticket_close.py"))
    close = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(close)
    close._module("utf8").enforce()
    if (ns.where == "work") != bool(re.fullmatch(r"[\w.-]+", ns.work_id)):
        print("멈췄다 — work 에는 작업 번호를 주고, main 에는 주지 않는다")
        return 2

    def run() -> int:
        folder = Folder(Path(ns.root).resolve(), close._module("work.coordinator")._git_rc)
        print(folder.to(base_of(ns.work_id) if ns.where == "work" else MAIN))
        return 0
    return close.safely(run)


if __name__ == "__main__":
    raise SystemExit(main())
