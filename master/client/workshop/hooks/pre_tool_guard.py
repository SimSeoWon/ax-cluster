"""PreToolUse 가드 — 자동 로드 문서에 글로만 있던 금지 규칙을 실행 전에 막는다 (`#1331`).

규칙을 글로 싣는 대신 여기서 집행한다. 판정은 둘: 차단(deny) · 통과.

    차단    ~/AgentTest 쓰기·push · ~/CLAUDE.md(심볼릭 링크) 덮기·지우기 · 백틱 든 python -c ·
            github 원격 push · sudo -n 없는 AX 서비스 systemctl · Redmine API 직접 쓰기·키 조회 ·
            스테이징에 API 키가 든 커밋
    승인 필요 git commit·push · 파괴적 git(push --force · reset --hard · 브랜치/태그 삭제 · rebase) — 차단하되
            같은 세션에서 그 작업을 묻는 질문에 채팅 승인(confirm)이 10분 안에 장부에 있으면 통과.
            commit·push 는 활성 일감 잠금의 worktree 안이면 통과(「진행해」 §1.9).
[중요] 승인 창(ask)을 쓰지 않는 이유 — 마스터 Claude 는 bypassPermissions 라 ask 가 창 없이 통과한다(실측
2026-12-19, `#1331` C2). 승인은 채팅으로 받고 질문 장부(`interview_ledger.json`)가 그 기록이다.

입력: Claude Code·Codex 공통 PreToolUse JSON(`tool_name`·`tool_input`·`cwd`).
출력: Claude 는 `hookSpecificOutput.permissionDecision`, Codex 는 exit 2 + stderr.
[중요] fail-open — 판정 중 예외는 통과시킨다(stderr 한 줄). 정상 명령을 막는 쪽이 더 비싸다.
"""
import json
import os
import re
import shlex
import subprocess
import sys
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
OLD_KIND = {"push --force/삭제": "force", "reset --hard": "reset", "브랜치 삭제": "branch-delete",
            "태그 삭제": "tag-delete", "rebase": "rebase"}

AGENTTEST = re.compile(r"(~|/home/sim)/AgentTest\b")
AT_WRITE = re.compile(r"\b(git\b[^;&|]*\b(commit|push|reset|checkout|add|rm|merge|rebase)|rm|mv|cp|tee|sed\s+-i)\b|>")
CLAUDE_MD = re.compile(r"\b(rm|mv|cp|ln)\b[^;&|]*(~|/home/sim)/CLAUDE\.md\b|>\s*(~|/home/sim)/CLAUDE\.md\b")
PY_C = re.compile(r"\bpython[0-9.]*\b[^;&|]*\s-c\s")
GH_PUSH = re.compile(r"\bgit\b[^;&|]*\bpush\s+(github\b|\S*github\.com)")
SYSTEMCTL = re.compile(r"\bsystemctl\s+(restart|stop|start|reload)\s+ax-")
SUDO_N = re.compile(r"\bsudo\s+-n\s+(/usr/bin/)?systemctl\b")
REDMINE = re.compile(r"\bcurl\b[^\n]*(:8080|redmine)")
RM_WRITE = re.compile(r"(-X\s*(POST|PUT|PATCH|DELETE)|--data|\s-d\s|X-Redmine-API-Key)", re.I)
RM_KEY = re.compile(r"\bdocker\b[^\n]*redmine[^\n]*(api_key|tokens|settings)", re.I)
GIT = re.compile(r"\bgit\b((?:\s+-C\s+\S+|\s+-c\s+\S+)*)\s+(commit|push|reset|branch|tag|rebase)\b([^;&|]*)")
KEY_IN_DIFF = re.compile(r"(api[_-]?key|X-Redmine-API-Key)[^\n]{0,20}[0-9a-f]{40}", re.I)


def _destructive(verb: str, rest: str) -> str:
    if verb == "push" and re.search(r"(--force\b|--force-with-lease|\s-f\b|--delete\b|\s:\S)", rest):
        return "push --force/삭제"
    if verb == "reset" and "--hard" in rest:
        return "reset --hard"
    if verb == "branch" and re.search(r"\s-(d|D)\b|--delete\b", rest):
        return "브랜치 삭제"
    if verb == "tag" and re.search(r"\s-d\b|--delete\b", rest):
        return "태그 삭제"
    if verb == "rebase":
        return "rebase"
    return ""


def _git_dir(cmd: str, opts: str, cwd: str) -> str:
    m = re.search(r"-C\s+(\S+)", opts or "")
    if m:
        return m.group(1).strip("'\"")
    m = re.search(r"\bcd\s+(\S+)\s*&&", cmd)
    return m.group(1).strip("'\"") if m else cwd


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
COMMIT_VALUE_OPTS = {"-m", "-F", "-C", "-c", "-t", "--author", "--date", "--fixup", "--squash", "--cleanup",
                     "--trailer", "--template", "--message", "--file", "--reuse-message", "--reedit-message"}


def _commit_scope(args: list):
    """커밋 모드 → (모드, 경로 목록, pathspec 파일, NUL 구분 여부).

    모드: index(스테이징만) · all(-a) · include(-i 경로 + 스테이징) · only(경로만, 기본) · interactive(-p·--interactive)
    """
    paths, i, raw, mode, spec, nul = [], 0, False, "index", None, False
    while i < len(args):
        a = args[i]
        if raw or not a.startswith("-") or a == "-":
            paths.append(a)
        elif a == "--":
            raw = True
        elif a.startswith("--"):
            key, eq, val = a.partition("=")
            if key in ("--interactive", "--patch"):
                mode = "interactive"
            elif key == "--all" and mode != "interactive":
                mode = "all"
            elif key == "--include" and mode != "interactive":
                mode = "include"
            elif key == "--only" and mode != "interactive":
                mode = "only"
            elif key == "--pathspec-from-file":
                spec = val if eq else (args[i + 1] if i + 1 < len(args) else "")
                i += 0 if eq else 1
            elif key == "--pathspec-file-nul":
                nul = True
            elif a in COMMIT_VALUE_OPTS:
                i += 1
        else:                                           # 짧은 옵션 묶음 — -am x · -aFfile
            for j, ch in enumerate(a[1:], 1):
                if ch == "p":
                    mode = "interactive"
                elif mode != "interactive" and ch in "aio":
                    mode = {"a": "all", "i": "include", "o": "only"}[ch]
                if ch in "mFCct":
                    i += 0 if a[j + 1:] else 1         # 값이 붙어 있지 않으면 다음 인수가 값이다
                    break
        i += 1
    return mode, paths, spec, nul


def _added_lines(diff: bytes) -> str:
    """diff 의 hunk 안 추가 줄만 — 파일 머리(+++)와 hunk 안 「++…」 내용 줄을 구조로 가른다(R1092-6)."""
    out, hunk = [], False
    for line in diff.split(b"\n"):
        if line.startswith(b"diff --git "):
            hunk = False
        elif line.startswith(b"@@"):
            hunk = True
        elif hunk and line.startswith(b"+"):
            out.append(line[1:].decode("utf-8", errors="replace"))
    return "\n".join(out)


