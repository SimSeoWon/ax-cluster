"""티켓 항목과 커밋된 코드를 대조한다 (`#1412`) — 머지하기 전에 사람이 볼 것과 등록할 때 막을 것.

    compare   고치기 전과 뒤의 본문 → 항목마다 됨 · 안 됨 · 사람이 볼 것, 막는 문제, 티켓에 없는데 바뀐 기존 코드
    callers   지운 이름을 아직 부르는 자리
    unusable  등록하는 항목의 대상이 시작 지점과 맞지 않는 이유

「구간」의 대상은 파일에 있는 글 한 토막이고, 함수와 클래스의 대상은 이름이다. 새로 더한 것은 티켓에 없어도 적지 않는다.
파이썬 파일은 여기서 보고, C++ 파일은 `cpp_ticket` 이 읽는다 (`#1453`).
"""
from __future__ import annotations

import ast
import textwrap
from dataclasses import dataclass

from master import ticket_block as TB

from . import cpp_ticket, prefill, pyskel

NODES = (*prefill.DEFS, ast.ClassDef)
SPAN = "구간"


@dataclass(frozen=True)
class Line:
    """항목 하나의 판정. `ok` 가 None 이면 사람이 본다."""

    id: str
    type: str
    target: str
    ok: bool | None
    why: str = ""


@dataclass(frozen=True)
class Found:
    """티켓 하나를 대조한 결과. `problems` 가 있으면 그 태스크 브랜치는 머지하지 않는다."""

    lines: tuple[Line, ...]
    problems: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    gone: tuple[tuple[str, str], ...] = ()      # (파일, 지운 이름)
    unread: tuple[str, ...] = ()                # 파이썬이 아니라 대조하지 않은 파일
    look: tuple[str, ...] = ()                  # 도구가 읽지 못해 사람이 볼 C++ 의 줄


# ── 읽기 ────────────────────────────────────────────────────────────────

def _tree(text: str):
    return pyskel.parse(text or "")[0]


def _names(text: str) -> dict[str, list]:
    """이름 → 함수와 클래스 정의들. 못 읽는 글이면 빈 것."""
    tree = _tree(text)
    return prefill._named(prefill._scopes(tree), NODES) if tree is not None else {}


def _dumps(nodes) -> list[str]:
    return [ast.dump(n) for n in nodes]


def _first_line(node) -> int:
    return min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])


def _where(text: str, piece: str) -> list[tuple[int, int]]:
    """글 토막이 있는 자리들의 첫 줄과 끝 줄. 띄어쓰기와 줄바꿈의 차이는 무시한다."""
    piece = " ".join(piece.replace("`", "").split())
    whole, at = "", []
    for no, line in enumerate(text.replace("`", "").splitlines(), 1):
        line = " ".join(line.split())
        if line:
            whole += line + " "
            at += [no] * (len(line) + 1)
    out, i = [], whole.find(piece) if piece else -1
    while i >= 0:
        out.append((at[i], at[i + len(piece) - 1]))
        i = whole.find(piece, i + len(piece))
    return out


def _python(item: dict) -> list[str]:
    return [f for f in item.get("files") or [] if f.endswith(".py")]


def _cpp(item: dict) -> list[str]:
    return [f for f in item.get("files") or [] if cpp_ticket.is_cpp(f)]


def _wanted(item: dict) -> set[str]:
    return set() if item.get("kind") == SPAN else prefill._targets(item.get("target"))


# ── 항목 ────────────────────────────────────────────────────────────────

def _code(item: dict):
    """항목에 적힌 선언의 구문 트리. 머리 줄만 적은 것도 읽는다. 없거나 못 읽으면 None."""
    code = textwrap.dedent(str(item.get("code") or "")).strip()
    if not code:
        return None
    return _tree(code) or _tree(code.rstrip(":") + ":\n    ...")


