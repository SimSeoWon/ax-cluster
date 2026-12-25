"""`#1474` — 일감 하나를 진행할 때 분산 작업으로 가는 길이 끊기지 않는지 본다.

플랜 다음의 분산 제안 · 같은 일감을 Root 로 쓰기 · 로컬 브랜치 · 머지 뒤의 물음 · 안 끝난 플랜 · 노트와 알림 ·
게임 프로젝트의 티켓 맞추기 · 나중에 붙인 플랜. 임시 큐와 임시 Git 원격, 메모리 Redmine 을 쓴다.
실행: .venv/bin/python master/test_ticket_flow.py
"""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master")]

import test_failed_work_terminal as FT              # noqa: E402
import test_requester_apply as RA                   # noqa: E402
import test_requester_close as RC                   # noqa: E402
from master import plan_block as PB                 # noqa: E402
from master import plan_proposal as PP              # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master.task_queue import logic_cleanup         # noqa: E402
from master.work import followup                    # noqa: E402

T, check = RC.T, RC.check
SKILLS = REPO / "master/client/skills"
HOST = "192.168.0.33"


def text(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8")


def tasks(*targets: str) -> list[dict]:
    return [{"id": f"T{i}", "goal": "만들기", "target": t} for i, t in enumerate(targets, 1)]


def plan(state: str = "대기", checked: str = "미확인") -> tuple[list, list]:
    """하나는 끝났고 하나는 `state` 인 플랜."""
    return ([PB.IssuePlanTask("T1", "완료", "인벤토리", evidence="abc1234"),
             PB.IssuePlanTask("T2", state, "에디터에서 사고팔기", evidence="" if state == "대기" else "사용자 확인")],
            [PB.IssuePlanCheck("C1", checked, "사고팔린다", "" if checked == "미확인" else "사용자 확인")])


# ── ① 분산 제안 ─────────────────────────────────────────────────────────

TWO = ("Source/NS/NSInventory.h · Source/NS/NSInventory.cpp", "Source/NS/NSShop.h/.cpp")
ONE = ("Source/NS/NSInventory.h", "Source/NS/NSInventory.cpp · Source/NS/Tests/NSInventoryTest.cpp")


def test_count():
    from master import distribute_ask as DA
    for name, targets, want in (("머리말과 본문은 한 클래스", ONE, 1), ("둘", TWO, 2), ("이름만 적어도 센다", ("UNSInventory", "ANSShop"), 2),
                                ("이름과 파일이 겹치면 하나", ("UNSInventory(NSInventory.h)",), 1), ("파이썬", ("pkg/a.py", "pkg/b.py"), 2),
                                ("문서와 검사", ("docs/a.md", "pkg/test_a.py · pkg/a.py"), 1), ("빈 대상", ("",), 0),
                                ("이름.* 둘", ("GAS/NSGA_MeleeAttack.* · NSCharacter.*",), 2),
                                ("이름.* 와 이름.h 는 하나", ("NSShop.*", "NSShop.h/.cpp"), 1),
                                ("검사 파일과 이름 자리의 *", ("pkg/a.*, pkg/test_a.*", "reports/452-*.md · pkg/test_*.py · Source/NS/*.h"), 1)):
        got = DA.classes(targets)
        check(f"① {name}", len(got) == want, str(got))


def test_propose():
    body = PB.append("본문", plan()[0])

    def propose(*targets):
        return PP.propose(7, tasks(*targets), [], "시험", getter=lambda i: {"description": body, "journals": []},
                          noter=lambda *a, **k: "ok")
    got = propose(*TWO).get("distribute_ask") or {}
    check("① 클래스가 둘이면 플랜 제안이 분산을 물으라고 알린다", "분산" in got.get("question", "") and len(got.get("classes", ())) == 2, str(got))
    check("① 하나면 묻지 않는다", "distribute_ask" not in propose(*ONE))


def test_start():
    with tempfile.TemporaryDirectory(prefix="ax-1479-") as td:
        starting(Path(td))


def starting(root: Path):
    from master import distribute_ask as DA
    from master import interview_ledger as IL
    notes, runs = [], []

    def typed(text: str) -> str:
        return IL.record_prompt(root, text, session="창")["id"]

    def start(targets, answer="", check_only=False, lock="free", ok=True):
        notes.clear()
        runs.clear()
        listed = [PB.IssuePlanTask(t["id"], "대기", t["goal"], t["target"]) for t in tasks(*targets)]

        def run(only):
            runs.append(only)
            return {"ok": ok, "lock_state": lock, "why": "" if ok else "잠금"}
        return DA.start(7, answer, check_only, run, root=root, getter=lambda i: {"description": PB.append("본문", listed)},
                        noter=lambda i, **k: notes.append(k["notes"]) or "ok")
    asked = typed("이 플랜으로 하자")
    got = start(TWO, asked)
    check("① 묻지 않고 시작하면 거절한다", not got["ok"] and got["step"] == "distribute" and runs == [True] and not notes, str(got))
    before = IL._load(root)
    check("① 점검에서도 미리 알린다", start(TWO, check_only=True).get("step") == "distribute" and runs == [True])
    check("① 답이 없는 점검은 입력 기록에도 적지 않는다", IL._load(root) == before)
    said = typed("아니, 여기서 하자")
    before = IL._load(root)
    check("① 점검은 아무것도 적지 않는다", start(TWO, said, check_only=True)["ok"] and runs == [True] and not notes
          and IL._load(root) == before, str(IL._load(root).get("used")))
    got = start(TWO, said)
    check("① 사용자의 답이 있으면 시작하고 그 말을 남긴다", got["ok"] and runs == [True, False] and "아니, 여기서 하자" in "".join(notes), str(notes))
    check("① 클래스가 하나면 바로 시작한다", start(ONE)["ok"] and runs == [True, False] and not notes)
    check("① 하던 일감은 다시 묻지 않는다", start(TWO, lock="paused")["ok"] and start(TWO, lock="active")["ok"])
    check("① 다른 거절은 그대로 전한다", start(TWO, ok=False).get("why") == "잠금" and runs == [True])


def test_registered():
    """플랜에 동의한 말은 분산하지 않는다는 답이 아니다 (`#1484`). 요청자가 부르는 8101 경로로 본다."""
    from master import interview_ledger as IL
    from master import issue_remote
    from master import plan_tools as PT
    issue, box = {"description": PB.append("본문", plan()[0][:1]), "journals": []}, {}
    notes, started = [], []

    def note(_i, notes="", **_k):
        issue["journals"].append({"id": len(issue["journals"]) + 1, "notes": notes})
        return "ok"

    def update(_i, *, description, **_k):
        issue["description"] = description
        return "ok"

    def begin(_project, number, *, check_only, **_k):
        if not check_only:
            started.append(number)
        return {"ok": True, "lock_state": "free"}
    with T.running() as (rig, _rm), patch.object(PP, "_default_getter", lambda _i: issue), \
            patch.object(PP, "_default_noter", note), patch.object(PP, "_default_diagnose", lambda *_a: None), \
            patch.object(PP, "_default_linked", lambda *_a: []), patch.object(PT, "_default_getter", lambda _i: issue), \
            patch.object(PT, "_default_updater", update), patch.object(issue_remote, "infra_start", begin), \
            patch.object(issue_remote, "default_getter", lambda _i: issue), \
            patch.object(issue_remote, "default_noter", lambda _i, **k: notes.append(k["notes"]) or "ok"):
        root = rig.tmp / T.RIG.PROJECT

        def call(path, **given):
            return rig._call("POST", f"/api/v1/{path}", {"project": T.RIG.PROJECT, "issue_id": 7, **given})

        def register(name: str, agreed: str, goal: str) -> dict:
            listed = [{"id": "T1", "goal": "인벤토리"}, *({**t, "id": f"N{i}", "goal": goal} for i, t in enumerate(tasks(*TWO), 1))]
            before = IL._load(root).get("shown", [])
            asked = call("plan/propose", tasks=listed, checklist=[], why="시험", prompt_id=T.typed(rig, "플랜 보여 줘"))
            check(f"① {name} — 제안은 물을 말만 준다", "분산" in asked.get("distribute_ask", {}).get("question", "")
                  and IL._load(root).get("shown", []) == before, str(asked))
            box["agreed"] = T.typed(rig, agreed)
            return call("plan/set", tasks=listed, why="시험", user_answer=agreed,
                        answer_context={"prompt_id": box["agreed"], "action": "confirm", "option": 1})
        got = register("첫 플랜", "이 플랜으로 등록하고 직접 하자", "만들기")
        check("① 등록하면 분산을 물으라고 알린다", got["ok"] and "분산" in got.get("distribute_ask", {}).get("question", ""), str(got))
        got = call("issue/start", prompt_id=box["agreed"])
        check("① 플랜에 동의한 말로는 시작하지 못한다", got.get("step") == "distribute" and not started, str(got))
        got = register("고친 플랜", "고친 플랜도 좋다", "고치기")
        check("① 고친 플랜도 등록된다", got["ok"], str(got))
        got = call("issue/start", prompt_id=box["agreed"])
        check("① 고친 플랜에 동의한 말로도 시작하지 못한다", got.get("step") == "distribute" and not started, str(got))
        got = call("issue/start", prompt_id=T.typed(rig, "여기서 하자"))
        check("① 등록한 뒤에 한 말로 시작한다", got["ok"] and started == [7] and "여기서 하자" in "".join(notes), str(got))


# ── ② ③ 일감 진행 안내 ──────────────────────────────────────────────────

def test_issue_skill():
    skill = text("master/client/skills/ax-issue/SKILL.md")
    check("① 안내가 분산을 묻고 답을 싣는다", "distribute_ask" in skill and "prompt_id" in skill and "distribute_answer" not in skill)
    check("② 같은 일감을 Root 로 쓴다", "parent_issue" in skill and "ticket-request.md" in skill)
    check("③ 사본 폴더를 만들지 않는다", "worktree add" not in skill and "worktree remove" not in skill and "-issue-" not in skill)
    check("③ 로컬 브랜치를 딴다", "switch -c" in skill)
    said = text("client/runtime/client_mcp.py")
    said = said[said.index('{"name": "issue_start"'):said.index('{"name": "issue_finish"')]
    check("③ 도구 설명도 같다", "worktree" not in said and "prompt_id" in said)


# ── ④ 머지 뒤 ───────────────────────────────────────────────────────────

def test_after_merge():
    with RC.ready() as (rig, rm, wid):
        me = RC.Requester(rig)
        rc, said = me.run("merge", wid, "--seen", me.seen(wid), "--opinion", "좋다")
        check("④ 머지하면 물을 것을 알린다", rc == 0 and all(w in said for w in ("만족", "다음 사이클", "메인 브랜치")), said)
    for path in ("master/client/skills/ax-advance/reference/ticket-close.md", "master/skills/ax-plan/reference/prefill.md"):
        check(f"④ 안내도 묻는다 — {Path(path).name}", "만족" in text(path))


# ── ⑤ ⑨ 안 끝난 플랜 ────────────────────────────────────────────────────

def put_plan(me, how: str, **state) -> None:
    """Root 에 플랜을 붙인다. `adopted` 는 원래 있던 일감, `later` 는 새로 만든 Root 에 나중에 붙인 것이다."""
    issue, (todo, checks) = me.rm.issues[101], plan(**state)
    lines = TB._lf(issue["description"]).split("\n")
    at = TB.cycles_at(lines)
    cycles = "\n".join(lines[at[0]:at[1] + 1])
    if how == "adopted":
        ticket = TB.parse(issue["description"])
        issue["description"] = f"{TB.embed(PB.append('원래 글', todo, checklist=checks), ticket)}\n{cycles}\n"
    else:
        issue["description"] = PB.append(issue["description"], todo, checklist=checks)


def test_open_plan():
    for how, mark in (("adopted", "⑤"), ("later", "⑨")):
        with RA.ready() as me:
            start = me.rm.issues[101]["description"]
            put_plan(me, how)
            before, seen = me.world(), me.show("main")
            check(f"{mark} {how} — 결과와 함께 안 끝난 것을 보인다", me.said[0] == 0 and len(seen) == 12
                  and all(w in me.said[1] for w in ("T2", "C1", "에디터에서 사고팔기")) and "T1" not in me.said[1], me.said[1])
            rc, said = me.do("main", seen)
            check(f"{mark} {how} — 안 끝났으면 적용하지 않는다", rc == 1 and "T2" in said and "C1" in said and me.world() == before, said)
            me.rm.issues[101]["description"] = start
            put_plan(me, how, state="완료", checked="충족")
            rc, said = me.do("main", seen)
            check(f"{mark} {how} — 답을 적으면 그대로 적용한다", rc == 0 and me.rm.issues[101].get("status") == "완료", said)
    with RA.ready() as me:
        put_plan(me, "adopted")
        body = me.rm.issues[101]["description"]
        me.rm.issues[101]["description"] = body.replace(PB.END_TAG, "")
        check("⑤ 깨진 플랜은 없는 것으로 치지 않는다", not me.show("main") and me.said[0] == 1 and "플랜" in me.said[1], me.said[1])


# ── ⑥ 노트와 알림 ───────────────────────────────────────────────────────

class Rounds(FT.TerminalTests):
    """끝난 라운드의 노트를 만든다."""

    def runTest(self):
        prof = {"kind": self.kind, "why": "", "hosts": [HOST], "value": ""}
        with patch.object(logic_cleanup, "_requester_profile", lambda *a: prof):
            self.tasks(1 + self.bad)
            self.finish(self.claim())
            if self.bad:
                self.fail(self.claim())
            self.work["tickets"] = self.tickets
            self.said = self.notify()[0]


def note(kind: str, bad: bool, tickets: bool = True) -> str:
    one = Rounds()
    one.kind, one.bad, one.tickets = kind, bad, tickets
    got = unittest.TestResult()
    one.run(got)
    if got.errors or got.failures:
        raise AssertionError((got.errors + got.failures)[0][1])
    return one.said


def test_notes():
    here = ".ax/lib/axmaster/clientside/ticket_close.py show"
    there = "python -m master.work.prefill_close show"
    old = ("골조", "advance_work", "지시 주석", "라운드 종결", "finalize_work", "improve_work")
    for kind, mine, other in (("workshop", here, there), ("master", there, here)):
        for bad in (False, True):
            said = note(kind, bad)
            check(f"⑥ {kind} · 실패 {bad} — 그 기계의 명령을 적는다", mine in said and other not in said, said)
            check(f"⑥ {kind} · 실패 {bad} — 골조 방식의 말이 없다", not [w for w in old if w in said], str([w for w in old if w in said]))
    said = note("workshop", False, tickets=False)
    check("⑥ 골조 작업의 노트는 그대로다", "라운드 종결" in said and "ax-advance" in said)
    check("⑥ 시작 알림도 고쳤다", "골조 push 가 트리거" not in text("master/client/workshop/hooks/pending_works.py"))


# ── ⑦ 안내 문서 ─────────────────────────────────────────────────────────

def test_guides():
    ask = text("master/client/skills/ax-request/reference/ticket-request.md")
    check("⑦ 없다던 기능이 있다고 적는다", "아직 없다" not in ask)
    check("② 원래 일감 번호를 늘 싣는다", re.search(r"parent_issue.{0,120}(늘|항상)", ask, re.S) is not None)
    for path in ("master/client/workshop/CLAUDE.md", "master/client/skills/ax-request/SKILL.md"):
        said = text(path)
        check(f"⑦ 기준은 클래스 둘 — {Path(path).name}", "둘 이상" in said and not re.search(r"(신규|새) 클래스 (3개|셋)", said))
    for path in ("machines/sim-desktop.md", "master/skills/distribute/SKILL.md"):
        said = text(path)
        check(f"⑦ 7단계가 티켓 방식이다 — {Path(path).name}", "하위 티켓" in said and "분산작업 브랜치" in said
              and "골조 파일 기준으로" not in said)


# ── ⑧ 티켓 상태 맞추기 ──────────────────────────────────────────────────

def test_sync():
    works = [{"work_id": "ax", "project": "AXCluster", "tickets": True, "merge_status": "in_progress"},
             {"work_id": "ns", "project": "NS", "tickets": True, "merge_status": "in_progress"},
             {"work_id": "old", "project": "Old", "merge_status": "in_progress"},
             {"work_id": "end", "project": "End", "tickets": True, "merge_status": "merged"}]
    sent, prepared = [], []

    def api(method, path, body=None, *a, **k):
        if method == "GET":
            want = path.partition("project=")[2]
            return [w for w in works if not want or w["project"] == want]
        sent.append((path, body["project"]))
        if body["project"] == "NS" and api.broken:
            raise RuntimeError("끊김")
        return {"ok": True, "wrote": {}, "failed": {}}
    for api.broken in (False, True):
        sent.clear()
        with tempfile.TemporaryDirectory() as d:
            got = followup.scan(REPO, project="AXCluster", api=api, state=d, once=lambda *a, **k: prepared.append(a) or {})
        check(f"⑧ 다른 프로젝트의 티켓도 맞춘다 · 끊김 {api.broken}", got["ok"] and sorted(p for _, p in sent) == ["AXCluster", "NS"], str(sent))
    check("⑧ 준비는 하던 프로젝트만 한다", got["works"] == 1 and not prepared, str(got))


if __name__ == "__main__":
    for fn in (test_count, test_propose, test_start, test_registered, test_issue_skill, test_after_merge, test_open_plan, test_notes, test_guides, test_sync):
        try:
            fn()
        except Exception as e:                      # noqa: BLE001 — 하나가 멈춰도 나머지를 본다
            check(f"{fn.__name__} 이 끝까지 돈다", False, f"{type(e).__name__}: {e}")
    print(f"{'OK' if not T.FAIL else 'FAIL'} test_ticket_flow: {T.PASS}/{T.PASS + T.FAIL} 통과")
    sys.exit(1 if T.FAIL else 0)
