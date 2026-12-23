"""`#1386` K3 — 티켓 없는 등록 · 파견 · 워커 지시문이 이 일감의 시작 커밋과 같은가.

등록과 파견 시나리오는 `tests/e2e/1381/k3_compare.py` 를 그대로 쓰고, 워커가 본문을 쓰고 커밋하는 시나리오와
지시문을 더한다. 인자도 같다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tests/e2e/1381"))

import k3_compare as K                              # noqa: E402

K.BASELINE = "d12d3379f510725f16538cad8fda3fcb21798ce2"
K.MIN_SCENARIOS = 25
FILES = ["pkg/a.py", "pkg/b.py"]


def fill(home, _cmd) -> str:
    (home / "pkg/a.py").write_text("def a():\n    # [DOC] 값 하나\n    return 1\n", encoding="utf-8")
    return "RESULT: DONE"


def idle(_home, _cmd) -> str:
    return "RESULT: DONE"


def resign(home, _cmd) -> str:
    (home / "pkg/a.py").write_text("def a(x):\n    # [DOC] 값 하나\n    return 1\n", encoding="utf-8")
    return "RESULT: DONE"


def blocked(_home, _cmd) -> str:
    return "the skeleton contradicts itself\nRESULT: BLOCKED"


def executed(rig, agent, judge=None, mode="claude"):
    import rig as R                                 # noqa: PLC0415
    wid = rig.register([R.spec("a")]).work_id
    rig.push_base(wid)
    got = rig.execute(wid, agent, judge=judge, mode=mode)
    return got, rig.commands, rig.notes, rig.heads()


def refuse(_files):
    from master.verdict import Verdict              # noqa: PLC0415
    return Verdict(False, None, findings=["없는 함수를 부른다"])


def nothing_to_do(rig):
    import rig as R                                 # noqa: PLC0415
    wid = rig.register([R.spec("b")]).work_id
    rig.push_base(wid)
    return rig.execute(wid, idle), rig.commands, rig.heads()


def new_file(rig):
    """골조 커밋에 없는 파일을 맡긴 티켓 없는 작업."""
    import rig as R                                 # noqa: PLC0415
    wid = rig.register([R.spec("n", target_files=["pkg/n.py"])]).work_id
    rig.push_base(wid)

    def make(home, _cmd):
        (home / "pkg/n.py").write_text("def n():\n    return 1\n", encoding="utf-8")
        return "RESULT: DONE"
    return rig.execute(wid, make), rig.commands, rig.notes, rig.heads()


def retried(rig):
    """층1 이 막은 조각을 다시 맡기면 피드백이 실린 커밋에서 이어 간다."""
    first = executed(rig, idle)
    wid = next(iter(rig.idx.works))
    return rig.execute(wid, fill), rig.commands, first, rig.heads()


def instructions(rig):
    from client.runtime import session1_conductor as S1      # noqa: PLC0415
    from master.work import lanes, runner           # noqa: PLC0415
    out = {}
    for windows in (False, True):
        facts = SimpleNamespace(windows=windows, path="C:\\x" if windows else "/x", home="/h", host="w", agy=True)
        for mode in ("claude", "codex"):
            out[f"{mode} windows={windows}"] = runner.worker_command(facts, "t", FILES, mode=mode)
    out["세션 1"] = [S1.instruction(FILES), S1.instruction(FILES, self_repo=True)]
    out["레인"] = [lanes.build_prompt({"pkg/a.py": "def a():\n    # [PSEUDO] A1\n    ...\n"}),
                  lanes.build_prompt({"Source/A.cpp": "// [PSEUDO] x\n"})]
    return out


def extra(run) -> None:
    run("실행 — 채움", lambda r: executed(r, fill))
    run("실행 — codex", lambda r: executed(r, fill, mode="codex"))
    run("실행 — 안 채움", lambda r: executed(r, idle))
    run("실행 — 이름 변경", lambda r: executed(r, resign))
    run("실행 — 막힘 보고", lambda r: executed(r, blocked))
    run("실행 — 층2 거절", lambda r: executed(r, fill, judge=refuse))
    run("실행 — 다시 시도", retried)
    run("실행 — 할 일 없음", nothing_to_do)
    run("실행 — 새 파일", new_file)
    run("지시문", instructions)


K.EXTRA = extra
K.ENTRY = __file__

if __name__ == "__main__":
    sys.exit(K.main())
