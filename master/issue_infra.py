"""일감 흐름의 인프라 쪽 — 플랜 판정·잠금·마감 추적·Redmine 노트 (`#884` T6). **git 은 고치지 않는다.**

같은 규칙을 두 표면이 쓴다 (사용자 결정 2026-11-04 — 마스터 세션과 `.33` 세션이 똑같이 동작한다):

    마스터 로컬   `ax-projects` MCP → `issue_flow.start/finish/pause/cancel`
                  git(브랜치·push·삭제)은 `issue_flow` 가 하고, 나머지는 이 모듈 함수를 부른다
    `.33` 요청자  `ax-client` → 8101 `POST /api/v1/issue/{start,finish,pause,cancel}` → `infra_*`
                  git 은 요청자가 자기 worktree 에서 하고(`ax-issue` 스킬), 인프라는 기록만 한다
                  (마감 범위만 Gitea 저장소에서 **읽어** 검증한다 — `#933`)

    infra_start(project, N, branch=, start_rev=, check_only=False)
        플랜 판정 → 잠금 확인 → (check_only 면 여기서 끝 · 쓰기 0)
        → 이미 활성이면 기록 없음 · 보류면 재개(잠금 → 「재개」 노트) · 아니면 시작 노트 → 잠금
    infra_finish(project, N, end=, base=, hashes=, subjects=, check_only=False)
        범위 검증·도출(`verify_span` — Gitea 저장소 읽기, `#933`) → (check_only 면 여기서 끝 · 쓰기 0) →
        잠금 보유 확인 → `issue_track.register` → `issue_link.link_round` →
        잠금 해제(op=finish, **등록 성공 시만**) → 「리뷰 요청」 노트(로컬 finish 와 같은 틀)
    infra_pause(project, N, end=)          잠금 보류 → 「보류」 노트
    infra_cancel(project, N, confirm=…)    미리보기(쓰기 0) → (승인 시) 잠금 해제 → 「취소」 노트

[중요] **위치는 프로젝트 트윈 루트다** — 잠금(`issue_lock.json`)·마감 추적(`issue_track.json`)·
흐름 로그(`issue_flow.jsonl`)가 `master.context_search.paths.resolve(project).root` 아래에 있다.
원격 호출은 프로젝트를 반드시 싣는다(서버가 마운트 관문을 먼저 건다). 마스터 로컬 흐름의 기본은
종전대로 AXCluster 다.
🔴 [중요] **마감 범위는 보고를 믿지 않고 git 에서 확인한다** (`#933`, 사용자 결정 2026-11-11).
`#929` 에서 에이전트가 실재하지 않는 40자리 해시를 `end`·`hashes` 로 넘겼고, 형식만 보던 이 모듈이
그대로 등록해 리뷰가 하루 넘게 멈췄다. 지금은 `infra_finish` 가 등록 전에 프로젝트의 Gitea 저장소
(`config.yaml` `track.bare_path` — 같은 기계, 읽기 전용)에서 ① `end`·`base` 가 실제 커밋인지 ② `base` 가
`end` 의 조상인지 ③ `end` 가 `track.branch`(main)에서 도달 가능한지를 보고, ④ `base..end` 해시·제목을
**git 에서 직접 구한다.** 보고된 `hashes` 가 있으면 구한 것과 대조해 다르면 거절한다. `base` 를 안 주면
잠금의 시작 리비전을 쓴다. **조회 자체가 실패하면 거절한다**(fail-closed — 잠금·일감은 그대로 남는다).
[주의] 미러(`<트윈>/repo`)가 아니라 Gitea 저장소를 본다 — 미러는 push 직후 색인기 fetch 전일 수 있다.
[주의] 대역 주입 실행(테스트)이 `git=` 를 안 주면 검증을 건너뛰고 종전의 형식·일관성 검사만 한다.
🔴 [중요] **`requester: master` 프로젝트는 이 표면을 못 쓴다** (`#931`, 사용자 결정 2026-11-11).
AXCluster 처럼 마스터가 요청자인 프로젝트의 일감은 `ax-projects` MCP(`issue_flow`)로만 시작·마감·보류·
취소한다 — 작성 계열(`authors`)은 그 도구의 clientInfo 에서만 오고, 이 표면으로 들어오면 계열이 비어
리뷰 큐가 같은 계열 리뷰어를 고른다(`#702`·`#929`). 그래서 `infra_*` 넷은 공통 준비(`_remote_setup`)에서
프로젝트 `config.yaml` 의 `requester` 를 읽어 `master` 면 **잠금·추적·Redmine 을 건드리기 전에 거절**한다
(`step: requester` · `check_only` 도 같다). 설정을 못 읽으면 거절한다(fail-closed). 플랜 대행(`plan_*`)은
이 모듈을 거치지 않아 그대로 통과한다. 대역 주입 실행이 `requester_check=` 를 안 주면 판정을 건너뛴다.
[주의] 이 모듈의 노트 문장은 사실만 싣는다 — 자동 경로 글에 명령형을 쓰지 않는다(`CLAUDE.md`).
"""
from __future__ import annotations

