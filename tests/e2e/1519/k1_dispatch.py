"""#1519 K1 — 티켓 태스크의 파견 결과가 옛 코드를 지우기 전과 같고, 티켓 없는 태스크는 워커에 가지 않는다.

임시 큐 · 임시 Git 원격 · 메모리 Redmine · 가짜 워커로 실제 파견 코드를 돌린다. `before.json` 은 지우기 전 코드
(6eb2878f)에서 `--save` 로 저장한 결과다.
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381")]

import rig as RIG                                                  # noqa: E402
import test_work_ticket_run as T                                   # noqa: E402
from client.runtime import session1_conductor as S1                # noqa: E402
from master.work import autodispatch, infer, lanes, runner         # noqa: E402

BEFORE = Path(__file__).with_name("before.json")
TIME = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d)?(\.\d+)?([+-]\d\d:?\d\d|Z)?")


def write_return(name: str, value: int):
    def agent(rig, home, _cmd):
        no = T.ticket_no(rig)
        T.tool(rig, "work_start_ticket", issue_id=no)
        T.write(home, name, f"def {name}():\n    return {value}\n")
        return T.DONE
    return agent


def nothing(_rig, _home, _cmd):
    return T.DONE


def refuse(rig, home, _cmd):
    T.write(home, "a", "def a():\n    return 1\n")
    T.tool(rig, "work_report_blocked", issue_id=T.ticket_no(rig), reason="A1 의 a() 가 이미 1 을 돌려준다")
    return T.BLOCKED


def say(text: str):
    return lambda _rig, _home, _cmd: text


class Broken(str):
    """지휘자가 오류로 끝나며 남긴 말. 워커 실행의 종료 코드가 0 이 아니다."""


# 이름 → (작업 항목, 차례대로 부를 워커)
AGENTS = {
    "고친다": (T.one("a"), [write_return("a", 1)]),
    "새 파일": (T.new("n"), [write_return("n", 1)]),
    "바뀐 것이 없어 다시 맡긴다": (T.one("a"), [nothing, write_return("a", 2)]),
    "세 번 모두 바뀐 것이 없다": (T.one("a"), [say("RESULT: DONE"), say("다시 봤다\nRESULT: DONE"),
                                    say("또 봤다\nRESULT: DONE")]),
    "할 수 없다": (T.one("a"), [refuse, refuse]),
    "한도 소진": (T.one("a"), [Broken("You've hit your session limit · resets 3:30pm")]),
    "인증 실패": (T.one("a"), [Broken("AX_CLAUDE_AUTH_FAILED: 로그인이 풀렸다")]),
    "실행 환경 실패": (T.one("a"), [Broken("CreateProcessAsUserW failed: 5")]),
    "그 밖의 오류": (T.one("a"), [Broken("연결이 끊겼다"), write_return("a", 3)]),
    "표지가 없다": (T.one("a"), [say("다 했습니다")]),
}


def snapshot(rig, rm, results: list, lines: list) -> dict:
    """비교할 값. 실행마다 달라지는 폴더 · 권한 · 시각은 지운다."""
    heads = rig.heads()
    made = {b: RIG.git(rig.bare, "diff", rig.main, rev) for b, rev in heads.items()}
    keep = ("status", "attempt_count", "last_result", "last_feedback", "fail_reason", "fail_detail", "branch",
            "ticket_id", "infra_undecided", "worker_id", "result_summary")
    tasks = [{k: t.get(k) for k in keep} for t in rig.tasks()]
    raw = json.dumps({"results": results, "commands": rig.commands, "tasks": tasks, "heads": sorted(heads),
                      "diffs": made, "redmine": rm.log, "log": lines}, ensure_ascii=False, default=str, sort_keys=True)
    raw = raw.replace(str(rig.tmp), "<tmp>")
    if rig.grant:
        raw = raw.replace(rig.grant, "<grant>")
    raw = TIME.sub("<시각>", raw)
    raw = re.sub(r"\b\d+(\.\d+)?(초|s)\b", "<초>", raw)
    return json.loads(raw)


def with_agents(item: dict, agents: list) -> dict:
    with T.running() as (rig, rm):
        wid, lines, results = T.register(rig, rm, item), [], []
        with patch.object(infer, "_log", lines.append):
            for agent in agents:
                if isinstance(agent, Broken):
                    with patch.object(runner, "run_worker", lambda *a, said=str(agent), **kw: (1, said)):
                        results.append(rig.execute(wid, None, redmine=rm))
                    continue
                results.append(rig.execute(wid, lambda home, cmd, a=agent: a(rig, home, cmd), redmine=rm))
        return snapshot(rig, rm, results, lines)


def with_lane(ok: bool) -> dict:
    with T.running() as (rig, rm):
        wid, lines, asked = T.register(rig, rm, T.new("n")), [], []

        def chain(facts, skeleton, *, ticket="", **kw):
            asked.append(lanes.build_prompt(skeleton, ticket=ticket))
            if not ok:
                return lanes.LaneRun(lane="agy", ok=False, reason="형식을 못 읽었다", failure_kind="format"), []
            T.write(Path(facts.path), "n", "def n():\n    return 1\n")
            return lanes.LaneRun(lane="agy", ok=True), []

        with patch.object(lanes, "run_chain", chain), patch.object(infer, "_log", lines.append):
            got = rig.execute(wid, None, mode="lane", redmine=rm)
        return {**snapshot(rig, rm, [got], lines), "asked": asked}


def instructions() -> dict:
    return {"마스터": runner.WORK_TICKET_INSTRUCTION, "세션 1": S1.WORK_TICKET_INSTRUCTION,
            "웨이파인더": runner.NODE_TICKET_INSTRUCTION, "레인": lanes.INSTRUCTION_TICKET}


def collect() -> dict:
    # 한도 소진은 보류를 파일로 남긴다. 운영의 보류 파일(`~/.cache/ax-dispatch`)을 건드리지 않게 임시 폴더로 돌린다.
    with tempfile.TemporaryDirectory() as tmp, patch.object(autodispatch, "HOLD_FILE", Path(tmp) / "hold.json"):
        return _collect()


def _collect() -> dict:
    got = {name: with_agents(*given) for name, given in AGENTS.items()}
    return {**got, "레인": with_lane(True), "레인 실패": with_lane(False), "지시문": instructions()}


def without_ticket() -> list[str]:
    """티켓 없이 시작한 옛 작업은 워커에 보내지 않고 이유를 남긴다."""
    bad, ran, lines = [], [], []
    with T.running() as (rig, rm):
        wid = rig.old_work()
        rig.push_base(wid)
        with patch.object(infer, "_log", lines.append):
            got = rig.execute(wid, lambda home, cmd: ran.append(cmd) or T.DONE, redmine=rm)
        task = rig.tasks()[0]
        if ran or rig.commands:
            bad.append(f"워커를 불렀다 — {rig.commands}")
        said = json.dumps([got, task.get("fail_detail"), lines], ensure_ascii=False, default=str)
        if "하위 티켓이 없" not in said:
            bad.append(f"이유가 없다 — {said[:600]}")
        if task["status"] in ("claimed", "verified", "submitted"):
            bad.append(f"태스크 상태 {task['status']}")
    return bad


def differ(old, new, at: str = "") -> list[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        return [d for k in sorted({*old, *new}) for d in differ(old.get(k), new.get(k), f"{at}/{k}")]
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [d for i, (a, b) in enumerate(zip(old, new)) for d in differ(a, b, f"{at}[{i}]")]
    return [] if old == new else [f"{at}\n      전: {str(old)[:300]}\n      후: {str(new)[:300]}"]


def main() -> int:
    now = collect()
    if "--save" in sys.argv:
        BEFORE.write_text(json.dumps(now, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"저장 {BEFORE} — {len(now)}개")
        return 0
    old, failed = json.loads(BEFORE.read_text(encoding="utf-8")), 0
    now = json.loads(json.dumps(now, ensure_ascii=False))
    for name in old:
        diff = differ(old[name], now.get(name))
        failed += bool(diff)
        print(f"  {'다르다' if diff else '같다'} — {name}")
        for line in diff[:6]:
            print(f"    {line}")
    bad = without_ticket() if "--tickets-only" not in sys.argv else []
    failed += bool(bad)
    print(f"  {'실패' if bad else '통과'} — 티켓 없는 태스크 {' · '.join(bad)}")
    print("K1 실패" if failed else "K1 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
