"""티켓이 있는 태스크의 파견 (`#1386`) — 워커가 코드 주석 대신 하위 티켓을 읽고 일한다.

태스크 레코드의 `ticket_id` 가 기준이다. 없으면 이 모듈의 어느 것도 쓰이지 않는다.

    워커의 AI (claude · codex)   티켓 권한을 받아 도구로 직접 읽고, 착수와 「할 수 없다」를 직접 알린다
    레인                         글을 만드는 AI 가 마스터에서 돌아 도구가 없다 — 마스터가 읽어 지시문에 넣는다

커밋은 정해진 코드가 하고, 검사하지 않는다 (`#1412`). 태스크 브랜치는 문제가 있으면 버리는 자리라서, 머지하기 전에 한 번
본다(`prefill_close`). 티켓 상태는 큐 서버가 큐 상태에
맞춰 쓴다(`task_queue/routes_work_ticket.py`). 여기서는 맞추라고 부르기만 하고, 실패는 후속 타이머에 맡긴다.
"""
from __future__ import annotations

import time

from master import auth, redmine
from master import ticket_block as TB

from . import wcommit
from .workmodel import REFUSED_REASON


def ticket_id(task: dict) -> int:
    """이 태스크의 하위 티켓 번호. 티켓 없는 작업이면 0."""
    return int(task.get("ticket_id") or 0)


def commit(facts, task, *, work_id: str, base_commit: str, want, llm, log, ssh=None, reader=None, branch: str = ""):
    """본문을 쓰게 하고 검사 없이 태스크 브랜치에 커밋한다 (`#1412`) → `wcommit.Committed`.

    결과는 마스터가 되읽지 않는다. 머지하기 전에 커밋된 것을 티켓과 대조한다(`prefill_close`).
    """
    def cycle(task_id, c, base, do_ssh, _do_read):
        c.read = False
        if wcommit.write_body(facts, task_id, c, llm) is None:
            return c
        c.stage = "커밋"
        command = wcommit.commit_command(facts, c.branch, task_id, c.want, absent_ok=True)
        rc, out = do_ssh(facts, command, wcommit.PUSH_TIMEOUT)
        head, tail = wcommit._last_sha(out), (out or "").strip()[-300:]
        if rc != 0 or not head:
            c.reason = f"커밋·push 가 실패했다 (rc={rc}) — {tail}"
        elif head == base:
            c.stage, c.reason = "변경 확인", "티켓의 항목이 있는데 바뀐 파일이 없다"
            log(f"[ticket] {task_id} 바뀐 파일이 없다 — {tail}")
        else:
            c.head, c.stage = head, ""
            c.notes.append("[티켓] 검사하지 않고 커밋했다 — 머지하기 전에 티켓과 대조한다")
            log(f"[ticket] {task_id} 검사 없이 커밋 — {c.branch} ← {head[:8]}")
        return c

    return wcommit.session(facts, task, cycle, work_id=work_id, base_commit=base_commit, want=want, ssh=ssh,
                           reader=reader, branch=branch)


def _path(task_id: str) -> str:
    return f"/api/v1/tasks/{task_id}/ticket"


def sync(api, task_id: str, *, log, **fields) -> None:
    """큐 서버에 티켓을 지금 상태로 맞추라고 한다. 실패해도 작업은 계속한다."""
    try:
        got = api("POST", _path(task_id), fields)
        if not got.get("ok"):
            log(f"[ticket] {task_id} 티켓에 쓰지 못했다 — {got.get('why') or got.get('reason')} · 후속 타이머가 다시 쓴다")
    except Exception as e:                                   # noqa: BLE001
        log(f"[ticket] {task_id} 티켓을 맞추지 못했다 — {type(e).__name__}: {e} · 후속 타이머가 다시 쓴다")