def commit_key_check(path: str, args=()) -> str:
    """커밋에 실제로 들어갈 **추가 줄**에 API 키가 있나 — "key" · "fail"(조회 실패) · "unsure" · "" (#1336 · #1339 T7).

    실제 커밋 결과를 임시 인덱스로 만든다(진짜 인덱스는 건드리지 않는다): 기본은 지금 인덱스, -a 는 추적 파일 전부를
    더한 인덱스, -i 는 인덱스 + 지정 경로, 경로·-o 는 HEAD + 지정 경로. 그 임시 인덱스와 HEAD 의 차이를
    `--text --no-textconv --no-ext-diff` 바이트로 읽어 hunk 안 추가 줄만 본다 — 키를 지우는 커밋은 막지 않는다.
    -p·--interactive 는 무엇이 들어갈지 확정할 수 없어 "unsure". git 실패·시간 초과는 "fail".
    """
    import shutil
    import tempfile
    mode, paths, spec, nul = _commit_scope(list(args))
    if mode == "interactive" or spec == "-":
        return "unsure"

    def git(*a, env=None, text=False):
        r = subprocess.run(["git", "-C", path] + list(a), capture_output=True, timeout=_timeout(),
                           env=env, text=text)
        if r.returncode != 0:
            raise subprocess.SubprocessError(r.stderr)
        return r.stdout

    try:
        if spec is not None:                            # R1092-3 — 경로 목록 파일
            raw = Path(spec if spec.startswith("/") else os.path.join(path, spec)).read_bytes()
            paths += [p.decode("utf-8") for p in raw.split(b"\0" if nul else b"\n") if p.strip()]
            mode = "only" if mode == "index" else mode
        if mode == "index" and paths:
            mode = "only"
        with tempfile.TemporaryDirectory(prefix="guard_idx_") as d:
            idx = os.path.join(d, "index")
            env = {**os.environ, "GIT_INDEX_FILE": idx}
            real = git("rev-parse", "--path-format=absolute", "--git-path", "index", text=True).strip()
            has_head = subprocess.run(["git", "-C", path, "rev-parse", "-q", "--verify", "HEAD"],
                                      capture_output=True, timeout=_timeout()).returncode == 0
            if mode == "only":
                if has_head:
                    git("read-tree", "HEAD", env=env)
            elif os.path.exists(real):
                shutil.copyfile(real, idx)
            if mode == "all":
                git("add", "-u", env=env)
            elif mode in ("include", "only") and paths:
                # R1121-36 — -o·-i 경로는 git 이 아는 파일(지금 인덱스)만 커밋에 든다 — 미추적 파일은 빼고 더한다
                known = [p for p in git("ls-files", "-z", "--", *paths, text=True).split("\0") if p]
                if known:
                    git("add", "-A", "--", *known, env=env)
            diff = git("diff", "--cached", "--text", "--no-textconv", "--no-ext-diff", "--no-color", "-U0", env=env)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError, ValueError):
        return "fail"
    return "key" if KEY_IN_DIFF.search(_added_lines(diff)) else ""


def _staged_has_key(path: str, args=()) -> str:
    return commit_key_check(path, args)


KEY_REASON = {"key": "커밋에 들어갈 변경에 API 키로 보이는 값이 있다 — 키는 문서·커밋에 쓰지 않는다",
              "fail": "API 키 검사를 하지 못했다(git diff 실패·시간 초과) — 확인할 수 없는 커밋은 막는다",
              "unsure": ("판정 불가 — 대화형 커밋(-p·--interactive·경로 목록 stdin)은 들어갈 변경을 확정할 수 없다. "
                         "스테이징을 끝내고 git commit 으로 다시 실행")}


def _key_verdict(res) -> str:
    """주입된 staged_key 의 bool 반환(옛 검사)과 문자열 반환을 함께 받는다."""
    return "key" if res is True else (res if res in KEY_REASON else "")


def _judge_regex(cmd: str, cwd: str, issue=None, staged_key=_staged_has_key, approved=lambda kind, *a: False):
    """옛 정규식 판정 — 셸 해석이 실패한 명령에만 쓴다(`#1336`)."""
    if AGENTTEST.search(cmd) and AT_WRITE.search(cmd):
        return "deny", "~/AgentTest 는 참조 전용 — 수정·push 금지"
    if CLAUDE_MD.search(cmd):
        return "deny", "~/CLAUDE.md 는 machines/sim-desktop.md 를 가리키는 심볼릭 링크 — 대상 파일을 고친다"
    if PY_C.search(cmd) and "`" in cmd:
        return "deny", "백틱이 든 python -c 는 셸이 그 구절을 명령으로 실행해 지운다 — 파일에 써서 실행한다"
    if GH_PUSH.search(cmd):
        return "deny", "GitHub 는 Gitea 푸시 미러 — origin(Gitea)에만 push 한다"
    if SYSTEMCTL.search(cmd) and not SUDO_N.search(cmd):
        return "deny", "AX 서비스는 sudo -n /usr/bin/systemctl 로 다룬다(polkit 멈춤 회피)"
    if (REDMINE.search(cmd) and RM_WRITE.search(cmd)) or RM_KEY.search(cmd):
        return "deny", "Redmine 쓰기는 ax-client MCP 로만 — 직접 API 호출·키 조회 금지"
    for m in GIT.finditer(cmd):
        opts, verb, rest = m.group(1), m.group(2), m.group(3)
        what = _destructive(verb, rest)
        if what:
            if approved(OLD_KIND[what]):
                continue
            return "deny", (f"파괴적 git({what}) — 지울 목록을 보이고 채팅으로 승인을 받은 뒤 "
                            "(질문 장부에 등록·답 기록) 다시 실행")
        if verb not in ("commit", "push"):
            continue
        where = _git_dir(cmd, opts, cwd)
        if not _in_issue_tree(where, issue) and not approved(verb):
            return "deny", (f"git {verb} — 활성 일감 worktree 밖이다. 채팅으로 승인을 받은 뒤"
                            "(질문 장부에 등록·답 기록) 다시 실행")
        key = _key_verdict(staged_key(where, rest.split())) if verb == "commit" else ""
        if key:
            return "deny", KEY_REASON[key]
    return None, ""


# ── 셸 명령 해석 (`#1336`) — 정규식 덧대기 대신 명령 단위·토큰 단위로 판정한다 ──────────────
# 명령을 ; && || | & 줄바꿈으로 나누고(따옴표·$( )·백틱·heredoc 본문은 나누지 않는다) 각 조각을
# shlex 토큰으로 읽는다. cd 연쇄는 조각을 따라 cwd 를 옮기고, 상대 경로는 그 cwd 로 푼다.
# 해석이 실패하면(짝 없는 따옴표 등) 옛 정규식 판정으로 물러난다 — 그것도 막지 못하면 통과(fail-open).
WRITERS = {"rm", "mv", "cp", "tee", "touch", "ln", "mkdir", "rmdir", "chmod", "chown", "chgrp", "truncate",
           "install", "rsync", "unlink", "shred"}
