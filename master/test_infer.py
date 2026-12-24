"""추론 파견 (중 1.3).

[중요] 지키는 계약은 넷이다:

    ① 판정은 **fail-closed** — 마커·응답파일 둘 다 맞아야 통과다
    ② 대상 파일은 **매니페스트에서** 읽는다 (워커가 본 것과 같은 문서)
    ③ 같은 추론을 **두 번 사지 않는다** — 스풀에 같은 기준 커밋의 통과분이 있으면 재사용
    ④ **실패한 선행의 후속은 파견하지 않는다** — 큐는 `failed` 를 의존 해소로 세므로 (실측)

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
from unittest.mock import MagicMock, patch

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
GOOD_RESPONSE = ("=== FILE: Source/A/Foo.h ===\n#pragma once\nclass A {};\n"
                 "=== FILE: Source/A/Foo.cpp ===\n#include \"Foo.h\"\n")
def _t(task_id, **kw):
    """가짜 claim 레코드. [중요] **대상 파일이 레코드에 있다** (2026-09-01) — 파견은 이제
    매니페스트를 읽지 않고 큐 레코드에서 목록을 만들며, 그 하나가 워커 지시와 판정에 같이 쓰인다.
    """
    d = {"task_id": task_id, "target_file": "Source/A/Foo.cpp",
         "header_file": "Source/A/Foo.h"}
    d.update(kw)
    return d


MANIFEST = """# 컨텍스트 매니페스트 — `t1`

## 기준 (커밋·브랜치)

- 커밋 `abc1234`

## 대상 클래스

- `UFoo`

## 대상 파일 — [중요] **이 목록 밖은 건드리지 않는다**

- `Source/A/Foo.h`
- `Source/A/Foo.cpp`

[중요] **한 태스크의 파일은 한 워커가 통째로 맡는다.**

## 계약 (동결 — 바꾸지 말 것)

