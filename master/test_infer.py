"""태스크 파견 — 워커에 나누기, 결과를 큐에 적기, 실패의 처분.

    ① 티켓이 없는 태스크는 워커에 보내지 않고 이유를 남긴다 (`#1519`)
    ② 커밋이 생기면 제출하고 완료로 닫는다
    ③ 실패한 선행의 후속은 보내지 않는다 — 큐는 `failed` 를 의존 해소로 센다(실측)

티켓을 읽고 커밋하기까지는 `test_work_ticket_run.py` 가 실제 git 으로 본다.

`.venv/bin/python master/test_infer.py`
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.work import infer as I      # noqa: E402
from master.work import runner as R     # noqa: E402
from master.work import worker_reservation as WR  # noqa: E402

_LEDGER = tempfile.TemporaryDirectory(prefix="ax-test-ledger-")      # `#1372` — 운영 예약 장부를 쓰지 않는다
WR.default_root = lambda: Path(_LEDGER.name)

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


WANT = ["Source/A/Foo.h", "Source/A/Foo.cpp"]
def _t(task_id, **kw):
    """가짜 claim 레코드. 대상 파일과 하위 티켓 번호가 레코드에 있다."""
    d = {"task_id": task_id, "target_file": "Source/A/Foo.cpp",
         "header_file": "Source/A/Foo.h", "ticket_id": 7}
    d.update(kw)
    return d


@dataclass
class FakeFacts:
    """`HostFacts` 대역 — 파견 판정이 보는 것만."""
    host: str = "w1"
    user: str = "u"
    path: str = "/checkout"
    driven: str = "ssh"
    role: str = "worker"
    os: str = "linux"
    claude: str = "/usr/bin/claude"
    checkout_ok: bool = True
    capabilities: list = field(default_factory=list)
    # [주의] `#321` — 파견 판정이 보는 축이 하나 늘었다 (`role` = 자격, `dispatch` = 가용성).
    dispatch: str = ""

    @property
    def dispatchable(self) -> bool:
        if self.role != "worker":
            return False
        return True if not self.dispatch else (self.dispatch == "always")

    @property
    def windows(self) -> bool:
        return self.os == "windows"


class Clean:
    ok = True
    reason = ""


def tmp_paths():
    """`ProjectPaths` 대역 — 스풀과 (⑷ 용) `repo` 만 쓴다."""
    root = Path(tempfile.mkdtemp(prefix="axinfer"))

    class P:
        name = "T"
        repo = root / "repo"

        @property
        def responses(self):
            return root / "responses"

        @property
        def usage_log(self):
            return root / "usage_log.jsonl"
    return P(), root


# ── 정본 ⑸ 주입 대역 ─────────────────────────────────────────────────────────
# [중요] **실물 증명은 `test_wcommit.py`(실 git)가 한다.** 여기서 잴 것은 큐 오케스트레이션 —
#    누구를 몇 건 집나 · 순서 · 재사용 · 실패 후속 차단 · **커밋이 생기면 제출하나**.

SUB_TIP = "1" * 40          # 서브 브랜치가 선 커밋 (= 골조 커밋)
WORKER_HEAD = "2" * 40      # 워커가 만든 커밋


def _fake_subbranch(monkey=True):
    """⑷ 를 주입으로 세운다 — 실 git 없이 「브랜치가 있다」를 만든다."""
    from master.work import subbranch as SB

    def create(paths, work_id, task_id, *, base_commit, remote="", logf=None, round_no=0):
        # [중요] 이름에 라운드가 들어간다 (`task/<work>/r<N>/<task>`) — 대역도 실물과 같은
        #    규약을 써야 「어느 라운드 브랜치에 커밋했나」를 테스트가 잴 수 있다.
        return SB.Created(task_id=task_id,
                          branch=SB.branch_names.durable_branch(work_id, task_id, round_no),
                          tip=base_commit, created=True)
    orig = SB.create
    SB.create = create
    return SB, orig


def _fake_shell(bodies):
    """checkout·commit 명령을 흉내낸다. `bodies` 가 비면 커밋이 안 생긴 것으로 본다."""
    def ssh(facts, cmd, timeout):
        if "rev-parse --abbrev-ref HEAD" in cmd:      # #871 복귀 명령(-B main origin/main)은 조각 체크아웃이 아니다
            return 0, "main"
        if "checkout -q -B" in cmd:
            return 0, SUB_TIP
        if "git commit" in cmd:
            return (0, WORKER_HEAD) if bodies else (1, "nothing to commit")
        return 0, ""
    return ssh


# ── 스풀 — 돈을 낸 출력이다 ──────────────────────────────────────────────────

def test_spool() -> None:
    """성공도 실패도 스풀에 남는다 — 무엇을 시도했는지가 사라지면 사유를 줄 근거가 없다."""
    paths, root = tmp_paths()
    try:
        done = I.Response(task_id="t1", worker="w1", status=R.DONE, base_commit="abc1234",
                          files=dict.fromkeys(WANT, ""), want=WANT)
        saved = Path(I.spool(paths, done, work_id="W1", order=3))
        got = json.loads(saved.read_text(encoding="utf-8"))
        check("스풀에 결과가 남는다", saved == I.spool_path(paths, "t1", "W1") and got["order"] == 3
              and got["status"] == R.DONE and got["base_commit"] == "abc1234", str(got))
        failed = I.Response(task_id="t2", reason="계약 모순", want=WANT)
        got = json.loads(Path(I.spool(paths, failed, work_id="W1")).read_text(encoding="utf-8"))
        check("실패도 사유와 함께 남는다", got["status"] == R.BLOCKED and got["reason"] == "계약 모순", str(got))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_no_ticket_is_not_dispatched() -> None:
    """`#1519` — 티켓이 없는 태스크는 워커를 부르지 않고 큐에 이유를 남기며 끝낸다."""
    paths, root = tmp_paths()
    try:
        q, called = FakeQueue([_t("t1", epoch=1, ticket_id=0)]), []
        hand = _run(paths, q, runner_calls=called)
        check("워커를 부르지 않는다", not called and not q.submitted, str(called))
        check("집은 채로 두지 않고 반납한다", [t for t, _why in q.failed] == ["t1"], str(q.failed))
        check("이유가 남는다", "하위 티켓이 없는 태스크" in hand.items[0][1].reason, hand.summary())
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ── 다건 파견 + ④ 선행 실패 차단 ───────────────────────────────────────────────

class FakeQueue:
    """큐 대역. `tasks` 를 순서대로 내주고 submit-fail 을 기록한다."""

    def __init__(self, tasks: list):
        self.tasks = list(tasks)
        self.failed: list = []
        self.submitted: list = []      # 🔴 정본 ⑸ — 커밋이 생기면 여기 쌓인다
        self.verified: list = []       # 🔴 정본 ⑹ — 판정이 나야 `.33` 공지가 나간다
        self.cancelled: list = []      # 🔴 「할 일 없음」 종결 (claim 앞에서 걷어낸 것)
        self.claims = 0                # claim 호출 횟수
        self.claim_payloads: list = []
        self.handed: list = []
        self.beats = 0

    def __call__(self, method, path, payload=None, *, timeout=20):
        if method == "GET" and "/works/" in path:
            return {"work": {"work_id": path.rsplit("/", 1)[-1]},
                    "tasks": [{**t, "status": "pending"} for t in self.tasks]}
        if path.endswith("/cancel"):
            tid = path.split("/")[-2]
            self.cancelled.append((tid, dict(payload or {})))
            self.tasks = [t for t in self.tasks if t.get("task_id") != tid]
            return {"ok": True}
        if path.endswith("/claim"):
            self.claims += 1
            self.claim_payloads.append(dict(payload or {}))
            if not self.tasks:
                return None
            t = self.tasks.pop(0)
            self.handed.append(t.get("task_id"))
            return t
        if path.endswith("/heartbeat"):
            self.beats += 1
            return {"ok": True}
        if path.endswith("/submit-fail"):
            self.failed.append((path.split("/")[-2], (payload or {}).get("reason", "")))
            return {"ok": True}
        if path.endswith("/submit"):
            self.submitted.append(dict(payload or {}))
            return {"ok": True}
        if path.endswith("/ticket"):
            return {"ok": True}
        if path.endswith("/verify"):
            self.verified.append((path.split("/")[-2], dict(payload or {})))
            return {"ok": True}
        raise AssertionError(f"예상 밖 호출: {method} {path}")


def _counting_runner(stdout, calls):
    """워커 호출을 센다 — [중요] **ⓐ 는 「부르지 않았다」를 재는 것**이라 세지 않으면 못 잰다."""
    def call(f, t, to):
        if calls is not None:
            calls.append((getattr(f, "host", "?"), t))
        return (0, stdout)
    return call


def _run(paths, q, *, body="void X::Go() { Do(); }\n", workers=1,
         limit=4, parallel=True, stdout="RESULT: DONE", runner_calls=None):
    """정본 ⑸ 로 한 바퀴 — 워커가 본문을 쓰고 마스터가 커밋한다.

    `body` 가 비면 **본문이 안 채워진 것**이라 커밋이 생기지 않는다(fail-closed).
    """
    facts = [FakeFacts(host=f"w{i+1}") for i in range(workers)]
    SB, orig = _fake_subbranch()
    import master.work.twin_base as TB
    saved_tb = TB.resolve

    class _Base:
        commit = SUB_TIP

    TB.resolve = lambda p, w: _Base()          # 작업 브랜치 tip (골조 커밋)
    try:
        return I.run_many(paths, limit=limit, facts=facts, api=q, clean=lambda f: Clean(),
                          parallel=parallel, work_id="W1",
                          runner_=_counting_runner(stdout, runner_calls),
                          ssh=_fake_shell(body),
                          reader=lambda f, p: body)
    finally:
        SB.create = orig
        TB.resolve = saved_tb


def test_run_many_takes_several_and_orders_them() -> None:
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("t1", epoch=1), _t("t2", epoch=1)])
        hand = _run(paths, q)
        check("두 건을 파견했다", len(hand.items) == 2, str(hand.items))
        check("둘 다 통과", len(hand.ordered()) == 2, hand.summary())
        ids = [r.task_id for r in hand.ordered()]
        check("적용 순서는 파견 순서", ids == ["t1", "t2"], str(ids))
        check("큐가 비면 멈춘다", not q.tasks)
        check("모든 claim 은 파견 work 로 제한한다",
              bool(q.claim_payloads) and all(p.get("work_id") == "W1" for p in q.claim_payloads))
        # 🔴 정본 ⑸ — **커밋이 생긴 시점이 태스크가 끝난 시점**이므로 여기서 제출한다
        #    (원전 `... commit·push → submit_result → 다시 claim`). 종전에는 통합자에 뒀고,
        #    그래서 리스가 붙잡힌 채 만료돼 **같은 추론을 다시 사는** 자리가 됐다.
        check("[중요] **커밋이 생기면 제출한다**", len(q.submitted) == 2, str(q.submitted))
        check("  브랜치와 커밋을 실어 보낸다",
              all(p.get("branch", "").startswith("task/W1/") and p.get("head_commit")
                  for p in q.submitted), str(q.submitted))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_committed_piece_is_verified_so_the_requester_gets_told() -> None:
    """🔴 정본 ⑹ — **조각이 다 끝나면 `.33` 에 완료를 공지한다.** 그 공지의 방아쇠가 여기다.

    큐는 `terminal = verified + failed + cancelled` 가 `total` 에 닿을 때만 work 을
    `ready_for_review` 로 뒤집고, 그 flip 에 Redmine [리뷰 요청] 이슈 생성이 달려 있다
    (`task_queue/logic_cleanup.py`). 즉 **submit 만 하면 공지는 영원히 안 나간다.**

    [중요] 실측 2026-09-03 22:30 — 조각 4/4 가 커밋에 성공했는데 전부 `submitted` 로 남아
    terminal 0/4, `[work-ready]` 0건, Redmine 0건, `.33` 은 끝난 줄 몰랐다. 당시 판정은
    「통합자」 안에 있었고 통합은 사람 승인 대기였으므로 **승인하라는 공지가 통합 뒤에 나오는
    교착**이었다. 통합자는 지웠다(통합은 `.33` 의 자리다) — 조각의 끝은 워커 커밋이다.
    """
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("t1", epoch=1), _t("t2", epoch=1)])
        _run(paths, q)
        check("[중요] **커밋한 조각마다 판정이 나간다**", len(q.verified) == 2, str(q.verified))
        check("  제출한 것과 같은 태스크다",
              sorted(t for t, _ in q.verified) == sorted(
                  ["t1", "t2"]), str(q.verified))
        check("  pass 로 확정한다",
              all(p.get("result") == "pass" and p.get("passed") is True
                  for _, p in q.verified), str(q.verified))
        check("  판정 근거를 싣는다", all(p.get("feedback") for _, p in q.verified),
              str(q.verified))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_dependents_of_a_failure_are_not_dispatched() -> None:
    """[중요] 큐는 `failed` 를 의존 해소로 센다(*영원 block 방지*) — 마스터가 막는다."""
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("X.d1", epoch=1),
                       _t("X.d2", epoch=1, depends_on=["X.d1"])])
        # 응답을 비워 첫 건을 실패시킨다
        hand = _run(paths, q, body="")
        check("첫 건 실패", hand.items and not hand.items[0][1].ok, hand.summary())
        check("후속은 파견하지 않았다", len(hand.skipped) == 1, str(hand.skipped))
        check("사유가 선행 실패를 말한다",
              hand.skipped and "X.d1" in hand.skipped[0][1], str(hand.skipped))
        check("후속을 큐에 반납했다", ("X.d2", "선행 실패") in q.failed, str(q.failed))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_no_worker_means_no_claim() -> None:
    """[중요] 집어놓고 못 돌리는 것이 가장 나쁘다 — claim 조차 하지 않는다."""
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("t1")])
        facts = [FakeFacts(host="r1", role="requester")]
        hand = I.run_many(paths, facts=facts, api=q, clean=lambda f: Clean(),
                          work_id="W1", runner_=lambda *a: (0, "RESULT: DONE"), reader=lambda *a: "")
        check("파견 0건", not hand.items, str(hand.items))
        check("태스크가 큐에 남아 있다", len(q.tasks) == 1, str(q.tasks))
        check("왜 못 했는지 말한다", "워커가 없어" in hand.note, hand.note)
        check("요청자를 제외한 사유를 적는다", "requester" in hand.note, hand.note)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_parallel_is_the_default() -> None:
    """🔴 [중요] **병렬이 기본값이다** (사용자 확정 2026-09-03).

    정본 ⑸: *"워커들은 각각 지정된 서브 브랜치에 커밋하고 작업을 마치고 다음 작업을 요청"* —
    **클래스 단위로 쪼개는 목적이 병렬**이다(`#343`). 종전 기본값은 `False` 였고 근거가
    *"2대는 12% 빠르고 90% 비쌌다"* 였는데, **그 비용을 감수할지는 사용자가 정한다.**
    """
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("t1"), _t("t2")])
        hand = _run(paths, q, workers=2)          # parallel 을 주지 않는다 = 기본값
        check("[중요] **기본값이 병렬이라 직렬 문구가 없다**", "직렬" not in hand.note, hand.note)
        check("  두 건 다 돌았다", len(hand.items) == 2, str(hand.items))
        # [중요] 워커가 1대면 「병렬로 켰다」와 「병렬로 돌았다」가 다르다 — 그것을 말해야 한다
        q1 = FakeQueue([_t("s1")])
        h1 = _run(paths, q1, workers=1)
        check("[중요] **워커 1대면 실제로는 직렬임을 말한다**",
              "1대" in h1.note and "직렬" in h1.note, h1.note)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_serial_only_when_asked() -> None:
    """[주의] 끄는 것은 **호출자의 명시**다 — 기본값으로 조용히 직렬이 되지 않는다."""
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("t1"), _t("t2")])
        hand = _run(paths, q, workers=2, parallel=False)
        check("직렬임을 말한다", "직렬" in hand.note, hand.note)
        check("  누가 껐는지 말한다", "명시" in hand.note, hand.note)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_parallel_uses_both_workers() -> None:
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("t1"), _t("t2")])
        hand = _run(paths, q, workers=2, parallel=True)
        used = {r.worker for _, r in hand.items}
        check("두 워커가 다 일했다", used == {"w1", "w2"}, str(used))
        check("둘 다 통과", len(hand.ordered()) == 2, hand.summary())
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_limit_is_respected() -> None:
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t(f"t{i}") for i in range(5)])
        hand = _run(paths, q, limit=2)
        check("상한을 지킨다", len(hand.items) == 2, str(len(hand.items)))
        check("나머지는 큐에 남는다", len(q.tasks) == 3, str(len(q.tasks)))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_task_targets_reads_the_whole_list() -> None:
    """[DOC] `#719` — `infer.task_targets` 가 레코드의 `target_files` 전부를 내고, 옛 레코드는 종전과 같다."""
    got = I.task_targets({"target_files": ["a.py", "b.py", "c.py"], "target_file": "a.py"})
    check("🔴 target_files 전부를 낸다", got == ["a.py", "b.py", "c.py"], str(got))

    old = {"target_file": "X.h", "header_file": "X.cpp"}
    for extra in ({}, {"target_files": None}, {"target_files": []}):
        rec = dict(old, **extra)
        got = I.task_targets(rec)
        check(f"  옛 레코드는 종전과 같다 {extra or '(target_files 없음)'}",
              got == ["X.h", "X.cpp"], str(got))

    got = I.task_targets({"target_files": [" a.py ", "", None, "b.py", "a.py"],
                          "target_file": "b.py", "header_file": "  "})
    check("  공백·빈 값·중복을 정규화한다 (순서 보존)", got == ["a.py", "b.py"], str(got))
    got = I.task_targets({"target_files": "a.py", "target_file": "X.h", "header_file": "X.cpp"})
    check("  target_files 가 리스트가 아니면 무시한다", got == ["X.h", "X.cpp"], str(got))
    got = I.task_targets({"target_files": ("a.py",), "target_file": "X.h"})
    check("  튜플도 리스트가 아니다", got == ["X.h"], str(got))
    for rec in ({}, {"target_files": [], "target_file": "", "header_file": None}):
        got = I.task_targets(rec)
        check(f"  아무것도 없으면 빈 목록 {rec}", got == [], str(got))


def test_commit_task_failure_notices_match_disposition() -> None:
    """[DOC] R9 — 한도 소진의 pending 안내에 재시도 상한 종결 안내를 섞지 않는다.

    실제 commit_task/submit_fail을 실행하되 외부 실행·계측·고지·큐 API는 격리한다.
    일반 상한 종결과 환경 실패·출력 반복도 비교해 기존 분기를 보존한다.
    """
    from master.work import revise as RV, wcommit

    cases = (
        ("한도 첫 시도", 1, ["usage limit reached"], "", "quota"),
        ("한도 상한 시도", RV.MAX_ATTEMPTS, ["usage limit reached"], "", "quota"),
        ("일반 실패 상한", RV.MAX_ATTEMPTS, ["RESULT: BLOCKED"], "", "limit"),
        ("환경 실패 상한", RV.MAX_ATTEMPTS, ["0xC0000142"], "", "env"),
        ("OAuth 만료 첫 시도", 1,
         ["Failed to authenticate: OAuth session expired and could not be refreshed"], "", "auth"),
        ("인증 실패 한도보다 우선", 1,
         ["AX_CLAUDE_AUTH_FAILED: 인증 검사 실패", "usage limit reached"], "", "auth"),
        ("인증 summary 원인 보존", 1, [], "", "auth"),
        ("출력 반복 상한", RV.MAX_ATTEMPTS, ["RESULT: BLOCKED"],
         RV.tag_detail("previous", RV.output_fingerprint(["RESULT: BLOCKED"])), "repeat"),
    )
    for label, attempt, notes, previous, kind in cases:
        calls, logs = [], []
        committed = wcommit.Committed(task_id="isolated", notes=notes,
                                      stage="llm", reason=("AX_CLAUDE_AUTH_FAILED: 캐시 저장 실패"
                                          if label == "인증 summary 원인 보존" else "RESULT: BLOCKED"))

        def api(method, path, body=None):
            if not path.endswith("/ticket"):
                calls.append((method, path, body))
            return {"ok": True}

        usage = {"lane": "", "input_tokens": 0, "output_tokens": 0,
                 "cost_known": False, "measured": False}
        with ExitStack() as stack:
            stack.enter_context(patch("master.work.ticket_run.commit", return_value=committed))
            stack.enter_context(patch("master.work.usage.record", return_value=usage))
            stack.enter_context(patch.object(I._MODE, "current", return_value=("codex", "test")))
            notice = stack.enter_context(patch.object(I, "_notify_blocked"))
            stack.enter_context(patch.object(I, "_log", side_effect=logs.append))
            result = I.commit_task(
                SimpleNamespace(usage_log=Path("/unused")), FakeFacts(),
                {"task_id": "isolated", "epoch": 7, "ticket_id": 7, "attempt_count": attempt,
                 "last_feedback": previous},
                work_id="isolated-work", base=SUB_TIP, want=[], branch="isolated", api=api)

        check(f"{label}: BLOCKED 상태 보존", result.status == R.BLOCKED)
        check(f"{label}: submit_fail만 1회 전송",
              len(calls) == 1 and calls[0][:2] == ("POST", "/api/v1/tasks/isolated/submit-fail"), str(calls))
        body = calls[0][2] if calls else {}
        check(f"{label}: 제출 사유 보존",
              body.get("reason") == {"quota": "quota_exhausted", "auth": "auth_failed"}.get(kind, R.BLOCKED), str(body))
        check(f"{label}: 상한 안내는 일반 상한에만",
              any("재시도 상한" in n for n in result.notes) == (kind == "limit"), str(result.notes))
        check(f"{label}: 상한 로그는 일반 상한에만",
              any("상한 도달" in line for line in logs) == (kind == "limit"), str(logs))
        if kind == "quota":
            check(f"{label}: pending 복귀와 5시간 차단 안내",
                  any("pending" in n and "5시간 차단" in n for n in result.notes))
            check(f"{label}: quota 고지 1회 전송",
                  notice.call_count == 1 and notice.call_args.kwargs.get("kind") == "quota")
        elif kind == "env":
            check(f"{label}: 환경 고지 보존",
                  notice.call_count == 1 and notice.call_args.kwargs.get("kind") == "env")
        elif kind == "auth":
            check(f"{label}: 인증 고지 즉시 1회 전송",
                  notice.call_count == 1 and notice.call_args.kwargs.get("kind") == "auth")
            check(f"{label}: 코드 재시도 없음", body.get("result") != RV.REVISE)
            check(f"{label}: 요청자 실패 상세에 인증 원인 보존",
                  "인증" in body.get("detail", "") and RV.authentication_failure([body.get("detail")]))
            if label == "인증 summary 원인 보존":
                check("실제 rc 실패 notes 비어도 저장 실패 원인이 유지",
                      "캐시 저장 실패" in body.get("detail", "") and "캐시 저장 실패" in result.reason)
        elif kind == "repeat":
            check(f"{label}: 출력 반복 종결 안내 보존",
                  any("직전 시도와 출력이 같다" in n for n in result.notes))


def test_codex_jsonl_quota_reaches_submit_fail() -> None:
    """#720: 실제 이벤트→파서→wcommit→infer, 일반 재작성은 실행하지 않는다."""
    from master.work import revise as RV
    message = "You've hit your usage limit. Try again later."
    cases = (
        (1, 1, [{"type": "error", "message": message}]),
        (1, 1, [{"type": "item.completed", "item": {
            "type": "agent_message", "text": "본문 " * 1000}},
             {"type": "error", "message": message},
             {"type": "turn.failed", "error": {"message": message}}]),
        (RV.MAX_ATTEMPTS, 1, [{"type": "turn.failed", "error": {
            "message": "앞 " * 500 + message + " 뒤" * 500}}]),
        (1, 0, [{"type": "item.completed", "item": {
            "type": "agent_message", "text": "본문 " * 1000}},
             {"type": "turn.failed", "error": {"message": "앞 " * 500 + message + " 뒤" * 500}}]),
    )
    for attempt, rc, events in cases:
        raw = "\n".join(json.dumps(event) for event in events)
        paths, root = tmp_paths()
        calls = []
        try:
            def api(method, path, body=None):
                if not path.endswith("/ticket"):
                    calls.append((method, path, body))
                return {"ok": True}
            with patch.object(I._MODE, "current", return_value=("codex", "test")), \
                 patch.object(I, "_notify_blocked") as notice:
                result = I.commit_task(
                    paths, FakeFacts(), {"task_id": "quota", "attempt_count": attempt, "ticket_id": 7},
                    work_id="quota-work", base=SUB_TIP, want=["a.py"], branch="quota", api=api,
                    ssh=_fake_shell(""), reader=lambda *a: "",
                    runner_=lambda *a: (rc, raw))
            check("실제 Codex JSONL은 quota_exhausted 1회 신고",
                  len(calls) == 1 and calls[0][1].endswith("/submit-fail") and
                  calls[0][2].get("reason") == "quota_exhausted", str(calls))
            check("한도 소진은 일반 revise 제외",
                  calls[0][2].get("result") != RV.REVISE, str(calls))
            check("실제 한도 소진은 pending/5시간 차단 고지",
                  any("pending" in n and "5시간 차단" in n for n in result.notes) and
                  notice.call_count == 1 and notice.call_args.kwargs.get("kind") == "quota")
        finally:
            shutil.rmtree(root, ignore_errors=True)


