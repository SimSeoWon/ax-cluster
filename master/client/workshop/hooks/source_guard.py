"""PreToolUse 훅 — 일감을 시작하지 않고 소스를 고치는 것을 막는다 (`#1479`).

## 왜 훅인가

일감을 시작하는 순서는 서버가 강제하지만, 시작하지 않은 채 소스를 고치는 것은 안내문에만 적혀 있었다.

## 계약

- 요청자 기계의 Claude 에만 걸린다. 사람이 편집기에서 고치는 것과 워커에는 걸리지 않는다.
- 보는 자리는 체크아웃의 `Source` 와 `Config` 다. 문서와 `Content` 는 보지 않는다.
- 시작한 일감이 있고 지금 브랜치가 `issue/<그 번호>` 일 때만 통과한다. 시작한 일감은 8101 이 답한다.
- 서버에 닿지 못하면 막지 않고, 확인하지 못했다고 알린다.
- 셸 명령은 리다이렉트와 흔한 쓰기 명령까지 본다. 스크립트 안에서 고치는 것처럼 명령 글로 알 수 없는 것은 보지
  못한다. 실수를 막는 장치이지 우회를 막는 장치가 아니다.
- 출력은 ASCII 로 낸다(윈도우 콘솔은 CP949 다). 까닭은 사실만 적는다.
"""
import json
import ntpath
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parent
if str(HOOKS) not in sys.path:
    sys.path.insert(0, str(HOOKS))

GUARDED = ("Source", "Config")
HTTP_TIMEOUT_SEC = 5
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
PS_WRITERS = {"set-content", "add-content", "clear-content", "out-file", "remove-item", "move-item", "copy-item",
              "new-item", "rename-item", "sc", "ac", "ri", "mi", "ni", "rm", "del", "erase", "move", "mv", "copy", "cp"}
PS_LAST = {"copy-item", "copy", "cp"}                   # 마지막 경로만 쓴다
PS_TOKEN = re.compile(r"\"[^\"]*\"|'[^']*'|>>?|[|;\n]|&&|[^\s|;>&\"']+")


class Place:
    """체크아웃 하나 — 경로가 지키는 자리 안인지 답한다."""

    def __init__(self, root, windows=None):
        self.windows = os.name == "nt" if windows is None else windows
        self.path = ntpath if self.windows else posixpath
        self.root = self.plain(str(root))

    def norm(self, text: str) -> str:
        return self.path.normcase(self.plain(text))

    def plain(self, text: str) -> str:
        if self.windows:
            text = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", text)          # Git Bash 의 /c/Users
            text = text + "/" if re.fullmatch(r"[A-Za-z]:", text) else text
        return self.path.normpath(text)

    def full(self, raw: str, cwd: str) -> str:
        """셸이 푸는 대로의 절대 경로. 와일드카드부터는 자르고, 값을 모르는 변수가 앞에 있으면 빈 글이다."""
        raw = re.sub(r"^\$(\{PWD\}|PWD\b)", lambda _m: cwd, raw)
        raw = re.sub(r"^\$(\{CLAUDE_PROJECT_DIR\}|CLAUDE_PROJECT_DIR\b)", lambda _m: self.root, raw)
        raw = re.split(r"[*?\[{$`]", raw, maxsplit=1)[0] if re.search(r"[*?\[{$`]", raw) else raw
        if not raw or raw.startswith("~"):
            return ""
        if self.windows:
            raw = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", raw)
        return self.plain(self.path.join(cwd, raw))

    def guarded(self, raw: str, cwd: str, *, whole: bool = False) -> str:
        """지키는 자리면 체크아웃 기준 경로. `whole` 이면 지키는 자리를 통째로 담은 위쪽 폴더도 친다."""
        at = self.full(raw, cwd)
        if not at:
            return ""
        real = self.plain(os.path.realpath(at)) if self.windows == (os.name == "nt") else at
        for shown in dict.fromkeys((at, real)):
            one = self.path.normcase(shown)
            for name in GUARDED:
                top = self.norm(self.path.join(self.root, name))
                if one == top or one.startswith(top + self.path.sep):
                    return self.path.relpath(shown, self.root).replace("\\", "/")
                if whole and (top.startswith(one.rstrip(self.path.sep) + self.path.sep)):
                    return name
        return ""