LAST_ONLY = {"cp", "install", "rsync", "ln"}           # 마지막 피연산자만 쓰는 대상이다
MODE_FIRST = {"chmod", "chown", "chgrp"}               # 첫 피연산자는 모드·소유자다
GIT_WRITE = {"commit", "push", "reset", "checkout", "add", "rm", "mv", "merge", "rebase", "restore", "clean",
             "stash", "tag", "branch", "am", "cherry-pick", "revert", "pull", "switch", "apply"}
GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix",
                  "--config-env"}
REDIRECTS = {">", ">>", ">|", "&>", "&>>", "<>"}
SKIP_NEXT = {"<", "<<", "<<<", "<<-", ">&", "<&"}
SYSTEMCTL_VERBS = {"restart", "stop", "start", "reload", "try-restart", "reload-or-restart",
                   "try-reload-or-restart", "kill"}
REDIR_TAIL = re.compile(r"(&>>|&>|>>|>\||<>|>&|<&|<<<|<<-|<<|>|<)$")
SYSTEMCTL_VALUE_OPTS = {"-H", "--host", "-M", "--machine", "-p", "--property", "-t", "--type", "-s", "--signal",
                        "--state", "-n", "--lines", "-o", "--output", "--root", "--kill-whom", "--kill-value",
                        "--job-mode", "--what", "--timestamp", "--boot-loader-entry", "--reboot-argument",
                        "--message", "--image", "--drop-in", "--when", "-P"}
CURL_VALUE_SHORT = set("XdFTHuoeAbcEKrxYyzCDLmQtwP")   # curl 짧은 옵션 중 값을 받는 것
HTTP_WRITE = {"POST", "PUT", "PATCH", "DELETE"}
RM_HEADER = re.compile(r"X-Redmine-API-Key\s*[:;]", re.I)   # 키 헤더를 실은 요청 — 판정용 패턴(헤더를 보내지 않는다)
CURL_DATA = ("--data", "--json", "--form", "--upload-file")
PY_NAME = re.compile(r"python[0-9.]*$")
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def split_ops(cmd: str) -> list:
    """명령 조각 목록 — [{op, text, open, close}] (`#1339` T1).

    `op` 는 조각 **앞** 연산자(None · ; · 줄바꿈 · && · || · | · &)다. 따옴표·$( )·<( )·백틱 안과 heredoc
    본문에서는 나누지 않는다. `open`·`close` 는 조각 앞뒤의 서브셸 괄호 수다 — 그 안의 cd 는 괄호 밖에 남지 않는다.
    heredoc 끝 줄은 `<<` 이면 줄 전체가, `<<-` 이면 앞 탭을 뗀 줄이 종료 문자열과 같아야 한다(R1090-12).
    """
    segs, buf = [], []
    q, depth, tick, docs = None, 0, False, []
    meta = {"op": None, "open": 0, "close": 0}
    i, n = 0, len(cmd)

    def cut(nxt):
        s = "".join(buf).strip()
        if s:
            segs.append({"op": meta["op"], "text": s, "open": meta["open"], "close": meta["close"]})
            meta["op"] = nxt
        elif meta["op"] in (None, ";", "\n", "&"):
            meta["op"] = nxt
        meta["open"] = meta["close"] = 0
        buf.clear()

    while i < n:
        c = cmd[i]
        if q == "'":
            buf.append(c)
            q = None if c == "'" else q
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            buf.append(cmd[i:i + 2])
            i += 2
            continue
        if q == '"':
            if c == "$" and cmd[i + 1:i + 2] == "(":
                depth += 1
                buf.append("$(")
                i += 2
                continue
            if c == ")" and depth:
                depth -= 1
            buf.append(c)
            q = None if c == '"' and not depth else q
            i += 1
            continue
        if c in "'\"":
            q = c
        elif c == "`":
            tick = not tick
        elif c in "$<>" and cmd[i + 1:i + 2] == "(":
            depth += 1
            buf.append(c + "(")
            i += 2
            continue
        elif c == ")" and depth:
            depth -= 1
        elif not tick and not depth:
            if c == "(" and not "".join(buf).strip():
                meta["open"] += 1                               # 서브셸 시작
                i += 1
                continue
            if c == ")":
                meta["close"] += 1                              # 서브셸 끝
                i += 1
                continue
            if cmd.startswith("<<", i) and not cmd.startswith("<<<", i):
                m = re.match(r"<<(-?)\s*(['\"]?)([^\s'\";&|<>()]+)\2", cmd[i:])
                if m:
                    docs.append((m.group(3), bool(m.group(1))))
                    buf.append(m.group(0))
                    i += m.end()
                    continue
            if c == "\n":
                cut("\n")
                i += 1
                while docs:                                     # heredoc 본문은 명령이 아니다
                    end = cmd.find("\n", i)
                    line = cmd[i:] if end < 0 else cmd[i:end]
                    i = n if end < 0 else end + 1
                    word, dash = docs[0]
                    if (line.lstrip("\t") if dash else line) == word:
                        docs.pop(0)
                    if i >= n:
                        docs.clear()
                continue
            if c == ";":
                cut(";")
                i += 1
                continue
            if c in "&|":
                prev = buf[-1][-1:] if buf else ""
                if c == "&" and (prev in (">", "<") or cmd[i + 1:i + 2] == ">"):
                    buf.append(c)
                    i += 1
                    continue
                two = cmd[i:i + 2]
                op = two if two in ("&&", "||") else "|" if c == "|" else "&"
                cut(op)
                i += 2 if cmd[i + 1:i + 2] in (c, "&") else 1
                continue
        buf.append(c)
        i += 1
    cut(None)
    return segs


def split_commands(cmd: str) -> list:
    """명령 조각(원문) 목록 — `split_ops` 의 글만."""
    return [s["text"] for s in split_ops(cmd)]


def substitutions(seg: str) -> list:
    """조각 안의 명령 치환 본문 — $( ) · <( ) · >( ) · 백틱. 작은따옴표 안은 치환이 아니다(R1090-11)."""
    out, q, i, n = [], None, 0, len(seg)
    while i < n:
        c = seg[i]
        if q == "'":
            q = None if c == "'" else q
            i += 1
            continue
        if c == "\\":
            i += 2
            continue
        if c == "'" and q is None:
            q = "'"
        elif c == '"':
            q = None if q == '"' else '"'
        elif c in "$<>" and seg[i + 1:i + 2] == "(" and not (c in "<>" and q):
            depth, j, iq = 1, i + 2, None
            while j < n and depth:
                d = seg[j]
                if iq:
                    iq = None if d == iq else iq
                elif d in "'\"":
                    iq = d
                elif d == "\\":
                    j += 1
                elif d == "(":
                    depth += 1
                elif d == ")":
                    depth -= 1
                j += 1
            out.append(seg[i + 2:j - 1] if not depth else seg[i + 2:])
            i = j
            continue
        elif c == "`":
            j = i + 1
            while j < n and seg[j] != "`":
                j += 2 if seg[j] == "\\" else 1
            out.append(seg[i + 1:j])
            i = j + 1
            continue
        i += 1
    return out