def test_auth_notice_content() -> None:
    with patch("master.redmine.update_issue") as update:
        I._notify_blocked("auth-task", {"work_id": "w", "assignee": "192.168.0.43"},
                          "AX_CLAUDE_AUTH_FAILED", "캐시 저장 실패", kind="auth",
                          api=lambda *a: {"work": {"redmine_issue_id": 721}})
    note = update.call_args.kwargs["notes"]
    check("인증 알림은 해당 워커와 구체 원인을 고지",
          "192.168.0.43" in note and "캐시 저장 실패" in note)
    check("인증 알림에 로그인 복구 설명과 자동 실행 제외",
          "claude auth login" in note and "자동 로그인은 실행하지 않았다" in note)
    check("인증 알림에 Windows 실행 환경 설명 섞지 않음", "Windows" not in note)


def test_login_failure_moves_to_another_worker() -> None:
    """`#1435` — 도중에 로그인이 풀린 조각은 다른 워커가 끝내고, 그 워커는 이번 파견에서 빠진다."""
    paths, root = tmp_paths()
    try:
        for parallel in (True, False):
            queue, ran, lock = ["t1", "t2"], [], threading.Lock()
            blocked = set()

            def claim(host, caps, *, work_id="", api=None):
                with lock:
                    tid = next((t for t in queue if (t, host) not in blocked), "")
                    if not tid:
                        return None
                    queue.remove(tid)
                    return {"task_id": tid, "epoch": 1}

            def dispatch(paths, f, task, **kw):
                with lock:
                    ran.append((f.host, task["task_id"]))
                    if f.host == "w1":
                        blocked.add((task["task_id"], "w1"))
                        queue.append(task["task_id"])
                        return I.Response(task_id=task["task_id"], worker="w1", reason="로그인 풀림", released=True)
                return I.Response(task_id=task["task_id"], worker=f.host, status=R.DONE)

            q = FakeQueue([])
            with patch.object(I, "dispatch_task", dispatch), patch.object(R, "claim", claim), \
                    patch("master.work.conductor_auth.check_claude_auth", return_value={"ok": True, "reason": ""}):
                hand = I.run_many(paths, limit=2, facts=[FakeFacts(host="w1"), FakeFacts(host="w2")], api=q,
                                  clean=lambda f: Clean(), work_id="W1", mode="claude", parallel=parallel)
            done = sorted(r.task_id for _o, r in hand.items if r.status == R.DONE)
            check(f"두 조각을 다른 워커가 끝낸다 (병렬 {parallel})", done == ["t1", "t2"] and not queue, str(ran))
            check("  풀린 워커는 한 번만 받는다", sum(h == "w1" for h, _t in ran) <= 1, str(ran))
            check("  실패로 세지 않고 건너뜀에 사유를 적는다", len(hand.items) == 2 and not q.failed
                  and all("로그인 풀림" in why for _t, why in hand.skipped), str(hand.skipped))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_worker_that_never_asked_gets_a_turn() -> None:
    """`#1435` — 앞 워커가 묻는 동안 자리가 찼다고 물러난 워커도, 앞 워커가 빈손이면 묻는다."""
    paths, root = tmp_paths()
    real, asking, asked = I._WR.reserve, threading.Event(), []
    try:
        def reserve(f, **kw):
            if f.host == "w2":
                asking.wait(5)
            return real(f, **kw)

        def claim(host, caps, *, work_id="", api=None):
            asked.append(host)
            if host == "w2":
                return {"task_id": "t1", "epoch": 1} if asked.count("w2") == 1 else None
            asking.set()
            time.sleep(0.5)                                  # 그 사이 w2 는 자리가 찼다고 보고 물러난다
            return None

        def dispatch(paths, f, task, **kw):
            return I.Response(task_id=task["task_id"], worker=f.host, status=R.DONE)

        with patch.object(I, "dispatch_task", dispatch), patch.object(R, "claim", claim), \
                patch.object(I._WR, "reserve", reserve), \
                patch("master.work.conductor_auth.check_claude_auth", return_value={"ok": True, "reason": ""}):
            hand = I.run_many(paths, limit=1, facts=[FakeFacts(host="w1"), FakeFacts(host="w2")], api=FakeQueue([]),
                              clean=lambda f: Clean(), work_id="W1", mode="claude")
        check("물러난 워커가 다시 물어 끝낸다", [r.worker for _o, r in hand.items] == ["w2"], str(asked))
        check("  빈손이던 워커에게 다시 묻지 않는다", asked == ["w1", "w2"], str(asked))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_logged_out_worker_is_not_picked() -> None:
    """`#1435` — 로그인이 풀린 워커에는 맡기지 않는다. 모두 풀렸으면 집지 않고 누구인지 알린다."""
    paths, root = tmp_paths()
    try:
        def run(out, mode="claude"):
            ran, q = [], FakeQueue([_t("t1")])

            def dispatch(paths, f, task, **kw):
                ran.append(f.host)
                return I.Response(task_id=task["task_id"], worker=f.host, status=R.DONE)

            with patch.object(I, "dispatch_task", dispatch), \
                    patch("master.work.conductor_auth.check_claude_auth",
                          side_effect=lambda f: {"ok": f.host not in out, "reason": "로그인 필요"}) as asked:
                hand = I.run_many(paths, limit=1, facts=[FakeFacts(host="w1"), FakeFacts(host="w2")], api=q,
                                  clean=lambda f: Clean(), work_id="W1", mode=mode)
            return ran, q, hand, asked.call_count
        ran, q, hand, _n = run({"w1"})
        check("풀린 워커를 빼고 다른 워커에 맡긴다", ran == ["w2"] and hand.workers == 1, str(ran))
        ran, q, hand, _n = run({"w1", "w2"})
        check("모두 풀렸으면 집지 않는다", not ran and not q.claims and hand.workers == 0, str(ran))
        check("  누가 왜 빠졌는지 남긴다", [h for h, _w in hand.logged_out] == ["w1", "w2"]
              and "로그인 필요" in hand.note, hand.note)
        ran, _q, _h, n = run({"w1", "w2"}, mode="codex")
        check("Codex 지휘자면 묻지 않는다", len(ran) == 1 and n == 0, str((ran, n)))
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ── 🔴 `#809` 재시도 체크아웃 — 분산작업 브랜치와 체크아웃 커밋을 가른다 ─────────────────────

