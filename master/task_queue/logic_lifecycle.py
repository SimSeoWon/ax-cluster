"""task_queue logic 분리 (2026-07-18) — submit/verify/cancel 라이프사이클 (facade = logic.py).

verify_task/submit_fail 종결 시 logic_cleanup 의 auto-cleanup 클러스터를 호출한다
(단방향 — cleanup 은 lifecycle 을 역참조하지 않음).
"""
import json
import re
from typing import Optional
from .models import (
    _VERIFY_RESULT_TO_STATUS
)
from .persistence import (
    TaskIndex, _tq_log, _now_iso, _read_md, _git_commit_tasks
)
from .logic_persist import (
    _save_task, _save_work, _update_index_md, _count_terminal_in_work, completed_work_status
)
from .logic_claim import _mark_worker_quota_blocked
from .logic_cleanup import _auto_cleanup_work_async, _notify_piece_failed_async

# 태스크를 끝내지 않고 대기로 돌리는 사유 → 기록에 쓰는 이름. 그 워커는 이 태스크를 5시간 못 집는다.
RELEASE_REASONS = {"quota_exhausted": "quota", "auth_failed": "auth"}


def _flip_if_all_terminal(idx: TaskIndex, wid: str, *, why: str) -> bool:
    """All terminal: success awaits review, failed/cancelled rounds end (#701). Lock held.

    🔴 [중요] `#332` — **이 전이가 `cancel` 경로에 없었다.** 그래서 마지막으로 상태가 바뀌는
    조각이 취소분이면 work 이 `in_progress` 로 영원히 남고, 여기에 달린 완료 공지(⑹)가
    **성공했는데도 안 나간다.** 실측 2026-09-04 21:34: 조각 4 중 2가 `[PSEUDO]` 0이라
    파견되지 않았는데 종결 기록이 막혀 `terminal 2/4` 로 멈췄고 `.33` 은 끝을 몰랐다.

    [주의] 종전에는 같은 블록이 `verify_task`·`submit_fail` 에 **복제**돼 있었다. 복제였기
    때문에 세 번째 경로(cancel)를 만들 때 빠뜨렸다 — 그래서 지운다.

    돌려주는 값은 *"뒤집었다"* 이고, 호출자는 그때만 `_auto_cleanup_work_async` 를 부른다.
    """
    wmeta = idx.works.get(wid)
    if not wmeta:
        return False
    status = completed_work_status(idx, wid)
    if not status or wmeta.get("merge_status") not in ("in_progress", "ready_for_review"):
        return False
    if wmeta.get("merge_status") == status:
        return False
    wmeta["merge_status"] = status
    # `#891` — 공지 대기 표시를 **전이와 같은 저장**에 남긴다. 공지는 daemon 스레드라 큐가
    #    그 사이에 끝나면 사라지고, 전이는 이미 저장돼 기동 복구가 다시 뒤집을 것이 없다.
    #    공지가 성공하면 `_record_notification_outcome` 이 지우고, 남아 있으면 기동 복구가 다시 공지한다.
    wmeta["notice_pending"] = int(wmeta.get("round", 1) or 1)
    if status in ("rejected", "cancelled"):
        wmeta["terminal_at"] = _now_iso()
        wmeta["terminal_reason"] = "조각 실행 실패" if status == "rejected" else "조각 취소"
    v = int(wmeta.get("verified", 0))
    f = int(wmeta.get("total", 0)) - v
    _tq_log(f"[work-ready] {wid} all tasks done ({why}) → {status} "
            f"(verified={v}, 나머지={f})", idx.root)
    _save_work(idx, wid)
    return True


def _is_stale_epoch(submit_epoch: Optional[int], current_epoch: int) -> bool:
    """Plan v5 C.2 fencing 판정 (순수) — submit 의 epoch 이 현재보다 낮으면 stale(zombie).

    submit_epoch is None → 구 워커(epoch 미전송) 하위호환, 게이트 통과(거부 안 함).
    """
    if submit_epoch is None:
        return False
    return int(submit_epoch) < int(current_epoch)