def _promised(item: dict) -> dict[str, str]:
    """항목에 적힌 선언 — 전체 이름 → 머리 줄."""
    tree, want = _code(item), _wanted(item)
    if tree is None:
        return {}
    out = {}
    for name, nodes in prefill._named(prefill._scopes(tree), NODES).items():
        top, _, rest = name.partition(".")
        full = next((t for t in sorted(want) if t.split(".")[-1] == top), top)
        out[f"{full}.{rest}" if rest else full] = prefill._head(nodes[-1])
    return out


def _by_name(item: dict, old: dict, new: dict) -> tuple[bool | None, str]:
    """함수나 클래스를 가리키는 항목. `old` 와 `new` 는 파일 → (이름 → 정의들)."""
    want, kind, said = _wanted(item), item.get("type"), _promised(item)
    if not want:
        return None, "대상에서 이름을 읽지 못했다"
    bad = []
    for name in sorted(want):
        had = [f for f in old if name in old[f]]
        have = [f for f in new if name in new[f]]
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
            fresh = [n for n in said if any(n in new[f] and n not in old[f] for f in new)]
            if not fresh:
                bad.append(f"{name} 이 없어졌다")
        elif all(_dumps(old[f][name]) == _dumps(new[f].get(name, [])) for f in had):
            bad.append(f"{name} 이 그대로다")
    if kind != TB.REMOVE and not bad:
        for name, head in said.items():
            now = [prefill._head(n) for f in new for n in new[f].get(name, [])]
            if head not in now:
                bad.append(f"적힌 선언과 다르다 — 티켓 `{head}` · 코드 " + (f"`{now[-1]}`" if now else "없음"))
    return not bad, " · ".join(bad)


def _owner(text: str, first: int, last: int) -> str:
    """그 줄들을 품은 가장 안쪽 정의의 이름. 모듈에 있으면 빈 값."""
    held = [(_first_line(n), name) for name, nodes in _names(text).items() for n in nodes
            if _first_line(n) <= first and last <= n.end_lineno]
    return max(held)[1] if held else ""


def _owner_changed(path: str, old: str, new: str, spot: tuple[int, int]) -> bool:
    """그 줄들을 품은 정의가 바뀌었나."""
    if cpp_ticket.is_cpp(path):
        return cpp_ticket.owner_changed(old, new, *spot)
    name = _owner(old, *spot)
    return bool(name) and _dumps(_names(old)[name]) != _dumps(_names(new).get(name, []))


def _by_text(item: dict, old: dict, new: dict) -> tuple[bool | None, str]:
    """구간을 가리키는 항목. `old` 와 `new` 는 파일 → 본문."""
    kind, target = item.get("type"), str(item.get("target") or "")
    had = {f: _where(t, target) for f, t in old.items()}
    before, after = sum(map(len, had.values())), sum(len(_where(t, target)) for t in new.values())
    if kind == TB.NEW:
        return (True, "") if after > before else (False, "그 글이 없다" if not after else "고치기 전에도 있었다")
    if not before:
        return False, "고치기 전에 그 글이 없었다"
    if after < before:
        return True, ""
    if kind == TB.REMOVE:
        return False, "그 글이 남아 있다"
    if all(old[f] == new.get(f, "") for f in old):
        return False, "파일이 그대로다"
    for f, spots in had.items():
        if any(_owner_changed(f, old[f], new.get(f, ""), spot) for spot in spots):
            return True, ""
    return None, "그 글은 그대로 있고 파일의 다른 곳이 바뀌었다"


def _judge(item: dict, before: dict, after: dict, lacking=()) -> Line:
    files = _python(item) or _cpp(item)
    old, new = {f: before.get(f, "") for f in files}, {f: after.get(f, "") for f in files}
    if not files:
        ok, why = None, "파이썬 파일이 아니라 대조하지 않는다"
    elif not _python(item):
        ok, why = _by_text(item, old, new) if item.get("kind") == SPAN else cpp_ticket.judge(item, old, new, lacking)
    elif any(_tree(t) is None for t in (*old.values(), *new.values())):
        ok, why = None, "파일을 읽지 못해 대조할 수 없다"
    elif item.get("kind") == SPAN:
        ok, why = _by_text(item, old, new)
    else:
        ok, why = _by_name(item, {f: _names(t) for f, t in old.items()}, {f: _names(t) for f, t in new.items()})
    return Line(str(item.get("id") or ""), str(item.get("type") or ""), " ".join(str(item.get("target") or "").split()),
                ok, why)