from pathlib import Path

# `#1237` — 마감 범위 검증은 issue_span 으로 옮겼다. 기존 이름(`issue_infra.verify_span` 등)은 그대로 쓴다.
from master.issue_span import (  # noqa: F401
    GIT_TIMEOUT, SPAN_MAX, SpanError, _SHA, _run_git, _sha, span_source, verify_span,
)
# `#1238` — 공용 헬퍼는 issue_common, 마감 기록 계층은 issue_record 로 옮겼다. 기존 이름은 그대로 쓴다.
from master.issue_common import NO_LOCK, Log, call_redmine, lock_logf  # noqa: F401
from master.issue_record import (  # noqa: F401
    CLOSE_RATIO, CLOSE_STATUS, FINISH_NOTE, STATE_CLOSE, STATE_CLOSE_FAIL, STATE_OPEN, TRACK_FAIL, TRACK_OK,
    _after_register, _close_or_note, _finish_lock_text, _finish_note, _release_lock, _review_items_warning,
    _run_fixes, _run_map, _track_register, default_health_hook, default_link, default_register,
    finish_no_code_record, finish_record,
)

BRANCH_PREFIX = "issue/"
EVENTS_NAME = "issue_flow.jsonl"
START_NOTE = "작업 시작 리비전: `{rev}` · 브랜치 `{branch}`"
RESUME_NOTE = "재개: 브랜치 `{branch}` (시작 리비전 `{rev}`) — 보류에서 이어서 작업한다"
PAUSE_NOTE = "보류: 브랜치 `{branch}` 유지 (끝 `{end}`), 재개는 issue_start — 잠금을 풀었다"
CANCEL_NOTE = "취소: 잠금 해제 · 브랜치 `{branch}` {fate}\n{commits}"




def branch_name(issue_id) -> str:
    return f"{BRANCH_PREFIX}{int(issue_id)}"


def project_root(project: str) -> Path:
    """프로젝트 트윈 루트 — 잠금·마감 추적·흐름 로그의 자리."""
    from master.context_search.paths import resolve
    return Path(resolve(project).root)


# ── 로그·거절·Redmine 호출 ─────────────────────────────────────────────────────

def refuse(log: Log, step: str, why: str, **extra) -> dict:
    log(step, f"거절 — {why}")
    return {"ok": False, "issue_id": log.issue_id, "step": step, "why": why,
            "log": log.lines, **extra}


def default_getter(issue_id):
    from master import redmine
    return redmine.get_issue(issue_id)


def body_reader(getter, injected: bool):
    """`#1176` — 마감 때 일감 본문을 읽는 함수(`Review-Items` 대조용). 대역 실행이 getter 를 안 주면 None(건너뜀).

    돌려준 함수는 본문 글을 돌려주고, 읽기 실패면 예외를 던진다(호출자가 `[주의]` 한 줄로 바꾼다).
    """
    if getter is None and injected:
        return None
    get = getter or default_getter

    def read(issue_id) -> str:
        iss = get(issue_id)
        if not isinstance(iss, dict) or iss.get("error"):
            raise RuntimeError(str(iss.get("error") if isinstance(iss, dict) else iss)[:200])
        return iss.get("description") or ""
    return read


