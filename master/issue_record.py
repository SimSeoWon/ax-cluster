"""일감 마감 기록 계층 — 추적 등록·후속 처리·잠금 해제/실측 점유·Redmine 기록·닫기 뒤 맵 갱신 (`#1238`).

`issue_infra` 의 「종료」 구획에서 본문 그대로 옮겼다(H7 판정 02). 검증된 범위·잠금 상태·훅을 입력으로 받는다.
코드 변경 마감(`finish_record`)과 무변경 마감(`finish_no_code_record`) 진입점은 각각 유지한다.
의존은 `issue_common` 뿐이다 — `issue_infra`·원격 진입점을 import 하지 않는다.
기존 이름(`issue_infra.finish_record`·`issue_infra.FINISH_NOTE` 등)은 `issue_infra` 가 같은 객체로 다시 노출한다.
"""
from __future__ import annotations

import shlex
from functools import partial

from master.issue_common import NO_LOCK, Log, call_redmine, lock_logf

FINISH_NOTE = ("리뷰 요청: `{base}..{end}` (커밋 {n}건) · main 적용 `{end12}` · 브랜치 `{branch}` 삭제{deleted}\n"
               "{commits}\n"
               "마감 추적: {track}\n"
               "일감 잠금: {lock}\n"
               "일감 상태: {state}")
# `#889` (사용자 결정 2026-11-06·11-07) — main 적용 = 「완료」. 마감 추적 등록이 성공해야 닫는다(잠금 해제와 같은 조건).
CLOSE_STATUS, CLOSE_RATIO = "완료", 100
# `#1195` — 마감 뒤 실측이 남아 잠금을 실측 점유로 옮겼을 때의 노트 문구
VERIFY_LOCK_TEXT = ("실측 점유({ids}) — 실측이 끝날 때까지 다른 일감 시작이 거절된다. 실측 뒤 plan_transition "
                    "충족이면 풀리고, 실패면 「실측 실패」로 같은 일감에 태스크를 더한다")
STATE_CLOSE = "「완료」·100 — main 적용으로 마감(#889). 리뷰는 끝나는 대로 이 일감에 노트로만 붙는다"
STATE_OPEN = "열어 둔다 — 마감 추적 등록이 실패해 닫지 않았다(리뷰가 이어지지 않은 채 닫히지 않게)"
STATE_CLOSE_FAIL = "닫기 실패 — {why}. 사람이 확인한다(main 적용은 끝났다)"
TRACK_OK = ("라운드 {round} 에 해시 {n}개 등록{already} — 해시별 커밋 리뷰가 끝날 때마다 이 일감에 진행 노트가 "
            "남고, 모두 끝나면 `{base12}..{end12}` 종합 리뷰 1회의 결과가 노트로 남는다")
TRACK_FAIL = "등록 실패 — {why}. 해시별·종합 리뷰가 이 일감에 이어지지 않는다"
# `#1282` — 연결 확정 H 의 재검사는 묻고 동의 뒤에만 돈다(상용 LLM · 상태 기록은 사람, #1116)
HEALTH_ASK = "연결된 확정 H {n}건({ids}) — 대상 파일 {m}개를 재검사할까요? (파일당 상용 LLM 1회 · 동의 뒤에만)"


def default_health_hook(root, issue_id, *, base: str, end: str) -> dict:
    """`#1137` — 마감 범위를 트윈 루트 `health_week.json` 에 적는다(git 은 주말 배치가 푼다)."""
    from master.batch import health
    return health.add_range(root, issue=issue_id, base=base, end=end)


def default_structure_hook(issue_id, *, repo, base: str, end: str, body_get=None) -> dict:
    """Report the LLM-free structure delta of the closing range (`#1138`).

    Read AXCluster's twin regardless of the mounted project: it reads this
    flow's own diagnostics only. A plan-body read failure leaves every
    accepted H as unplanned and says so.
    """
    from master import health_delta as hd
    from master import health_warnings as hw
    from master.context_search.paths import resolve
    planned, note = [], ""
    if body_get is not None:
        try:
            planned = hw.plan_target_files(body_get(issue_id))
        except Exception as e:                          # noqa: BLE001 — 판정 근거만 빠진다
            note = f" (플랜 대상 칸을 읽지 못함 — {type(e).__name__}: 계획 포함 판정 없음)"
    delta = hd.structure_delta(resolve("AXCluster"), repo, base, end, planned=planned)
    head, sep, rest = hd.render(delta).partition("\n")      # 안내는 요약 줄에 — 항목 줄에 섞지 않는다(#1260)
    return {"ok": True, "summary": hd.summary(delta) + note, "text": head + note + sep + rest, "delta": delta}