# ── 티켓에 없는 변경 ────────────────────────────────────────────────────

def _up(name: str) -> set[str]:
    """이름과 그것을 품은 이름들."""
    parts = name.split(".")
    return {".".join(parts[:i]) for i in range(1, len(parts) + 1)}


def _shell(node) -> str:
    """클래스의 머리 — 이름, 부모, 장식자."""
    return " ".join([prefill._head(node), *(f"@{ast.unparse(d)}" for d in node.decorator_list)])


def _extra(path: str, old_text: str, new_text: str, items) -> tuple[list[str], list[str]]:
    """원래 있던 코드 중 티켓이 가리키지 않는데 바뀐 것과, 지운 이름들."""
    here = [it for it in items if path in (it.get("files") or [])]
    want = set().union(*(_wanted(it) for it in here))
    spots = [s for it in here if it.get("kind") == SPAN for s in _where(old_text, str(it.get("target") or ""))]

    def told(name: str, node=None) -> bool:
        if name and _up(name) & want:
            return True
        return node is not None and any(_first_line(node) <= b and a <= node.end_lineno for a, b in spots)

    old, new = prefill._scopes(_tree(old_text)), prefill._scopes(_tree(new_text))
    had, have = prefill._named(old, NODES), prefill._named(new, NODES)
    out, gone = [], []
    for name, nodes in had.items():
        parent = name.rpartition(".")[0]
        if parent and parent not in have:
            continue                                      # 클래스째 지운 것은 클래스 이름 하나로 적는다
        if name not in have:
            gone.append(name)
            if not told(name, nodes[0]):
                out.append(f"{path}: {name} 을 지웠다")
        elif isinstance(nodes[0], ast.ClassDef) and isinstance(have[name][0], ast.ClassDef):
            if [_shell(n) for n in nodes] != [_shell(n) for n in have[name]] and not told(name, nodes[0]):
                out.append(f"{path}: {name} 의 선언을 바꿨다")
        elif _dumps(nodes) != _dumps(have[name]) and not any(told(name, n) for n in nodes):
            out.append(f"{path}: {name} 을 바꿨다")
    for at, body in old.items():
        left = _dumps(new.get(at, []))
        for n in body if at in new else []:
            if isinstance(n, NODES) or prefill._loose(n) or ast.dump(n) in left:
                continue
            names = [t.id for t in getattr(n, "targets", [getattr(n, "target", None)]) if isinstance(t, ast.Name)]
            if not told(at, n) and not any(told(f"{at}.{v}" if at else v) for v in names):
                out.append(f"{path}: 원래 있던 줄을 바꾸거나 지웠다 — {ast.unparse(n).splitlines()[0][:80]}")
    return out, gone


def _compare_cpp(before: dict, after: dict, items, *, zero: bool) -> tuple[list[str], list[str], list[str], list[str]]:
    """C++ 파일들 → (막는 문제, 티켓에 없는 변경, 사람이 볼 줄, 헤더에 선언만 한 함수)."""
    mine = [it for it in items if _cpp(it)]
    want = set().union(*(cpp_ticket.targets(it.get("target")) for it in mine if it.get("kind") != SPAN))
    named = {f for it in items for f in it.get("files") or []}
    lacking = cpp_ticket.bodiless(before, after)
    problems, extra, look = [], [], []
    for f, text in after.items():
        old = before[f]
        if f not in named and text != old:
            extra.append(f"{f}: 티켓에 없는 파일이다")
        spots = [s for it in mine if it.get("kind") == SPAN and f in it["files"] for s in _where(old, str(it.get("target") or ""))]
        said, blur = cpp_ticket.untold(old, text, want, spots)
        extra += [f"{f}: {row}" for row in said]
        look += [f"{f}\n{row}" for row in blur]
        if not zero:
            problems += [f"{f}: {row}" for row in cpp_ticket.unfilled(old, text, want)]
            look += [f"{f}: {row}" for row in cpp_ticket.hollow(old, text, want)]
    extra += [f"{n} 은 선언만 있고 .cpp 에 없다" for n in lacking if not cpp_ticket.covers(want, n)]
    return problems, extra, look, lacking