def checklist_gate(issue_id, *, getter, injected: bool, log: Log, **extra) -> dict | None:
    """`#963` T4 — 개발 완료 체크리스트에 「미확인」이 남았으면 거절(사람에게 묻는다). 두 마감 경로 공용.

    대역 주입 실행이 `getter` 를 안 주면 운영 Redmine 을 읽지 않으려고 판정을 건너뛴다(로그로 남긴다).
    `#1060` — `found` 를 주면 통과 때 실측 대기 목록을 `found["live"]` 에 담는다(마감 노트가 쓴다).
    """
    from master import plan_checklist as PC
    if getter is None and injected:
        log("checklist", "대역 실행 — getter 없음, 체크리스트 판정 생략")
        return None
    v = PC.check(issue_id, getter or PC.default_getter)
    if not v.ok:
        return refuse(log, "checklist", v.why, checklist=v.as_dict(), **extra)
    log("checklist", "통과 — " + (" · ".join(f"{k} {n}" for k, n in v.counts.items()) if v.counts
                                  else "체크리스트 없음(옛 플랜)"))
    return None


def cases_gate(issue_id, *, getter, injected: bool, log: Log, cwd, runner=None, ledger_root=None,
               store_root=None, confirm: bool = False, found: dict | None = None, **extra) -> dict | None:
    """🔴 `#1333` — 스펙의 실측 케이스를 직접 돌려 기대 관측과 맞아야 마감한다. 근거 문장으로는 통과하지 않는다.

    대역 주입 실행이 `runner` 를 안 주면 명령을 돌리지 않고 건너뛴다(로그로 남긴다). 운영 호출은 주입이 없어 늘 돈다.
    `#1337` — 스펙이 승인 당시와 다르면 명령을 돌리지 않고 거절한다(D2). 해석·실행 예외도 step=cases 거절이다.
    통과한 케이스도 케이스별 rc·끝줄을 로그(응답 `log`)에 남긴다. 옛 스펙의 장부 대조는 운영 호출(주입 없음)에서
    운영 장부를, 주입 호출에서는 `ledger_root` 를 준 때만 한다.
    `#1363` — `store_root`(트윈 폴더)를 주면 미리보기가 전부 통과한 결과를 키 다섯 개와 적어 두고, 확정
    (`confirm`) 때 키가 모두 같으면 명령을 다시 돌리지 않고 그 결과를 쓴다(`case_preview`). 저장·조회 실패는
    재사용 없이 지금처럼 실행한다. `store_root` 가 None 이면(대역·잠금 위치 없음) 저장·재사용을 하지 않는다.
    `#1466` — 미리보기도 같은 키의 기록을 쓴다. `master.finish_check` 가 먼저 돌려 둔 결과가 여기로 온다.
    `#1511` — 스펙에 전체 검사가 없으면 더해 돌린다(`case_run.with_sweep`). `found` 를 주면 통과 때 마감이 다시 쓸 기록이
    남아 있는지 `found["stored"]` 에 담는다.
    """
    from master import case_run as CR
    from master import live_test
    if injected and runner is None:
        log("cases", "대역 실행 — runner 없음, 실측 케이스 관문 생략")
        return None
    try:
        got = (getter or default_getter)(issue_id)
        body = got.get("description") or "" if isinstance(got, dict) else ""
        journals = got.get("journals") or [] if isinstance(got, dict) else []
    except Exception as e:                              # noqa: BLE001
        return refuse(log, "cases", f"일감을 읽지 못해 실측 케이스를 확인하지 못했다 — {type(e).__name__}: {e}", **extra)
    try:
        cases, why = CR.from_body(body)
        why = why or CR.spec_approval(issue_id, body, journals, ledger_root=ledger_root, ledger_auto=not injected)
        if why:
            return refuse(log, "cases", why, **extra)
        bare = live_test.unframed(issue_id, [c.command for c in cases], cwd)
        if bare:
            return refuse(log, "cases", f"다른 PC 를 쓰는 시험이 공용 틀을 쓰지 않는다 — {', '.join(bare)}. "
                                        "master/live_test.py 의 main 으로 돌린다 (#1509)", **extra)
        given, cases = len(cases), CR.with_sweep(cases)
        if len(cases) > given:
            log("cases", "스펙에 전체 검사가 없다 — master.sweep 을 더해 돌린다 (#1511)")
        key = _preview_key(issue_id, cwd, body, cases, store_root, log)
        if _preview_reused(store_root, key, log):
            if found is not None:
                found["stored"] = True
            return None
        results = CR.run(cases, cwd=str(cwd) if cwd else None, runner=runner,
                         keep=Path(store_root) / "live" / str(issue_id) / "cases" if store_root else None)
    except Exception as e:                              # noqa: BLE001 — 관문은 구조화된 거절로 끝난다
        return refuse(log, "cases", f"실측 케이스를 돌리지 못했다 — {type(e).__name__}: {e}", **extra)
    for r in results:
        log("cases", f"{r['id']}[{r['level']}] {'시간 초과' if r['rc'] is None else 'rc=' + str(r['rc'])}"
                     f" · {'통과' if r['ok'] else '실패'} · 끝줄 {(r['tail'] or [''])[-1][:160]}"
                     + (f" · 전체 로그 {r['log']}" if r.get("log") else ""))
    line = CR.summary(results)
    log("cases", line)
    if any(not r["ok"] for r in results):
        return refuse(log, "cases", line, cases=results, **extra)
    if not confirm and key is not None:
        stored = _preview_store(store_root, key, results, log)
        if found is not None:
            found["stored"] = stored
    return None


