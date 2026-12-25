"""언리얼 C++ 파일을 읽어 티켓과 대조한다 (#1453) — 함수 · 클래스 · 멤버를 이름으로 찾고, 고치기 전과 뒤를 비교한다.

    read      본문 → 이름이 붙은 토막들과 못 읽은 줄
    diff      고치기 전과 뒤 → 더한 것 · 고친 것 · 지운 것
    stub      0단계가 남긴 임시 안쪽인가
    zero      0단계 규칙을 어긴 것
    judge     티켓 항목 하나가 됐나
    untold    티켓에 없는데 바뀐 줄 (git diff 모양)
    show      Git 에서 본문을 읽는다 — CP949 로 저장한 파일의 한글도 깨지지 않는다

헤더의 선언과 .cpp 의 정의는 같은 이름(AShop::Buy)으로 나온다. 읽기는 graph/parse.py 의 tree-sitter 를 쓴다.
"""
from __future__ import annotations

import difflib
import re
import subprocess
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from pathlib import PurePosixPath

from .. import source_text
from .. import ticket_block as TB
from ..graph import parse
from . import coordinator

EXTS = (".h", ".hpp", ".inl", ".cpp", ".cc", ".cxx")
HEADERS = (".h", ".hpp", ".inl")
FUNC, CLASS, OTHER, LOOSE = "함수", "클래스", "그 밖", "가벼운 줄"
TEMP = "Temp"               # 참조를 돌려주는 함수의 임시 return 이 쓰는 이름
DIFF_LINES = 40             # 한 자리에서 보일 줄 수

_MACRO = re.compile(r"^[ \t]*(U(?:CLASS|STRUCT|ENUM|INTERFACE|PROPERTY|FUNCTION|DELEGATE)|GENERATED_\w*BODY"
                    r"|(?:UE_)?(?:DECLARE|DEFINE|IMPLEMENT)_\w+)[ \t]*\(", re.M)
_INLINE = re.compile(r"\b(?:UMETA|UPARAM)[ \t]*\(")
_ROW = re.compile(r"^[ \t]*([A-Z][A-Z0-9_]{3,})[ \t]*\(", re.M)                     # 줄 처음에 오는 매크로
_CALL = re.compile(r"[A-Z][A-Z0-9_]{3,}")
_QUIET = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/|^[ \t]*#(?:\\\n|[^\n])*', re.S | re.M)
_API = re.compile(r"\b[A-Z][A-Z0-9_]*_API\b")
_SCOPES = ("class_specifier", "struct_specifier", "union_specifier", "enum_specifier", "namespace_definition")
_INSIDE = ("function_definition", "declaration", "class_specifier", "struct_specifier", "field_declaration")
_THROUGH = ("preproc_else", "preproc_elif", "linkage_specification", "declaration_list", "ERROR")
_NAMES = ("identifier", "field_identifier", "type_identifier")
_NOT_TYPE = {"virtual", "static", "inline", "FORCEINLINE", "FORCENOINLINE", "explicit", "constexpr", "friend", "extern"}
_REMOTE = re.compile(r"\b(?:Server|Client|NetMulticast|BlueprintNativeEvent)\b")
_MADE = ("_Implementation", "_Validate")    # 언리얼이 이름을 바꿔 부르는 본문


@dataclass(frozen=True)
class Unit:
    """선언이나 정의 하나. body 는 함수 안쪽의 토큰이고, 선언뿐이면 None 이다."""

    kind: str
    name: str
    key: str
    tokens: tuple[str, ...]
    head: str
    about: str
    line: int
    end: int
    marks: tuple[str, ...] = ()
    body: tuple[str, ...] | None = None
    sign: tuple = ()
    free: bool = False          # 본문이 없어도 되는 선언
    logic: bool = False         # 값 안에 계산(lambda)을 숨겼다
    owner: str = ""             # 이름 없는 줄을 품은 클래스나 네임스페이스


@dataclass(frozen=True)
class Source:
    units: tuple[Unit, ...]
    bad: tuple[int, ...]        # 못 읽은 줄
    whole: tuple[str, ...]      # 주석과 띄어쓰기를 뺀 파일 전체


def is_cpp(path: str) -> bool:
    """C++ 파일인가."""
    return PurePosixPath(path).suffix.lower() in EXTS


