"""PreToolUse 훅 — 일감을 시작하지 않고 소스를 고치는 것을 막는다 (`#1479`).

## 왜 훅인가

일감을 시작하는 순서는 서버가 강제하지만, 시작하지 않은 채 소스를 고치는 것은 안내문에만 적혀 있었다.

## 계약

- 요청자 기계의 Claude 에만 걸린다. 사람이 편집기에서 고치는 것과 워커에는 걸리지 않는다.
- 보는 자리는 체크아웃의 `Source` 와 `Config` 다. 문서와 `Content` 는 보지 않는다.
- 시작한 일감이 있고 지금 브랜치가 `issue/<그 번호>` 일 때만 통과한다. 시작한 일감은 8101 이 답한다.
- 분산작업 브랜치에서는 사이클 사이일 때 `Config` 만 통과한다(`#1498`). `Source` 는 다음 사이클의 티켓으로 고친다.
- 서버에 닿지 못하면 막지 않고, 확인하지 못했다고 알린다. 분산작업 브랜치의 `Source` 는 답과 상관없이 막는다(`#1510`).
- 한 명령에서 브랜치를 바꾼 뒤 고치면 막는다(`#1484`). 훅은 명령이 돌기 전의 브랜치만 안다. 그 앞에 허용될 수정이 있어도
  끝까지 본다(`#1497`).
- 셸 명령은 리다이렉트와 흔한 쓰기 명령까지 본다. 스크립트 안에서 고치는 것처럼 명령 글로 알 수 없는 것은 보지
  못한다. 실수를 막는 장치이지 우회를 막는 장치가 아니다.
- 출력은 ASCII 로 낸다(윈도우 콘솔은 CP949 다). 까닭은 사실만 적는다.
"""
import itertools
import json
import ntpath
import os
import posixpath
import re
import shlex
import subprocess
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parent
if str(HOOKS) not in sys.path:
    sys.path.insert(0, str(HOOKS))

GUARDED = ("Source", "Config")
BASE = re.compile(r"task/([^/]+)/base")                 # 분산작업 브랜치
HTTP_TIMEOUT_SEC = 5
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
PS_WRITERS = {"set-content", "add-content", "clear-content", "out-file", "remove-item", "move-item", "copy-item",
              "new-item", "rename-item", "sc", "ac", "ri", "mi", "ni", "rm", "del", "erase", "move", "mv", "copy", "cp"}
PS_COPY = {"copy-item", "copy", "cp"}                   # 받는 자리만 쓴다
PS_FIRST = {"set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni", "rename-item"}   # 둘째부터는 값이다
PS_PATHS = ("path", "literalpath", "filepath", "pspath", "destination", "name")
PS_VALUES = ("value", "newname", "encoding", "filter", "include", "exclude", "itemtype", "type", "inputobject", "credential",
             "stream", "delimiter", "width", "erroraction", "warningaction", "informationaction", "progressaction",
             "errorvariable", "warningvariable", "informationvariable", "outvariable", "outbuffer", "pipelinevariable")
PS_SHORT = {"ea", "wa", "infa", "proga", "ev", "wv", "iv", "ov", "ob", "pv"}   # 값을 받는 공통 매개변수의 별칭
PS_TOKEN = re.compile(r"\"[^\"]*\"|'[^']*'|>>?|[|;\n,]|&&|[^\s|;>&\"',]+")
FIND_RUNS = ("-exec", "-execdir", "-ok", "-okdir")


class Place:
    """체크아웃 하나 — 경로가 지키는 자리 안인지 답한다."""

    def __init__(self, root, windows=None, names=GUARDED):
        self.names = names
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
            for name in self.names:
                top = self.norm(self.path.join(self.root, name))
                if one == top or one.startswith(top + self.path.sep):
                    return self.path.relpath(shown, self.root).replace("\\", "/")
                if whole and (top.startswith(one.rstrip(self.path.sep) + self.path.sep)):
                    return name
        return ""


def _inplace(args: list) -> bool:
    return any(re.fullmatch(r"-[a-zA-Z0-9]*i.*", a) for a in args if not a.startswith("--"))