def structure_report(hook, issue_id, *, repo, base: str, end: str, body_get, log: Log) -> dict | None:
    """Run the structure hook and never let it block the closing (`#1138`).

    Return None without a hook. Turn an exception or a malformed result
    into a one-line skip notice.
    """
    if hook is None:
        return None
    try:
        got = hook(issue_id, repo=repo, base=base, end=end, body_get=body_get)
        if not isinstance(got, dict) or not isinstance(got.get("text"), str) or not got["text"].strip():
            raise TypeError(f"반환 형식 오류 {got!r}"[:200])
    except Exception as e:                              # noqa: BLE001 — 마감을 막지 않는다
        why = " ".join(str(e).split())                  # 생략은 한 줄이다(#1260)
        got = {"ok": False, "summary": f"구조 증감 생략 — {type(e).__name__}: {why}"[:300]}
        got["text"] = got["summary"]
    log("structure", got["summary"] if got.get("summary") else got["text"].splitlines()[0])
    return got


def default_health_link_hook(issue_id, *, project: str) -> dict:
    """`#1282` — 이 일감에 연결된 확정 H(읽기만)."""
    from master import health_marks as hm
    from master.context_search.paths import resolve
    return hm.linked_for_issue(resolve(project), int(issue_id))


def health_ask(hook, issue_id, *, project: str, repo, log: Log) -> tuple:
    """Build the re-check question for linked accepted H (`#1282`).

    Return `(health_ask | None, note line)`. Nothing is asked when no H is
    linked; a failure becomes a one-line skip notice and never blocks the
    closing.
    """
    if hook is None:
        return None, ""
    try:
        got = hook(issue_id, project=project)
        if not isinstance(got, dict) or not got.get("ok"):
            raise RuntimeError(got.get("reason") if isinstance(got, dict) else f"반환 형식 오류 {got!r}"[:200])
    except Exception as e:                              # noqa: BLE001 — 마감을 막지 않는다
        line = f"연결 H 재검사 권고 생략 — {type(e).__name__}: {' '.join(str(e).split())}"[:300]
        log("health", line)
        return None, line
    items = got.get("items") or []
    if not items:
        return None, ""
    ids, files = [x["id"] for x in items], list(got.get("paths") or ())
    if not files:                                       # #1306 H — 파일 목록이 비면 항목 path 로 보완
        files = list(dict.fromkeys(x["path"] for x in items if isinstance(x.get("path"), str) and x["path"]))
    if not files:
        line = f"연결 확정 H {', '.join(ids)} — 재검사 권고 생략(대상 파일 없음)"
        log("health", line)
        return None, line
    py = f"AX_PROJECTS_ROOT={repo} {repo}/.venv/bin/python -m master.health_check"
    ask = {"items": items, "calls": len(files),
           "question": HEALTH_ASK.format(n=len(ids), ids=", ".join(ids), m=len(files)),
           "command": f"{py} run {project} --paths {shlex.join(files)}",
           "after": f"{py} linked {project} {int(issue_id)}"}
    line = (f"연결 확정 H {', '.join(ids)} — 재검사 권고(파일 {len(files)}개, 동의 뒤) · "
            f"판정 조회 `health_check linked {project} {int(issue_id)}` · 고침 기록은 사람")
    log("health", line)
    return ask, line


def default_register(root, issue_id, **kw) -> dict:
    from master.context_synth import issue_track as it
    return it.register(root, issue_id, **kw)


def default_link(root, issue_id, **kw) -> dict:
    from master.context_synth import issue_link as il
    return il.link_round(root, issue_id, **kw)