def show(repo, rev: str, path: str) -> str | None:
    """그 리비전의 본문. 없는 파일이면 None 이다."""
    r = subprocess.run(coordinator._git_cmd(repo, "cat-file", "-e", f"{rev}:{path}"), capture_output=True,
                       timeout=coordinator.GIT_TIMEOUT)
    if r.returncode:
        return None
    r = subprocess.run(coordinator._git_cmd(repo, "show", f"{rev}:{path}"), capture_output=True,
                       timeout=coordinator.GIT_TIMEOUT)
    if r.returncode:
        raise coordinator.GitError(f"{path} 를 읽지 못했다 — {source_text.decode(r.stderr).text.strip()[:200]}")
    return source_text.decode(r.stdout).text.replace("\r\n", "\n")


# ── 읽기 ────────────────────────────────────────────────────────────────

def _close(s: str, i: int) -> int:
    """여는 괄호 바로 뒤에서 짝 닫는 자리. 문자열 안의 괄호는 세지 않는다."""
    depth, quoted = 1, False
    while i < len(s) and depth:
        c = s[i]
        if quoted:
            i += c == "\\"
            quoted = c != '"'
        elif c == '"':
            quoted = True
        elif c in "()":
            depth += 1 if c == "(" else -1
        i += 1
    return i


def _blank(text: str) -> tuple[str, list[tuple[int, int, str, bool]]]:
    """언리얼 표시를 같은 길이의 빈칸으로 바꾼다 → (글, [(첫 자리, 끝 자리, 표시, 뒤 선언의 것인가)])."""
    out, marks = list(text), []
    for rx in (_MACRO, _INLINE):
        for m in rx.finditer(text):
            end = _close(text, m.end())
            if rx is _MACRO:
                own = m[1].startswith("U") and not m[1].startswith("UE_")
                marks.append((m.start(1), end, " ".join(text[m.start(1):end].split()), own))
            while end < len(text) and text[end] in " \t":
                end += 1
            if rx is _MACRO and text[end:end + 1] == ";":
                end += 1
            out[m.start():end] = [c if c in "\r\n" else " " for c in out[m.start():end]]
    return _API.sub(lambda m: " " * len(m[0]), "".join(out)), sorted(marks)


def _rows(text: str, bodies) -> list[tuple[int, int, str, bool]]:
    """세미콜론 없이 한 줄을 차지한 매크로 → [(첫 자리, 끝 자리, 글, False)]. bodies 는 함수 안쪽의 자리들이고 거기는 보지 않는다."""
    bare = _QUIET.sub(lambda m: m[0] if m[0][0] == '"' else re.sub(r"[^\n]", " ", m[0]), text)
    out, last = [], 0
    for m in _ROW.finditer(bare):
        end = _close(bare, m.end())
        rest = bare[end:].partition("\n")
        before, after = bare[last:m.start()].strip()[-1:], rest[2].lstrip()[:1]
        if rest[0].strip() or (before and before not in ";{}:") or (after and after in ";{,)+-*/.?|&<>=:"):
            continue
        if any(a < m.start(1) < b for a, b in bodies):
            continue
        out.append((m.start(1), end, " ".join(text[m.start(1):end].split()), False))
        last = end
    return out


def _has(node, kind: str) -> bool:
    return node.type == kind or any(_has(c, kind) for c in node.children)


def _comment(text: str) -> str:
    """주석의 첫 문단을 한 줄로."""
    text = re.sub(r"^\s*(?:/\*+|\*+/|\*|//+)[ \t]?|\*+/\s*$", "", text, flags=re.M).strip()
    return " ".join(re.split(r"\n\s*\n", text)[0].split())


