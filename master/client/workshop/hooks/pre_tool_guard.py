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
LOCK = REPO / "AXCluster" / "issue_lock.json"
ISSUES = REPO / ".ax-issues"
LEDGER = REPO / "AXCluster" / "interview_ledger.json"
APPROVAL_SEC = 600
# 승인은 작업 종류별이다(`#1336`) — 커밋 승인으로 push 가, rebase 승인으로 reset 이 풀리지 않는다.
# 종류는 질문 등록 때 실은 승인 대상 칸(`approves`)으로만 읽는다 — 질문 문장 낱말을 추측하지 않는다.
APPROVE_KINDS = ("commit", "push", "force", "reset", "branch-delete", "tag-delete", "rebase")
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
    except (OSError, ValueError):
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


def chat_approved(session: str, kind: str, ledger=LEDGER, now=None) -> bool:
    """같은 세션에서 승인 대상(`approves`)에 그 작업이 든 Y/N 질문의 **최신 답**이 APPROVAL_SEC 안의 Y 인가.

    Y = 1번 + confirm. 같은 작업을 물은 더 나중 질문의 답이 N·후속이면 앞선 Y 는 무효다.
    """
    from datetime import datetime, timezone
    qs = (_load(ledger) or {}).get("questions")
    if not session or kind not in APPROVE_KINDS or not isinstance(qs, list):
        return False
    now = now or datetime.now(timezone.utc)
    for q in reversed(qs):
        if not isinstance(q, dict) or q.get("session") != session or not q.get("answered_at"):
            continue
        kinds = q.get("approves")
        if not isinstance(kinds, list) or kind not in kinds:
            continue
        try:
            age = (now - datetime.fromisoformat(str(q["answered_at"]))).total_seconds()
        except (TypeError, ValueError):
            continue
        return q.get("action") == "confirm" and q.get("pick") == 1 and 0 <= age <= APPROVAL_SEC
    return False


GIT_TIMEOUT = 4                              # 조회 하나 — 둘을 합쳐도 훅 제한(10초)보다 짧게 (R1081-2)
COMMIT_VALUE_OPTS = {"-m", "-F", "-C", "-c", "-t", "--author", "--date", "--fixup", "--squash", "--cleanup",
                     "--trailer", "--template", "--message", "--file", "--reuse-message", "--reedit-message"}


def _commit_scope(args: list):
    """(작업 트리 포함 여부, 경로 목록) — commit -a/--all 이나 경로를 주면 스테이징 밖 변경도 커밋된다."""
    paths, i, raw, every = [], 0, False, False
    while i < len(args):
        a = args[i]
        if raw or not a.startswith("-") or a == "-":
            paths.append(a)
        elif a == "--":
            raw = True
        elif a.startswith("--"):
            every = every or a in ("--all", "--include", "--only")
            i += 1 if a in COMMIT_VALUE_OPTS else 0
        else:                                           # 짧은 옵션 묶음 — -am x · -aFfile
            for j, ch in enumerate(a[1:], 1):
                every = every or ch in "aio"
                if ch in "mFCct":
                    i += 0 if a[j + 1:] else 1         # 값이 붙어 있지 않으면 다음 인수가 값이다
                    break
        i += 1
    return every or bool(paths), paths


def commit_key_check(path: str, args=()) -> str:
    """커밋에 실제로 들어갈 **추가 줄**에 API 키가 있나 — "key" · "fail"(조회 실패) · "" (#1336).

    스테이징 diff 에 더해 commit -a·경로 커밋이면 스테이징 밖 변경(추적 파일)도 본다. 삭제 줄은 보지 않는다 —
    유출된 키를 지우는 커밋은 막지 않는다. git 실패·시간 초과는 「키 없음」이 아니라 조회 실패다.
    """
    worktree, paths = _commit_scope(list(args))
    diffs = [["diff", "--cached"]] + ([["diff"]] if worktree else [])
    out = []
    for d in diffs:
        cmd = ["git", "-C", path] + d + (["--"] + paths if paths else [])
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=GIT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return "fail"
        if r.returncode != 0:
            return "fail"
        out.append(r.stdout)
    added = "\n".join(line[1:] for text in out for line in text.splitlines()
                      if line.startswith("+") and not line.startswith("+++"))
    return "key" if KEY_IN_DIFF.search(added) else ""


def _staged_has_key(path: str, args=()) -> str:
    return commit_key_check(path, args)