def finish_record(issue_id, *, project: str, track_root_fn, lroot, lock_held: bool, base: str, end: str,
                  commits: list, branch: str, deleted: str, register, link, noter, log: Log,
                  done: list, problems: list, by: str, map_hook=None, health_hook=None, fixes_hook=None,
                  body_get=None, live=None, structure=None, health_line: str = "") -> dict:
    """종료의 기록 쪽 — 마감 추적 등록 → 리뷰 연결 → 잠금 해제(등록 성공 시만) → 「리뷰 요청」 노트 + 닫기.

    `#982` T5 — `map_hook(issue_id, logf=)` 를 주면 **닫기가 성공한 뒤에만** 부른다(웨이파인더 노드면 그
    Root 맵을 갱신한다 — `wayfinder.on_node_closed`). 결과는 반환의 `map` 에 싣는다. [중요] 맵 갱신 실패는
    마감을 되돌리지도 `problems` 에 넣지도 않는다 — 일감은 이미 main 에 적용돼 닫혔고, 맵은 그 사실을 뒤따르는
    기록이다. 대신 `[주의]` 로그와 `map.ok=False` 로 드러내 사람이 `wayfinder_sync_tool` 로 다시 맞춘다.
    지금은 마스터 로컬 흐름(`issue_flow.finish`)만 넘긴다 — `.33` 표면(`infra_finish`)은 후속 일감이다.

    🔴 `#889` — 등록이 성공하면 같은 Redmine 갱신에서 「완료」·100 으로 닫는다(main 적용 = 마감). 등록이 실패하면
    열어 둔다. 닫기가 거절·실패하면(예: 잠금 해제 실패로 관문이 막음) 노트만 다시 보내 기록을 남기고
    `problems` 에 적는다 — push 는 되돌리지 않는다.

    `commits` 는 `"<40자리 sha> <제목>"` 줄 목록(순서대로). `track_root_fn()` 은 추적 루트를 돌려주거나
    예외를 던진다(등록 실패로 다룬다). `done`·`problems` 에 이어서 적는다.
    [중요] 등록이 실패하면 잠금을 풀지 않는다 — 리뷰가 어디에도 이어지지 않은 채 세션이 다음
    일감으로 가는 조용한 유실을 막는다. 노트·`why` 가 그 사실을 말한다.
    """
    n = int(issue_id)
    registered, track_round, track_text, root = _track_register(
        n, project=project, track_root_fn=track_root_fn, lroot=lroot, lock_held=lock_held, base=base, end=end,
        commits=commits, register=register, log=log, done=done, problems=problems, by=by)
    fixes = None
    if registered:
        _after_register(root, n, base=base, end=end, health_hook=health_hook, link=link, log=log, done=done,
                        problems=problems)
        if fixes_hook is not None:
            fixes = _run_fixes(fixes_hook, root, n, base=base, end=end, branch=branch, round=track_round,
                               log=log, problems=problems, body_get=body_get)
    lock_text = _finish_lock_text(lroot, n, lock_held=lock_held, registered=registered, round=track_round,
                                  log=log, done=done, problems=problems, by=by, live=live)
    note = partial(_finish_note, base=base, end=end, commits=commits, branch=branch, deleted=deleted,
                   track=track_text, lock=lock_text, fixes=fixes, live=live, structure=structure,
                   health_line=health_line)
    closed, res = _close_or_note(noter, issue_id, close=registered, note=note, log=log, done=done,
                                 problems=problems)
    map_result = _run_map(map_hook, n, log=log, done=done, unchanged=True) if closed else None
    return {"registered": registered, "round": track_round, "lock_released": "release" in done,
            "verify_held": "verify" in done,
            "closed": closed, "redmine": res, "map": map_result, "fixes": fixes}


def _track_register(n: int, *, project: str, track_root_fn, lroot, lock_held: bool, base: str, end: str,
                    commits: list, register, log: Log, done: list, problems: list, by: str) -> tuple:
    """마감 추적 등록 — `(registered, round, 노트의 추적 문단, 추적 루트)`. 실패는 `problems` 에 적는다."""
    from master import issue_lock as IL
    hashes = [c[:40] for c in commits]
    root = None
    try:
        root = track_root_fn()
        extra = {}
        if lock_held and lroot is not NO_LOCK:          # `#920` — 잠금의 작성 계열을 라운드로 나른다
            rec = IL.current(lroot)
            if rec and rec.get("issue_id") == n and rec.get("authors"):
                extra["authors"] = list(rec["authors"])
                log("author", f"작성 계열 {extra['authors']}")
        reg = register(root, n, project=project, base=base, end=end, hashes=hashes,
                       by=by, logf=lambda line: log("track", line), **extra)
        if not isinstance(reg, dict):
            raise RuntimeError(f"등록 반환 형식 오류: {reg!r}"[:200])
        if reg.get("ok"):
            done.append("register")
            log("register", f"라운드 {reg.get('round')} · 해시 {len(hashes)}개"
                            + (" (이미 등록)" if reg.get("already") else "") + f" · {root}")
            return True, reg.get("round"), TRACK_OK.format(
                round=reg.get("round"), n=len(hashes),
                already=" (같은 범위가 이미 등록돼 있었다)" if reg.get("already") else "",
                base12=base[:12], end12=end[:12]), root
        why = f"{reg.get('reason', '?')}: {reg.get('why', '')}"
        problems.append(f"마감 추적 등록: {why}")
        log("register", f"거절 — {why}")
    except Exception as e:                              # noqa: BLE001 — IssueTrackError·경로 해석 포함
        why = f"{type(e).__name__}: {e}"
        problems.append(f"마감 추적 등록: {why}")
        log("register", f"실패 — {why}")
    return False, None, TRACK_FAIL.format(why=why), root