def _preview_key(issue_id, cwd, body: str, cases, store_root, log: Log) -> dict | None:
    """`#1363` — 재사용 키. 저장 위치가 없거나 git 을 못 읽으면 None(재사용 없음)."""
    if store_root is None:
        return None
    from master import case_preview as CP
    from master import spec_block as SB
    key = CP.key(issue_id, cwd, SB.digest(SB.parse(body or "") or ""), cases)
    if key is None:
        log("cases", "미리보기 결과 재사용 키를 못 구했다 — 저장·재사용 없이 실행")
    return key


def _preview_reused(store_root, key, log: Log) -> bool:
    """확정 때 같은 키의 통과 기록이 있으면 로그에 그 결과를 보이고 True."""
    if key is None:
        return False
    from master import case_preview as CP
    from master import case_run as CR
    try:
        rec = CP.match(store_root, key)
    except Exception as e:                              # noqa: BLE001 — 재사용 없이 실행으로 간다
        log("cases", f"미리보기 결과 조회 실패 — 다시 실행 ({type(e).__name__}: {e})")
        return False
    if rec is None:
        log("cases", "미리보기 결과 재사용 없음 — 기록이 없거나 키가 다르다, 다시 실행")
        return False
    log("cases", f"미리보기 결과 재사용 — {rec['at']} · 커밋 {key['end'][:12]} · 명령을 다시 돌리지 않았다 (#1363)")
    for r in rec["results"]:
        log("cases", f"{r['id']}[{r['level']}] rc={r['rc']} · 통과(재사용)")
    log("cases", CR.summary(rec["results"]) + " (재사용)")
    return True


def _preview_store(store_root, key, results, log: Log) -> bool:
    """통과 결과를 적는다. 적었으면 True."""
    from master import case_preview as CP
    try:
        saved = CP.save(store_root, key, results)
    except Exception as e:                              # noqa: BLE001 — 저장 실패는 확정 때 다시 돌 뿐이다
        log("cases", f"미리보기 결과 저장 실패 — 확정 때 다시 실행 ({type(e).__name__}: {e})")
        return False
    log("cases", "미리보기 결과 저장 — 확정 때 키가 같으면 다시 돌리지 않는다 (#1363)" if saved
        else "미리보기 결과 저장 안 함 — 작업 트리가 깨끗하지 않다")
    return saved


def preview_clear(lroot, issue_id, log: Log) -> None:
    """`#1363` — 확정 마감이 끝나면 그 일감의 미리보기 기록을 지운다. 실패는 로그만(마감은 그대로)."""
    if lroot is NO_LOCK:
        return
    from master import case_preview as CP
    try:
        if CP.clear(lroot, issue_id):
            log("cases", "미리보기 결과 기록 삭제")
    except Exception as e:                              # noqa: BLE001
        log("cases", f"미리보기 결과 기록 삭제 실패 — {type(e).__name__}: {e}")


def verdict_gate(issue_id, *, getter, injected: bool, log: Log, **extra) -> dict | None:
    """🔴 `#1091` ⓐ — 웨이파인더 바닥 쪽 프리필 노드는 판정표가 있어야 마감된다. 두 마감 경로 공용.

    대역 주입 실행이 `getter` 를 안 주면 운영 Redmine 을 읽지 않으려고 건너뛴다(로그로 남긴다).
    """
    from master import wayfinder as WF
    if getter is None and injected:
        log("verdict", "대역 실행 — getter 없음, 판정표 관문 생략")
        return None
    got = WF.verdict_gate(issue_id, get=getter, logf=lambda line: log("verdict", line))
    if got is None:
        return None
    return refuse(log, "verdict", got["why"], **extra)