KEY_REASON = {"key": "커밋에 들어갈 변경에 API 키로 보이는 값이 있다 — 키는 문서·커밋에 쓰지 않는다",
              "fail": "API 키 검사를 하지 못했다(git diff 실패·시간 초과) — 확인할 수 없는 커밋은 막는다"}


def _key_verdict(res) -> str:
    """주입된 staged_key 의 bool 반환(옛 검사)과 문자열 반환을 함께 받는다."""
    return "key" if res is True else (res if res in KEY_REASON else "")


def _judge_regex(cmd: str, cwd: str, issue=None, staged_key=_staged_has_key, approved=lambda kind: False):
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
HTTP_WRITE = {"POST", "PUT", "PATCH", "DELETE"}
RM_HEADER = re.compile(r"X-Redmine-API-Key\s*:", re.I)   # 키 헤더를 실은 요청 — 판정용 패턴(헤더를 보내지 않는다)
CURL_DATA = ("--data", "--json", "--form", "--upload-file")
PY_NAME = re.compile(r"python[0-9.]*$")
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def split_commands(cmd: str) -> list:
    """명령 조각(원문) 목록 — 따옴표·$( )·백틱 안과 heredoc 본문에서는 나누지 않는다."""
    segs, buf = [], []
    q, depth, tick, docs = None, 0, False, []
    i, n = 0, len(cmd)

    def cut():
        s = "".join(buf).strip()
        if s:
            segs.append(s)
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
            buf.append(c)
            q = None if c == '"' else q
            i += 1
            continue
        if c in "'\"":
            q = c
        elif c == "`":
            tick = not tick
        elif c == "$" and cmd[i + 1:i + 2] == "(":
            depth += 1
            buf.append("$(")
            i += 2
            continue
        elif c == ")" and depth:
            depth -= 1
        elif not tick and not depth:
            if cmd.startswith("<<", i) and not cmd.startswith("<<<", i):
                m = re.match(r"<<-?\s*(['\"]?)([^\s'\";&|<>()]+)\1", cmd[i:])
                if m:
                    docs.append(m.group(2))
                    buf.append(m.group(0))
                    i += m.end()
                    continue
            if c == "\n":
                cut()
                i += 1
                while docs:                                     # heredoc 본문은 명령이 아니다
                    end = cmd.find("\n", i)
                    line = cmd[i:] if end < 0 else cmd[i:end]
                    i = n if end < 0 else end + 1
                    if line.strip() == docs[0]:
                        docs.pop(0)
                    if i >= n:
                        docs.clear()
                continue
            if c == ";":
                cut()
                i += 1
                continue
            if c in "&|":
                prev = buf[-1][-1:] if buf else ""
                if c == "&" and (prev in (">", "<") or cmd[i + 1:i + 2] == ">"):
                    buf.append(c)
                    i += 1
                    continue
                cut()
                i += 2 if cmd[i + 1:i + 2] in (c, "&") else 1
                continue
        buf.append(c)
        i += 1
    cut()
    return segs


def live_backtick(seg: str) -> bool:
    """작은따옴표 밖의 백틱이 있나 — D1(사용자 2026-12-20): 작은따옴표 안만 허용, 큰따옴표·맨 셸은 막는다."""
    q = None
    for i, c in enumerate(seg):
        if q == "'":
            q = None if c == "'" else q
        elif c == "`":
            return True
        elif c == "\\":
            continue
        elif c in "'\"" and (i == 0 or seg[i - 1] != "\\"):
            q = None if q == c else (c if q is None else q)
    return False


def _abs(path: str, cwd: str) -> str:
    if path == "~" or path.startswith("~/"):
        path = HOME + path[1:]
    elif path.startswith("$HOME"):
        path = HOME + path[5:]
    return os.path.normpath(os.path.join(cwd or HOME, path))