def _after_register(root, n: int, *, base: str, end: str, health_hook, link, log: Log, done: list,
                    problems: list) -> None:
    """등록 뒤 훅 — 주말 건강도 주간 목록(`#1137`, 실패해도 조용히) → 리뷰 연결(실패는 `problems`)."""
    if health_hook is not None:                         # `#1137` — 주말 건강도 주간 목록에 범위를 쌓는다
        try:
            hk = health_hook(root, n, base=base, end=end)
            log("health", f"주간 목록에 범위 수집 · 풀지 않은 범위 {hk.get('ranges', '?')}")
        except Exception as e:                          # noqa: BLE001 — 마감을 막지 않는다
            log("health", f"[주의] 주간 목록 수집 실패 — {type(e).__name__}: {e} · 마감은 계속")
    try:                                                # 색인기가 이미 넣은 해시를 줍는다
        lk = link(root, n, logf=lambda line: log("link", line))
        if isinstance(lk, dict) and lk.get("ok"):
            done.append("link")
            log("link", f"이음 {len(lk.get('linked') or [])} · 큐에 없음 {len(lk.get('untouched') or [])}")
        else:
            why = (lk.get("why") or lk.get("reason") or lk.get("errors")) if isinstance(lk, dict) \
                else f"반환 형식 오류 {lk!r}"
            problems.append(f"리뷰 연결: {str(why)[:200]}")
            log("link", f"[주의] 실패 — {str(why)[:200]} · 다음 동기화 회차가 다시 잇는다")
    except Exception as e:                              # noqa: BLE001
        problems.append(f"리뷰 연결: {type(e).__name__}: {e}")
        log("link", f"[주의] 예외 — {type(e).__name__}: {e} · 다음 동기화 회차가 다시 잇는다")


def verify_items(live) -> list[dict]:
    """`#1195` — 실측 대기 중 자리를 쥘 항목(「실측: 마감 뒤」·표지 없음). 「실측: #N」 은 넘겨받기로 간다."""
    return [dict(i) for i in (live or []) if not str(i.get("when") or "").startswith("#")]


def _release_lock(lroot, n: int, *, why: str, log: Log, done: list, problems: list, by: str,
                  live=None) -> tuple:
    """일감 잠금 해제(op=finish) — `(ok, 실패 사유)`. `finish_record`·`finish_no_code_record` 공용.

    🔴 `#1195` — 마감 뒤 실측이 남았으면(`live`) 풀지 않고 실측 점유로 옮긴다(`done` 에 `verify`).
    실측이 끝날 때까지 다른 일감 시작이 거절된다 — 세션이 바뀌어도 그 일감이 자리를 쥔다.
    """
    from master import issue_lock as IL
    hold = verify_items(live)
    if hold:
        try:
            got = IL.hold_verify(lroot, n, hold, by=by, why=why, logf=lock_logf(log))
        except Exception as e:                          # noqa: BLE001
            got = {"ok": False, "why": f"{type(e).__name__}: {e}"}
        if got.get("ok"):
            done.append("verify")
            log("release", f"실측 점유로 전환 — {', '.join(i['id'] for i in hold)} · "
                           "실측 뒤 충족이면 풀리고, 실패면 같은 일감에 태스크를 더한다")
            return True, ""
        problems.append(f"실측 점유: {got.get('why')}")
        log("release", f"[주의] 실측 점유 실패 — {got.get('why')}")
        return False, got.get("why")
    try:
        rel = IL.release(lroot, n, op="finish", by=by, why=why, logf=lock_logf(log))
    except Exception as e:                              # noqa: BLE001
        rel = {"ok": False, "why": f"{type(e).__name__}: {e}"}
    if rel.get("ok"):
        done.append("release")
        log("release", f"잠금 해제({rel.get('was', '?')}→없음)")
        return True, ""
    problems.append(f"잠금 해제: {rel.get('why')}")
    log("release", f"실패 — {rel.get('why')}")
    return False, rel.get("why")


