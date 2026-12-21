"""pre_tool_guard 의 명령 해석 — 셸 명령을 조각·토큰·쓰기 대상으로 읽는다 (`#1341` 분할).

; && || | & 줄바꿈으로 조각을 나누고(따옴표·$( )·백틱·heredoc 본문은 나누지 않는다) shlex 토큰으로 읽는다.
판정은 하지 않는다 — 규칙은 `pre_tool_guard`, git·push·curl 해석은 `guard_git` 에 있다.
"""
import os
import re
import shlex

from guard_ledger import HOME


# ── 셸 명령 해석 (`#1336`) — 정규식 덧대기 대신 명령 단위·토큰 단위로 판정한다 ──────────────
# 명령을 ; && || | & 줄바꿈으로 나누고(따옴표·$( )·백틱·heredoc 본문은 나누지 않는다) 각 조각을
# shlex 토큰으로 읽는다. cd 연쇄는 조각을 따라 cwd 를 옮기고, 상대 경로는 그 cwd 로 푼다.
# 해석이 실패하면(짝 없는 따옴표 등) 옛 정규식 판정으로 물러난다 — 그것도 막지 못하면 통과(fail-open).
WRITERS = {"rm", "mv", "cp", "tee", "touch", "ln", "mkdir", "rmdir", "chmod", "chown", "chgrp", "truncate",
           "install", "rsync", "unlink", "shred"}
LAST_ONLY = {"cp", "install", "rsync", "ln"}           # 마지막 피연산자만 쓰는 대상이다
MODE_FIRST = {"chmod", "chown", "chgrp"}               # 첫 피연산자는 모드·소유자다
REDIRECTS = {">", ">>", ">|", "&>", "&>>", "<>"}
SKIP_NEXT = {"<", "<<", "<<<", "<<-", ">&", "<&"}
REDIR_TAIL = re.compile(r"(&>>|&>|>>|>\||<>|>&|<&|<<<|<<-|<<|>|<)$")


ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


class _Splitter:
    """`split_ops` 의 문자 단위 스캐너 — 상태(따옴표·$( ) 깊이·백틱·heredoc)를 들고 한 글자씩 읽는다(#1341 분할).

    각 `_on_*` 는 글자를 소비했으면 True(위치를 옮겼다), 아니면 False(그 글자를 조각에 그대로 붙인다)를 낸다.
    """

    def __init__(self, cmd: str):
        self.cmd, self.i, self.n = cmd, 0, len(cmd)
        self.segs, self.buf = [], []
        self.q, self.depth, self.tick, self.docs = None, 0, False, []
        self.meta = {"op": None, "open": 0, "close": 0}

    def run(self) -> list:
        while self.i < self.n:
            c = self.cmd[self.i]
            if self.q == "'":
                self._on_single(c)
            elif c == "\\" and self.i + 1 < self.n:
                self.buf.append(self.cmd[self.i:self.i + 2])
                self.i += 2
            elif self.q == '"':
                self._on_double(c)
            elif not self._on_bare(c):
                self.buf.append(c)
                self.i += 1
        self._cut(None)
        return self.segs

    def _cut(self, nxt) -> None:
        s = "".join(self.buf).strip()
        meta = self.meta
        if s:
            self.segs.append({"op": meta["op"], "text": s, "open": meta["open"], "close": meta["close"]})
            meta["op"] = nxt
        elif meta["op"] in (None, ";", "\n", "&"):
            meta["op"] = nxt
        meta["open"] = meta["close"] = 0
        self.buf.clear()

    def _on_single(self, c) -> None:
        self.buf.append(c)
        self.q = None if c == "'" else self.q
        self.i += 1

    def _on_double(self, c) -> None:
        if c == "$" and self.cmd[self.i + 1:self.i + 2] == "(":
            self.depth += 1
            self.buf.append("$(")
            self.i += 2
            return
        if c == ")" and self.depth:
            self.depth -= 1
        self.buf.append(c)
        self.q = None if c == '"' and not self.depth else self.q
        self.i += 1

    def _on_bare(self, c) -> bool:
        """따옴표 밖 글자."""
        if c in "'\"":
            self.q = c
        elif c == "`":
            self.tick = not self.tick
        elif c in "$<>" and self.cmd[self.i + 1:self.i + 2] == "(":
            self.depth += 1
            self.buf.append(c + "(")
            self.i += 2
            return True
        elif c == ")" and self.depth:
            self.depth -= 1
        elif not self.tick and not self.depth:
            return self._on_top(c)
        return False

    def _on_top(self, c) -> bool:
        """백틱·$( ) 밖 글자 — 서브셸 괄호 · heredoc 시작 · 연산자."""
        if c == "(" and not "".join(self.buf).strip():
            self.meta["open"] += 1                              # 서브셸 시작
            self.i += 1
            return True
        if c == ")":
            self.meta["close"] += 1                             # 서브셸 끝
            self.i += 1
            return True
        if self.cmd.startswith("<<", self.i) and not self.cmd.startswith("<<<", self.i) and self._on_heredoc():
            return True
        if c == "\n":
            self._on_newline()
            return True
        if c == ";":
            self._cut(";")
            self.i += 1
            return True
        if c in "&|":
            return self._on_amp_pipe(c)
        return False

    def _on_heredoc(self) -> bool:
        m = re.match(r"<<(-?)\s*(['\"]?)([^\s'\";&|<>()]+)\2", self.cmd[self.i:])
        if not m:
            return False
        self.docs.append((m.group(3), bool(m.group(1))))
        self.buf.append(m.group(0))
        self.i += m.end()
        return True

    def _on_newline(self) -> None:
        self._cut("\n")
        self.i += 1
        while self.docs:                                        # heredoc 본문은 명령이 아니다
            end = self.cmd.find("\n", self.i)
            line = self.cmd[self.i:] if end < 0 else self.cmd[self.i:end]
            self.i = self.n if end < 0 else end + 1
            word, dash = self.docs[0]
            if (line.lstrip("\t") if dash else line) == word:
                self.docs.pop(0)
            if self.i >= self.n:
                self.docs.clear()

    def _on_amp_pipe(self, c) -> bool:
        cmd, i = self.cmd, self.i
        prev = self.buf[-1][-1:] if self.buf else ""
        if c == "&" and (prev in (">", "<") or cmd[i + 1:i + 2] == ">"):
            self.buf.append(c)
            self.i += 1
            return True
        two = cmd[i:i + 2]
        op = two if two in ("&&", "||") else "|" if c == "|" else "&"
        self._cut(op)
        self.i += 2 if cmd[i + 1:i + 2] in (c, "&") else 1
        return True


def split_ops(cmd: str) -> list:
    """명령 조각 목록 — [{op, text, open, close}] (`#1339` T1).

    `op` 는 조각 **앞** 연산자(None · ; · 줄바꿈 · && · || · | · &)다. 따옴표·$( )·<( )·백틱 안과 heredoc
    본문에서는 나누지 않는다. `open`·`close` 는 조각 앞뒤의 서브셸 괄호 수다 — 그 안의 cd 는 괄호 밖에 남지 않는다.
    heredoc 끝 줄은 `<<` 이면 줄 전체가, `<<-` 이면 앞 탭을 뗀 줄이 종료 문자열과 같아야 한다(R1090-12).
    문자 단위 스캔은 `_Splitter` 가 한다(#1341 — 104줄 한 함수를 단계별 메서드로).
    """
    return _Splitter(cmd).run()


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
