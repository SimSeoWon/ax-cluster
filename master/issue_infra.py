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

import json
import re
import sys
from datetime import datetime
from functools import partial
from pathlib import Path

BRANCH_PREFIX = "issue/"
EVENTS_NAME = "issue_flow.jsonl"
START_NOTE = "작업 시작 리비전: `{rev}` · 브랜치 `{branch}`"
RESUME_NOTE = "재개: 브랜치 `{branch}` (시작 리비전 `{rev}`) — 보류에서 이어서 작업한다"
PAUSE_NOTE = "보류: 브랜치 `{branch}` 유지 (끝 `{end}`), 재개는 issue_start — 잠금을 풀었다"
CANCEL_NOTE = "취소: 잠금 해제 · 브랜치 `{branch}` {fate}\n{commits}"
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
REMOTE_DELETED = " (요청자 작업 트리가 등록 뒤 정리)"   # 원격 finish — 브랜치 정리는 등록 뒤 요청자 몫

_SHA = re.compile(r"^[0-9a-f]{40}$")
NO_LOCK = object()          # 주입 실행 + lock_root 없음 → 잠금 미사용


def branch_name(issue_id) -> str:
    return f"{BRANCH_PREFIX}{int(issue_id)}"


def project_root(project: str) -> Path:
    """프로젝트 트윈 루트 — 잠금·마감 추적·흐름 로그의 자리."""
    from master.context_search.paths import resolve
    return Path(resolve(project).root)


# ── 로그·거절·Redmine 호출 ─────────────────────────────────────────────────────

class Log:
    """단계 로그 — 목록 + jsonl + (선택) 호출자 logf."""

    def __init__(self, op: str, issue_id, *, events_path=None, logf=None, tag: str = "issue_flow"):
        self.op, self.issue_id, self.lines = op, issue_id, []
        self.events_path, self.logf, self.tag = events_path, logf, tag

    def __call__(self, step: str, msg: str, **extra) -> None:
        line = f"[{self.tag}] #{self.issue_id} {self.op}.{step}: {msg}"
        self.lines.append(line)
        if self.logf:
            self.logf(line)
        path = self.events_path
        if path is None:
            return
        rec = {"at": datetime.now().astimezone().isoformat(timespec="seconds"),
               "op": self.op, "issue_id": self.issue_id, "step": step, "msg": msg, **extra}
        try:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except (OSError, TypeError, ValueError) as e:
            # `#881` R218-3 — 직렬화 불가 값(TypeError·ValueError)도 흐름을 바꾸지 않는다
            print(f"[{self.tag}] [주의] 이벤트 기록 실패 {path}: {type(e).__name__}: {e}", file=sys.stderr)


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


def checklist_gate(issue_id, *, getter, injected: bool, log: Log, found: dict | None = None,
                   **extra) -> dict | None:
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
    if v.live:
        log("checklist", PC.live_line(v.live))
    if found is not None:
        found["live"] = list(v.live)
    return None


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


def call_redmine(fn, *a, **kw) -> str:
    """Redmine 호출 — 예외도 `[주의]` 문장으로 바꾼다(`#881` R216-4·R218-2·R216-5)."""
    try:
        return str(fn(*a, **kw))
    except Exception as e:                              # noqa: BLE001
        return f"[주의] Redmine 호출 예외 {type(e).__name__}: {e}"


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


def lock_logf(log: Log):
    """`issue_lock` 의 줄을 같은 단계 로그(`lock`)로 흘린다."""
    return lambda line: log("lock", line)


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
            held = {k: v for k, v in IL.verifying(lroot).items() if k != n}
            if held:                                    # #1195 — 실측 점유가 자리를 쥔다
                h = min(held)
                return refuse(log, "lock", IL.verify_why(held[h]), holder=h, state="verify"), active, prec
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


