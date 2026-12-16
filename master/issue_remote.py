"""`.33` 요청자의 원격 일감 흐름 — 8101 `POST /api/v1/issue/{start,finish,pause,cancel}` 의 본체 (`#1239`).

`issue_infra` 에서 본문 그대로 옮겼다(H7 판정 03). 원격 진입점 넷(`infra_start`·`infra_finish`·`infra_pause`·
`infra_cancel`)과 원격 공통 준비(요청자 판정 `requester_gate`·`_remote_setup`), `infra_fixes_hook` 이 여기 있다.
의존은 한 방향이다 — 이 모듈이 `issue_infra`(시작·잠금·보류·취소 헬퍼)·`issue_record`(마감 기록)를 쓰고,
`issue_infra` 는 이 모듈을 첫머리에서 import 하지 않는다. 기존 이름(`issue_infra.infra_finish` 등)은
`issue_infra` 의 모듈 `__getattr__` 가 같은 객체로 꺼내 준다. 마스터 로컬 흐름(push·ff·작업 트리 정리)은
`issue_flow` 가 계속 맡는다.
[주의] 운영 Redmine 호출 기본값(`default_getter`·`default_noter`)은 이 모듈 이름공간에 묶인다 — 대역으로 바꿔치기할
때는 `issue_remote` 의 이름을 바꾼다(`issue_infra` 의 이름만 바꾸면 진입점이 운영 기본값을 쓴다).
"""
from __future__ import annotations

import sys
from functools import partial

from master.issue_infra import (
    EVENTS_NAME, Log, NO_LOCK, SpanError, _SHA, _sha, acquire, body_reader, branch_name, cancel_record,
    cancel_state, checklist_gate, default_getter, default_health_hook, default_link, default_noter,
    default_register, finish_lock_check, finish_record, handover_preview, lock_gate, lock_kind, lock_state,
    pause_lock, pause_note, plan_gate, project_root, refuse, resolve_lock, read_once, resume_record, review_link_gate,
    span_source,
    start_note, verdict_gate, verify_span,
)

REMOTE_DELETED = " (요청자 작업 트리가 등록 뒤 정리)"   # 원격 finish — 브랜치 정리는 등록 뒤 요청자 몫


