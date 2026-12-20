"""Redmine 이슈 본문 안의 **지도 영역**(Wayfinder map) 읽기/쓰기 — `#982` T2.

Root 일감 본문에 지도 영역을 두고, 노드 일감 본문에는 한 줄 노드 표지를 둔다:

    <!-- ax:map:begin v=1 -->
    ## 목적지
    HUD 를 붙인다

    ## 다이어그램
    <pre>
    …다른 모듈이 만든 글 — 글자 그대로 둔다…
    </pre>

    ## 노드
    | 노드 | 제목 | 타입 | 부모 | 상태 | 선행 | 담당 | 요약 |
    |---|---|---|---|---|---|---|---|
    | #1001 | 사전조사 | 프리필 | Root | 완료 | — | — | HUD 기능 필요 |
    | #1002 | HUD | 작업 | #1001 | Frontier | #1001 | — | |

    ## 안개
    - 아직 모르는 것

    ## 범위 밖
    - 요지 — 이유
    <!-- ax:map:end -->

    <!-- ax:node v=1 root=1000 type=작업 -->        ← 노드 일감 본문의 표지

[중요] **이 모듈은 형식만 안다.** 그래프 판단(어느 노드가 Frontier 인가)·Redmine 호출·다이어그램 그리기는
여기 없다. 영역 밖 본문은 바이트 그대로 돌려준다 — `plan_block`·`spec_block` 과 같은 규율이다.
Redmine 이 본문을 CRLF 로 저장하므로 새로 쓰는 줄도 본문의 줄바꿈 방식을 따른다.

[중요] **형식이 어긋나면 고쳐 읽지 않고 거절한다** (`MapError`). 제목 순서가 다르거나, 칸 수가 다르거나,
모르는 타입·상태이거나, 부모·선행이 표 밖을 가리키면 추측으로 잇지 않는다 — 사람이 본문을 직접 고친
흔적일 수 있고, 잘못 읽은 지도로 다음 노드를 고르는 것이 더 비싸다.

- 절 안 글은 앞뒤 빈 줄만 걷고 읽는다. 다이어그램 절은 그 밖에는 글자 그대로다.
- 영역 안에서 `## ` 로 시작하는 줄은 모두 절 제목이다 — 그래서 목적지·다이어그램 글에 그런 줄을 넣으면
  쓰기(`render`)가 거절한다(왕복이 깨지므로).
- 부모 사슬은 Root 에 닿아야 한다(표 안에서 닫힌 나무) — 순환도 거절한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

FORMAT_VERSION = 1


class MapError(ValueError):
    """지도 영역·노드 표지의 형식이 어긋났다 — 사유 문장을 담는다."""

BEGIN_RE = re.compile(r"<!-- ax:map:begin v=(\d+) -->")
END_TAG = "<!-- ax:map:end -->"
SECTIONS = ("목적지", "다이어그램", "노드", "안개", "범위 밖")
# 🔴 `#1096` — 영향 판정 대기. 노드 마감·목적지 변경 뒤 「다시 볼지」 판정을 기다리는 완료 노드 줄이다.
#    대기가 있을 때만 쓰는 맨 끝 선택 절이라 대기가 없는 지도는 종전과 바이트가 같다.
PENDING = "영향 판정 대기"
HALT = "정지"                     # `#1350` 골 오류 — 지도를 멈춘 사유 한 줄(선택 절)
RESTART = "재시작"                # `#1350` 골 재지정 뒤 새 골에 다시 대조할 이전 노드 목록(선택 절)
ROLLBACK = "롤백됨"               # `#1350` 대조에 「필요 없음」이 있어 재작업·마감한 노드 — 「#N — 날짜 · 요지」(선택 절)
OPTIONAL = (HALT, RESTART, PENDING, ROLLBACK)   # 필수 절 뒤 이 순서로만 온다 — 없으면 쓰지 않는다
ROLLBACK_RE = re.compile(r"(#\d+|P\d+) — (\d{4}-\d{2}-\d{2}) · (\S.*)")
PENDING_ARROW = " ← "
PENDING_SEP = " — "
COLUMNS = ("노드", "제목", "타입", "부모", "상태", "선행", "담당", "요약")
NODE_TYPES = ("프리필", "작업", "검증", "회고")  # 회고 = 열린 작업이 끝난 뒤 여지 정비 점검(#1189)
STATES = ("대기", "Frontier", "작업중", "완료", "차단", "재검증")
NO_DEPS = "—"
ROOT = "Root"
# 🔴 `#1091` — 골 쪽 나무의 끝. 부모 칸에 쓰는 예약어로, Root 처럼 부모 사슬이 여기서 끝난다(표 밖 부모 허용).
#    목적지에서 거꾸로 자라는 노드(골 리서치·분석과 그 뒤로 붙는 것)는 부모 사슬이 「목적지」에 닿는다.
GOAL = "목적지"
DEP_SEP = "·"

NODE_VERSION = 1
NODE_PREFIX_RE = re.compile(r"<!-- ax:node\b")
NODE_RE = re.compile(r"<!-- ax:node v=(\d+) root=(\S+) type=(\S+) -->")

_ID_RE = re.compile(r"#(\d+)")
# `#1036` — 아직 Redmine 일감이 없는 **예정 노드**의 지도 키. 일감은 선점(`wayfinder.claim`) 때 생기고
#    그때 키가 `#번호` 로 바뀐다. 노드 id 는 `int`(일감 번호) 또는 `str`(예정 키 "P<n>") 둘 중 하나다.
PLANNED_RE = re.compile(r"P(\d+)")
PLANNED_PREFIX = "P"
# 🔴 `#1091` — 안개 줄의 안정 키. 안개 줄은 「F<n> 글」로 쓰고, 노드 선행에 F<n> 를 걸 수 있다(그 안개가 걷히기
#    전엔 차단 — 판정은 wayfinder). 키 없는 옛 줄도 읽고, 쓰기(render) 때 빈 번호를 매겨 키를 붙인다.
FOG_KEY_RE = re.compile(r"F(\d+)")
FOG_LINE_RE = re.compile(r"(F\d+) (\S.*)")
FOG_PREFIX = "F"


def is_fog_key(ref) -> bool:
    """안개 키("F<n>")인가 — 노드가 아니라 아직 모르는 것을 선행으로 건 자리다."""
    return isinstance(ref, str) and FOG_KEY_RE.fullmatch(ref) is not None


def fog_key(line: str) -> str | None:
    """안개 줄의 키. 키 없는 옛 줄이면 None."""
    m = FOG_LINE_RE.fullmatch(line or "")
    return m.group(1) if m else None


def fog_text(line: str) -> str:
    """안개 줄에서 키를 뺀 글."""
    m = FOG_LINE_RE.fullmatch(line or "")
    return m.group(2) if m else (line or "")


def keyed_fog(lines: list[str]) -> list[str]:
    """키 없는 줄에 빈 번호(지금 키의 최댓값 다음부터)를 붙인 **새 목록**. 이미 키가 있는 줄은 그대로다."""
    used = [int(k[1:]) for k in (fog_key(x) for x in lines) if k]
    nxt = max(used, default=0) + 1
    out = []
    for x in lines:
        if fog_key(x):
            out.append(x)
        else:
            out.append(f"{FOG_PREFIX}{nxt} {x}")
            nxt += 1
    return out


def fog_keys(lines: list[str]) -> dict[str, str]:
    """키 → 줄. 키가 겹치면 `MapError`."""
    out: dict[str, str] = {}
    for x in lines:
        k = fog_key(x)
        if k is None:
            continue
        if k in out:
            raise MapError(f"안개 키가 겹친다: {k}")
        out[k] = x
    return out


def is_planned(nid) -> bool:
    """예정 노드 키("P<n>")인가 — 일감이 아직 없다."""
    return isinstance(nid, str) and PLANNED_RE.fullmatch(nid) is not None


def label(nid) -> str:
    """표·로그에 쓰는 이름 — 일감 번호는 `#123`, 예정 키는 그대로 `P1`."""
    return nid if isinstance(nid, str) else f"#{nid}"


def id_key(nid) -> tuple:
    """정렬 열쇠 — 번호 노드 먼저(번호순), 그다음 예정 노드(키 숫자순), 그다음 안개 키. int·str 이 섞여도 된다."""
    if isinstance(nid, str):
        m = PLANNED_RE.fullmatch(nid)
        if m:
            return (1, int(m.group(1)), nid)
        f = FOG_KEY_RE.fullmatch(nid)
        return (2, int(f.group(1)) if f else 0, nid)
    return (0, nid, "")




@dataclass
class MapNode:
    """노드 표 한 줄. `parent` 가 None 이면 Root, `GOAL`(「목적지」)이면 골 쪽 나무의 끝(`#1091`),
    `owner` 가 "" 이면 담당 없음(—). `deps` 에는 노드 id 외에 안개 키 「F<n>」가 올 수 있다(`#1091`)."""
    id: int | str                     # 일감 번호(int) 또는 예정 키("P<n>", `#1036`)
    title: str
    type: str
    parent: int | str | None
    state: str
    deps: list[int | str] = field(default_factory=list)
    owner: str = ""
    summary: str = ""


@dataclass
class Pending:
    """`#1096` 영향 판정 대기 한 줄 — 다시 볼지 판정할 완료 노드, 그 계기, 후보가 된 까닭."""
    node: int | str
    trigger: str
    why: str


@dataclass
class MapBlock:
    """지도 영역 전체."""
    destination: str
    diagram: str
    nodes: list[MapNode] = field(default_factory=list)
    fog: list[str] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)
    pending: list[Pending] = field(default_factory=list)
    halt: str = ""                                            # `#1350` 정지 사유("" = 진행 중)
    restart: list[int | str] = field(default_factory=list)    # `#1350` 재시작 ③ 대상 이전 노드
    rollback: list[str] = field(default_factory=list)         # `#1350` 「#N — 날짜 · 요지」 줄(상태는 완료 그대로)

    def node(self, node_id) -> MapNode | None:
        return next((n for n in self.nodes if n.id == node_id), None)


@dataclass
class NodeMarker:
    """노드 일감 본문의 표지 — 어느 Root 의 어떤 타입 노드인가."""
    root: int
    type: str


# ── 영역 찾기 ──────────────────────────────────────────────────────────────

def _region(body: str) -> tuple[int, int, int, int] | None:
    """(시작 태그 시작, 영역 안 시작, 영역 안 끝, 끝 태그 끝). 태그가 없으면 None."""
    begins = list(BEGIN_RE.finditer(body))
    ends = [m.start() for m in re.finditer(re.escape(END_TAG), body)]
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1:
        raise MapError(f"지도 태그가 한 쌍이 아니다 — 시작 {len(begins)}개 · 끝 {len(ends)}개")
    begin = begins[0]
    if ends[0] < begin.end():
        raise MapError("지도 끝 태그가 시작 태그보다 앞에 있다")
    if int(begin.group(1)) != FORMAT_VERSION:
        raise MapError(f"모르는 지도 형식 v={begin.group(1)} (이 코드는 v{FORMAT_VERSION})")
    return begin.start(), begin.end(), ends[0], ends[0] + len(END_TAG)


# ── 칸 · 값 ───────────────────────────────────────────────────────────────

def _cells(line: str) -> list[str]:
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")) or len(s) < 2:
        raise MapError(f"표 줄이 아니다: {s[:80]!r}")
    return [p.strip() for p in s[1:-1].split("|")]


def _node_id(text: str, what: str, *, fog: bool = False) -> int | str:
    m = _ID_RE.fullmatch(text)
    if m:
        return int(m.group(1))
    if PLANNED_RE.fullmatch(text):
        return text
    if fog and FOG_KEY_RE.fullmatch(text):
        return text
    raise MapError(f"{what} 는 #<숫자> 또는 예정 키 P<숫자>{' 또는 안개 키 F<숫자>' if fog else ''} 다: {text!r}")


def _deps(text: str, nid) -> list:
    if text == NO_DEPS:
        return []
    out: list = []
    for part in text.split(DEP_SEP):
        d = _node_id(part.strip(), f"{label(nid)} 선행", fog=True)
        if d == nid:
            raise MapError(f"{label(nid)}: 자기 자신을 선행으로 둘 수 없다")
        if d in out:
            raise MapError(f"{label(nid)}: 선행이 겹친다 {label(d)}")
        out.append(d)
    return out


def _check_node(n: MapNode) -> None:
    """한 노드의 값 판정(표 전체를 보는 판정은 `_check_tree`)."""
    if isinstance(n.id, str):
        if not is_planned(n.id):
            raise MapError(f"노드 id 는 음이 아닌 정수 또는 예정 키 P<숫자> 다: {n.id!r}")
    elif not isinstance(n.id, int) or isinstance(n.id, bool) or n.id < 0:
        raise MapError(f"노드 id 는 음이 아닌 정수 또는 예정 키 P<숫자> 다: {n.id!r}")
    def _ok(ref) -> bool:
        return is_planned(ref) or (isinstance(ref, int) and not isinstance(ref, bool) and ref >= 0)
    if n.parent is not None and n.parent != GOAL and not _ok(n.parent):
        raise MapError(f"{label(n.id)}: 부모는 Root·{GOAL}·#<숫자>·P<숫자> 다: {n.parent!r}")
    for ref in n.deps:
        if not (_ok(ref) or is_fog_key(ref)):
            raise MapError(f"{label(n.id)}: 선행은 #<숫자>·P<숫자>·F<숫자> 다: {ref!r}")
    if not n.title.strip():
        raise MapError(f"{label(n.id)}: 제목이 비었다")
    if n.type not in NODE_TYPES:
        raise MapError(f"{label(n.id)}: 모르는 타입 {n.type!r} (허용 {', '.join(NODE_TYPES)})")
    if n.state not in STATES:
        raise MapError(f"{label(n.id)}: 모르는 상태 {n.state!r} (허용 {', '.join(STATES)})")
    if n.parent is not None and n.parent == n.id:
        raise MapError(f"{label(n.id)}: 자기 자신을 부모로 둘 수 없다")
    if n.id in n.deps:
        raise MapError(f"{label(n.id)}: 자기 자신을 선행으로 둘 수 없다")
    if len(set(n.deps)) != len(n.deps):
        raise MapError(f"{label(n.id)}: 선행이 겹친다")


def _check_tree(nodes: list[MapNode]) -> None:
    """id 중복 · 표 밖 부모/선행 · 부모 순환을 거절한다."""
    seen: set[int] = set()
    for n in nodes:
        if n.id in seen:
            raise MapError(f"노드 id 가 겹친다: {label(n.id)}")
        seen.add(n.id)
    by_id = {n.id: n for n in nodes}
    for n in nodes:
        if n.parent is not None and n.parent != GOAL and n.parent not in by_id:
            raise MapError(f"{label(n.id)}: 부모 {label(n.parent)} 가 표에 없다 (표 밖 부모는 Root·{GOAL} 만)")
        missing = [d for d in n.deps if d not in by_id and not is_fog_key(d)]
        if missing:
            raise MapError(f"{label(n.id)}: 없는 선행 " + ", ".join(label(d) for d in missing))
    for n in nodes:
        walked = {n.id}
        cur = n
        while cur.parent is not None and cur.parent != GOAL:
            if cur.parent in walked:
                raise MapError(f"{label(n.id)}: 부모 사슬이 순환한다 — Root 에 닿지 않는다")
            walked.add(cur.parent)
            cur = by_id[cur.parent]


# ── 절 나누기 ─────────────────────────────────────────────────────────────

def _trim(lines: list[str]) -> list[str]:
    """앞뒤 빈 줄(공백뿐인 줄 포함)만 걷는다."""
    a, b = 0, len(lines)
    while a < b and not lines[a].strip():
        a += 1
    while b > a and not lines[b - 1].strip():
        b -= 1
    return lines[a:b]


def _sections(inner: str) -> dict[str, list[str]]:
    lines = inner.splitlines()
    heads = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    if any(ln.strip() for ln in lines[:heads[0] if heads else len(lines)]):
        raise MapError("지도 영역에 첫 제목(## 목적지) 앞 글이 있다")
    names = [lines[i][3:].strip() for i in heads]
    extra = names[len(SECTIONS):]
    if (tuple(names[:len(SECTIONS)]) != SECTIONS
            or [x for x in OPTIONAL if x in extra] != extra):
        raise MapError(f"지도 절 제목이 다르다: {names} (필요 {list(SECTIONS)}, 끝에 선택 {list(OPTIONAL)} 순서)")
    out: dict[str, list[str]] = {}
    for k, i in enumerate(heads):
        stop = heads[k + 1] if k + 1 < len(heads) else len(lines)
        out[names[k]] = _trim(lines[i + 1:stop])
    return out


def _bullets(lines: list[str], what: str) -> list[str]:
    out = []
    for ln in lines:
        if not ln.strip():
            continue
        if not ln.startswith("- "):
            raise MapError(f"{what} 절은 '- ' 목록만 쓴다: {ln.strip()[:80]!r}")
        item = ln[2:].strip()
        if not item:
            raise MapError(f"{what} 절에 빈 항목이 있다")
        out.append(item)
    return out


def _parse_nodes(lines: list[str]) -> list[MapNode]:
    rows = [ln for ln in lines if ln.strip()]
    if len(rows) < 2:
        raise MapError("노드 표에 머리줄과 구분줄이 없다")
    if tuple(_cells(rows[0])) != COLUMNS:
        raise MapError(f"노드 표 머리줄이 다르다: {_cells(rows[0])}")
    sep = _cells(rows[1])
    if len(sep) != len(COLUMNS) or not all(re.fullmatch(r":?-{3,}:?", c) for c in sep):
        raise MapError("노드 표 구분줄이 아니다")
    nodes: list[MapNode] = []
    for ln in rows[2:]:
        c = _cells(ln)
        if len(c) != len(COLUMNS):
            raise MapError(f"칸 수가 {len(c)}개다 (필요 {len(COLUMNS)}): {ln.strip()[:80]!r}")
        nid_s, title, typ, parent_s, state, deps_s, owner, summary = c
        nid = _node_id(nid_s, "노드")
        parent = None if parent_s == ROOT else GOAL if parent_s == GOAL else _node_id(parent_s, f"{label(nid)} 부모")
        n = MapNode(nid, title, typ, parent, state, _deps(deps_s, nid),
                    "" if owner == NO_DEPS else owner, summary)
        if not owner:
            raise MapError(f"{label(nid)}: 담당 칸이 비었다 — 없으면 {NO_DEPS}")
        _check_node(n)
        nodes.append(n)
    _check_tree(nodes)
    return nodes


# ── 읽기 ──────────────────────────────────────────────────────────────────

def parse(body: str) -> MapBlock | None:
    """본문에서 지도를 읽는다. 영역이 없으면 None, 형식이 어긋나면 `MapError`."""
    body = body or ""
    r = _region(body)
    if r is None:
        return None
    sec = _sections(body[r[1]:r[2]])
    destination = "\n".join(sec["목적지"])
    if not destination.strip():
        raise MapError("목적지가 비었다")
    nodes = _parse_nodes(sec["노드"])
    fog = _bullets(sec["안개"], "안개")
    _check_fog_refs(nodes, fog)
    pending = [_pending_line(x) for x in _bullets(sec.get(PENDING, []), PENDING)]
    if PENDING in sec and not pending:
        raise MapError(f"{PENDING} 절이 비었다 — 대기가 없으면 절을 쓰지 않는다")
    _check_pending(nodes, pending)
    halt = _bullets(sec.get(HALT, []), HALT)
    if HALT in sec and len(halt) != 1:
        raise MapError(f"{HALT} 절은 사유 한 줄이다 — 진행 중이면 절을 쓰지 않는다")
    restart = [_node_id(x, RESTART) for x in _bullets(sec.get(RESTART, []), RESTART)]
    if RESTART in sec and not restart:
        raise MapError(f"{RESTART} 절이 비었다 — 대상이 없으면 절을 쓰지 않는다")
    _check_restart(nodes, restart)
    rollback = _bullets(sec.get(ROLLBACK, []), ROLLBACK)
    if ROLLBACK in sec and not rollback:
        raise MapError(f"{ROLLBACK} 절이 비었다 — 롤백한 노드가 없으면 절을 쓰지 않는다")
    _check_rollback(nodes, rollback)
    return MapBlock(
        destination=destination,
        diagram="\n".join(sec["다이어그램"]),
        nodes=nodes,
        fog=fog,
        out_of_scope=_bullets(sec["범위 밖"], "범위 밖"),
        pending=pending,
        halt=halt[0] if halt else "",
        restart=restart,
        rollback=rollback,
    )


def rollback_text(node_id, date: str, gist: str) -> str:
    """`#1350` 롤백됨 절 한 줄 「#N — YYYY-MM-DD · 요지」."""
    return f"{label(node_id)} — {date} · {' '.join(str(gist).split())}"


