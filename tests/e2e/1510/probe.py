"""`#1510` K3 — 윈도우 PC 의 임시 폴더에서 도는 쪽. `k3_windows.py` 가 복사해 부르고, 결과를 JSON 한 줄로 받는다.

    python probe.py folder     임시 저장소를 만들고 배달된 명령과 훅을 부른다
    python probe.py worker     정리할 임시 저장소를 만들고 브랜치의 커밋을 알려 준다
"""
import json
import os
import subprocess
import sys
from pathlib import Path

BOX = Path(__file__).resolve().parent
BARE, ROOT, SIDE = BOX / "bare.git", BOX / "NS", BOX / "side"
WORK = "e2e-1510"
BASE = f"task/{WORK}/base"
WHO = ("-c", "user.name=ax-e2e", "-c", "user.email=ax-e2e@example.invalid", "-c", "init.defaultBranch=main")


def git(*args, at=ROOT) -> str:
    r = subprocess.run(["git", *WHO, "-C", str(at), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"git {' '.join(args)} — {r.stderr[-300:]}")
    return r.stdout.strip()


def commit(files: dict, name: str) -> str:
    """지금 브랜치에 커밋한다."""
    for rel, text in files.items():
        (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / rel).write_text(text, encoding="utf-8")
        git("add", "-f", rel)
    git("commit", "-q", "-m", name)
    return git("rev-parse", "HEAD")


def alone(name: str, parent: str = "main") -> str:
    """브랜치 없이 커밋 하나를 만든다."""
    return git("commit-tree", f"{parent}^{{tree}}", "-p", parent, "-m", name)


def start() -> str:
    git("init", "-q", "--bare", str(BARE), at=BOX)
    git("clone", "-q", str(BARE), str(ROOT), at=BOX)
    git("switch", "-q", "-c", "main") if git("branch", "--show-current") != "main" else None
    first = commit({"README.md": "x\n", "AxProbe.uproject": "{}\n", "Config/DefaultGame.ini": "[a]\n", "Source/a.cpp": "// a\n"}, "first")
    git("push", "-q", "origin", "main")
    return first


def at() -> list:
    return [git("branch", "--show-current"), git("rev-parse", "HEAD")]


def tip(name: str) -> str:
    return git("for-each-ref", "--format=%(objectname)", f"refs/heads/{name}")


def folder() -> dict:
    first = start()
    for name in (".ax", ".claude"):
        (BOX / name).rename(ROOT / name)
    (ROOT / ".git/info/exclude").write_text(".ax/\n.claude/\nlocal.ini\n", encoding="utf-8")
    mine, env = ROOT / "local.ini", {**os.environ, "PYTHONIOENCODING": "utf-8"}

    def run(*args) -> tuple:
        r = subprocess.run([sys.executable, "-B", ".ax/lib/axmaster/clientside/ticket_folder.py", *args], cwd=ROOT, env=env,
                           capture_output=True)
        said = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        out["said"].append([*args, r.returncode, said])
        return r.returncode, said

    def hook(rel: str) -> str:
        given = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "cwd": str(ROOT), "tool_input": {"file_path": str(ROOT / rel)}}
        r = subprocess.run([sys.executable, "-B", str(ROOT / ".claude/hooks/source_guard.py")], input=json.dumps(given).encode(),
                           capture_output=True, timeout=60)
        inner = (json.loads(r.stdout) if r.stdout.strip() else {}).get("hookSpecificOutput", {})
        out["said"].append(["hook", rel, r.returncode, inner])
        return inner.get("permissionDecision") or ("note" if inner.get("additionalContext") else "")

    out = {"said": []}
    git("switch", "-q", "-c", "made")
    there = commit({"local.ini": "theirs\n"}, "asset")
    git("push", "-q", "origin", f"made:refs/heads/{BASE}")
    git("switch", "-q", "main")
    git("branch", "-q", "-D", "made")

    mine.write_text("mine\n", encoding="utf-8")
    rc, said = run("work", WORK)
    out["무시 파일 · 새 브랜치"] = (rc == 1 and "local.ini" in said and at() == ["main", first] and not tip(BASE)
                            and mine.read_text(encoding="utf-8") == "mine\n")
    git("branch", "-q", BASE, first)
    rc, said = run("work", WORK)
    out["무시 파일 · 있던 브랜치"] = (rc == 1 and "local.ini" in said and at() == ["main", first] and tip(BASE) == first
                             and mine.read_text(encoding="utf-8") == "mine\n")
    mine.unlink()
    git("worktree", "add", "-q", str(SIDE), BASE)
    rc, said = run("work", WORK)
    out["다른 폴더가 쓰는 브랜치"] = rc == 1 and "side" in said and tip(BASE) == first and not git("status", "--porcelain", at=SIDE)
    git("worktree", "remove", str(SIDE))
    rc, said = run("work", WORK)
    out["막을 것이 없으면 바뀜"] = rc == 0 and at() == [BASE, there]

    out["끊겨도 분산작업 브랜치의 Source 는 막음"] = hook("Source/a.cpp") == "deny"
    out["끊기면 Config 는 알리기만 함"] = hook("Config/DefaultGame.ini") == "note"
    git("switch", "-q", "-c", "issue/7")
    out["끊기면 일감 브랜치의 Source 는 알리기만 함"] = hook("Source/a.cpp") == "note"
    git("switch", "-q", BASE)

    left, right = alone("mine", first), alone("theirs", first)
    git("push", "-q", "origin", f"{right}:refs/heads/main")
    git("branch", "-q", "-f", "main", left)
    rc, said = run("main")
    out["갈라진 브랜치"] = rc == 1 and at() == [BASE, there] and tip("main") == left
    return out


def worker() -> dict:
    first = start()
    lost, mine = alone("lost", first), alone("mine", first)
    names = {"r1/in": first, "r1/lost": lost, "r1/used": first, "other": lost, "mine": mine}
    for name, sha in names.items():
        git("branch", "-q", f"task/{WORK}/{name}", sha)
    git("worktree", "add", "-q", str(SIDE), f"task/{WORK}/r1/used")
    return {"tips": {f"task/{WORK}/{n}": s for n, s in names.items()}}


if __name__ == "__main__":
    print(json.dumps({"folder": folder, "worker": worker}[sys.argv[1]]()))