def switches(args: list, cwd: str, place: Place) -> bool:
    """`git` 뒤의 인자가 이 체크아웃의 브랜치를 바꾸는가. 파일을 되돌리는 `checkout` 은 아니다."""
    at = 0
    while at < len(args) and args[at].startswith("-"):
        if args[at] == "-C" and at + 1 < len(args):
            cwd = place.full(args[at + 1], cwd) or cwd
        at += 2 if args[at] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    verb, rest = args[at:at + 1], args[at + 1:]
    here = place.norm(cwd)
    if verb not in (["switch"], ["checkout"]) or not (here + place.path.sep).startswith(place.norm(place.root) + place.path.sep):
        return False
    if verb == ["switch"]:
        return bool(rest)
    if "--" in rest:
        return False
    if any(a in ("-b", "-B", "--orphan", "--detach") for a in rest):
        return True
    names = [a for a in rest if a == "-" or not a.startswith("-")]
    if len(names) != 1:
        return False
    path = place.full(names[0], cwd)
    return not (place.guarded(names[0], cwd, whole=True) or path and os.path.exists(path))


def _pick(found: list) -> tuple[str, bool]:
    """고치는 자리들 가운데 판정할 하나 — 브랜치를 바꾼 뒤에 고치는 것이 먼저다."""
    return next((f for f in found if f[1]), found[0] if found else ("", False))


def _writes(name: str, args: list) -> list:
    """명령 하나가 고치는 (경로, 위쪽 폴더도 치는가)."""
    import guard_shell as S                             # noqa: PLC0415
    hits = [(t, name in ("rm", "mv")) for t in S._write_targets(name, args)]
    if name == "perl" and _inplace(args):
        hits += [(a, False) for a in args]
    if name == "git" and args[:1] and args[0] in ("rm", "mv") and "--cached" not in args:
        hits += [(a, args[0] == "rm") for a in args[1:] if not a.startswith("-")]
    return hits


def _find_writes(text: str, starts: list) -> list:
    """`find` 가 부르는 명령이 고치는 것. `{}` 자리는 찾기 시작한 폴더로 본다."""
    import guard_shell as S                             # noqa: PLC0415
    hits, words = [], shlex.split(text)                 # 끝을 알리는 ; 까지 필요해 따로 읽는다
    for at, flag in enumerate(words):
        if flag not in FIND_RUNS:
            continue
        run = []
        for word in words[at + 1:]:
            if word == ";" or word == "+" and run[-1:] == ["{}"]:
                break
            run.append(word)
        run, _sudo = S._unwrap(run)
        for raw, wide in _writes(re.split(r"[\\/]", run[0])[-1], run[1:]) if run else ():
            if raw.startswith("{}"):
                hits += [(s, True) for s in starts]
            elif flag.endswith("dir") and not re.match(r"/|[A-Za-z]:", raw):
                hits += [(f"{s}/{raw}", wide) for s in starts]          # 찾은 파일의 폴더에서 돈다
            else:
                hits.append((raw, wide))
    return hits


def _bash_found(cmd: str, cwd: str, place: Place, moved: bool = False) -> tuple[list, bool]:
    """셸 명령이 고치는 지키는 자리마다 (경로, 그 전에 브랜치를 바꿨는지)와, 끝난 뒤 브랜치를 바꿨는지."""
    import guard_shell as S                             # noqa: PLC0415 — 못 읽으면 main 이 알리고 통과시킨다
    found = []
    try:
        parts = [(p["op"], p["text"], *S._tokens(p["text"])) for p in S.split_ops(cmd)]
    except ValueError:
        return found, moved                             # 셸도 해석하지 못하는 글이다
    piped = []                                          # 한 파이프에 나온 경로 — xargs 가 받을 수 있다
    for op, text, words, targets in parts:
        words, _sudo = S._unwrap(words)
        name = re.sub(r"\.exe$", "", re.split(r"[\\/]", words[0])[-1]) if words else ""
        args = words[1:]
        starts = list(itertools.takewhile(lambda a: not a.startswith("-"), args)) or ["."] if name == "find" else []
        paths = [(a, True) for a in starts] or [(a, False) for a in args if not a.startswith("-")]
        piped = piped + paths if op == "|" else paths
        if name == "cd" and args:
            cwd = place.full(args[-1], cwd) or cwd
            continue
        hits = [(t, False) for t in targets] + _writes(name, args)
        if name == "xargs":
            inner = next((args[i:] for i, a in enumerate(args) if a in S.WRITERS or a in ("sed", "perl")), [])
            if inner and (inner[0] in S.WRITERS or _inplace(inner[1:])):
                hits += piped
        elif name == "find":
            hits += (paths if "-delete" in args else []) + _find_writes(text, starts)
        found += [(got, moved) for raw, wide in hits if (got := place.guarded(raw, cwd, whole=wide))]
        for body in S.substitutions(text):
            more, moved = _bash_found(body, cwd, place, moved)
            found += more
        moved = moved or name == "git" and switches(args, cwd, place)
    return found, moved


