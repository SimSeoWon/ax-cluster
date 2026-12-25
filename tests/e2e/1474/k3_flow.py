"""`#1474` K3 — `.33` 에서 일감 하나로 플랜, 분산 제안, 티켓 초안, 머지, 만족 확인, 메인 브랜치 적용까지 이어서 간다.

도구와 명령은 모두 `.33` 의 임시 복제본에서 실제 파이썬으로 부르고, 빌드도 실제 언리얼이다. 큐와 Git 원격은 이 기계의 임시
폴더에 있다. 조건은 `tests/e2e/1461/k3_on33.py` 와 같다. Redmine 은 실물이고 시험 일감을 다시 돌릴 때마다 재사용한다.
워커 대신 정해 둔 코드를 커밋하고, 사용자의 답도 정해 둔 말이다. `.33` 의 원래 NS 폴더와 Gitea 의 NS 저장소는 읽기만 한다.
"""
from __future__ import annotations

import importlib.util
import json
import os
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


A = _load("ax_e2e_1467", "1467/k3_on33.py")
Q = _load("ax_e2e_1459", "1459/k3_from33.py")

from master import cycle_block as CB                # noqa: E402
from master import issue_infra, issue_remote, issue_span  # noqa: E402
from master import plan_block as PB                 # noqa: E402
from master import spec_block as SB                 # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.client import bundle                    # noqa: E402
from master.work import register, ticket_finish     # noqa: E402

B = A.B
P, L, RIG, redmine, need = B.P, B.L, B.RIG, B.redmine, B.need
WORK = P.WORK = B.WORK = A.WORK = "e2e-1474"
BASE = f"task/{WORK}/base"
P.FIND = "ax-e2e-1474-root"
TITLE = P.TITLE = "#1474 시험 — 실제 작업이 아니다"
P.ROOT = SB.put(f"`#1474` 일감 하나로 끝까지 가는 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n"
                "## 문제\n\n클래스 셋을 만든다.", A.SPEC)
B.BOX = r"C:\Users\USER\ax-e2e-1474"
B.DRIVER = B.DRIVER.replace('clientside/ticket_apply.py", *given', 'clientside/" + given[0], *given[1:]')
B.JOBS.pop("Broken")
A.TREE = f"ax-review-{WORK}"
TASKS = [{"id": "T1", "goal": "클래스 셋을 만든다", "target": " · ".join(f for n in B.JOBS for f in B.files(n))},
         {"id": "T2", "goal": "에디터에서 열어 본다", "target": "에디터", "deps": ["T1"]}]
CHECKS = [{"id": "C1", "item": "상점이 열린다"}]
GOOD = "시험 — 만족한다"


def tool(python: str, name: str, **args) -> dict:
    """.33 의 임시 체크아웃에서 배달된 도구를 MCP 로 한 번 부른다."""
    ask = [("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1"}}),
           ("tools/call", {"name": name, "arguments": args})]
    sent = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}, ensure_ascii=False) + "\n"
                   for i, (m, p) in enumerate(ask, 1))
    cmd = f'cd /d "{B.BOX}\\NS" && "{python}" -B .ax/lib/axmaster/clientside/client_mcp.py'
    r = subprocess.run([*B.SSH, f"{B.USER}@{B.HOST}", cmd], input=sent.encode(), capture_output=True, timeout=600)
    rows = [json.loads(ln) for ln in r.stdout.decode("utf-8").splitlines() if ln.strip()]
    got = next((x for x in rows if x.get("id") == 2), None)
    need(bool(got and got.get("result")), f"{name} — {got or B.decode(r.stderr).text[-300:]}")
    text = got["result"]["content"][0]["text"]
    print(f"\n===== {name}\n{text[:1500]}", flush=True)
    try:
        return json.loads(text)
    except ValueError:
        return {"ok": False, "error": text}


def add_port(projects: int) -> None:
    """등록 도구가 닿을 통로를 임시 체크아웃의 설정에 더한다."""
    config = json.loads(B.win(f'type "{B.BOX}\\NS\\.ax\\config.json"'))
    config["master"]["services"]["projects"] = projects
    with tempfile.TemporaryDirectory(prefix="ax-1474-config-") as td:
        path = Path(td) / "config.json"
        path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        B.put(path, "NS/.ax")


