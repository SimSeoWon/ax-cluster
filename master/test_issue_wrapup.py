"""일감 마감 뒤 단계 (`#921`) — 대역 주입으로 순서·멈춤·재기동 대상·배달을 검사한다.

    .venv/bin/python master/test_issue_wrapup.py

[중요] 실제 systemctl·sudo·배달·Redmine 을 부르지 않는다 — 전부 `Deps` 대역이다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import issue_wrapup as W                     # noqa: E402

PASS = FAIL = 0
END, HEAD = "e" * 40, "h" * 40


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def V(unit, *, stale=False, dep=False, why="", dep_why=""):
    return SimpleNamespace(unit=unit, stale=stale, dep_changed=dep, why=why, dep_why=dep_why)


class World:
    """대역 세계 — 호출을 기록한다."""

    def __init__(self, *, verdicts=None, after=None, handoff=True, dirty="", branch="main",
                 origin=HEAD, track=True, lock=None, busy=0, deliver_rc=0, deliver_err=None,
                 restart_err=None, active_err=None, fetch_rc=0, handoff_log_rc=0, note="ok", ml_rc=None, ml_err=None,
                 diff=(), diff_rc=0, e2e=None, e2e_why=""):
        self.calls: list = []
        self.e2e_v = e2e if e2e is not None else [{"id": "K1", "level": "E2E", "command": "c", "expect": "x",
                                                     "rc": 0, "ok": True, "tail": ["x"]}]
        self.e2e_why = e2e_why
        self.e2e_skipped = []
        self.verdicts = verdicts if verdicts is not None else [V("ax-projects"), V("ax-broker")]
        self.after = after
        self.handoff, self.dirty, self.branch, self.origin = handoff, dirty, branch, origin
        self.track_v = {"round": 1, "base": "b" * 40, "end": END} if track else None
        self.diff, self.diff_rc = list(diff), diff_rc
        self.lock_v, self.busy, self.deliver_rc = lock, busy, deliver_rc
        self.deliver_err, self.restart_err, self.active_err = deliver_err, restart_err, active_err
        self.fetch_rc, self.handoff_log_rc, self.note_v = fetch_rc, handoff_log_rc, note
        self.fresh_n = 0
        self.ml_rc, self.ml_err = dict(ml_rc or {}), ml_err

    def git(self, repo, *args):
        self.calls.append(("git",) + args)
        if args[:2] == ("fetch", "-q"):
            return self.fetch_rc, ("fatal: unable to access" if self.fetch_rc else "")
        if args[0] == "rev-parse" and args[1] == "--abbrev-ref":
            return 0, self.branch
        if args[0] == "status":
            return 0, self.dirty
        if args[:2] == ("rev-parse", "HEAD"):
            return 0, HEAD
        if args[:2] == ("rev-parse", "origin/main"):
            return 0, self.origin
        if args[0] == "merge-base":
            return 0, ""
        if args[:2] == ("diff", "--name-only"):
            return self.diff_rc, ("fatal: bad revision" if self.diff_rc else "\n".join(self.diff))
        if args[0] == "log":
            if self.handoff_log_rc:
                return self.handoff_log_rc, "fatal: bad revision"
            return 0, ("abc1234" if self.handoff else "")
        return 0, ""

    def deps(self):
        def track(n, p):
            self.calls.append(("track", n))
            return self.track_v

        def lock(p):
            return self.lock_v

        def freshness():
            self.fresh_n += 1
            self.calls.append(("fresh", self.fresh_n))
            return self.verdicts if self.fresh_n == 1 or self.after is None else self.after

        def restart(unit):
            self.calls.append(("restart", unit))
            if self.restart_err:
                raise RuntimeError(self.restart_err)
            return ({"ExecMainStartTimestamp": "old"},
                    {"ExecMainStartTimestamp": "new", "ActiveState": "active"})

        def active_state(unit):
            self.calls.append(("active", unit))
            if self.active_err:
                raise RuntimeError(self.active_err)
            if self.busy > 0 and unit == "ax-review-queue":
                self.busy -= 1
                return "activating"
            return "inactive"

        def deliver(repo):
            self.calls.append(("deliver",))
            if self.deliver_err:
                raise RuntimeError(self.deliver_err)
            return self.deliver_rc, "OK 192.168.0.43\n[완료] 배달·검사"

        def master_local(repo, mode):
            self.calls.append(("master_local", mode))
            if self.ml_err:
                raise RuntimeError(self.ml_err)
            rc = self.ml_rc.get(mode, 0)
            return rc, ("FAIL codex approvals" if rc else "[master-local] OK 15/15")

        def note(n, text):
            self.calls.append(("note", text))
            return self.note_v

        def e2e(n, repo):
            self.calls.append(("e2e", n))
            return self.e2e_v, self.e2e_why, self.e2e_skipped

        def post_e2e(n, failed, occupant):
            self.calls.append(("post_e2e", n, [f["id"] for f in failed], occupant))

        return W.Deps(git=self.git, track=track, lock=lock, freshness=freshness, restart=restart,
                      active_state=active_state, deliver=deliver, master_local=master_local, note=note,
                      sleep=lambda s: self.calls.append(("sleep", s)), e2e=e2e, post_e2e=post_e2e)

    def did(self, kind):
        return [c for c in self.calls if c[0] == kind]


def go(world, **kw):
    out = []
    r = W.run(921, repo=Path("/tmp/x"), deps=world.deps(), out=out.append, **kw)
    return r, "\n".join(out)


def test_clean_path() -> None:
    w = World()
    r, log = go(w)
    check("최신·인수인계 있음 → rc0", r.rc == W.RC_DONE, log)
    check("재기동 없음", not w.did("restart"), str(w.calls))
    check("배달 1회 · 노트 1회", len(w.did("deliver")) == 1 and len(w.did("note")) == 1, str(w.calls))
    check("단계마다 로그", all(f"#921 {s}:" in log for s in ("finish", "repo", "fresh", "restart",
                                                            "handoff", "deliver", "note")), log)


def test_restart_only_judged() -> None:
    w = World(verdicts=[V("ax-projects", dep=True), V("ax-broker"), V("ax-task-queue", stale=True)],
              after=[V("ax-projects"), V("ax-broker"), V("ax-task-queue")])
    r, log = go(w)
    got = [c[1] for c in w.did("restart")]
    check("🔴 판정된 서비스만 재기동", got == ["ax-projects", "ax-task-queue"], str(got))
    check("재기동 뒤 다시 판정", w.fresh_n == 2, str(w.fresh_n))
    check("rc0 · 기록에 재기동", r.rc == W.RC_DONE and "ax-projects new" in w.did("note")[0][1], log)
    order = [c[0] for c in w.calls if c[0] in ("restart", "deliver")]
    check("재기동이 배달보다 먼저", order.index("restart") < order.index("deliver"), str(order))


def test_oneshot_wait() -> None:
    w = World(verdicts=[V("ax-broker", dep=True)], after=[V("ax-broker")], busy=2)
    r, log = go(w)
    check("oneshot 이 끝날 때까지 기다린다", len(w.did("sleep")) == 2 and r.rc == W.RC_DONE, log)
    sleeps = [i for i, c in enumerate(w.calls) if c[0] == "sleep"]
    first_restart = next(i for i, c in enumerate(w.calls) if c[0] == "restart")
    check("대기가 재기동보다 먼저", max(sleeps) < first_restart, str(w.calls))
    w2 = World(verdicts=[V("ax-broker", dep=True)], busy=10 ** 6)
    old = W.WAIT_MAX
    W.WAIT_MAX = 30
    try:
        r2, log2 = go(w2)
    finally:
        W.WAIT_MAX = old
    check("대기 상한을 넘으면 재기동 없이 멈춘다", r2.rc == W.RC_FAIL and not w2.did("restart")
          and "oneshot" in log2, log2)


def test_wait_per_service_922() -> None:
    """`#922` — 재기동할 상주가 실행 중에 쓰이는 oneshot 만 기다린다."""
    w = World(verdicts=[V("ax-projects", dep=True)], after=[V("ax-projects")], busy=10 ** 6)
    r, log = go(w)
    check("🔴 ax-projects 만 재기동 → oneshot 대기 없음", r.rc == W.RC_DONE and not w.did("sleep")
          and not w.did("active") and [c[1] for c in w.did("restart")] == ["ax-projects"], log)
    w = World(verdicts=[V("ax-task-queue", stale=True)], after=[V("ax-task-queue")])
    go(w)
    check("ax-task-queue → 파견만 본다", [c[1] for c in w.did("active")] == ["ax-dispatch"], str(w.did("active")))
    w = World(verdicts=[V("ax-broker", dep=True)], after=[V("ax-broker")])
    go(w)
    check("ax-broker → 리뷰 큐·색인기", sorted(c[1] for c in w.did("active")) == ["ax-indexer", "ax-review-queue"],
          str(w.did("active")))
    check("모르는 상주는 전부 기다린다", W.WAIT_FOR.get("ax-new", W.ONESHOTS) == W.ONESHOTS)


def test_wait_independent_1059() -> None:
    """`#1059` — 대상이 여럿이면 상주마다 따로 기다린다. 끝난 상주부터 재기동하고 남은 상주만 rc 1."""
    three = [V("ax-projects", stale=True), V("ax-task-queue", stale=True), V("ax-broker", dep=True)]
    w = World(verdicts=three, after=[V("ax-projects"), V("ax-task-queue"), V("ax-broker", dep=True)], busy=10 ** 6)
    old = W.WAIT_MAX
    W.WAIT_MAX = 30
    try:
        r, log = go(w)
    finally:
        W.WAIT_MAX = old
    restarted = [c[1] for c in w.did("restart")]
    check("🔴 #1059 리뷰 큐가 계속 돌아도 projects·task-queue 는 재기동된다",
          restarted == ["ax-projects", "ax-task-queue"], str(restarted))
    check("🔴 #1059 broker 만 남아 rc 1 · 이유에 broker 와 막은 oneshot",
          r.rc == W.RC_FAIL and "재기동하지 않았다 ['ax-broker']" in log and "ax-review-queue" in log
          and not w.did("deliver"), log)
    first_restart = next(i for i, c in enumerate(w.calls) if c[0] == "restart")
    sleeps = [i for i, c in enumerate(w.calls) if c[0] == "sleep"]
    check("#1059 기다릴 것 없는 상주는 첫 대기 전에 재기동", sleeps and first_restart < min(sleeps), str(w.calls))
    check("#1059 재기동한 상주는 멈추기 전에 다시 판정한다",
          "재기동함 ['ax-projects', 'ax-task-queue']" in log and len(w.did("fresh")) == 2, log)
    check("#1059 다시 부르면 남은 상주만 재기동한다고 찍는다", "남은 상주만 재기동" in log, log)

    w2 = World(verdicts=[V("ax-projects"), V("ax-task-queue"), V("ax-broker", dep=True)],
               after=[V("ax-projects"), V("ax-task-queue"), V("ax-broker")])
    r2, log2 = go(w2)
    check("🔴 #1059 재실행: oneshot 이 끝났으면 broker 만 재기동하고 끝까지 간다",
          [c[1] for c in w2.did("restart")] == ["ax-broker"] and r2.rc == W.RC_DONE, log2)

    w3 = World(verdicts=three, after=[V("ax-projects"), V("ax-task-queue"), V("ax-broker")], busy=2)
    r3, log3 = go(w3)
    check("#1059 리뷰 큐가 끝나면 같은 회차에서 broker 도 재기동", r3.rc == W.RC_DONE
          and [c[1] for c in w3.did("restart")] == ["ax-projects", "ax-task-queue", "ax-broker"], log3)


def test_handoff_gate() -> None:
    w = World(verdicts=[V("ax-broker", dep=True)], after=[V("ax-broker")], handoff=False)
    r, log = go(w)
    check("🔴 인수인계 없음 → rc2 · 배달 안 함", r.rc == W.RC_HANDOFF and not w.did("deliver"), log)
    notes = w.did("note")
    check("#922 rc2 에서도 노트 1회 — 재기동·인수인계 대기", len(notes) == 1 and "ax-broker new" in notes[0][1]
          and "rc 2" in notes[0][1], str(notes))
    check("재기동은 이미 했다(배달 전 단계)", [c[1] for c in w.did("restart")] == ["ax-broker"], str(w.calls))
    check("다시 부르라는 사실을 찍는다", "다시 실행" in log and "#916" in log, log)
    check("#1203 대기 안내가 갱신 여부를 묻고 두 갈래를 말한다", "묻는다" in log and "--no-handoff" in log
          and "허락" in log and "거절" in log, log)
    logs = [c for c in w.calls if c[0] == "git" and c[1] == "log"]
    check("끝 커밋 뒤 인수인계서만 본다", logs and logs[0][3] == f"{END}..HEAD"
          and logs[0][-1] == W.HANDOFF, str(logs))
    # 재실행 — 이제 최신이고 인수인계 있음 → 재기동 없이 배달
    w2 = World(handoff=True)
    r2, _ = go(w2)
    check("재실행은 재기동 없이 배달부터", r2.rc == W.RC_DONE and not w2.did("restart")
          and w2.did("deliver"), str(w2.calls))


def test_stops() -> None:
    cases = [
        ("마감 기록 없음", World(track=False), "issue_finish"),
        ("잠금 활성", World(lock={"issue_id": 921}), "잠금"),
        ("main 아님", World(branch="issue/921"), "main 이 아니다"),
        ("더러운 트리", World(dirty=" M x.py"), "깨끗하지 않다"),
        ("origin 불일치", World(origin="o" * 40), "origin/main"),
        ("신선도 판정 불가", World(verdicts=[V("ax-projects", why="journal 없음")]), "판정 불가"),
        ("재기동 실패", World(verdicts=[V("ax-broker", stale=True)], restart_err="helper rc=1"), "재기동 실패"),
        ("재기동 뒤에도 남음", World(verdicts=[V("ax-broker", stale=True)],
                               after=[V("ax-broker", stale=True)]), "판정이 남았다"),
        ("배달 실패", World(deliver_rc=1), "update rc=1"),
        ("노트 실패", World(note="[주의] Redmine 401"), "노트 실패"),
        ("#1061 master-local --apply 실패", World(ml_rc={"--apply": 1}), "master-local --apply rc=1"),
        ("#1061 master-local --check 실패", World(ml_rc={"--check": 1}), "master-local --check rc=1"),
        ("#1061 master-local 예외", World(ml_err="timeout"), "master-local --apply 예외"),
    ]
    for name, w, key in cases:
        r, log = go(w)
        check(f"멈춤 — {name} → rc1", r.rc == W.RC_FAIL and key in log and "[중요] 멈춘다" in log, log)
    w = World(lock={"issue_id": 999})
    r, _ = go(w)
    check("다른 일감의 잠금은 막지 않는다", r.rc == W.RC_DONE)
    w = World(verdicts=[V("ax-projects", dep_why="기동 기록에 의존 목록이 없다")])
    r, log = go(w)
    check("의존 판정 불가는 재기동 대상이 아니다(표시만)", r.rc == W.RC_DONE and not w.did("restart")
          and "의존 판정 불가" in log, log)


def test_dry_run() -> None:
    w = World(verdicts=[V("ax-broker", stale=True)])
    r, log = go(w, dry_run=True)
    check("dry-run 은 재기동·배달·노트 없음", r.rc == W.RC_DONE and not w.did("restart")
          and not w.did("deliver") and not w.did("note") and "(dry-run)" in log, log)


def test_r298_regressions() -> None:
    # R298-1: deliver 예외 발생 시 fail("deliver", ...) -> RC_FAIL
    w = World(deliver_err="TimeoutExpired: 1800s")
    r, log = go(w)
    check("R298-1 deliver 예외 → rc1", r.rc == W.RC_FAIL and "update 예외" in log and "[중요] 멈춘다" in log, log)

    # R298-2: origin fetch 실패 시 fail("repo", ...) -> RC_FAIL
    w = World(fetch_rc=1)
    r, log = go(w)
    check("R298-2 fetch 실패 → rc1", r.rc == W.RC_FAIL and "origin fetch 실패" in log and "[중요] 멈춘다" in log, log)

    # R298-3: oneshot active_state 조회 실패 시 fail("restart", ...) -> RC_FAIL (재기동 안 함)
    w = World(verdicts=[V("ax-broker", dep=True)], after=[V("ax-broker")], active_err="systemctl timeout")
    r, log = go(w)
    check("R298-3 active_state 예외 → rc1", r.rc == W.RC_FAIL and "oneshot 상태 조회 실패" in log and not w.did("restart"), log)

    # R298-4: lock의 issue_id가 None일 때 TypeError 없이 정상 통과
    w = World(lock={"issue_id": None})
    r, log = go(w)
    check("R298-4 lock issue_id=None 안전 비교 → rc0", r.rc == W.RC_DONE, log)

    # R298-5: 인수인계서 git log 실패(rc!=0) 시 rc2(대기)가 아닌 rc1(실패)
    w = World(handoff_log_rc=1)
    r, log = go(w)
    check("R298-5 handoff git log 실패 → rc1 (rc2 아님)", r.rc == W.RC_FAIL and "인수인계서 커밋 조회 실패" in log, log)


def test_master_local_align_1061() -> None:
    """`#1061` — 배달 뒤 master-local --apply → --check 를 돌리고, 실패면 rc 1 · 노트 없음."""
    w = World()
    r, log = go(w)
    kinds = [c[0] for c in w.calls if c[0] in ("deliver", "master_local", "note")]
    check("#1061 순서 — 배달 → apply → check → 노트",
          kinds == ["deliver", "master_local", "master_local", "note"]
          and [c[1] for c in w.did("master_local")] == ["--apply", "--check"], str(w.calls))
    check("#1061 정상 → rc 0 · 노트에 정렬 결과", r.rc == W.RC_DONE
          and "master-local" in w.did("note")[0][1], log)
    w = World(ml_rc={"--apply": 1})
    r, log = go(w)
    check("#1061 apply 실패 → check·노트 안 함", r.rc == W.RC_FAIL
          and [c[1] for c in w.did("master_local")] == ["--apply"] and not w.did("note"), log)
    w = World(ml_rc={"--check": 2})
    r, log = go(w)
    check("#1061 check 실패 → rc 1 · 노트 안 함", r.rc == W.RC_FAIL and not w.did("note")
          and "배달은 끝났다" in log, log)
    w = World()
    r, log = go(w, dry_run=True)
    check("#1061 dry-run 은 정렬 생략", not w.did("master_local"), log)
    w = World(handoff=False)
    r, log = go(w)
    check("#1061 인수인계 대기(rc 2)면 정렬 안 함", r.rc == 2 and not w.did("master_local"), log)


def test_no_handoff_1203() -> None:
    w = World(verdicts=[V("ax-broker", dep=True)], after=[V("ax-broker")], handoff=False)
    r, log = go(w, no_handoff=True)
    check("#1203 거절(--no-handoff) → 인계 커밋 없이 배달·정렬까지 rc0", r.rc == W.RC_DONE and w.did("deliver")
          and w.did("master_local"), log)
    logs = [c for c in w.calls if c[0] == "git" and c[1] == "log" and c[-1] == W.HANDOFF]
    check("#1203 거절이면 인계서 커밋을 조회하지 않는다", not logs, str(w.calls))
    notes = w.did("note")
    check("#1203 노트에 「인계 생략 — 사용자 거절」", len(notes) == 1 and "인계 생략 — 사용자 거절" in notes[0][1],
          str(notes))
    check("#1203 거절 로그 한 줄", "인수인계서 갱신 생략" in log, log)
    w2 = World(handoff=False)
    r2, _ = go(w2)
    check("#1203 플래그 없으면 기존대로 rc2 · 배달 안 함", r2.rc == W.RC_HANDOFF and not w2.did("deliver"),
          str(w2.calls))
    w3 = World(handoff=True)
    r3, log3 = go(w3)
    check("#1203 허락 경로(인계 커밋 있음)는 노트에 생략 문구 없음", r3.rc == W.RC_DONE
          and "인계 생략" not in w3.did("note")[0][1], log3)


def test_session_mcp_notice_1275() -> None:
    """`#1275` — 범위에 세션 MCP 소스가 바뀌었으면 재연결 안내 한 줄(출력·노트), 아니면 없음."""
    w = World(diff=["client/runtime/client_mcp.py", "master/foo.py"])
    r, log = go(w)
    line = "세션 MCP 재연결 필요 — ax-client (client/runtime/client_mcp.py)"
    check("#1275 ax-client 소스 변경 → 안내 줄 · rc0", r.rc == W.RC_DONE and line in log, log)
    check("#1275 노트에도 같은 줄", line in w.did("note")[0][1], str(w.did("note")))
    diffs = [i for i, c in enumerate(w.calls) if c[:3] == ("git", "diff", "--name-only")]
    ml = max(i for i, c in enumerate(w.calls) if c[0] == "master_local")
    note_i = min(i for i, c in enumerate(w.calls) if c[0] == "note")
    # #1308 R930-1 — 판정(git diff)이 노트보다 앞인지 인덱스로 본다(종전 단언은 note 위치를 보지 않았다)
    check("#1275 순서: master-local 뒤·노트 앞에 판정", bool(diffs) and ml < diffs[0] < note_i,
          str(w.calls))
    check("#1275 범위는 마감 추적 base..end", diffs and w.calls[diffs[0]][3] == f"{'b' * 40}..{END}", str(w.calls))
    w2 = World(diff=["master/projects/mcp_server.py", "client/runtime/ontology_cache.py"])
    r2, log2 = go(w2)
    check("#1275 두 서버 모두 알린다", "ax-client (client/runtime/ontology_cache.py)" in log2
          and "ax-projects (master/projects/mcp_server.py)" in log2, log2)
    w3 = World(diff=["master/issue_wrapup.py", "master/skills/ax-plan/SKILL.md"])
    r3, log3 = go(w3)
    check("#1275 무관 범위 → 안내 없음(출력·노트)", r3.rc == W.RC_DONE and "세션 MCP" not in log3
          and "세션 MCP" not in w3.did("note")[0][1], log3)
    w4 = World(diff_rc=128)
    r4, log4 = go(w4)
    check("#1275 git 실패 → 「판정 못 함」 · rc 그대로", r4.rc == W.RC_DONE and "세션 MCP 재연결 판정 못 함" in log4, log4)
    w5 = World(diff=["client/runtime/client_mcp.py"])
    r5, log5 = go(w5, dry_run=True)
    check("#1275 dry-run 은 배달 앞에서 끝나 판정하지 않는다",
          not [c for c in w5.calls if c[:3] == ("git", "diff", "--name-only")], str(w5.calls))


def test_post_e2e_1333() -> None:
    w = World(verdicts=[V("ax-projects", stale=True)], after=[V("ax-projects")])
    r, log = go(w)
    order = [c[0] for c in w.calls if c[0] in ("restart", "e2e", "deliver")]
    check("[중요] #1333 재기동 → E2E → 배달 순서", order == ["restart", "e2e", "deliver"], str(order))
    check("#1333 통과 로그", "e2e: 재기동 뒤 E2E 1/1 통과" in log, log)
    w7 = World(e2e=[])
    w7.e2e_skipped = ["K1", "K3"]
    r7, log7 = go(w7)
    check("[중요] #1466 다시 돌릴 것이 없으면 생략한 이름을 남기고 배달로 간다", r7.rc == W.RC_DONE and w7.did("deliver")
          and "재기동 뒤 다시 돌릴 케이스 없음 · 마감 때 통과해 생략 K1, K3" in log7, log7)
    bad = [{"id": "K2", "level": "E2E", "command": "curl", "expect": "카드", "rc": 7, "ok": False,
            "tail": ["connection refused"]}]
    w2 = World(e2e=bad, lock={"issue_id": 1400})
    r2, log2 = go(w2)
    check("[중요] #1333 E2E 실패 → rc1 · 배달·노트 없음", r2.rc == W.RC_FAIL and not w2.did("deliver")
          and not w2.did("note") and "K2 rc=7" in log2, log2)
    w8 = World(e2e=bad)
    w8.e2e_skipped = ["K1", "K3"]
    r8, log8 = go(w8)
    check("[중요] #1511 실패해도 생략한 이름을 남긴다", r8.rc == W.RC_FAIL and "생략 K1, K3" in log8, log8)
    check("[중요] #1333 실패 기록 — 점유 일감과 함께 · 잠금은 안 건드림", w2.did("post_e2e") == [("post_e2e", 921, ["K2"], 1400)],
          str(w2.calls))
    w3 = World(e2e=[], e2e_why="스펙 영역이 없다")
    r3, log3 = go(w3)
    check("#1333 E2E 를 못 돌리면 멈춘다", r3.rc == W.RC_FAIL and not w3.did("deliver") and "스펙 영역" in log3, log3)
    check("#1337 못 돌린 E2E 도 실패 기록(Stop · Y/N)", w3.did("post_e2e") == [("post_e2e", 921, ["E2E"], None)]
          and "기록을 남겼다" in log3, str(w3.calls))

    class Boom(World):
        def deps(self):
            d = super().deps()
            d.e2e = lambda n, repo: (_ for _ in ()).throw(RuntimeError("스펙 조회 실패"))
            return d
    w6 = Boom(lock={"issue_id": 1400})
    r6, log6 = go(w6)
    check("#1337 E2E 실행 예외도 실패 기록 · rc1", r6.rc == W.RC_FAIL and w6.did("post_e2e") == [("post_e2e", 921, ["E2E"], 1400)]
          and "RuntimeError" in log6, log6)


def test_e2e_targets_ops_1337() -> None:
    """#1337 — 재기동 뒤 E2E 의 케이스 명령은 AX_MCP_CALL_TARGET=ops 를 받는다(운영 8103 호출)."""
    from master import case_run as CR
    from master import issue_infra as INF
    real_get, real_run = INF.default_getter, CR.run
    seen = {}
    body = ("<!-- ax:spec:begin v=1 -->\n## 완료 조건\n\n- K1 [E2E] 화면 · 경로: master/mcp_call.py · 입력: - · "
            "기대: ops · 명령: python -m master.mcp_call x --args-file a.json\n"
            "- K2 [E2E] 긴 시험 · 경로: tests/e2e/a.py · 입력: - · 기대: ok · 명령: python tests/e2e/a.py\n"
            "- K3 [통합] 표시 · 기대: ok · 명령: python b.py · 재기동 뒤: 다시\n"
            "- K4 [통합] 전체 · 기대: ok · 명령: python -m master.sweep\n<!-- ax:spec:end -->")
    INF.default_getter = lambda n: {"description": body}

    def run(cases, cwd=None, levels=(), runner=None):
        seen["env"] = runner("echo $AX_MCP_CALL_TARGET", cwd)
        seen["ids"] = [c.id for c in cases]
        return []
    CR.run = run
    try:
        got = W._e2e(1337, Path("/tmp"))
    finally:
        INF.default_getter, CR.run = real_get, real_run
    check("#1337 재기동 뒤 E2E 는 운영 대상으로", seen.get("env", (None, ""))[1].strip() == "ops", str(seen))
    check("[중요] #1466 운영 서비스를 부르는 E2E 와 표시한 케이스만 다시 · 나머지는 이름을 돌려준다",
          seen.get("ids") == ["K1", "K3"] and got == ([], "", ["K2", "K4"]), str((seen, got)))


