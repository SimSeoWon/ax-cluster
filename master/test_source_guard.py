"""`#1479` — 일감을 시작하지 않고는 요청자의 Claude 가 소스를 고치지 못한다.

명령 글에서 고치는 자리를 읽는 규칙을 보고, 배달되는 파일만으로 훅을 따로 띄워 실제 서버 경로의 답으로 막고 여는지
본다. 임시 저장소와 임시 큐를 쓴다. 실행: .venv/bin/python master/test_source_guard.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
HOOKS = REPO / "master" / "client" / "workshop" / "hooks"
sys.path[:0] = [str(REPO), str(REPO / "master"), str(HOOKS)]

import source_guard as G                            # noqa: E402
import test_main_apply as MA                        # noqa: E402
import test_work_tickets as T                       # noqa: E402
from master import issue_lock                       # noqa: E402
from master.client import bundle, spec              # noqa: E402

RIG, check = T.RIG, T.check
REL = ".claude/hooks/source_guard.py"


def test_commands():
    with tempfile.TemporaryDirectory(prefix="ax-1479-") as td:
        root = os.path.realpath(td)
        os.makedirs(root + "/Source/NS")
        place = G.Place(root, windows=False)

        def seen(cmd, cwd=root, tool="Bash"):
            return G.target(tool, {"command": cmd}, cwd, place)[0]
        for cmd in ("echo 1 > Source/NS/a.cpp", "echo 1 >> Config/DefaultGame.ini", "sed -i 's/a/b/' Source/NS/a.cpp",
                    "sed -i.bak -e 's/a/b/' Source/NS/*.cpp", "cp /tmp/a.cpp Source/NS/", "mv Source/NS/a.cpp /tmp/",
                    "rm -rf Source", "rm -rf ./", "touch Source/NS/new.h", "cat x | tee Source/NS/a.cpp",
                    "cat > Source/NS/a.cpp <<'EOF'\nint a;\nEOF", "cd Source/NS && sed -i s/a/b/ a.cpp",
                    "cd /tmp; cd " + root + "/Source; echo 1 > a.cpp", "git status && rm Source/NS/a.cpp",
                    'echo 1 > "$CLAUDE_PROJECT_DIR/Source/a.h"', "echo 1 > $PWD/Source/a.h", "git rm Source/NS/a.cpp",
                    "git mv Source/NS/a.cpp Source/NS/b.cpp", "perl -pi -e 's/a/b/' Source/NS/a.cpp",
                    "grep -rl Foo Source | xargs sed -i 's/Foo/Bar/g'", "find Source -name '*.tmp' -delete",
                    "find Source -name '*.h' -exec sed -i 's/a/b/' {} +", "echo $(rm Source/NS/a.cpp)",
                    "find . -name '*.tmp' -delete", "find . -exec rm {} +", "find -name '*.tmp' -delete", "find ./ -delete",
                    "find . -name '*.h' | xargs sed -i s/a/b/"):
            check(f"고치는 명령 — {cmd[:48]}", bool(seen(cmd)), cmd)
        for cmd in ("cat Source/NS/a.cpp", "grep -rn Foo Source", "grep -rl Foo Source > /tmp/list.txt",
                    "sed -n 1,20p Source/NS/a.cpp", "cp Source/NS/a.cpp /tmp/", "git diff -- Source", "git add Source/NS/a.cpp",
                    "git commit -m 'Source 를 고쳤다 > 끝'", "echo 1 > docs/a.md", "rm -rf Saved", "echo 1 > SourceArt/a.txt",
                    "find Source -name '*.h' -exec grep -in foo {} +", "find Source -name '*.h' -print", "rm -rf /tmp/x",
                    "git switch issue/7", "echo 1 > Content/a.txt", "find docs -name '*.tmp' -delete", "find . -name '*.h' -print",
                    "find Saved -newer Source -delete", "find . -name '*.h' | xargs grep foo", "ls Source 2>/dev/null", "echo '", "echo 1 > $X/a.h"):
            check(f"고치지 않는 명령 — {cmd[:48]}", not seen(cmd), seen(cmd))
        check("움직인 자리에서도 읽는다", seen("echo 1 > a.cpp", root + "/Source/NS") == "Source/NS/a.cpp")
        for cmd in ("Set-Content Source\\NS\\a.cpp 'x'".replace("\\", "/"), "'x' | Out-File -FilePath Source/a.h",
                    "'x' > Source/a.h", "Remove-Item Source/a.h", "Copy-Item /tmp/a.h Source/a.h", "cd Source; ni a.h",
                    "Copy-Item -Destination Source/a.h -Path docs/a.h", "cp -Dest Source -Recurse docs/a.h",
                    "Copy-Item -Path docs/a.h Source/a.h", "Copy-Item docs/a.h Source/a.h -Force", "cd Source; cp /tmp/a.h",
                    "Copy-Item docs/a.h -Destination:Source/a.h", "Set-Content -Value 'x' -Path Source/a.h",
                    "Set-Content -Encoding utf8 Source/a.h 'x'", "New-Item -Path . -Name Source/a.h", "Out-File Source/a.h -Append",
                    "Remove-Item -Recurse -Force Source", "Move-Item Source/a.h docs/a.h", "Move-Item docs/a.h Source/a.h",
                    "Rename-Item Source/a.h b.h", "'x' | Set-Content -LiteralPath Source/a.h", "rm -rf Source"):
            check(f"PowerShell 이 고친다 — {cmd}", bool(seen(cmd, tool="PowerShell")), cmd)
        for cmd in ("Get-Content Source/a.h", "Copy-Item Source/a.h /tmp/a.h", "Select-String foo Source/a.h > out.txt",
                    "Set-Content docs/list.txt 'Source/a.h'", "Set-Content -Path docs/list.txt -Value 'Source/a.h'",
                    "Add-Content docs/list.txt -Value Source/a.h", "Copy-Item -Path Source/a.h -Destination docs/a.h",
                    "Copy-Item -Destination docs -Path Source/a.h", "New-Item docs/a.md -Value 'Source/a.h'",
                    "Remove-Item docs/* -Exclude Source/a.h", "'Source/a.h' | Out-File docs/list.txt"):
            check(f"PowerShell 이 고치지 않는다 — {cmd}", not seen(cmd, tool="PowerShell"), cmd)
        for cmd, tool, want in (
                ("git switch main && echo 1 > Source/a.h", "Bash", True), ("git checkout main; rm Source/a.h", "Bash", True),
                ("git switch issue/7 && sed -i s/a/b/ Source/a.h", "Bash", True), ("git switch -c x\ntouch Source/a.h", "Bash", True),
                ("git checkout -b x && touch Source/a.h", "Bash", True), ("git switch - && touch Source/a.h", "Bash", True),
                ("git -c a.b=c switch main && touch Source/a.h", "Bash", True), ("(git switch main); touch Source/a.h", "Bash", True),
                ("echo $(git switch main); touch Source/a.h", "Bash", True),
                ("git switch main; Set-Content Source/a.h 1", "PowerShell", True),
                ("git checkout main && Remove-Item Source/a.h", "PowerShell", True),
                ("echo 1 > Source/a.h && git switch main", "Bash", False), ("Set-Content Source/a.h 1; git switch main", "PowerShell", False),
                ("git status && touch Source/a.h", "Bash", False), ("git checkout -- docs/a.md && touch Source/a.h", "Bash", False),
                ("git checkout Source/NS && touch Source/a.h", "Bash", False), ("git checkout . && touch Source/a.h", "Bash", False),
                ("git checkout main docs/a.md && touch Source/a.h", "Bash", False),
                ("git -C /tmp/other switch main && touch Source/a.h", "Bash", False),
                ("echo 'git switch main' && touch Source/a.h", "Bash", False)):
            got = G.target(tool, {"command": cmd}, root, place)
            check(f"브랜치를 바꾼 뒤 고치는가 {want} — {cmd[:48]!r}", bool(got[0]) and got[1] is want, str(got))
        for cmd, tool, want in (                         # `#1497` — (고치는 자리가 있나, 옮긴 뒤인가)
                ("echo a > Source/a.h && git switch main && echo b > Source/b.h", "Bash", (True, True)),
                ("echo a > Config/a.ini && git switch main && echo b > Source/b.h", "Bash", (True, True)),
                ("echo $(touch Source/a.h; git switch main; touch Source/b.h)", "Bash", (True, True)),
                ("Set-Content Source/a.h x; git switch main; Set-Content Source/b.h y", "PowerShell", (True, True)),
                ("touch Source/a.h; git switch main; touch docs/b.md", "Bash", (True, False)),
                ("find docs -type f -exec cp {} Source/ \\;", "Bash", (True, False)),
                ("find docs -exec grep -q x {} \\; -exec cp {} Source/ \\;", "Bash", (True, False)),
                ("find docs -exec cp -t Source {} +", "Bash", (True, False)),
                ("find docs -execdir cp {} ../Source/ ';'", "Bash", (True, False)),
                ("find Source -ok rm {} \\;", "Bash", (True, False)), ("find Source -okdir rm {} \\;", "Bash", (True, False)),
                ("find Source -exec mv {} docs/ \\;", "Bash", (True, False)),
                ("find Source -type f -exec cp {} docs/ \\;", "Bash", (False, False)),
                ("find docs -exec rm {} \\; && ls Source", "Bash", (False, False)),
                ("Set-Content -Path docs/list.txt,Source/a.h -Value x", "PowerShell", (True, False)),
                ("Set-Content docs/list.txt, Source/a.h x", "PowerShell", (True, False)),
                ("Remove-Item 'docs/a.h' , 'Source/a.h'", "PowerShell", (True, False)),
                ("Remove-Item -Path:docs/a.h,Source/a.h", "PowerShell", (True, False)),
                ("Remove-Item docs/a.h,\nSource/a.h", "PowerShell", (True, False)),
                ("Remove-Item @('docs/a.h', 'Source/a.h')", "PowerShell", (True, False)),
                ("Set-Content -Path docs/list.txt -Value a, Source/a.h", "PowerShell", (False, False)),
                ("Set-Content docs/list.txt 'a,Source/a.h'", "PowerShell", (False, False)),
                ("Copy-Item docs/a.h,Source/a.h backup", "PowerShell", (False, False)),
                ("Set-Content -ErrorVariable err Source/a.h x", "PowerShell", (True, False)),
                ("Set-Content -ov out -ea Stop Source/a.h x", "PowerShell", (True, False)),
                ("Set-Content -PipelineVariable p Source/a.h x", "PowerShell", (True, False)),
                ("Set-Content -ErrorVariable Source/a.h docs/a.md x", "PowerShell", (False, False))):
            got = G.target(tool, {"command": cmd}, root, place)
            check(f"{want} — {cmd[:60]!r}", (bool(got[0]), got[1]) == want, str(got))
        for tool, key in (("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")):
            check(f"{tool} 를 본다", G.target(tool, {key: root + "/Source/NS/a.cpp"}, root, place)[0] == "Source/NS/a.cpp")
        check("문서는 보지 않는다", not G.target("Edit", {"file_path": root + "/docs/a.md"}, root, place)[0])
        check("읽는 도구는 보지 않는다", not G.target("Read", {"file_path": root + "/Source/a.h"}, root, place)[0])
    home = r"C:\Users\USER\Documents\NS"
    win = G.Place(home, windows=True)
    for raw in (home + r"\Source\NS\a.cpp", "C:/Users/USER/Documents/NS/Source/a.h", "c:/users/user/documents/ns/source/a.h",
                "/c/Users/USER/Documents/NS/Config/a.ini", "Source/a.h", r".\Source\a.h"):
        check(f"윈도우 경로 — {raw}", bool(win.guarded(raw, home)), raw)
    check("윈도우의 다른 폴더", not win.guarded(r"C:\Users\USER\Documents\NS2\Source\a.h", home))
    check("윈도우 — Git Bash 명령", G.target("Bash", {"command": "cd /c/Users/USER/Documents/NS && echo 1 > Source/a.h"},
                                       "C:\\", win)[0] == "Source/a.h")
    check("윈도우 — PowerShell 명령", bool(G.target("PowerShell", {"command": r"Set-Content -Path .\Source\a.h -Value 1"},
                                              home, win)[0]))
    for cmd, want in ((r"Copy-Item -Destination .\Source\a.h -Path .\docs\a.h", True), (r"Set-Content .\docs\list.txt '.\Source\a.h'", False)):
        check(f"윈도우 — {cmd}", bool(G.target("PowerShell", {"command": cmd}, home, win)[0]) is want)
    check("윈도우 — 브랜치를 바꾼 뒤 고친다", G.target("PowerShell", {"command": r"git switch main; ni .\Source\a.h"}, home, win)[1])


@contextmanager
def served(rig):
    """시험용 큐의 실제 경로를 HTTP 로 연다. `down` 이면 끊는다."""
    state = SimpleNamespace(down=False, asked=0)

    class Relay(BaseHTTPRequestHandler):
        def do_POST(self):                              # noqa: N802 — 표준 라이브러리의 이름이다
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.asked += 1
            if state.down:
                self.close_connection = True
                return
            out = json.dumps(rig._call("POST", self.path, body)).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *_a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        state.port = server.server_port
        yield state
    finally:
        server.shutdown()
        server.server_close()


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


def checkout(root: Path, port: int) -> None:
    """배달되는 파일만 놓인 요청자의 체크아웃."""
    for rel, src in bundle.workshop_files("requester"):
        if rel.startswith(".claude/hooks/"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, root / rel)
    lib = root / ".ax" / "lib" / "axmaster" / "clientside"
    lib.mkdir(parents=True)
    for f in (REPO / "client" / "runtime").glob("*.py"):
        shutil.copy(f, lib / f.name)
    for at in (lib, lib.parent):
        (at / "__init__.py").touch()
    (root / ".ax" / "config.json").write_text(json.dumps({"project": RIG.PROJECT, "role": "requester", "master": {
        "host": "127.0.0.1", "services": {"task_queue": port}}}))
    (root / ".ax" / "token").write_text("t")
    (root / "Source").mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "commit", "-q", "--allow-empty", "-m", "처음")


def test_hook():
    with T.running() as (rig, _rm), served(rig) as net, tempfile.TemporaryDirectory(prefix="ax-1479-") as td:
        root = Path(os.path.realpath(td)) / "NS"
        root.mkdir()
        checkout(root, net.port)
        env = {**os.environ, "HOME": td}
        lock = rig.tmp / RIG.PROJECT

        def hook(rel="Source/a.cpp", tool="Edit", **given):
            data = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(root),
                    "tool_input": given or {"file_path": str(root / rel)}}
            got = subprocess.run([sys.executable, "-I", str(root / REL)], input=json.dumps(data), text=True,
                                 capture_output=True, env=env, timeout=60)
            assert got.returncode == 0 and got.stdout.isascii(), (got.returncode, got.stdout, got.stderr)
            out = json.loads(got.stdout) if got.stdout.strip() else {}
            inner = out.get("hookSpecificOutput", {})
            return inner.get("permissionDecision", ""), inner.get("permissionDecisionReason") or out.get("systemMessage", "")
        kind, why = hook()
        check("시작한 일감이 없으면 막는다", kind == "deny" and "시작한 일감이 없다" in why and "main" in why, why)
        check("셸로 고쳐도 막는다", hook(tool="Bash", command="echo 1 > Source/a.cpp")[0] == "deny")
        for tool, cmd in (("Bash", "find . -name '*.tmp' -delete"),
                          ("PowerShell", "Copy-Item -Destination Source/a.h -Path docs/a.h")):
            check(f"놓치던 명령도 막는다 — {cmd[:12]}", hook(tool=tool, command=cmd)[0] == "deny")
        check("문서만 고치는 명령은 연다", hook(tool="PowerShell", command="Set-Content docs/list.txt 'Source/a.h'") == ("", ""))
        asked = net.asked
        check("문서와 읽기는 묻지도 않는다", hook("docs/a.md") == ("", "") and net.asked == asked
              and hook(tool="Bash", command="cat Source/a.cpp") == ("", "") and net.asked == asked)
        issue_lock.acquire(lock, 7, branch="issue/7", start_rev="a" * 40)
        kind, why = hook()
        check("일감은 시작했는데 브랜치가 다르면 막는다", kind == "deny" and "issue/7" in why and "main" in why, why)
        git(root, "switch", "-q", "-c", "issue/7")
        check("시작한 일감의 브랜치에서는 연다", hook() == ("", ""), str(hook()))
        check("셸도 연다", hook(tool="Bash", command="sed -i s/a/b/ Source/a.cpp") == ("", ""))
        for cmd in ("git switch main && echo 1 > Source/a.cpp", "git switch issue/7 && echo 1 > Source/a.cpp"):
            kind, why = hook(tool="Bash", command=cmd)
            check(f"브랜치를 바꾸며 고치면 막는다 — {cmd[:20]}", kind == "deny" and "나눠" in why, why)
        kind, why = hook(tool="PowerShell", command="git switch main; Set-Content Source/a.cpp 1")
        check("PowerShell 도 막는다", kind == "deny" and "나눠" in why, why)
        check("고친 다음 바꾸는 것은 연다", hook(tool="Bash", command="echo 1 > Source/a.cpp && git switch main") == ("", ""))
        kind, why = hook(tool="Bash", command="echo 1 > Source/a.cpp && git switch main && echo 1 > Config/a.ini")
        check("고치고 바꾼 뒤 다른 자리를 고쳐도 막는다", kind == "deny" and "나눠" in why, why)
        git(root, "switch", "-q", "-c", "issue/8")
        check("다른 일감의 브랜치면 막는다", hook()[0] == "deny")
        git(root, "switch", "-q", "main")
        net.down = True
        kind, why = hook()
        check("끊기면 막지 않고 알린다", kind == "" and "확인하지 못했다" in why, why)
        net.down = False
        shutil.move(root / ".claude" / "hooks" / "guard_shell.py", root / "x.py")
        kind, why = hook(tool="Bash", command="echo 1 > Source/a.cpp")
        check("훅이 고장 나면 막지 않고 알린다", kind == "" and "판정하지 못했다" in why, why)


def test_base_branch():
    """분산작업 브랜치에서는 사이클 사이에 Config 만 고친다 (`#1498`)."""
    for merged in (True, False):
        with MA.ready(merge=merged) as a, served(a.rig) as net, tempfile.TemporaryDirectory(prefix="ax-1498-") as td:
            root = Path(os.path.realpath(td)) / "NS"
            root.mkdir()
            checkout(root, net.port)
            git(root, "switch", "-q", "-c", f"task/{a.wid}/base")

            def hook(tool, **given):
                data = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(root), "tool_input": given}
                got = subprocess.run([sys.executable, "-I", str(root / REL)], input=json.dumps(data), text=True,
                                     capture_output=True, env={**os.environ, "HOME": td}, timeout=60)
                out = json.loads(got.stdout) if got.stdout.strip() else {}
                inner = out.get("hookSpecificOutput", {})
                return inner.get("permissionDecision", ""), inner.get("permissionDecisionReason") or out.get("systemMessage", "")
            ini = {"file_path": str(root / "Config/DefaultGame.ini")}
            kind, why = hook("Edit", file_path=str(root / "Source/a.cpp"))
            check(f"분산작업 브랜치의 Source 는 막는다 — 머지 {merged}", kind == "deny" and "다음 사이클" in why, why)
            got = hook("Edit", **ini)
            if not merged:
                check("사이클이 도는 동안은 Config 도 막는다", got[0] == "deny" and "사이클 1" in got[1], str(got))
                continue
            check("사이클 사이의 Config 는 연다", got == ("", ""), str(got))
            check("셸로 고쳐도 연다", hook("Bash", command="echo 1 >> Config/DefaultGame.ini") == ("", ""))
            for cmd in ("echo 1 > Config/a.ini; echo 1 > Source/a.cpp", "rm -rf ./"):
                check(f"Source 가 섞이면 막는다 — {cmd[:12]}", hook("Bash", command=cmd)[0] == "deny")
            check("PowerShell 도 섞이면 막는다", hook("PowerShell", command="Set-Content Config/a.ini 1; Set-Content Source/a.h 1")[0] == "deny")
            check("브랜치를 바꾸며 고치면 막는다", hook("Bash", command="git switch main && echo 1 > Config/a.ini")[0] == "deny")
            git(root, "switch", "-q", "main")
            check("메인 브랜치의 Config 는 막는다", hook("Edit", **ini)[0] == "deny")
            git(root, "switch", "-q", "-c", "task/20200101_0000_none/base")
            got = hook("Edit", **ini)
            check("모르는 작업의 브랜치면 막는다", got[0] == "deny" and "분산 작업이 아니다" in got[1], str(got))
            net.down = True
            check("끊기면 막지 않고 알린다", hook("Edit", **ini)[0] == "")
            src = {"file_path": str(root / "Source/a.cpp")}
            kind, why = hook("Edit", **src)
            check("분산작업 브랜치의 Source 는 끊겨도 막는다", kind == "deny" and "다음 사이클" in why, why)
            check("셸로 고쳐도 끊긴 채 막는다", hook("Bash", command="echo 1 > Source/a.cpp")[0] == "deny")
            git(root, "switch", "-q", "-c", "issue/7")
            kind, why = hook("Edit", **src)
            check("일감 브랜치의 Source 는 끊기면 알리기만 한다", kind == "" and "확인하지 못했다" in why, why)


def test_unmounted():
    away = {"ok": False, "status": "not_mounted", "reason": "지금 마운트는 AXCluster 다"}
    kind, why = G.judge("Source/a.cpp", "main", away)
    check("연결되지 않은 프로젝트의 main 에서는 막는다", kind == "deny" and "AXCluster" in why, why)
    base = "task/20200101_0000_x/base"
    for name, got in (("다른 프로젝트가 마운트돼 있다", away), ("끊겼다", {"ok": False, "why": "마스터에 닿지 못했다"})):
        check(f"분산작업 브랜치의 Source 는 막는다 — {name}", G.judge("Source/a.cpp", base, got)[0] == "deny")
    check("끊긴 채 Config 는 막지 않는다", G.judge("Config/a.ini", base, {"ok": False})[0] == "note")
    check("일감 브랜치에서 하던 일은 막지 않고 알린다", G.judge("Source/a.cpp", "issue/7", away)[0] == "note")


def test_delivery():
    code = SimpleNamespace(code=True, index_only=True)
    index = SimpleNamespace(code=False, index_only=True)
    entry = [h for h in spec.managed_hooks_for("requester") if h[2] == REL]
    check("요청자는 수정 전에 도는 훅을 받는다", len(entry) == 1 and entry[0][0] == "PreToolUse"
          and {"Bash", "PowerShell", *G.EDIT_TOOLS} == set(entry[0][1].split("|")), str(entry))
    need = {REL, ".claude/hooks/guard_shell.py", ".claude/hooks/guard_ledger.py", ".claude/hooks/prompt_ledger.py",
            ".claude/hooks/hook_paths.py"}
    for name, init in (("언리얼", None), ("코드", code)):
        got = {rel for rel, _src in bundle.workshop_files("requester", init=init)}
        check(f"{name} 요청자에 필요한 파일이 모두 간다", need <= got, str(need - got))
    check("워커에는 가지 않는다", spec.managed_hooks_for("worker") == () and bundle.workshop_files("worker") == ())
    check("색인 전용에는 가지 않는다", REL not in {h[2] for h in spec.managed_hooks_for("requester", index)})
    from master.client import master_local
    check("마스터에는 걸지 않는다", "source_guard" not in str(master_local.MASTER_HOOKS))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception as e:                       # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} 이 끝까지 돈다", False, f"{type(e).__name__}: {e}")
    print(f"{'OK' if not T.FAIL else 'FAIL'} test_source_guard: {T.PASS}/{T.PASS + T.FAIL} 통과")
    sys.exit(1 if T.FAIL else 0)