def _identity_gate(t: dict, worker_id: Optional[str], what: str) -> Optional[dict]:
    """고지자가 **그 태스크의 현재 소유자**인가 (`#318` 완료 조건 1·2).

    [중요] 종전에는 이 판정이 아예 없었고, 코드 주석이 근거를 밝혔다 —
    *"notify 게이트의 권위 판정 (2-tier 구조가 push 충돌은 이미 차단)"*. **구조에 기댄** 것이고,
    그 전제는 프로젝트 1개·워커 1대일 때만 성립했다(`#251` 이 잠금에서 발견한 것과 같은 부류).

    🔴 [주의] **아래 근거의 전제가 죽었다** (`#404`, 2026-09-12). *"상주 claimer 는 `#320` 으로
    철거됐다"* 를 근거로 하위호환 예외를 안 뒀는데, **상주가 돌아왔다**(`worker_daemon`).
    판정 자체는 그대로 옳다 — 데몬이 `worker_id` 를 싣도록 고쳤다. 다만 *"큐를 두드리는 주체가
    전부 마스터 코드"* 는 **더는 사실이 아니다**. 실측: 되살린 데몬이 UE5 빌드를 PASS 시키고도
    이 게이트에 409 로 막혔다.

    [중요] **미확인은 통과가 아니다** — `worker_id` 를 안 보내면 거부한다. 실측 2026-08-27:
    큐의 submit 표면을 두드리는 주체는 **전부 이 저장소의 마스터 코드**다(워커에 배달되는
    `ax-work` 스킬은 *"마스터: 마커를 읽어 큐에 submit"* 이라고 적혀 있고, 상주 claimer 는
    `#320` 으로 철거됐다). 그래서 하위호환 예외를 둘 이유가 없다.

    [주의] 사유를 **돌려준다** — 조용한 실패를 만들지 않는다(이 저장소 관례).
    """
    owner = (t.get("worker_id") or "").strip()
    got = (worker_id or "").strip()
    if not got:
        return {"ok": False, "code": 409, "identity": True,
                "error": (f"{what}: worker_id 가 없다 — 고지자를 확인할 수 없다. "
                          f"미확인은 통과가 아니다 (`#318`)")}
    if owner and got != owner:
        return {"ok": False, "code": 409, "identity": True,
                "error": (f"{what}: 고지자 {got!r} 가 소유자 {owner!r} 가 아니다 — "
                          f"거부한다 (`#318`)")}
    return None


def submit_result(idx: TaskIndex, task_id: str, *,
                  branch: str, head_commit: str, self_check: dict,
                  escalation_questions: Optional[list] = None,
                  metrics: Optional[dict] = None,
                  epoch: Optional[int] = None,
                  worker_id: Optional[str] = None) -> dict:
    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t:
            return {"ok": False, "error": "task not found"}
        # Plan v5 C.2 — fencing 게이트: 재배정으로 epoch 가 올라간 뒤 들어온 이전 워커(zombie)
        # 의 submit 거부. notify 게이트의 권위 판정 (2-tier 구조가 push 충돌은 이미 차단).
        if _is_stale_epoch(epoch, int(t.get("epoch", 0))):
            _tq_log(f"[submit] 거부 — {task_id} stale epoch {epoch} < 현재 {t.get('epoch')} "
                    f"(재배정됨; zombie assignee submit)", idx.root)
            return {"ok": False, "code": 409, "stale": True,
                    "error": f"stale epoch {epoch} < current {t.get('epoch')} (reassigned)"}
        bad = _identity_gate(t, worker_id, "submit")
        if bad:
            _tq_log(f"[submit] 거부 — {task_id} {bad['error']}", idx.root)
            return bad
        if t.get("status") != "claimed":
            return {"ok": False, "error": f"not in claimed state (current={t.get('status')})"}
        t["status"] = "submitted"
        t["submitted_at"] = _now_iso()
        # Plan v5 C.6 — 제출한 실제 브랜치명을 메타에 저장. push 의 ephemeral(attempt/<…>/<ts>)은
        # verifier 가 재구성 불가(ts 모름)라 이 값으로 머지 대상을 찾는다. (pull 은 worker/<id>/<task>.)
        t["submitted_branch"] = branch
        path = idx.task_paths[task_id]
        _, body = _read_md(path)
        body += "\n## self_check\n```json\n" + json.dumps(self_check, ensure_ascii=False, indent=2) + "\n```\n"
        body += f"\n## submit_meta\nbranch: {branch}\nhead_commit: {head_commit}\nat: {_now_iso()}\n"
        if escalation_questions:
            body += "\n## escalation_questions\n" + "\n".join(f"- {q}" for q in escalation_questions) + "\n"
        if metrics:
            body += "\n## metrics\n```json\n" + json.dumps(metrics, ensure_ascii=False, indent=2) + "\n```\n"
        _save_task(idx, task_id, body_override=body)
        _tq_log(f"[submit] {task_id} branch={branch} head={head_commit[:8]}", idx.root)
        _git_commit_tasks(idx.root, f"[submit] {task_id}: branch={branch}", [path])
        return {"ok": True}


