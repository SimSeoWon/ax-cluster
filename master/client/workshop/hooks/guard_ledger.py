"""pre_tool_guard 의 승인 장부·잠금·시간 예산 (`#1341` 분할).

채팅 승인 대조(질문 장부 `interview_ledger.json`)와 판정 불가 승인 소비, 일감 잠금·worktree, 훅 시간 예산을 둔다.
판정 규칙은 `pre_tool_guard` 에 있다 — 이 모듈은 그쪽을 import 하지 않는다(맨 아래 층).
"""
import json
import os
import subprocess
from pathlib import Path


HOME = "/home/sim"
AT_ROOT = HOME + "/AgentTest"
REPO = Path(__file__).resolve().parents[4]
if REPO.parent.name == ".ax-issues":                    # 일감 worktree 사본도 운영 저장소의 잠금·장부를 본다(#1339 K3)
    REPO = REPO.parent.parent
LOCK = REPO / "AXCluster" / "issue_lock.json"
ISSUES = REPO / ".ax-issues"
LEDGER = REPO / "AXCluster" / "interview_ledger.json"
APPROVAL_SEC = 600
# 승인은 작업 종류별이다(`#1336`) — 커밋 승인으로 push 가, rebase 승인으로 reset 이 풀리지 않는다.
# 종류는 질문 등록 때 실은 승인 대상 칸(`approves`)으로만 읽는다 — 질문 문장 낱말을 추측하지 않는다.
GIT_KINDS = ("commit", "push", "force", "reset", "branch-delete", "tag-delete", "rebase")
APPROVE_KINDS = GIT_KINDS + ("unresolved",)            # 장부 interview_ledger.APPROVE_KINDS 의 부분집합
LEDGER_KINDS = APPROVE_KINDS + ("post-e2e", "spec-rewrite")
REF_KINDS = ("force", "branch-delete", "tag-delete")     # R1121-25 — 승인 범위에 실제 대상 참조(refs)가 필요한 종류
LEDGER_LOCK = ".interview_ledger.lock"                 # interview_ledger.LOCK_NAME — 같은 잠금으로 쓴다


