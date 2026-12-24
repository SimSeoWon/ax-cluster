"""`#1439` K3 — 실제 워커(`.43`)가 끝낸 티켓을 메인 브랜치에 넣고, 마감 명령이 그 기록을 받는지 본다.

티켓 둘 중 하나를 버리고 머지한 뒤 `main_apply` 의 show 와 apply 를 부른다. 티켓 닫기에서 한 번 끊고 다시 불러 이어지는지도
본다. Root 의 실물 시험은 합친 폴더와 운영 저장소 사본에서 실제로 돌린다. Redmine 은 실물이고, 큐 · Git 원격 · 운영 저장소 ·
마감 추적은 임시 폴더에 있다. 시험 Root 하나와 하위 둘은 다시 돌릴 때 재사용한다.
"""
from __future__ import annotations

import importlib.util
import secrets
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1405", HERE.parent / "1405/k4_live.py")
Q = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Q)

from master import case_run, issue_wrapup            # noqa: E402
from master import spec_block as SB                 # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.context_synth import issue_track        # noqa: E402
from master.work import main_apply, prefill_close    # noqa: E402

P, L, RIG, redmine, need = Q.P, Q.L, Q.RIG, Q.redmine, Q.need
L.SCRATCH = "ax-e2e-1439"
WORK = P.WORK = Q.WORK = "e2e-1439"
P.FIND = "ax-e2e-1439-root"
TITLE = P.TITLE = "#1439 시험 — 실제 작업이 아니다"
SPEC = f"""## 완료 조건
- K1 [E2E] 인사 함수를 실제로 부른다 · 경로: pkg/try_greet.py → pkg/greet.py · 입력: a · 기대: Hello, a · 명령: {sys.executable} -B pkg/try_greet.py"""
ROOT = P.ROOT = SB.put(f"`#1439` 메인 브랜치 적용 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n인사 함수가 없다.", SPEC)
JOBS = {
    "greet": {"type": TB.NEW, "target": "def hello(name)", "code": "def hello(name):\n    ...",
              "todo": "hello(\"a\") 는 \"Hello, a\" 를 돌려준다."},
    "note": {"type": TB.NEW, "target": "def shout(text)", "code": "def shout(text):\n    ...",
             "todo": "shout(\"a\") 는 \"A\" 를 돌려준다."},
}
START = {
    "pkg/greet.py": "def bye(name):\n    return f\"Bye, {name}\"\n",
    "pkg/note.py": "def plain(text):\n    return text\n",
    "pkg/try_greet.py": "from greet import hello\n\nprint(hello(\"a\"))\n",
    # 시험 원격에는 진짜 전수 검사가 없어, 같은 이름으로 부르는 작은 검사를 둔다
    "master/__init__.py": "",
    "master/sweep.py": "import os, pathlib\nassert os.environ[\"AX_PROJECTS_ROOT\"]\n"
                       "assert \"def hello\" in pathlib.Path(\"pkg/greet.py\").read_text()\nprint(\"실패 파일 0개\")\n",
}


def approve(parent: int) -> None:
    """Root 에 스펙 승인 기록이 없으면 남긴다."""
    got = redmine.get_issue(parent)
    if case_run.spec_approval(parent, got["description"], got.get("journals")):
        said = redmine.update_issue(parent, notes="[ax:interview-spec v=1]\n시험용 승인 기록\n\n"
                                                  + SB.digest_note(SB.parse(got["description"])))
        need(not said.startswith("[주의]"), said)


