"""분산 작업 티켓 양식 (`#1376`) — Redmine 일감 본문을 쓰고 읽는다.

부모 티켓은 작업 전체를, 하위 티켓은 워커 한 명이 할 일을 담는다(리포트 421 3·4절). 부모는 새 일감의 본문 전체이거나,
이미 있는 일감의 본문에 더한 영역 하나다(`embed`, `#1396`). 영역 밖의 글은 읽지도 고치지도 않는다.
새 일감인 부모 뒤에는 사이클 섹션과 나중에 적은 스펙 · 플랜 영역만 올 수 있다(`#1439`·`#1474`).
**사람이 보는 글이 곧 지시다** — 숨은 사본을 두지 않고 본문을 그대로 읽는다. 구획은 정해진 제목 줄로 나누며,
코드 블록 안의 제목은 세지 않는다. 형식이 어긋나면 짐작하지 않고 `TicketError` 로 거절한다.
발행은 `tickets.py`, 부모 본문에 쌓는 사이클 섹션은 `cycle_block.py` 몫이다(`#1381`). 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

FORMAT_VERSION = 1
NEW, CHANGE, REMOVE = "신규", "수정", "제거"
TYPES = (NEW, CHANGE, REMOVE)
KINDS = ("함수", "클래스", "구간")
ITEM_COLUMNS = ("항목", "타입", "대상 종류", "파일", "대상")
PARENT_HEADS = ("## 요청", "## 작업 정보", "## 전체 계획")
CHILD_HEADS = ("## 작업 위치", "## 작업 항목", "## 지킬 것", "## 배경")
PARENT_FIELDS = ("프로젝트", "요청한 곳", "시작 리비전")
CHILD_FIELDS = ("사이클", "분산작업 브랜치", "기준 리비전", "태스크 브랜치")
OLD_FIELDS = {"기준 원격 브랜치": "분산작업 브랜치", "작업 브랜치": "태스크 브랜치"}      # 옛 이름으로 적힌 티켓도 읽는다 (`#1422`)
PREFILL = "0단계"                    # 클래스와 선언만 만들고 함수 안쪽은 비우는 단계 (`#1396`)
PHASES = ("", PREFILL)
PHASE_FIELD = "종류"                 # 0단계일 때만 적는 줄

KEY_RE = re.compile(r"(?!.*--)[A-Za-z0-9_][A-Za-z0-9_./:-]{0,199}")
MARKER_RE = re.compile(r"<!-- ax:ticket v=(\d+) kind=(parent|child) key=(\S+) -->")
CYCLES_BEGIN, CYCLES_END = "<!-- ax:cycles:begin v=1 -->", "<!-- ax:cycles:end -->"
SPEC_BEGIN, SPEC_END = "<!-- ax:spec:begin v=1 -->", "<!-- ax:spec:end -->"
WORK_BEGIN, WORK_END = "<!-- ax:work:begin v=1 -->", "<!-- ax:work:end -->"
PLAN_END = "<!-- ax:plan:end -->"
_PLAN_BEGIN_RE = re.compile(r"<!-- ax:plan:begin v=\d+[^>]* -->")
_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
_FULL_REV_RE = re.compile(r"[0-9a-f]{40}")
_FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_FIELD_RE = re.compile(r"- ([^:]+): (.*)")
_ITEM_HEAD_RE = re.compile(r"### (\S+) (할 일|선언과 최소 본문)")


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
class Parent:
    key: str
    request: str
    project: str
    requester: str
    start_rev: str
    plan: str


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
    phase: str = ""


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


def _fields(lines: list[str], names, optional=()) -> dict[str, str]:
    got: dict[str, str] = {}
    for ln in lines:
        if not ln.strip():
            continue
        m = _FIELD_RE.fullmatch(ln.strip())
        name = OLD_FIELDS.get(m.group(1), m.group(1)) if m else ""
        if name not in (*names, *optional):
            raise TicketError(f"모르는 줄이다: {ln.strip()[:80]!r} (필요 {' · '.join(names)})")
        if name in got:
            raise TicketError(f"{name} 줄이 겹친다")
        got[name] = _unspan(m.group(2))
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


def _pair_at(lines: list[str], prefix: str, pair, what: str) -> tuple[int, int] | None:
    outside = _outside_fences(lines)
    hits = [(i, ln.strip()) for i, ln in enumerate(lines) if outside[i] and ln.lstrip().startswith(prefix)]
    if not hits:
        return None
    if [mark for _, mark in hits] != list(pair):
        raise TicketError(f"{what}의 시작·끝 표지가 한 쌍이 아니다")
    return hits[0][0], hits[1][0]


def cycles_at(lines: list[str]) -> tuple[int, int] | None:
    """사이클 섹션(`cycle_block`)의 시작·끝 표지 줄. 없으면 None, 짝이 안 맞으면 `TicketError`."""
    return _pair_at(lines, "<!-- ax:cycles", (CYCLES_BEGIN, CYCLES_END), "사이클 섹션")


def work_at(lines: list[str]) -> tuple[int, int] | None:
    """이미 있던 일감에 더한 부모 티켓 영역의 시작·끝 표지 줄. 없으면 None."""
    return _pair_at(lines, "<!-- ax:work:", (WORK_BEGIN, WORK_END), "분산 작업 영역")


def _without(lines: list[str], at: tuple[int, int] | None, title: str) -> list[str]:
    """표지 한 쌍과 그 안, 바로 앞의 제목 줄을 뺀다."""
    if at is None:
        return lines
    head = at[0]
    while head and not lines[head - 1].strip():
        head -= 1
    titled = head and lines[head - 1].startswith(title)
    return lines[:head - 1 if titled else at[0]] + lines[at[1] + 1:]


def _without_added(lines: list[str]) -> list[str]:
    """부모 티켓 뒤에 나중에 적은 스펙(`spec_block`)과 플랜(`plan_block`) 영역을 뺀다 (`#1439`·`#1474`)."""
    lines = _without(lines, _pair_at(lines, "<!-- ax:spec:", (SPEC_BEGIN, SPEC_END), "스펙 영역"), "## 확정 스펙")
    begin = next((ln.strip() for ln in lines if _PLAN_BEGIN_RE.fullmatch(ln.strip())), "")
    return _without(lines, _pair_at(lines, "<!-- ax:plan:", (begin, PLAN_END), "플랜 영역"), "## 플랜")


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


def _check(t) -> None:
    if not KEY_RE.fullmatch(t.key):
        raise TicketError(f"티켓 키로 쓸 수 없다: {t.key!r}")
    if isinstance(t, Parent):
        if not t.request or not t.plan:
            raise TicketError("요청과 전체 계획은 비울 수 없다")
        if not _FULL_REV_RE.fullmatch(t.start_rev):
            raise TicketError(f"시작 리비전은 40자리 해시다: {t.start_rev!r}")
        return
    if not _FULL_REV_RE.fullmatch(t.base_rev):
        raise TicketError(f"기준 리비전은 40자리 해시다: {t.base_rev!r}")
    if t.phase not in PHASES:
        raise TicketError(f"모르는 {PHASE_FIELD} {t.phase!r} (허용 {PREFILL})")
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
    area = work_at(lines)
    if area:                                    # 영역 안만 티켓이다. 밖은 그 일감의 원래 글이다
        lines = lines[area[0] + 1:area[1]]
    hit = _marker_at(lines)
    if hit is None:
        if area:
            raise TicketError("분산 작업 영역에 티켓 표지가 없다")
        return None
    at, mark = hit
    if area and mark.kind != "parent":
        raise TicketError("분산 작업 영역에는 부모 티켓만 둔다")
    if not area and mark.kind == "parent":
        lines = lines[:at + 1] + _without_added(lines[at + 1:])
    rest, cycles = lines[at + 1:], cycles_at(lines) if mark.kind == "parent" else None
    if cycles and cycles[0] > at:
        rest = lines[at + 1:cycles[0]] + lines[cycles[1] + 1:]
    if any(ln.strip() for ln in rest):
        raise TicketError("티켓 표지 뒤에 다른 글이 있다")
    if mark.kind == "parent":
        s = _sections(lines[:at], PARENT_HEADS)
        f = _fields(s["## 작업 정보"], PARENT_FIELDS)
        t = Parent(mark.key, _prose("\n".join(s["## 요청"])), *(f[n] for n in PARENT_FIELDS),
                   _prose("\n".join(s["## 전체 계획"])))
    else:
        s = _sections(lines[:at], CHILD_HEADS)
        f = _fields(s["## 작업 위치"], CHILD_FIELDS, (PHASE_FIELD,))
        t = Child(mark.key, _number(f["사이클"], "사이클"), *(f[n] for n in CHILD_FIELDS[1:]),
                  _parse_items(s["## 작업 항목"]), _prose("\n".join(s["## 지킬 것"])),
                  _prose("\n".join(s["## 배경"])), f.get(PHASE_FIELD, ""))
    _check(t)
    return t


# ── 쓰기 ────────────────────────────────────────────────────────────────

def _block(code: str) -> str:
    ticks = "`" * max(3, max((len(r) for r in re.findall(r"`+", code)), default=0) + 1)
    return f"{ticks}\n{code}\n{ticks}"


def _normal(t):
    """앞뒤 빈 줄과 줄바꿈 방식만 맞춘 값 — 다시 읽은 값과 비교하는 기준."""
    if isinstance(t, Parent):
        return replace(t, request=_prose(t.request), plan=_prose(t.plan))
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
        info = _named(PARENT_FIELDS, (t.project, t.requester, t.start_rev))
        parts = [PARENT_HEADS[0], t.request, PARENT_HEADS[1], "\n".join(info), PARENT_HEADS[2], t.plan]
    else:
        info = _named(CHILD_FIELDS, (str(t.cycle), t.base_branch, t.base_rev, t.work_branch))
        info += _named((PHASE_FIELD,), (t.phase,)) if t.phase else []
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


def _cut(lines: list[str], at: tuple[int, int] | None) -> list[str]:
    """영역과 그 앞의 빈 줄을 뺀다."""
    if at is None:
        return lines
    start = at[0]
    while start and not lines[start - 1].strip():
        start -= 1
    return lines[:start] + lines[at[1] + 1:]


def embed(body: str, ticket: Parent) -> str:
    """이미 있는 일감의 본문 끝에 부모 티켓 영역을 더한다. 옛 영역과 사이클 섹션이 있으면 새 것으로 바꾼다.

    바꿔도 되는지는 부르는 쪽이 판단한다(`tickets.adopt`). 영역 밖의 글은 그대로 둔다.
    """
    nl = "\r\n" if "\r\n" in body else "\n"
    lines = _lf(body).split("\n")
    for find in (cycles_at, work_at):
        lines = _cut(lines, find(lines))
    if _marker_at(lines):
        raise TicketError("이 일감은 이미 다른 티켓이다")
    rest = "\n".join(lines).rstrip("\n")
    out = (f"{rest}\n\n" if rest.strip() else "") + f"{WORK_BEGIN}\n{render(ticket)}{WORK_END}\n"
    if parse(out) != _normal(ticket):
        raise TicketError("더한 영역을 다시 읽으면 내용이 다르다 — 본문에 닫지 않은 코드 블록이 있는지 본다")
    return out.replace("\n", nl)