def compare(files: dict, items, baseline, *, zero: bool = False) -> Found:
    """티켓 하나를 대조한다.

    `files` 는 바뀐 파일과 항목의 파일 → 커밋된 본문이고, 지운 파일은 None 이다. `baseline(파일)` 은 고치기 전 본문이고
    없던 파일은 빈 값이다. `zero` 는 선언만 만드는 0단계인가다.
    """
    before = {f: baseline(f) or "" for f in files}
    after = {f: t for f, t in files.items() if t is not None}
    code = {f: t for f, t in after.items() if f.endswith(".py")}
    problems = [f"{f}: 파일을 지웠다" for f, t in files.items() if t is None and before[f]]
    broken = {f: pyskel.parse(t)[1] for f, t in code.items() if _tree(t) is None}
    if zero:
        problems += prefill.check(after, baseline)
    else:
        problems += [f"{f}: 구문 오류 — {why}" for f, why in broken.items()]
        problems += prefill.unfilled({f: t for f, t in code.items() if f not in broken}, items, baseline)
    extra, gone = [], []
    named = {f for it in items for f in it.get("files") or []}
    for f, text in code.items():
        if f not in named and text != before[f]:
            extra.append(f"{f}: 티켓에 없는 파일이다")
        if f in broken or _tree(before[f]) is None:
            continue
        said, lost = _extra(f, before[f], text, items)
        extra += said
        gone += [(f, name) for name in lost]
    cpp = {f: t for f, t in after.items() if cpp_ticket.is_cpp(f)}
    bad, more, look, lacking = _compare_cpp(before, cpp, items, zero=zero)
    return Found(tuple(_judge(it, before, after, lacking) for it in items), (*problems, *bad), (*extra, *more), tuple(gone),
                 tuple(f for f in after if f not in code and f not in cpp), tuple(look))


# ── 지운 이름을 부르는 자리 ──────────────────────────────────────────────

def _module(path: str) -> str:
    """import 할 때 쓰는 마지막 이름."""
    parts = path[:-3].split("/")
    return parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]


def _uses(path: str, tree, file: str, name: str) -> list[int]:
    """`path` 가 `file` 에서 지운 `name` 을 부르는 줄들."""
    owner, _, last = name.rpartition(".")
    out, same, module = [], path == file, _module(file)
    if owner:                                             # 메서드 — 무엇의 속성인지는 알 수 없어 이름만 본다
        skip = set()
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            if any(isinstance(m, prefill.DEFS) and m.name == last for m in cls.body):
                skip |= {id(n) for n in ast.walk(cls) if isinstance(n, ast.Attribute)
                         and getattr(n.value, "id", "") in ("self", "cls")}
        return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == last and id(n) not in skip]
    known = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[-1] == module:
                out += [n.lineno for a in n.names if a.name == last]
            known |= {a.asname or a.name for a in n.names if a.name == module}
        elif isinstance(n, ast.Import):
            known |= {a.asname or a.name for a in n.names if a.name.split(".")[-1] == module}
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == last and ast.unparse(n.value) in known:
            out.append(n.lineno)
        elif same and isinstance(n, ast.Name) and n.id == last and isinstance(n.ctx, ast.Load):
            out.append(n.lineno)
    return out