def _load(path):
    """JSON 객체 하나 — 없거나 깨졌거나 객체가 아니면 None. 데이터 하나가 다른 규칙을 끄지 않게 한다(`#1336`)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError, MemoryError):   # 깊은 중첩·디코딩 오류도 「데이터 없음」(R1091-4)
        return None
    return data if isinstance(data, dict) else None


def _active_issue(lock=LOCK):
    a = (_load(lock) or {}).get("active")
    if not isinstance(a, dict) or a.get("state") != "active":
        return None
    return a.get("issue_id") if isinstance(a.get("issue_id"), (int, str)) else None


def _in_issue_tree(path: str, issue) -> bool:
    if issue is None or not path:
        return False
    try:
        Path(path).resolve().relative_to((ISSUES / str(issue)).resolve())
        return True
    except (ValueError, OSError):
        return False


def chat_approved(session: str, kind: str, ledger=LEDGER, now=None, scope=None) -> bool:
    """같은 세션에서 승인 대상(`approves`)에 그 작업이 든 Y/N 질문의 **최신 답**이 APPROVAL_SEC 안의 Y 인가.

    Y = 1번 + confirm. 같은 작업·같은 범위를 물은 더 나중 질문의 답이 N·후속이면 앞선 Y 는 무효다.
    `#1339` T5 — git 종류는 질문의 `scope`(저장소·브랜치)가 실행 대상 `scope` 와 같아야 하고, unresolved 는
    명령 원문이 같고 아직 소비되지 않아야 한다. 범위가 같은 최신 답의 형식이 틀리면(시각·approves·pick) 거절한다.
    """
    return bool(_approval(session, kind, ledger, now, scope))


def _approval(session, kind, ledger, now, scope):
    """승인한 질문 기록 — 없으면 None."""
    return _approval_in(_load(ledger) or {}, session, kind, now, scope)


def _consumed_ids(data) -> set:
    """소비 기록의 질문 ID — 옛 형식(문자열)과 {id, at} 를 함께 읽는다 (R1121-44)."""
    used = data.get("guard_consumed") if isinstance(data.get("guard_consumed"), list) else []
    return {u if isinstance(u, str) else u.get("id") for u in used if isinstance(u, (str, dict))}


def _approval_in(data, session, kind, now, scope):
    """장부 데이터에서 승인한 질문 기록 — 없으면 None."""
    from datetime import datetime, timezone
    if not isinstance(data, dict):
        return None
    qs = data.get("questions")
    if not session or kind not in APPROVE_KINDS or not isinstance(qs, list):
        return None
    if kind in GIT_KINDS and not (isinstance(scope, dict) and scope.get("repo") and scope.get("branch")):
        return None                                     # 실행 대상을 못 풀면 어떤 승인도 쓰지 않는다
    used = _consumed_ids(data)
    now = now or datetime.now(timezone.utc)
    for q in reversed(qs):
        if not isinstance(q, dict) or q.get("session") != session:
            continue
        kinds = q.get("approves")
        if not isinstance(kinds, list) or kind not in kinds:
            continue
        if not _scope_matches(kind, q.get("scope"), scope):
            continue                                    # 다른 저장소·브랜치·명령의 답은 이 판정과 무관하다
        if not q.get("answered_at"):
            if q.get("status", "open") == "open" and q.get("action") is None and q.get("pick") is None:
                continue                                # 아직 답이 없는 질문 — 앞선 답을 본다
            return None                                 # 답의 흔적은 있는데 시각이 없다 — 손상 기록(R1121-24)
        if not all(isinstance(k, str) and k in LEDGER_KINDS for k in kinds):
            return None                                 # 형식이 틀린 기록은 승인이 아니다(R1091-3)
        if "unresolved" in kinds and len(kinds) != 1:
            return None                                 # 장부 등록이 거절하는 조합(R1121-28)
        try:
            at = datetime.fromisoformat(str(q["answered_at"]))
            age = (now - at).total_seconds()
        except (TypeError, ValueError):
            return None                                 # 최신 답의 시각을 못 읽으면 거절(R1091-2)
        pick = q.get("pick")
        ok = q.get("action") == "confirm" and type(pick) is int and pick == 1 and 0 <= age <= APPROVAL_SEC
        if ok and kind == "unresolved" and q.get("id") in used:
            return None                                 # 1회용 — 이미 통과시켰다
        return q if ok else None
    return None


def _scope_matches(kind, mine, actual) -> bool:
    if kind == "unresolved":
        return isinstance(mine, dict) and isinstance(actual, dict) and mine.get("command") == actual.get("command")
    if kind not in GIT_KINDS:
        return True
    if not (isinstance(mine, dict) and isinstance(mine.get("repo"), str) and isinstance(mine.get("branch"), str)
            and isinstance(mine.get("gitdir"), str) and os.path.realpath(mine["repo"]) == actual["repo"]
            and mine["branch"] == actual["branch"] and os.path.realpath(mine["gitdir"]) == actual.get("gitdir")):
        return False                                    # R1121-27 — 등록 때 푼 git 디렉터리까지 같아야 한다
    if kind not in REF_KINDS:
        return True
    refs, want = mine.get("refs"), actual.get("refs")   # R1121-25 — 지우거나 덮을 참조가 승인한 목록과 같아야 한다
    return (isinstance(refs, list) and bool(refs) and all(isinstance(r, str) for r in refs) and bool(want)
            and {norm_ref(r) for r in refs} == {norm_ref(r) for r in want})


def norm_ref(ref: str) -> str:
    """참조 비교용 — refs/heads/·refs/tags/ 접두를 뗀다(장부 interview_ledger._norm_ref 와 같다)."""
    for p in ("refs/heads/", "refs/tags/"):
        if ref.startswith(p):
            return ref[len(p):]
    return ref


def git_scope(where):
    """실행 대상 저장소(최상위 절대 경로)·git 디렉터리·브랜치 — 못 풀면 None. 승인 범위 대조용(R1091-1).

    브랜치 조회는 rc 0 = 브랜치, rc 1 = detached HEAD, 그 밖은 조회 실패(None, R1121-26)다.
    """
    if not where:
        return None
    try:
        top = subprocess.run(["git", "-C", where, "rev-parse", "--show-toplevel", "--absolute-git-dir"],
                             capture_output=True, text=True, timeout=_timeout())
        br = subprocess.run(["git", "-C", where, "symbolic-ref", "--short", "-q", "HEAD"], capture_output=True,
                            text=True, timeout=_timeout())
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None
    lines = top.stdout.strip().splitlines() if top.returncode == 0 else []
    if len(lines) != 2 or br.returncode not in (0, 1) or (br.returncode == 0 and not br.stdout.strip()):
        return None
    return {"repo": os.path.realpath(lines[0]), "gitdir": os.path.realpath(lines[1]),
            "branch": br.stdout.strip() if br.returncode == 0 else "HEAD"}


def with_refs(scope, refs):
    """승인 범위에 실제 대상 참조를 더한다 — 범위를 못 풀었으면 None 그대로."""
    return {**scope, "refs": list(refs)} if isinstance(scope, dict) and refs else scope


EMPTY_LEDGER = {"schema": 1, "questions": [], "prompts": [], "failures": [], "runs": []}   # interview_ledger 빈 장부


def _lock_within(fh) -> bool:
    """장부 잠금을 남은 시간 예산 안에서 잡는다 — 못 잡으면 False (R1121-30)."""
    import fcntl
    import time
    try:
        end = time.monotonic() + _timeout()
    except BudgetSpent:
        return False
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.02)


def _ledger_update(ledger, change) -> bool:
    """장부를 장부 잠금 아래 읽고 `change(data)` 뒤 바꿔 쓴다 — 못 쓰면 False.

    잠금은 남은 시간 예산까지만 기다린다(R1121-30). 장부 파일이 아직 없으면 빈 장부로 시작한다(R1121-31) —
    있는데 깨졌으면 덮어쓰지 않는다.
    """
    p = Path(ledger)
    try:
        with open(p.parent / LEDGER_LOCK, "a+") as fh:
            if not _lock_within(fh):
                return False
            data = _load(p) if p.exists() else json.loads(json.dumps(EMPTY_LEDGER))
            if data is None:
                return False
            if change(data) is False:
                return True                             # 바꿀 것이 없다
            tmp = p.with_name(f"{p.name}.guard{os.getpid()}.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, p)
            return True
    except (OSError, ValueError, RecursionError, TypeError):
        return False


def _append(data, key, item, cap=300):
    old = data.get(key) if isinstance(data.get(key), list) else []
    data[key] = (old + [item])[-cap:]


def _mark_consumed(data, qid, now) -> None:
    """소비 기록 — 승인 유효 시간이 지난 기록만 지운다(R1121-44). 옛 문자열 기록은 최근 300개만 둔다."""
    from datetime import datetime
    old = data.get("guard_consumed") if isinstance(data.get("guard_consumed"), list) else []
    legacy = [u for u in old if isinstance(u, str)][-300:]
    keep = []
    for u in old:
        if isinstance(u, dict):
            try:
                if (now - datetime.fromisoformat(str(u.get("at")))).total_seconds() <= APPROVAL_SEC:
                    keep.append(u)
            except (TypeError, ValueError):
                keep.append(u)                          # 시각을 못 읽으면 지우지 않는다
    data["guard_consumed"] = legacy + keep + [{"id": qid, "at": now.isoformat()}]


def consume(ledger, qid: str, now=None) -> bool:
    """unresolved 승인을 썼다고 장부 guard_consumed 에 적는다. 못 쓰면 False(그러면 통과시키지 않는다)."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    return _ledger_update(ledger, lambda d: _mark_consumed(d, qid, now))