- `NotAFile.h` 는 계약 절의 낱말이다
"""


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


def test_no_target_list_is_blocked_not_passed() -> None:
    """[중요] 무엇을 받아야 하는지 모르면 무엇을 받아도 통과시킬 수 없다."""
    r = I.judge("RESULT: DONE", GOOD_RESPONSE, want=[])
    check("목록 없으면 BLOCKED", not r.ok and r.status == R.BLOCKED, r.summary)
    check("사유가 목록 부재를 말한다", "대상 파일 목록" in r.reason, r.reason)


# ── ① fail-closed 판정 ─────────────────────────────────────────────────────────

def test_marker_and_file_must_both_hold() -> None:
    ok = I.judge("RESPONSE: 2\nRESULT: DONE", GOOD_RESPONSE, want=WANT)
    check("둘 다 맞으면 통과", ok.ok, ok.summary)
    check("본문을 들고 온다", set(ok.files) == set(WANT), str(list(ok.files)))

    no_marker = I.judge("두 파일 다 작성했습니다!", GOOD_RESPONSE, want=WANT)
    check("마커 없으면 BLOCKED", not no_marker.ok, no_marker.summary)

    no_file = I.judge("RESPONSE: 2\nRESULT: DONE", "", want=WANT)
    check("응답 파일 없으면 BLOCKED", not no_file.ok, no_file.summary)
    check("사유가 응답 파일을 지목한다", I.RESPONSE_NAME in no_file.reason, no_file.reason)


def test_missing_file_is_not_partial_success() -> None:
    r = I.judge("RESPONSE: 1\nRESULT: DONE",
                "=== FILE: Source/A/Foo.h ===\nx\n", want=WANT)
    check("하나 빠지면 BLOCKED", not r.ok, r.summary)
    check("무엇이 빠졌는지 말한다", r.missing == ["Source/A/Foo.cpp"], str(r.missing))


def test_out_of_scope_path_blocks() -> None:
    """[중요] 목록 밖 파일을 낸 것은 **분해 계획 밖을 고치려 한 것**이다 — 조용히 버리지 않는다."""
    r = I.judge("RESULT: DONE", GOOD_RESPONSE + "=== FILE: Source/Evil.h ===\nx\n", want=WANT)
    check("목록 밖이면 BLOCKED", not r.ok, r.summary)
    check("버린 사실이 치명 메모로 남는다",
          any("요청하지 않은 경로" in n for n in r.fatal), str(r.notes))


def test_fence_residue_blocks() -> None:
    r = I.judge("RESULT: DONE",
                "=== FILE: Source/A/Foo.h ===\n```cpp\nx\n```\n"
                "=== FILE: Source/A/Foo.cpp ===\ny\n", want=WANT)
    check("펜스 잔재는 BLOCKED", not r.ok, r.summary)


def test_blocked_reason_survives() -> None:
    """[중요] 비대칭은 의도다 — 안전한 판정 쪽(BLOCKED)에만 관대하다."""
    r = I.judge("RESULT: BLOCKED — Source/ 가 더럽다", "", want=WANT)
    check("사유를 살린다", "더럽다" in r.reason, r.reason)
    loose_done = I.judge("RESULT: DONE — 다 했어요", GOOD_RESPONSE, want=WANT)
    check("DONE 에는 관대하지 않다", not loose_done.ok, loose_done.summary)


def test_marker_does_not_demand_branch_or_commit() -> None:
    """[중요] 추론 파견에는 ATTEMPT/HEAD 가 **없는 것이 정상**이다 — 사유가 거짓이면 안 된다."""
    r = I.judge("RESPONSE: 2\nRESULT: DONE", GOOD_RESPONSE, want=WANT)
    check("ATTEMPT 를 요구하지 않는다", r.ok, r.summary)
    check("사유에 ATTEMPT 가 안 나온다", "ATTEMPT" not in r.reason, r.reason)


def test_markers_inside_the_response_file_are_stripped_and_reported() -> None:
    """[중요] 실전 첫 구동에서 나온 결함 (2026-08-12) — 안 떼면 `.cpp` 끝에 `RESULT: DONE` 이 박힌다."""
    polluted = GOOD_RESPONSE + "RESPONSE: 2\nRESULT: DONE\n"
    r = I.judge("RESPONSE: 2\nRESULT: DONE", polluted, want=WANT)
    check("그래도 통과시킨다 (본문은 옳다)", r.ok, r.summary)
    check("마커가 본문에 안 남았다",
          not any("RESULT: DONE" in v for v in r.files.values()),
          str([v[-30:] for v in r.files.values()]))
    check("뗀 사실을 [주의] 로 말한다",
          any("판정 마커" in n for n in r.notes), str(r.notes))

    clean, n = I.strip_trailing_markers(polluted)
    check("두 줄을 뗐다", n == 2, str(n))
    # [주의] 중간의 같은 글자는 건드리지 않는다
    mid = "=== FILE: Source/A/Foo.h ===\n// RESULT: DONE 은 주석이다\nx\n"
    _, n2 = I.strip_trailing_markers(mid)
    check("중간은 안 건드린다", n2 == 0, str(n2))


def test_eof_newline_is_normalized_to_one() -> None:
    """[중요] 실측 2026-08-12 — `parse_files` 의 strip 이 끝 개행을 지워 EOF 잡음 diff 를 만들었다.

    `Source/ModularStage` 160개 실측: 개행 하나 110 · 없음 36 · 빈 줄 14 → 하나로 맞춘다.
    """
    r = I.judge("RESULT: DONE", GOOD_RESPONSE, want=WANT)
    for k, v in r.files.items():
        check(f"{k}: 개행 하나로 끝난다", v.endswith("\n") and not v.endswith("\n\n"), repr(v[-6:]))


def test_count_mismatch_is_warned_not_failed() -> None:
    r = I.judge("RESPONSE: 5\nRESULT: DONE", GOOD_RESPONSE, want=WANT)
    check("신고 수가 틀려도 통과", r.ok, r.summary)
    check("어긋남을 [주의] 로 남긴다", any(n.startswith("[주의]") for n in r.notes), str(r.notes))


# ── 파견 한 건 — 배달·되읽기·계측 ──────────────────────────────────────────────

def test_infer_task_delivers_reads_and_judges() -> None:
    f = FakeFacts()
    delivered: dict = {}

    def writer(facts, rel, content, base="home"):     # 불리면 그 자체가 실패다
        delivered[rel] = content
        return rel

    def fake_runner(facts, task_id, timeout):
        return 0, json.dumps({"result": "RESPONSE: 2\nRESULT: DONE",
                              "total_cost_usd": 0.0123})

    def reader(facts, abs_path):
        check("응답을 체크아웃 안에서 읽는다", abs_path.startswith("/checkout"), abs_path)
        return GOOD_RESPONSE

    r = I.infer_task(f, "t1", want=WANT, runner_=fake_runner, reader=reader)
    check("통과", r.ok, r.summary)
    # [중요] **아무것도 배달하지 않는다** (매니페스트 철거 2026-09-02) — 지시서는 골조 주석이다
    check("[중요] 배달이 없다", not delivered, str(list(delivered)))
    check("계측을 들고 온다", abs(r.cost_usd - 0.0123) < 1e-9, str(r.usage))
    check("워커를 기록한다", r.worker == "w1", r.worker)


def test_ssh_failure_does_not_pass_a_done() -> None:
    f = FakeFacts()

    def fake_runner(facts, task_id, timeout):
        return 1, "RESPONSE: 2\nRESULT: DONE"

    r = I.infer_task(f, "t1", want=WANT, runner_=fake_runner, reader=lambda *a: GOOD_RESPONSE)
    check("rc≠0 이면 DONE 을 접지 않는다", not r.ok, r.summary)
    check("rc 를 사유에 적는다", "rc=1" in r.reason, r.reason)


def test_unreadable_response_is_not_absent() -> None:
    """[중요] '못 읽었다' 를 '없다' 로 접으면 조용히 틀린다 (`_remote_read` 가 배운 것)."""
    from master.client import bundle
    f = FakeFacts()

    def boom(facts, abs_path):
        raise bundle.BundleError("scp 거부")

    r = I.infer_task(f, "t1", want=WANT, runner_=lambda *a: (0, "RESULT: DONE"), reader=boom)
    check("읽기 실패는 BLOCKED", not r.ok, r.summary)
    check("읽기 실패를 사유에 적는다", "읽기 실패" in r.reason, r.reason)


def test_windows_response_path_uses_backslash() -> None:
    w = FakeFacts(os="windows", path=r"E:\trunk\ModularStage")
    p = I.response_path(w, "t9")
    check("윈도우 경로는 역슬래시", p == r"E:\trunk\ModularStage\.ax\work\t9\response.txt", p)
    check("리눅스 경로는 슬래시",
          I.response_path(FakeFacts(), "t9") == "/checkout/.ax/work/t9/response.txt")


def test_instruction_is_ascii_and_names_the_skill() -> None:
    """[중요] 명령줄에 한글을 실으면 워커 콘솔에서 깨진다 (두 번 물린 함정)."""
    cmd = I.infer_command(FakeFacts(), "t1")
    check("ASCII 만", all(ord(c) < 128 for c in cmd), repr([c for c in cmd if ord(c) >= 128]))
    check("ax-infer 를 지목한다", "ax-infer" in cmd, cmd[:80])
    check("ax-work 가 아님을 못박는다", "not ax-work" in cmd)
    check("계측을 켠다", "--output-format json" in cmd)


# ── ③ 스풀 — 돈을 낸 출력이다 ──────────────────────────────────────────────────

def test_spool_round_trip() -> None:
    paths, root = tmp_paths()
    try:
        r = I.judge("RESULT: DONE", GOOD_RESPONSE, want=WANT)
        r.task_id, r.worker, r.base_commit = "t1", "w1", "abc1234"
        p = I.spool(paths, r, work_id="W1", order=3)
        check("스풀 파일이 생긴다", Path(p).is_file(), p)
        back = I.unspool(paths, "t1", "W1")
        check("본문이 살아 돌아온다", back.files == r.files, str(list(back.files)))
        check("기준 커밋이 남는다", back.base_commit == "abc1234", back.base_commit)
        check("재사용 표시가 붙는다", back.reused)
        check("없는 것은 None", I.unspool(paths, "nope", "W1") is None)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_failure_is_spooled_too() -> None:
    """[중요] 실패도 남긴다 — 무엇을 시도했는지가 사라지면 피드백의 근거가 없다."""
    paths, root = tmp_paths()
    try:
        r = I.judge("RESULT: BLOCKED — 계약 모순", "", want=WANT)
        r.task_id = "t2"
        I.spool(paths, r, work_id="W1", order=1)
        back = I.unspool(paths, "t2", "W1")
        check("실패가 스풀에 있다", back is not None and back.status == R.BLOCKED)
        check("사유가 남는다", "계약 모순" in back.reason, back.reason)
        check("실패는 재사용 대상이 아니다",
              I.reusable(paths, "t2", base_commit="", work_id="W1") is None)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_same_base_commit_is_reused_other_is_not() -> None:
    paths, root = tmp_paths()
    try:
        r = I.judge("RESULT: DONE", GOOD_RESPONSE, want=WANT)
        r.task_id, r.base_commit = "t1", "abc1234"
        I.spool(paths, r, work_id="W1", order=1)
        same = I.reusable(paths, "t1", base_commit="abc1234", work_id="W1")
        check("같은 기준이면 재사용", same is not None and same.ok)
        moved = I.reusable(paths, "t1", base_commit="deadbee", work_id="W1")
        # [주의] 트윈이 움직였으면 근거가 달라졌다 — 낡은 응답은 남의 실패로 빌드를 깬다
        check("기준이 다르면 재사용 안 함", moved is None)
        check("기준 미상이면 재사용 안 함",
              I.reusable(paths, "t1", base_commit="", work_id="W1") is None)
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
        # 🔴 [중요] **실제로 워커에 건네진 조각**. ⓐ(claim 뒤 판정)와 ⓑ(claim 앞 판정)를
        #    가르는 것은 이것 하나다 — 폴백이 뒤에서 같은 결과를 내므로 `cancelled` 만
        #    보면 두 설계가 구분되지 않는다(실측: 사전 훑기를 꺼도 테스트가 통과했다).
        self.handed: list = []
        self.beats = 0

    def __call__(self, method, path, payload=None, *, timeout=20):
        if method == "GET" and "/works/" in path:
            # [중요] 사전 훑기(`prescreen_nowork`)가 읽는 표면이다 — 없으면 훑기가
            #    조용히 생략되고 **claim 앞에서 걷는지**를 잴 수 없다.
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
    saved_bl, saved_tb = TB.local_baseline, TB.resolve

    class _Base:
        commit = SUB_TIP

    TB.local_baseline = lambda p, b: None      # 동결 원본 없음 → 층1 이 미검사로 기록
    TB.resolve = lambda p, w: _Base()          # 작업 브랜치 tip (골조 커밋)
    try:
        from master.verdict import Verdict
        from master.work.declarations import Declarations
        with patch("master.projects.profile.load", return_value={"kind": "unreal"}), \
             patch("master.work.declarations.from_commit", return_value=Declarations(
                 blocks=[("X", "X.h", "class X { void Go(); };")])), \
             patch("master.layer2_verify.verify_files", return_value=Verdict(True, None)):
            return I.run_many(paths, limit=limit, facts=facts, api=q, clean=lambda f: Clean(),
                              parallel=parallel, work_id="W1",
                              runner_=_counting_runner(stdout, runner_calls),
                              ssh=_fake_shell(body),
                              reader=lambda f, p: body)
    finally:
        SB.create = orig
        TB.local_baseline, TB.resolve = saved_bl, saved_tb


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
                          work_id="W1", runner_=lambda *a: (0, "RESULT: DONE"), reader=lambda *a: GOOD_RESPONSE)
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


def test_handoff_states_that_nobody_applies_yet() -> None:
    """[주의] 없는 것을 있는 척하지 않는다 — 통합자(중 1.4)는 아직 비어 있다."""
    paths, root = tmp_paths()
    try:
        q = FakeQueue([_t("t1")])
        s = _run(paths, q).summary()
        check("적용이 안 됐음을 말한다", "적용은 아직" in s, s[-200:])
        check("리스 만료를 말한다", "리스" in s, s[-200:])
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_reuse_avoids_paying_twice() -> None:
    """[중요] 재확보는 정상 흐름이다(제출은 통합자가 한다) — 그때 추론을 다시 사지 않는다."""
    paths, root = tmp_paths()
    try:
        pre = I.judge("RESULT: DONE", GOOD_RESPONSE, want=WANT)
        pre.task_id, pre.worker, pre.base_commit = "t1", "w1", "abc1234"
        I.spool(paths, pre, work_id="W1", order=1)

        calls: list = []

        def counting_runner(f, t, to):
            calls.append(t)
            return 0, "RESULT: DONE"

        q = FakeQueue([_t("t1")])
        facts = [FakeFacts()]

        class FakeBase:
            commit = "abc1234"

        import master.work.twin_base as tb
        saved = tb.resolve
        tb.resolve = lambda p, t: FakeBase()
        try:
            hand = I.run_many(paths, facts=facts, api=q, clean=lambda f: Clean(),
                              work_id="W1", runner_=counting_runner,
                              reader=lambda *a: GOOD_RESPONSE)
        finally:
            tb.resolve = saved
        check("워커를 부르지 않았다", not calls, str(calls))
        check("그래도 인계에 들어간다", len(hand.ordered()) == 1, hand.summary())
        check("재사용 표시가 보인다", hand.ordered()[0].reused, hand.ordered()[0].summary)
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ── 🔴 ⓐ 할 일이 없는 조각은 파견하지 않는다 (원전 「등재 skip」 이식) ─────────────────

def test_piece_without_pseudo_is_not_dispatched_at_all() -> None:
    """🔴 **추론을 사기 전에 막는다** (사용자 결정 ⓐ 2026-09-03).

    `skeleton.py` 머리말: *"`[PSEUDO]` 가 하나도 없으면 그것은 완성된 파일이지 골조가 아니다.
    **원전은 그 경우 워커 태스크 등재를 skip 한다**"*.

    실측 2026-09-03: `NSInteractionPromptWidget`(골조에 *"이 클래스에는 C++ 로직을 추가하지
    않는다"* · `[PSEUDO]` 0개)이 **두 라운드 연속** 파견돼 조각당 $0.66~$1.08 을 태우고
    실패로 기록됐다.

    🔴 [중요] **판정이 claim 앞으로 옮겼다** (사용자 결정 ⓑ, 2026-09-04). 종전에는 claim
    **뒤에** 판정하고 `submit(worker_id="(none)")` 로 종결했는데, `#318` 신원 게이트가 409 로
    막아 조각이 `claimed` 에 갇혔다(실측 21:32, `terminal 2/4` 교착 · 공지 0건).
    """
    from master.work import decompose as DC
    paths, root = tmp_paths()
    saved = DC.pseudo_in_skeleton
    calls: list = []
    DC.pseudo_in_skeleton = lambda p, c, f: (0, "")       # 골조에 마커 0
    try:
        q = FakeQueue([_t("t1", epoch=1)])
        _run(paths, q, runner_calls=calls)
        check("[중요] **워커를 부르지 않는다**", not calls, str(calls))
        check("🔴 **집지도 않는다** — 걷어낸 뒤 claim 은 빈손이다",
              q.handed == [], str(q.handed))
        check("조각을 종결한다 (cancel)", len(q.cancelled) == 1, str(q.cancelled))
        check("  「할 일 없음」으로 적힌다 — 실패도 취소도 아니다",
              all(p.get("no_work") is True for _, p in q.cancelled), str(q.cancelled))
        check("  사유가 마커를 지목한다",
              any("PSEUDO" in (p.get("reason") or "") for _, p in q.cancelled),
              str(q.cancelled))
        check("[중요] 소유권 게이트를 건드리지 않는다 (submit/verify 0)",
              not q.submitted and not q.verified,
              f"submit={q.submitted} verify={q.verified}")
    finally:
        DC.pseudo_in_skeleton = saved
        shutil.rmtree(root, ignore_errors=True)


def test_nowork_is_screened_before_the_claim_not_after() -> None:
    """🔴 **claim 앞이어야 한다** — 그것이 ⓐ 와 ⓑ 를 가르는 전부다 (실측 2026-09-04 21:32).

    claim 뒤에 종결하면 `#318` 이 *"고지자 '(none)' 가 소유자 '192.168.0.2' 가 아니다"* 로
    409 를 낸다. 소유자가 있는 조각을 소유자 아닌 이름으로 끝낼 방법은 없고, 파견도 안 한
    조각을 워커 이름으로 제출하는 것은 사실도 아니다.
    """
    from master.work import decompose as DC
    paths, root = tmp_paths()
    saved = DC.pseudo_in_skeleton
    # 조각 둘 중 하나만 마커가 없다 — 걷힌 것과 파견된 것이 갈리는지 본다
    DC.pseudo_in_skeleton = lambda p, c, f: (0, "") if "Bar" in " ".join(f) else (3, "")
    calls: list = []
    try:
        q = FakeQueue([_t("t1", epoch=1),
                       _t("t2", epoch=1, target_file="Source/A/Bar.cpp",
                          header_file="Source/A/Bar.h")])
        _run(paths, q, runner_calls=calls)
        check("걷힌 것은 하나다", [t for t, _ in q.cancelled] == ["t2"], str(q.cancelled))
        check("[중요] 남은 조각은 정상 파견된다", len(calls) == 1, str(calls))
        check("🔴 **걷힌 조각은 워커에 건네지지 않는다** (claim 앞에서 걷었다)",
              q.handed == ["t1"], str(q.handed))
    finally:
        DC.pseudo_in_skeleton = saved
        shutil.rmtree(root, ignore_errors=True)


def test_prescreen_failure_does_not_block_dispatch() -> None:
    """[주의] **fail-open 이다** — 훑기가 죽어도 파견은 돈다. 조용히도 아니다(로그에 남는다)."""
    from master.work import decompose as DC
    paths, root = tmp_paths()
    saved = DC.pseudo_in_skeleton

    def boom(*a, **k):
        raise RuntimeError("골조 저장소를 못 읽었다")

    DC.pseudo_in_skeleton = boom
    calls: list = []
    try:
        q = FakeQueue([_t("t1", epoch=1)])
        _run(paths, q, runner_calls=calls)
        check("[중요] 계수가 터져도 파견한다", len(calls) == 1, str(calls))
        check("  걷어내지 않았다", not q.cancelled, str(q.cancelled))
    finally:
        DC.pseudo_in_skeleton = saved
        shutil.rmtree(root, ignore_errors=True)


def test_unreadable_skeleton_still_dispatches() -> None:
    """[주의] `-1` 은 「마커가 없다」가 아니라 **「못 셌다」**다 — 접으면 정상 조각이 안 나간다."""
    from master.work import decompose as DC
    paths, root = tmp_paths()
    saved = DC.pseudo_in_skeleton
    calls: list = []
    DC.pseudo_in_skeleton = lambda p, c, f: (-1, "골조를 못 읽었다")
    try:
        q = FakeQueue([_t("t1", epoch=1)])
        _run(paths, q, runner_calls=calls)
        check("[중요] 못 셌으면 파견한다", len(calls) == 1, str(calls))
    finally:
        DC.pseudo_in_skeleton = saved
        shutil.rmtree(root, ignore_errors=True)


def test_py_skeleton_gate_blocks_before_the_claim() -> None:
    """🔴 `#695` P2 ⓑ — 깨진 `.py` 골조는 **claim 앞에서** 종결된다(할 일 없음이 아니다)."""
    from master.work import decompose as DC
    paths, root = tmp_paths()
    saved = DC.pseudo_in_skeleton, DC.python_skeleton_gate
    DC.pseudo_in_skeleton = lambda p, c, f: (2, "")
    DC.python_skeleton_gate = lambda p, c, f: ((True, False, "구문 오류 — webui/bar.py:3")
                                               if any(x.endswith(".py") for x in f)
                                               else (False, True, ""))
    calls: list = []
    try:
        q = FakeQueue([_t("t1", epoch=1),
                       _t("t2", epoch=1, target_file="webui/bar.py", header_file="")])
        _run(paths, q, runner_calls=calls)
        ids = [tid for tid, _ in q.cancelled]
        check("🔴 깨진 .py 조각만 종결됐다", ids == ["t2"], str(q.cancelled))
        pay = dict(q.cancelled[0][1]) if q.cancelled else {}
        check("[중요] 「할 일 없음」이 아니다 (no_work=False)", pay.get("no_work") is False, str(pay))
        check("  사유가 게이트와 파일을 말한다",
              "골조 게이트" in str(pay.get("reason")) and "bar.py" in str(pay.get("reason")), str(pay))
        check("🔴 워커에 건네지지 않았다 (claim 앞)", q.handed == ["t1"], str(q.handed))
        check("  UE 조각은 그대로 파견된다", len(calls) == 1, str(calls))
    finally:
        DC.pseudo_in_skeleton, DC.python_skeleton_gate = saved
        shutil.rmtree(root, ignore_errors=True)


def test_py_skeleton_gate_unreadable_is_not_a_block() -> None:
    """[주의] 「못 봤다」는 「깨졌다」가 아니다 — `pseudo_in_skeleton` 과 같은 규약(로그만)."""
    from master.work import decompose as DC
    paths, root = tmp_paths()
    saved = DC.pseudo_in_skeleton, DC.python_skeleton_gate
    DC.pseudo_in_skeleton = lambda p, c, f: (2, "")
    DC.python_skeleton_gate = lambda p, c, f: (True, True, "골조를 못 읽었다")
    calls: list = []
    try:
        q = FakeQueue([_t("t2", epoch=1, target_file="webui/bar.py", header_file="")])
        _run(paths, q, runner_calls=calls)
        check("못 읽었으면 걷지 않는다", not q.cancelled, str(q.cancelled))
        check("  파견된다", len(calls) == 1, str(calls))
    finally:
        DC.pseudo_in_skeleton, DC.python_skeleton_gate = saved
        shutil.rmtree(root, ignore_errors=True)


def test_py_skeleton_gate_net_after_claim() -> None:
    """🔴 그물 — 사전 훑기가 못 봤어도(`못 읽었다`) claim 뒤에서 깨진 골조를 잡는다."""
    from master.work import decompose as DC
    paths, root = tmp_paths()
    saved = DC.pseudo_in_skeleton, DC.python_skeleton_gate
    seen = {"n": 0}

    def gate(p, c, f):
        seen["n"] += 1
        return (True, True, "못 읽었다") if seen["n"] == 1 else (True, False, "구문 오류")

    DC.pseudo_in_skeleton = lambda p, c, f: (2, "")
    DC.python_skeleton_gate = gate
    calls: list = []
    try:
        q = FakeQueue([_t("t2", epoch=1, target_file="webui/bar.py", header_file="")])
        hand = _run(paths, q, runner_calls=calls)
        check("🔴 그물이 잡으면 워커 추론을 사지 않는다", len(calls) == 0, str(calls))
        check("  큐에 사유와 함께 종결했다",
              [tid for tid, _ in q.cancelled] == ["t2"]
              and q.cancelled[0][1].get("no_work") is False, str(q.cancelled))
    finally:
        DC.pseudo_in_skeleton, DC.python_skeleton_gate = saved
        shutil.rmtree(root, ignore_errors=True)


def test_python_skeleton_gate_reads_the_base_commit() -> None:
    """`decompose.python_skeleton_gate` — 기준 커밋에서 읽어 `run_python` 에 넘긴다."""
    from master.work import declarations as D, decompose as DC
    saved = D.ensure_commit, D._mirror_git
    good = "# [DOC] 무엇을 왜\ndef f():\n    # [PSEUDO] 채워라\n    raise NotImplementedError\n"
    store = {"C1:webui/a.py": good, "C1:webui/b.py": "# [DOC] x\ndef g(:\n    # [PSEUDO] y\n"}

    def mg(paths, *args, check=True):
        key = args[-1]
        if key not in store:
            raise RuntimeError("없다")
        return store[key]

    D.ensure_commit, D._mirror_git = (lambda p, c: None), mg
    try:
        check("  .py 가 없으면 대상이 아니다",
              DC.python_skeleton_gate(None, "C1", ["Source/A.cpp"]) == (False, True, ""))
        check("  정상 골조는 통과", DC.python_skeleton_gate(None, "C1", ["webui/a.py"]) == (True, True, ""))
        ap, ok, why = DC.python_skeleton_gate(None, "C1", ["webui/b.py"])
        check("🔴 구문이 깨지면 차단 + 파일:행", ap and not ok and "webui/b.py:" in why, why)
        ap, ok, why = DC.python_skeleton_gate(None, "C1", ["webui/new.py"])
        check("  기준 커밋에 없으면 「못 돌렸다」(차단 아님)", ap and ok and "없다" in why, why)
        ap, ok, why = DC.python_skeleton_gate(None, "", ["webui/a.py"])
        check("  기준 커밋을 모르면 「못 읽는다」(차단 아님)", ap and ok and why, why)
    finally:
        D.ensure_commit, D._mirror_git = saved


def test_task_targets_reads_the_whole_list() -> None:
    """[DOC] `#719` — `infer.task_targets` 가 레코드의 `target_files` 전부를 내고, 옛 레코드는 종전과 같다.
    [DOC] 두 호출 자리(`prescreen_nowork` 와 파견)가 이 함수를 쓰는지는 소스 문자열로 확인한다.
    """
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

    src = Path(I.__file__).read_text(encoding="utf-8")
    check("🔴 사전 훑기가 task_targets 를 쓴다", "task_targets(t)" in src)
    check("🔴 파견이 task_targets 를 쓴다", "task_targets(task)" in src)
    for line in ('want = [str(f) for f in (t.get("target_file"), t.get("header_file")) if f]',
                 'want = [str(f) for f in (task.get("target_file"), task.get("header_file")) if f]'):
        check("  종전 want 한 줄 조립이 남지 않았다", line not in src, line)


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
            calls.append((method, path, body))
            return {"ok": True}

        usage = {"lane": "", "input_tokens": 0, "output_tokens": 0,
                 "cost_known": False, "measured": False}
        with ExitStack() as stack:
            stack.enter_context(patch("master.work.twin_base.local_baseline", return_value={}))
            stack.enter_context(patch("master.work.wcommit.run", return_value=committed))
            stack.enter_context(patch("master.work.usage.record", return_value=usage))
            stack.enter_context(patch.object(I._MODE, "current", return_value=("codex", "test")))
            notice = stack.enter_context(patch.object(I, "_notify_blocked"))
            stack.enter_context(patch.object(I, "_log", side_effect=logs.append))
            result = I.commit_task(
                SimpleNamespace(usage_log=Path("/unused")), FakeFacts(),
                {"task_id": "isolated", "epoch": 7, "attempt_count": attempt,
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
                calls.append((method, path, body))
                return {"ok": True}
            with patch("master.work.twin_base.local_baseline", return_value=lambda path: None), \
                 patch.object(I._MODE, "current", return_value=("codex", "test")), \
                 patch.object(I, "_notify_blocked") as notice, \
                 patch("master.work.revise.embed") as embed:
                result = I.commit_task(
                    paths, FakeFacts(), {"task_id": "quota", "attempt_count": attempt},
                    work_id="quota-work", base=SUB_TIP, want=["a.py"], branch="quota", api=api,
                    ssh=_fake_shell(""), reader=lambda *a: "# [PSEUDO] fill\ndef f():\n    raise NotImplementedError\n",
                    runner_=lambda *a: (rc, raw))
            check("실제 Codex JSONL은 quota_exhausted 1회 신고",
                  len(calls) == 1 and calls[0][1].endswith("/submit-fail") and
                  calls[0][2].get("reason") == "quota_exhausted", str(calls))
            check("한도 소진은 일반 revise와 embed 제외",
                  not embed.called and calls[0][2].get("result") != RV.REVISE, str(calls))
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


def test_commit_layer2_usage_and_author() -> None:
    from master import layer2_verify as L2
    from master.work import usage as U
    from master.work.declarations import Declarations
    paths, root = tmp_paths()
    try:
        for author_lane in ("codex", "claude", "agy", "local:model"):
            paths.usage_log.unlink(missing_ok=True)
            q = FakeQueue([])
            called = []
            shell_calls = []

            def agy(prompt, **kwargs):
                called.append("agy")
                U.emit_cli("agy", None, rc=1)
                return None

            def claude(prompt, **kwargs):
                called.append("claude")
                U.emit_cli("claude", U.Usage(lane="claude", input_tokens=12,
                                             output_tokens=3), rc=0)
                return "VERDICT: APPROVE"

            def shell(f, cmd, t):
                shell_calls.append(cmd)
                return _fake_shell("void X::Go() { Do(); }\n")(f, cmd, t)

            def grounding(*args, **kwargs):
                check("층2 grounding 시작에 즉시 heartbeat", q.beats >= 1, str(q.beats))
                check("층2 기준 커밋·프로필 전달", args[1] == SUB_TIP and
                      kwargs["kind"] == "unreal" and kwargs["target_files"] == ["A.cpp"], str(kwargs))
                return Declarations(blocks=[("X", "X.h", "class X { void Go(); };")])

            L2.clear_cooldown()
            with patch("master.work.twin_base.local_baseline", return_value=lambda p: None), \
                 patch("master.projects.profile.load", return_value={"kind": "unreal"}), \
                 patch("master.work.declarations.from_commit", side_effect=grounding), \
                 patch.object(L2, "BACKENDS", [("agy", agy), ("claude", claude)]), \
                 patch.object(I._MODE, "current", return_value=("lane", "test")), \
                 patch("master.work.revise.embed") as embed:
                out = I.commit_task(paths, FakeFacts(), {"task_id": "l2", "attempt_count": 1},
                                    work_id="W1", base=SUB_TIP, want=["A.cpp"], branch="task/W1/l2",
                                    api=q, ssh=shell, reader=lambda f, p: "void X::Go() { Do(); }\n",
                                    runner_=lambda *a: (0, U.envelope("done", {"source": author_lane})))
            rows = [json.loads(s) for s in paths.usage_log.read_text().splitlines()]
            l2_rows = [r for r in rows if r["source"] == "layer2"]
            expected = ["claude"] if author_lane == "agy" else ["agy"] if author_lane == "claude" else ["agy", "claude"]
            check("실제 작성자 계열 제외·fallback", called == expected, f"{author_lane}: {called}")
            check("층2 호출별 usage·귀속", len(l2_rows) == len(expected) and all(
                r["task_id"] == "l2" and r["work_id"] == "W1" for r in l2_rows), str(rows))
            check("작성 사용량은 별도 한 줄", len(rows) == len(l2_rows) + 1, str(rows))
            check("실패 agy 사용량 미측정 보존", all(not r["measured"] for r in l2_rows
                if r["lane"] == "agy"), str(rows))
            if author_lane == "claude":
                check("자기 claude 검증 제외 뒤 backend 부재 commit/submit/revise 차단",
                      not out.ok and not q.submitted and not embed.called and
                      not any("git add" in c for c in shell_calls), out.summary)
            else:
                check("층2 통과 뒤에만 submit", out.ok and len(q.submitted) == 1 and
                      any("[층2] APPROVE" in n for n in out.notes), out.summary)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_commit_layer2_grounding_gate() -> None:
    from master.verdict import Verdict
    from master.work.declarations import Declarations
    paths, root = tmp_paths()
    try:
        for profile, decl, approved in (
                ({"kind": "code", "work_exts": [".py"]}, Declarations(
                    blocks=[("m", "m.py", "def f(): ...")]), True),
                ({}, Declarations(), False),
                ({"kind": "code", "work_exts": [".cpp"]}, Declarations(), False),
                ({"kind": "code", "work_exts": [".py"]}, Declarations(
                    blocks=[("m", "m.py", "def f(): ...")], missing=["absent.py"]), False)):
            q = FakeQueue([])
            with patch("master.work.twin_base.local_baseline", return_value=lambda p: None), \
                 patch("master.projects.profile.load", return_value=profile), \
                 patch("master.work.declarations.from_commit", return_value=decl) as gather, \
                 patch("master.layer2_verify.verify_files", return_value=Verdict(True, None)) as verify, \
                 patch.object(I._MODE, "current", return_value=("codex", "test")), \
                 patch("master.work.revise.embed") as embed:
                out = I.commit_task(paths, FakeFacts(), {"task_id": "py"},
                                    work_id="W1", base=SUB_TIP, want=["m.py"], branch="task/W1/py",
                                    api=q, ssh=_fake_shell("def f():\n    return 1\n"),
                                    reader=lambda f, p: "def f():\n    return 1\n",
                                    runner_=lambda *a: (0, "done"))
            check("Python 프로필·grounding 게이트", out.ok == approved and
                  bool(q.submitted) == approved and verify.called == approved, out.summary)
            if approved:
                check("Python 검증 prompt kind와 확장자 전달", verify.call_args.kwargs["kind"] == "code" and
                      gather.call_args.kwargs["work_exts"] == [".py"], str(verify.call_args))
            else:
                check("grounding 불가 시 코드 재작성 없음", not embed.called, out.summary)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_commit_layer2_base_files_and_judge_log() -> None:
    """`#757` — 층2 에 기준(골조) 원본을 싣고, 판정·생략을 일지에 한 줄씩 남긴다.

    [주의] 이음매는 `wcommit.run` 이다 — 대역이 `llm`(작성 계열 확정)과 `verifier` 를 직접
    부른다. 층1 도 `baseline` 을 부르므로 실 `wcommit` 로는 「원본 읽기 예외」를 층2 에만
    걸 수 없다. 실 백엔드는 부르지 않는다(`verify_files` 대역).
    """
    from master.verdict import Verdict
    from master.work import usage as U, wcommit
    from master.work.declarations import Declarations
    files = {"A.cpp": "void A::Go() { Do(); }\n", "B.cpp": "void B::Go() { Do(); }\n"}

    def raising(rel):
        if rel == "A.cpp":
            raise OSError("mirror gone")
        return None

    cases = (
        ("기준 원본 있음·신규 제외", lambda rel: {"A.cpp": "BASE-A"}.get(rel),
         {"kind": "unreal"}, [("A.cpp", "BASE-A")], "원본 1/2파일"),
        ("원본 읽기 예외는 빼고 기록", raising,
         {"kind": "unreal"}, [], "원본 0/2파일"),
        ("원본 없음", None, {"kind": "unreal"}, [], "원본 0/2파일"),
        ("프로필 미확정은 판정 생략", lambda rel: "X", {}, None, "profile_unavailable"),
        # #780: 생략 줄에 사유만이 아니라 **잘린 파일명**까지 남는다.
        ("잘린 grounding 은 파일명과 함께 생략", lambda rel: "X", {"kind": "unreal"}, None,
         "grounding_incomplete · grounding @ "),
    )
    cut = Declarations(blocks=[("big", "client/big.py", "TOOLS = [")],
                       truncated=["client/big.py"])
    paths, root = tmp_paths()
    try:
        for label, bl, prof, want_base, want_ratio in cases:
            q, logs, seen = FakeQueue([]), [], {}

            def fake_run(facts, task, **kw):
                kw["llm"](facts, task["task_id"], list(files))
                try:
                    seen["v"] = kw["verifier"](dict(files))
                except Exception as e:                       # noqa: BLE001
                    seen["exc"] = e
                return wcommit.Committed(task_id=task["task_id"], stage="층2",
                                         reason="test stop", want=list(files))

            with ExitStack() as stack:
                stack.enter_context(patch("master.work.twin_base.local_baseline", return_value=bl))
                stack.enter_context(patch("master.work.twin_base.commit_baseline", return_value=None))
                stack.enter_context(patch("master.work.wcommit.run", side_effect=fake_run))
                stack.enter_context(patch("master.projects.profile.load", return_value=prof))
                stack.enter_context(patch("master.work.declarations.from_commit", return_value=(
                    cut if want_ratio.startswith("grounding_incomplete") else Declarations(
                        blocks=[("X", "X.h", "class X { void Go(); };")]))))
                verify = stack.enter_context(patch(
                    "master.layer2_verify.verify_files",
                    return_value=Verdict(True, None, warnings=["backend=agy"])))
                stack.enter_context(patch.object(I._MODE, "current", return_value=("codex", "test")))
                stack.enter_context(patch.object(I, "_notify_blocked"))
                stack.enter_context(patch.object(I, "_log", side_effect=logs.append))
                I.commit_task(paths, FakeFacts(), {"task_id": "bf", "attempt_count": 1},
                              work_id="W1", base=SUB_TIP, want=list(files), branch="task/W1/bf",
                              api=q, runner_=lambda *a: (0, U.envelope("done", {"source": "codex"})))
            check(f"{label}: 검증기가 죽지 않는다", "exc" not in seen and "v" in seen, str(seen))
            l2 = [ln for ln in logs if ln.startswith("[layer2]")]
            if want_base is None:
                check(f"{label}: 층2 미호출", not verify.called)
                check(f"{label}: 판정 생략 한 줄", any(
                    f"bf 판정 생략 — {want_ratio}" in ln for ln in l2), str(l2))
                if want_ratio.startswith("grounding_incomplete"):
                    check(f"{label}: 잘린 파일명이 일지에", any(
                        "grounding truncated: client/big.py" in ln for ln in l2), str(l2))
                continue
            check(f"{label}: 기준 원본 전달", verify.called and
                  verify.call_args.kwargs.get("base_files") == want_base, str(verify.call_args))
            check(f"{label}: 선택 지휘자 재확인 전달", verify.call_args.kwargs.get(
                  "orchestrator") == "codex", str(verify.call_args))
            judge = [ln for ln in l2 if "bf 판정 APPROVE" in ln]
            check(f"{label}: 판정 한 줄(backend·작성·그라운딩·원본)", len(judge) == 1 and
                  "backend=agy" in judge[0] and "작성=codex" in judge[0] and
                  "그라운딩 " in judge[0] and want_ratio in judge[0], str(l2))
            if bl is raising:
                check(f"{label}: 예외 사유 기록", any(
                    "기준 원본을 못 읽었다 (A.cpp)" in ln and "OSError" in ln for ln in l2), str(l2))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _layer2_threads(tids, verify, *, from_commit=None):
    """`#818` 층2 이음매 — `test_commit_layer2_base_files_and_judge_log` 와 같은 대역.

    `wcommit.run` 대역이 `llm` 과 `verifier` 를 직접 부른다. 실 백엔드는 부르지 않는다.
    `verify(tid, n)` 은 그 스레드의 n번째(1부터) `verify_files` 호출이 할 일이다.
    돌려주는 것: seen(판정 또는 예외) · spans · beats · logs · calls(스레드별 verify 횟수) · fc(from_commit 대역).
    """
    import threading
    import time
    from master.work import usage as U, wcommit
    from master.work.declarations import Declarations

    files = {"A.cpp": "void A::Go() { Do(); }\n"}
    spans, beats, logs, seen, calls = {}, [], [], {}, {}
    mu = threading.Lock()

    class BeatQueue(FakeQueue):
        def __call__(self, method, path, payload=None, *, timeout=20):
            if path.endswith("/heartbeat"):
                with mu:
                    beats.append((path.split("/")[-2], time.monotonic()))
            return super().__call__(method, path, payload, timeout=timeout)

    def fake_verify(items, **kw):
        tid = threading.current_thread().name
        with mu:
            calls[tid] = calls.get(tid, 0) + 1
            n = calls[tid]
        t0 = time.monotonic()
        try:
            return verify(tid, n)
        finally:
            with mu:
                spans.setdefault(tid, []).append((t0, time.monotonic()))

    def fake_run(facts, task, **kw):
        tid = task["task_id"]
        kw["llm"](facts, tid, list(files))
        try:
            seen[tid] = kw["verifier"](dict(files))
        except Exception as e:                               # noqa: BLE001
            seen[tid] = e
        return wcommit.Committed(task_id=tid, stage="층2", reason="test stop", want=list(files))

    fc = MagicMock(return_value=Declarations(blocks=[("X", "X.h", "class X { void Go(); };")]))
    if from_commit is not None:
        fc.side_effect = from_commit
    orig_beater = R._Beater
    paths, root = tmp_paths()
    q = BeatQueue([])
    try:
        with ExitStack() as stack:
            stack.enter_context(patch("master.work.twin_base.local_baseline", return_value=None))
            stack.enter_context(patch("master.work.twin_base.commit_baseline", return_value=None))
            stack.enter_context(patch("master.work.wcommit.run", side_effect=fake_run))
            stack.enter_context(patch("master.projects.profile.load", return_value={"kind": "unreal"}))
            stack.enter_context(patch("master.work.declarations.from_commit", fc))
            stack.enter_context(patch("master.layer2_verify.verify_files", side_effect=fake_verify))
            stack.enter_context(patch.object(I._MODE, "current", return_value=("codex", "test")))
            stack.enter_context(patch.object(I, "_notify_blocked"))
            stack.enter_context(patch.object(I, "_log", side_effect=logs.append))
            # 하트비트 간격만 줄인다 — `_Beater` 의 기본 간격은 정의 때 묶이므로 생성자를 감싼다.
            stack.enter_context(patch.object(R, "_Beater", lambda beat: orig_beater(beat, interval=0.05)))

            def go(tid):
                I.commit_task(paths, FakeFacts(), {"task_id": tid, "attempt_count": 1},
                              work_id="W1", base=SUB_TIP, want=list(files), branch=f"task/W1/{tid}",
                              api=q, runner_=lambda *a: (0, U.envelope("done", {"source": "codex"})))
            ts = [threading.Thread(target=go, args=(t,), name=t) for t in tids]
            for t in ts:
                t.start()
            for t in ts:
                t.join(timeout=10)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return seen, spans, beats, logs, calls, fc


def test_layer2_runs_in_parallel_with_heartbeats() -> None:
    """🔴 `#818` — 층2 잠금을 걷었다(2026-10-12): 두 조각의 층2 가 **겹쳐 돈다**.

    잴 것 셋: ① `verify_files` 구간이 겹친다 ② 잠금 대기 줄이 없다 ③ 판정 중에도 하트비트가 나간다.
    """
    import time
    from master.verdict import Verdict

    HOLD = 0.8

    def verify(tid, n):
        time.sleep(HOLD)
        return Verdict(True, None, warnings=["backend=agy"])

    seen, spans, beats, logs, calls, _ = _layer2_threads(("s1", "s2"), verify)
    check("층2 병렬: 두 조각 모두 판정", all(isinstance(seen.get(t), Verdict) and seen[t].approved
          for t in ("s1", "s2")) and set(spans) == {"s1", "s2"}, f"{seen} {spans}")
    if set(spans) != {"s1", "s2"}:
        return
    (a0, a1), (b0, b1) = spans["s1"][0], spans["s2"][0]
    check("층2 병렬: verify_files 구간이 겹친다", a0 < b1 and b0 < a1, str(spans))
    check("층2 병렬: 잠금 대기 줄이 없다", not [ln for ln in logs if "잠금 대기" in ln], str(logs))
    check("층2 병렬: 재시도 없음(조각마다 1회)", calls == {"s1": 1, "s2": 1}, str(calls))
    for t in ("s1", "s2"):
        s0, s1_ = spans[t][0]
        during = [b for tt, b in beats if tt == t and s0 < b < s1_]
        check(f"층2 병렬: 판정 중에도 하트비트 ({t})", len(during) >= 3, f"{len(during)} beats")


def test_layer2_runtime_error_is_retried_once() -> None:
    """🔴 `#818` — `RuntimeError` 1차는 추적을 줄마다 남기고 **한 번** 다시 판정한다."""
    from master.verdict import Verdict

    def verify(tid, n):
        if n == 1:
            raise RuntimeError("dictionary changed size during iteration")
        return Verdict(True, None, warnings=["backend=agy"])

    seen, _, _, logs, calls, _ = _layer2_threads(("r1",), verify)
    v = seen.get("r1")
    check("층2 재시도: 두 번째 판정을 돌려준다", isinstance(v, Verdict) and v.approved, repr(v))
    check("층2 재시도: verify_files 정확히 2회", calls.get("r1") == 2, str(calls))
    retry = [ln for ln in logs if ln.startswith("[layer2] r1 층2 예외 — 1회 재시도 (#818): ")]
    check("층2 재시도: 재시도 한 줄(유형·사유)", len(retry) == 1 and
          "RuntimeError: dictionary changed size during iteration" in retry[0], str(logs))
    trace = [ln for ln in logs if ln.startswith("[layer2] r1 층2 예외 추적(1차): ")]
    check("층2 재시도: 1차 추적이 줄마다 남는다", len(trace) >= 2 and
          any("Traceback" in ln for ln in trace) and
          any("dictionary changed size" in ln for ln in trace), str(trace))


def test_layer2_runtime_error_twice_propagates() -> None:
    """🔴 `#818` — 재시도도 죽으면 예외가 그대로 나간다(`wcommit` 이 받는다)."""
    def verify(tid, n):
        raise RuntimeError(f"boom {n}")

    seen, _, _, logs, calls, _ = _layer2_threads(("r2",), verify)
    e = seen.get("r2")
    check("층2 재시도 실패: 예외가 전파된다", isinstance(e, RuntimeError) and str(e) == "boom 2", repr(e))
    check("층2 재시도 실패: verify_files 정확히 2회", calls.get("r2") == 2, str(calls))


def test_layer2_decl_error_is_not_retried() -> None:
    """🔴 `#818` — `DeclError` 는 결정적이라 재시도하지 않는다."""
    from master.work.declarations import DeclError

    seen, _, _, logs, calls, fc = _layer2_threads(("d1",), lambda tid, n: None,
                                                    from_commit=DeclError("x"))
    e = seen.get("d1")
    check("층2 DeclError: 그대로 전파", isinstance(e, DeclError), repr(e))
    check("층2 DeclError: from_commit 1회(재시도 없음)", fc.call_count == 1, str(fc.call_count))
    check("층2 DeclError: 재시도 줄 없음", not [ln for ln in logs if "1회 재시도" in ln], str(logs))


def test_layer2_other_error_is_not_retried() -> None:
    """🔴 `#818` — `RuntimeError` 가 아닌 예외는 즉시 나간다."""
    def verify(tid, n):
        raise ValueError("bad")

    seen, _, _, logs, calls, _ = _layer2_threads(("v1",), verify)
    e = seen.get("v1")
    check("층2 ValueError: 그대로 전파", isinstance(e, ValueError), repr(e))
    check("층2 ValueError: verify_files 1회", calls.get("v1") == 1, str(calls))
    check("층2 ValueError: 재시도 줄 없음", not [ln for ln in logs if "1회 재시도" in ln], str(logs))


# ── 🔴 `#809` 재시도 체크아웃 — 골조 기준과 체크아웃 커밋을 가른다 ─────────────────────

FEEDBACK_TIP = "3" * 40     # revise.embed 가 서브 브랜치에 얹은 피드백 커밋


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


def _run_retry(paths, q, *, sub_tip, merge_base=None, logs=None):
    """재시도 한 바퀴 — 서브 브랜치가 **이미 있고** tip 이 `sub_tip` 이다. 기록을 돌려준다."""
    from master.work import subbranch as SB
    from master.work import attempt as AT
    import master.work.twin_base as TB
    seen = {"checkout": [], "baseline": [], "reuse": [], "grounding": []}

    def create(paths, work_id, task_id, *, base_commit, remote="", logf=None, round_no=0):
        return SB.Created(task_id=task_id,
                          branch=SB.branch_names.durable_branch(work_id, task_id, round_no),
                          tip=sub_tip, existed=(sub_tip != base_commit),
                          created=(sub_tip == base_commit))

    def ssh(facts, cmd, timeout):
        if "rev-parse --abbrev-ref HEAD" in cmd:      # #871 복귀 명령(-B main origin/main)은 조각 체크아웃이 아니다
            return 0, "main"
        if "checkout -q -B" in cmd:
            want = cmd.split('checkout -q -B ')[1].split()[1].strip('"')
            seen["checkout"].append(want)
            return 0, want
        if "git commit" in cmd:
            return 0, WORKER_HEAD
        return 0, ""

    class _Base:
        commit = SUB_TIP

    orig_reusable = I.reusable

    def reusable(p, tid, *, base_commit, work_id=""):
        seen["reuse"].append(base_commit)
        return orig_reusable(p, tid, base_commit=base_commit, work_id=work_id)

    def from_commit(p, commit, **kw):
        from master.work.declarations import Declarations
        seen["grounding"].append(commit)
        return Declarations(blocks=[("X", "X.h", "class X { void Go(); };")])

    def baseline(p, b):
        seen["baseline"].append(b)
        return None

    saved = (SB.create, TB.local_baseline, TB.resolve, I.reusable, I._log)
    SB.create, TB.local_baseline, TB.resolve = create, baseline, (lambda p, w: _Base())
    I.reusable = reusable
    if logs is not None:
        I._log = logs.append
    try:
        from master.verdict import Verdict
        with patch("master.projects.profile.load", return_value={"kind": "unreal"}), \
             patch("master.work.declarations.from_commit", side_effect=from_commit), \
             patch.object(TB, "commit_baseline", side_effect=lambda p, b: baseline(p, b)), \
             patch.object(AT, "has_commit", return_value=True), \
             patch.object(AT, "_git", side_effect=_fake_git(merge_base=merge_base)), \
             patch("master.layer2_verify.verify_files", return_value=Verdict(True, None)):
            hand = I.run_many(paths, limit=4, facts=[FakeFacts()], api=q,
                              clean=lambda f: Clean(), parallel=False, work_id="W1",
                              runner_=_counting_runner("RESULT: DONE", None), ssh=ssh,
                              reader=lambda f, p: "void X::Go() { Do(); }\n")
    finally:
        SB.create, TB.local_baseline, TB.resolve, I.reusable, I._log = saved
    return hand, seen


def test_retry_checks_out_the_feedback_tip() -> None:
    """🔴 `#809` 실측 2026-10-11 — 재시도 워커가 피드백 없는 골조를 읽었다."""
    for label, tip, mb, want_co in (
            ("첫 시도", SUB_TIP, None, SUB_TIP),
            ("재시도", FEEDBACK_TIP, None, FEEDBACK_TIP),
            ("후손 아님", FEEDBACK_TIP, "4" * 40, SUB_TIP)):
        paths, root = tmp_paths()
        logs: list = []
        try:
            q = FakeQueue([_t("t1", epoch=1, round=1)])
            hand, seen = _run_retry(paths, q, sub_tip=tip, merge_base=mb, logs=logs)
            check(f"#809 {label}: 워커 체크아웃 커밋", seen["checkout"] == [want_co],
                  str(seen["checkout"]))
            check(f"#809 {label}: 커밋·제출까지 간다", len(q.submitted) == 1,
                  f"{q.submitted} · {hand.summary()}")
            check(f"#809 {label}: 동결 원본은 골조 기준", seen["baseline"]
                  and set(seen["baseline"]) == {SUB_TIP}, str(seen["baseline"]))
            check(f"#809 {label}: 재사용 키는 골조 기준", seen["reuse"] == [SUB_TIP],
                  str(seen["reuse"]))
            check(f"#809 {label}: grounding 은 골조 기준", seen["grounding"] == [SUB_TIP],
                  str(seen["grounding"]))
            rs = hand.ordered()
            check(f"#809 {label}: Response.base_commit 은 골조 기준",
                  len(rs) == 1 and rs[0].base_commit == SUB_TIP,
                  str([r.base_commit for r in rs]))
            if label == "후손 아님":
                check("#809 후손 아님: 물러난 사유 로그", any(
                    "[subbranch] t1 체크아웃은 골조 기준" in ln and "후손이 아니다" in ln
                    for ln in logs), str([ln for ln in logs if "subbranch" in ln]))
        finally:
            shutil.rmtree(root, ignore_errors=True)


def test_lane_policy_metadata_and_bypasses() -> None:
    """#840: 실제 chain→infer→submit, 외부 호출·워커 파일쓰기는 주입한다."""
    from master.work import lanes as LN, wcommit
    from master.work import revise as RV

    for case in ("local", "cloud", "mixed", "write", "skeleton", "codex", "claude", "facts"):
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
            rc, text = llm(facts, task["task_id"], ["a.py"])
            if rc:
                return wcommit.Committed(task_id=task["task_id"], stage=wcommit.STAGE_LLM, reason=text)
            if case == "facts":
                return wcommit.Committed(task_id=task["task_id"], stage="층2",
                                         reason="facts failure: usage limit reached",
                                         layer2_findings=["invented symbol"])
            return wcommit.Committed(task_id=task["task_id"], branch="task/W1/local",
                                     head=WORKER_HEAD, files=files, want=["a.py"])

        try:
            with ExitStack() as stack:
                stack.enter_context(patch("master.work.twin_base.local_baseline", return_value={}))
                stack.enter_context(patch("master.work.usage.record", return_value={}))
                stack.enter_context(patch("master.work.wcommit.run", side_effect=commit))
                stack.enter_context(patch.object(I, "_skeleton_at", return_value={} if case == "skeleton" else skel))
                stack.enter_context(patch.object(I._MODE, "current", return_value=(case if case in
                    ("codex", "claude") else "lane", "test")))
                stack.enter_context(patch.object(LN, "run_one", side_effect=run_one))
                writer = stack.enter_context(patch.object(LN, "write_back", return_value=["disk error"]
                                                          if case == "write" else []))
                worker = stack.enter_context(patch.object(R, "run_worker", return_value=(0, "done")))
                mark = stack.enter_context(patch("master.work.revalidation.mark"))
                note = stack.enter_context(patch("master.redmine.update_issue"))
                embed = stack.enter_context(patch("master.work.revise.embed"))
                stack.enter_context(patch.object(I, "_log"))
                result = I.commit_task(paths, FakeFacts(), {
                    "task_id": "local-task", "round": 2, "epoch": 7,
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
                      metadata["round"] == 2 and metadata["files"] == files and
                      metadata["skeleton"] == skel and "Files to implement:" in metadata["prompt"])
                check("#840 self_check 표지·출처 제출", len(submits) == 1 and
                      submits[0]["self_check"]["needs_revalidation"] is True and
                      submits[0]["self_check"]["fingerprint"] == saved["fingerprint"])
                check("#840 이슈에 표지·model·provenance 기록", note.call_count == 1 and
                      all(s in note.call_args.kwargs["notes"] for s in
                          ("needs_revalidation", "qwen2.5-coder:14b", "provenance")))
                check("#840 응답에도 표지 보존", any("needs_revalidation=true" in n for n in result.notes))
            elif case in ("mixed", "write", "skeleton", "facts"):
                check(f"#840 {case} 제출 없음", not submits and len(failures) == 1, str(calls))
                check(f"#840 {case} quota release 아님", failures[0].get("reason") != "quota_exhausted")
                check(f"#840 {case} local기록·코드재작성 없음", not mark.called and not embed.called)
                if case == "skeleton":
                    check("#840 골조실패 Claude우회 없음", not worker.called and not seen)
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


def run_fact_failure_attempts(*, layer2_failure: str = "", attempts: int = 3, logs=None):
    """#840 ② — 실제 commit_task 를 재시도마다 다시 부르고, 큐가 하듯 detail 앞 600자를
    `last_feedback` 으로 다음 시도에 싣는다. 외부 호출·디스크·git 은 주입이다(LLM 0)."""
    from master.work import lanes as LN, wcommit
    rounds = []
    last_fb = ""
    files = {"a.py": "# [DOC] fill\ndef f():\n    return 1\n"}
    skel = {"a.py": "# [DOC] fill\ndef f():\n    # [PSEUDO] body\n    raise NotImplementedError\n"}
    for attempt in range(1, attempts + 1):
        paths, root = tmp_paths()
        paths.root = root
        calls, seen = [], []

        def api(method, path, body=None):
            calls.append((method, path, body))
            return {"work": {"redmine_issue_id": 840}} if method == "GET" else {"ok": True}

        def run_one(skeleton, lane, **kw):
            seen.append(lane)
            return LN.LaneRun(lane=lane, ok=True, files=files)

        def commit(facts, task, *, llm, **kw):
            rc, text = llm(facts, task["task_id"], ["a.py"])
            if rc:
                return wcommit.Committed(task_id=task["task_id"], stage=wcommit.STAGE_LLM, reason=text)
            return wcommit.Committed(task_id=task["task_id"], stage="층2",
                                     reason="층2 이 막았다 — invented symbol",
                                     layer2_findings=["invented symbol"], layer2_failure=layer2_failure)
        try:
            with ExitStack() as stack:
                stack.enter_context(patch("master.work.twin_base.local_baseline", return_value={}))
                stack.enter_context(patch("master.work.usage.record", return_value={}))
                stack.enter_context(patch("master.work.wcommit.run", side_effect=commit))
                stack.enter_context(patch.object(I, "_skeleton_at", return_value=skel))
                stack.enter_context(patch.object(I._MODE, "current", return_value=("lane", "test")))
                stack.enter_context(patch.object(LN, "run_one", side_effect=run_one))
                stack.enter_context(patch.object(LN, "write_back", return_value=[]))
                stack.enter_context(patch("master.work.revalidation.mark"))
                stack.enter_context(patch("master.redmine.update_issue"))
                stack.enter_context(patch("master.work.revise.embed",
                                          return_value=SimpleNamespace(ok=True, head="f" * 40,
                                                                       branch="task/W1/r1/t", error="")))
                stack.enter_context(patch.object(I, "_notify_blocked"))
                stack.enter_context(patch.object(I, "_log", side_effect=(logs.append if logs is not None
                                                                         else (lambda m: None))))
                I.commit_task(paths, FakeFacts(), {
                    "task_id": "t", "round": 1, "epoch": 7, "attempt_count": attempt,
                    "last_feedback": last_fb}, work_id="W1", base=SUB_TIP,
                    want=["a.py"], branch="task/W1/r1/t", api=api)
        finally:
            shutil.rmtree(root, ignore_errors=True)
        fail = next(body for _, path, body in calls if path.endswith("/submit-fail"))
        last_fb = str(fail.get("detail") or fail.get("reason"))[:600]   # 큐 logic_lifecycle 와 같은 절단
        rounds.append(dict(seen=list(seen), result=fail.get("result"), reason=fail.get("reason"),
                           feedback=last_fb))
    return rounds


def test_fact_failure_moves_to_next_cloud_840_2() -> None:
    """#840 ② — 층2 사실 실패는 다른 클라우드로만, 모두 지면 로컬 없이 즉시 실패."""
    r = run_fact_failure_attempts()
    check("②-1 1회차 agy", r[0]["seen"] == ["agy"], str(r[0]))
    check("②-1 1회차 재시도로 · 표지 agy:facts", r[0]["result"] == "revise"
          and "[lane-fail:agy:facts]" in r[0]["feedback"], r[0]["feedback"][:200])
    check("②-2 2회차는 agy 를 빼고 codex", r[1]["seen"] == ["codex"], str(r[1]))
    check("②-2 표지 누적 agy·codex", "[lane-fail:agy:facts,codex:facts]" in r[1]["feedback"],
          r[1]["feedback"][:200])
    check("②-3 3회차는 아무 모델도 안 부른다(claude·로컬 닫힘)", r[2]["seen"] == [], str(r[2]))
    check("②-3 재시도 아님·한도 반납 아님(즉시 실패)", r[2]["result"] != "revise"
          and r[2]["reason"] != "quota_exhausted", str(r[2]))
    # 층2 검증 불가는 작성자 탓이 아니다 — 클라우드를 빼지 않는다
    r = run_fact_failure_attempts(layer2_failure="verifier_exception", attempts=2)
    check("②-4 층2 검증 불가는 표지 없음", "[lane-fail:" not in r[0]["feedback"], r[0]["feedback"][:200])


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
               test_fact_failure_moves_to_next_cloud_840_2,
               test_codex_jsonl_quota_reaches_submit_fail,
               test_commit_task_failure_notices_match_disposition,
               test_auth_notice_content,
               test_task_targets_reads_the_whole_list,
               test_py_skeleton_gate_blocks_before_the_claim,
               test_py_skeleton_gate_unreadable_is_not_a_block,
               test_py_skeleton_gate_net_after_claim,
               test_python_skeleton_gate_reads_the_base_commit,
               test_no_target_list_is_blocked_not_passed,
               test_marker_and_file_must_both_hold,
               test_missing_file_is_not_partial_success,
               test_out_of_scope_path_blocks, test_fence_residue_blocks,
               test_blocked_reason_survives,
               test_marker_does_not_demand_branch_or_commit,
               test_markers_inside_the_response_file_are_stripped_and_reported,
               test_eof_newline_is_normalized_to_one,
               test_count_mismatch_is_warned_not_failed,
               test_infer_task_delivers_reads_and_judges,
               test_ssh_failure_does_not_pass_a_done,
               test_unreadable_response_is_not_absent,
               test_windows_response_path_uses_backslash,
               test_instruction_is_ascii_and_names_the_skill,
               test_spool_round_trip, test_failure_is_spooled_too,
               test_same_base_commit_is_reused_other_is_not,
               test_run_many_takes_several_and_orders_them,
               test_committed_piece_is_verified_so_the_requester_gets_told,
               test_piece_without_pseudo_is_not_dispatched_at_all,
               test_nowork_is_screened_before_the_claim_not_after,
               test_prescreen_failure_does_not_block_dispatch,
               test_unreadable_skeleton_still_dispatches,
               test_dependents_of_a_failure_are_not_dispatched,
               test_no_worker_means_no_claim,
               test_login_failure_moves_to_another_worker, test_logged_out_worker_is_not_picked,
               test_worker_that_never_asked_gets_a_turn,
               test_parallel_is_the_default, test_serial_only_when_asked,
               test_parallel_uses_both_workers, test_limit_is_respected,
               test_handoff_states_that_nobody_applies_yet,
               test_reuse_avoids_paying_twice, test_commit_layer2_usage_and_author,
               test_commit_layer2_grounding_gate,
               test_commit_layer2_base_files_and_judge_log,
               test_layer2_runs_in_parallel_with_heartbeats,
               test_layer2_runtime_error_is_retried_once,
               test_layer2_runtime_error_twice_propagates,
               test_layer2_decl_error_is_not_retried,
               test_layer2_other_error_is_not_retried,
               test_checkout_commit_unit, test_retry_checks_out_the_feedback_tip):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_infer: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
