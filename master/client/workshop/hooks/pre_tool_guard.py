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

모듈 (`#1341` 분할 — 이 파일만 훅으로 등록되고 형제 모듈을 import 한다):
    guard_ledger  승인 장부·잠금·시간 예산 (맨 아래 층 — 다른 가드 모듈을 import 하지 않는다)
    guard_shell   명령 해석 — 조각·토큰·쓰기 대상
    guard_git     git·push·curl 해석
    이 파일       규칙·판정·훅 입출력
"""
import json
import os
import re
import subprocess  # noqa: F401 — 검사가 G.subprocess.run 을 바꿔 끼운다(조회는 guard_ledger·guard_git 이 한다)
import sys

from guard_ledger import (  # noqa: F401 — 판정 코드와 검사(G.<이름>)가 이 이름으로 읽는다(#1341)
    APPROVAL_SEC, AT_ROOT, BUDGET_SEC, BudgetSpent, GIT_TIMEOUT, HOME, ISSUES, LEDGER, LEDGER_LOCK, LOCK,
    REF_KINDS, REPO, _active_issue, _approval, _consumed_ids, _in_issue_tree, _load, _timeout,
    chat_approved, consume, git_scope, record_failure, start_budget, take_unresolved, with_refs)
from guard_shell import (  # noqa: F401 — 판정 코드와 검사(G.<이름>)가 이 이름으로 읽는다(#1341)
    _abs, _operands, _tokens, _unwrap, _write_targets, split_ops, substitutions)
from guard_git import (  # noqa: F401 — 판정 코드와 검사(G.<이름>)가 이 이름으로 읽는다(#1341)
    GITEA_HOST, GIT_WRITE, KEY_REASON, _curl_writes, _destructive, _git_dir, _git_parse, _key_verdict, _push_split,
    _redact, _staged_has_key, commit_key_check, git_destructive, push_dests, target_refs, url_host)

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


SYSTEMCTL_VERBS = {"restart", "stop", "start", "reload", "try-restart", "reload-or-restart",
                   "try-reload-or-restart", "kill"}
SYSTEMCTL_VALUE_OPTS = {"-H", "--host", "-M", "--machine", "-p", "--property", "-t", "--type", "-s", "--signal",
                        "--state", "-n", "--lines", "-o", "--output", "--root", "--kill-whom", "--kill-value",
                        "--job-mode", "--what", "--timestamp", "--boot-loader-entry", "--reboot-argument",
                        "--message", "--image", "--drop-in", "--when", "-P"}
PY_NAME = re.compile(r"python[0-9.]*$")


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