def infra_start(project: str, issue_id, *, branch: str = "", start_rev: str = "", check_only: bool = False,
                getter=None, noter=None, lock_root=None, events_path=None, logf=None,
                requester_check=None) -> dict:
    """요청자(`.33`)의 일감 시작 기록 — 브랜치·worktree 는 요청자가 이미 만들었다(또는 만들 참이다).

    `check_only=True` 는 플랜 판정과 잠금 상태만 돌려준다(쓰기 0) — 요청자는 이것이 ok 일 때
    worktree 를 만든다. 실제 기록 호출은 `branch == issue/<N>` 과 40자리 `start_rev` 를 싣는다.
    """
    log, lroot, refused = _remote_setup("start", project, issue_id, getter=getter, noter=noter,
                                        lock_root=lock_root, events_path=events_path, logf=logf,
                                        requester_check=requester_check)
    if refused:
        return refused
    getter = getter or default_getter
    noter = noter or default_noter
    n = int(issue_id)
    want = branch_name(n)
    first = read_once(getter)                            # #1268 — 두 관문이 본문을 한 번만 읽는다
    bad, verdict = plan_gate(issue_id, getter=first, log=log)
    if bad:
        return {**bad, "project": project}
    bad = review_link_gate(issue_id, getter=first, project=project, log=log)   # #1268
    if bad:
        return {**bad, "project": project}
    bad, active, prec = lock_gate(lroot, n, log=log)
    if bad:
        return {**bad, "project": project}
    state = "active" if active else ("paused" if prec else "free")
    base = {"issue_id": n, "project": project, "branch": want, "verdict": verdict.get("verdict"),
            "tasks": verdict.get("tasks") or [], "lock_state": state}
    if check_only:
        log("check", f"점검만 — 잠금 {state} · 쓰기 0")
        out = {"ok": True, "check_only": True, **base, "log": log.lines}
        if prec:
            out["paused"] = {"branch": prec.get("branch"), "start_rev": prec.get("start_rev")}
        if active:
            out["active"] = {"branch": active.get("branch"), "start_rev": active.get("start_rev")}
        return out
    if (branch or "").strip() != want:
        return refuse(log, "branch", f"브랜치는 {want} 다(받은 값 {branch!r})", project=project)
    rev = _sha(start_rev)
    if active:                                           # 같은 N 이 이미 활성 — 기록 없음
        have = str(active.get("start_rev") or "")
        log("lock", f"#{n} 이미 활성 — 새 기록 없음 · 시작 {have[:12]}")
        out = {"ok": True, "already": True, **base, "start_rev": have, "lock": "already", "log": log.lines}
        if rev and have and rev != have:
            out["warning"] = f"보고한 시작 리비전 {rev[:12]} 이 잠금 기록 {have[:12]} 과 다르다 — 잠금 기록을 유지했다"
            log("lock", f"[주의] {out['warning']}")
        return out
    if prec:                                             # 보류 재개 — 잠금 → 「재개」 노트
        got = resume_record(issue_id, lroot=lroot, branch=want, prec=prec, noter=noter, log=log,
                            by="issue_infra.start")
        if not got["ok"]:
            if got["step"] == "lock":
                return refuse(log, "lock", f"재개 실패 — {got['why']}", holder=got.get("holder"), project=project)
            log("redmine", f"재개 노트 실패 — {got['res']} · 잠금 보류 복원 {'완료' if got['relocked'] else '실패'}")
            return {"ok": False, **base, "step": "redmine",
                    "why": f"Redmine 재개 노트 실패: {got['res']} — 재개를 되돌렸다"
                           f"(보류 복원 {'완료' if got['relocked'] else '실패'})",
                    "relocked": got["relocked"], "log": log.lines}
        log("redmine", f"재개 노트 · 시작 리비전 {str(got['start_rev'])[:12]}")
        return {"ok": True, **base, "resumed": True, "start_rev": got["start_rev"], "redmine": got["res"],
                "lock": "resumed", "log": log.lines}
    if not _SHA.match(rev):
        return refuse(log, "rev", f"start_rev 가 40자리 해시가 아니다 — {start_rev!r}", project=project)
    res, status = start_note(issue_id, branch=want, start_rev=rev, getter=getter, noter=noter)
    if res.startswith("[주의]"):
        log("redmine", f"기록 실패 — {res}")
        return {"ok": False, **base, "step": "redmine", "why": f"Redmine 기록 실패: {res}",
                "log": log.lines}
    log("redmine", f"시작 리비전 기록 {rev[:12]}" + (f" · 상태 {status}" if status else ""))
    got = acquire(lroot, n, branch=want, start_rev=rev, why="요청자 시작", by="issue_infra.start", log=log)
    if not got.get("ok"):
        log("lock", f"잠금 실패 — {got.get('why')}")
        return {"ok": False, **base, "step": "lock",
                "why": f"잠금 실패: {got.get('why')} — [주의] Redmine 시작 노트는 이미 기록됐다({rev[:12]})",
                "holder": got.get("holder"), "redmine": res, "log": log.lines}
    return {"ok": True, "already": False, **base, "start_rev": rev, "redmine": res,
            "lock": lock_kind(got), "log": log.lines}


def infra_fixes_hook(repo):
    """`#1171` — `.33` 마감의 리뷰 지적 처리 훅. `repo` 는 범위를 확인한 프로젝트 Gitea 저장소(`track.bare_path`)."""
    from master.context_synth import review_fixes
    return partial(review_fixes.on_finish, repo=repo, by="issue_infra.finish")