def test_cap_keeps_open_1337() -> None:
    import tempfile
    from master import interview_ledger as L
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        real = L.CAP
        L.CAP = 3
        try:
            L.record_post_e2e(root, 1, [])
            for n in range(2, 7):
                L.record_post_e2e(root, n, [])
                if n in (3, 4):
                    L.close_post_e2e(root, n, "no")
        finally:
            L.CAP = real
        rows = L._load(root)["post_e2e"]
        check("#1337 상한은 닫힌 기록만 지운다 — 열린 기록은 전부 남는다",
              sorted(r["issue_id"] for r in rows if r["status"] == "open") == [1, 2, 5, 6], str(rows))
    w4 = World()
    go(w4, dry_run=True)
    check("#1333 dry-run 은 E2E 를 안 돌린다", not w4.did("e2e"), str(w4.calls))


def main() -> int:
    for fn in (test_clean_path, test_restart_only_judged, test_oneshot_wait, test_wait_per_service_922, test_wait_independent_1059, test_master_local_align_1061,
               test_handoff_gate, test_no_handoff_1203,
               test_stops, test_dry_run, test_r298_regressions, test_session_mcp_notice_1275,
               test_post_e2e_1333, test_e2e_targets_ops_1337, test_cap_keeps_open_1337):
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_issue_wrapup: {PASS}/{PASS + FAIL} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