def _inplace(args: list) -> bool:
    return any(re.fullmatch(r"-[a-zA-Z0-9]*i.*", a) for a in args if not a.startswith("--"))


def bash_target(cmd: str, cwd: str, place: Place) -> str:
    """셸 명령이 고치는 지키는 자리 — 없으면 빈 글."""
    import guard_shell as S                             # noqa: PLC0415 — 못 읽으면 main 이 알리고 통과시킨다
    try:
        parts = [(p["op"], p["text"], *S._tokens(p["text"])) for p in S.split_ops(cmd)]
    except ValueError:
        return ""                                       # 셸도 해석하지 못하는 글이다
    piped = []                                          # 한 파이프에 나온 경로 — xargs 가 받을 수 있다
    for op, text, words, targets in parts:
        words, _sudo = S._unwrap(words)
        name = re.sub(r"\.exe$", "", re.split(r"[\\/]", words[0])[-1]) if words else ""
        args = words[1:]
        piped = piped + args if op == "|" else list(args)
        if name == "cd" and args:
            cwd = place.full(args[-1], cwd) or cwd
            continue
        whole = name in ("rm", "mv")
        hits = [(t, False) for t in targets] + [(t, whole) for t in S._write_targets(name, args)]
        if name == "perl" and _inplace(args):
            hits += [(a, False) for a in args]
        if name == "git" and args[:1] and args[0] in ("rm", "mv") and "--cached" not in args:
            hits += [(a, args[0] == "rm") for a in args[1:] if not a.startswith("-")]
        inner = []
        if name == "xargs":
            inner = next((args[i:] for i, a in enumerate(args) if a in S.WRITERS or a in ("sed", "perl")), [])
        elif name == "find":
            at = next((i for i, a in enumerate(args) if a in ("-exec", "-execdir")), None)
            inner = ["rm"] if "-delete" in args else args[at + 1:] if at is not None else []
        if inner and (inner[0] in S.WRITERS or inner[0] in ("sed", "perl") and _inplace(inner[1:])):
            hits += [(a, False) for a in piped if not a.startswith("-")]
            if name == "find" and (not args or args[0].startswith("-")):
                hits.append((".", False))
        for raw, wide in hits:
            got = place.guarded(raw, cwd, whole=wide)
            if got:
                return got
        for body in S.substitutions(text):
            got = bash_target(body, cwd, place)
            if got:
                return got
    return ""


def powershell_target(cmd: str, cwd: str, place: Place) -> str:
    """PowerShell 명령이 고치는 지키는 자리 — 흔한 쓰기 명령과 리다이렉트만 본다."""
    segs = [[]]
    for tok in PS_TOKEN.findall(cmd):
        if tok in ("|", ";", "\n", "&&"):
            segs.append([])
        else:
            segs[-1].append(tok.strip("\"'"))
    for words in segs:
        if not words:
            continue
        name = words[0].lower()
        if name in ("cd", "set-location", "sl", "push-location") and len(words) > 1:
            cwd = place.full(words[-1], cwd) or cwd
            continue
        paths = [w for w in words[1:] if not w.startswith("-") and w not in (">", ">>")]
        hits = [words[i + 1] for i, w in enumerate(words[:-1]) if w in (">", ">>")]
        if name in PS_WRITERS:
            hits += paths[-1:] if name in PS_LAST else paths
        for raw in hits:
            got = place.guarded(raw, cwd)
            if got:
                return got
    return ""


def target(tool: str, given: dict, cwd: str, place: Place) -> str:
    """이 도구 호출이 고치는 지키는 자리 — 없으면 빈 글."""
    if tool in EDIT_TOOLS:
        return place.guarded(str(given.get("file_path") or given.get("notebook_path") or ""), cwd)
    cmd = str(given.get("command") or "")
    if tool == "Bash":
        return bash_target(cmd, cwd, place)
    return powershell_target(cmd, cwd, place) if tool == "PowerShell" else ""