def default_noter(issue_id, *, notes: str, status_name: str = "", done_ratio=None) -> str:
    from master import redmine
    return redmine.update_issue(issue_id, notes=notes, status_name=status_name, done_ratio=done_ratio)


# ── 잠금 ──────────────────────────────────────────────────────────────────────

def resolve_lock(lock_root, injected: bool, project: str = ""):
    """잠금 위치. 주입 실행이 `lock_root` 를 안 주면 `NO_LOCK`(운영 트윈을 건드리지 않는다).

    운영 호출에서 위치를 못 풀면 예외가 그대로 올라간다 — 호출자가 `lock` 단계 거절로 바꾼다.
    `project` 를 비우면 AXCluster(마스터 로컬 흐름의 종전 기본값).
    """
    if lock_root is not None:
        return Path(lock_root)
    if injected:
        return NO_LOCK
    from master import issue_lock as IL
    return IL.default_root(project) if project else IL.default_root()


def lock_state(root, n: int) -> tuple[dict | None, dict]:
    """(활성 기록 | None, N 의 보류 기록 | {})."""
    from master import issue_lock as IL
    return IL.current(root), (IL.paused(root).get(n) or {})


def busy_why(active: dict) -> str:
    h = active["issue_id"]
    return (f"#{h} 작업이 진행 중이다({active.get('branch')}) — 일감은 하나씩 한다. "
            f"#{h} 를 완료하거나, 보류(issue_pause) 또는 취소(issue_cancel)한 뒤 시작한다")


# `#920` — MCP `clientInfo.name` → 작성 계열. 값은 실측(2026-11-08, 리포트 159). 계열 이름은 레인과 같다.
CLIENT_FAMILY = {"claude-code": "claude", "codex-mcp-client": "codex", "antigravity-client": "agy"}


def client_family(client: str) -> str:
    """모르는 클라이언트는 `unknown` — 계열을 짐작하지 않는다."""
    return CLIENT_FAMILY.get(str(client or "").strip(), "unknown")


def acquire(lroot, n: int, *, branch: str, start_rev: str, why: str, by: str, log: Log) -> dict:
    """N 을 활성으로. `NO_LOCK` 이면 `skipped`. 예외는 `ok: False` 로 바꾼다."""
    from master import issue_lock as IL
    if lroot is NO_LOCK:
        return {"ok": True, "skipped": True}
    try:
        return IL.acquire(lroot, n, branch=branch, start_rev=start_rev, by=by, why=why,
                          logf=lock_logf(log))
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "reason": "error", "why": f"{type(e).__name__}: {e}"}


def lock_kind(res: dict) -> str:
    if res.get("skipped"):
        return "none"
    return "already" if res.get("already") else ("resumed" if res.get("resumed") else "acquired")


# ── 시작 ──────────────────────────────────────────────────────────────────────

def plan_gate(issue_id, *, getter, log: Log) -> tuple[dict | None, dict]:
    """플랜 강제 — `plan_start` 판정이 ok 가 아니면 거절. `(거절 | None, 판정)`."""
    from master import plan_start as ST
    try:
        verdict = ST.start_issue(issue_id, getter=getter)
    except Exception as e:                              # noqa: BLE001
        return refuse(log, "plan", f"이슈를 읽지 못했다 — 예외 {type(e).__name__}: {e}"), {}
    if "error" in verdict:
        return refuse(log, "plan", f"이슈를 읽지 못했다 — {verdict['error']}"), verdict
    if not verdict.get("ok"):
        return refuse(log, "plan", f"플랜 판정 {verdict.get('verdict')} — {verdict.get('next_action', '')}",
                      verdict=verdict.get("verdict")), verdict
    log("plan", f"판정 {verdict.get('verdict')} · 태스크 {', '.join(verdict.get('tasks') or []) or '-'}")
    return None, verdict


def read_once(getter):
    """`#1268` — 착수 관문(플랜·리뷰 연결)이 일감 본문을 한 번만 읽게 하는 getter. 뒤 단계는 원래 getter 를 쓴다."""
    seen: dict = {}

    def get(issue_id):
        if issue_id not in seen:
            seen[issue_id] = getter(issue_id)
        return seen[issue_id]
    return get