def infra_finish(project: str, issue_id, *, end: str, base: str = "", hashes=None, subjects=None,
                 check_only: bool = False, git=None, branch_ref: str = "", noter=None, getter=None,
                 register=None, link=None, lock_root=None, events_path=None, logf=None,
                 requester_check=None, fixes_hook=None) -> dict:
    """요청자의 일감 종료 기록 — 요청자가 `push origin issue/<N>:main` 을 마친 **뒤에** 부른다.

    `end` 만 필수다. `base` 를 비우면 잠금의 시작 리비전, `hashes`·`subjects` 를 비우면 git 에서 구한 값을
    쓴다(`#933` — 모듈 머리말). 보고된 `hashes` 는 git 과 대조만 한다. `check_only` 는 검증·도출까지만 하고
    잠금·추적·Redmine 을 바꾸지 않는다. `git` 은 검증용 읽기 실행기(시험 주입) — 운영은 `span_source` 다.

    `#1171` — 운영 경로는 범위를 확인한 그 Gitea 저장소에서 `Fixes-Review:` 트레일러를 읽어 원본 R 항목을
    처리한다(`#1169` 와 같은 계약 — 마감 추적 등록 성공 뒤, 실패는 노트·`problems`, 마감은 되돌리지 않음).
    대역 주입 실행은 `fixes_hook` 을 직접 주지 않으면 훅이 없다.
    """
    injected = any(x is not None for x in (noter, register, link))
    log, lroot, refused = _remote_setup("finish", project, issue_id, noter=noter, injected=injected,
                                        lock_root=lock_root, events_path=events_path, logf=logf,
                                        requester_check=requester_check)
    if refused:
        return refused
    n = int(issue_id)
    b, e = _sha(base), _sha(end)
    hs = [_sha(h) for h in (hashes or [])] if not isinstance(hashes, str) else []
    if not _SHA.match(e):
        return refuse(log, "span", f"end 가 40자리 해시가 아니다 — {e!r}", project=project)
    if b and not _SHA.match(b):
        return refuse(log, "span", f"base 가 40자리 해시가 아니다 — {b!r}", project=project)
    # 🔴 `#933` — 검증 실행기. 운영은 Gitea 저장소, 대역 주입 실행이 `git` 을 안 주면 검증 없음(종전 검사만).
    src = ""
    if git is None and not injected:
        try:
            git, src, cfg_branch = span_source(project)
            branch_ref = branch_ref or cfg_branch
        except SpanError as x:
            return refuse(log, "verify", f"git 조회 실패 — {x.why}. 확인하지 못한 범위는 등록하지 않는다",
                          project=project, verify=x.kind)
    if git is None and not hs:
        return refuse(log, "span", "해시 목록이 비었다 — base..end 의 커밋 해시를 순서대로 싣는다", project=project)
    badh = [h for h in hs if not _SHA.match(h)]
    if badh:
        return refuse(log, "span", f"40자리가 아닌 해시 {len(badh)}개 — {badh[0]!r}", project=project)
    if hs and hs[-1] != e:
        return refuse(log, "span", f"마지막 해시 {hs[-1][:12]} 가 end {e[:12]} 와 다르다", project=project)
    if b and b in hs:
        return refuse(log, "span", f"base {b[:12]} 가 해시 목록 안에 있다 — 범위는 base 를 빼고 센다",
                      project=project)
    subs = list(subjects or [])
    if subs and hs and len(subs) != len(hs):
        return refuse(log, "span", f"subjects {len(subs)}개가 해시 {len(hs)}개와 다르다", project=project)
    bad, held = finish_lock_check(lroot, n, log=log)
    if bad:
        return {**bad, "project": project}
    found: dict = {}
    bad = checklist_gate(n, getter=getter, injected=injected, log=log, found=found, project=project)   # #963 T4
    if bad:
        return bad
    bad = verdict_gate(n, getter=getter, injected=injected, log=log, project=project)     # #1091 ⓐ
    if bad:
        return bad
    if not b:                                             # base 생략 — 잠금의 시작 리비전
        try:
            active = None if lroot is NO_LOCK else lock_state(lroot, n)[0]
        except Exception as x:                            # noqa: BLE001
            return refuse(log, "lock", f"잠금 상태를 못 읽었다 — {type(x).__name__}: {x}", project=project)
        b = _sha((active or {}).get("start_rev")) if (active or {}).get("issue_id") == n else ""
        if not _SHA.match(b):
            return refuse(log, "span", f"base 가 없고 #{n} 잠금에도 시작 리비전이 없다 — base 를 싣는다",
                          project=project)
        if b in hs:
            return refuse(log, "span", f"base {b[:12]} 가 해시 목록 안에 있다 — 범위는 base 를 빼고 센다",
                          project=project)
        log("span", f"base 생략 — 잠금의 시작 리비전 {b[:12]} 을 쓴다")
    if git is not None:
        log("verify", f"범위 {b[:12]}..{e[:12]} 를 git 에서 확인한다 — {src or '주입 실행기'}"
                      f" · 브랜치 {branch_ref or 'main'} · 보고 해시 {len(hs)}개")
        try:
            got = verify_span(git, base=b, end=e, hashes=hs, branch=branch_ref or "main")
        except SpanError as x:
            head = "git 조회 실패" if x.kind == "lookup" else "범위가 git 과 다르다"
            tail = ". 확인하지 못한 범위는 등록하지 않는다" if x.kind == "lookup" else ""
            return refuse(log, "verify", f"{head} — {x.why}{tail}", project=project, verify=x.kind)
        derived = not hs
        hs, subs = got["hashes"], got["subjects"]       # 제목도 git 것이 정본이다
        log("verify", f"확인 — 커밋 {len(hs)}건 · 해시 목록 {'git 에서 구함' if derived else '보고와 일치'}")
    else:
        log("verify", "[주의] git 검증 미사용 — 대역 주입 실행에 git 실행기가 없다(형식·일관성만)")
    commits = [f"{h} {str(subs[i]).splitlines()[0] if subs and str(subs[i]).strip() else ''}".rstrip()
               if subs else h for i, h in enumerate(hs)]
    branch = branch_name(n)
    if check_only:
        # #1200 — 넘김을 승인 전에 보인다 · #1265 R784-3 실제 마감(잠금 기록 있을 때만 넘김)과 같은 조건
        ho = handover_preview(lroot, n, live=found.get("live"), log=log) if held else None
        log("check", f"점검만 — 범위 {b[:12]}..{e[:12]} · 커밋 {len(hs)}건 · 쓰기 0")
        return {"ok": True, "check_only": True, "issue_id": n, "project": project, "branch": branch,
                "base": b, "end": e, "commits": commits, "verified": git is not None, "lock_held": held,
                **({"handover": ho} if ho else {}), "log": log.lines}
    log("span", f"범위 {b[:12]}..{e[:12]} · 커밋 {len(hs)}건"
                + (" (git 확인)" if git is not None else " (요청자 보고 — git 미확인)"))
    done: list[str] = []
    problems: list[str] = []
    rootp = lroot if lroot is not NO_LOCK else None

    def track_root():
        if rootp is None:
            raise RuntimeError("대역 주입 실행에 lock_root 가 없다 — 운영 트윈을 건드리지 않는다")
        return rootp

    if fixes_hook is None and not injected and src:     # `#1171` — 범위를 확인한 그 저장소에서 트레일러를 읽는다
        fixes_hook = infra_fixes_hook(src)
    got = finish_record(issue_id, project=project, track_root_fn=track_root, lroot=lroot, lock_held=held,
                        base=b, end=e, commits=commits, branch=branch, deleted=REMOTE_DELETED,
                        register=register or default_register, link=link or default_link,
                        noter=noter or default_noter, log=log, done=done, problems=problems,
                        by="issue_infra.finish", health_hook=default_health_hook if register is None else None,
                        fixes_hook=fixes_hook, body_get=body_reader(getter, injected), live=found.get("live"))
    return {"ok": not problems, "issue_id": n, "project": project, "branch": branch, "base": b, "end": e,
            "commits": commits, "done": done, **got, "why": " · ".join(problems), "log": log.lines}