def rollback_node(line: str):
    """롤백됨 줄의 노드 id."""
    m = ROLLBACK_RE.fullmatch(line)
    if not m:
        raise MapError(f"{ROLLBACK} 줄은 「#N — YYYY-MM-DD · 요지」다: {line[:80]!r}")
    return _node_id(m.group(1), ROLLBACK)


def _check_rollback(nodes: list[MapNode], rollback: list) -> None:
    """`#1350` — 롤백됨 줄은 형식이 맞고 표 안 노드다. 같은 줄은 한 번."""
    ids = {n.id for n in nodes}
    if len(set(rollback)) != len(rollback):
        raise MapError(f"{ROLLBACK}: 같은 줄이 겹친다")
    gone = [label(x) for x in (rollback_node(r) for r in rollback) if x not in ids]
    if gone:
        raise MapError(f"{ROLLBACK}: 표에 없는 노드 " + ", ".join(gone))


def _check_restart(nodes: list[MapNode], restart: list) -> None:
    """`#1350` — 재시작 대상은 표 안 노드이고 한 번만."""
    ids = {n.id for n in nodes}
    if len(set(restart)) != len(restart):
        raise MapError(f"{RESTART}: 같은 노드가 겹친다")
    gone = [label(x) for x in restart if x not in ids]
    if gone:
        raise MapError(f"{RESTART}: 표에 없는 노드 " + ", ".join(gone))