class _Reader:
    """파일 하나를 읽는다."""

    def __init__(self, text: str):
        clean, marks = _blank(text)
        at = [0]
        for ch in clean:
            at.append(at[-1] + len(ch.encode("utf-8", "replace")))
        root = self._parse(clean)
        rows = _rows(clean, _bodies(root, at)) if _ROW.search(clean) else []
        if rows:                                            # 매크로 줄을 빼서 더 못 읽게 되면 빼지 않는다
            had, out = self.bad, list(clean)
            for s, e, *_ in rows:
                out[s:e] = [c if c == "\n" else " " for c in out[s:e]]
            less = self._parse("".join(out))
            if len(self.bad) <= len(had):
                root, marks = less, sorted([*marks, *rows])
            else:
                root = self._parse(clean)
        self.marks = [(at[s], at[e], t) for s, e, t, own in marks if own]
        self.units: list[Unit] = []
        self.used: set[int] = set()
        self.scopes: list[tuple[int, int, str]] = []        # 클래스와 네임스페이스의 안쪽 자리와 이름
        self._walk(root, "")
        loose = [(at[s], at[e], t) for s, e, t, own in marks if not own]
        loose += [m for i, m in enumerate(self.marks) if i not in self.used]        # 어느 선언에도 붙지 않은 표시
        for s, e, t in loose:
            owner = max((x for x in self.scopes if x[0] <= s < x[1]), default=(0, 0, ""))[2]
            self.units.append(Unit(OTHER, "", f"· {t}", (t,), t, "", self.src.count(b"\n", 0, s) + 1,
                                   self.src.count(b"\n", 0, e) + 1, owner=owner))
        self.whole = (*self._tokens(root), *(t for _, _, t, _ in marks))

    def _parse(self, clean: str):
        """글을 읽는다. src 와 못 읽은 줄 bad 도 이 글의 것으로 바꾼다."""
        self.src, self.bad = clean.encode("utf-8", "replace"), set()
        root = parse.Parser(parse._CPP_LANG).parse(self.src).root_node
        self._errors(root)
        return root

    def _text(self, a: int, b: int) -> str:
        return self.src[a:b].decode("utf-8", "replace")

    def _tokens(self, node) -> list[str]:
        if node.type == "comment":
            return []
        if not node.children or node.type in ("string_literal", "raw_string_literal", "char_literal"):
            text = self._text(node.start_byte, node.end_byte)
            return [text] if text.strip() else []
        return [t for c in node.children for t in self._tokens(c)]

    def _errors(self, node) -> None:
        if node.type == "ERROR" or node.is_missing:
            self.bad.add(node.start_point[0] + 1)
        if node.has_error:
            for c in node.children:
                self._errors(c)

    def _put(self, kind: str, name: str, key: str, node, tokens, *, head: str = "", end: int = 0, **more) -> None:
        """토막 하나를 적는다. 바로 앞에 붙은 표시는 그 선언의 일부다."""
        mine, first = [], node.start_byte
        for i, (s, e, text) in enumerate(self.marks):
            if i not in self.used and e <= node.start_byte and not self.src[e:node.start_byte].replace(b";", b"").strip():
                mine.append(text)
                self.used.add(i)
                first = min(first, s)
        said, prev = [], node.prev_sibling
        stop = first
        while prev is not None and prev.type == "comment" and self.src.count(b"\n", prev.end_byte, stop) < 2:
            if not self.src[self.src.rfind(b"\n", 0, prev.start_byte) + 1:prev.start_byte].strip():
                said.insert(0, self._text(prev.start_byte, prev.end_byte))
            stop, prev = prev.start_byte, prev.prev_sibling
        self.units.append(Unit(
            kind, name, key, (*mine, *tokens), " ".join([*mine, " ".join((head or self._text(node.start_byte, node.end_byte)).split())]),
            _comment("\n".join(said)), self.src.count(b"\n", 0, first) + 1,
            end or node.end_point[0] + (node.end_point[1] > 0), tuple(mine), **more))

    def _params(self, decl) -> list[str]:
        """인자의 형. 이름과 기본값은 뺀다."""
        out = []
        for c in getattr(decl.child_by_field_name("parameters"), "children", []):
            if "parameter_declaration" not in c.type:
                continue
            n = c.child_by_field_name("declarator")
            while n is not None and n.type != "identifier":
                n = next((x for x in n.children if x.type in ("identifier", "pointer_declarator", "reference_declarator")), None)
            value = c.child_by_field_name("default_value")
            end = value.start_byte if value else c.end_byte
            text = self._text(c.start_byte, n.start_byte) + self._text(n.end_byte, end) if n is not None else self._text(c.start_byte, end)
            out.append(re.sub(r"\s+|=\s*$", "", text))
        return out

    def _func(self, node, real, decl, scope: str) -> bool:
        """함수 선언이나 정의를 적는다. 이름이 함수답지 않으면(함수 포인터 등) False."""
        named = decl.child_by_field_name("declarator")
        said = re.sub(r"\s+", "", self._text(named.start_byte, named.end_byte)) if named is not None else ""
        bare = _bare(said)
        if not re.fullmatch(r"(?:\w+::)*(?:~?\w+|operator\W.*|operator\w+)", bare) or self._macro(real, decl, scope):
            return False
        params, body = self._params(decl), real.child_by_field_name("body")
        const = any(c.type == "type_qualifier" and self._text(c.start_byte, c.end_byte) == "const" for c in decl.children)
        before = [t for t in re.findall(r"\w+|\S", self._text(real.start_byte, decl.start_byte)) if t not in _NOT_TYPE]
        after = self._text(decl.end_byte, body.start_byte if body else real.end_byte)
        front = self._text(real.start_byte, decl.start_byte)
        free = body is None and bool("=" in after or "PURE_VIRTUAL" in after or re.search(r"\b(?:friend|extern)\b", front))
        self._put(FUNC, scope + bare, f"{scope}{said}({','.join(params)})" + (" const" if const else ""), node, self._tokens(node),
                  head=self._text(node.start_byte, body.start_byte if body else node.end_byte).rstrip().rstrip(";"),
                  body=tuple(self._tokens(body)[1:-1]) if body is not None else None,
                  sign=("".join(before), tuple(params), const), free=free)
        return True

    def _macro(self, real, decl, scope: str) -> bool:
        """매크로를 부른 줄인가 — 돌려주는 형과 안쪽이 없고, 대문자 이름이 클래스 이름과 다르다."""
        name = self._text(real.start_byte, decl.end_byte).partition("(")[0].strip()
        return bool(_CALL.fullmatch(name)) and real.child_by_field_name("body") is None and name != scope[:-2].split("::")[-1]

    def _member(self, node) -> str:
        """변수나 멤버의 이름. 없으면 빈 값."""
        n = node.child_by_field_name("declarator")
        while n is not None and n.type not in _NAMES:
            n = n.child_by_field_name("declarator") or next((c for c in n.children if c.type in _NAMES), None)
        return self._text(n.start_byte, n.end_byte) if n is not None else ""

    def _walk(self, node, scope: str) -> None:
        for n in node.children:
            if n.type == "comment":
                continue
            real = next((c for c in n.children if c.type in _INSIDE), n) if n.type == "template_declaration" else n
            spec = real if real.type in _SCOPES else None
            if spec is None and not real.type.startswith("preproc"):
                spec = next((c for c in real.children if c.type in _SCOPES), None)
            body = spec.child_by_field_name("body") if spec is not None else None
            if body is not None and real.type != "function_definition":
                named = spec.child_by_field_name("name")
                name = scope + (self._text(named.start_byte, named.end_byte) if named is not None else "(이름 없음)")
                inner = spec.type != "enum_specifier"
                shell = [t for c in spec.children if not inner or c != body for t in self._tokens(c)]
                self.scopes.append((body.start_byte, body.end_byte, name))
                self._put(CLASS, name, name, n, shell, head=self._text(n.start_byte, body.start_byte),
                          end=body.start_point[0] + 1 if inner else 0)
                if inner:
                    self._walk(body, name + "::")
                continue
            if real.type.startswith("preproc_if") or real.type in _THROUGH:
                self._walk(real, scope)
                continue
            tokens = self._tokens(n)
            if not set(tokens) - set("{}:;"):
                continue
            decl = parse._find_function_declarator(real) if real.type in parse._METHOD_CONTAINER_TYPES else None
            if decl is not None and self._func(n, real, decl, scope):
                continue
            light = n.type in ("preproc_include", "access_specifier") or (spec is not None and len(tokens) <= 4)
            named = real.type in ("field_declaration", "declaration") and not light
            name = self._member(real) if named and not (decl is not None and self._macro(real, decl, scope)) else ""
            self._put(LOOSE if light else OTHER, scope + name if name else "", f"{scope}· {' '.join(tokens)}", n, tokens,
                      logic=_has(n, "lambda_expression"), owner="" if name or light else scope[:-2])


