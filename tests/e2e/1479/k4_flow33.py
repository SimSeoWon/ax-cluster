"""`#1479` K4 — `.33` 에서 등록, 머지, 메인 브랜치 적용, 정리까지 가면서 지어낸 승인이 단계마다 거절되는지 본다.

사용자의 말은 시험이 `.33` 의 실제 입력 훅에 넣어 기록한다. 사람이 치지는 않는다. 단계마다 없는 번호와 보이기 전에 한 말을
먼저 싣고, 보인 뒤에 한 말로 통과한다. 조건은 `tests/e2e/1474/k3_flow.py` 와 같다. 실제 언리얼로 빌드하고, 큐와 Git 원격은
이 기계의 임시 폴더에 있다. Redmine 은 실물이고 시험 일감을 다시 돌릴 때마다 재사용한다. 워커 대신 정해 둔 코드를
커밋한다. `.33` 의 원래 NS 폴더와 Gitea 의 NS 저장소는 읽기만 한다.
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
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


F = _load("ax_e2e_1474", "1474/k3_flow.py")
C = _load("ax_e2e_1479_k3", "1479/k3_claude33.py")

from master import cycle_block as CB                # noqa: E402
from master import issue_infra, issue_remote, issue_span  # noqa: E402
from master import spec_block as SB                 # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.client import bundle                    # noqa: E402
from master.work import register, ticket_finish     # noqa: E402

A, B, Q = F.A, F.B, F.Q
P, L, RIG, redmine, need = B.P, B.L, B.RIG, B.redmine, B.need
WORK = P.WORK = B.WORK = A.WORK = "e2e-1479"
P.FIND = "ax-e2e-1479-root"
TITLE = P.TITLE = "#1479 시험 — 실제 작업이 아니다"
P.ROOT = SB.put(f"`#1479` 승인을 확인하는 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n클래스를 만든다.", A.SPEC)
B.BOX = C.B.BOX = r"C:\Users\USER\ax-e2e-1479-flow"
A.TREE = f"ax-review-{WORK}"
SESSION = "ax-e2e-1479"
B.DRIVER = B.DRIVER.replace("env = {**os.environ,", f'env = {{**os.environ, "CLAUDE_CODE_SESSION_ID": "{SESSION}",')
FAKE = "0" * 32


def say(python: str, text: str) -> str:
    """사용자의 말 하나를 `.33` 의 입력 훅에 넣는다 → 훅이 알려 준 입력 번호."""
    root = f"{B.BOX}\\NS"
    given = {"hook_event_name": "UserPromptSubmit", "prompt": text, "session_id": SESSION, "cwd": root}
    r = subprocess.run([*B.SSH, f"{B.USER}@{B.HOST}", f'"{python}" -B "{root}\\.claude\\hooks\\prompt_ledger.py"'],
                       input=json.dumps(given).encode(), capture_output=True, timeout=60)
    got = re.search(rb"this user turn: ([0-9a-f]+)", r.stdout)
    need(bool(got), f"입력 훅 — {B.decode(r.stdout + r.stderr).text[-300:]}")
    print(f"\n----- 사용자: {text}", flush=True)
    return got[1].decode()


def main() -> int:
    need(SESSION in B.DRIVER, "창 번호를 싣지 못했다")
    os.environ.update(B.NO_LFS)
    B.clean()
    before, kind, parent = B.untouched(), bundle._kind_for("NS"), P.root()
    python = json.loads(B.win(f"type {B.MINE}\\.ax\\config.json"))["backends"]["python"]
    token, base = secrets.token_hex(32), f"task/{WORK}/base"
    with tempfile.TemporaryDirectory(prefix="ax-1479-") as td, B.game(Path(td)).running() as rig:
        def source(project):
            return (lambda *a: issue_span._run_git(rig.bare, *a)), str(rig.bare), "main"

        def post(url, body, *, token=None, method="POST"):
            return rig._call(method, url.removeprefix(register.DEFAULT_QUEUE), body or None)

        gate = B.BearerAuthMiddleware(rig.client.app.app, RIG.TOKEN, scoped=((token, B.REQUESTER_SCOPE),), node_ticket_grants=True)
        open_ = SimpleNamespace(client=SimpleNamespace(app=gate), bare=rig.bare, tmp=rig.tmp)
        twin = Path(td) / "NS"
        with patch.object(ticket_finish, "span_source", source), patch.object(issue_infra, "project_root", lambda p: twin), \
                patch.object(ticket_finish.REC, "default_health_hook", None), patch.object(register, "_post", post), \
                patch.object(issue_remote, "infra_fixes_hook", lambda repo: None), \
                Q.served(token) as projects, L.served(open_) as ports, B.requester(*ports, token, kind) as run:
            F.add_port(projects)
            C.hooks()
            refused = {}

            def seen_in(said: str) -> str:
                return said.partition("확인 값 `")[2].partition("`")[0]

            def world() -> tuple:
                root = redmine.get_issue(parent)
                return rig.heads(), root["status"], root["description"], len(rig.idx.works)

            def step(name: str, call, old: str) -> None:
                """지어낸 번호와 보이기 전의 말이 거절되고 아무것도 바뀌지 않는다."""
                was = world()
                said = [call(FAKE), call(old)]
                refused[name] = all(not ok and "사용자의 말을 확인하지 못했다" in text for ok, text in said) and world() == was

            def command(*args: str):
                def call(said: str) -> tuple[bool, str]:
                    rc, text = run(*args, "--said", said)
                    return rc == 0, text
                return call

            # 등록
            early = say(python, "시험 — 티켓을 나눠 줘")
            ask = {"title": TITLE, "specs": B.specs(), "original_request": "#1479 시험이다. 실제 작업이 아니다.",
                   "parent_issue": parent, "prefill": False}
            draft = F.tool(python, "register_work", **ask, prompt_id=early)["draft"]

            def confirm(said: str) -> tuple[bool, str]:
                got = F.tool(python, "register_work", **ask, draft=draft, prompt_id=said)
                return got.get("ok") is True, str(got)
            step("등록", confirm, early)
            texts = {"등록": "시험 — 이대로 등록하자"}
            yes = say(python, texts["등록"])
            ok, text = confirm(yes)
            need(ok, f"등록 — {text}")
            P.refresh(rig)
            with patch("master.auth.load_token", lambda: RIG.TOKEN):
                B.commit_all(rig)
            # 머지
            r1, look = run("ticket_close.py", "show", WORK)
            merge = command("ticket_close.py", "merge", WORK, "--seen", seen_in(look))
            step("머지", merge, yes)
            texts["머지"] = "시험 — 모두 머지하자"
            yes = say(python, texts["머지"])
            merged, _ = merge(yes)
            joined = rig.heads()[base]
            # 메인 브랜치 적용
            r2, look = run("ticket_apply.py", "main", "show", WORK)
            seen, tip = seen_in(look), rig.heads()["main"]

            def apply(said: str) -> tuple[bool, str]:
                return command("ticket_apply.py", "main", "apply", WORK, "--seen", seen, "--tested", said)(said)
            step("메인 브랜치 적용", apply, yes)
            texts["메인 브랜치 적용"] = "시험 — 상점이 열린다, 적용하자"
            yes = say(python, texts["메인 브랜치 적용"])
            applied, _ = apply(yes)
            main_now, inside = rig.heads()["main"], A.names(rig, "main")
            # 정리
            r3, look = run("ticket_apply.py", "clean", "show", WORK)
            clean = command("ticket_apply.py", "clean", "apply", WORK, "--seen", seen_in(look))
            step("정리", clean, yes)
            texts["정리"] = "시험 — 브랜치를 모두 지우자"
            cleaned, _ = clean(say(python, texts["정리"]))
            left = set(rig.heads())
    root = redmine.get_issue(parent)
    works = CB.read(root["description"]).cycles[-1].works
    kids = [redmine.get_issue(w.issue) for w in works]
    record = root["description"] + "".join(str(j.get("notes") or "") for j in root["journals"])
    good = {
        "등록 — 지어낸 말 거절": refused["등록"],
        "머지 — 지어낸 말 거절": r1 == 0 and refused["머지"],
        "적용 — 지어낸 말 거절": r2 == 0 and refused["메인 브랜치 적용"],
        "정리 — 지어낸 말 거절": r3 == 0 and refused["정리"],
        "보인 뒤의 말로 머지함": merged and joined != rig.main,
        "보인 뒤의 말로 적용함": applied and main_now != tip and inside == {f for n in B.JOBS for f in B.files(n)},
        "보인 뒤의 말로 정리함": cleaned and left == {"main"},
        "원문이 일감에 남음": all(t in record for t in texts.values()),
        "모두 닫힘": root["status"] == TK.CLOSED and len(kids) == len(B.JOBS) and all(k["status"] == TK.CLOSED for k in kids),
        "임시 폴더 없음": not B.there(),
        "원래 NS 그대로": B.untouched() == before,
    }
    print(f"시험 일감 #{parent} · 하위 {', '.join(f'#{w.issue}' for w in works)} · 원문이 없는 단계 "
          f"{[n for n, t in texts.items() if t not in record]}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("단계마다 거절하고 통과했다" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