def grant(task: dict, worker: str, timeout: int) -> tuple[int, str]:
    """배정된 티켓 한 장의 권한 → (티켓 번호, 권한). 배정이 끝나면 서버가 받지 않는다."""
    issue = ticket_id(task)
    return issue, auth.issue_work_ticket_grant(
        auth.load_token(), issue, worker, task_id=str(task["task_id"]), epoch=int(task["epoch"]),
        expires_at=int(time.time()) + timeout + 60)


def reported(api, task_id: str) -> str:
    """워커가 보고한 「이 티켓대로는 할 수 없다」의 사유. 보고가 없으면 빈 글."""
    now = api("GET", f"/api/v1/tasks/{task_id}", None) or {}
    if now.get("status") == "failed" and now.get("fail_reason") == REFUSED_REASON:
        return f"{REFUSED_REASON} — {now.get('fail_detail') or ''}"
    return ""


def feedback(detail: str, issues) -> str:
    """다시 맡은 워커가 읽을 사유. 파일에 적지 않고 티켓으로 전하므로 지적을 여기에 싣는다."""
    return "\n".join([detail, "", *(f"- {i}" for i in issues)])[:2000]


# ── 레인 ────────────────────────────────────────────────────────────────

def lane_text(task: dict) -> str:
    """레인 지시문에 넣을 티켓 본문과 지난 시도의 사유. 못 읽으면 예외 — 짐작해 만들지 않는다."""
    issue = ticket_id(task)
    got = redmine.get_issue(issue)
    body = got.get("description") or ""
    if got.get("error") or not isinstance(TB.parse(body), TB.Child):
        raise RuntimeError(f"하위 티켓 #{issue} 을 읽지 못했다 — {got.get('error') or '티켓 양식이 아니다'}")
    why = task.get("last_feedback") if task.get("last_result") == "revise" else ""
    return body + (f"\n\n## 지난 시도가 막힌 사유\n\n{why}" if why else "")


def sources(paths, commit: str, files) -> dict[str, str]:
    """시작 지점의 파일 본문. 없는 파일은 빈 글이다 — 레인이 새로 만든다."""
    from . import declarations as D                           # noqa: PLC0415
    D.ensure_commit(paths, commit)
    there = set(D._mirror_git(paths, "ls-tree", "-r", "--name-only", "-z", commit).split("\0"))
    return {f: D._mirror_git(paths, "show", f"{commit}:{f}") if f in there else "" for f in files}


# ── 파견 ────────────────────────────────────────────────────────────────

def dispatch(paths, facts, task, *, work_id: str, order: int, api, mode: str, timeout: int, **hooks):
    """집어 둔 태스크 하나를 티켓대로 시키고 스풀에 남긴다 → `infer.Response`.

    골조로 하는 준비(짝 채우기 · `[PSEUDO]` 세기 · 골조 검사)는 하지 않는다. 할 일은 티켓의 항목이다.
    """
    from . import infer, subbranch, twin_base                 # noqa: PLC0415
    task_id, want = str(task["task_id"]), infer.task_targets(task)
    if not want:
        raise infer.DispatchError(f"대상 파일이 없다 (task={task_id})")
    base = twin_base.resolve(paths, work_id)
    made = subbranch.create(paths, work_id, task_id, base_commit=base.commit or "", logf=infer._log,
                            round_no=int(task.get("round") or 0))
    if not made.ok:
        raise infer.DispatchError(f"태스크 브랜치를 만들지 못했다 — {made.error or base.error}")
    infer._log(f"[ticket] {task_id} @{facts.host} 하위 티켓 #{ticket_id(task)} · 파일 {len(want)}개 · {made.branch}")
    checkout = infer.checkout_commit(paths, task_id, base=base.commit, sub=made, task=task)
    res = infer.commit_task(paths, facts, task, work_id=work_id, base=base.commit, want=want, branch=made.branch,
                            api=api, mode=mode, timeout=timeout, checkout=checkout, **hooks)
    res.subbranch = made.branch
    infer.spool(paths, res, work_id=work_id, order=order)
    return res