FEEDBACK_TIP = "3" * 40     # 태스크 브랜치에 이미 있던 커밋


def _fake_git(*, merge_base=None, boom=None, calls=None):
    """`checkout_commit` 의 git 대역 — rev-parse 는 그대로, merge-base 는 `merge_base`."""
    def g(repo, *args):
        if calls is not None:
            calls.append(args)
        if boom is not None:
            raise boom
        if args[0] == "rev-parse":
            return args[1].split("^", 1)[0]
        if args[0] == "merge-base":
            return merge_base if merge_base is not None else args[1]
        return ""
    return g


def test_checkout_commit_unit() -> None:
    """`#809` — 신설이면 골조 기준 · 있던 브랜치의 후손 tip 이면 tip · 아니면 골조 기준 + 로그."""
    from master.work import subbranch as SB
    paths, root = tmp_paths()
    try:
        logs: list = []
        new = SB.Created(task_id="t1", branch="task/W1/r1/t1", tip=SUB_TIP, created=True)
        calls: list = []
        got = I.checkout_commit(paths, "t1", base=SUB_TIP, sub=new,
                                git=_fake_git(calls=calls), logf=logs.append)
        check("#809 첫 시도(신설): 체크아웃 = 골조 기준", got == SUB_TIP, got)
        check("  git 을 부르지 않는다", not calls, str(calls))
        check("  로그 없음 (평상)", not logs, str(logs))

        logs.clear()
        old = SB.Created(task_id="t1", branch="task/W1/r1/t1", tip=FEEDBACK_TIP, existed=True)
        got = I.checkout_commit(paths, "t1", base=SUB_TIP, sub=old,
                                git=_fake_git(), logf=logs.append)
        check("#809 재시도(후손 tip): 체크아웃 = 서브 브랜치 tip", got == FEEDBACK_TIP, got)
        check("  tip 선택을 로그로 남긴다", any("[subbranch] t1" in ln and FEEDBACK_TIP[:8] in ln
                                         for ln in logs), str(logs))

        logs.clear()
        got = I.checkout_commit(paths, "t1", base=SUB_TIP, sub=old,
                                git=_fake_git(merge_base="4" * 40), logf=logs.append)
        check("#809 후손 아님: 골조 기준으로 물러난다", got == SUB_TIP, got)
        check("  사유 로그", any("후손이 아니다" in ln and "[subbranch] t1" in ln for ln in logs),
              str(logs))

        logs.clear()
        got = I.checkout_commit(paths, "t1", base=SUB_TIP, sub=old,
                                git=_fake_git(boom=RuntimeError("no repo")), logf=logs.append)
        check("#809 판정 실패: 골조 기준으로 물러난다 (fail-closed)", got == SUB_TIP, got)
        check("  사유 로그", any("후손 판정을 못 돌렸다" in ln and "RuntimeError" in ln
                              for ln in logs), str(logs))

        logs.clear()
        got = I.checkout_commit(paths, "t1", base=SUB_TIP, sub=old, task={"base_commit": "5" * 40},
                                git=_fake_git(), logf=logs.append)
        check("#809 큐 base_commit 불일치는 정보만 — 처분 불변", got == FEEDBACK_TIP, got)
        check("  불일치 로그", any("큐의 base_commit 55555555" in ln for ln in logs), str(logs))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_lane_policy_metadata_and_bypasses() -> None:
    """#840: 실제 chain→infer→submit, 외부 호출·워커 파일쓰기는 주입한다."""
    from master.work import lanes as LN, wcommit
    from master.work import revise as RV

    for case in ("local", "cloud", "mixed", "write", "ticket", "codex", "claude"):
        paths, root = tmp_paths()
        paths.root = root
        calls, seen = [], []
        skel = {"a.py": "# [DOC] fill\ndef f():\n    # [PSEUDO] body\n    raise NotImplementedError\n"}
        files = {"a.py": "# [DOC] fill\ndef f():\n    return 1\n"}

        def api(method, path, body=None):
            calls.append((method, path, body))
            return {"work": {"redmine_issue_id": 840}} if method == "GET" else {"ok": True}

        def run_one(skeleton, lane, **kw):
            seen.append(lane)
            if case == "local" and lane != LN.DEFAULT_LANES[-1]:
                return LN.LaneRun(lane=lane, failure_kind="quota", reason="usage limit reached")
            if case == "mixed":
                return LN.LaneRun(lane=lane, failure_kind="quota" if lane == "agy" else "format",
                                  reason="usage limit reached" if lane == "agy" else "bad format")
            return LN.LaneRun(lane=lane, ok=True, files=files)

        def commit(facts, task, *, llm, **kw):
            try:
                rc, text = llm(facts, task["task_id"], ["a.py"])
            except RuntimeError as e:                        # `wcommit.write_body` 와 같다
                rc, text = 1, str(e)
            if rc:
                return wcommit.Committed(task_id=task["task_id"], stage=wcommit.STAGE_LLM, reason=text)
            return wcommit.Committed(task_id=task["task_id"], branch="task/W1/local",
                                     head=WORKER_HEAD, want=["a.py"])

        try:
            with ExitStack() as stack:
                stack.enter_context(patch("master.work.usage.record", return_value={}))
                stack.enter_context(patch("master.work.ticket_run.commit", side_effect=commit))
                stack.enter_context(patch("master.work.ticket_run.sources", return_value=skel))
                stack.enter_context(patch("master.work.ticket_run.grant", return_value=(7, "grant")))
                stack.enter_context(patch("master.work.ticket_run.lane_text", **(
                    {"side_effect": RuntimeError("하위 티켓을 읽지 못했다")} if case == "ticket"
                    else {"return_value": "티켓 본문"})))
                stack.enter_context(patch.object(I._MODE, "current", return_value=(case if case in
                    ("codex", "claude") else "lane", "test")))
                stack.enter_context(patch.object(LN, "run_one", side_effect=run_one))
                writer = stack.enter_context(patch.object(LN, "write_back", return_value=["disk error"]
                                                          if case == "write" else []))
                worker = stack.enter_context(patch.object(R, "run_worker", return_value=(0, "done")))
                mark = stack.enter_context(patch("master.work.revalidation.mark"))
                note = stack.enter_context(patch("master.redmine.update_issue"))
                stack.enter_context(patch.object(I, "_log"))
                result = I.commit_task(paths, FakeFacts(), {
                    "task_id": "local-task", "round": 2, "epoch": 7, "ticket_id": 7,
                    "attempt_count": RV.MAX_ATTEMPTS}, work_id="W1", base=SUB_TIP,
                    want=["a.py"], branch="task/W1/local", api=api)
            submits = [body for _, path, body in calls if path.endswith("/submit")]
            failures = [body for _, path, body in calls if path.endswith("/submit-fail")]
            if case == "local":
                check("#840 quota 세cloud 후 local", seen == list(LN.DEFAULT_LANES), str(seen))
                check("#840 local 영속표지 1회", mark.call_count == 1)
                saved = mark.call_args.kwargs
                metadata = saved["metadata"]
                check("#840 재실행 근거 저장", metadata["base_commit"] == SUB_TIP and
                      metadata["round"] == 2 and metadata["head_commit"] == WORKER_HEAD and
                      metadata["skeleton"] == skel and "티켓 본문" in metadata["prompt"])
                check("#840 self_check 표지·출처 제출", len(submits) == 1 and
                      submits[0]["self_check"]["needs_revalidation"] is True and
                      submits[0]["self_check"]["fingerprint"] == saved["fingerprint"])
                check("#840 이슈에 표지·model·provenance 기록", note.call_count == 1 and
                      all(s in note.call_args.kwargs["notes"] for s in
                          ("needs_revalidation", "qwen2.5-coder:14b", "provenance")))
                check("#840 응답에도 표지 보존", any("needs_revalidation=true" in n for n in result.notes))
            elif case in ("mixed", "write", "ticket"):
                check(f"#840 {case} 제출 없음", not submits and len(failures) == 1, str(calls))
                check(f"#840 {case} quota release 아님", failures[0].get("reason") != "quota_exhausted")
                check(f"#840 {case} local기록 없음", not mark.called)
                if case == "ticket":
                    check("#840 티켓 읽기 실패 Claude우회 없음", not worker.called and not seen)
                elif case == "write":
                    check("#840 쓰기실패 후 모델추가호출 없음", seen == ["agy"] and writer.call_count == 1)
                elif case == "mixed":
                    check("#840 혼합오류 Claude/local 우회 없음", seen == ["agy", "codex"])
            else:
                check(f"#840 {case} 성공 제출", len(submits) == 1 and not failures)
                check(f"#840 {case} local표지 없음", not mark.called and not note.called)
                if case in ("codex", "claude"):
                    check(f"#840 {case} 원격모드 보존", worker.call_count == 1 and not seen and
                          worker.call_args.kwargs["mode"] == case)
        finally:
            shutil.rmtree(root, ignore_errors=True)


