"""`#1497` K1 — 배달된 소스 보호 훅이 놓치던 쓰기 명령을 막고, 고치지 않는 명령과 일감 브랜치의 평범한 수정은 연다.

배달되는 파일만 놓인 임시 체크아웃에서 훅을 따로 띄운다. 시작한 일감은 임시 큐의 실제 경로가 답한다.
실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1497/k1_hook.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "master"), str(REPO)]
import test_source_guard as SG  # noqa: E402

# (항목, 도구, 명령, 막아야 하는가) — 시작한 일감 #7 의 브랜치 issue/7 에서
ON_ISSUE = (
    ("1", "Bash", "echo a > Source/a.h && git switch main && echo b > Source/b.h", True),
    ("1 섞임", "Bash", "echo a > Source/a.h && git switch main && echo b > Config/b.ini", True),
    ("2", "PowerShell", "Set-Content Source/a.h x; git switch main; Set-Content Source/b.h y", True),
    ("1 그대로", "Bash", "echo a > Source/a.h && git switch main", False),
    ("2 그대로", "PowerShell", "Set-Content Source/a.h x; Set-Content Source/b.h y; git switch main", False),
)
# main 에서
ON_MAIN = (
    ("4", "Bash", "find docs -type f -exec cp {} Source/ \\;", True),
    ("4 -ok", "Bash", "find Source -type f -ok rm {} \\;", True),
    ("6", "PowerShell", "Set-Content -Path docs/list.txt,Source/a.h -Value x", True),
    ("6 띄움", "PowerShell", "Set-Content docs/list.txt, Source/a.h x", True),
    ("7", "PowerShell", "Set-Content -ErrorVariable err Source/a.h x", True),
    ("7 -ea", "PowerShell", "Set-Content -ea Stop Source/a.h x", True),
    ("7 -OutVariable", "PowerShell", "Set-Content -OutVariable o Source/a.h x", True),
    ("4 거꾸로", "Bash", "find Source -type f -exec cp {} docs/ \\;", False),
    ("6 값", "PowerShell", "Set-Content docs/list.txt 'a,Source/a.h'", False),
    ("6 원본", "PowerShell", "Copy-Item docs/a.h,Source/a.h backup", False),
)

ok = 0
with SG.T.running() as (rig, _rm), SG.served(rig) as net, tempfile.TemporaryDirectory(prefix="ax-1497-") as td:
    root = Path(os.path.realpath(td)) / "NS"
    root.mkdir()
    SG.checkout(root, net.port)
    SG.issue_lock.acquire(rig.tmp / SG.RIG.PROJECT, 7, branch="issue/7", start_rev="a" * 40)

    def run(rows):
        good = 0
        for no, tool, cmd, want in rows:
            got = subprocess.run([sys.executable, "-I", str(root / SG.REL)], input=json.dumps({
                "hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(root),
                "tool_input": {"command": cmd}}), text=True, capture_output=True, env={**os.environ, "HOME": td}, timeout=60)
            out = json.loads(got.stdout) if got.stdout.strip() else {}
            deny = out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
            fine = got.returncode == 0 and deny is want and (deny or not out)
            good += fine
            print(f"{'맞음' if fine else '틀림'} {no}: {'막음' if deny else '통과'} — {cmd}")
        return good
    SG.git(root, "switch", "-q", "-c", "issue/7")
    ok += run(ON_ISSUE)
    SG.git(root, "switch", "-q", "main")
    ok += run(ON_MAIN)
total = len(ON_ISSUE) + len(ON_MAIN)
print(f"소스 보호 {ok}/{total}")
sys.exit(0 if ok == total else 1)