def infra_pause(project: str, issue_id, *, end: str = "", noter=None, lock_root=None,
                events_path=None, logf=None, requester_check=None) -> dict:
    """요청자의 보류 기록 — 잠금 보류 → 「보류」 노트. 브랜치·worktree 는 요청자 쪽에 그대로 남는다.

    노트만 실패하면 보류(잠금)는 유지하고 `ok: False` 로 알린다(잠금이 정본).
    """
    log, lroot, refused = _remote_setup("pause", project, issue_id, noter=noter, lock_root=lock_root,
                                        events_path=events_path, logf=logf, need_lock=True,
                                        requester_check=requester_check)
    if refused:
        return refused
    n = int(issue_id)
    branch = branch_name(n)
    e = _sha(end)
    if e and not _SHA.match(e):
        return refuse(log, "rev", f"end 가 40자리 해시가 아니다 — {end!r}", project=project)
    bad, rec = pause_lock(lroot, n, log=log, by="issue_infra.pause")
    if bad:
        return {**bad, "project": project}
    res = pause_note(issue_id, branch=branch, end=e or "?", noter=noter or default_noter)
    base = {"issue_id": n, "project": project, "paused": True, "branch": branch, "end": e,
            "start_rev": rec.get("start_rev")}
    if res.startswith("[주의]"):
        log("redmine", f"보류 노트 실패 — {res} · 보류 상태는 유지(잠금이 정본)")
        return {"ok": False, **base, "step": "redmine",
                "why": f"Redmine 보류 노트 실패: {res} — 보류(잠금 해제)는 이미 됐고 유지한다",
                "log": log.lines}
    log("redmine", "보류 노트")
    return {"ok": True, **base, "redmine": res, "log": log.lines}