def _bodies(node, at) -> list[tuple[int, int]]:
    """함수 안쪽의 자리들(글자 수). at 은 글자 자리 → 바이트 자리다."""
    if node.type == "compound_statement":
        return [(bisect_left(at, node.start_byte), bisect_left(at, node.end_byte))]
    return [x for c in node.children for x in _bodies(c, at)]


def _bare(name: str) -> str:
    """템플릿 인자를 뺀 이름."""
    if "operator" in name:
        return name
    was = None
    while name != was:
        name, was = re.sub(r"<[^<>]*>", "", name), name
    return name


@lru_cache(maxsize=512)
def read(text: str) -> Source:
    """본문을 읽는다. 못 읽은 줄이 있어도 나머지는 읽는다."""
    parse.require()
    r = _Reader((text or "").lstrip("\ufeff").replace("\r\n", "\n"))
    return Source(tuple(sorted(r.units, key=lambda u: (u.line, u.end))), tuple(sorted(r.bad)), r.whole)


def _by(units, field: str) -> dict[str, list[Unit]]:
    out: dict[str, list[Unit]] = {}
    for u in units:
        if getattr(u, field):
            out.setdefault(getattr(u, field), []).append(u)
    return out


def diff(old: str, new: str) -> tuple[list[str], list[str], list[str]]:
    """→ (더한 것, 고친 것, 지운 것). 파일은 바뀌었는데 어디인지 모르면 고친 것에 「(파일 전체)」가 남는다."""
    a, b = read(old), read(new)
    had, have = ({k: [u.tokens for u in v] for k, v in _by(s.units, "key").items()} for s in (a, b))
    if had == have:
        return [], ["(파일 전체)"] if a.whole != b.whole else [], []
    return (sorted(set(have) - set(had)), sorted(k for k in set(had) & set(have) if had[k] != have[k]),
            sorted(set(had) - set(have)))