def pass_handover(lroot, n: int, *, live, log: Log, problems: list, by: str) -> list[str]:
    """`#1195` — 마감 잠금 단계 뒤 「실측: #N」 넘기기. 노트에 붙일 줄 목록을 돌려준다.

    ① N 의 「실측: #K」 항목을 K 마감 때 넘겨받도록 적는다(점유 0) ② N 이 넘겨받은 다른 일감 M 의 항목을
    꺼내 M 의 실측 점유로 옮긴다 — N 마감이 그 실측의 차례다. 실패는 `problems` 에 적고 마감은 그대로다.
    """
    from master import issue_lock as IL
    if lroot is NO_LOCK:
        return []
    lines: list[str] = []
    later: dict[int, list] = {}
    for i in live or []:
        when = str(i.get("when") or "")
        if when.startswith("#") and when[1:].isdigit():
            later.setdefault(int(when[1:]), []).append(i)
    # `#1299` R886-2·R887-3 — 예외는 일감(k·m)마다 가둔다: 한 건의 예외가 나머지 넘김·넘겨받기를 건너뛰지 않는다
    for k, items in sorted(later.items()):
        ids = ", ".join(i["id"] for i in items)
        try:
            noted = IL.note_handover(lroot, k, n, items, by=by, logf=lock_logf(log))
        except Exception as e:                          # noqa: BLE001 — 거절과 같이 적고 다음 k 로
            noted = {"ok": False, "why": f"{type(e).__name__}: {e}"}
        if noted.get("ok"):
            lines.append(f"실측 넘김: {ids} → #{k} 마감 때 실측 차례")
        else:                                           # #1263 — 거절을 성공 문구로 적지 않는다
            problems.append(f"실측 넘김 #{k}: {noted.get('why')}")
            lines.append(f"[주의] 실측 넘김 실패: {ids} → #{k} — {noted.get('why')}")
    try:
        got = IL.take_handover(lroot, n, by=by, logf=lock_logf(log))
    except Exception as e:                              # noqa: BLE001 — 꺼내지 못했으면 장부는 그대로다
        got = []
        problems.append(f"넘겨받기: {type(e).__name__}: {e}")
        lines.append(f"[주의] 넘겨받기 실패 — {type(e).__name__}: {e}")
    for m in sorted({i["issue_id"] for i in got}):
        items = [i for i in got if i["issue_id"] == m]
        ids = ", ".join(i["id"] for i in items)
        try:
            held = IL.hold_verify(lroot, m, items, by=by, why=f"#{n} 마감 — 넘겨받은 실측 차례",
                                  logf=lock_logf(log))
        except Exception as e:                          # noqa: BLE001 — 아래에서 장부에 되돌린다
            held = {"ok": False, "why": f"{type(e).__name__}: {e}"}
        if held.get("ok"):
            lines.append(f"#{m} {ids} 실측 차례 — #{m} 가 실측 점유를 쥔다(실측 뒤 충족·실패로 정리)")
            continue
        # #1263 — 꺼낸 항목을 넘겨받기 장부에 되돌려 다음 마감·사람이 이어받게 한다(유실 금지)
        try:                                            # `#1299` R886-1·R887-2 — 되돌림 예외도 이 m 에 가둔다
            back = IL.note_handover(lroot, n, m, items, by=by, why=f"#{n} 마감 — 실측 점유 실패로 되돌림",
                                    logf=lock_logf(log))
        except Exception as e:                          # noqa: BLE001
            back = {"ok": False, "why": f"{type(e).__name__}: {e}"}
        kept = "넘겨받기 장부에 되돌림" if back.get("ok") else f"되돌림도 실패 — {back.get('why')}"
        problems.append(f"넘겨받은 실측 #{m}: {held.get('why')} · {kept}")
        lines.append(f"[주의] #{m} {ids} 실측 점유 실패 — {held.get('why')} · {kept}")
    for line in lines:
        log("handover", line)
    return lines