def test_health_note_fail_open_1133() -> None:
    """#1133 — 확정 H 는 lane 블록으로, 조회 실패·예외는 빈 글 + [dispatch] 로그(파견은 계속)."""
    from master import health_warnings as HW
    w = [{"file": "a.py", "label": "H3", "reason": "섞는다"}]
    for case, ret, want in (("확정", {"health_warnings": w}, HW.lane_note(w)),
                            ("실패", {"health_warnings": [], "health_warnings_error": "OSError: x"}, ""),
                            ("예외", RuntimeError("boom"), "")):
        logs = []
        kw = {"side_effect": ret} if isinstance(ret, Exception) else {"return_value": ret}
        with patch.object(HW, "dispatch_warnings", **kw):
            got = I._health_note(object(), {"a.py": "x"}, "t1", logs.append)
        check(f"#1133 {case} → 노트", got == want, got[:80])
        if case != "확정":
            check(f"#1133 {case} → [dispatch] 생략 로그", any("[dispatch] t1 건강도 경고 생략" in m for m in logs), str(logs))
        else:
            check("#1133 확정 → 실은 H 로그", any("H3" in m for m in logs), str(logs))


def main() -> int:
    for fn in (
               test_health_note_fail_open_1133,
               test_lane_policy_metadata_and_bypasses,
               test_codex_jsonl_quota_reaches_submit_fail,
               test_commit_task_failure_notices_match_disposition,
               test_auth_notice_content,
               test_task_targets_reads_the_whole_list,
               test_spool,
               test_no_ticket_is_not_dispatched,
               test_run_many_takes_several_and_orders_them,
               test_committed_piece_is_verified_so_the_requester_gets_told,
               test_dependents_of_a_failure_are_not_dispatched,
               test_no_worker_means_no_claim,
               test_login_failure_moves_to_another_worker,
               test_logged_out_worker_is_not_picked,
               test_worker_that_never_asked_gets_a_turn,
               test_parallel_is_the_default,
               test_serial_only_when_asked,
               test_parallel_uses_both_workers,
               test_limit_is_respected,
               test_checkout_commit_unit):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_infer: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
