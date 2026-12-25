"""`#1412` K4 — 두 사이클을 실제 워커(`.43`)와 실제 Redmine 시험 일감으로 끝까지 돈다.

사이클 1 은 0단계 없이 시작한다. 인자 변경 · 함수 제거 · 새 함수 · 상수 수정 · 버릴 티켓 다섯을 검사 없이 커밋하고, 머지하기
전에 티켓과 대조한 결과를 본 뒤 하나만 버리고 나머지를 머지한다. 사이클 2 는 전진한 메인 작업 브랜치의 끝에서 시작해,
버린 일을 새 티켓으로 다시 하고, 앞 사이클이 만든 함수와 지운 함수를 부르던 자리를 고친다. 합친 코드는 실제로 불러 값을 본다.
큐와 Git 원격은 임시 폴더에 있다. 시험 Root 하나와 하위 여덟은 다시 돌릴 때 재사용한다.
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
from master.work import prefill_close, register     # noqa: E402

P, L, RIG, redmine, need = Q.P, Q.L, Q.RIG, Q.redmine, Q.need
L.SCRATCH = "ax-e2e-1412"
WORK = P.WORK = Q.WORK = "e2e-1412"
P.FIND = "ax-e2e-1412-root"
TITLE = P.TITLE = "#1412 시험 — 실제 작업이 아니다"
ROOT = P.ROOT = f"`#1412` 두 사이클 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n작은 함수 몇 개를 고친다."
START = {
    "money": "def total(prices):\n    return sum(prices)\n",
    "legacy": "def keep():\n    return 1\n\n\ndef old_total(prices):\n    return sum(prices)\n",
    "greet": "def bye(name):\n    return f\"Bye, {name}\"\n",
    "limits": "# 한 번에 담는 수\nLIMIT = 3\nNAME = \"cart\"\n",
    "note": "def plain(text):\n    return text\n",
    "report": "from pkg import legacy\n\n\ndef report(prices):\n    return legacy.old_total(prices)\n",
}
FIRST = {
    "money": {"type": TB.CHANGE, "target": "def total(prices)", "code": "def total(prices, rate):\n    ...",
              "todo": "인자 rate 를 더한다. 합계에 rate 를 곱해 돌려준다."},
    "legacy": {"type": TB.REMOVE, "target": "def old_total(prices)", "todo": "old_total 을 지운다. keep 은 그대로 둔다. "
               "이것을 부르는 pkg/report.py 는 사이클 2 의 티켓에서 고치기로 정했다. 여기서는 그대로 둔다."},
    "greet": {"type": TB.NEW, "target": "def hello(name)", "code": "def hello(name):\n    ...",
              "todo": "hello(\"a\") 는 \"Hello, a\" 를 돌려준다."},
    "limits": {"type": TB.CHANGE, "kind": "구간", "target": "LIMIT = 3", "todo": "LIMIT 의 값을 5 로 바꾼다."},
    "note": {"type": TB.NEW, "target": "def shout(text)", "code": "def shout(text):\n    ...",
             "todo": "shout(\"a\") 는 \"A\" 를 돌려준다."},
}
SECOND = {
    "greet": {"type": TB.CHANGE, "target": "def hello(name)", "code": "def hello(name, loud):\n    ...",
              "todo": "인자 loud 를 더한다. loud 가 참이면 결과를 모두 대문자로 돌려준다. 거짓이면 지금과 같다."},
    "note": {"type": TB.NEW, "target": "def shout(text)", "code": "def shout(text):\n    ...",
             "todo": "shout(\"a\") 는 \"A!\" 를 돌려준다."},
    "report": {"type": TB.CHANGE, "target": "def report(prices)",
               "todo": "지워진 legacy.old_total 대신 pkg.money 의 total 을 rate 1 로 부른다. 안 쓰게 된 import 는 지운다."},
}
COMMON = "from pkg import greet, legacy, limits, money, note; "
TRY = {1: (COMMON + "print(money.total([1, 2], 2), hasattr(legacy, 'old_total'), limits.LIMIT, greet.hello('a'))",
           "6 False 5 Hello, a"),
       2: (COMMON + "from pkg.report import report; print(money.total([1, 2], 2), report([1, 2]), limits.LIMIT, "
           "greet.hello('a', True), greet.hello('a', False), note.shout('a'))",
           "6 3 5 HELLO, A Hello, a A!")}


def specs(jobs: dict) -> list[dict]:
    return [RIG.spec(name, contracts="항목에 없는 코드는 바꾸지 않는다.",
                     items=[{"id": "A1", "kind": "함수", "files": [f"pkg/{name}.py"], **it}]) for name, it in jobs.items()]


def build(no: int):
    """합친 폴더에서 이 사이클까지의 함수를 실제로 불러 본다."""
    code, want = TRY[no]

    def run(tree) -> dict:
        r = subprocess.run([sys.executable, "-B", "-c", code], cwd=tree, capture_output=True, text=True)
        got = r.stdout.strip()
        return {"passed": got == want, "summary": f"실행 결과 {got}" if got else r.stderr.strip()[-300:]}
    return run


def seeded(tmp: Path):
    """시작 코드를 main 에 올린 시험 틀."""
    rig = RIG.Rig(tmp, work_id=WORK)
    for name, text in START.items():
        (rig.repo / f"pkg/{name}.py").write_text(text, encoding="utf-8")
    rig.main = rig.commit("시작 코드")
    RIG.git(rig.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
    return rig


def shown(rig, no: int):
    """보기 명령과 같은 일을 한다 → (마무리할 사이클, 합친 검사의 말)."""
    repo = rig.paths().repo
    was = rig.heads()
    ready = prefill_close.load(repo, WORK, api=rig.api, rm=redmine)
    passed, said = prefill_close.trial(repo, ready, build_fn=build(no), api=rig.api)
    print(f"{ready.text()}\n\n{said}\n", flush=True)
    need(passed and rig.heads() == was, f"합친 검사 — {said}")
    need(all(ln.ok for p in ready.pieces for ln in p.found.lines), "안 된 항목이 있다")
    need("ax-advance" not in RIG.git(repo, "worktree", "list"), "임시 폴더가 남았다")
    return ready, said


def merge(rig, no: int, ready) -> dict:
    got = prefill_close.merge(rig.paths().repo, WORK, seen=ready.seen, opinion="시험 — 결과가 맞다", build_fn=build(no),
                              api=rig.api, rm=redmine)
    need(got["ok"], f"머지 — {got['why']}")
    return got


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = P.root()
    with tempfile.TemporaryDirectory(prefix="ax-1412-") as td, seeded(Path(td)).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:
        base = f"task/{WORK}/base"
        need(rig.register(specs(FIRST), title=TITLE, original_request="#1412 두 사이클 시험이다. 실제 작업이 아니다.",
                          redmine=redmine, prefill=False, parent_issue=parent).ok, "사이클 1 등록")
        Q.refresh(rig, 1, rig.main)
        Q.run(rig, facts, 1)
        ready, said = shown(rig, 1)
        need("pkg/report.py" in said, "지운 이름을 부르는 자리를 보이지 않았다")
        bad = next(p for p in ready.pieces if "pkg/note.py" in p.task["target_files"])
        got = prefill_close.drop(rig.paths().repo, WORK, [bad.issue], reason="느낌표가 빠졌다", seen=ready.seen,
                                 opinion="시험 — 이것만 버린다", api=rig.api, rm=redmine)
        need(got["ok"] and got["left"] == 4, f"폐기 — {got}")
        heads = rig.heads()
        dropped = bad.branch not in heads and heads[base] == rig.main and len(heads) == 6
        one = merge(rig, 1, shown(rig, 1)[0])
        without = "shout" not in RIG.git(rig.bare, "show", f"{one['end_rev']}:pkg/note.py")

        def improve(draft=""):
            return register.improve_work(
                WORK, [register.TaskSpec(**s) for s in specs(SECOND)], round=2, paths=rig.paths(), queue_url=RIG.QUEUE,
                poster=rig.post, patch=rig.patch_, getter=lambda url: rig._call("GET", url.removeprefix(RIG.QUEUE)),
                redmine=redmine, draft=draft)

        need(improve(improve().draft.id).ok, "사이클 2 등록")
        Q.refresh(rig, 2, one["end_rev"])
        Q.run(rig, facts, 2)
        two = merge(rig, 2, shown(rig, 2)[0])
        ahead = subprocess.run(["git", "merge-base", "--is-ancestor", one["end_rev"], two["end_rev"]], cwd=rig.bare).returncode == 0
        attempts, heads = [t["attempt_count"] for t in rig.tasks()], rig.heads()
    body = redmine.get_issue(parent)["description"]
    section = CB.read(body)
    first, second = section.cycles
    kids = {w.issue: redmine.get_issue(w.issue) for c in section.cycles for w in c.works}
    said = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not said.startswith("[주의]"), said)
    good = {
        "고른 브랜치만 폐기": dropped and without and [w.issue for w in first.works if w.result.startswith("폐기")] == [bad.issue],
        "사이클 1 완료": (first.state, first.end_rev, len(first.works)) == (CB.DONE, one["end_rev"], 5),
        "같은 메인 브랜치가 전진": ahead and section.main_branch == base and heads == {"main": rig.main, base: two["end_rev"]}
        and second.start_rev == one["end_rev"],
        "사이클 2 완료": (second.state, second.end_rev, len(second.works)) == (CB.DONE, two["end_rev"], 3),
        "Root 본문 그대로": TB._lf(body).startswith(ROOT),
        "모두 닫힘": all(k["status"] == TK.CLOSED for k in [*kids.values(), redmine.get_issue(parent)]),
    }
    print(f"Root #{parent} · 하위 {', '.join(f'#{i}' for i in kids)} · 시도 {attempts}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("하나는 폐기하고 나머지는 머지 완료" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