def bash_target(cmd: str, cwd: str, place: Place) -> tuple[str, bool]:
    """셸 명령이 고치는 지키는 자리(없으면 빈 글)와, 그 전에 브랜치를 바꿨는지."""
    return _pick(_bash_found(cmd, cwd, place)[0])


def _ps_segments(cmd: str) -> list:
    """PowerShell 명령을 조각마다 인자 목록으로 — 인자 하나는 쉼표로 이은 값들의 목록이다."""
    segs, joined, array = [[]], False, False
    for tok in PS_TOKEN.findall(cmd):
        if tok == ",":
            joined = bool(segs[-1])
            continue
        if tok in ("|", ";", "\n", "&&"):
            if not (joined and tok == "\n"):            # 쉼표로 끝난 줄은 다음 줄로 이어진다
                segs.append([])
                joined = False
            continue
        if tok.startswith("@("):
            tok, array = tok[2:], True
        if array and tok.endswith(")"):
            tok, array = tok[:-1], False
        if not tok:
            continue
        value = tok.strip("\"'")
        if joined:
            segs[-1][-1].append(value)
        else:
            segs[-1].append([value])
        joined = False
    return segs


def _ps_args(words: list) -> tuple[dict, list]:
    """PowerShell 인자를 (이름 붙은 경로들, 순서로 준 것)으로 나눈다. 값 인자는 버린다. 이름은 줄여 써도 된다."""
    named, rest, at = {}, [], 0
    while at < len(words):
        word = words[at]
        at += 1
        param = re.fullmatch(r"-([A-Za-z]+)(?::(.*))?", word[0])
        if not param:
            rest.append(word)
            continue
        short = param[1].lower()
        kind = next((n for n in (*PS_PATHS, *PS_VALUES) if n.startswith(short)), "") if len(short) > 1 else ""
        kind = "value" if short in PS_SHORT else kind
        value = [v for v in (param[2], *word[1:]) if v]
        if kind and param[2] is None and at < len(words):
            value = words[at]
            at += 1
        if kind in PS_PATHS and value:
            named[kind] = value
    return named, rest


def _ps_writes(name: str, words: list) -> list:
    """PowerShell 쓰기 명령이 고치는 경로들."""
    named, rest = _ps_args(words)
    source = [p for n in PS_PATHS[:4] for p in named.get(n, [])]
    if name in PS_COPY:
        rest = rest if source else rest[1:]
        return named.get("destination") or (rest[0] if rest else ["."])
    if name in PS_FIRST:
        source = source or (rest[0] if rest else [])
        if "name" in named:
            return [f"{at}/{one}" for at in source or ["."] for one in named["name"]]
        return source
    return source + [p for one in rest for p in one] + named.get("destination", [])


def powershell_target(cmd: str, cwd: str, place: Place) -> tuple[str, bool]:
    """PowerShell 명령이 고치는 지키는 자리와, 그 전에 브랜치를 바꿨는지 — 흔한 쓰기 명령과 리다이렉트만 본다."""
    found, moved = [], False
    for given in _ps_segments(cmd):
        if not given:
            continue
        words = [",".join(one) for one in given]
        name = words[0].lower()
        if name in ("cd", "set-location", "sl", "push-location") and len(words) > 1:
            cwd = place.full(words[-1], cwd) or cwd
            continue
        outs = [i for i, w in enumerate(words) if w in (">", ">>")]
        hits = [words[i + 1] for i in outs if i + 1 < len(words)]
        if name in PS_WRITERS:
            hits += _ps_writes(name, [w for i, w in enumerate(given) if i and i not in outs and i - 1 not in outs])
        found += [(got, moved) for raw in hits if (got := place.guarded(raw, cwd))]
        moved = moved or name in ("git", "git.exe") and switches(words[1:], cwd, place)
    return _pick(found)