def take_unresolved(ledger, session: str, cmd: str, now=None):
    """판정 불가 명령 승인을 장부 잠금 하나 안에서 확인하고 소비한다 — 쓴 질문 기록, 없거나 못 쓰면 None (R1121-22)."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    got = []

    def change(data):
        q = _approval_in(data, session, "unresolved", now, {"command": cmd})
        if not q:
            return False
        _mark_consumed(data, q.get("id"), now)
        got.append(q)
        return True

    return got[0] if _ledger_update(ledger, change) and got else None


def record_failure(ledger, session: str, tool: str, exc: BaseException) -> bool:
    """최상위 예외로 통과시킨 사실을 장부 guard_failures 에 남긴다 — Stop 훅이 그 세션에 보인다(#1339 ④).

    plan_start 의 실패 장부(`failures`)와는 다른 칸이다 — 가드 결함이지 일감 검사 실패가 아니다.
    """
    from datetime import datetime, timezone
    from uuid import uuid4
    item = {"id": uuid4().hex[:12], "at": datetime.now(timezone.utc).isoformat(), "session": str(session)[:80],
            "tool": str(tool)[:40],
            "error": f"{type(exc).__name__}: {str(exc)[:200]}", "shown": False}
    return _ledger_update(ledger, lambda d: _append(d, "guard_failures", item))


GIT_TIMEOUT = 4                              # 조회 하나 — 둘을 합쳐도 훅 제한(10초)보다 짧게 (R1081-2)
BUDGET_SEC = 7.0                             # 훅 전체 — 조회가 몇 번이든 합이 훅 제한(10초) 안 (R1097-31)
_DEADLINE = None


class BudgetSpent(subprocess.SubprocessError):
    """훅 전체 시간 예산을 다 썼다 — 조회 실패와 같이 다룬다(그 명령은 판정 불가·키 검사 실패로 막힌다)."""


def start_budget(sec: float = BUDGET_SEC) -> None:
    global _DEADLINE
    import time
    _DEADLINE = time.monotonic() + sec


def _timeout() -> float:
    """다음 조회의 제한 시간 — 남은 예산과 GIT_TIMEOUT 중 작은 것. 예산이 없으면 BudgetSpent."""
    if _DEADLINE is None:
        return GIT_TIMEOUT
    import time
    left = _DEADLINE - time.monotonic()
    if left < 0.2:
        raise BudgetSpent("훅 시간 예산 소진")
    return min(GIT_TIMEOUT, left)