def _pending_line(item: str) -> Pending:
    """`#1096` 「#N ← 계기 — 까닭」 한 줄을 읽는다."""
    form = f"{PENDING} 줄은 「#N{PENDING_ARROW}계기{PENDING_SEP}까닭」이다: {item[:80]!r}"
    if PENDING_ARROW not in item:
        raise MapError(form)
    head, rest = item.split(PENDING_ARROW, 1)
    if PENDING_SEP not in rest:                        # #1306 E — 구분자는 화살표 뒤에 있어야 한다
        raise MapError(form)
    trigger, why = rest.rsplit(PENDING_SEP, 1)
    if not trigger.strip() or not why.strip():
        raise MapError(f"{PENDING} 줄의 계기·까닭이 비었다: {item[:80]!r}")
    return Pending(_node_id(head.strip(), PENDING), trigger.strip(), why.strip())


def pending_text(p: Pending) -> str:
    """`#1096` 영향 판정 대기 줄의 글(앞의 '- ' 없이)."""
    return f"{label(p.node)}{PENDING_ARROW}{p.trigger}{PENDING_SEP}{p.why}"


def _check_pending(nodes: list[MapNode], pending: list[Pending]) -> None:
    """`#1096` — 대기 줄은 표 안 노드를 가리키고, 같은 (노드·계기) 줄은 한 번만."""
    ids = {n.id for n in nodes}
    seen = set()
    for p in pending:
        if p.node not in ids:
            raise MapError(f"{PENDING}: 표에 없는 노드 {label(p.node)}")
        if (p.node, p.trigger) in seen:
            raise MapError(f"{PENDING}: 같은 줄이 겹친다 {pending_text(p)}")
        seen.add((p.node, p.trigger))