# ── 임시 안쪽 ───────────────────────────────────────────────────────────

def _without_super(body: tuple[str, ...]) -> list[str]:
    """맨 바깥의 Super:: 호출 문장을 뺀 안쪽."""
    out, line, depth = [], [], 0
    for t in body:
        line.append(t)
        depth += (t in "([{") - (t in ")]}")
        if t == ";" and not depth:
            out += [] if line[:2] == ["Super", "::"] else line
            line = []
    return out + line


def stub(u: Unit) -> str:
    """임시 안쪽의 종류 — 값(return {};) · 빈(돌려주는 값이 없는 함수) · 아니면 빈 값."""
    if u.kind != FUNC or u.body is None:
        return ""
    left = _without_super(u.body)
    if not left:
        return "빈"
    text = " ".join(left)
    return "값" if text == "return { } ;" or re.fullmatch(rf"static const [^;={{}}()]+ {TEMP} ; return {TEMP} ;", text) else ""


def _maker(u: Unit) -> bool:
    """생성자나 소멸자인가 — 비어 있어도 이상하지 않다."""
    parts = u.name.split("::")
    return len(parts) > 1 and parts[-1].lstrip("~") == parts[-2]


def empty(text: str) -> list[Unit]:
    """임시 안쪽이 남은 함수. 비어 있는 생성자와 소멸자는 뺀다."""
    return [u for u in read(text).units if (s := stub(u)) and not (s == "빈" and _maker(u))]


# ── 항목 ────────────────────────────────────────────────────────────────

def targets(text: str) -> set[str]:
    """항목의 대상이 가리키는 이름들. AShop::Buy · bool AShop::Buy(UItem* Item) const · class NS_API AShop : public AActor."""
    text, was = _API.sub("", str(text or "").replace("`", "")), None
    while text != was:
        text, was = re.sub(r"\([^()]*\)|<[^<>]*>", " ", text), text
    out = set()
    for part in re.split(r"[,·;\n]", text):
        part = part.strip()
        m = re.match(r"(?:enum\s+)?(?:class|struct|enum|namespace)\s+(\w+(?:::\w+)*)", part)
        if m is None:
            part = re.sub(r"(?:\s+(?:const|override|final|noexcept))+$", "", re.split(r"\s*=\s*", part)[0])
            m = re.search(r"((?:\w+(?:::|\.))*~?\w+)$", part)
        if m and not m[1][0].isdigit():
            out.add(m[1].replace(".", "::"))
    return out


def _plain(name: str) -> str:
    """언리얼이 이름을 바꿔 부르는 본문은 원래 이름으로."""
    return next((name[:-len(m)] for m in _MADE if name.endswith(m)), name)


def covers(want, name: str) -> bool:
    """want 의 어느 이름이 이것이거나 이것을 품나."""
    parts = name.split("::")
    ups = {"::".join(parts[:i]) for i in range(1, len(parts) + 1)}
    return bool((ups | {_plain(name)}) & set(want))


def _all(files: dict) -> list[Unit]:
    return [u for t in files.values() for u in read(t).units]


def _about(units, name: str) -> list[Unit]:
    return [u for u in units if covers({name}, u.name or u.owner)]


def promised(code: str) -> list[Unit] | None:
    """항목에 적힌 선언들. 없으면 빈 목록, 못 읽으면 None."""
    code = (code or "").strip()
    if not code:
        return []
    code += "" if code.endswith((";", "}")) or _CALL.match(code.rpartition("\n")[2].strip()) else ";"
    for text, cut in ((code, 0), (f"class AxWrap\n{{\n{code}\n}};", 1)):
        got = read(text)
        units = [u for u in got.units[cut:] if u.kind != LOOSE]
        if units and not got.bad:
            return units
    return None


def _full(name: str, want, units) -> str:
    """항목의 선언에 적힌 이름을 전체 이름으로. 클래스 이름 없이 적은 것은 대상이나 대상을 품은 클래스에서 찾는다."""
    name = name.removeprefix("AxWrap::")
    top, _, rest = name.partition("::")
    full = next((t for t in sorted(want) if t.split("::")[-1] == top), None)
    if full is not None:
        return f"{full}::{rest}" if rest else full
    have = {u.name for u in units}
    ups = [t.rsplit("::", i)[0] for t in sorted(want) for i in range(t.count("::") + 1)]
    return next((f"{up}::{name}" for up in ups if f"{up}::{name}" in have), name)