def infra_cancel(project: str, issue_id, *, confirm: bool = False, delete_branch: bool = False,
                 branch_exists: bool = True, commits=None, local_only=None, noter=None, lock_root=None,
                 events_path=None, logf=None, requester_check=None) -> dict:
    """요청자의 취소 기록. `confirm=False`(기본)는 잠금 상태와 요청자가 보낸 커밋 목록으로 미리보기만 한다.

    승인 시 잠금 해제 → 「취소」 노트. 브랜치·worktree 삭제는 요청자가 노트 성공(`ok`)을 본 뒤
    `delete_branch=True` 일 때만 한다 — 응답의 `branch_delete_allowed` 가 그 판정이다.
    `commits` 는 `"<sha> <제목>"` 줄(main 밖 커밋), `local_only` 는 원격에 없는 sha 목록.
    """
    log, lroot, refused = _remote_setup("cancel", project, issue_id, noter=noter, lock_root=lock_root,
                                        events_path=events_path, logf=logf, need_lock=True,
                                        requester_check=requester_check)
    if refused:
        return refused
    n = int(issue_id)
    branch = branch_name(n)
    try:
        state = cancel_state(lroot, n)
    except Exception as e:                              # noqa: BLE001
        return refuse(log, "lock", f"잠금 상태를 못 읽었다 — {type(e).__name__}: {e}", project=project)
    exists = bool(branch_exists)
    if state == "absent" and not exists:
        return refuse(log, "lock", f"#{n} 는 잠금에도 없고 {branch} 도 없다 — 취소할 것이 없다", project=project)
    cs = [str(c).strip() for c in (commits or []) if str(c).strip()]
    lo = [_sha(c)[:40] for c in (local_only or []) if str(c).strip()]
    log("state", f"잠금 {state} · 브랜치 {'있음(요청자 보고)' if exists else '없음'} · main 밖 커밋 {len(cs)}건"
                 f"(로컬에만 {len(lo)})")
    summary = {"issue_id": n, "project": project, "branch": branch, "lock_state": state,
               "branch_exists": exists, "commits": cs, "local_only": lo, "delete_branch": delete_branch}
    warning = (f"[중요] {branch} 의 커밋 {len(lo)}건은 요청자 저장소에만 있다(원격 없음) — 브랜치를 지우면 "
               "되살릴 수 없다") if lo else ""
    if not confirm:
        fate = f"{branch} 삭제" if delete_branch and exists else f"{branch} 유지"
        log("preview", "confirm=False — 아무것도 바꾸지 않았다")
        return {"ok": True, "confirmed": False, **summary, "warning": warning,
                "next": "승인 시 confirm=true 호출이 이어서 한다 — "
                        + ("잠금 해제(cancel) · " if state != "absent" else "")
                        + f"Redmine 취소 노트 · {fate}"
                        + ("" if delete_branch else " (삭제는 delete_branch=true 일 때만)"),
                "log": log.lines}
    done: list[str] = []
    will_delete = bool(delete_branch and exists)
    got = cancel_record(issue_id, lroot=lroot, lock_state_=state, branch=branch, commits=cs, local_only=lo,
                        will_delete=will_delete, noter=noter or default_noter, log=log, done=done,
                        by="issue_infra.cancel")
    if not got["ok"]:
        return {"ok": False, "confirmed": True, **summary, "step": got["step"], "why": got["why"],
                "branch_delete_allowed": False, "done": done, "log": log.lines}
    return {"ok": True, "confirmed": True, **summary, "branch_delete_allowed": will_delete, "done": done,
            "redmine": got["res"], "log": log.lines}


# ── 원격 공통 ─────────────────────────────────────────────────────────────────

MASTER_ONLY_WHY = ("{project} 는 `requester: master` 프로젝트다 — 이 프로젝트의 일감 {op} 은 `ax-client` 경로로 "
                   "받지 않는다. 해당 도구는 `ax-projects:{tool}` 이다(작성 계열이 그 도구의 연결에서 기록된다 — #931)")