_SELF_CHECK_RE = re.compile(r"\n## self_check\n```json\n(.*?)\n```\n", re.S)
_SUBMIT_META_RE = re.compile(r"\n## submit_meta\nbranch: (.*?)\nhead_commit: (.*?)\nat: (.*?)\n")


def submission(idx: TaskIndex, task_id: str) -> dict:
    """제출된 사실 읽기 (`#857` T4) — `submit_result` 가 본문에 덧붙인 `self_check`·`submit_meta`.

    [중요] 읽기만 한다. 판정(통과/반려)은 호출자 몫이다 — 여기서는 적힌 그대로 돌려준다.
    재배정으로 제출이 여러 번 쌓였으면 **마지막 것**이 그 태스크의 현재 제출이다.
    [주의] 제출이 없으면 `submitted: False` — 빈 dict 를 「통과 정보 없음」과 섞지 않는다.
    """
    # `#969` 20 (R191-3) — 제출·저장·재색인과 같은 잠금 안에서 조회와 본문 읽기를 한다(부분 읽기 방지)
    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t:
            return {"ok": False, "error": "task not found"}
        status = t.get("status")
        path = idx.task_paths.get(task_id)
        if path is None:
            return {"ok": False, "error": "task file not found"}
        _, body = _read_md(path)
    metas = _SUBMIT_META_RE.findall("\n" + body)
    checks = _SELF_CHECK_RE.findall("\n" + body)
    if not metas:
        return {"ok": True, "task_id": task_id, "status": status, "submitted": False}
    branch, head, at = (x.strip() for x in metas[-1])
    try:
        self_check = json.loads(checks[-1]) if checks else None
    except json.JSONDecodeError as e:
        return {"ok": False, "error": f"self_check JSON 을 읽지 못했다 — {e}"}
    return {"ok": True, "task_id": task_id, "status": status, "submitted": True,
            "submissions": len(metas), "branch": branch, "head_commit": head, "at": at,
            "self_check": self_check}