def review_link_gate(issue_id, *, getter, project: str, log: Log) -> dict | None:
    """`#1268` — 본문 `Review-Items` 중 결론 안 난 항목이 이 일감에 연결 안 됐으면 착수 거절.

    연결(`accepted` + 일감 번호)은 `create_review_tickets` 만 쓴다. 결론 난 항목(applied·dismissed)은
    보지 않는다. `Review-Items` 가 없는 일감은 색인을 읽지 않고 통과한다.
    """
    from master.context_synth import fix_index as FX
    from master.context_synth import review_fixes as RF
    try:
        iss = getter(issue_id)
    except Exception as e:                              # noqa: BLE001 — #1274 R905-1 · 단독 호출·캐시 어긋남
        return refuse(log, "review", f"본문을 읽지 못했다 — {type(e).__name__}: {str(e)[:200]}")
    if not isinstance(iss, dict) or iss.get("error"):
        why = iss.get("error") if isinstance(iss, dict) else iss
        return refuse(log, "review", f"본문을 읽지 못했다 — {str(why)[:200]}")
    declared, bad = RF.parse_review_items(iss.get("description") or "")
    if bad:
        log("review", f"[주의] {RF.REVIEW_ITEMS} 형식 아닌 토큰 {', '.join(bad[:5])}")
    if not declared:
        return None
    try:
        status = FX.load(project_root(project)).get("status") or {}
    except Exception as e:                              # noqa: BLE001 — 경로 해석·색인 읽기
        return refuse(log, "review", f"리뷰 항목 색인을 못 읽었다 — {type(e).__name__}: {e}")
    n, unlinked = int(issue_id), []
    health = [item for item in declared if item.startswith("H")]
    if health:                                          # #1281 — 확정 H 는 건강도 저장소로 대조한다
        try:
            unlinked += _unlinked_health(project, health, n)
        except Exception as e:                          # noqa: BLE001 — 경로 해석·저장소 읽기
            return refuse(log, "review", f"건강도 기록을 못 읽었다 — {type(e).__name__}: {e}")
    for item in (x for x in declared if not x.startswith("H")):
        entry = status.get(item) or {}
        if entry.get("state", "open") in ("applied", "dismissed"):
            continue
        if entry.get("issue") != n:
            unlinked.append(item + (f"(#{entry['issue']})" if entry.get("issue") else ""))
    if unlinked:
        return refuse(log, "review", f"본문 {RF.REVIEW_ITEMS} 중 이 일감에 연결 안 된 열린 항목 {len(unlinked)}건 — "
                                     f"{', '.join(unlinked[:20])}. create_review_tickets(items=[…], issue={n}) 로 "
                                     "연결한 뒤 다시 시작한다(다른 일감에 연결된 항목은 그 일감에서 처리) (#1268)",
                      unlinked=unlinked)
    log("review", f"{RF.REVIEW_ITEMS} {len(declared)}건 — 열린 항목 모두 #{n} 에 연결됨")
    return None


def _unlinked_health(project: str, items: list, n: int) -> list:
    """`#1281` — 확정인데 #n 에 연결 안 된 H. 확정이 아닌 것(고침·오판·의심)은 보지 않는다."""
    from master import health_marks
    from master.context_search.paths import resolve
    paths, out = resolve(project), []
    for item in items:
        got = health_marks.linkable(paths, item, n)
        # `#1286` — ok 는 「연결 가능」이다. 이 일감에 이미 연결된 것(already)만 통과시킨다
        if got.get("already") or ("status" in got and got["status"] != "accepted"):
            continue
        linked = got.get("issue")
        out.append(item + (f"(#{linked})" if linked else "" if "status" in got else "(확인 불가)"))
    return out