def handover_preview(lroot, n: int, *, live, log: Log) -> dict | None:
    """`#1200` — 마감 미리보기용: 이 마감이 일으킬 실측 넘김을 읽기만 해 보인다(장부 무변경).

    `incoming` 은 다른 일감이 「실측: #N」 으로 넘겨 둔 항목(마감하면 그 일감이 실측 점유를 쥔다),
    `outgoing` 은 이 일감의 「실측: #K」 항목(마감하면 #K 마감 때로 넘어간다)이다. 둘 다 없으면 None —
    응답 필드·로그를 남기지 않는다. 장부를 못 읽으면 `error` 와 [주의] 로그로 보인다(미리보기는 그대로).
    """
    from master import issue_lock as IL
    if lroot is NO_LOCK:                                # #1265 R784-1 — 실제 pass_handover 도 [] 다
        return None
    outgoing = [{"to": int(str(i.get("when"))[1:]), "id": i["id"], "item": i.get("item", "")}
                for i in live or []
                if str(i.get("when") or "").startswith("#") and str(i.get("when"))[1:].isdigit()]
    incoming, error = [], ""
    try:
        incoming = [{"issue_id": i["issue_id"], "id": i["id"], "item": i.get("item", "")}
                    for i in IL.peek_handover(lroot, n)]
    except Exception as e:                              # noqa: BLE001 — 미리보기는 막지 않고 알린다
        error = f"{type(e).__name__}: {e}"
    lines = []
    for m in sorted({i["issue_id"] for i in incoming}):
        ids = ", ".join(i["id"] for i in incoming if i["issue_id"] == m)
        lines.append(f"마감하면 #{m} {ids} 실측 차례 — #{m} 가 실측 점유를 쥔다")
    for k in sorted({i["to"] for i in outgoing}):
        ids = ", ".join(i["id"] for i in outgoing if i["to"] == k)
        lines.append(f"마감하면 {ids} → #{k} 마감 때 실측 차례")
    if error:
        lines.append(f"[주의] 넘겨받을 실측을 못 읽었다 — {error}")
    for line in lines:
        log("handover", line)
    if not lines:
        return None
    out = {"incoming": incoming, "outgoing": outgoing, "lines": lines}
    if error:
        out["error"] = error
    return out


def _release_lock_text(lroot, n: int, *, why: str, plain: str, log: Log, done: list, problems: list, by: str,
                       live=None) -> tuple:
    """`#1240` — 잠금 해제 뒤 처리 공용: `_release_lock` → 잠금 문구 → 인계 줄. `(해제 성공, 잠금 문구)`.

    해제할지(대역 실행·잠금 기록 없음·등록 실패)는 호출자가 정한다. 실패면 「해제 실패 — 사유」, 실측 점유로
    옮겼으면 `VERIFY_LOCK_TEXT`, 아니면 호출자의 일반 해제 문구 `plain` 이다. 성공했을 때만 `pass_handover`
    줄을 「\\n- 」로 붙인다. `_finish_lock_text`·`finish_no_code_record` 공용.
    """
    ok, reason = _release_lock(lroot, n, why=why, log=log, done=done, problems=problems, by=by, live=live)
    if not ok:
        return False, f"해제 실패 — {reason}"
    text = (VERIFY_LOCK_TEXT.format(ids=", ".join(i["id"] for i in verify_items(live))) if "verify" in done
            else plain)
    extra = pass_handover(lroot, n, live=live, log=log, problems=problems, by=by)
    return True, text + "".join(f"\n- {x}" for x in extra)


def _finish_lock_text(lroot, n: int, *, lock_held: bool, registered: bool, round, log: Log,  # noqa: A002
                      done: list, problems: list, by: str, live=None) -> str:
    """`finish_record` 의 잠금 단계 — 등록이 성공했을 때만 푼다. 노트의 잠금 문구를 돌려준다."""
    if lroot is NO_LOCK:
        return "미사용(대역 실행)"
    if not lock_held:
        log("release", "잠금 기록 없음 — 해제할 것 없음")
        return "기록 없음 — 해제할 것 없음(#883 이전 시작)"
    if not registered:
        log("release", "[중요] 등록 실패 — 잠금 유지")
        return "유지 — 마감 추적 등록이 실패해 풀지 않았다(리뷰가 이어지지 않은 채 다음으로 가지 않게)"
    _, text = _release_lock_text(lroot, n, why=f"마감 추적 라운드 {round} 등록",
                                 plain="해제(finish) — 다음 일감을 시작할 수 있다", log=log, done=done,
                                 problems=problems, by=by, live=live)
    return text


def _finish_note(state: str, *, base: str, end: str, commits: list, branch: str, deleted: str, track: str,
                 lock: str, fixes, live=None, structure=None, health_line: str = "") -> str:
    """`finish_record` 의 「리뷰 요청」 노트 — `state` 문단만 닫기 결과에 따라 다르다."""
    from master import plan_checklist as PC
    lines = "\n".join(f"- `{c[:12]}` {c[41:]}" for c in commits)
    pending = PC.live_line(live or [])
    return FINISH_NOTE.format(base=base, end=end, n=len(commits), end12=end[:12], branch=branch,
                              deleted=deleted, commits=lines, track=track, lock=lock, state=state) \
        + (f"\n{fixes['line']}" if fixes and fixes.get("line") else "") \
        + (f"\n{pending}" if pending else "") \
        + (f"\n{structure['text']}" if structure and structure.get("text") else "") \
        + (f"\n{health_line}" if health_line else "")