def _sha(v) -> str:
    return str(v or "").strip().lower()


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
    bad, verdict = plan_gate(issue_id, getter=getter, log=log)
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


def default_health_hook(root, issue_id, *, base: str, end: str) -> dict:
    """`#1137` — 마감 범위를 트윈 루트 `health_week.json` 에 적는다(git 은 주말 배치가 푼다)."""
    from master.batch import health
    return health.add_range(root, issue=issue_id, base=base, end=end)


def default_register(root, issue_id, **kw) -> dict:
    from master.context_synth import issue_track as it
    return it.register(root, issue_id, **kw)


def default_link(root, issue_id, **kw) -> dict:
    from master.context_synth import issue_link as il
    return il.link_round(root, issue_id, **kw)


def finish_record(issue_id, *, project: str, track_root_fn, lroot, lock_held: bool, base: str, end: str,
                  commits: list, branch: str, deleted: str, register, link, noter, log: Log,
                  done: list, problems: list, by: str, map_hook=None, health_hook=None, fixes_hook=None,
                  body_get=None, live=None) -> dict:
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
                   track=track_text, lock=lock_text, fixes=fixes, live=live)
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
    try:
        for k, items in sorted(later.items()):
            IL.note_handover(lroot, k, n, items, by=by, logf=lock_logf(log))
            lines.append(f"실측 넘김: {', '.join(i['id'] for i in items)} → #{k} 마감 때 실측 차례")
        got = IL.take_handover(lroot, n, by=by, logf=lock_logf(log))
        for m in sorted({i["issue_id"] for i in got}):
            items = [i for i in got if i["issue_id"] == m]
            held = IL.hold_verify(lroot, m, items, by=by, why=f"#{n} 마감 — 넘겨받은 실측 차례",
                                  logf=lock_logf(log))
            ids = ", ".join(i["id"] for i in items)
            if held.get("ok"):
                lines.append(f"#{m} {ids} 실측 차례 — #{m} 가 실측 점유를 쥔다(실측 뒤 충족·실패로 정리)")
            else:
                problems.append(f"넘겨받은 실측 #{m}: {held.get('why')}")
                lines.append(f"[주의] #{m} {ids} 실측 점유 실패 — {held.get('why')}")
    except Exception as e:                              # noqa: BLE001
        problems.append(f"실측 넘김: {type(e).__name__}: {e}")
        lines.append(f"[주의] 실측 넘김 실패 — {type(e).__name__}: {e}")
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
    outgoing = [{"to": int(str(i.get("when"))[1:]), "id": i["id"], "item": i.get("item", "")}
                for i in live or []
                if str(i.get("when") or "").startswith("#") and str(i.get("when"))[1:].isdigit()]
    incoming, error = [], ""
    if lroot is not NO_LOCK:
        try:
            incoming = [{"issue_id": i["issue_id"], "id": i["id"], "item": i.get("item", "")}
                        for i in IL.peek_handover(lroot, n)]
        except Exception as e:                          # noqa: BLE001 — 미리보기는 막지 않고 알린다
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
    ok, why = _release_lock(lroot, n, why=f"마감 추적 라운드 {round} 등록", log=log, done=done,
                            problems=problems, by=by, live=live)
    if not ok:
        return f"해제 실패 — {why}"
    text = (VERIFY_LOCK_TEXT.format(ids=", ".join(i["id"] for i in verify_items(live))) if "verify" in done
            else "해제(finish) — 다음 일감을 시작할 수 있다")
    extra = pass_handover(lroot, n, live=live, log=log, problems=problems, by=by)
    return text + "".join(f"\n- {x}" for x in extra)