def main() -> int:
    os.environ.update(B.NO_LFS)
    B.clean()
    before, kind, parent = B.untouched(), bundle._kind_for("NS"), P.root()
    python = json.loads(B.win(f"type {B.MINE}\\.ax\\config.json"))["backends"]["python"]
    token = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="ax-1474-") as td, B.game(Path(td)).running() as rig:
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
            add_port(projects)
            was, near = B.state(), B.beside()

            def call(name: str, **args) -> dict:
                return tool(python, name, issue_id=parent, **args)

            def seen_in(said: str) -> str:
                return said.partition("확인 값 `")[2].partition("`")[0]

            # 플랜 → 분산을 묻는다
            shown = call("plan_propose", tasks=TASKS, checklist=CHECKS, why="시험")
            made = call("plan_set", tasks=TASKS, why="시험", user_answer="시험 — 이 플랜으로 하자")
            refused = call("issue_start", check_only=True)
            # 허락 → 초안 → 같은 일감으로 등록
            ask = {"title": TITLE, "specs": B.specs(), "original_request": "#1474 시험이다. 실제 작업이 아니다.",
                   "parent_issue": parent, "prefill": False}
            draft = tool(python, "register_work", **ask)
            quiet = set(rig.heads()) == {"main"} and not rig.idx.works
            ok = tool(python, "register_work", **ask, draft=draft.get("draft", ""))
            need(ok.get("ok") is True, f"등록 — {ok}")
            planned = PB.parse(redmine.get_issue(parent)["description"])
            P.refresh(rig)
            with patch("master.auth.load_token", lambda: RIG.TOKEN):
                B.commit_all(rig)
            notes = "\n".join(str(n) for n in rig.notes)
            # 결과를 보고 머지하고, 만족했는지 묻는다
            r1, first = run("ticket_close.py", "show", WORK)
            r2, merged = run("ticket_close.py", "merge", WORK, "--seen", seen_in(first), "--opinion", GOOD)
            # 안 끝난 플랜이 있으면 멈추고, 답을 적은 뒤에 적용한다
            r3, look = run("ticket_apply.py", "main", "show", WORK)
            seen, tip = seen_in(look), rig.heads()["main"]
            apply = ("ticket_apply.py", "main", "apply", WORK, "--seen", seen, "--opinion", GOOD, "--tested", A.TESTED)
            r4, stopped = run(*apply)
            held = rig.heads()["main"] == tip and redmine.get_issue(parent)["status"] != TK.CLOSED
            moves = [call("plan_transition", task_id="T1", to="작업중"),
                     call("plan_transition", task_id="T1", to="완료", note=f"{BASE} 에 머지함 · 합친 빌드 통과"),
                     call("plan_transition", task_id="T2", to="해당없음", note="이번에는 하지 않는다"),
                     call("plan_transition", task_id="C1", to="충족", note="검사 · 상점이 열린다")]
            r5, done = run(*apply)
            end, more = B.state(), B.beside() ^ near
            same = end == was and "editing" in was and more == {"args.json"}
            if not same:
                print(f"작업 폴더 앞\n{was}\n뒤\n{end}\n옆 {more}", flush=True)
        root, main_now, inside = redmine.get_issue(parent), rig.heads()["main"], A.names(rig, "main")
        posted, work = list(rig.posted), rig.work(WORK)
    section = CB.read(root["description"])
    kids = {w.issue: redmine.get_issue(w.issue) for c in section.cycles for w in c.works}
    good = {
        "플랜 다음에 분산을 물음": "분산" in (shown.get("distribute_ask") or {}).get("question", "") and made.get("ok") is True,
        "묻지 않으면 시작 거절": refused.get("ok") is False and refused.get("step") == "distribute",
        "초안이 먼저": draft.get("registered") is False and len(draft.get("tickets", ())) == len(B.JOBS) and quiet,
        "Root 가 새로 생기지 않음": not posted and work["redmine_issue_id"] == parent
        and all(k.get("parent") == parent for k in kids.values()) and len(kids) == len(B.JOBS),
        "플랜이 남아 있음": planned is not None and [t.id for t in planned.tasks] == ["T1", "T2"],
        "끝난 노트가 티켓 순서": "ticket_close.py show" in notes and "골조" not in notes and "prefill_close" not in notes,
        "빌드하고 머지함": r1 == 0 and "합친 검사 통과" in first and r2 == 0,
        "만족했는지 물음": all(w in merged for w in ("만족", "다음 사이클", "메인 브랜치")),
        "안 끝난 것을 보임": r3 == 0 and "플랜에서 안 끝난 것" in look and "T2" in look and "C1" in look,
        "한 번 멈춤": r4 == 1 and "안 끝난 것이 있다" in stopped and held,
        "답을 적고 적용함": all(m.get("ok") for m in moves) and r5 == 0 and main_now != tip
        and inside == {f for n in B.JOBS for f in B.files(n)},
        "모두 닫힘": root["status"] == TK.CLOSED and all(k["status"] == TK.CLOSED for k in kids.values()),
        "작업 폴더 그대로": same,
        "임시 폴더 없음": not B.there(),
        "원래 NS 그대로": B.untouched() == before,
    }
    print(f"시험 일감 #{parent} · 하위 {', '.join(f'#{i}' for i in kids)}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("처음부터 끝까지 이어짐" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