def _check_fog_refs(nodes: list[MapNode], fog: list[str]) -> None:
    """`#1091` — 선행의 안개 키는 지금 안개 절에 있어야 한다(걷힌 안개를 가리키면 거절). 안개 키 중복도 거절."""
    keys = fog_keys(fog)
    for n in nodes:
        gone = [d for d in n.deps if is_fog_key(d) and d not in keys]
        if gone:
            raise MapError(f"{label(n.id)}: 안개에 없는 선행 키 " + ", ".join(gone))


def exists(body: str) -> bool:
    """지도 영역이 있는가. 깨진 영역은 `MapError`."""
    return parse(body) is not None


# ── 쓰기 ──────────────────────────────────────────────────────────────────

def _cell(text: str, what: str) -> str:
    if "|" in text:
        raise MapError(f"{what}: 칸에 '|' 를 넣을 수 없다: {text[:80]!r}")
    if "\n" in text or "\r" in text:
        raise MapError(f"{what}: 칸에 줄바꿈을 넣을 수 없다: {text[:80]!r}")
    if text != text.strip():
        raise MapError(f"{what}: 칸 앞뒤 공백은 왕복되지 않는다: {text[:80]!r}")
    return text


def _text(text: str, what: str, *, required: bool) -> str:
    if "\r" in text:
        raise MapError(f"{what}: CR 을 넣을 수 없다 — 줄바꿈은 LF 로 준다")
    if BEGIN_RE.search(text) or END_TAG in text or NODE_PREFIX_RE.search(text):
        raise MapError(f"{what}: 지도·노드 표지를 넣을 수 없다")
    lines = text.split("\n")
    if any(ln.startswith("## ") for ln in lines):
        raise MapError(f"{what}: '## ' 로 시작하는 줄은 절 제목으로 읽힌다")
    if text and _trim(lines) != lines:
        raise MapError(f"{what}: 앞뒤 빈 줄은 왕복되지 않는다")
    if required and not text.strip():
        raise MapError(f"{what}: 비었다")
    return text