def _close_or_note(noter, issue_id, *, close: bool, note, log: Log, done: list, problems: list) -> tuple:
    """노트 + 「완료」·100 닫기(`close`), 아니면 열어 둔 채 노트만 — `(closed, Redmine 응답)`.

    닫기가 거절·실패하면 노트만 다시 보내 기록을 남기고 `problems` 에 적는다(`#889`).
    """
    closed = False
    if close:
        res = call_redmine(noter, issue_id, notes=note(STATE_CLOSE),
                           status_name=CLOSE_STATUS, done_ratio=CLOSE_RATIO)
        if res.startswith("[주의]"):
            problems.append(f"Redmine 닫기: {res}")
            log("close", f"[주의] 「{CLOSE_STATUS}」 실패 — {res}")
            # 거절이면 노트도 안 붙었다 — 기록은 남긴다(노트만)
            res = call_redmine(noter, issue_id, notes=note(STATE_CLOSE_FAIL.format(why=res[:300])))
        else:
            closed = True
            done.append("close")
            log("close", f"「{CLOSE_STATUS}」·{CLOSE_RATIO} — main 적용으로 마감(#889)")
    else:
        res = call_redmine(noter, issue_id, notes=note(STATE_OPEN))
        log("close", "열어 둔다 — 마감 추적 등록 실패")
    if res.startswith("[주의]"):
        problems.append(f"Redmine: {res}")
        log("redmine", f"기록 실패 — {res}")
    else:
        done.append("redmine")
        log("redmine", "리뷰 요청 노트")
    return closed, res


def _run_map(map_hook, n: int, *, log: Log, done: list, unchanged: bool = False):
    """`#982` T5 — 닫힌 뒤의 웨이파인더 맵 갱신. 실패해도 마감은 그대로(`[주의]` 로그 · `ok=False`).

    `finish_record`·`finish_no_code_record` 공용 — `unchanged` 면 변화 없음을 로그에 붙인다.
    """
    if map_hook is None:
        return None
    try:
        got = map_hook(n, logf=lambda line: log("map", line))
    except Exception as e:                               # noqa: BLE001
        got = {"ok": False, "why": f"{type(e).__name__}: {e}"}
    if not isinstance(got, dict):
        got = {"ok": False, "why": f"맵 갱신 반환 형식 오류 {got!r}"[:200]}
    if got.get("skipped"):
        log("map", f"건너뜀 — {got['skipped']}")
    elif got.get("ok"):
        done.append("map")
        log("map", "웨이파인더 맵 갱신" + (" (변화 없음)" if unchanged and got.get("changed") is False else ""))
    else:
        log("map", f"[주의] 맵 갱신 실패 — {str(got.get('why'))[:300]} · 마감은 그대로 · "
                   "wayfinder_sync_tool 로 다시 맞춘다")
    return got


def _run_fixes(hook, root, n: int, *, base: str, end: str, branch: str, round, log, problems: list,  # noqa: A002
               body_get=None):
    """`#1169` — 마감 범위 트레일러(`Fixes-Review:`)로 고친 원본 R 항목을 applied 로. 마감은 되돌리지 않는다.

    훅은 `review_fixes.on_finish` 계약(`line`·`ok`)을 따른다. 충돌·거절·재시도 대기·기록 실패는 `problems`
    한 줄로 알리고, 재시도는 주기 동기화(`issue_progress`)가 라운드의 `fixes` 를 보고 한다.
    """
    try:
        got = hook(root, n, base=base, end=end, branch=branch, round=round, logf=lambda line: log("fixes", line))
    except Exception as e:                              # noqa: BLE001 — 마감을 막지 않는다
        got = {"ok": False, "line": f"리뷰 지적 처리: [주의] 예외 — {type(e).__name__}: {e}"[:300]}
    if not isinstance(got, dict):
        got = {"ok": False, "line": f"리뷰 지적 처리: [주의] 반환 형식 오류 {got!r}"[:300]}
    if got.get("line"):
        log("fixes", got["line"])
    if not got.get("ok", True):
        problems.append((got.get("line") or "리뷰 지적 처리: 실패")[:400])
    warn = _review_items_warning(body_get, n, got)
    if warn:                                            # `#1176` — 경고만: problems·ok 를 바꾸지 않는다
        log("fixes", warn)
        got["review_items"] = warn
        got["line"] = f"{got['line']} · {warn}" if got.get("line") else f"리뷰 지적 처리: {warn}"
    return got


