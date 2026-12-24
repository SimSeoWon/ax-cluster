"""`#1422` K4 — 되돌린 자리에서 다시 진행하고 한 번에 정리하기까지를 실제 워커(`.43`)와 Redmine 시험 일감으로 돈다.

사이클 1 에서 티켓 둘 중 하나를 버리고 머지한다. 사이클 2 를 머지한 뒤 사이클 1 로 되돌리고, 사이클 3 을 그 자리에서 열어
머지한다. 시험 원격의 메인 브랜치에 적용한 다음, 버린 것과 되돌린 것까지 브랜치를 한 번에 지운다. 코드는 실제로 불러 값을 본다.
큐와 Git 원격은 임시 폴더에 있다. 시험 Root 하나와 하위 넷은 다시 돌릴 때 재사용한다.
"""
from __future__ import annotations

import importlib.util
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1405", HERE.parent / "1405/k4_live.py")
Q = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Q)

from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.work import branch_clean, cycle_revert, prefill_close, register, review     # noqa: E402

P, L, RIG, redmine, need = Q.P, Q.L, Q.RIG, Q.redmine, Q.need
L.SCRATCH = "ax-e2e-1422"
WORK = P.WORK = Q.WORK = "e2e-1422"
P.FIND = "ax-e2e-1422-root"
TITLE = P.TITLE = "#1422 시험 — 실제 작업이 아니다"
ROOT = P.ROOT = f"`#1422` 되돌리기 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n인사 함수를 고친다."
HELLO = {"target": "def hello(name)", "type": TB.CHANGE}
JOBS = {
    1: {"greet": {"type": TB.NEW, "target": "def hello(name)", "code": "def hello(name):\n    ...",
                  "todo": "hello(\"a\") 는 \"Hello, a\" 를 돌려준다."},
        "note": {"type": TB.NEW, "target": "def shout(text)", "code": "def shout(text):\n    ...",
                 "todo": "shout(\"a\") 는 \"A\" 를 돌려준다."}},
    2: {"greet": {**HELLO, "todo": "결과를 모두 대문자로 돌려준다. hello(\"a\") 는 \"HELLO, A\" 다."}},
    3: {"greet": {**HELLO, "todo": "끝에 느낌표를 붙인다. hello(\"a\") 는 \"Hello, a!\" 다. 나머지 글자는 그대로다."}},
}
WANT = {1: "Hello, a", 2: "HELLO, A", 3: "Hello, a!"}
OPINION = {2: "인사가 눈에 띄지 않는다", 3: "대문자는 시끄럽다. 느낌표만 붙이자"}


def specs(no: int) -> list[dict]:
    said = {"opinion": OPINION[no]} if no in OPINION else {}
    return [RIG.spec(name, contracts="항목에 없는 코드는 바꾸지 않는다.", **said,
                     items=[{"id": "A1", "kind": "함수", "files": [f"pkg/{name}.py"], **it}]) for name, it in JOBS[no].items()]


def hello(tree) -> str:
    """그 폴더의 hello 를 실제로 부른 결과."""
    r = subprocess.run([sys.executable, "-B", "-c", "from pkg import greet; print(greet.hello('a'))"], cwd=tree,
                       capture_output=True, text=True)
    return r.stdout.strip() or r.stderr.strip()[-300:]


def build(no: int):
    def run(tree) -> dict:
        got = hello(tree)
        return {"passed": got == WANT[no], "summary": f"실행 결과 {got}"}
    return run