def seeded(tmp: Path):
    """시작 코드를 시험 원격의 메인 브랜치에 올린 틀."""
    rig = RIG.Rig(tmp, work_id=WORK)
    for name, text in START.items():
        path = rig.repo / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    rig.main = rig.commit("시작 코드")
    RIG.git(rig.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
    return rig


def merged(rig) -> dict:
    """티켓 하나를 버리고 남은 것을 분산작업 브랜치에 머지한다."""
    def look():
        return prefill_close.load(rig.paths().repo, WORK, api=rig.api, rm=redmine)

    ready = look()
    lost = next(p for p in ready.pieces if "pkg/note.py" in p.task["target_files"])
    kw = {"api": rig.api, "rm": redmine}
    got = prefill_close.drop(rig.paths().repo, WORK, [lost.issue], reason="필요 없다", seen=ready.seen, opinion="시험 — 버린다", **kw)
    need(got["ok"], f"버리기 — {got}")
    got = prefill_close.merge(rig.paths().repo, WORK, seen=look().seen, opinion="시험 — 맞다",
                              build_fn=lambda tree: {"passed": True, "summary": "시험"}, **kw)
    need(got["ok"], f"머지 — {got}")
    return {"lost": lost, "end": got["end_rev"]}


def wrapped(parent: int, op: Path, root: Path) -> tuple[bool, str]:
    """마감 명령이 이 기록을 받아 배달 직전까지 가나. 재기동과 배달은 부르지 않는다."""
    deps = issue_wrapup.Deps(track=lambda i, p: issue_track.current(root, i), lock=lambda p: None, freshness=lambda: [])
    got = issue_wrapup.run(parent, repo=op, dry_run=True, deps=deps, out=lambda line: None)
    cases, why = issue_wrapup._e2e(parent, op)
    said = "\n".join([*got.lines, why or case_run.summary(cases)])
    return any("main=origin/main" in line for line in got.lines) and not why and all(c["ok"] for c in cases), said


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = P.root()
    approve(parent)
    with tempfile.TemporaryDirectory(prefix="ax-1439-") as td, seeded(Path(td)).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:
        op, root = Path(td) / "op", Path(td) / "twin"
        root.mkdir()
        RIG.git(Path(td), "clone", "-q", "-b", "main", str(rig.bare), str(op))
        specs = [RIG.spec(name, contracts="항목에 없는 코드는 바꾸지 않는다.",
                          items=[{"id": "A1", "kind": "함수", "files": [f"pkg/{name}.py"], **it}]) for name, it in JOBS.items()]
        need(rig.register(specs, title=TITLE, original_request="#1439 메인 브랜치 적용 시험이다. 실제 작업이 아니다.",
                          redmine=redmine, prefill=False, parent_issue=parent).ok, "등록")
        Q.refresh(rig, 1, rig.main)
        Q.run(rig, facts, 1)
        one = merged(rig)
        kept, kw = rig.heads(), {"api": rig.api, "root": root}
        shown = main_apply.show(op, WORK, rm=redmine, **kw)
        print(shown["text"] + "\n", flush=True)
        quiet = rig.heads() == kept and redmine.get_issue(parent)["status"] != TK.CLOSED
        need(shown["ok"], "검사가 통과하지 않았다")

        def apply(rm):
            return main_apply.apply(op, WORK, seen=shown["seen"], opinion="시험 — 넣자", hooks={}, rm=rm, **kw)

        cut = apply(SimpleNamespace(get_issue=redmine.get_issue, update_issue=lambda *a, **k: "[주의] 시험으로 끊었다"))
        between = redmine.get_issue(parent)["status"]
        done, again = apply(redmine), apply(redmine)
        now, heads = RIG.git(op, "rev-parse", "HEAD"), rig.heads()
        track = issue_track.current(root, parent)
        hashes = {h["sha"] for h in track["hashes"]}
        worker = next(h for b, h in kept.items() if "/r1/" in b and b != one["lost"].branch)
        merges = RIG.git(rig.bare, "rev-list", "--first-parent", f"{rig.main}..main").splitlines()
        ok, said = wrapped(parent, op, root)
        print(said + "\n", flush=True)
        attempts = [t["attempt_count"] for t in rig.tasks()]
        lost_in = RIG.git(op, "log", "--format=%H").split()
    got = redmine.get_issue(parent)
    good = {
        "보는 동안 그대로": quiet,
        "끊긴 뒤 이어서 끝냄": not cut["ok"] and "다시 부르면" in cut["why"] and between != TK.CLOSED and done["ok"] and not done["already"],
        "두 번 넣지 않음": again["ok"] and again["already"] and len(merges) == 1,
        "운영 저장소 사본이 맞춰짐": now == heads["main"] == done["commit"],
        "워커 커밋이 추적에 오름": worker in hashes and (track["base"], track["end"]) == (rig.main, now),
        "버린 티켓은 안 들어감": one["lost"].head not in lost_in,
        "원격 브랜치는 그대로": {k: v for k, v in heads.items() if k != "main"} == {k: v for k, v in kept.items() if k != "main"},
        "Root 티켓이 닫힘": got["status"] == TK.CLOSED and "사용자: 시험 — 넣자" in str(got["journals"][-1]),
        "마감 명령이 받음": ok,
    }
    print(f"Root #{parent} · 시도 {attempts}")
    print(" · ".join(f"{name} {'예' if v else '아니오'}" for name, v in good.items()))
    print("메인 브랜치 적용이 끝까지 이어짐" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