def _review_items_warning(body_get, n: int, got: dict) -> str:
    """`#1176` — 본문 `Review-Items` 중 범위 트레일러에 없는 항목 한 줄. 대조할 것이 없으면 ""."""
    if body_get is None:
        return ""
    from master.context_synth import review_fixes as RF
    try:
        body = body_get(n)
    except Exception as e:                              # noqa: BLE001 — 경고 경로가 마감을 막지 않는다
        return f"[주의] 본문을 못 읽어 {RF.REVIEW_ITEMS} 대조를 하지 못했다 — {type(e).__name__}: {e}"[:300]
    return RF.missing_line(body, got)


NO_CODE_NOTE = ("코드 무변경 마감(분류 {category}, #1123): `{branch}` 에 main 이후 커밋 0 — push·main 전진·"
                "마감 추적 등록·리뷰 연결은 해당 없다(건너뜀) · 브랜치 `{branch}` 삭제{deleted} · 잠금 {lock}\n\n"
                "{state}")
# `#1265` R652-2·R651-1 — 상태 문구는 분기마다 하나만 붙인다(「완료」와 「열어 둔다」가 한 노트에 섞이지 않게)
NO_CODE_CLOSE = "「완료」·100 — 판정 결과는 이 일감의 노트·본문이 정본이다"
NO_CODE_OPEN = "열어 둔다 — 잠금을 풀지 못했다"
NO_CODE_CLOSE_FAIL = "닫기 실패 — {why}. 사람이 확인한다"


def finish_no_code_record(issue_id, *, category: str, branch: str, deleted: bool, lroot, lock_held: bool, noter,
                          log: Log, done: list, problems: list, by: str, map_hook=None, live=None) -> dict:
    """`#1123` — 커밋 0 인 코드 무변경(verify) 일감 종료의 기록 쪽: 잠금 해제 → 「완료」·100 노트 → `map_hook`.

    등록할 커밋 범위가 없으므로 `finish_record` 의 추적 등록·리뷰 연결은 없다. 잠금 해제가 실패하면 닫지 않는다
    (완료 관문이 어차피 거절한다 — 노트만 남긴다). 맵 갱신 실패는 마감을 되돌리지 않는다(`finish_record` 와 같은 규칙).
    지금은 마스터 로컬 흐름(`issue_flow.finish`)만 부른다 — `.33` `infra_finish` 는 비범위다.
    """
    n = int(issue_id)
    released = not lock_held or lroot is NO_LOCK
    lock_text = "미사용(대역 실행)" if lroot is NO_LOCK else ("기록 없음" if not lock_held else "")
    if lock_held and lroot is not NO_LOCK:
        released, lock_text = _release_lock_text(lroot, n, why=f"코드 무변경 마감(분류 {category})",
                                                 plain="해제(finish)", log=log, done=done, problems=problems,
                                                 by=by, live=live)

    def note(state: str) -> str:
        return NO_CODE_NOTE.format(category=category, branch=branch, deleted="" if deleted else " 실패",
                                   lock=lock_text, state=state)
    closed = False
    if released:
        res = call_redmine(noter, issue_id, notes=note(NO_CODE_CLOSE), status_name=CLOSE_STATUS,
                           done_ratio=CLOSE_RATIO)
        if res.startswith("[주의]"):
            problems.append(f"Redmine 닫기: {res}")
            log("close", f"[주의] 「{CLOSE_STATUS}」 실패 — {res}")
            # `#1265` R652-3 — 거절이면 노트도 안 붙었다 · 노트만 다시 보낸다(`_close_or_note` 와 같은 규칙)
            res = call_redmine(noter, issue_id, notes=note(NO_CODE_CLOSE_FAIL.format(why=res[:300])))
        else:
            closed = True
            done += ["close", "redmine"]
            log("close", f"「{CLOSE_STATUS}」·{CLOSE_RATIO} — 코드 무변경 마감")
    else:
        res = call_redmine(noter, issue_id, notes=note(NO_CODE_OPEN))
        log("close", "열어 둔다 — 잠금 해제 실패")
    if not closed:
        # R901-1 — 노트만 보낸 갈래도 결과를 남긴다(`_close_or_note` 와 같은 규칙)
        if res.startswith("[주의]"):
            problems.append(f"Redmine: {res}")
            log("redmine", f"기록 실패 — {res}")
        else:
            done.append("redmine")
            log("redmine", "마감 노트(닫지 않음)")

    map_result = _run_map(map_hook, n, log=log, done=done) if closed else None
    return {"lock_released": "release" in done, "verify_held": "verify" in done, "closed": closed, "redmine": res,
            "map": map_result}