def submit_fail(idx: TaskIndex, task_id: str, reason: str, detail: str = "", *,
                epoch: Optional[int] = None, worker_id: Optional[str] = None,
                result: str = "", new_base_commit: str = "",
                infra_undecided: bool = False) -> dict:
    """실패 고지. [중요] **submit 과 같은 두 게이트를 건다** (`#318` 완료 조건 2).

    [중요] 종전에는 이 경로에 **epoch 게이트조차 없었다.** 만기돼 회수당한 워커가 뒤늦게
    「실패했다」고 고지하면 **재할당된 태스크가 실패로 뒤집혔다** — submit 은 fencing 하면서
    fail 은 안 하는 비대칭이었고, 방향이 나빴다: zombie 가 **살아 있는 작업을 죽인다.**

    🔴 `infra_undecided=True` 는 *"마스터 검증 인프라가 오동작해 판정을 못 냈다"* 다 (`#821`
    · 사용자 결정 2026-10-13). terminal `failed` 그대로 두고 **표지만** 레코드에 남긴다 —
    다른 조각은 멈추지 않는다. 즉시 통보(`#780`)는 생략하고 라운드 공지가 따로 적으며,
    `completed_work_status` 는 이 조각 때문에 라운드를 `rejected` 로 만들지 않는다.
    """
    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t:
            return {"ok": False, "error": "task not found"}
        if _is_stale_epoch(epoch, int(t.get("epoch", 0))):
            _tq_log(f"[submit-fail] 거부 — {task_id} stale epoch {epoch} < 현재 "
                    f"{t.get('epoch')} (재배정됨; zombie 가 살아 있는 작업을 죽이려 했다)", idx.root)
            return {"ok": False, "code": 409, "stale": True,
                    "error": f"stale epoch {epoch} < current {t.get('epoch')} (reassigned)"}
        bad = _identity_gate(t, worker_id, "submit-fail")
        if bad:
            _tq_log(f"[submit-fail] 거부 — {task_id} {bad['error']}", idx.root)
            return bad
        if t.get("status") not in ("claimed", "submitted"):
            return {"ok": False, "error": f"not in claim/submit state (current={t.get('status')})"}
        # 🔴 **상한 있는 재시도** (`#388`, 원전 `_classify_verify_issues` 이식) — 층1 이 막았지만
        #    **명시하면 고칠 수 있는** 실패다. 호출자가 `result="revise"` 로 분류해 오면
        #    terminal `failed` 대신 `needs_revision` 으로 보낸다 → `logic_claim` 후보 풀 복귀.
        #
        # [중요] **분류는 큐가 하지 않는다.** 원전도 그렇다 — verify 경로에서 마스터
        #    오케스트레이터가 `_classify_verify_issues` 로 정하고 큐는 받은 `result` 를 집행한다.
        #    큐가 분류하면 「무엇이 고칠 수 있는 실패인가」가 두 곳에 생긴다.
        #
        # [주의] **`new_base_commit` 이 핵심이다.** 피드백 주석이 박힌 커밋을 base 로 삼아야
        #    다음 시도가 그것을 **읽는다**. 없으면 재시도가 같은 실수를 반복한다 —
        #    원전이 `_embed_feedback_in_worker_branch` 를 만든 이유가 정확히 그것이다.
        if result == "revise":
            t["status"] = "needs_revision"
            t["last_result"] = "revise"
            t["last_feedback"] = str(detail or reason)[:600]
            t["verdict"] = "revise"
            t["worker_id"] = None
            t["claimed_at"] = None
            t["last_heartbeat"] = None
            if new_base_commit:
                t["base_commit"] = new_base_commit
            path = idx.task_paths[task_id]
            _, body = _read_md(path)
            body += (f"\n## revise\nreason: {reason}\nat: {_now_iso()}\n"
                     f"attempt: {int(t.get('attempt_count', 0) or 0)}\n"
                     f"new_base_commit: {new_base_commit}\n"
                     f"note: 층1 이 막았지만 고칠 수 있는 실패 — needs_revision 으로 후보 풀 복귀\n")
            if detail:
                body += f"\n## feedback\n{detail}\n"
            _save_task(idx, task_id, body_override=body)
            _tq_log(f"[revise] {task_id} → needs_revision "
                    f"(attempt={t.get('attempt_count')} base={new_base_commit[:8] or '(유지)'})", idx.root)
            _git_commit_tasks(idx.root, f"[revise] {task_id} → needs_revision", [path])
            return {"ok": True, "revised": True, "status": "needs_revision"}
        # Phase 3 lite — quota_exhausted·auth_failed(`#1435`)는 task 결과물이 아닌 워커 환경 문제이므로
        # task 를 죽이지 않고 pending 으로 되돌려 다른 워커가 잡게 함. 같은 워커는
        # 5h 동안 이 task 재할당 차단 (quota_blocked_workers).
        if reason in RELEASE_REASONS:
            kind = RELEASE_REASONS[reason]
            worker_id = t.get("worker_id") or ""
            if worker_id:
                _mark_worker_quota_blocked(t, worker_id)
            # 재할당 가능한 실패도 래퍼/API에서 사유와 종류를 읽을 수 있어야 한다.
            # [주의] `fail_*` 가 아니라 `release_*` 에 둔다 — `fail_*` 는 최종 실패의 사유이고
            #    아무도 지우지 않으며 `verify_task` 는 `setdefault` 다. 거기 두면 재할당 뒤의
            #    실패가 옛 할당량 사유로 읽힌다(#363 diff 검토 2026-10-11 재현).
            # pending 복귀이므로 terminal 시각(failed_at)은 만들지 않는다.
            t["release_reason"] = str(reason)[:120]
            t["release_detail"] = str(detail)[:600]
            t["status"] = "pending"
            t["worker_id"] = None
            t["claimed_at"] = None
            t["last_heartbeat"] = None
            path = idx.task_paths[task_id]
            _, body = _read_md(path)
            body += (f"\n## {kind}_release\nreason: {reason}\ndetail: {detail}\n"
                     f"by_worker: {worker_id}\nat: {_now_iso()}\n"
                     f"note: task → pending (다른 워커가 claim 가능). 이 워커는 5h 차단.\n")
            _save_task(idx, task_id, body_override=body)
            _tq_log(f"[{kind}-release] {task_id} ← {worker_id} (5h anti-affinity)", idx.root)
            _git_commit_tasks(idx.root, f"[{kind}-release] {task_id} from {worker_id}", [path])
            return {"ok": True, "released": True}
        # 일반 실패 — 기존 동작
        t["status"] = "failed"
        # `#821` — 인프라 판단 불가 표지. 레코드에 남겨야 집계·공지·재기동 뒤에도 같게 읽힌다.
        t["infra_undecided"] = bool(infra_undecided)
        # 근거를 **본문뿐 아니라 레코드에도** 남긴다 (#222) — 본문에만 있으면 API·화면이
        # 「실패했다」까지만 알고 「왜」를 모른다. 본문은 감사 기록으로 그대로 유지한다.
        t["fail_reason"] = str(reason)[:120]
        t["fail_detail"] = str(detail)[:600]
        t["failed_at"] = _now_iso()
        path = idx.task_paths[task_id]
        _, body = _read_md(path)
        body += f"\n## fail\nreason: {reason}\ndetail: {detail}\nat: {_now_iso()}\n"
        if infra_undecided:
            body += "infra_undecided: true (#821 — 인프라 서버 오동작, 판단 불가)\n"
        _save_task(idx, task_id, body_override=body)
        _tq_log(f"[submit-fail] {task_id} reason={reason}"
                + (" infra_undecided=1 (#821)" if infra_undecided else ""), idx.root)
        _git_commit_tasks(idx.root, f"[submit-fail] {task_id}: {reason}", [path])
        # Phase 2 보강 — submit_fail 도 terminal 트리거 검사. failed task 가 마지막 상태
        # 라면 work 의 cleanup 진입.
        wid = t.get("work_id")
        if wid in idx.works and _flip_if_all_terminal(idx, wid, why="post-fail"):
            _auto_cleanup_work_async(idx, wid)
        # 🔴 `#780` 「즉시 통보, 나머지 계속」 — 다른 조각이 아직 돌면 이 순간 알린다.
        #    마지막 비종결 조각이면 위 라운드 공지가 다루므로 스스로 생략한다. 비치명적.
        #    [주의] 인프라 판단 불가(`#821`)는 통보 함수가 스스로 생략한다 — 라운드 공지에만 실린다.
        _notify_piece_failed_async(idx, task_id)
        return {"ok": True}


