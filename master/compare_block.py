"""웨이파인더 골 재지정 뒤 **이전 작업 대조** 영역과 **이전 골 기준** 절 (`#1350`).

골을 재지정하면 이전 노드는 그 일감에서 먼저 옛 작업을 새 골과 대조한다. 결과는 노드 일감 본문의 한 영역에 남는다:

    <!-- ax:compare:begin v=1 goal=<새 골 해시 8자> -->
    | 대상 | 판정 | 근거 |
    |---|---|---|
    | 완료 조건 K1 — 프로필 YAML areas | 필요 없음 | 새 골은 일감 스펙에서 성격을 받는다 |
    | master/profile.py character 검증 | 다름 | db6b12d — 경로 단위 |
    <!-- ax:compare:end -->

- 판정은 셋 — 맞음 · 다름(새 골에 맞게 고칠 것) · 필요 없음(되돌릴 것). 근거는 빈칸만 아니면 된다 — 판정이
  옳은지는 사람 몫이다(코드는 형식과 갈래만 강제한다).
- `goal` 표지는 그 대조가 어느 골 기준인지다. 다른 골로 다시 대조하면 옛 영역은 「이전 골 기준」 절로 옮긴다.

**이전 골 기준 절** — 대조 결과로 그 노드에서 새 인터뷰를 하게 되면, 옛 스펙·플랜·판정표 영역을 본문 끝의
「## 이전 골 기준 (골 재지정 YYYY-MM-DD)」 절로 **글자 그대로** 옮긴다. 표지만 `ax:prev-<종류>` 로 바꿔 지금 영역
파서가 읽지 않게 한다. 여러 번이면 절이 쌓인다. 옮긴 뒤 원문과 바이트 대조해 다르면 `CompareError` — 쓰지 않는다.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

FORMAT_VERSION = 1
BEGIN_RE = re.compile(r"<!-- ax:compare:begin v=(\d+) goal=([0-9a-f]{8}) -->")
END_TAG = "<!-- ax:compare:end -->"
COLUMNS = ("대상", "판정", "근거")
SAME, DIFFERENT, UNNEEDED = "맞음", "다름", "필요 없음"
VERDICTS = (SAME, DIFFERENT, UNNEEDED)
HEADING = "## 이전 작업 대조 (골 재지정)"
PREV_HEADING = "## 이전 골 기준 (골 재지정 {date})"
# 옮길 영역 — (종류, 시작 표지 정규식, 끝 표지, 앞 제목 줄). 제목 줄은 표지 바로 앞에 있을 때만 함께 옮긴다.
_KINDS = (
    ("spec", re.compile(r"<!-- ax:spec:begin v=\d+ -->"), "<!-- ax:spec:end -->", "## 확정 스펙 (착수 전 인터뷰)"),
    ("plan", re.compile(r"<!-- ax:plan:begin v=\d+(?: [a-z_]+=[^\s>]+)* -->"), "<!-- ax:plan:end -->", "## 플랜"),
    ("verdict", re.compile(r"<!-- ax:verdict:begin v=\d+ -->"), "<!-- ax:verdict:end -->",
     "## 판정표 (골 기준 상태 체크)"),
    ("compare", BEGIN_RE, END_TAG, HEADING),
)


class CompareError(ValueError):
    """대조 영역·이전 기준 절 형식이 어긋났다 — 사유 문장을 담는다."""


@dataclass(frozen=True)
class Row:
    target: str
    verdict: str
    evidence: str


def goal_key(destination: str) -> str:
    """골 문장의 짧은 해시(8자) — 대조가 어느 골 기준인지 표지에 남긴다."""
    return hashlib.sha256((destination or "").strip().encode("utf-8")).hexdigest()[:8]


def _cells(line: str) -> list[str]:
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")) or len(s) < 2:
        raise CompareError(f"표 줄이 아니다: {s[:80]!r}")
    return [p.strip() for p in s[1:-1].split("|")]


def _span(body: str) -> tuple[re.Match, int] | None:
    begins = list(BEGIN_RE.finditer(body))
    ends = [m.start() for m in re.finditer(re.escape(END_TAG), body)]
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1:
        raise CompareError(f"대조 영역 태그가 한 쌍이 아니다 — 시작 {len(begins)}개 · 끝 {len(ends)}개")
    if ends[0] < begins[0].end():
        raise CompareError("대조 영역 끝 태그가 시작 태그보다 앞에 있다")
    if int(begins[0].group(1)) != FORMAT_VERSION:
        raise CompareError(f"모르는 대조 영역 형식 v={begins[0].group(1)} (이 코드는 v{FORMAT_VERSION})")
    return begins[0], ends[0]


def goal_of(body: str) -> str | None:
    """본문 대조 영역의 골 표지. 영역이 없으면 None."""
    s = _span(body or "")
    return s[0].group(2) if s else None


def parse(body: str) -> list[Row] | None:
    """본문의 대조 행. 영역이 없으면 None, 형식이 어긋나면 `CompareError`. 행이 없어도 거절한다."""
    s = _span(body or "")
    if s is None:
        return None
    b, end = s
    rows = [ln for ln in body[b.end():end].splitlines() if ln.strip()]
    if len(rows) < 2:
        raise CompareError("대조 영역에 머리줄과 구분줄이 없다")
    if tuple(_cells(rows[0])) != COLUMNS:
        raise CompareError(f"대조 영역 머리줄이 다르다: {_cells(rows[0])} (필요 {list(COLUMNS)})")
    sep = _cells(rows[1])
    if len(sep) != len(COLUMNS) or not all(re.fullmatch(r":?-{3,}:?", c) for c in sep):
        raise CompareError("대조 영역 구분줄이 아니다")
    out: list[Row] = []
    seen: set[str] = set()
    for ln in rows[2:]:
        c = _cells(ln)
        if len(c) != len(COLUMNS):
            raise CompareError(f"칸 수가 {len(c)}개다 (필요 {len(COLUMNS)}): {ln.strip()[:80]!r}")
        target, verdict, evidence = c
        if not target:
            raise CompareError("대상이 빈 줄이 있다")
        if target in seen:
            raise CompareError(f"대상이 겹친다: {target!r}")
        seen.add(target)
        if verdict not in VERDICTS:
            raise CompareError(f"{target}: 모르는 판정 {verdict!r} (허용 {', '.join(VERDICTS)})")
        if not evidence:
            raise CompareError(f"{target}: 근거가 비었다 — 옛 작업의 어디(커밋·파일·완료 조건)를 보고 정했는지 적는다")
        out.append(Row(target, verdict, evidence))
    if not out:
        raise CompareError("대조 영역에 항목이 없다 — 옛 작업에서 새 골과 대조한 대상을 하나 이상 적는다")
    return out


def all_same(rows: list[Row] | None) -> bool:
    """전부 「맞음」인가 — 확인 닫기 관문."""
    return bool(rows) and all(r.verdict == SAME for r in rows)


def has_unneeded(rows: list[Row] | None) -> bool:
    return bool(rows) and any(r.verdict == UNNEEDED for r in rows)


def render(rows: list[Row], goal: str) -> str:
    """대조 영역 글(LF). 같은 규칙으로 판정해 어긋나면 `CompareError`."""
    if not re.fullmatch(r"[0-9a-f]{8}", goal or ""):
        raise CompareError(f"골 표지는 16진 8자다: {goal!r}")
    lines = [f"<!-- ax:compare:begin v={FORMAT_VERSION} goal={goal} -->", "| " + " | ".join(COLUMNS) + " |",
             "|" + "---|" * len(COLUMNS)]
    for r in rows:
        for cell in (r.target, r.verdict, r.evidence):
            if "|" in cell or "\n" in cell:
                raise CompareError(f"칸에 '|'·줄바꿈을 넣을 수 없다: {cell[:80]!r}")
        lines.append(f"| {r.target} | {r.verdict} | {r.evidence} |")
    lines.append(END_TAG)
    text = "\n".join(lines)
    parse(text)
    return text


def put(body: str, rows: list[Row], goal: str, *, date: str) -> str:
    """대조 영역을 만들거나 바꾼다. 영역 밖 글자는 그대로 둔다.

    같은 골 표지의 영역은 통째로 바꾼다. 🔴 다른 골의 영역이 있으면 덮지 않고 먼저 「이전 골 기준」 절로 옮긴다
    (`date` 는 그 절 제목의 날짜). 지금 영역이 깨져 있으면 고쳐 덮지 않고 거절한다.
    """
    body = body or ""
    nl = "\r\n" if "\r\n" in body else "\n"
    text = render(rows, goal).replace("\n", nl)
    old = goal_of(body)                          # 깨졌으면 여기서 거절
    if old is not None and old != goal:
        body = archive(body, date=date, kinds=("compare",))
        old = None
    begin = BEGIN_RE.search(body) if old is not None else None
    if begin is not None:
        end = body.index(END_TAG, begin.end()) + len(END_TAG)
        return body[:begin.start()] + text + body[end:]
    base = body.rstrip("\r\n")
    return (base + nl + nl if base else "") + HEADING + nl + nl + text + nl


def _regions(body: str, kinds) -> list[tuple[str, int, int]]:
    """옮길 영역 (종류, 시작, 끝) — 표지가 한 쌍일 때만. 바로 앞 줄이 그 영역 제목이면 시작을 제목으로 당긴다."""
    nl = "\r\n" if "\r\n" in body else "\n"
    out = []
    for kind, begin_re, end_tag, heading in _KINDS:
        if kind not in kinds:
            continue
        begins = list(begin_re.finditer(body))
        ends = [m.start() for m in re.finditer(re.escape(end_tag), body)]
        if not begins and not ends:
            continue
        if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0].end():
            raise CompareError(f"{kind} 영역 표지가 한 쌍이 아니다 — 옮기지 않는다")
        start, end = begins[0].start(), ends[0] + len(end_tag)
        head = nl + nl
        lead = heading + head
        if body[:start].endswith(lead) and (start - len(lead) == 0 or body[:start - len(lead)].endswith(nl)):
            start -= len(lead)
        out.append((kind, start, end))
    out.sort(key=lambda x: x[1])
    for (_, _, e1), (_, s2, _) in zip(out, out[1:]):
        if s2 < e1:
            raise CompareError("옮길 영역이 겹친다 — 옮기지 않는다")
    return out


def _prev(text: str) -> str:
    return re.sub(r"<!-- ax:(spec|plan|verdict|compare):", r"<!-- ax:prev-\1:", text)


def _unprev(text: str) -> str:
    return re.sub(r"<!-- ax:prev-(spec|plan|verdict|compare):", r"<!-- ax:\1:", text)


def archive(body: str, *, date: str, kinds=("spec", "plan", "verdict")) -> str:
    """🔴 옛 영역을 본문 끝 「이전 골 기준」 절로 글자 그대로 옮긴다 — 표지만 `ax:prev-*`.

    옮길 영역이 없으면 본문을 그대로 돌려준다. 옮긴 뒤 ① 절 안의 글을 표지만 되돌리면 원문 조각과 바이트가 같고
    ② 절을 뺀 본문이 원문에서 그 조각만 뺀 것과 같은지 대조한다 — 다르면 `CompareError`(쓰지 않는다).
    """
    body = body or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        raise CompareError(f"날짜는 YYYY-MM-DD 다: {date!r}")
    regions = _regions(body, kinds)
    if not regions:
        return body
    if re.search(r"<!-- ax:prev-(spec|plan|verdict|compare):", "".join(body[s:e] for _, s, e in regions)):
        raise CompareError("옮길 영역 안에 이미 이전 기준 표지가 있다 — 옮기지 않는다")
    nl = "\r\n" if "\r\n" in body else "\n"
    pieces = [body[s:e] for _, s, e in regions]
    rest, last = [], 0
    for _, s, e in regions:
        rest.append(body[last:s])
        last = e
    rest.append(body[last:])
    kept = "".join(rest)
    kept = re.sub(r"(?:\r?\n){3,}", nl + nl, kept).rstrip("\r\n")
    moved = (nl + nl).join(_prev(p) for p in pieces)
    section = PREV_HEADING.format(date=date) + nl + nl + moved + nl
    out = (kept + nl + nl if kept else "") + section
    # 바이트 대조 — 절 안 조각을 되돌리면 원문 조각, 절을 뺀 나머지는 원문에서 조각을 뺀 것
    tail = out[len(out) - len(section):]
    if not tail.startswith(PREV_HEADING.format(date=date)):
        raise CompareError("이전 기준 절 위치 대조 실패 — 쓰지 않는다")
    back = _unprev(tail[len(PREV_HEADING.format(date=date) + nl + nl):-len(nl)])
    if back != (nl + nl).join(pieces):
        raise CompareError("이전 기준 절 바이트 대조 실패 — 옮긴 글이 원문과 다르다, 쓰지 않는다")
    if re.sub(r"(?:\r?\n){3,}", nl + nl, "".join(rest)).rstrip("\r\n") != out[:len(out) - len(section)].rstrip("\r\n"):
        raise CompareError("이전 기준 절 밖 본문 대조 실패 — 쓰지 않는다")
    for kind, begin_re, end_tag, _ in _KINDS:
        if kind in kinds and (begin_re.search(out) or end_tag in out):
            raise CompareError(f"옮긴 뒤에도 {kind} 영역 표지가 남았다 — 쓰지 않는다")
    return out


def prev_sections(body: str) -> list[str]:
    """본문의 「이전 골 기준」 절 제목들(쌓인 순서)."""
    # 🔴 #1351 — Redmine 본문은 CRLF 다: 줄 끝 \r 을 허용하고 제목에는 싣지 않는다
    return re.findall(r"(?m)^(## 이전 골 기준 \(골 재지정 \d{4}-\d{2}-\d{2}\))\r?$", body or "")
