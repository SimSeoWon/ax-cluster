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
import re
import subprocess
import sys
from pathlib import Path

HOME = "/home/sim"
REPO = Path(__file__).resolve().parents[4]
LOCK = REPO / "AXCluster" / "issue_lock.json"
ISSUES = REPO / ".ax-issues"
LEDGER = REPO / "AXCluster" / "interview_ledger.json"
APPROVAL_SEC = 600
ASK_COMMIT = re.compile(r"(커밋|commit|push|푸시)", re.I)
ASK_DESTRUCTIVE = re.compile(r"(파괴|force|reset|rebase|브랜치.{0,4}삭제|태그.{0,4}삭제|지울|되돌)", re.I)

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


def _active_issue():
    try:
        a = json.loads(LOCK.read_text(encoding="utf-8")).get("active") or {}
        return a.get("issue_id") if a.get("state") == "active" else None
    except (OSError, ValueError):
        return None


def _in_issue_tree(path: str, issue) -> bool:
    if issue is None or not path:
        return False
    try:
        Path(path).resolve().relative_to((ISSUES / str(issue)).resolve())
        return True
    except (ValueError, OSError):
        return False


def chat_approved(session: str, kind: str, ledger=LEDGER, now=None) -> bool:
    """같은 세션에서 그 작업을 묻는 질문에 채팅 승인(confirm)이 APPROVAL_SEC 안에 기록됐나."""
    from datetime import datetime, timezone
    if not session:
        return False
    try:
        qs = json.loads(Path(ledger).read_text(encoding="utf-8")).get("questions") or []
    except (OSError, ValueError):
        return False
    pat = ASK_DESTRUCTIVE if kind == "destructive" else ASK_COMMIT
    now = now or datetime.now(timezone.utc)
    for q in reversed(qs):
        if q.get("session") != session or q.get("action") != "confirm" or not q.get("answered_at"):
            continue
        try:
            age = (now - datetime.fromisoformat(q["answered_at"])).total_seconds()
        except (TypeError, ValueError):
            continue
        if 0 <= age <= APPROVAL_SEC and pat.search(str(q.get("question") or "")):
            return True
    return False


def _staged_has_key(path: str) -> bool:
    try:
        out = subprocess.run(["git", "-C", path, "diff", "--cached"], capture_output=True,
                             text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(KEY_IN_DIFF.search(out))


def judge_bash(cmd: str, cwd: str, issue=None, staged_key=_staged_has_key, approved=lambda kind: False):
    """(판정, 사유) — 판정은 "deny" · None(통과). approved(kind) 는 채팅 승인 여부."""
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
            if approved("destructive"):
                continue
            return "deny", (f"파괴적 git({what}) — 지울 목록을 보이고 채팅으로 승인을 받은 뒤 "
                            "(질문 장부에 등록·답 기록) 다시 실행")
        if verb not in ("commit", "push"):
            continue
        where = _git_dir(cmd, opts, cwd)
        if verb == "commit" and staged_key(where):
            return "deny", "스테이징에 API 키로 보이는 값이 있다 — 키는 문서·커밋에 쓰지 않는다"
        if not _in_issue_tree(where, issue) and not approved("commit"):
            return "deny", (f"git {verb} — 활성 일감 worktree 밖이다. 채팅으로 승인을 받은 뒤"
                            "(질문 장부에 등록·답 기록) 다시 실행")
    return None, ""


def judge(tool: str, inp: dict, cwd: str, issue=None, staged_key=_staged_has_key, approved=lambda kind: False):
    if tool == "Bash":
        return judge_bash(str(inp.get("command") or ""), cwd, issue, staged_key, approved)
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = str(inp.get("file_path") or inp.get("notebook_path") or "")
        if path.startswith(HOME + "/AgentTest/"):
            return "deny", "~/AgentTest 는 참조 전용 — 수정 금지"
        if path == HOME + "/CLAUDE.md":
            return "deny", "~/CLAUDE.md 는 심볼릭 링크 — ~/ax-cluster/machines/sim-desktop.md 를 고친다"
    return None, ""


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    source = argv[argv.index("--source") + 1] if "--source" in argv else "claude"
    try:
        data = json.loads(sys.stdin.read() or "{}")
        session = str(data.get("session_id") or "")
        decision, reason = judge(str(data.get("tool_name") or ""), data.get("tool_input") or {},
                                 str(data.get("cwd") or ""), _active_issue(),
                                 approved=lambda kind: chat_approved(session, kind))
    except Exception as exc:                                    # fail-open
        print(f"[pre_tool_guard] 판정 실패 — 통과: {exc}", file=sys.stderr)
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