def _finish_note(state: str, *, base: str, end: str, commits: list, branch: str, deleted: str, track: str,
                 lock: str, fixes, live=None) -> str:
    """`finish_record` 의 「리뷰 요청」 노트 — `state` 문단만 닫기 결과에 따라 다르다."""
    from master import plan_checklist as PC
    lines = "\n".join(f"- `{c[:12]}` {c[41:]}" for c in commits)
    pending = PC.live_line(live or [])
    return FINISH_NOTE.format(base=base, end=end, n=len(commits), end12=end[:12], branch=branch,
                              deleted=deleted, commits=lines, track=track, lock=lock, state=state) \
        + (f"\n{fixes['line']}" if fixes and fixes.get("line") else "") \
        + (f"\n{pending}" if pending else "")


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
                "「완료」·100 — 판정 결과는 이 일감의 노트·본문이 정본이다")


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
        released, why = _release_lock(lroot, n, why=f"코드 무변경 마감(분류 {category})", log=log, done=done,
                                      problems=problems, by=by, live=live)
        lock_text = ("해제(finish)" if "verify" not in done
                     else VERIFY_LOCK_TEXT.format(ids=", ".join(i["id"] for i in verify_items(live)))) \
            if released else f"해제 실패 — {why}"
        if released:
            lock_text += "".join(f"\n- {x}" for x in pass_handover(lroot, n, live=live, log=log, problems=problems,
                                                                  by=by))

    note = NO_CODE_NOTE.format(category=category, branch=branch, deleted="" if deleted else " 실패", lock=lock_text)
    closed = False
    if released:
        res = call_redmine(noter, issue_id, notes=note, status_name=CLOSE_STATUS, done_ratio=CLOSE_RATIO)
        if res.startswith("[주의]"):
            problems.append(f"Redmine 닫기: {res}")
            log("close", f"[주의] 「{CLOSE_STATUS}」 실패 — {res}")
        else:
            closed = True
            done += ["close", "redmine"]
            log("close", f"「{CLOSE_STATUS}」·{CLOSE_RATIO} — 코드 무변경 마감")
    else:
        res = call_redmine(noter, issue_id, notes=note + "\n\n열어 둔다 — 잠금을 풀지 못했다")
        log("close", "열어 둔다 — 잠금 해제 실패")
        if res.startswith("[주의]"):
            problems.append(f"Redmine: {res}")

    map_result = _run_map(map_hook, n, log=log, done=done) if closed else None
    return {"lock_released": "release" in done, "verify_held": "verify" in done, "closed": closed, "redmine": res,
            "map": map_result}


# ── 마감 범위 검증 (`#933`) ────────────────────────────────────────────────────

GIT_TIMEOUT = 60
SPAN_MAX = 2000             # 한 마감 범위의 커밋 수 상한 — 그보다 크면 base 가 틀린 것으로 본다


class SpanError(Exception):
    """마감 범위가 git 과 맞지 않거나(`kind="mismatch"`) 조회 자체가 실패했다(`kind="lookup"`)."""

    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind, self.why = kind, why