def lock_gate(lroot, n: int, *, log: Log) -> tuple[dict | None, dict | None, dict]:
    """시작 잠금 검사 — 다른 일감이 활성이면 거절. `(거절 | None, 활성, N 의 보류 기록)`."""
    try:
        if lroot is NO_LOCK:
            active, prec = None, {}
            log("lock", "[주의] 잠금 미사용 — 대역 주입 실행에 lock_root 가 없다")
        else:
            from master import issue_lock as IL
            if n in IL.node_assignments(lroot):
                return refuse(log, "lock", f"#{n} 는 분산 노드 배정으로 관리 중이다"), None, {}
            active, prec = lock_state(lroot, n)
    except Exception as e:                              # noqa: BLE001 — IssueLockError·경로 해석
        return refuse(log, "lock", f"잠금 상태를 못 읽었다 — {type(e).__name__}: {e}"), None, {}
    if active and active["issue_id"] != n:
        return refuse(log, "lock", busy_why(active), holder=active["issue_id"]), active, prec
    if lroot is not NO_LOCK:
        log("lock", f"#{n} 이미 활성" if active else (f"빈 자리 · #{n} 보류 중" if prec else "빈 자리"))
    return None, active, prec


def start_note(issue_id, *, branch: str, start_rev: str, getter, noter) -> tuple[str, str]:
    """시작 리비전 노트 — 신규 일감이면 상태를 「진행」으로. `(결과 문장, 바꾼 상태)`."""
    try:
        got = getter(issue_id)
    except Exception:                                   # noqa: BLE001 — 상태 판정용 읽기일 뿐이다
        got = None
    status = "진행" if isinstance(got, dict) and got.get("status") == "신규" else ""
    res = call_redmine(noter, issue_id, notes=START_NOTE.format(rev=start_rev, branch=branch),
                       status_name=status)
    return res, status


def resume_record(issue_id, *, lroot, branch: str, prec: dict, noter, log: Log, by: str) -> dict:
    """보류 재개의 기록 쪽 — 잠금 재개 → 「재개」 노트. 노트가 실패하면 잠금을 다시 보류로 둔다.

    돌려주는 `step`: 성공이면 없음 · `lock`(재개 실패) · `redmine`(노트 실패 — `relocked` 동반).
    git 되돌림(로컬의 main 복귀)은 호출자 몫이다.
    """
    from master import issue_lock as IL
    n = int(issue_id)
    rev = prec.get("start_rev") or ""
    got = acquire(lroot, n, branch=branch, start_rev=rev, why="보류 재개", by=by, log=log)
    if not got.get("ok"):
        return {"ok": False, "step": "lock", "why": got.get("why", "잠금 실패"), "holder": got.get("holder")}
    rec = got.get("record") or {}
    rev = rec.get("start_rev") or rev
    res = call_redmine(noter, issue_id, notes=RESUME_NOTE.format(branch=branch, rev=rev))
    if res.startswith("[주의]"):
        try:
            back = IL.pause(lroot, n, by=by, why="재개 노트 실패 — 되돌림", logf=lock_logf(log))
            relocked = bool(back.get("ok"))
        except Exception as e:                          # noqa: BLE001
            relocked = False
            log("lock", f"보류 되돌림 예외 — {type(e).__name__}: {e}")
        return {"ok": False, "step": "redmine", "res": res, "relocked": relocked, "start_rev": rev}
    return {"ok": True, "res": res, "start_rev": rev}


# ── 종료 ──────────────────────────────────────────────────────────────────────

def finish_lock_check(lroot, n: int, *, log: Log) -> tuple[dict | None, bool]:
    """종료 잠금 검사 — N 보류 중·다른 일감 활성이면 거절. `(거절 | None, 잠금 보유)`."""
    try:
        if lroot is NO_LOCK:
            log("lock", "[주의] 잠금 미사용 — 대역 주입 실행에 lock_root 가 없다")
            return None, False
        active, prec = lock_state(lroot, n)
        if prec:
            return refuse(log, "lock", f"#{n} 는 보류 중이다 — issue_start 로 재개한 뒤 마친다"), False
        if active and active["issue_id"] != n:
            return refuse(log, "lock", f"#{active['issue_id']} 가 활성이다({active.get('branch')}) — "
                                       f"#{n} 는 잠금에 없다, 일감은 하나씩 마친다",
                          holder=active["issue_id"]), False
        if active:
            log("lock", f"#{n} 활성 — 마감 추적 등록이 성공하면 이 단계 끝에서 푼다(op=finish)")
            return None, True
        log("lock", f"[주의] 잠금 기록 없음 — #{n} 는 #883 이전 시작으로 보고 진행한다")
        return None, False
    except Exception as e:                              # noqa: BLE001
        return refuse(log, "lock", f"잠금 상태를 못 읽었다 — {type(e).__name__}: {e}"), False


