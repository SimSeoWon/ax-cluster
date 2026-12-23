"""분산 작업 티켓 양식 (`#1376`) — Redmine 일감 본문을 쓰고 읽는다.

부모 티켓은 작업 전체와 사이클 결정을, 하위 티켓은 워커 한 명이 할 일을 담는다(리포트 421 3·4절).
**사람이 보는 글이 곧 지시다** — 숨은 사본을 두지 않고 본문을 그대로 읽는다. 구획은 정해진 제목 줄로 나누며,
코드 블록 안의 제목은 세지 않는다. 형식이 어긋나면 짐작하지 않고 `TicketError` 로 거절한다.
발행은 `tickets.py` 몫이다. 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

FORMAT_VERSION = 1
NEW, CHANGE, REMOVE = "신규", "수정", "제거"
TYPES = (NEW, CHANGE, REMOVE)
KINDS = ("함수", "클래스", "구간")
ITEM_COLUMNS = ("항목", "타입", "대상 종류", "파일", "대상")
CYCLE_COLUMNS = ("사이클", "골조 리비전", "결과", "사용자 의견", "결정", "다음 기준")
PARENT_HEADS = ("## 요청", "## 작업 정보", "## 전체 계획", "## 사이클 결정 기록")
CHILD_HEADS = ("## 작업 위치", "## 작업 항목", "## 지킬 것", "## 배경")
PARENT_FIELDS = ("프로젝트", "요청한 곳", "시작 리비전", "분산작업 메인 브랜치")
CHILD_FIELDS = ("사이클", "기준 원격 브랜치", "기준 리비전", "작업 브랜치")

KEY_RE = re.compile(r"(?!.*--)[A-Za-z0-9_][A-Za-z0-9_./:-]{0,199}")
MARKER_RE = re.compile(r"<!-- ax:ticket v=(\d+) kind=(parent|child) key=(\S+) -->")
_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
_FULL_REV_RE = re.compile(r"[0-9a-f]{40}")
_REV_RE = re.compile(r"[0-9a-f]{7,40}")
_FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_FIELD_RE = re.compile(r"- ([^:]+): (.*)")
_ITEM_HEAD_RE = re.compile(r"### (\S+) (할 일|선언과 최소 본문)")
_EMPTY = "—"


class TicketError(ValueError):
    """티켓 양식이 어긋났다 — 사유 문장을 담는다."""


@dataclass(frozen=True)
class Marker:
    kind: str
    key: str


@dataclass(frozen=True)
class Item:
    id: str
    type: str
    kind: str
    files: tuple[str, ...]
    target: str
    todo: str
    code: str = ""          # 선언과 최소 본문 — 없어도 된다


@dataclass(frozen=True)
class Cycle:
    """사이클 결정 한 줄. 아직 정하지 않은 칸은 빈 글이다."""

    no: int
    skeleton: str
    result: str = ""
    opinion: str = ""
    decision: str = ""
    next_base: str = ""


@dataclass(frozen=True)
class Parent:
    key: str
    request: str
    project: str
    requester: str
    start_rev: str
    main_branch: str
    plan: str
    cycles: tuple[Cycle, ...] = ()


@dataclass(frozen=True)
class Child:
    key: str
    cycle: int
    base_branch: str
    base_rev: str
    work_branch: str
    items: tuple[Item, ...]
    keep: str = ""
    background: str = ""


# ── 글 조각 ─────────────────────────────────────────────────────────────

def _lf(text: str) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def _prose(text: str) -> str:
    return _lf(text).strip()


def _code_text(text: str) -> str:
    return _lf(text).strip("\n")


def _span(text: str) -> str:
    """코드 스팬 — 경로의 밑줄이나 대상의 기호가 서식으로 바뀌지 않게 한다."""
    ticks = "`" * (max((len(r) for r in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


def _unspan(text: str) -> str:
    text = text.strip()
    m = re.fullmatch(r"(`+)(.+?)\1", text, re.S)
    if not m or m.group(2).startswith("`") or any(len(r) == len(m.group(1)) for r in re.findall(r"`+", m.group(2))):
        return text
    inner = m.group(2)
    return inner[1:-1] if len(inner) > 2 and inner[0] == inner[-1] == " " else inner


def _row(cells) -> str:
    return "| " + " | ".join(_lf(c).replace("|", r"\|").replace("\n", "<br>") for c in cells) + " |"


def _table(columns, rows) -> str:
    return "\n".join([_row(columns), "|" + "---|" * len(columns), *map(_row, rows)])


def _cells(line: str) -> list[str]:
    s = line.strip()
    if len(s) < 2 or not s.startswith("|") or not s.endswith("|") or s.endswith(r"\|"):
        raise TicketError(f"표 줄이 아니다: {s[:80]!r}")
    return [c.strip().replace(r"\|", "|").replace("<br>", "\n") for c in re.split(r"(?<!\\)\|", s[1:-1])]


def _rows(lines: list[str], columns, what: str) -> list[list[str]]:
    lines = [ln for ln in lines if ln.strip()]
    if len(lines) < 2 or tuple(_cells(lines[0])) != columns:
        raise TicketError(f"{what} 표의 머리줄이 다르다 (필요 {' · '.join(columns)})")
    rule = _cells(lines[1])
    if len(rule) != len(columns) or not all(re.fullmatch(r":?-{3,}:?", c) for c in rule):
        raise TicketError(f"{what} 표의 구분줄이 아니다")
    rows = [_cells(ln) for ln in lines[2:]]
    for r in rows:
        if len(r) != len(columns):
            raise TicketError(f"{what} 표의 칸 수가 {len(r)}개다 (필요 {len(columns)}): {' | '.join(r)[:80]}")
    return rows


def _outside_fences(lines: list[str]) -> list[bool]:
    """줄마다 코드 블록 밖인가. 블록을 여닫는 줄은 안으로 센다."""
    out, fence = [], ""
    for ln in lines:
        m = _FENCE_RE.fullmatch(ln)
        if fence:
            out.append(False)
            if _closes(ln, fence):
                fence = ""
        else:
            opens = bool(m) and not (m.group(1)[0] == "`" and "`" in m.group(2))
            out.append(not opens)
            fence = m.group(1) if opens else ""
    return out


def _sections(lines: list[str], heads) -> dict[str, list[str]]:
    outside = _outside_fences(lines)
    at = [(i, ln.rstrip()) for i, ln in enumerate(lines) if outside[i] and ln.rstrip() in heads]
    if [h for _, h in at] != list(heads):
        raise TicketError(f"구획 제목이 한 번씩 순서대로 있어야 한다 — 필요 {' → '.join(heads)}, "
                          f"지금 {' → '.join(h for _, h in at) or '없음'}")
    if any(ln.strip() for ln in lines[:at[0][0]]):
        raise TicketError(f"첫 구획 {heads[0]!r} 앞에 다른 글이 있다")
    ends = [i for i, _ in at[1:]] + [len(lines)]
    return {h: lines[i + 1:end] for (i, h), end in zip(at, ends)}


def _fields(lines: list[str], names) -> dict[str, str]:
    got: dict[str, str] = {}
    for ln in lines:
        if not ln.strip():
            continue
        m = _FIELD_RE.fullmatch(ln.strip())
        if not m or m.group(1) not in names:
            raise TicketError(f"모르는 줄이다: {ln.strip()[:80]!r} (필요 {' · '.join(names)})")
        if m.group(1) in got:
            raise TicketError(f"{m.group(1)} 줄이 겹친다")
        got[m.group(1)] = _unspan(m.group(2))
    missing = [n for n in names if not got.get(n)]
    if missing:
        raise TicketError(f"빈 칸이 있다: {' · '.join(missing)}")
    return got


def _number(text: str, what: str) -> int:
    if not re.fullmatch(r"[1-9]\d{0,5}", text):
        raise TicketError(f"{what} 는 1 이상의 숫자다: {text!r}")
    return int(text)


# ── 표지 ────────────────────────────────────────────────────────────────

def _marker_at(lines: list[str]) -> tuple[int, Marker] | None:
    outside = _outside_fences(lines)
    hits = [i for i, ln in enumerate(lines) if outside[i] and ln.lstrip().startswith("<!-- ax:ticket")]
    if not hits:
        return None
    if len(hits) != 1:
        raise TicketError(f"티켓 표지가 {len(hits)}개다 — 하나만 둔다")
    m = MARKER_RE.fullmatch(lines[hits[0]].strip())
    if not m or not KEY_RE.fullmatch(m.group(3)):
        raise TicketError("티켓 표지 형식이 아니다")
    if int(m.group(1)) != FORMAT_VERSION:
        raise TicketError(f"모르는 티켓 형식 v={m.group(1)} (이 코드는 v{FORMAT_VERSION})")
    return hits[0], Marker(m.group(2), m.group(3))


def marker(body: str) -> Marker | None:
    """본문의 티켓 표지. 없으면 None, 깨졌으면 `TicketError`."""
    hit = _marker_at(_lf(body).split("\n"))
    return None if hit is None else hit[1]


# ── 읽기 ────────────────────────────────────────────────────────────────

def _closes(line: str, fence: str) -> bool:
    m = _FENCE_RE.fullmatch(line)
    return bool(m) and m.group(1).startswith(fence) and not m.group(2).strip()


def _fenced(lines: list[str], what: str) -> str:
    text = "\n".join(lines).strip().split("\n")
    m = _FENCE_RE.fullmatch(text[0])
    ends = [i for i, ln in enumerate(text) if i and _closes(ln, m.group(1))] if m else []
    if not ends or ends[0] != len(text) - 1:
        raise TicketError(f"{what} 은 코드 블록 하나다")
    return _code_text("\n".join(text[1:-1]))


def _parse_items(lines: list[str]) -> tuple[Item, ...]:
    outside = _outside_fences(lines)
    heads = [(i, m) for i, ln in enumerate(lines)
             if outside[i] and (m := _ITEM_HEAD_RE.fullmatch(ln.rstrip()))]
    rows = _rows(lines[:heads[0][0]] if heads else lines, ITEM_COLUMNS, "작업 항목")
    if not rows:
        raise TicketError("작업 항목이 없다")
    ids = [r[0] for r in rows]
    if len(set(ids)) != len(ids):
        raise TicketError("항목 번호가 겹친다: " + " · ".join(sorted({i for i in ids if ids.count(i) > 1})))
    parts: dict[tuple[str, str], list[str]] = {}
    ends = [i for i, _ in heads[1:]] + [len(lines)]
    for (i, m), end in zip(heads, ends):
        if m.groups() in parts:
            raise TicketError(f"「{m.group(1)} {m.group(2)}」 제목이 겹친다")
        parts[m.groups()] = lines[i + 1:end]
    items = []
    for iid, type_, kind, files, target in rows:
        code = parts.pop((iid, "선언과 최소 본문"), None)
        items.append(Item(iid, type_, kind, tuple(_unspan(f) for f in files.split(",")), _unspan(target),
                          _prose("\n".join(parts.pop((iid, "할 일"), []))),
                          "" if code is None else _fenced(code, f"{iid} 선언과 최소 본문")))
    if parts:
        raise TicketError("표에 없는 항목의 글이 있다: " + " · ".join(sorted({i for i, _ in parts})))
    return tuple(items)


def _parse_cycles(lines: list[str]) -> tuple[Cycle, ...]:
    rows = [[("" if c == _EMPTY else c) for c in r] for r in _rows(lines, CYCLE_COLUMNS, "사이클 결정 기록")]
    return tuple(Cycle(_number(r[0], "사이클"), _unspan(r[1]), *r[2:5], _unspan(r[5])) for r in rows)


def _check(t) -> None:
    if not KEY_RE.fullmatch(t.key):
        raise TicketError(f"티켓 키로 쓸 수 없다: {t.key!r}")
    if isinstance(t, Parent):
        if not t.request or not t.plan:
            raise TicketError("요청과 전체 계획은 비울 수 없다")
        if not _FULL_REV_RE.fullmatch(t.start_rev):
            raise TicketError(f"시작 리비전은 40자리 해시다: {t.start_rev!r}")
        if [c.no for c in t.cycles] != list(range(1, len(t.cycles) + 1)):
            raise TicketError("사이클 번호는 1부터 하나씩 는다")
        for c in t.cycles:
            if not _REV_RE.fullmatch(c.skeleton) or c.next_base and not _REV_RE.fullmatch(c.next_base):
                raise TicketError(f"사이클 {c.no}: 리비전이 해시가 아니다")
        return
    if not _FULL_REV_RE.fullmatch(t.base_rev):
        raise TicketError(f"기준 리비전은 40자리 해시다: {t.base_rev!r}")
    if not t.items:
        raise TicketError("작업 항목이 없다")
    if len({i.id for i in t.items}) != len(t.items):
        raise TicketError("항목 번호가 겹친다")
    for i in t.items:
        if not _ID_RE.fullmatch(i.id):
            raise TicketError(f"항목 번호로 쓸 수 없다: {i.id!r}")
        if i.type not in TYPES:
            raise TicketError(f"{i.id}: 모르는 타입 {i.type!r} (허용 {' · '.join(TYPES)})")
        if i.kind not in KINDS:
            raise TicketError(f"{i.id}: 모르는 대상 종류 {i.kind!r} (허용 {' · '.join(KINDS)})")
        if not i.files or not all(i.files) or not i.target or not i.todo:
            raise TicketError(f"{i.id}: 파일 · 대상 · 할 일은 비울 수 없다")


def parse(body: str) -> Parent | Child | None:
    """본문을 티켓으로 읽는다. 티켓 표지가 없으면 None, 형식이 어긋나면 `TicketError`."""
    lines = _lf(body).split("\n")
    hit = _marker_at(lines)
    if hit is None:
        return None
    at, mark = hit
    if any(ln.strip() for ln in lines[at + 1:]):
        raise TicketError("티켓 표지 뒤에 다른 글이 있다")
    if mark.kind == "parent":
        s = _sections(lines[:at], PARENT_HEADS)
        f = _fields(s["## 작업 정보"], PARENT_FIELDS)
        t = Parent(mark.key, _prose("\n".join(s["## 요청"])), *(f[n] for n in PARENT_FIELDS),
                   _prose("\n".join(s["## 전체 계획"])), _parse_cycles(s["## 사이클 결정 기록"]))
    else:
        s = _sections(lines[:at], CHILD_HEADS)
        f = _fields(s["## 작업 위치"], CHILD_FIELDS)
        t = Child(mark.key, _number(f["사이클"], "사이클"), *(f[n] for n in CHILD_FIELDS[1:]),
                  _parse_items(s["## 작업 항목"]), _prose("\n".join(s["## 지킬 것"])),
                  _prose("\n".join(s["## 배경"])))
    _check(t)
    return t


# ── 쓰기 ────────────────────────────────────────────────────────────────

def _block(code: str) -> str:
    ticks = "`" * max(3, max((len(r) for r in re.findall(r"`+", code)), default=0) + 1)
    return f"{ticks}\n{code}\n{ticks}"


def _normal(t):
    """앞뒤 빈 줄과 줄바꿈 방식만 맞춘 값 — 다시 읽은 값과 비교하는 기준."""
    if isinstance(t, Parent):
        return replace(t, request=_prose(t.request), plan=_prose(t.plan),
                       cycles=tuple(replace(c, result=_prose(c.result), opinion=_prose(c.opinion),
                                            decision=_prose(c.decision)) for c in t.cycles))
    return replace(t, keep=_prose(t.keep), background=_prose(t.background),
                   items=tuple(replace(i, files=tuple(i.files), target=_prose(i.target), todo=_prose(i.todo),
                                       code=_code_text(i.code)) for i in t.items))


def _named(names, values) -> list[str]:
    return [f"- {n}: {_span(v)}" for n, v in zip(names, values)]


def render(ticket: Parent | Child) -> str:
    """티켓 본문(LF). 다시 읽어 같은 값이 되지 않으면 `TicketError` — 깨진 티켓을 내보내지 않는다."""
    t = _normal(ticket)
    _check(t)
    if isinstance(t, Parent):
        cycles = [(str(c.no), _span(c.skeleton), *(x or _EMPTY for x in (c.result, c.opinion, c.decision)),
                   _span(c.next_base) if c.next_base else _EMPTY) for c in t.cycles]
        info = _named(PARENT_FIELDS, (t.project, t.requester, t.start_rev, t.main_branch))
        parts = [PARENT_HEADS[0], t.request, PARENT_HEADS[1], "\n".join(info), PARENT_HEADS[2], t.plan,
                 PARENT_HEADS[3], _table(CYCLE_COLUMNS, cycles)]
    else:
        info = _named(CHILD_FIELDS, (str(t.cycle), t.base_branch, t.base_rev, t.work_branch))
        rows = [(i.id, i.type, i.kind, ", ".join(map(_span, i.files)), _span(i.target)) for i in t.items]
        parts = [CHILD_HEADS[0], "\n".join(info), CHILD_HEADS[1], _table(ITEM_COLUMNS, rows)]
        for i in t.items:
            parts += [f"### {i.id} 할 일", i.todo]
            if i.code:
                parts += [f"### {i.id} 선언과 최소 본문", _block(i.code)]
        parts += [CHILD_HEADS[2], t.keep, CHILD_HEADS[3], t.background]
    kind = "parent" if isinstance(t, Parent) else "child"
    parts.append(f"<!-- ax:ticket v={FORMAT_VERSION} kind={kind} key={t.key} -->")
    body = "\n\n".join(p for p in parts if p) + "\n"
    if parse(body) != t:
        raise TicketError("쓴 티켓을 다시 읽으면 내용이 달라진다 — 구획 제목 · 코드 블록 · 표 기호와 겹치는 글이 있다")
    return body