def target(tool: str, given: dict, cwd: str, place: Place) -> tuple[str, bool]:
    """이 도구 호출이 고치는 지키는 자리(없으면 빈 글)와, 같은 명령에서 그 전에 브랜치를 바꿨는지."""
    if tool in EDIT_TOOLS:
        return place.guarded(str(given.get("file_path") or given.get("notebook_path") or ""), cwd), False
    cmd = str(given.get("command") or "")
    if tool == "Bash":
        return bash_target(cmd, cwd, place)
    return powershell_target(cmd, cwd, place) if tool == "PowerShell" else ("", False)


def branch_of(root) -> str:
    got = subprocess.run(["git", "-C", str(root), "branch", "--show-current"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=5)
    if got.returncode:
        raise RuntimeError(f"git 이 브랜치를 답하지 못했다: {got.stderr.strip()[:120]}")
    return got.stdout.strip()


def active_issue(root: Path, work_id: str = "") -> dict:
    """마스터가 답한 시작한 일감. `work_id` 를 주면 그 작업이 사이클 사이인지도 답한다."""
    from prompt_ledger import _load_client              # noqa: PLC0415 — 배달된 클라를 찾는 배선은 하나다
    client = _load_client(root)
    client.HTTP_TIMEOUT = HTTP_TIMEOUT_SEC
    return client.queue_api(root)("POST", "/api/v1/issue/active", {"work_id": work_id} if work_id else {})


def judge(where: str, branch: str, got) -> tuple[str, str]:
    """(`deny` · `note` · 빈 글, 까닭)."""
    now = branch or "브랜치 없음"
    got = got if isinstance(got, dict) else {}
    base = BASE.fullmatch(branch)
    if base and where.split("/")[0].lower() != "config":     # 답과 상관없이 막는 자리라 끊겨도 막는다 (`#1510`)
        return "deny", (f"{where} 수정이 막혔다. 지금 브랜치 {now} 은 분산작업 브랜치이고, 여기서 고칠 수 있는 것은 Config 뿐이다. "
                        "소스는 다음 사이클의 티켓으로 고친다")
    if not got.get("ok"):
        why = str(got.get("reason") or got.get("why") or got.get("error") or got.get("status") or "응답이 없다")[:160]
        if got.get("status") == "not_mounted" and not re.fullmatch(r"issue/\d+", branch):
            return "deny", (f"{where} 수정이 막혔다. 이 프로젝트는 지금 마스터에 연결돼 있지 않아 시작한 일감이 없고, "
                            f"지금 브랜치는 {now} 이다. {why}")
        return "note", f"{where} — 시작한 일감이 있는지 확인하지 못했다: {why}. 막지 않고 통과시켰다"
    issue = got.get("issue_id")
    if base:
        if not got.get("config"):
            return "deny", f"{where} 수정이 막혔다. 분산작업 브랜치의 Config 는 사이클 사이에만 고친다. {got.get('config_why') or ''}".strip()
        return "", ""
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
        ask = (str(data.get("tool_name") or ""), data["tool_input"], cwd)
        where, moved = target(*ask, Place(root))
        if not where:
            return 0
        if moved:
            _emit("deny", f"{where} 수정이 막혔다. 한 명령에서 브랜치를 바꾼 뒤 고치고 있어 어느 브랜치에서 고치는지 미리 "
                          "확인하지 못한다. 브랜치를 바꾸는 명령과 고치는 명령을 나눠 실행하면 확인할 수 있다")
            return 0
        where = target(*ask, Place(root, names=("Source",)))[0] or where    # 둘 다 고치면 더 엄한 쪽으로 판정한다
        branch = branch_of(root)
        base = BASE.fullmatch(branch)
        try:
            got = active_issue(root, base[1] if base else "")
        except Exception as e:                          # noqa: BLE001 — 닿지 못한 것은 막을 까닭이 아니다
            got = {"ok": False, "why": f"마스터에 닿지 못했다 — {type(e).__name__}: {(str(e).splitlines() or [''])[0][:120]}"}
        kind, why = judge(where, branch, got)
    except Exception as e:                              # noqa: BLE001 — 훅의 고장이 사람의 일을 막지 않는다
        kind, why = "note", f"{where or '이 수정'} — 훅이 판정하지 못했다: {type(e).__name__}: {str(e)[:120]}. 통과시켰다"
    if kind:
        _emit(kind, why)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