def _tokens(seg: str):
    """(낱말, 리다이렉트 쓰기 대상) — shlex 토큰에서 리다이렉트를 떼어 낸다."""
    lex = shlex.shlex(seg, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    toks = list(lex)
    words, targets, i = [], [], 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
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


def _unwrap(words: list):
    """앞의 변수 대입·감싸는 명령(sudo·env·nohup·timeout…)을 벗긴다 → (낱말, sudo -n 여부)."""
    sudo_n = False
    while words:
        w = words[0]
        if ASSIGN.match(w):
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


def _write_targets(name: str, args: list) -> list:
    if name == "sed":
        if not any(a.startswith("-i") or a.startswith("--in-place") for a in args):
            return []
        ops = _operands(args)
        return ops if any(a in ("-e", "-f") or a.startswith("--expression") for a in args) else ops[1:]
    if name == "dd":
        return [a[3:] for a in args if a.startswith("of=")]
    if name not in WRITERS:
        return []
    ops = _operands(args)
    if name in LAST_ONLY:
        return ops[-1:]
    if name in MODE_FIRST:
        return ops[1:]
    return ops


def _git_parse(words: list, cwd: str):
    """git 전역 옵션을 읽는다 → (실행 위치, 하위 명령, 인수)."""
    where, i, tree = cwd, 1, None
    while i < len(words) and words[i].startswith("-"):
        t = words[i]
        val = words[i + 1] if i + 1 < len(words) else ""
        if t == "-C":
            where = _abs(val, where)
        elif t == "--work-tree" or t.startswith("--work-tree="):
            tree = _abs(val if t == "--work-tree" else t.split("=", 1)[1], where)
        elif t == "--git-dir" or t.startswith("--git-dir="):
            gd = _abs(val if t == "--git-dir" else t.split("=", 1)[1], where)
            tree = tree or (os.path.dirname(gd) if os.path.basename(gd) == ".git" else gd)
        i += 2 if t in GIT_VALUE_OPTS else 1
    verb = words[i] if i < len(words) else ""
    return tree or where, verb, words[i + 1:]


def _short_has(args: list, letters: str) -> bool:
    return any(a.startswith("-") and not a.startswith("--") and set(a[1:]) & set(letters) for a in args)


def git_destructive(verb: str, args: list):
    """(승인 종류, 표시) — 파괴적이 아니면 ("", "")."""
    if verb == "push":
        if (_short_has(args, "fd") or any(a in ("--force", "--delete", "--mirror", "--prune") or
                                          a.startswith("--force-with-lease") for a in args)):
            return "force", "push --force/삭제/미러"
        if any(o.startswith(("+", ":")) for o in _push_operands(args)[1:]):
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


def _push_operands(args: list) -> list:
    """push 의 [원격, refspec…] — 값을 받는 옵션의 값은 뺀다. --repo= 는 원격이다."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("--repo="):
            out.insert(0, a.split("=", 1)[1])
        elif a in ("-o", "--push-option", "--receive-pack", "--exec", "--repo"):
            if a == "--repo" and i + 1 < len(args):
                out.insert(0, args[i + 1])
            i += 1
        elif not a.startswith("-"):
            out.append(a)
        i += 1
    return out


def _remote_url(where: str, name: str) -> str:
    try:
        r = subprocess.run(["git", "-C", where, "config", "--get", f"remote.{name}.url"],
                           capture_output=True, text=True, timeout=3)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _curl_writes(args: list) -> bool:
    for i, a in enumerate(args):
        nxt = args[i + 1] if i + 1 < len(args) else ""
        if a in ("-X", "--request") and nxt.upper() in HTTP_WRITE:
            return True
        if (a.startswith("-X") and a[2:].upper() in HTTP_WRITE) or (
                a.startswith("--request=") and a.split("=", 1)[1].upper() in HTTP_WRITE):
            return True
        if a.startswith(CURL_DATA) or a in ("-F", "-T") or (a.startswith("-d") and not a.startswith("--")):
            return True
        if a in ("-H", "--header") and RM_HEADER.search(nxt):
            return True
        if a.startswith(("--post-data", "--post-file", "--body-data", "--body-file")) or (
                a.startswith("--method") and a.split("=", 1)[-1].upper() in HTTP_WRITE):
            return True
    return False


REASON = {
    "agenttest": "~/AgentTest 는 참조 전용 — 수정·push 금지",
    "claude_md": "~/CLAUDE.md 는 machines/sim-desktop.md 를 가리키는 심볼릭 링크 — 대상 파일을 고친다",
    "backtick": "백틱이 든 python -c 는 셸이 그 구절을 명령으로 실행해 지운다 — 파일에 써서 실행한다",
    "systemctl": "AX 서비스는 sudo -n /usr/bin/systemctl 로 다룬다(polkit 멈춤 회피)",
    "redmine": "Redmine 쓰기는 ax-client MCP 로만 — 직접 API 호출·키 조회 금지",
    "github": "GitHub 는 Gitea 푸시 미러 — origin(Gitea)에만 push 한다",
}


def _rule_files(name: str, args: list, redirs: list, cwd: str, git) -> str:
    """쓰기 대상(리다이렉트·쓰기 명령·git 쓰기 하위 명령의 위치)이 보호 경로인가."""
    targets = [_abs(t, cwd) for t in redirs + _write_targets(name, args)]
    if git and git[1] in GIT_WRITE:
        targets.append(git[0])
    if any(t == AT_ROOT or t.startswith(AT_ROOT + "/") for t in targets) or (
            cwd.startswith(AT_ROOT) and targets and git):
        return REASON["agenttest"]
    if any(t == HOME + "/CLAUDE.md" for t in targets):
        return REASON["claude_md"]
    return ""


def _rule_command(seg: str, name: str, args: list, sudo_n: bool) -> str:
    """명령 하나에 붙은 규칙 — 백틱 python -c · sudo -n 없는 AX systemctl · Redmine 쓰기."""
    if PY_NAME.match(name) and "-c" in args and live_backtick(seg):
        return REASON["backtick"]
    if name == "systemctl" and not sudo_n:
        ops = _operands(args)
        if ops and ops[0] in SYSTEMCTL_VERBS and any(u.startswith("ax-") for u in ops[1:]):
            return REASON["systemctl"]
    if name in ("curl", "wget") and any(":8080" in a or "redmine" in a.lower() for a in args) and _curl_writes(args):
        return REASON["redmine"]
    return ""


def _is_github(where: str, gargs: list, remote_url) -> bool:
    ops = _push_operands(gargs)
    remote = ops[0] if ops else ""
    if not remote:
        return False
    return remote == "github" or "github.com" in remote or (
        bool(re.fullmatch(r"[\w.-]+", remote)) and "github.com" in remote_url(where, remote))


def _rule_git(git, issue, staged_key, approved, remote_url) -> str:
    """git 하위 명령 — GitHub push · 파괴적(종류별 승인) · commit/push(worktree 또는 승인) · 키."""
    where, verb, gargs = git
    if verb == "push" and _is_github(where, gargs, remote_url):
        return REASON["github"]
    kind, what = git_destructive(verb, gargs)
    if what:
        return "" if approved(kind) else (f"파괴적 git({what}) — 지울 목록을 보이고 채팅으로 승인을 받은 뒤 "
                                          "(질문 장부에 등록·답 기록) 다시 실행")
    if verb not in ("commit", "push"):
        return ""
    if not _in_issue_tree(where, issue) and not approved(verb):
        return (f"git {verb} — 활성 일감 worktree 밖이다. 채팅으로 승인을 받은 뒤"
                "(질문 장부에 등록·답 기록) 다시 실행")
    key = _key_verdict(staged_key(where, gargs)) if verb == "commit" else ""
    return KEY_REASON[key] if key else ""


def judge_bash(cmd: str, cwd: str, issue=None, staged_key=None, approved=lambda kind: False, remote_url=None):
    """(판정, 사유) — 판정은 "deny" · None(통과). approved(kind) 는 채팅 승인 여부."""
    staged_key = staged_key or _staged_has_key
    remote_url = remote_url or _remote_url
    if RM_KEY.search(cmd):
        return "deny", REASON["redmine"]
    try:
        parsed = [(seg, *_tokens(seg)) for seg in split_commands(cmd)]
    except ValueError:                                          # 해석 실패 → 옛 정규식 판정
        return _judge_regex(cmd, cwd, issue, staged_key, approved)
    for seg, words, redirs in parsed:
        words, sudo_n = _unwrap(words)
        name = os.path.basename(words[0]) if words else ""
        args = words[1:]
        if name in ("cd", "pushd"):
            ops = _operands(args)
            cwd = _abs(ops[0], cwd) if ops and ops[0] != "-" else (HOME if not ops else cwd)
            continue
        git = _git_parse(words, cwd) if name == "git" else None
        why = (_rule_files(name, args, redirs, cwd, git) or _rule_command(seg, name, args, sudo_n)
               or (_rule_git(git, issue, staged_key, approved, remote_url) if git else ""))
        if why:
            return "deny", why
    return None, ""


def judge(tool: str, inp: dict, cwd: str, issue=None, staged_key=None, approved=lambda kind: False):
    if tool == "Bash":
        return judge_bash(str(inp.get("command") or ""), cwd, issue, staged_key, approved)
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
    try:
        data = json.loads(sys.stdin.read() or "{}")
        session = str(data.get("session_id") or "")
        decision, reason = judge(str(data.get("tool_name") or ""), data.get("tool_input") or {},
                                 str(data.get("cwd") or ""), _active_issue(lock),
                                 approved=lambda kind: chat_approved(session, kind, ledger))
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
