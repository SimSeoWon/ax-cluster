"""자동 파견의 판정 — `needs_integration` (신설 2026-09-02).

[중요] **이 모듈에 테스트가 하나도 없었다.** 2026-08-29~31 이틀을 태운 곳이고(파견이 걸렸는지
찍지 않아 침묵이 배선 사망과 구별되지 않았다), 정본 ⑸ 로 `submitted` 의 **뜻이 바뀌는**
자리라 판정을 고정한다.

여기서 지키는 계약:

    ① `submitted` = **워커가 커밋했다** → 통합이 아니라 **⑺ 사람 승인 대기**
    ② [중요] **사유 문구가 거짓말을 하지 않는다** — 종전 문구는 통합이 손댄 적 없는데
       *"이미 통합이 손을 댔다"* 였다. 그 종류의 오문구가 이틀을 태웠다
    ③ 보류·pending·응답 결손은 각각 **다른 사유**로 멈춘다 (뭉치면 원인이 흐려진다)

`python3 master/test_autodispatch.py`
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.work import autodispatch as A                        # noqa: E402

PASS = FAIL = 0
WORK = "20260902_0035_ns_1_ea254ff3"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class _Paths:
    def __init__(self, root: Path):
        self.name = "T"
        self.root = root
        self.responses = root / "responses"


def _api(tasks, *, merge_status="in_progress"):
    def call(method, path, payload=None, *, timeout=20):
        if path.endswith(f"/works/{WORK}"):
            return {"work": {"merge_status": merge_status}, "tasks": tasks}
        raise AssertionError(f"예상 밖 호출: {method} {path}")
    return call


def _spool(paths: _Paths, work_id: str, statuses):
    """스풀에 응답 레코드를 놓는다 — `needs_integration` 이 실물로 센다."""
    from master.work.infer import spool_dir
    d = spool_dir(paths, work_id)
    d.mkdir(parents=True, exist_ok=True)
    for i, st in enumerate(statuses):
        (d / f"t{i}.json").write_text(
            json.dumps({"task_id": f"t{i}", "status": st}, ensure_ascii=False),
            encoding="utf-8")


def _no_hold():
    orig = A.hold_active
    A.hold_active = lambda: (False, "")
    return orig


def test_submitted_means_worker_committed():
    """🔴 정본 ⑸ — `submitted` 는 **워커가 커밋한 것**이고 다음은 ⑺ 사람 승인이다."""
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            tasks = [{"task_id": "t0", "status": "submitted"},
                     {"task_id": "t1", "status": "submitted"}]
            need, why = A.needs_integration(p, WORK, api=_api(tasks))
            check("통합을 자동으로 걸지 않는다", not need, why)
            check("[중요] **사유가 ⑺ 사람 승인을 가리킨다**", "사람 승인" in why, why)
            check("[중요] **「통합이 손을 댔다」로 거짓말하지 않는다**",
                  "통합이 손을 댔다" not in why, why)
            check("  몇 건인지 센다", "2/2" in why, why)
    finally:
        A.hold_active = orig


def test_failed_is_its_own_reason():
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            tasks = [{"task_id": "t0", "status": "failed"}]
            need, why = A.needs_integration(p, WORK, api=_api(tasks))
            check("실패는 멈춘다", not need, why)
            check("[중요] 실패와 완료를 **다른 사유**로 구분한다",
                  "실패" in why and "사람 승인" not in why, why)
    finally:
        A.hold_active = orig


def test_pending_blocks_first():
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            tasks = [{"task_id": "t0", "status": "pending"},
                     {"task_id": "t1", "status": "claimed"}]
            need, why = A.needs_integration(p, WORK, api=_api(tasks))
            check("pending 이 있으면 파견이 먼저다", not need and "파견할 조각" in why, why)
    finally:
        A.hold_active = orig


def test_needs_revision_is_dispatchable():
    """🔴 **`needs_revision` 도 파견 대상이다** (실측 2026-09-09 라이브 · 결함 ③).

    `#388` 이 만든 상태를 파견 게이트가 몰라서, 재시도로 돌려보낸 조각을 아무도 다시
    안 집었다. work 은 terminal 3/4 에서 멈췄고 `.33` 은 **끝을 영영 못 들었다.**
    유닛 39/39 가 통과한 채 라이브에서만 드러난 결함이라 여기 못을 박는다.
    """
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            # ⓐ 파견 게이트 — 남은 것이 `needs_revision` 뿐이어도 파견한다
            tasks = [{"task_id": "t0", "status": "verified"},
                     {"task_id": "t1", "status": "needs_revision"}]
            import master.work.twin_base as TB
            saved = TB.resolve

            class _Base:
                checked, exists, commit, branch, error = True, True, "abc1234def", "task/W/base", ""

            TB.resolve = lambda paths, w: _Base()
            try:
                ok, why = A.should_dispatch(p, WORK, api=_api(tasks))
                check("🔴 needs_revision 만 남아도 파견한다 (막히면 work 이 멈춘다)",
                      ok and "파견 대상 1건" in why, f"{ok} {why}")
            finally:
                TB.resolve = saved
            # ⓑ 통합 판정 — 재시도가 남았으면 통합이 아니라 파견이 먼저다
            need, why2 = A.needs_integration(p, WORK, api=_api(tasks))
            check("  통합보다 파견이 먼저다", not need and "파견할 조각" in why2, why2)
            # ⓒ 후보 풀과 같은 기준을 쓴다 (`logic_claim` 과 갈라지면 조각이 낀다)
            from master.task_queue import logic_claim as LC
            src = Path(LC.__file__).read_text(encoding="utf-8")
            check("  후보 풀도 두 상태를 본다",
                  '"pending", "needs_revision"' in src, "logic_claim 후보 풀이 갈라졌다")
    finally:
        A.hold_active = orig


def test_claimed_with_full_spool_integrates():
    """[주의] 옛 경로(⑸ 전)도 여전히 성립해야 한다 — `claimed` + 스풀 전량."""
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            tasks = [{"task_id": "t0", "status": "claimed"},
                     {"task_id": "t1", "status": "claimed"}]
            _spool(p, WORK, ["DONE", "DONE"])
            need, why = A.needs_integration(p, WORK, api=_api(tasks))
            check("응답이 조각 수만큼 오면 통합한다", need, why)
            check("  통과 수를 문장에 싣는다", "통과 2" in why, why)
    finally:
        A.hold_active = orig


def test_partial_spool_waits():
    """[중요] `pending 0` 은 「추론 완료」가 아니다 (실측 2026-09-01 01:03)."""
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            tasks = [{"task_id": "t0", "status": "claimed"},
                     {"task_id": "t1", "status": "claimed"}]
            _spool(p, WORK, ["DONE"])          # 1/2 만 왔다
            need, why = A.needs_integration(p, WORK, api=_api(tasks))
            check("[중요] 덜 끝났으면 기다린다 (전량 재적용 방지)",
                  not need and "1/2" in why, why)
    finally:
        A.hold_active = orig


def test_all_failed_spool_has_nothing_to_apply():
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            tasks = [{"task_id": "t0", "status": "claimed"}]
            _spool(p, WORK, ["BLOCKED"])
            need, why = A.needs_integration(p, WORK, api=_api(tasks))
            check("[중요] 실패 응답을 「완료」로 세지 않는다",
                  not need and "통과한 응답이 0건" in why, why)
    finally:
        A.hold_active = orig


def test_hold_blocks_integration_too():
    """[중요] 세션 한도 보류는 통합에도 걸린다 — 층2 도 같은 `claude` 를 쓴다."""
    orig = A.hold_active
    A.hold_active = lambda: (True, "세션 한도 — 03:40 까지 보류")
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            need, why = A.needs_integration(p, WORK, api=_api([]))
            check("보류면 멈춘다", not need and "보류" in why, why)
    finally:
        A.hold_active = orig


def test_merge_status_gate():
    orig = _no_hold()
    try:
        with tempfile.TemporaryDirectory() as td:
            p = _Paths(Path(td))
            need, why = A.needs_integration(
                p, WORK, api=_api([{"task_id": "t0", "status": "claimed"}],
                                  merge_status="ready_for_review"))
            check("이미 검수 대기면 통합하지 않는다",
                  not need and "merge_status" in why, why)
    finally:
        A.hold_active = orig


def test_dispatch_reason_is_written_where_the_requester_can_read_it() -> None:
    """🔴 **요청자가 「왜 안 걸렸나」를 볼 수 있어야 한다** (사용자 2026-09-05 · `.33` 보고).

    `.33` → 마스터 SSH 가 없어 그쪽은 `journalctl` 을 못 본다. 실측 2026-09-05: 라운드 2
    조각이 10분간 pending 이었고(원인은 「골조 push 가 등재보다 먼저라 트리거가 거절됐다」)
    `.33` 은 *"아무도 안 집는다"* 까지만 알고 사람에게 물었다. 큐가 말하면 된다.
    """
    from master.work import autodispatch as AD
    seen: list = []

    def api(method, path, payload=None, **kw):
        seen.append((method, path, payload))
        if method == "GET":
            return {"work": {"work_id": "w1", "merge_status": "ready_for_review"},
                    "tasks": []}
        return {"ok": True}

    AD.dispatch(None, "w1", api=api)
    patches = [p for m, path, p in seen if m == "PATCH"]
    check("🔴 사유가 큐에 적힌다", any("dispatch_note" in (p or {}) for p in patches),
          str(patches))
    note = next((p["dispatch_note"] for p in patches if "dispatch_note" in (p or {})), "")
    check("  거절 사유가 그대로 실린다", "진행 중인 work 만 민다" in note, note)
    check("  걸렸는지 아닌지를 앞에 말한다", note.startswith("안 걸림"), note)


def test_drain_resolves_hook_trigger_by_project_id() -> None:
    """`#785` 갈래 C — 훅은 이름을 몰라 `project_id` 만 싣는다. 드레인이 이름으로 푼다.

    🔴 못 푸는 `project_id` 는 **크게 찍고 격리**한다 — 조용히 버리지 않는다.
    """
    import contextlib
    import io

    class _Reg:
        def find_by_project_id(self, pid):
            return {"sim/modularstage": "ModularStage"}.get(pid.casefold(), "")

    calls: list = []

    def fake_dispatch(paths, wid, *, api=None, **kw):
        calls.append((paths, wid))
        return {"dispatched": True}

    with tempfile.TemporaryDirectory() as td:
        old = A.TRIGGER_DIR
        A.TRIGGER_DIR = Path(td)
        try:
            (Path(td) / "W1.json").write_text(json.dumps(
                {"work_id": "W1", "project_id": "Sim/ModularStage",
                 "ref": "refs/heads/task/W1/base", "source": "hook"}), encoding="utf-8")
            (Path(td) / "W2.json").write_text(json.dumps(
                {"work_id": "W2", "project_id": "Sim/Nobody",
                 "ref": "refs/heads/task/W2/base", "source": "hook"}), encoding="utf-8")
            # 소비자 경로(이름 실림)는 레지스트리 없이 그대로 간다
            A.note_trigger("W3", "Kimodo", "refs/heads/task/W3/base")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                r = A.drain(api=lambda *a, **k: {}, registry=_Reg(),
                            resolver=lambda name: f"paths:{name}",
                            dispatch_fn=fake_dispatch)
            log = buf.getvalue()
            left = sorted(p.name for p in Path(td).iterdir())
        finally:
            A.TRIGGER_DIR = old

    check("project_id 트리거가 등록 이름으로 풀려 파견된다",
          ("paths:ModularStage", "W1") in calls, str(calls))
    check("  이름이 실린 트리거도 그대로 간다", ("paths:Kimodo", "W3") in calls, str(calls))
    check("  🔴 못 푼 것은 파견하지 않는다",
          not any(w == "W2" for _, w in calls), str(calls))
    check("  🔴 못 푼 것은 크게 찍힌다",
          "[중요]" in log and "Sim/Nobody" in log and "W2" in log, log)
    check("  🔴 못 푼 것은 격리(.bad)로 증거가 남는다", "W2.json.bad" in left, str(left))
    check("  소비된 트리거는 지워진다", "W1.json" not in left and "W3.json" not in left,
          str(left))
    check("  집계 — 트리거 2 · 파견 2", r["triggers"] == 2 and r["dispatched"] == 2, str(r))


def test_login_notice_once_1435() -> None:
    """`#1435` — 로그인된 워커가 없으면 일감에 한 번만 알리고, 맡길 수 있게 되면 다시 알릴 수 있다."""
    from types import SimpleNamespace

    said, answer = [], ["레드마인 #7 갱신"]

    def update_issue(issue, *, notes):
        said.append((issue, notes))
        return answer[0]

    rm = SimpleNamespace(update_issue=update_issue)
    stuck = SimpleNamespace(workers=0, logged_out=[("w1", "로그인 필요")])
    old = A.LOCK_DIR
    with tempfile.TemporaryDirectory() as td:
        A.LOCK_DIR = Path(td)
        try:
            answer[0] = "[주의] 못 적었다"
            A._login_notice("W1", stuck, {"redmine_issue_id": 7}, redmine=rm)
            answer[0] = "레드마인 #7 갱신"
            for _ in range(3):
                A._login_notice("W1", stuck, {"redmine_issue_id": 7}, redmine=rm)
            check("못 적었으면 다시 적고, 적은 뒤에는 되풀이하지 않는다", len(said) == 2, str(len(said)))
            check("  어느 워커에서 무엇을 할지 적는다", said[-1][0] == 7 and "w1" in said[-1][1]
                  and "claude auth login" in said[-1][1], str(said[-1]))
            busy = SimpleNamespace(workers=0, logged_out=[])
            A._login_notice("W1", busy, {"redmine_issue_id": 7}, redmine=rm)
            A._login_notice("W1", stuck, {"redmine_issue_id": 7}, redmine=rm)
            check("  다른 이유로 못 맡긴 것은 알림을 새로 만들지 않는다", len(said) == 2, str(len(said)))
            A._login_notice("W1", SimpleNamespace(workers=1, logged_out=[]), {"redmine_issue_id": 7}, redmine=rm)
            A._login_notice("W1", stuck, {"redmine_issue_id": 7}, redmine=rm)
            check("  다시 맡긴 뒤 또 막히면 새로 알린다", len(said) == 3, str(len(said)))
            A._login_notice("W2", stuck, {}, redmine=rm)
            check("  일감 번호가 없으면 적지 않는다", len(said) == 3, str(len(said)))
        finally:
            A.LOCK_DIR = old


def main() -> int:
    for fn in (test_dispatch_reason_is_written_where_the_requester_can_read_it,test_submitted_means_worker_committed, test_failed_is_its_own_reason,
               test_pending_blocks_first, test_needs_revision_is_dispatchable,
               test_claimed_with_full_spool_integrates,
               test_partial_spool_waits, test_all_failed_spool_has_nothing_to_apply,
               test_hold_blocks_integration_too, test_merge_status_gate,
               test_drain_resolves_hook_trigger_by_project_id, test_login_notice_once_1435):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_autodispatch: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