def _abs(path: str, cwd: str) -> str:
    if path == "~" or path.startswith("~/"):
        path = HOME + path[1:]
    elif path.startswith("$HOME"):
        path = HOME + path[5:]
    out = os.path.normpath(os.path.join(cwd or HOME, path))
    return "/" + out.lstrip("/") if out.startswith("//") else out      # POSIX 는 // 를 남긴다(R1090-9)


def _tokens(seg: str):
    """(낱말, 리다이렉트 쓰기 대상) — shlex 토큰에서 리다이렉트를 떼어 낸다."""
    lex = shlex.shlex(seg, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    toks = list(lex)
    words, targets, i = [], [], 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if t and set(t) <= set("();&|<>{}") and t not in REDIRECTS and t not in SKIP_NEXT:
            m = REDIR_TAIL.search(t)                    # )>file · }>>file · ;>file 처럼 붙은 연산자(R1097-27)
            if m:
                t = m.group(0)
        if t in (">&", "<&") and nxt and not re.fullmatch(r"\d+-?|-", nxt):
            t = ">"                                     # >& 파일 은 쓰기다(복제가 아니다)
        if t in REDIRECTS:
            if words and words[-1].isdigit():
                words.pop()
            if nxt:
                targets.append(nxt)
            i += 2
            continue
        if t in SKIP_NEXT:
            if words and words[-1].isdigit():
                words.pop()
            i += 2
            continue
        if t in ("(", ")", "{", "}") or (t and set(t) <= set("();&|<>")):
            i += 1
            continue
        words.append(t)
        i += 1
    return words, targets


def _unwrap(words: list, assigns=None):
    """앞의 변수 대입·감싸는 명령(sudo·env·nohup·timeout…)을 벗긴다 → (낱말, sudo -n 여부).

    `assigns` 목록을 주면 벗긴 변수 대입(`GIT_DIR=…` 등)을 거기에 모은다(R1097-28).
    """
    sudo_n = False
    assigns = [] if assigns is None else assigns
    while words:
        w = words[0]
        if ASSIGN.match(w):
            assigns.append(w)
            words = words[1:]
        elif w in ("sudo", "doas"):
            words, i = words[1:], 0
            while i < len(words) and words[i].startswith("-"):
                sudo_n = sudo_n or words[i] in ("-n", "--non-interactive") or (
                    not words[i].startswith("--") and "n" in words[i][1:])
                i += 2 if words[i] in ("-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U") else 1
            words = words[i:]
        elif w in ("env", "nohup", "nice", "time", "command", "exec", "stdbuf", "ionice"):
            words, i = words[1:], 0
            while i < len(words) and (words[i].startswith("-") or ASSIGN.match(words[i])):
                if ASSIGN.match(words[i]):
                    assigns.append(words[i])
                i += 2 if words[i] in ("-n", "-u", "-c", "-C") else 1
            words = words[i:]
        elif w == "timeout":
            words, i = words[1:], 0
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in ("-s", "-k", "--signal", "--kill-after") else 1
            words = words[i + 1:]
        else:
            break
    return words, sudo_n


def _operands(args: list) -> list:
    out, raw = [], False
    for a in args:
        if raw or not a.startswith("-") or a == "-":
            out.append(a)
        elif a == "--":
            raw = True
    return out


def _sed_inplace(args: list) -> bool:
    """sed 제자리 편집인가 — -i · --in-place · 묶음(-ni · -Ei.bak). -e·-f 뒤 글자는 값이다(R1090-7)."""
    for a in args:
        if a == "--":
            break
        if a.startswith("--in-place"):
            return True
        if a.startswith("-") and not a.startswith("--"):
            for ch in a[1:]:
                if ch in "ef":
                    break
                if ch == "i":
                    return True
    return False


def _target_dir(args: list):
    """-t DIR · -tDIR · --target-directory=DIR 의 값 — 없으면 None (R1090-8)."""
    for i, a in enumerate(args):
        if a == "--":
            break
        if a in ("-t", "--target-directory") and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--target-directory="):
            return a.split("=", 1)[1]
        if a.startswith("-t") and len(a) > 2 and not a.startswith("--"):
            return a[2:]
    return None


def _write_targets(name: str, args: list) -> list:
    if name == "sed":
        if not _sed_inplace(args):
            return []
        ops = _operands(args)
        return ops if any(a in ("-e", "-f") or a.startswith("--expression") for a in args) else ops[1:]
    if name == "dd":
        return [a[3:] for a in args if a.startswith("of=")]
    if name not in WRITERS:
        return []
    ops = _operands(args)
    tdir = _target_dir(args) if name in LAST_ONLY | {"mv"} else None
    if tdir is not None:
        return [tdir] + ([o for o in ops if o != tdir] if name == "mv" else [])
    if name in LAST_ONLY:
        return ops[-1:]
    if name in MODE_FIRST:
        return ops[1:]
    return ops


def _git_parse(words: list, cwd: str):
    """git 전역 옵션을 읽는다 → (실행 위치, 하위 명령, 인수, 저장소 덮어쓰기 옵션 목록, -c 설정 목록).

    `--git-dir`·`--work-tree`·`-c core.worktree`·`-c core.bare` 는 실제로 바뀌는 저장소를 확정할 수 없게 한다 —
    네 번째 칸에 모아 commit·push·파괴적 git 을 판정 불가로 돌린다(R1090-2 · R1097-2).
    """
    where, i, tree, over, cfg = cwd, 1, None, [], []
    while i < len(words) and words[i].startswith("-"):
        t = words[i]
        val = words[i + 1] if i + 1 < len(words) else ""
        if t.startswith(("--git-dir", "--work-tree")):
            over.append(t.split("=", 1)[0])
        if t == "-c" and val.split("=", 1)[0].lower() in ("core.worktree", "core.bare"):
            over.append("-c " + val.split("=", 1)[0])
        if t == "-c":
            cfg.append(val)
        elif t.startswith("-c") and len(t) > 2:
            cfg.append(t[2:])
        if t == "-C":
            where = _abs(val, where) if where else (val if val.startswith("/") else None)
        elif t == "--work-tree" or t.startswith("--work-tree="):
            tree = _abs(val if t == "--work-tree" else t.split("=", 1)[1], where)
        elif t == "--git-dir" or t.startswith("--git-dir="):
            gd = _abs(val if t == "--git-dir" else t.split("=", 1)[1], where)
            tree = tree or (os.path.dirname(gd) if os.path.basename(gd) == ".git" else gd)
        i += 2 if t in GIT_VALUE_OPTS else 1
    verb = words[i] if i < len(words) else ""
    return tree or where, verb, words[i + 1:], over, cfg


def _short_has(args: list, letters: str) -> bool:
    return any(a.startswith("-") and not a.startswith("--") and set(a[1:]) & set(letters) for a in args)


def git_destructive(verb: str, args: list):
    """(승인 종류, 표시) — 파괴적이 아니면 ("", "")."""
    if verb == "push":
        if (_short_has(args, "fd") or any(a in ("--force", "--delete", "--mirror", "--prune") or
                                          a.startswith("--force-with-lease") for a in args)):
            return "force", "push --force/삭제/미러"
        if any(o.startswith(("+", ":")) for o in _push_split(args)[1]):
            return "force", "push 강제 refspec(+)·원격 참조 삭제(:)"
    if verb == "reset" and "--hard" in args:
        return "reset", "reset --hard"
    if verb == "branch" and (_short_has(args, "dD") or "--delete" in args):
        return "branch-delete", "브랜치 삭제"
    if verb == "tag" and (_short_has(args, "d") or "--delete" in args):
        return "tag-delete", "태그 삭제"
    if verb == "rebase":
        return "rebase", "rebase"
    return "", ""


def target_refs(verb: str, args: list):
    """파괴적 git 이 지우거나 덮을 참조 — 확정할 수 없으면 None (R1121-25).

    branch·tag 삭제는 피연산자, push 는 refspec 의 대상(+src:dst 의 dst · :ref · +ref)이다. refspec 이 없거나
    --mirror·--prune·--all·--tags 처럼 대상이 설정·원격 상태로 정해지면 확정할 수 없다.
    """
    if verb in ("branch", "tag"):
        ops = [a for a in args if not a.startswith("-")]
        return ops or None
    if verb != "push" or any(a in ("--mirror", "--prune", "--all", "--branches", "--tags") for a in args):
        return None
    out = []
    for ref in _push_split(args)[1]:
        ref = ref.lstrip("+")
        dst = ref.split(":", 1)[1] if ":" in ref else ref
        if not dst:
            return None
        out.append(dst)
    return out or None


PUSH_VALUE_OPTS = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}
GITEA_HOST = "192.168.0.57"