def verify_task(idx: TaskIndex, task_id: str, passed: bool = True,
                 feedback: str = "", result: str = "",
                 new_base_commit: str = "", verify_epoch: Optional[int] = None) -> dict:
    """검증 결과 기록.

    인자:
      result: "pass" | "revise" | "reject" | "superseded" 명시 (없으면 passed=bool 로 fallback)
      passed: 하위 호환 — result 가 비면 True=pass, False=reject 로 매핑
      feedback: revise/reject 시 워커가 다음 시도에 참고할 텍스트
      new_base_commit: revise 시 워커 브랜치에 feedback 주석 박은 새 HEAD — 다음 claim 이 이 commit 에서 체크아웃
      verify_epoch: Plan v5 C.3 — 검증 워커 verdict 의 verify lease epoch. 현재보다 낮으면
                    stale(zombie 검증자) → verdict 거부. None(서버 verify-loop)은 fencing skip.
    """
    if result:
        if result not in _VERIFY_RESULT_TO_STATUS:
            return {"ok": False, "error": f"invalid result: {result} (allowed: {list(_VERIFY_RESULT_TO_STATUS)})"}
        new_status = _VERIFY_RESULT_TO_STATUS[result]
    else:
        new_status = "verified" if passed else "failed"
        result = "pass" if passed else "reject"

    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t:
            return {"ok": False, "error": "task not found"}
        if t.get("status") != "submitted":
            return {"ok": False, "error": f"not in submitted state (current={t.get('status')})"}
        # Plan v5 C.3 — verify notify fencing: 재배정으로 verifier_epoch 가 올라간 뒤 들어온
        # 이전 검증 워커(zombie)의 verdict 거부. durable 권위 보존(stale verdict 가 다음 라운드
        # durable 을 덮어쓰는 것 차단). None 이면 서버 verify-loop(pull) — fencing skip.
        if _is_stale_epoch(verify_epoch, int(t.get("verifier_epoch", 0))):
            _tq_log(f"[verify] 거부 — {task_id} stale verify_epoch {verify_epoch} < "
                    f"현재 {t.get('verifier_epoch')} (재배정됨; zombie 검증자 verdict)", idx.root)
            return {"ok": False, "code": 409, "stale": True,
                    "error": f"stale verify_epoch {verify_epoch} < current {t.get('verifier_epoch')}"}
        t["status"] = new_status
        t["verified_at"] = _now_iso()
        # verdict 확정 — verify lease 해제 (verifier_epoch 는 단조 유지)
        t["verifier_id"] = None
        t["verify_claimed_at"] = None
        t["verify_heartbeat"] = None
        # 판정 근거를 레코드에도 (#222) — 화면이 「왜 그 상태인가」를 답할 수 있어야 한다.
        #    revise 의 last_result 와 달리 **모든** 판정에 남는다.
        t["verdict"] = result
        if feedback:
            t["verdict_feedback"] = str(feedback)[:600]
        if new_status == "failed":
            t.setdefault("fail_reason", f"verify:{result}")
            if feedback:
                t.setdefault("fail_detail", str(feedback)[:600])
        # revise 시 feedback 을 frontmatter 에 저장 — claim_task 가 다음 시도에 워커에게 전달
        if new_status == "needs_revision":
            t["last_feedback"] = feedback
            t["last_result"] = result
            if new_base_commit:
                # 워커 브랜치에 feedback 주석이 박힌 새 commit — 재시도는 여기서 출발
                t["base_commit"] = new_base_commit
                _tq_log(f"[verify-revise] {task_id} base_commit → {new_base_commit[:8]} (worker branch HEAD with embedded feedback)", idx.root)
        path = idx.task_paths[task_id]
        _, body = _read_md(path)
        body += f"\n## verify\nresult: {result}\nstatus: {new_status}\nat: {_now_iso()}\n"
        if feedback:
            body += f"\n## feedback\n{feedback}\n"
        _save_task(idx, task_id, body_override=body)
        wid = t.get("work_id")
        paths = [path]
        triggered_auto_cleanup = False
        if new_status in ("verified", "failed", "cancelled") and wid in idx.works:
            wmeta = idx.works[wid]
            if new_status == "verified":
                wmeta["verified"] = int(wmeta.get("verified", 0)) + 1
            # Phase 2 보강 (2026-05-10) — terminal 카운트로 트리거.
            # 이전엔 verified >= total 조건이 failed 무시 → 영구 stuck.
            # [중요] 판정은 `_flip_if_all_terminal` **하나**다 (`#332`) — 종전에는 같은 블록이
            #    여기와 `submit_fail` 에 복제돼 있었고, 복제였기에 cancel 경로에서 빠졌다.
            triggered_auto_cleanup = _flip_if_all_terminal(idx, wid, why="post-verify")
            _save_work(idx, wid)
            paths.append(idx.work_paths[wid])
        _tq_log(f"[verify] {task_id} → {new_status} (result={result})", idx.root)
        _git_commit_tasks(idx.root, f"[verify] {task_id}: {result}", paths)
        _update_index_md(idx)
        # 마지막 task verified — 서버측 자동 정리 + Redmine 이슈 생성 (백그라운드)
        if triggered_auto_cleanup:
            _auto_cleanup_work_async(idx, wid)
        if new_status == "failed":
            _notify_piece_failed_async(idx, task_id)               # `#780` — submit_fail 과 같다
        return {"ok": True, "status": new_status, "result": result}