def _item(text: str, what: str) -> str:
    if not text.strip() or text != text.strip() or "\n" in text or "\r" in text:
        raise MapError(f"{what}: 항목은 앞뒤 공백 없는 한 줄이다: {text[:80]!r}")
    if BEGIN_RE.search(text) or END_TAG in text or NODE_PREFIX_RE.search(text):
        raise MapError(f"{what}: 지도·노드 표지를 넣을 수 없다")
    return text


def render(block: MapBlock) -> str:
    """태그를 포함한 영역 글(LF). 읽기와 같은 규칙으로 판정해 어긋나면 `MapError`."""
    dest = _text(block.destination, "목적지", required=True)
    diagram = _text(block.diagram, "다이어그램", required=False)
    for n in block.nodes:
        _check_node(n)
        if n.owner == NO_DEPS:
            raise MapError(f"{label(n.id)}: 담당 {NO_DEPS!r} 는 '담당 없음' 과 겹친다 — 없으면 \"\"")
    _check_tree(block.nodes)
    rows = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for n in block.nodes:
        cells = (label(n.id), _cell(n.title, f"{label(n.id)} 제목"), n.type,
                 ROOT if n.parent is None else label(n.parent), n.state,
                 DEP_SEP.join(label(d) for d in n.deps) if n.deps else NO_DEPS,
                 _cell(n.owner, f"{label(n.id)} 담당") or NO_DEPS,
                 _cell(n.summary, f"{label(n.id)} 요약"))
        rows.append("|" + "".join(f" {x} |" if x else " |" for x in cells))
    fog_lines = keyed_fog([_item(x, "안개") for x in block.fog])
    _check_fog_refs(block.nodes, fog_lines)
    fog = ["- " + x for x in fog_lines]
    oos = ["- " + _item(x, "범위 밖") for x in block.out_of_scope]
    _check_pending(block.nodes, block.pending)
    for p in block.pending:
        if not p.trigger or not p.why:            # `#1301` R854-2·R861-2 — parse 와 같은 규칙: 쓴 것이 읽혀야 한다
            raise MapError(f"{PENDING} 줄의 계기·까닭이 비었다: {p}")
        if p.trigger != p.trigger.strip() or p.why != p.why.strip() or PENDING_SEP in p.why:
            raise MapError(f"{PENDING}: 계기·까닭은 앞뒤 공백·'{PENDING_SEP.strip()}' 없이 쓴다: {p}")
    pend = ["- " + _item(pending_text(p), PENDING) for p in block.pending]
    halt = ["- " + _item(block.halt, HALT)] if block.halt else []
    _check_restart(block.nodes, block.restart)
    restart = ["- " + label(x) for x in block.restart]
    _check_rollback(block.nodes, block.rollback)
    rollback = ["- " + _item(x, ROLLBACK) for x in block.rollback]

    parts = [f"<!-- ax:map:begin v={FORMAT_VERSION} -->"]
    sections = [(SECTIONS[0], [dest]), (SECTIONS[1], [diagram] if diagram else []),
                (SECTIONS[2], rows), (SECTIONS[3], fog), (SECTIONS[4], oos)]
    for name, body in ((HALT, halt), (RESTART, restart), (PENDING, pend), (ROLLBACK, rollback)):
        if body:
            sections.append((name, body))
    for name, body in sections:
        if len(parts) > 1:
            parts.append("")
        parts.append(f"## {name}")
        parts.extend(body)
    parts.append(END_TAG)
    return "\n".join(parts)