def _push_split(args: list):
    """push 의 (저장소, refspec 목록) — 위치 인수 첫째가 저장소이고 없으면 --repo, 그것도 없으면 None(기본 원격).

    git 은 위치 인수가 있으면 --repo 보다 그것을 쓴다(R1097-34). 값을 받는 옵션의 값은 refspec 이 아니다.
    """
    pos, repo, i, raw = [], None, 0, False
    while i < len(args):
        a = args[i]
        if raw or not a.startswith("-") or a == "-":
            pos.append(a)
        elif a == "--":
            raw = True
        elif a.startswith("--repo="):
            repo = a.split("=", 1)[1]
        elif a in PUSH_VALUE_OPTS:
            if a == "--repo" and i + 1 < len(args):
                repo = args[i + 1]
            i += 1
        i += 1
    return (pos[0], pos[1:]) if pos else (repo, [])


def _push_operands(args: list) -> list:
    """push 의 [원격, refspec…] — 옛 호출용."""
    remote, refs = _push_split(args)
    return ([remote] if remote else []) + refs


def push_dests(where: str, gargs: list, cfg=()):
    """git 이 실제로 쓸 push URL 목록 — 확인할 수 없으면 None (R1090-3·4·5 · R1097-3·4·5·29).

    원격을 생략하면 branch.<b>.pushRemote → remote.pushDefault → branch.<b>.remote → origin 순으로 고른다.
    이름이면 `remote get-url --push --all`(pushurl·insteadOf 반영), URL·경로면 `ls-remote --get-url`(insteadOf 반영)이고
    pushInsteadOf 규칙이 하나라도 있으면 URL 인수는 확인 불가다. 명령의 -c 설정을 같은 조회에 싣는다.
    """
    remote, _ = _push_split(gargs)
    pre = ["git"] + [x for kv in cfg for x in ("-c", kv)] + ["-C", where]

    def q(*a):
        r = subprocess.run(pre + list(a), capture_output=True, text=True, timeout=_timeout())
        return r.returncode, r.stdout.strip()

    try:
        if not remote:
            rc, br = q("symbolic-ref", "--short", "-q", "HEAD")
            keys = ([f"branch.{br}.pushRemote"] if rc == 0 and br else []) + ["remote.pushDefault"] + (
                [f"branch.{br}.remote"] if rc == 0 and br else [])
            for k in keys:
                rc, v = q("config", "--get", k)
                if rc == 0 and v:
                    remote = v
                    break
                if rc not in (0, 1):
                    return None
            if not remote:                              # R1121-14 — git 의 기본: 등록 원격이 하나면 그것, 아니면 origin
                rc, names = q("remote")
                if rc != 0:
                    return None
                names = names.split()
                remote = names[0] if len(names) == 1 else "origin"
        if remote == ".":
            return ["."]                                    # 같은 저장소의 로컬 참조 — 원격 push 가 아니다
        if "/" in remote or ":" in remote:
            rc, url = q("ls-remote", "--get-url", remote)
            rc2, _ = q("config", "--get-regexp", r"^url\..*\.pushinsteadof$")
            return [url] if rc == 0 and url and rc2 == 1 else None
        rc, out = q("remote", "get-url", "--push", "--all", remote)
        return out.splitlines() if rc == 0 and out else None
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None


def url_host(url: str) -> str:
    """URL·scp 형식(user@host:path)의 호스트 — 로컬 경로면 빈 문자열."""
    m = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^@/]*@)?(\[[^\]]+\]|[^:/]+)", url, re.I)
    if m:
        return "" if url.lower().startswith("file:") else m.group(1).lower()
    m = re.match(r"^(?:[^@/:]+@)?([^:/]+):", url)
    return m.group(1).lower() if m and not url.startswith("/") else ""


def _redact(url: str) -> str:
    return re.sub(r"//[^@/]*@", "//***@", url)


def _curl_writes(args: list, name: str = "curl") -> bool:
    """curl·wget 이 쓰기 요청인가 — 메서드·본문·업로드·키 헤더. 짧은 옵션 묶음(-sXPUT · -Ffield · -Tfile)과
    값이 따로 오는 긴 옵션(--method DELETE)도 본다(R1093-1·2 · R1095-1 · R1097-25·26)."""
    for i, a in enumerate(args):
        nxt = args[i + 1] if i + 1 < len(args) else ""
        if a == "--":
            break
        if a.startswith("--"):
            key, eq, val = a.partition("=")
            val = val if eq else nxt
            if key in ("--request", "--method") and val.upper() in HTTP_WRITE:
                return True
            if key.startswith(CURL_DATA) or key in ("--form-string", "--post-data", "--post-file", "--body-data",
                                                     "--body-file", "--upload-file"):
                return True
            if key == "--header" and RM_HEADER.search(val):
                return True
            continue
        if not a.startswith("-") or a == "-" or name != "curl":
            continue
        for j, ch in enumerate(a[1:], 1):
            if ch in CURL_VALUE_SHORT:
                val = a[j + 1:] or nxt
                if ch == "X" and val.upper() in HTTP_WRITE:
                    return True
                if ch in "dFT":
                    return True
                if ch == "H" and RM_HEADER.search(val):
                    return True
                break
    return False