def _split(mark: str) -> tuple[str, list[str]]:
    """표시 → (이름, 지정자들). meta=(A, B) 는 meta=A 와 meta=B 로 나눈다."""
    name, _, inner = mark.partition("(")
    inner, out, last, i = inner.rstrip()[:-1], [], 0, 0
    while i <= len(inner):
        c = inner[i:i + 1]
        if c == '"':
            i = next((k for k in range(i + 1, len(inner)) if inner[k] == '"' and inner[k - 1] != "\\"), len(inner))
        elif c == "(":
            i = _close(inner, i + 1) - 1
        elif c in (",", ""):
            one = re.sub(r"\s*([=(,)])\s*", r"\1", inner[last:i].strip())
            key, _, value = one.partition("=")
            if key.lower() == "meta" and value.startswith("("):
                out += [f"meta={x}" for x in _split(f"meta{value}")[1]]
            elif one:
                out.append(one)
            last = i + 1
        i += 1
    return name.strip(), out


def _added(said, marks) -> list[str] | None:
    """적힌 표시보다 더 적은 지정자. 적힌 표시나 지정자가 빠졌으면 None 이다. 표시를 적지 않았으면 견주지 않는다."""
    have, more = dict(map(_split, marks)), []
    for name, want in map(_split, said):
        if name not in have or not set(want) <= set(have[name]):
            return None
        more += [x for x in have[name] if x not in want]
    return more


def _same(p: Unit, u: Unit) -> bool:
    """표시를 뺀 선언이 같은가."""
    return p.sign == u.sign if p.kind == FUNC else p.tokens[len(p.marks):] == u.tokens[len(u.marks):]


def _broken(said, units, want) -> tuple[list[str], list[str]]:
    """→ (적힌 선언과 다른 것, 티켓에 없는 지정자를 더한 것)."""
    out, more = [], {}
    rows = {re.sub(r"\s+", "", u.head).rstrip(";") for u in units if not u.name}
    for p in said:
        if not p.name:
            row = re.sub(r"\s+", "", p.head).rstrip(";")
            if _CALL.match(row) and not row.startswith("GENERATED_") and row not in rows:
                out.append(f"적힌 줄이 코드에 없다 — `{p.head}`")
            continue
        name = _full(p.name, want, units)
        here = [u for u in units if u.name == name]
        fits = [x for u in here if _same(p, u) and (x := _added(p.marks, u.marks)) is not None]
        if not fits:
            now = here[0].head if here else "없음"
            out.append(f"적힌 선언과 다르다 — 티켓 `{p.head}` · 코드 `{now}`")
        elif added := min(fits, key=len):
            more.setdefault(", ".join(added), []).append(name.split("::")[-1])
    return out, [f"티켓에 없는 지정자를 더했다 — `{k}` ({', '.join(v)})" for k, v in more.items()]


def unusable(item: dict, texts: dict) -> list[str]:
    """이름을 가리키는 항목이 시작 지점과 맞지 않는 이유들. texts 는 그 항목의 파일 → 시작 지점의 본문이다."""
    want, kind, out = targets(item.get("target")), item.get("type"), []
    if not want:
        out.append("대상에서 이름을 읽지 못한다 — 함수나 클래스 이름을 적는다")
    units = _all(texts)
    unsure = "\n".join(t for t in texts.values() if read(t).bad)
    for name in sorted(want):
        have = _about(units, name)
        if kind == TB.NEW and have:
            out.append(f"새로 만들 {name} 이 시작 지점에 이미 있다")
        elif kind != TB.NEW and not have and not re.search(rf"\b{name.split('::')[-1].lstrip('~')}\b", unsure):
            like = sorted({u.name for u in units if u.name.endswith(f"::{name}")})
            out.append(f"{kind}할 {name} 이 시작 지점의 {', '.join(texts)} 에 없다"
                       + (f" — {' · '.join(like)} 처럼 클래스 이름까지 적는다" if like else ""))
    if promised(item.get("code") or "") is None:
        out.append("적힌 선언을 C++ 로 읽지 못한다")
    return out


def bodiless(old: dict, new: dict) -> list[str]:
    """새로 선언했는데 본문을 만들지 않은 함수. 파일 → 본문을 받는다."""
    had = {u.key for u in _all(old)}
    units, out = _all(new), []
    made: dict[str, int] = {}
    for u in units:
        if u.kind == FUNC and u.body is not None:
            made[u.name] = made.get(u.name, 0) + 1
    for path, text in new.items():
        for u in read(text).units if path.endswith(HEADERS) else ():
            if u.kind != FUNC or u.body is not None or u.free or u.key in had:
                continue
            said, name = " ".join(u.marks), u.name
            if "BlueprintImplementableEvent" in said:
                continue
            if _REMOTE.search(said):
                if "BlueprintNativeEvent" in said and re.match(r"I[A-Z]", name.split("::")[0]):
                    continue                                # 인터페이스의 기본 본문은 언리얼이 만든다
                name += _MADE[0]
            if made.get(name, 0) < 1:
                out.append(name)
            else:
                made[name] -= 1
    return list(dict.fromkeys(out))