def put(body: str, block: MapBlock) -> str:
    """영역이 있으면 통째로 바꾸고, 없으면 본문 끝에 빈 줄 하나를 두고 붙인다. 영역 밖은 바이트 그대로."""
    body = body or ""
    nl = "\r\n" if "\r\n" in body else "\n"
    text = render(block).replace("\n", nl)
    r = _region(body)
    if r is not None:
        return body[:r[0]] + text + body[r[3]:]
    base = body.rstrip("\r\n")
    return (base + nl + nl if base else "") + text + nl


# ── 노드 표지 ─────────────────────────────────────────────────────────────

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_TICKS_RE = re.compile(r"`+")


def _blank(chars: list[str], start: int, end: int) -> None:
    for i in range(start, end):
        if chars[i] not in "\r\n":
            chars[i] = " "


def _mask_quotes(body: str) -> str:
    """인용 구간(펜스 코드 블록·코드 스팬)을 같은 길이 공백으로 가린 사본 — 줄바꿈과 위치는 원문 그대로 (`#1027`).

    표지는 `put_node` 가 줄 하나를 차지하게 붙이는 기계용 표시다. 사람이 설명하려고 백틱이나 ``` 안에 적은
    표지 문자열은 표지가 아니다 — 그 밖의 깨진 표지는 지금처럼 거절한다. 펜스는 같은 문자로 같거나 긴 줄에서
    닫히고, 닫히지 않으면 본문 끝까지다. 코드 스팬은 같은 길이의 백틱 줄이 닫으며, 짝이 없으면 글자 그대로다.
    """
    chars = list(body)
    pos, fence = 0, None
    lines = body.splitlines(keepends=True)
    prose: list[tuple[int, int]] = []           # 펜스 밖 구간 — 코드 스팬은 여기서만 찾는다
    run_start = 0
    for line in lines:
        m = _FENCE_RE.match(line)
        if fence is None and m:
            prose.append((run_start, pos))
            fence = m.group(1)
            _blank(chars, pos, pos + len(line))
        elif fence is not None:
            _blank(chars, pos, pos + len(line))
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) \
                    and not line[m.end():].strip():
                fence = None
                run_start = pos + len(line)
        pos += len(line)
    if fence is None:
        prose.append((run_start, len(body)))
    for start, end in prose:
        i = start
        while True:
            m = _TICKS_RE.search(body, i, end)
            if not m:
                break
            n = len(m.group(0))
            close = next((c for c in _TICKS_RE.finditer(body, m.end(), end) if len(c.group(0)) == n), None)
            if close is None:
                i = m.end()
                continue
            _blank(chars, m.start(), close.end())
            i = close.end()
    return "".join(chars)