REASON = {
    "agenttest": "~/AgentTest 는 참조 전용 — 수정·push 금지",
    "claude_md": "~/CLAUDE.md 는 machines/sim-desktop.md 를 가리키는 심볼릭 링크 — 대상 파일을 고친다",
    "backtick": "백틱이 든 python -c 는 셸이 그 구절을 명령으로 실행해 지운다 — 파일에 써서 실행한다",
    "systemctl": "AX 서비스는 sudo -n /usr/bin/systemctl 로 다룬다(polkit 멈춤 회피)",
    "redmine": "Redmine 쓰기는 ax-client MCP 로만 — 직접 API 호출·키 조회 금지",
    "github": "GitHub 는 Gitea 푸시 미러 — origin(Gitea)에만 push 한다",
    "gitea": "push 는 Gitea(192.168.0.57)로만 — 목적지 {} 는 Gitea 가 아니다(GitHub 는 Gitea 푸시 미러)",
}


UNSURE = "판정 불가"
GIT_ENV = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR",
           "GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS",
           "GIT_NAMESPACE", "GIT_ALTERNATE_OBJECT_DIRECTORIES"}
UNRESOLVED = re.compile(r"[$*?[{`]|^~[^/]")         # 셸이 실행 때 바꾸는 표기 — 변수·글롭·중괄호·치환·~user
WRITE_IN_SUBST = "명령 치환 안의 쓰기·git·서비스 명령은 확정할 수 없다"


def _unsure(what: str) -> str:
    """판정 불가 사유 — 멈추고 사람에게 묻는다(`#1339` ②③)."""
    return (f"{UNSURE} — {what}. 단순한 형태(절대 경로·한 명령씩)로 다시 실행하거나, 이 명령 원문을 사용자에게 보이고 "
            "채팅 Y/N 승인(approves=unresolved)을 받은 뒤 같은 명령을 다시 실행")


def _git_env(assigns: list) -> list:
    return sorted({a.split("=", 1)[0] for a in assigns if a.split("=", 1)[0] in GIT_ENV
                   or a.startswith("GIT_CONFIG_KEY_") or a.startswith("GIT_CONFIG_VALUE_")})


def _near_protected(path: str) -> bool:
    """이 경로(확정된 앞부분)에서 보호 대상에 닿을 수 있나 — AgentTest 안팎 · ~/CLAUDE.md."""
    for p in (AT_ROOT, HOME + "/CLAUDE.md"):
        if p == path or p.startswith(path.rstrip("/") + "/") or p.startswith(path) or path.startswith(p + "/"):
            return True
    return False


SAFE_VARS = re.compile(r"\$(\$|(RANDOM|PPID|BASHPID)(?![A-Za-z0-9_])|\{(RANDOM|PPID|BASHPID)\})")  # R1121-7 이름 전체


def _unresolved_target(raw: str, cwd: str) -> bool:
    """셸 확장이 남은 쓰기 대상이 보호 대상에 닿을 수 있나 (R1090-6 · R1097-6).

    변수·명령 치환은 값에 `/`·`..` 가 들 수 있어 어디든 가리킬 수 있다 — 판정 불가. 글롭·중괄호는 확정된 앞부분이
    보호 대상 쪽일 때만 판정 불가(`/tmp/*.log` 는 통과). 숫자·난수 변수(`$$`·`$RANDOM`)는 경로를 바꾸지 않는다.
    """
    text = SAFE_VARS.sub("0", raw[len("$HOME"):] if raw.startswith("$HOME/") else raw)
    m = UNRESOLVED.search(text)
    if not m:
        return False
    head, rest = text[:m.start()], text[m.start():]
    if "$" in rest or "`" in rest or ".." in rest or re.search(r"\.[*?[]", rest) or head.startswith("~") and not head.startswith("~/"):
        return True
    if raw.startswith("$HOME/"):
        head = HOME + "/" + head
    return _near_protected(_abs(head, cwd) if head else (cwd or HOME))


def _phys(raw: str, cwd: str) -> str:
    """커널이 푸는 대로의 실제 경로 — 글자 정리(normpath)보다 먼저 링크를 따라간다(`link/..` 는 링크 대상의 부모)."""
    if raw == "~" or raw.startswith("~/"):
        raw = HOME + raw[1:]
    elif raw.startswith("$HOME"):
        raw = HOME + raw[5:]
    return os.path.realpath(os.path.join(cwd or HOME, raw))


def _rule_files(name: str, args: list, redirs: list, cwd: str, git) -> str:
    """쓰기 대상(리다이렉트·쓰기 명령·git 쓰기 하위 명령의 위치)이 보호 경로인가."""
    raws = redirs + _write_targets(name, args)
    shaky = [t for t in raws if _unresolved_target(t, cwd)]
    if shaky:
        return _unsure(f"쓰기 대상 {shaky[0]} 을(를) 확정할 수 없다(변수·와일드카드·치환)")
    targets = [_abs(t, cwd) for t in raws]
    if git and git[1] in GIT_WRITE:
        targets.append(git[0])
    targets += [os.path.realpath(t) for t in targets if not t.startswith(HOME + "/CLAUDE.md")]   # 링크 너머(R1090-13)
    targets += [_phys(t, cwd) for t in raws]            # 링크/.. 는 글자 정리 전에 실제 경로로(R1097-41)
    if any(t == AT_ROOT or t.startswith(AT_ROOT + "/") for t in targets) or (
            cwd.startswith(AT_ROOT) and targets and git):
        return REASON["agenttest"]
    if any(t == HOME + "/CLAUDE.md" for t in targets):
        return REASON["claude_md"]
    return ""


def _rule_subst(seg: str, depth: int = 0) -> str:
    """명령 치환 본문에 쓰기·git 쓰기·서비스·HTTP 명령이 있으면 판정 불가(R1090-11 · R1097-11)."""
    for body in substitutions(seg):
        try:
            parts = [(p["text"], *_tokens(p["text"])) for p in split_ops(body)]
        except ValueError:
            return _unsure(WRITE_IN_SUBST)
        for text, words, redirs in parts:
            words, _ = _unwrap(words)
            name = os.path.basename(words[0]) if words else ""
            args = words[1:]
            git_verb = _git_parse(words, HOME)[1] if name == "git" else ""
            if (redirs or _write_targets(name, args) or git_verb in GIT_WRITE or git_verb in ("commit", "push")
                    or name in ("systemctl", "curl", "wget", "dd") or (depth < 3 and _rule_subst(text, depth + 1))):
                return _unsure(WRITE_IN_SUBST)
    return ""


PY_VALUE_OPTS = "WX"                                    # 값을 받는 짧은 옵션 — -W ignore · -Wignore · -X utf8
PY_VALUE_LONG = ("--check-hash-based-pycs",)


