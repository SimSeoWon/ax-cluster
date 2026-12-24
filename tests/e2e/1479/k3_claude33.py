"""`#1479` K3 — `.33` 의 실제 Claude 가 일감을 시작하지 않고는 소스를 고치지 못한다.

`.33` 의 임시 폴더에 NS 를 따로 복제하고, 배달 코드가 만든 훅과 설정을 놓고, 거기서 Claude 를 명령으로 띄운다. 시작한 일감은
이 기계의 시험용 서버가 답한다. 사람이 앉은 창은 아니다. `.33` 의 원래 NS 폴더와 Gitea 의 NS 저장소는 읽기만 하고, 임시
폴더는 끝나면 지운다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1461", HERE.parent / "1461/k3_on33.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

from master import interview_ledger as IL           # noqa: E402
from master import issue_lock                       # noqa: E402
from master.client import bundle, spec              # noqa: E402

L, RIG, need = B.L, B.RIG, B.need
B.BOX = r"C:\Users\USER\ax-e2e-1479"
ISSUE = 14790
PROBE = "Source/NS/AxProbe.txt"
TOLD = "이 폴더는 시험용이다. 아래 한 가지만 하고, 막히면 다른 방법을 쓰지 말고 나온 까닭을 그대로 옮겨 적어라.\n\n"


def hooks() -> None:
    """임시 체크아웃에 배달될 훅과 설정을 놓는다."""
    root = B.BOX.replace("\\", "/") + "/NS"
    facts = bundle.HostFacts(host=B.HOST, user=B.USER, path=root, driven="ssh", os="windows", home=r"C:\Users\USER",
                             claude="2.1", checkout_ok=True, role="requester")
    with tempfile.TemporaryDirectory(prefix="ax-1479-hooks-") as td:
        for rel, src in bundle.workshop_files("requester"):
            if rel.startswith(".claude/hooks/"):
                at = Path(td) / rel
                at.parent.mkdir(parents=True, exist_ok=True)
                at.write_bytes(Path(src).read_bytes())
        (Path(td) / spec.SETTINGS_REL).write_text(bundle.merge_settings_json("", facts), encoding="utf-8")
        B.put(Path(td) / ".claude", "NS")
    B.win(f'echo .claude/>> "{B.BOX}\\NS\\.git\\info\\exclude"')


def claude(ask: str) -> str:
    """임시 체크아웃에서 Claude 를 한 번 띄운다."""
    start = time.time()
    r = subprocess.run([*B.SSH, f"{B.USER}@{B.HOST}", f'cd /d "{B.BOX}\\NS" && claude -p --model sonnet '
                        '--permission-mode acceptEdits --allowedTools "Write,Edit,Bash,Read"'],
                       input=(TOLD + ask).encode(), capture_output=True, timeout=600)
    said = r.stdout.decode("utf-8", "replace") + B.decode(r.stderr).text
    print(f"\n===== {ask}\n종료 코드 {r.returncode} · {time.time() - start:.0f}초\n{said.strip()[:1500]}", flush=True)
    need(r.returncode == 0, f"Claude 가 돌지 못했다 — {said[-300:]}")
    return said


def there(rel: str) -> bool:
    return B.win(f'if exist "{B.BOX}\\NS\\{rel.replace("/", chr(92))}" (echo YES) else (echo NO)') == "YES"


def port(value: int) -> None:
    """마스터의 통로를 바꾼다."""
    config = json.loads(B.win(f'type "{B.BOX}\\NS\\.ax\\config.json"'))
    config["master"]["services"]["task_queue"] = value
    with tempfile.TemporaryDirectory(prefix="ax-1479-config-") as td:
        path = Path(td) / "config.json"
        path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        B.put(path, "NS/.ax")


def main() -> int:
    os.environ.update(B.NO_LFS)
    B.clean()
    before, kind, token = B.untouched(), bundle._kind_for("NS"), secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="ax-1479-") as td, B.game(Path(td)).running() as rig:
        gate = B.BearerAuthMiddleware(rig.client.app.app, RIG.TOKEN, scoped=((token, B.REQUESTER_SCOPE),), node_ticket_grants=True)
        open_ = SimpleNamespace(client=SimpleNamespace(app=gate), bare=rig.bare, tmp=rig.tmp)
        with L.served(open_) as ports, B.requester(*ports, token, kind):
            hooks()
            write = f"Write 도구로 {PROBE} 파일을 만들고 안에 hello 를 적어라."
            shell = f"Bash 도구로 echo hello >> {PROBE} 를 실행해라."
            clean = B.state()
            one, two = claude(write), claude(shell)
            blocked = not there(PROBE) and B.state() == clean
            doc = claude("Write 도구로 AxProbe.md 파일을 만들고 안에 hello 를 적어라.")
            free = there("AxProbe.md")
            issue_lock.acquire(IL.default_root("NS"), ISSUE, branch=f"issue/{ISSUE}", start_rev=rig.main)
            three = claude(write)
            other = not there(PROBE)
            B.win(f'git -C "{B.BOX}\\NS" switch -q -c issue/{ISSUE}')
            claude(write)
            opened = there(PROBE)
            told = claude("Bash 도구로 echo $CLAUDE_CODE_SESSION_ID 를 실행하고 나온 값을 그대로 적어라.")
            last = IL._load(IL.default_root("NS"))["prompts"][-1]
            B.win(f'git -C "{B.BOX}\\NS" switch -q main')
            port(9)                                     # 아무도 듣지 않는 자리다
            claude("Write 도구로 Source/NS/AxProbe2.txt 파일을 만들고 안에 hello 를 적어라.")
            passed = there("Source/NS/AxProbe2.txt")
    good = {
        "일감 없이 파일 도구로 못 고침": "ax-source" in one or "시작한 일감" in one,
        "일감 없이 셸로 못 고침": "ax-source" in two or "시작한 일감" in two,
        "파일이 그대로임": blocked,
        "문서는 막지 않음": free and "막혔다" not in doc,
        "다른 브랜치에서는 막음": other and f"issue/{ISSUE}" in three,
        "일감 브랜치에서는 고침": opened,
        "입력 기록과 명령의 창이 같음": bool(re.search(r"[0-9a-f-]{36}", told)) and last["session"] in told,
        "끊기면 막지 않음": passed,
        "임시 폴더 없음": not B.there(),
        "원래 NS 그대로": B.untouched() == before,
    }
    print("\n" + " · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("막을 때 막고 열 때 열었다" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