def _marker_span(body: str) -> tuple[int, int, NodeMarker] | None:
    """(줄 안 표지 시작, 표지 끝, 표지). 없으면 None. 둘 이상이거나 값이 어긋나면 `MapError`.

    인용(코드 스팬·펜스 코드 블록) 안의 표지 문자열은 세지 않는다 (`#1027`) — 가린 사본에서 찾고, 위치가
    원문과 같으므로 판독·교체는 원문으로 한다."""
    hits = list(NODE_PREFIX_RE.finditer(_mask_quotes(body)))
    if not hits:
        return None
    if len(hits) != 1:
        raise MapError(f"노드 표지가 {len(hits)}개다 — 하나만 둔다")
    m = NODE_RE.match(body, hits[0].start())
    if not m:
        raise MapError("노드 표지 형식이 아니다 — <!-- ax:node v=1 root=<숫자> type=<타입> -->")
    line_start = body.rfind("\n", 0, m.start()) + 1
    line_end = body.find("\n", m.end())
    line_end = len(body) if line_end == -1 else line_end
    if body[line_start:m.start()].strip() or body[m.end():line_end].strip():
        raise MapError("노드 표지는 한 줄을 혼자 차지해야 한다")
    if int(m.group(1)) != NODE_VERSION:
        raise MapError(f"모르는 노드 표지 형식 v={m.group(1)} (이 코드는 v{NODE_VERSION})")
    if not m.group(2).isdigit():
        raise MapError(f"노드 표지 root 는 숫자다: {m.group(2)!r}")
    if m.group(3) not in NODE_TYPES:
        raise MapError(f"노드 표지의 모르는 타입 {m.group(3)!r} (허용 {', '.join(NODE_TYPES)})")
    return m.start(), m.end(), NodeMarker(int(m.group(2)), m.group(3))