MASTER_TOOLS = {"start": "issue_start_tool", "finish": "issue_finish_tool",
                "pause": "issue_pause_tool", "cancel": "issue_cancel_tool"}
OP_KO = {"start": "시작", "finish": "마감", "pause": "보류", "cancel": "취소"}


def requester_is_master(project: str) -> bool:
    """프로젝트 `config.yaml` 의 `requester` 가 `master` 인가 (`#931`). 못 읽으면 예외 — 호출자가 거절한다."""
    from master.context_search.paths import resolve
    from master.projects.config import ProjectConfig
    return bool(ProjectConfig.load(resolve(project).config).requester_is_master)


def requester_gate(op: str, project: str, *, check, log: Log) -> dict | None:
    """`requester: master` 프로젝트면 거절(dict), 아니면 None. 판정 실패도 거절이다(fail-closed)."""
    try:
        is_master = bool(check(project))
    except Exception as e:                              # noqa: BLE001 — 설정·경로 해석
        return refuse(log, "requester", f"프로젝트 {project} 의 요청자 설정을 못 읽었다 — {type(e).__name__}: {e} "
                                        f"· 판정할 수 없어 기록하지 않는다", project=project)
    if is_master:
        return refuse(log, "requester", MASTER_ONLY_WHY.format(
            project=project, op=OP_KO.get(op, op), tool=MASTER_TOOLS.get(op, "issue_*_tool")),
            project=project, requester="master")
    log("requester", f"요청자 판정 — {project} 는 requester: master 가 아니다 · 통과")
    return None


def _remote_setup(op: str, project: str, issue_id, *, getter=None, noter=None, injected=None,
                  lock_root=None, events_path=None, logf=None, need_lock: bool = False,
                  requester_check=None):
    """원격 호출의 공통 준비 — `(Log, 잠금 루트, 거절 | None)`.

    [중요] 프로젝트가 비면 거절한다 — 원격 호출이 AXCluster 로 「가정」되면 남의 잠금을 건드린다.
    대역 주입 실행(getter·noter 등)이 `lock_root` 를 안 주면 잠금·추적을 쓰지 않는다(`NO_LOCK`) —
    pause·cancel 은 잠금이 본체라 거절한다. 흐름 로그는 `<프로젝트 트윈>/issue_flow.jsonl`.
    🔴 `#931` — `requester: master` 프로젝트는 잠금 위치를 풀기 **전에** 거절한다(`requester_gate`).
    운영 실행의 판정은 `requester_is_master`(설정 읽기), 대역 주입 실행은 `requester_check=` 를 줄 때만 본다.
    """
    if injected is None:
        injected = getter is not None or noter is not None
    try:
        n = int(issue_id)
        if n <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return None, None, {"ok": False, "issue_id": issue_id, "step": "input",
                            "why": f"일감 번호가 아니다 — {issue_id!r}", "log": []}
    proj = (project or "").strip()
    ev = events_path
    if ev is None and not injected and proj:
        try:
            ev = project_root(proj) / EVENTS_NAME
        except Exception as e:                          # noqa: BLE001
            print(f"[issue_infra] [주의] 이벤트 경로를 못 풀었다: {e}", file=sys.stderr)
    log = Log(op, n, events_path=ev, logf=logf, tag="issue_infra")
    if not proj:
        return log, None, refuse(log, "project", "project 가 비었다 — 원격 일감 흐름은 프로젝트를 싣는다")
    chk = requester_check if requester_check is not None else (None if injected else requester_is_master)
    if chk is not None:
        bad = requester_gate(op, proj, check=chk, log=log)
        if bad:
            return log, None, bad
    try:
        lroot = resolve_lock(lock_root, injected, proj)
    except Exception as e:                              # noqa: BLE001
        return log, None, refuse(log, "lock", f"잠금 위치를 못 풀었다 — {type(e).__name__}: {e}", project=proj)
    if need_lock and lroot is NO_LOCK:
        return log, None, refuse(log, "lock", "대역 주입 실행에 lock_root 가 없다 — 운영 잠금을 건드리지 않는다",
                                 project=proj)
    log("setup", f"프로젝트 {proj} · 잠금 {'미사용(대역)' if lroot is NO_LOCK else lroot}")
    return log, lroot, None