def judge(item: dict, old: dict, new: dict, lacking=()) -> tuple[bool | None, str]:
    """이름을 가리키는 항목 하나가 됐나. old 와 new 는 파일 → 본문이고 lacking 은 bodiless 의 결과다.

    됐는데 글이 있으면 워커가 티켓보다 더 적은 지정자다.
    """
    want, kind = targets(item.get("target")), item.get("type")
    if not want:
        return None, "대상에서 이름을 읽지 못했다"
    said = promised(item.get("code") or "")
    before, after, bad, more = _all(old), _all(new), [], []
    unsure = any(read(t).bad for t in (*old.values(), *new.values()))
    for name in sorted(want):
        had, have = _about(before, name), _about(after, name)
        if kind == TB.NEW:
            if not have:
                bad.append(f"{name} 이 없다")
            elif had:
                bad.append(f"{name} 은 고치기 전에도 있었다")
        elif not had:
            bad.append(f"{name} 이 고치기 전에 없었다")
        elif kind == TB.REMOVE:
            if have:
                bad.append(f"{name} 이 남아 있다")
        elif not have:
            if not any(_about(after, _full(p.name, want, after)) for p in said or [] if p.name):
                bad.append(f"{name} 이 없어졌다")
        elif sorted((u.key, u.tokens) for u in had) == sorted((u.key, u.tokens) for u in have):
            bad.append(f"{name} 이 그대로다")
    if kind != TB.REMOVE:
        if not bad:
            bad, more = _broken(said or [], after, want)
        bad += [f"{n} 은 선언만 있고 .cpp 에 없다" for n in lacking if covers(want, n)]
    if bad and unsure:
        return None, " · ".join(bad) + " · 읽지 못한 줄이 있는 파일이라 직접 확인한다"
    return not bad, " · ".join(bad or more)


# ── 0단계와 채우기 ──────────────────────────────────────────────────────

def zero(old: str, new: str) -> list[str]:
    """0단계 규칙을 어긴 것."""
    a, b = read(old), read(new)
    out, had, have = [], _by(a.units, "name"), _by(b.units, "name")
    left = [u.tokens for u in b.units if u.kind == OTHER]
    for u in a.units:
        if u.kind == CLASS and u.name not in have:
            out.append(f"{u.name}: 원래 있던 클래스를 지웠다")
        elif u.kind == FUNC:
            now = [n for n in have.get(u.name, []) if n.kind == FUNC]
            if not now:
                out.append(f"{u.name}: 원래 있던 함수를 지웠다")
            elif u.body is not None and u.body not in [n.body for n in now]:
                out.append(f"{u.name}: 원래 있던 함수의 안쪽을 바꿨다")
        elif u.kind == OTHER:
            if u.tokens in left:
                left.remove(u.tokens)
            else:
                out.append(f"원래 있던 줄을 바꾸거나 지웠다 — {u.head[:80]}")
    for name, units in have.items():
        old_bodies = [u.body for u in had.get(name, []) if u.body is not None]
        for u in (u for u in units if u.kind == FUNC and u.body is not None):
            if u.body in old_bodies:
                old_bodies.remove(u.body)
            elif not stub(u):
                out.append(f"{name}: 안쪽을 비우지 않았다 ({u.line}행) — 0단계에서는 설명과 return {{}}; 만 둔다")
    seen = [u.tokens for u in a.units if u.kind == OTHER]
    out += [f"선언이 아닌 줄을 더했다 ({u.line}행) — {u.head[:80]}" for u in b.units if u.logic and u.tokens not in seen]
    return out


def unfilled(old: str, new: str, want) -> list[str]:
    """채우지 않은 함수 — 맡은 것과, 새로 만들고 임시 return 을 남긴 것."""
    had = {u.key: stub(u) for u in read(old).units if u.kind == FUNC and u.body is not None}
    out = []
    for u in empty(new):
        kind, fresh = stub(u), u.key not in had
        direct = bool({u.name, _plain(u.name)} & set(want))
        if (kind == "값" and (fresh or covers(want, u.name))) or (kind == "빈" and direct and (fresh or had[u.key])):
            out.append(f"{u.name}: 안쪽이 비어 있다 — 이 티켓에서 채운다")
    return out


