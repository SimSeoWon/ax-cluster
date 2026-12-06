"""웨이파인더 바닥 쪽 상태 체크의 **판정표** — 노드 일감 본문 안의 한 영역 (`#1091` T3).

바닥 쪽(부모 사슬이 「목적지」에 닿지 않는) 프리필 노드는 골을 기준으로 지금 프로젝트를 판정한다. 기존 코드가
잘못 작성됐을 수 있으므로 「무엇이 있나」 목록이 아니라 항목마다 판정을 남긴다:

    <!-- ax:verdict:begin v=1 -->
    | 대상 | 판정 | 근거 |
    |---|---|---|
    | master/wayfinder.py compute_states | 틀림 | rag:65c38f8292f84b71973feeecc8d1bfd1 |
    | master/map_block.py | 맞음 | 온톨로지:MapBlock |
    <!-- ax:verdict:end -->

- 판정은 셋 — 맞음(그대로 출발점) · 틀림(골과 어긋나 고쳐야 함 → 「현재 문제점 수정」 노드 후보) ·
  모름(안개 후보).
- 근거는 `rag:<request_id>` 또는 `온톨로지:<항목>`(`ontology:` 도 받는다) — RAG·온톨로지로 판정했다는 흔적.
- [중요] **코드는 형식과 근거 유무만 본다** — 판정이 옳은지는 사람·에이전트 몫이다(오탐으로 정상 노드를 막지
  않으려고 좁혔다, 사용자 결정 2026-12-02).
- 형식이 어긋나면 고쳐 읽지 않고 `VerdictError` 로 거절한다. 영역 밖 본문은 보지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

FORMAT_VERSION = 1
BEGIN_RE = re.compile(r"<!-- ax:verdict:begin v=(\d+) -->")
END_TAG = "<!-- ax:verdict:end -->"
COLUMNS = ("대상", "판정", "근거")
RIGHT, WRONG, UNKNOWN = "맞음", "틀림", "모름"
VERDICTS = (RIGHT, WRONG, UNKNOWN)
EVIDENCE_RE = re.compile(r"(rag|온톨로지|ontology):\S.*")


class VerdictError(ValueError):
    """판정표 형식이 어긋났다 — 사유 문장을 담는다."""


@dataclass(frozen=True)
class Verdict:
    target: str
    verdict: str
    evidence: str


def _cells(line: str) -> list[str]:
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")) or len(s) < 2:
        raise VerdictError(f"표 줄이 아니다: {s[:80]!r}")
    return [p.strip() for p in s[1:-1].split("|")]


def parse(body: str) -> list[Verdict] | None:
    """본문의 판정표. 영역이 없으면 None, 형식이 어긋나면 `VerdictError`. 행이 하나도 없어도 거절한다."""
    body = body or ""
    begins = list(BEGIN_RE.finditer(body))
    ends = [m.start() for m in re.finditer(re.escape(END_TAG), body)]
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1:
        raise VerdictError(f"판정표 태그가 한 쌍이 아니다 — 시작 {len(begins)}개 · 끝 {len(ends)}개")
    b = begins[0]
    if ends[0] < b.end():
        raise VerdictError("판정표 끝 태그가 시작 태그보다 앞에 있다")
    if int(b.group(1)) != FORMAT_VERSION:
        raise VerdictError(f"모르는 판정표 형식 v={b.group(1)} (이 코드는 v{FORMAT_VERSION})")
    rows = [ln for ln in body[b.end():ends[0]].splitlines() if ln.strip()]
    if len(rows) < 2:
        raise VerdictError("판정표에 머리줄과 구분줄이 없다")
    if tuple(_cells(rows[0])) != COLUMNS:
        raise VerdictError(f"판정표 머리줄이 다르다: {_cells(rows[0])} (필요 {list(COLUMNS)})")
    sep = _cells(rows[1])
    if len(sep) != len(COLUMNS) or not all(re.fullmatch(r":?-{3,}:?", c) for c in sep):
        raise VerdictError("판정표 구분줄이 아니다")
    out: list[Verdict] = []
    seen: set[str] = set()
    for ln in rows[2:]:
        c = _cells(ln)
        if len(c) != len(COLUMNS):
            raise VerdictError(f"칸 수가 {len(c)}개다 (필요 {len(COLUMNS)}): {ln.strip()[:80]!r}")
        target, verdict, evidence = c
        if not target:
            raise VerdictError("대상이 빈 줄이 있다")
        if target in seen:
            raise VerdictError(f"대상이 겹친다: {target!r}")
        seen.add(target)
        if verdict not in VERDICTS:
            raise VerdictError(f"{target}: 모르는 판정 {verdict!r} (허용 {', '.join(VERDICTS)})")
        if not EVIDENCE_RE.fullmatch(evidence):
            raise VerdictError(f"{target}: 근거는 rag:<request_id> 또는 온톨로지:<항목> 이다: {evidence!r}")
        out.append(Verdict(target, verdict, evidence))
    if not out:
        raise VerdictError("판정표에 항목이 없다 — 골 기준으로 판정한 대상을 하나 이상 적는다")
    return out


def render(items: list[Verdict]) -> str:
    """판정표 글(LF). 같은 규칙으로 판정해 어긋나면 `VerdictError`."""
    lines = [f"<!-- ax:verdict:begin v={FORMAT_VERSION} -->", "| " + " | ".join(COLUMNS) + " |",
             "|" + "---|" * len(COLUMNS)]
    for v in items:
        for cell in (v.target, v.verdict, v.evidence):
            if "|" in cell or "\n" in cell:
                raise VerdictError(f"칸에 '|'·줄바꿈을 넣을 수 없다: {cell[:80]!r}")
        lines.append(f"| {v.target} | {v.verdict} | {v.evidence} |")
    lines.append(END_TAG)
    text = "\n".join(lines)
    parse(text)
    return text


HEADING = "## 판정표 (골 기준 상태 체크)"


def put(body: str, items: list[Verdict]) -> str:
    """`#1174` — 본문의 판정표 영역을 만들거나 통째로 바꾼다. 영역 밖 글자는 그대로 둔다.

    새 표는 `render` 로 검증한다. 지금 본문의 영역이 깨져 있으면(태그 짝·버전 오류 등) 고쳐 덮지 않고
    `VerdictError` 로 거절한다 — 어느 글이 판정표인지 코드가 짐작하지 않는다. 영역이 없으면 본문 끝에 제목과 함께 더한다.
    """
    body = body or ""
    nl = "\r\n" if "\r\n" in body else "\n"
    text = render(items).replace("\n", nl)
    parse(body)                                  # 지금 영역이 깨졌으면 여기서 거절
    begin = BEGIN_RE.search(body)
    if begin is not None:
        end = body.index(END_TAG, begin.end()) + len(END_TAG)
        return body[:begin.start()] + text + body[end:]
    base = body.rstrip("\r\n")
    return (base + nl + nl if base else "") + HEADING + nl + nl + text + nl