def _py_inline(args: list) -> bool:
    """python 이 -c 로 코드를 받나 — -c · -Bc 묶음 · -W/-X 값 뒤의 -c (R1121-20).

    -m 은 모듈 실행이라 그 뒤 글자는 모듈 이름이다(-mcompileall 의 c 는 -c 가 아니다, R1121-21).
    스크립트 이름 뒤 인수는 그 스크립트의 것이다.
    """
    i = 0
    while i < len(args):
        a = args[i]
        if not a.startswith("-") or a in ("-", "--"):
            return False
        if a.startswith("--"):
            i += 2 if a in PY_VALUE_LONG else 1
            continue
        for k, ch in enumerate(a[1:], 1):
            if ch == "c":
                return True
            if ch == "m":
                return False
            if ch in PY_VALUE_OPTS:
                if k == len(a) - 1:
                    i += 1                              # 값이 다음 인수
                break
        i += 1
    return False


def _systemctl_operands(args: list) -> list:
    """systemctl 피연산자 — --host·-M 같은 값 옵션의 값은 빼고 본다(R1090-14)."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in SYSTEMCTL_VALUE_OPTS:
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def _rule_command(seg: str, name: str, args: list, sudo_n: bool) -> str:
    """명령 하나에 붙은 규칙 — 백틱 python -c · sudo -n 없는 AX systemctl · Redmine 쓰기."""
    if PY_NAME.match(name) and "`" in seg and _py_inline(args):
        return REASON["backtick"]                       # 따옴표와 무관하게 막는다(#1339 T4 · D1 철회)
    if name == "systemctl" and not sudo_n:
        ops = _systemctl_operands(args)
        if ops and ops[0] in SYSTEMCTL_VERBS and any(u.startswith("ax-") for u in ops[1:]):
            return REASON["systemctl"]
    if name in ("curl", "wget") and any(":8080" in a or "redmine" in a.lower() for a in args) and _curl_writes(args, name):
        return REASON["redmine"]
    return ""


def _rule_git(git, issue, staged_key, approved, remote_url, env=()) -> str:
    """git 하위 명령 — GitHub push · 파괴적(종류별 승인) · commit/push(worktree 또는 승인) · 키."""
    where, verb, gargs = git[:3]
    over = list(git[3]) if len(git) > 3 else []
    cfg = list(git[4]) if len(git) > 4 else []
    if verb == "push" and not (over or env):
        dests = remote_url(where, gargs, cfg)
        if dests is None:
            return _unsure("push 목적지를 확인할 수 없다(원격 조회 실패·없는 원격·pushInsteadOf)")
        bad = [u for u in dests if u != "." and url_host(u) != GITEA_HOST]
        if bad:
            return REASON["gitea"].format(_redact(bad[0]))
    kind, what = git_destructive(verb, gargs)
    if (what or verb in ("commit", "push")) and (over or env):
        return _unsure(f"git {verb} 의 실제 저장소를 확정할 수 없다({', '.join(over + list(env))})")
    if what:
        refs = target_refs(verb, gargs) if kind in REF_KINDS else None
        if kind in REF_KINDS and not refs:
            return _unsure(f"파괴적 git({what}) 의 대상 참조를 확정할 수 없다 — 대상 참조를 명령에 적어 다시 실행")
        ok = approved(kind, where, refs) if refs else approved(kind, where)
        return "" if ok else (f"파괴적 git({what}) — 지울 목록을 보이고 채팅으로 승인을 받은 뒤 "
                              "(질문 장부에 등록·답 기록, 대상 참조는 scope.refs) 다시 실행")
    if verb not in ("commit", "push"):
        return ""
    if not _in_issue_tree(where, issue) and not approved(verb, where):
        return (f"git {verb} — 활성 일감 worktree 밖이다. 채팅으로 승인을 받은 뒤"
                "(질문 장부에 등록·답 기록) 다시 실행")
    key = _key_verdict(staged_key(where, gargs)) if verb == "commit" else ""
    return KEY_REASON[key] if key else ""


def _cwd_sensitive(name: str, args: list, redirs: list, words: list) -> bool:
    """실행 위치를 모르면 판정이 달라지는 명령인가 — 상대 쓰기 대상 · git 쓰기 · 상대 cd."""
    rel = [t for t in redirs + _write_targets(name, args) if not t.startswith(("/", "~", "$HOME"))]
    if rel:
        return True
    if name == "git":
        verb = _git_parse(words, "/")[1]
        return verb in GIT_WRITE or verb in ("commit", "push")
    return False


def _run_split(states: list, op):
    """(실행되는 상태, 건너뛰는 상태) — 상태는 (위치, 직전 결과 ok·fail·?)."""
    if op == "&&":
        return ([s for s in states if s[1] != "fail"],
                [(c, "fail") for c, r in states if r != "ok"])
    if op == "||":
        return ([s for s in states if s[1] != "ok"],
                [(c, "ok") for c, r in states if r != "fail"])
    return list(states), []


def _cd_effect(words: list, cwd):
    """cd·pushd·popd 뒤의 상태 — 확정 못 하는 이동(popd · cd - · 변수)은 위치 None."""
    name = os.path.basename(words[0])
    ops = _operands(words[1:])
    if name == "popd" or (ops and ops[0] == "-"):
        return [(None, "?")]
    raw = ops[0] if ops else "~"
    if UNRESOLVED.search(raw) or (cwd is None and not raw.startswith(("/", "~"))):
        return [(None, "?")]
    t = _abs(raw, cwd)
    return [(t, "ok")] if os.path.isdir(t) else [(t, "ok"), (cwd, "fail")]


def judge_bash(cmd: str, cwd: str, issue=None, staged_key=None, approved=lambda kind, *a: False, remote_url=None,
               allow_unsure=False):
    """(판정, 사유) — 판정은 "deny" · None(통과). approved(kind) 는 채팅 승인 여부.

    `#1339` T1 — 조각마다 실행될 수 있는 위치 집합을 따라간다(조건부 &&·|| · 파이프·백그라운드 · 서브셸 괄호 ·
    pushd/popd · cd -). 위치를 모르거나 위치마다 판정이 갈리면 그 명령은 판정 불가로 멈춘다.
    allow_unsure — 판정 불가 승인을 쓸 때: 판정 불가 조각은 넘기고 나머지 규칙은 그대로 본다(R1121-23).
    """
    staged_key = staged_key or _staged_has_key
    remote_url = remote_url or push_dests
    if RM_KEY.search(cmd):
        return "deny", REASON["redmine"]
    try:
        parsed = [(seg, *_tokens(seg["text"])) for seg in split_ops(cmd)]
    except (ValueError, RecursionError):                        # 해석 실패 → 옛 정규식, 아니면 판정 불가
        decision, why = _judge_unparsed(cmd, cwd, issue, staged_key, approved)
        return (None, "") if allow_unsure and why.startswith(UNSURE) else (decision, why)
    states, stack, env_taint, i = [(cwd, "?")], [], [], 0
    while i < len(parsed):
        j = i
        while j + 1 < len(parsed) and parsed[j + 1][0]["op"] == "|":
            j += 1
        group = parsed[i:j + 1]
        single = j == i and not (j + 1 < len(parsed) and parsed[j + 1][0]["op"] == "&")
        for _ in range(group[0][0]["open"]):
            stack.append(list(states))
        run, skip = _run_split(states, group[0][0]["op"])
        cwds = sorted({c for c, _ in run}, key=lambda c: (c is None, c or ""))
        after = []
        for seg, words, redirs in group:
            assigns = []
            words, sudo_n = _unwrap(words, assigns)
            try:
                why = _judge_piece(seg["text"], words, redirs, sudo_n, cwds, issue, staged_key, approved, remote_url,
                                   _git_env(assigns) or env_taint)
            except BudgetSpent:                         # R1151-1 — 판정 못 한 조각은 승인 재판정에서도 넘기지 않는다
                return "deny", _unsure("훅 시간 예산을 다 썼다(조회가 너무 많다) — 명령을 나눠 실행")
            except Exception as exc:                    # noqa: BLE001 — 규칙 안 실패는 그 명령을 막는다(#1339 ④)
                return "deny", _unsure(f"판정 중 오류({type(exc).__name__})")
            if why and not (allow_unsure and why.startswith(UNSURE)):
                return "deny", why
            name = os.path.basename(words[0]) if words else ""
            if name in ("export", "declare", "typeset") and _git_env(words[1:]):
                env_taint = _git_env(words[1:])                 # 뒤 git 명령의 저장소를 바꾼다
            if single and name in ("cd", "pushd", "popd"):
                after = [s for c in cwds for s in _cd_effect(words, c)]
        if not single or not after:
            after = [(c, "?") for c in cwds]
        states = list(dict.fromkeys(skip + after))
        for _ in range(group[-1][0]["close"]):
            saved = stack.pop() if stack else [(None, "?")]
            states = list(dict.fromkeys((c, "?") for c, _ in saved))
        i = j + 1
    return None, ""


def _judge_piece(text, words, redirs, sudo_n, cwds, issue, staged_key, approved, remote_url, env) -> str:
    """명령 하나 — 위치와 무관한 규칙을 먼저, 위치가 둘 이상이면 위치마다 판정해 같을 때만 따른다."""
    name = os.path.basename(words[0]) if words else ""
    args = words[1:]
    why = _rule_command(text, name, args, sudo_n) or _rule_subst(text)
    if why:
        return why
    if None in cwds and _cwd_sensitive(name, args, redirs, words):
        return _unsure("실행 위치를 확정할 수 없다(조건부·서브셸 cd · popd · cd - · 변수 경로)")
    verdicts = []
    for c in [c for c in cwds if c is not None]:
        git = _git_parse(words, c) if name == "git" else None
        verdicts.append(_rule_files(name, args, redirs, c, git)
                        or (_rule_git(git, issue, staged_key, approved, remote_url, env) if git else ""))
    if not verdicts and None in cwds:
        # R1121-1 — 위치를 몰라도 쓰기 대상은 모두 절대 경로다(상대면 위에서 판정 불가) — 어느 위치에서든 같은 판정
        verdicts.append(_rule_files(name, args, redirs, "/", None))
    found = set(verdicts)
    if len(found) <= 1:
        return verdicts[0] if verdicts else ""
    # R1151-2 — 한 갈래라도 명시 금지면 그 사유로 막는다(평소·승인 재판정 모두, #1360 사용자 결정):
    # 판정 불가로 합치면 판정 불가 승인이 금지 갈래까지 풀어 준다
    hit = next((v for v in verdicts if v and not v.startswith(UNSURE)), "")
    return hit or next(v for v in verdicts if v)


def _judge_unparsed(cmd, cwd, issue, staged_key, approved):
    """셸 해석 실패(짝 없는 따옴표 등) — 옛 정규식이 막으면 그 사유, 보호 대상에 닿을 명령이면 판정 불가."""
    decision, why = _judge_regex(cmd, cwd, issue, staged_key, approved)
    if decision:
        return decision, why
    if re.search(r"\b(git|rm|mv|cp|tee|touch|ln|install|rsync|sed|dd|truncate|systemctl|curl|wget|python[0-9.]*)\b|>", cmd):
        return "deny", _unsure("명령을 해석하지 못했다(짝 없는 따옴표 등)")
    return None, ""


def judge(tool: str, inp: dict, cwd: str, issue=None, staged_key=None, approved=lambda kind, *a: False,
          allow_unsure=False):
    if tool == "Bash":
        return judge_bash(str(inp.get("command") or ""), cwd, issue, staged_key, approved, allow_unsure=allow_unsure)
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        raw = str(inp.get("file_path") or inp.get("notebook_path") or "")
        path = _abs(raw, cwd) if raw else ""            # D2(#1336) — ~ · 상대 · . · .. 를 풀어 비교한다
        if path == AT_ROOT or path.startswith(AT_ROOT + "/"):
            return "deny", "~/AgentTest 는 참조 전용 — 수정 금지"
        if path == HOME + "/CLAUDE.md":
            return "deny", "~/CLAUDE.md 는 심볼릭 링크 — ~/ax-cluster/machines/sim-desktop.md 를 고친다"
    return None, ""


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    def opt(name, default):
        return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default
    source = opt("--source", "claude")
    ledger, lock = opt("--ledger", LEDGER), opt("--lock", LOCK)     # 검사용 — 운영은 기본 경로
    start_budget()
    session, tool = "", ""
    try:
        data = json.loads(sys.stdin.read() or "{}")
        session = str(data.get("session_id") or "")
        tool = str(data.get("tool_name") or "")
        tool_input = data.get("tool_input") or {}
        def approved(kind, where=None, refs=None):
            return chat_approved(session, kind, ledger, scope=with_refs(git_scope(where), refs))

        args = (str(data.get("tool_name") or ""), tool_input, str(data.get("cwd") or ""), _active_issue(lock))
        decision, reason = judge(*args, approved=approved)
        if decision and reason.startswith(UNSURE):      # 사용자가 이 원문 그대로를 승인했나(1회용, #1339 T5)
            cmd = str(tool_input.get("command") or "") if isinstance(tool_input, dict) else ""
            if cmd and _approval(session, "unresolved", ledger, None, {"command": cmd}):
                # R1121-23 — 승인은 판정 불가 조각만 푼다. 명령 나머지의 명시 금지는 그대로 막는다
                decision, reason = judge(*args, approved=approved, allow_unsure=True)
                q = None if decision else take_unresolved(ledger, session, cmd)     # R1121-22 확인·소비 한 잠금
                if q:
                    print(f"[pre_tool_guard] 판정 불가 명령 — 채팅 승인 {q.get('id')} 으로 한 번 통과", file=sys.stderr)
                    return 0
                if not decision:
                    decision, reason = "deny", _unsure("판정 불가 명령 승인을 쓰지 못했다(이미 썼거나 장부 쓰기 실패)")
    except Exception as exc:                                    # noqa: BLE001 — 최상위만 fail-open, 장부에 남긴다
        kept = record_failure(ledger, session, tool, exc) if session else False
        print(f"[pre_tool_guard] 판정 실패 — 통과: {type(exc).__name__}: {exc}"
              f"{' (장부 guard_failures 기록)' if kept else ''}", file=sys.stderr)
        return 0
    if not decision:
        return 0
    reason = f"[ax-guard] {reason}"
    if source == "codex":
        print(reason, file=sys.stderr)
        return 2
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