def reverify_task(idx: TaskIndex, task_id: str) -> dict:
    """failed task 를 submitted 로 flip — verify-loop 가 다음 사이클에 재검증.

    용도: verifier 가 false-positive (ex: target_file 만 diff 해서 header-only 변경
    무시) 로 reject 한 task 를 새 verifier 로직으로 다시 평가. 워커 브랜치는 origin
    에 그대로 남아있어 재검증 가능.
    """
    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t:
            return {"ok": False, "error": f"task not found: {task_id}"}
        if t.get("status") != "failed":
            return {"ok": False, "error": f"not failed (current={t.get('status')})"}
        t["status"] = "submitted"
        # `#821` 표지는 직전 failed 의 사유다 — 재검증 뒤의 판정에 남기지 않는다.
        t["infra_undecided"] = False
        # work 의 verified 카운트 보정 — failed 였으니 늘리지 않았었음. 그대로 유지.
        # 단 work 가 이미 ready_for_review 로 flip 됐다면 다시 in_progress 로 돌림
        wid = t.get("work_id")
        if wid in idx.works:
            wmeta = idx.works[wid]
            if wmeta.get("merge_status") == "ready_for_review":
                wmeta["merge_status"] = "in_progress"
                _save_work(idx, wid)
                _tq_log(f"[reverify] {wid} merge_status ready_for_review → in_progress (재검증 진행)", idx.root)
        path = idx.task_paths[task_id]
        _, body = _read_md(path)
        body += f"\n## reverify\nat: {_now_iso()}\nnote: failed → submitted, verify-loop 재검증 대상\n"
        _save_task(idx, task_id, body_override=body)
        _tq_log(f"[reverify] {task_id} failed → submitted", idx.root)
        _git_commit_tasks(idx.root, f"[reverify] {task_id} → submitted",
                          [path] + ([idx.work_paths[wid]] if wid in idx.works else []))
        return {"ok": True, "task_id": task_id, "status": "submitted"}