def branch_of(root) -> str:
    got = subprocess.run(["git", "-C", str(root), "branch", "--show-current"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=5)
    if got.returncode:
        raise RuntimeError(f"git 이 브랜치를 답하지 못했다: {got.stderr.strip()[:120]}")
    return got.stdout.strip()


def active_issue(root: Path) -> dict:
    """마스터가 답한 시작한 일감."""
    from prompt_ledger import _load_client              # noqa: PLC0415 — 배달된 클라를 찾는 배선은 하나다
    client = _load_client(root)
    client.HTTP_TIMEOUT = HTTP_TIMEOUT_SEC
    return client.queue_api(root)("POST", "/api/v1/issue/active", {})


def judge(where: str, branch: str, got) -> tuple[str, str]:
    """(`deny` · `note` · 빈 글, 까닭)."""
    now = branch or "브랜치 없음"
    got = got if isinstance(got, dict) else {}
    if not got.get("ok"):
        why = str(got.get("reason") or got.get("why") or got.get("error") or got.get("status") or "응답이 없다")[:160]
        if got.get("status") == "not_mounted" and not re.fullmatch(r"issue/\d+", branch):
            return "deny", (f"{where} 수정이 막혔다. 이 프로젝트는 지금 마스터에 연결돼 있지 않아 시작한 일감이 없고, "
                            f"지금 브랜치는 {now} 이다. {why}")
        return "note", f"{where} — 시작한 일감이 있는지 확인하지 못했다: {why}. 막지 않고 통과시켰다"
    issue = got.get("issue_id")
    if not issue:
        return "deny", (f"{where} 수정이 막혔다. 시작한 일감이 없다. 소스는 일감을 시작한 뒤 로컬 브랜치 issue/<번호> 에서 "
                        f"고친다(ax-issue 스킬의 issue_start). 지금 브랜치는 {now} 이다")
    if branch != f"issue/{issue}":
        return "deny", (f"{where} 수정이 막혔다. 시작한 일감은 #{issue} 인데 지금 브랜치는 {now} 이다. 이 일감의 소스는 "
                        f"issue/{issue} 에서 고친다")
    return "", ""


def _emit(kind: str, why: str) -> None:
    text = f"[ax-source] {why}"
    out = {"hookEventName": "PreToolUse"}
    if kind == "deny":
        out.update(permissionDecision="deny", permissionDecisionReason=text)
        print(json.dumps({"hookSpecificOutput": out}))
        return
    out["additionalContext"] = text
    print(json.dumps({"systemMessage": text, "hookSpecificOutput": out}))


def main(stdin=None) -> int:
    try:
        data = json.load(stdin or sys.stdin)
    except ValueError:
        return 0
    if not isinstance(data, dict) or not isinstance(data.get("tool_input"), dict):
        return 0
    where = ""
    try:
        from hook_paths import checkout_root            # noqa: PLC0415
        cwd = str(data.get("cwd") or os.getcwd())
        root = checkout_root(cwd)
        where = target(str(data.get("tool_name") or ""), data["tool_input"], cwd, Place(root))
        if not where:
            return 0
        try:
            got = active_issue(root)
        except Exception as e:                          # noqa: BLE001 — 닿지 못한 것은 막을 까닭이 아니다
            got = {"ok": False, "why": f"마스터에 닿지 못했다 — {type(e).__name__}: {(str(e).splitlines() or [''])[0][:120]}"}
        kind, why = judge(where, branch_of(root), got)
    except Exception as e:                              # noqa: BLE001 — 훅의 고장이 사람의 일을 막지 않는다
        kind, why = "note", f"{where or '이 수정'} — 훅이 판정하지 못했다: {type(e).__name__}: {str(e)[:120]}. 통과시켰다"
    if kind:
        _emit(kind, why)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