def seeded(tmp: Path):
    """시작 코드를 시험 원격의 메인 브랜치에 올린 틀."""
    rig = RIG.Rig(tmp, work_id=WORK)
    (rig.repo / "pkg/greet.py").write_text("def bye(name):\n    return f\"Bye, {name}\"\n", encoding="utf-8")
    (rig.repo / "pkg/note.py").write_text("def plain(text):\n    return text\n", encoding="utf-8")
    rig.main = rig.commit("시작 코드")
    RIG.git(rig.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
    return rig


def load(rig):
    return prefill_close.load(rig.paths().repo, WORK, api=rig.api, rm=redmine)


def merge(rig, no: int) -> dict:
    ready = load(rig)
    print(ready.text() + "\n", flush=True)
    got = prefill_close.merge(rig.paths().repo, WORK, seen=ready.seen, opinion=f"시험 — 사이클 {no} 이 맞다", build_fn=build(no),
                              api=rig.api, rm=redmine)
    need(got["ok"], f"머지 — {got['why']}")
    return got


def cycle(rig, facts, no: int, start: str) -> dict:
    """사이클을 열어 워커에게 맡기고 머지한다."""
    def improve(draft=""):
        return register.improve_work(
            WORK, [register.TaskSpec(**s) for s in specs(no)], round=no, paths=rig.paths(), queue_url=RIG.QUEUE,
            poster=rig.post, patch=rig.patch_, getter=lambda url: rig._call("GET", url.removeprefix(RIG.QUEUE)),
            redmine=redmine, draft=draft)

    draft = improve().draft
    need(all(OPINION[no] in t["body"] for t in draft.tickets), f"의견이 초안에 없다 — {draft.tickets}")
    need(improve(draft.id).ok, f"사이클 {no} 등록")
    Q.refresh(rig, no, start)
    Q.run(rig, facts, no)
    return merge(rig, no)


def apply_main(rig, tmp: Path):
    """요청자의 체크아웃에서 시험 원격의 메인 브랜치에 적용한다."""
    mine = tmp / "requester"
    RIG.git(tmp, "clone", "-q", str(rig.bare), str(mine))
    work, tasks = review.fetch_work(WORK, api=rig.api)
    got = review.finalize_work(mine, work_id=WORK, work=work, tasks=tasks, confirm=True, reviewer="시험", api=rig.api)
    need(got.ok, f"메인 브랜치 적용 — {got}")
    RIG.git(mine, "fetch", "-q", "origin")
    RIG.git(mine, "checkout", "-q", "--detach", "origin/main")
    return hello(mine)


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = P.root()
    with tempfile.TemporaryDirectory(prefix="ax-1422-") as td, seeded(Path(td)).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:
        repo, base = rig.paths().repo, f"task/{WORK}/base"
        need(rig.register(specs(1), title=TITLE, original_request="#1422 되돌리기 시험이다. 실제 작업이 아니다.",
                          redmine=redmine, prefill=False, parent_issue=parent).ok, "사이클 1 등록")
        Q.refresh(rig, 1, rig.main)
        Q.run(rig, facts, 1)
        ready = load(rig)
        lost = next(p for p in ready.pieces if "pkg/note.py" in p.task["target_files"])
        got = prefill_close.drop(repo, WORK, [lost.issue], reason="필요 없다", seen=ready.seen, opinion="시험 — 이것은 버린다",
                                 api=rig.api, rm=redmine)
        need(got["ok"], f"버리기 — {got}")
        one = merge(rig, 1)
        two = cycle(rig, facts, 2, one["end_rev"])
        undo = cycle_revert.load(repo, WORK, 1, api=rig.api, rm=redmine)
        print(undo.text() + "\n", flush=True)
        back = cycle_revert.apply(repo, WORK, 1, seen=undo.seen, reason="대문자가 시끄럽다", opinion="시험 — 1 로 되돌린다",
                                  api=rig.api, rm=redmine)
        need(back["ok"], f"되돌리기 — {back}")
        tree = [RIG.git(rig.bare, "rev-parse", f"{c}^{{tree}}") for c in (one["end_rev"], back["commit"])]
        ahead = RIG.git(rig.bare, "rev-parse", f"{back['commit']}^") == two["end_rev"]
        three = cycle(rig, facts, 3, back["commit"])
        kept = rig.heads()
        value = apply_main(rig, Path(td))
        stay = {k: v for k, v in rig.heads().items() if k != "main"} == {k: v for k, v in kept.items() if k != "main"}
        sweep = branch_clean.load(repo, WORK, api=rig.api, rm=redmine)
        print(sweep.text() + "\n", flush=True)
        done = branch_clean.apply(repo, WORK, seen=sweep.seen, opinion="시험 — 모두 지운다", api=rig.api, rm=redmine)
        need(done["ok"], f"정리 — {done}")
        left, saved = list(rig.heads()), RIG.git(repo, "rev-parse", f"refs/ax/pruned/{lost.branch}") == lost.head
        attempts = [t["attempt_count"] for t in rig.tasks()]
    body = redmine.get_issue(parent)["description"]
    section = CB.read(body)
    kids = {w.issue: redmine.get_issue(w.issue) for c in section.cycles for w in c.works}
    said = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not said.startswith("[주의]"), said)
    good = {
        "내용이 사이클 1 과 같다": tree[0] == tree[1] and ahead,
        "사이클 기록": [c.state for c in section.cycles] == [CB.DONE, CB.REVERTED, CB.DONE]
        and section.cycles[2].start_rev == back["commit"] and section.cycles[2].end_rev == three["end_rev"],
        "브랜치를 끝까지 남겼다": len(kept) == 6 and base in kept and stay,
        "메인 브랜치의 결과": value == WANT[3],
        "한 번에 정리": left == ["main"] and done["deleted"] == 5 and saved and "5개" in section.cleaned,
        "Root 본문 그대로": TB._lf(body).startswith(ROOT),
        "모두 닫힘": all(k["status"] == TK.CLOSED for k in [*kids.values(), redmine.get_issue(parent)]),
    }
    print(f"Root #{parent} · 하위 {', '.join(f'#{i}' for i in kids)} · 시도 {attempts}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("되돌린 자리에서 다시 진행하고 한 번에 정리 완료" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