def cancel_task(idx: TaskIndex, task_id: str, *,
                reason: str = "", no_work: bool = False,
                requester_handoff: bool = False) -> dict:
    """조각을 terminal 로 종결한다 — **취소**이거나 **할 일 없음**이다.

    🔴 [중요] `no_work=True` 는 *"골조에 `[PSEUDO]` 가 0개다"* 다. 실패도 취소도 아니고,
    **원전이 그 경우 태스크 등재 자체를 skip 하는** 그 조각이다(`skeleton.py` 머리말).
    우리는 등재가 요청자(`.33`)에서 골조 push **전에** 일어나므로 그 자리를 쓸 수 없어
    파견 초입에서 판정한다 — 그래서 「등재는 됐지만 할 일이 없는」 상태가 존재한다.

    [중요] **분모(`total`)에서 빼지 않는다** (사용자 결정 2026-09-04). 빼려면 등재 뒤에
    `total` 을 깎아야 하는데 그러면 큐·공지·`:8103` 이 서로 다른 시점의 분모를 본다.
    남기고 terminal 로 세면 기존 집계 계약(`verified+failed+cancelled`)을 그대로 쓴다.

    [주의] **집계 전이가 여기 있어야 한다** (`#332`). 없으면 마지막에 상태가 바뀌는 조각이
    취소분일 때 work 이 `in_progress` 로 남아 완료 공지가 영원히 안 나간다.

    🔴 [중요] `requester_handoff=True` 는 *"요청자가 ⑦ 통합에서 이 조각을 맡는다"* 다
    (`#757` · 사용자 결정 2026-10-09 ①). 실측 2026-10-09: 층2 의 거짓 REQUEST_CHANGES 로
    사람이 조각 하나를 접고 ⑦ 에서 손으로 채우려 했는데, 그냥 취소라 work 이 `cancelled` 로
    뒤집혀 전진·다음 라운드가 막혔다. 이 표시가 있으면 집계는 `no_work` 처럼 다룬다.
    [주의] `no_work` 와 **동시에 켜지 않는다** — 「채울 것이 없다」와 「사람이 채운다」는
    반대말이다. 둘 다면 상태를 바꾸지 않고 거절한다.
    """
    if no_work and requester_handoff:
        return {"ok": False, "reason": "conflicting_flags",
                "error": "no_work 와 requester_handoff 는 함께 켤 수 없다"}
    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t:
            return {"ok": False, "error": "task not found"}
        t["status"] = "cancelled"
        # [중요] 사유를 **레코드에** 적는다 — 본문에만 있으면 공지·화면이 「취소됐다」까지만
        #    알고 「할 일이 없었다」를 모른다(`#222` 와 같은 부류).
        t["no_work"] = bool(no_work)
        t["requester_handoff"] = bool(requester_handoff)
        if reason:
            t["cancel_reason"] = str(reason)[:300]
        t["cancelled_at"] = _now_iso()
        _save_task(idx, task_id)
        path = idx.task_paths[task_id]
        kind = "nowork" if no_work else ("handoff" if requester_handoff else "cancel")
        _tq_log(f"[{kind}] {task_id}" + (f" — {str(reason)[:160]}" if reason else ""), idx.root)
        _git_commit_tasks(idx.root, f"[{kind}] {task_id}", [path])
        wid = t.get("work_id")
        flipped = bool(wid in idx.works and _flip_if_all_terminal(idx, wid, why=f"post-{kind}"))
    if flipped:
        _auto_cleanup_work_async(idx, wid)
    return {"ok": True, "no_work": bool(no_work),
            "requester_handoff": bool(requester_handoff)}