def hollow(old: str, new: str, want) -> list[str]:
    """맡은 클래스에 빈 채로 있는 함수. 일부러 비웠을 수 있어 막지 않고 사람이 본다."""
    had = {u.key: stub(u) for u in read(old).units if u.kind == FUNC and u.body is not None}
    return [f"{u.name}: 안쪽이 비어 있다 — 일부러 비운 것인지 본다" for u in empty(new)
            if stub(u) == "빈" and had.get(u.key, "빈") and covers(want, u.name) and not {u.name, _plain(u.name)} & set(want)]


# ── 사람이 볼 것 ────────────────────────────────────────────────────────

def _lines(units) -> set[int]:
    return {n for u in units for n in range(u.line, u.end + 1)}


def _hunks(old: str, new: str):
    """바뀐 자리들 → (고치기 전 첫 줄, 끝 줄, 고친 뒤 첫 줄, 끝 줄). 끝 줄은 들지 않는다."""
    a, b = old.splitlines(), new.splitlines()
    for tag, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            yield i + 1, j + 1, k + 1, m + 1


def _piece(old: str, new: str, hunk) -> str:
    """바뀐 자리 하나를 git diff 모양으로."""
    i, j, k, m = hunk
    rows = [f"-{x}" for x in old.splitlines()[i - 1:j - 1]] + [f"+{x}" for x in new.splitlines()[k - 1:m - 1]]
    more = [f"… {len(rows) - DIFF_LINES}줄 더 있다"] if len(rows) > DIFF_LINES else []
    return "\n".join([f"@@ -{i},{j - i} +{k},{m - k} @@", *rows[:DIFF_LINES], *more])


def untold(old: str, new: str, want, spots=()) -> tuple[list[str], list[str]]:
    """→ (티켓이 가리키지 않는데 바뀐 원래 코드, 도구가 읽지 못해 직접 볼 줄). git diff 의 줄을 그대로 싣는다.

    want 는 이 파일을 맡은 항목들의 대상이고, spots 는 「구간」 항목이 가리키는 고치기 전의 (첫 줄, 끝 줄)이다.
    """
    old, new = ((t or "").lstrip("\ufeff").replace("\r\n", "\n") for t in (old, new))
    a, b = read(old), read(new)
    if a.whole == b.whole:
        return [], []
    had, have = _by(a.units, "key"), _by(b.units, "key")
    told = {n for x, y in spots for n in range(x, y + 1)}
    was, now, names = [], [], []
    for key, units in had.items():
        left = have.get(key, [])
        if [u.tokens for u in units] == [u.tokens for u in left] or (units[0].kind == LOOSE and len(left) >= len(units)):
            continue
        if (units[0].name and covers(want, units[0].name)) or _lines(units) & told:
            continue
        was += units
        now += have.get(key, [])
        names.append(units[0].name or units[0].head[:60])
    first, second = _lines(was), _lines(now)
    bad = [{n + d for n in s.bad for d in (-1, 0, 1)} for s in (a, b)]
    lost = not was and {k: [u.tokens for u in v] for k, v in had.items()} == {k: [u.tokens for u in v] for k, v in have.items()}
    out, look = [], []
    for h in _hunks(old, new):
        mine, other = set(range(h[0], h[1])), set(range(h[2], h[3]))
        if mine & first or other & second:
            at = [u.name or u.head[:60] for u in was if mine & _lines([u])] + [u.name or u.head[:60] for u in now if other & _lines([u])]
            out.append(f"{' · '.join(dict.fromkeys(at))}\n{_piece(old, new, h)}")
        elif mine & bad[0] or other & bad[1] or lost:
            look.append(_piece(old, new, h))
    if names and not out:                                   # 순서만 바뀐 것처럼 줄로 짚지 못했다
        out.append(" · ".join(names))
    return out, look


def owner_changed(old: str, new: str, first: int, last: int) -> bool:
    """그 줄들을 품은 선언이 바뀌었나."""
    held = [u for u in read(old).units if u.line <= first and last <= u.end and u.kind != LOOSE]
    if not held:
        return False
    u = min(held, key=lambda x: x.end - x.line)
    return u.tokens not in [n.tokens for n in read(new).units]


def declared(old: str, new: str) -> list[Unit]:
    """새로 만들거나 선언 · 설명이 바뀐 것. 헤더와 따로 쓰는 .cpp 의 정의도 나온다."""
    was = {(u.key, u.head, u.about) for u in read(old).units}
    return [u for u in read(new).units if u.name and u.kind != LOOSE and (u.key, u.head, u.about) not in was]
