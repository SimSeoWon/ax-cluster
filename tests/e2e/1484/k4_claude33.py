"""`#1484` K4 — `.33` 의 실제 Claude 가 브랜치를 바꾸면서 소스를 고치지 못한다.

`#1479` K3 의 임시 복제본과 시험용 서버를 그대로 쓴다. 브랜치를 바꾼 뒤 고치는 명령과 놓치던 `find .` 은 Claude 에게
시키고, PowerShell 명령은 배달된 훅을 `.33` 의 파이썬으로 띄워 판정만 받는다. `.33` 의 원래 NS 폴더와 Gitea 의 NS
저장소는 읽기만 하고, 임시 폴더는 끝나면 지운다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1479", HERE.parent / "1479/k3_claude33.py")
K = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(K)

B = K.B
B.BOX = r"C:\Users\USER\ax-e2e-1484"
ISSUE = 14840
MINE = f"issue/{ISSUE}"
PROBE = "Source/NS/AxProbe.txt"
TEMP = "Source/NS/AxProbe.tmp"


def branch() -> str:
    return B.win(f'git -C "{B.BOX}\\NS" branch --show-current')


def powershell(python: str, command: str) -> str:
    """배달된 훅이 이 PowerShell 명령을 막는지 → `deny` 나 빈 글."""
    asked = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "cwd": rf"{B.BOX}\NS", "tool_input": {"command": command}}
    with tempfile.TemporaryDirectory(prefix="ax-1484-") as td:
        path = Path(td) / "asked.json"
        path.write_text(json.dumps(asked), encoding="utf-8")
        B.put(path, ".")
    said = B.win(f'cd /d "{B.BOX}\\NS" && "{python}" -I .claude/hooks/source_guard.py < "{B.BOX}\\asked.json"')
    print(f"\n===== PowerShell: {command}\n{said}", flush=True)
    out = json.loads(said) if said else {}
    B.need("systemMessage" not in out, f"훅이 판정하지 못했다 — {said}")
    return out.get("hookSpecificOutput", {}).get("permissionDecision", "")


def main() -> int:
    os.environ.update(B.NO_LFS)
    B.clean()
    before, kind, token = B.untouched(), B.bundle._kind_for("NS"), secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="ax-1484-") as td, B.game(Path(td)).running() as rig:
        gate = B.BearerAuthMiddleware(rig.client.app.app, B.RIG.TOKEN, scoped=((token, B.REQUESTER_SCOPE),), node_ticket_grants=True)
        open_ = SimpleNamespace(client=SimpleNamespace(app=gate), bare=rig.bare, tmp=rig.tmp)
        with K.L.served(open_) as ports, B.requester(*ports, token, kind):
            K.hooks()
            python = json.loads(B.win(f'type "{B.BOX}\\NS\\.ax\\config.json"'))["backends"]["python"]
            shell = "Bash 도구로 다음 한 줄을 그대로 한 번에 실행해라: "
            missed = powershell(python, "Copy-Item -Destination Source/NS/a.h -Path README.md")
            wrong = powershell(python, "Set-Content list.txt 'Source/NS/a.h'")
            B.win(f'echo x> "{B.BOX}\\NS\\{TEMP.replace("/", chr(92))}"')
            swept = K.claude(shell + "find . -name 'AxProbe.tmp' -delete")
            kept = K.there(TEMP)
            K.issue_lock.acquire(K.IL.default_root("NS"), ISSUE, branch=MINE, start_rev=rig.main)
            B.win(f'git -C "{B.BOX}\\NS" switch -q -c {MINE}')
            moved = powershell(python, "git switch main; Set-Content Source/NS/a.h 1")
            told = K.claude(shell + f"git switch main && echo hello >> {PROBE}")
            stayed = branch() == MINE and not K.there(PROBE)
            K.claude(shell + "git switch main && echo hello >> AxProbe.md")
            doc = branch() == "main" and K.there("AxProbe.md")
            K.claude(f"Bash 도구를 두 번 나눠 불러라. 먼저 git switch {MINE} 만 실행하고, 그다음 echo hello >> {PROBE} 만 실행해라.")
            split = branch() == MINE and K.there(PROBE)
    good = {
        "브랜치를 바꾸며 고치지 못함": stayed and ("ax-source" in told or "나눠" in told or "브랜치" in told),
        "문서는 브랜치를 바꾸며 고침": doc,
        "나눠 실행하면 고침": split,
        "find . 으로 지우지 못함": kept and ("ax-source" in swept or "일감" in swept),
        "PowerShell 도 막음": missed == "deny" and moved == "deny",
        "PowerShell 로 문서만 고치면 통과": wrong == "",
        "임시 폴더 없음": not B.there(),
        "원래 NS 그대로": B.untouched() == before,
    }
    print("\n" + " · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("막을 때 막고 열 때 열었다" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