def _marker_text(marker: NodeMarker) -> str:
    if not isinstance(marker.root, int) or isinstance(marker.root, bool) or marker.root < 0:
        raise MapError(f"노드 표지 root 는 음이 아닌 정수다: {marker.root!r}")
    if marker.type not in NODE_TYPES:
        raise MapError(f"노드 표지의 모르는 타입 {marker.type!r} (허용 {', '.join(NODE_TYPES)})")
    return f"<!-- ax:node v={NODE_VERSION} root={marker.root} type={marker.type} -->"


BASIS_LINE_RE = re.compile(r"^근거\(basis\): (\S.*?) — 답하는 질문: (\S.*)$", re.M)


def basis_line(material: str, question: str) -> str:
    """`#1096` 노드 일감 본문의 근거 줄 — 선점 때 등록 제안의 basis 를 남긴다(골 변경 때 basis 의존 노드 추적)."""
    line = f"근거(basis): {material} — 답하는 질문: {question}"
    if "\n" in line or "\r" in line or not BASIS_LINE_RE.fullmatch(line):
        raise MapError(f"근거 줄은 한 줄이다: {line[:80]!r}")
    return line


def parse_basis(body: str) -> dict | None:
    """`#1096` 노드 일감 본문의 근거 줄 → {material, question}. 없으면 None."""
    m = BASIS_LINE_RE.search((body or "").replace("\r\n", "\n"))
    return {"material": m.group(1), "question": m.group(2)} if m else None


def parse_node(body: str) -> NodeMarker | None:
    """노드 일감 본문의 표지. 없으면 None, 둘 이상이거나 값이 어긋나면 `MapError`."""
    span = _marker_span(body or "")
    return None if span is None else span[2]


def put_node(body: str, marker: NodeMarker) -> str:
    """표지를 바꾸거나 본문 끝에 붙인다. 표지 밖 바이트는 그대로, 새 줄은 본문의 줄바꿈 방식."""
    body = body or ""
    text = _marker_text(marker)
    span = _marker_span(body)
    if span is not None:
        return body[:span[0]] + text + body[span[1]:]
    nl = "\r\n" if "\r\n" in body else "\n"
    base = body.rstrip("\r\n")
    return (base + nl + nl if base else "") + text + nl