def _run_git(git_dir, *args) -> tuple[int, str]:
    import subprocess
    try:
        cp = subprocess.run(["git", f"--git-dir={git_dir}", *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return 255, f"{type(e).__name__}: {e}"
    return cp.returncode, (cp.stdout if cp.returncode == 0 else (cp.stderr or cp.stdout)).strip()


def span_source(project: str) -> tuple[object, str, str]:
    """`(git 실행기, 저장소 경로, 브랜치)` — 프로젝트의 Gitea 저장소(`track.bare_path`). 못 풀면 `SpanError(lookup)`."""
    try:
        from master.context_search.paths import resolve
        from master.projects.config import ProjectConfig
        cfg = ProjectConfig.load(resolve(project).config)
        bare, branch = str(cfg.bare_path or "").strip(), str(getattr(cfg, "branch", "") or "main").strip()
    except Exception as e:                              # noqa: BLE001 — 설정·경로 해석
        raise SpanError("lookup", f"프로젝트 {project!r} 의 저장소 설정을 못 읽었다 — {type(e).__name__}: {e}")
    if not bare:
        raise SpanError("lookup", f"프로젝트 {project!r} 에 `track.bare_path` 가 없다")
    return (lambda *a: _run_git(bare, *a)), bare, branch


def verify_span(git, *, base: str, end: str, hashes=None, branch: str = "main") -> dict:
    """`base..end` 를 git 에서 확인하고 해시·제목을 구한다. 맞지 않으면 `SpanError`.

    `git(*args) -> (rc, 출력)` 은 대상 저장소에 묶인 읽기 실행기다. 돌려주는 값:
    `{"hashes": [...], "subjects": [...]}`(오래된 것부터). `hashes` 를 주면 구한 목록과 대조한다.
    """
    base, end = _sha(base), _sha(end)
    bname = (branch or "main").strip().removeprefix("refs/heads/") or "main"
    rc, out = git("rev-parse", "--git-dir")
    if rc != 0:
        raise SpanError("lookup", f"저장소를 못 읽었다(rc={rc}) — {out[:200]}")
    for name, v in (("end", end), ("base", base)):
        rc, out = git("cat-file", "-t", v)
        if rc != 0 or out.strip() != "commit":
            raise SpanError("mismatch", f"{name} {v} 는 저장소에 없는 커밋이다 — push 됐는지, 해시를 git 에서 "
                                        f"구했는지 확인한다")
    rc, out = git("merge-base", "--is-ancestor", base, end)
    if rc == 1:
        raise SpanError("mismatch", f"base {base[:12]} 가 end {end[:12]} 의 조상이 아니다 — 범위가 성립하지 않는다")
    if rc != 0:
        raise SpanError("lookup", f"조상 판정 실패(rc={rc}) — {out[:200]}")
    rc, out = git("merge-base", "--is-ancestor", end, f"refs/heads/{bname}")
    if rc == 1:
        raise SpanError("mismatch", f"end {end[:12]} 가 `{bname}` 에서 도달 가능하지 않다 — "
                                    f"`{bname}` 에 push 한 뒤에 마감한다")
    if rc != 0:
        raise SpanError("lookup", f"`{bname}` 도달 판정 실패(rc={rc}) — {out[:200]}")
    rc, out = git("log", "--reverse", f"--max-count={SPAN_MAX + 1}", "--format=%H%x09%s", f"{base}..{end}")
    if rc != 0:
        raise SpanError("lookup", f"범위 조회 실패(rc={rc}) — {out[:200]}")
    rows = [ln.split("\t", 1) for ln in out.splitlines() if ln.strip()]
    got = [r[0].strip().lower() for r in rows]
    subs = [(r[1] if len(r) > 1 else "").strip() for r in rows]
    if not got:
        raise SpanError("mismatch", f"범위 {base[:12]}..{end[:12]} 에 커밋이 없다 — 마칠 것이 없다")
    if len(got) > SPAN_MAX:
        raise SpanError("mismatch", f"범위 {base[:12]}..{end[:12]} 의 커밋이 {SPAN_MAX}개를 넘는다 — base 를 확인한다")
    if any(not _SHA.match(h) for h in got):
        raise SpanError("lookup", f"범위 조회 출력이 해시가 아니다 — {out[:120]!r}")
    want = [_sha(h) for h in (hashes or [])]
    if want and want != got:
        i = next((k for k, (a, c) in enumerate(zip(want, got)) if a != c), min(len(want), len(got)))
        a = want[i][:12] if i < len(want) else "(없음)"
        c = got[i][:12] if i < len(got) else "(없음)"
        raise SpanError("mismatch", f"보고된 해시 목록이 git 과 다르다 — 보고 {len(want)}개 · git {len(got)}개 · "
                                    f"{i + 1}번째 보고 {a} / git {c}")
    return {"hashes": got, "subjects": subs}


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
        ho = handover_preview(lroot, n, live=found.get("live"), log=log)     # #1200 — 넘김을 승인 전에 보인다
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