# ── 보류·취소 ─────────────────────────────────────────────────────────────────

def pause_lock(lroot, n: int, *, log: Log, by: str) -> tuple[dict | None, dict]:
    """잠금 보류. `(거절 | None, 보류 기록)`."""
    from master import issue_lock as IL
    try:
        got = IL.pause(lroot, n, by=by, why="보류 요청", logf=lock_logf(log))
    except Exception as e:                              # noqa: BLE001
        return refuse(log, "lock", f"잠금 상태를 못 읽었다 — {type(e).__name__}: {e}"), {}
    if not got.get("ok"):
        return refuse(log, "lock", got.get("why", "잠금 보류 실패"), holder=got.get("holder")), {}
    return None, got.get("record") or {}


def pause_note(issue_id, *, branch: str, end: str, noter) -> str:
    return call_redmine(noter, issue_id, notes=PAUSE_NOTE.format(branch=branch, end=end))


def cancel_state(lroot, n: int) -> str:
    """`active` · `paused` · `absent` — 예외는 호출자가 거절로 바꾼다."""
    active, prec = lock_state(lroot, n)
    return "active" if active and active["issue_id"] == n else ("paused" if prec else "absent")


def cancel_record(issue_id, *, lroot, lock_state_: str, branch: str, commits: list, local_only: list,
                  will_delete: bool, noter, log: Log, done: list, by: str) -> dict:
    """취소의 기록 쪽 — 잠금 해제(op=cancel) → 「취소」 노트(커밋 목록 · 브랜치 운명).

    `{"ok", "step"?, "why"?, "res"?}`. 노트가 실패하면 호출자는 브랜치를 지우지 않는다 — 지울
    커밋 목록이 어디에도 안 남는다.
    """
    from master import issue_lock as IL
    n = int(issue_id)
    if lock_state_ != "absent":
        try:
            got = IL.release(lroot, n, op="cancel", by=by, why="취소 요청", logf=lock_logf(log))
        except Exception as e:                          # noqa: BLE001
            got = {"ok": False, "why": f"{type(e).__name__}: {e}"}
        if not got.get("ok"):
            log("lock", f"해제 실패 — {got.get('why')}")
            return {"ok": False, "step": "lock", "why": f"잠금 해제 실패: {got.get('why')}"}
        done.append("release")
    else:
        log("lock", "[주의] 잠금 기록 없음 — 해제할 것 없음")
    fate = "삭제(branch -D)" if will_delete else "유지"
    lines_ = "\n".join(f"- `{c[:12]}` {c[41:]}" + (" (로컬에만)" if c[:40] in local_only else "")
                       for c in commits) or "- (main 밖 커밋 없음)"
    res = call_redmine(noter, issue_id, notes=CANCEL_NOTE.format(branch=branch, fate=fate, commits=lines_))
    if res.startswith("[주의]"):
        log("redmine", f"취소 노트 실패 — {res}" + (" · 브랜치 삭제 안 함" if will_delete else ""))
        return {"ok": False, "step": "redmine", "res": res,
                "why": f"Redmine 취소 노트 실패: {res} — 잠금 해제는 됐다"
                       + (f", 커밋 목록이 기록되지 않아 {branch} 는 지우지 않았다" if will_delete else "")}
    done.append("redmine")
    log("redmine", f"취소 노트 · 브랜치 {fate}")
    return {"ok": True, "res": res}


# `#1239` — 원격 요청 계층은 issue_remote 로 옮겼다. 기존 이름(`issue_infra.infra_finish` 등)은 여기서 같은 객체로
# 꺼내 준다. issue_remote 가 이 모듈을 import 하므로 첫머리 import 는 순환이 된다 — 그래서 PEP 562 지연 노출이다.
# [주의] import 는 정적 문장으로 둔다 — service_freshness 가 이 문장을 따라가 상주 의존에 issue_remote 를 넣는다.
_REMOTE_NAMES = frozenset({
    "REMOTE_DELETED", "MASTER_ONLY_WHY", "MASTER_TOOLS", "OP_KO", "infra_start", "infra_finish", "infra_pause",
    "infra_cancel", "infra_fixes_hook", "requester_is_master", "requester_gate", "_remote_setup",
})


def __getattr__(name: str):
    if name in _REMOTE_NAMES:
        from master import issue_remote
        return getattr(issue_remote, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
