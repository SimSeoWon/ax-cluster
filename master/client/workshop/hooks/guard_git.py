"""pre_tool_guard 의 git·push·curl 해석 — 커밋 범위·키 검사 · 파괴적 git · push 목적지 · curl 쓰기 (`#1341` 분할).

토큰으로 읽은 명령에서 판정 재료를 뽑는다. 허용·차단 결정과 사유 문구는 `pre_tool_guard` 규칙이 정한다.
"""
import os
import re
import subprocess
from pathlib import Path

from guard_ledger import _timeout
from guard_shell import _abs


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


ARGS_CHUNK = 64 * 1024     # 한 번에 명령줄로 넘길 경로 바이트 — ARG_MAX(리눅스 2MB)보다 훨씬 작게 (#1361)


def _chunks(paths: list, limit: int) -> list:
    """경로 목록을 명령줄 바이트 합(경로 + 구분 1)이 limit 이하인 묶음들로 나눈다 — 하나가 넘으면 그것만 한 묶음."""
    out, cur, size = [], [], 0
    for p in paths:
        n = len(os.fsencode(p)) + 1
        if cur and size + n > limit:
            out.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += n
    if cur:
        out.append(cur)
    return out


PLAIN_BAD = re.compile(r"[*?\[\\]")       # glob·이스케이프 — 하나라도 있으면 git 에 맡긴다


def _plain(p: str) -> bool:
    """git pathspec 으로 읽어도 「그 파일 또는 그 디렉터리 아래」 뜻뿐인 평범한 상대 경로인가."""
    return bool(p) and not p.startswith((":", "/")) and not PLAIN_BAD.search(p) and ".." not in p.split("/")


def _known(git, paths: list) -> list:
    """paths 에 걸리는, git 이 아는(지금 인덱스의) 파일 — R1121-36 · #1361.

    평범한 경로뿐이면 ls-files 한 번 + 접두 일치로 거른다(경로마다 인덱스 전체와 대조하는 git pathspec 은 제곱 비용 —
    22,000개에 7초 이상). glob·매직·.. 이 하나라도 있으면 git 에 맡기되 ARGS_CHUNK 바이트씩 나눠 부른다.
    """
    if all(_plain(p) for p in paths):
        want = {os.path.normpath(p) for p in paths}
        files = [f for f in git("ls-files", "-z", text=True).split("\0") if f]
        if "." in want:
            return files
        return [f for f in files
                if any("/".join(f.split("/")[:k]) in want for k in range(1, f.count("/") + 2))]
    return [p for chunk in _chunks(paths, ARGS_CHUNK)
            for p in git("ls-files", "-z", "--", *chunk, text=True).split("\0") if p]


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

    def git(*a, env=None, text=False, data=None):
        r = subprocess.run(["git", "-C", path] + list(a), capture_output=True, timeout=_timeout(),
                           env=env, text=text, input=data)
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
                # R1151-3·R1152-3 — 목록을 명령줄 인수로 통째 넘기지 않는다(ARG_MAX 를 넘으면 OSError → fail):
                # 경로는 _known 이 고르고, 임시 인덱스에는 update-index --stdin 으로 넣는다 — 경로 그대로(패턴 아님)라
                # 비용이 파일 수에 비례하고, --add --remove 가 add -A 처럼 바뀐 것은 갱신·지운 것은 뺀다 (#1361)
                known = _known(git, paths)
                if known:
                    git("update-index", "--add", "--remove", "-z", "--stdin", env=env,
                        data=b"".join(os.fsencode(p) + bytes(1) for p in known))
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


GIT_WRITE = {"commit", "push", "reset", "checkout", "add", "rm", "mv", "merge", "rebase", "restore", "clean",
             "stash", "tag", "branch", "am", "cherry-pick", "revert", "pull", "switch", "apply"}
GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix",
                  "--config-env"}
CURL_VALUE_SHORT = set("XdFTHuoeAbcEKrxYyzCDLmQtwP")   # curl 짧은 옵션 중 값을 받는 것
HTTP_WRITE = {"POST", "PUT", "PATCH", "DELETE"}
RM_HEADER = re.compile(r"X-Redmine-API-Key\s*[:;]", re.I)   # 키 헤더를 실은 요청 — 판정용 패턴(헤더를 보내지 않는다)
CURL_DATA = ("--data", "--json", "--form", "--upload-file")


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