def callers(files: dict, gone) -> list[str]:
    """지운 이름을 아직 부르는 자리들. `files` 는 합친 뒤의 파이썬 본문이다."""
    out = []
    trees = {f: _tree(t) for f, t in files.items() if f.endswith(".py")}
    for file, name in gone:
        now = trees.get(file)
        if now is not None and name in prefill._named(prefill._scopes(now), NODES):
            continue                                      # 다른 티켓이 다시 만들었다
        for path, tree in trees.items():
            lines = sorted(set(_uses(path, tree, file, name))) if tree is not None else []
            if lines:
                out.append(f"{path} {', '.join(map(str, lines))}행 — 지운 {name} ({file})")
    return out


# ── 등록할 때 ───────────────────────────────────────────────────────────

def unusable(items, baseline) -> list[str]:
    """항목의 대상이 시작 지점과 맞지 않는 이유들. 없으면 빈 목록. `baseline(파일)` 은 시작 지점의 본문이다."""
    out = []
    for it in items:
        python, kind, at = _python(it), it.get("type"), str(it.get("id") or "")
        files = python or _cpp(it)
        if not files:
            continue
        texts = {f: baseline(f) or "" for f in files}
        broken = [f for f, t in texts.items() if _tree(t) is None] if python else []
        if broken:
            out.append(f"{at}: 시작 지점의 {', '.join(broken)} 을 읽지 못한다")
            continue
        if it.get("kind") == SPAN:
            there = any(_where(t, str(it.get("target") or "")) for t in texts.values())
            if kind == TB.NEW and there:
                out.append(f"{at}: 새로 넣을 글이 시작 지점에 이미 있다")
            elif kind != TB.NEW and not there:
                out.append(f"{at}: {kind}할 글이 시작 지점의 {', '.join(files)} 에 없다")
            continue
        if not python:
            out += [f"{at}: {why}" for why in cpp_ticket.unusable(it, texts)]
            continue
        want = _wanted(it)
        if not want:
            out.append(f"{at}: 대상에서 이름을 읽지 못한다 — 함수나 클래스 이름을 적는다")
        have = {n for t in texts.values() for n in _names(t)}
        for name in sorted(want):
            if kind == TB.NEW and name in have:
                out.append(f"{at}: 새로 만들 {name} 이 시작 지점에 이미 있다")
            elif kind != TB.NEW and name not in have:
                like = sorted(n for n in have if n.endswith(f".{name}"))
                out.append(f"{at}: {kind}할 {name} 이 시작 지점의 {', '.join(files)} 에 없다"
                           + (f" — {' · '.join(like)} 처럼 클래스 이름까지 적는다" if like else ""))
        if str(it.get("code") or "").strip() and _code(it) is None:
            out.append(f"{at}: 적힌 선언을 파이썬으로 읽지 못한다")
    return out


# ── 보일 글 ─────────────────────────────────────────────────────────────

def render(found: Found) -> str:
    """대조 결과를 사람이 읽을 글로 적는다."""
    marks = {True: "됨", False: "안 됨", None: "확인 필요"}
    out = [f"- {ln.id} {marks[ln.ok]} — {ln.type} `{ln.target.replace('`', '')}`" + (f": {ln.why}" if ln.why else "")
           for ln in found.lines]
    for title, rows in (("이대로는 머지할 수 없는 것", found.problems), ("티켓에 없는데 바뀐 것", found.extra),
                        ("파이썬이 아니라 대조하지 않은 파일", found.unread), ("직접 확인할 줄", found.look)):
        if rows:
            out += ["", f"{title}:", *map(_row, rows)]
    return "\n".join(out)


def _row(text: str) -> str:
    """목록 한 줄. 뒤에 붙은 바뀐 줄들은 코드로 보인다."""
    head, _, body = text.partition("\n")
    return f"- {head}\n\n```diff\n{body}\n```\n" if body.startswith("@@ ") else f"- {text}"
