"""`#1357` 위협 모델 2차 판정 공정 — 리뷰 뒤 P0/P1 행에 「기준 밖:」 태그를 코드가 붙인다.

`#1353` 결정표(`review_priority.assess`)는 머리 표지가 있고 판단 근거가 「기준 밖:」으로 시작하는 행을
P3 로 내린다. 그 태그는 리뷰어가 리뷰를 쓰는 중에 붙여야 해서 매 회차 1행씩 빠졌다(#1356 실측 —
프롬프트 규칙만으로 적대적 우회 P1 1·1·1). 이 공정은 리뷰 MD 가 저장된 뒤 따로 돈다:

1. 머리 표지(`<!-- ax:threat-model 값 -->`)가 없거나, 그 위협 모델에 기준 밖 항목이 없으면(`OUTSIDE_BY_THREAT` —
   「적대적」, #1359) 아무것도 하지 않는다(호출 0 · 파일 불변).
2. 결정표가 P0/P1 로 매기는 행만 뽑는다. 없으면 호출 0.
3. 그 행들을 한 번에 묻는다 — 지적이 일어나려면 무엇이 필요한가를 정해진 항목(`ITEMS`) 중 하나로(`#1358`).
4. 코드가 항목으로 안/밖을 정한다 — `INSIDE` 는 그대로, `OUTSIDE` 면 판단 근거 칸을 `기준 밖: 항목 — 근거` 로
   바꿔 같은 파일에 원자적으로 다시 쓴다.

호출 실패·답 형식 위반이면 파일을 바꾸지 않는다 — 리뷰 자체는 성공이다(1차 결과 그대로).
LLM 은 사실 항목 하나만 고른다. 안/밖 판정·행 선택·반영·형식 검증은 이 코드가 한다(#1358 — #1357 의 「안/밖」
직접 판단은 회차마다 갈렸다).
"""
from __future__ import annotations

import re
from pathlib import Path

from . import review_priority as RP

_MARKER = re.compile(r"^<!-- ax:threat-model (.+?) -->$", re.MULTILINE)
_NATURE_LINE = re.compile(r"^\s*[-*]?\s*작업 성격:\s*(.+?)\s*$", re.MULTILINE)
_ANSWER = re.compile(r"^\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*(.*?)\s*$")
# `#1358` — 리뷰어는 「이 문제가 생기려면 무엇이 필요한가」만 고르고, 안/밖은 이 표가 정한다
INSIDE = "흔한 사용"
OUTSIDE = ("드문 철자·연산자 일부러", "환경에 없는 전제", "조작한 입력")
ITEMS = (INSIDE,) + OUTSIDE
# R1150-1 — 기준 밖은 그 위협 모델이 정한 것만(1차 규칙 THREAT_RULE 과 같은 범위). 표에 없거나 비면 2차 판정을
# 건너뛴다 — 「적대적」은 조작한 입력도 막을 대상이라 기준 밖이 없다(#1359 사용자 결정)
OUTSIDE_BY_THREAT = {"실수 방지": OUTSIDE}
_DESC_HEADERS = ("설명", "위반 내용")
_REASON_INDEX = 5 + len(RP.ASSESSMENT_HEADERS) - 1      # 앞 5칸 지적 + 평가 6칸 중 마지막


def _cells(line: str) -> list[str]:
    """표 한 줄을 칸 목록으로 나눈다(바깥 세로줄 제외)."""
    return [c.strip() for c in line.strip().strip("|").split("|")]


def candidates(text: str, threat: str) -> list[tuple[int, list[str], list[str]]]:
    """평가 6열 표에서 결정표가 P0/P1 로 매기는 행(줄 번호, 칸, 그 표의 머리)을 고른다."""
    lines = text.splitlines()
    out, assessed, header = [], False, []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s.startswith("|"):
            assessed = False if not s else assessed
            continue
        cells = _cells(s)
        if cells and cells[0] == "파일":
            assessed, header = cells[5:6] == [RP.ASSESSMENT_HEADERS[0]], cells
            continue
        if not assessed or len(cells) <= _REASON_INDEX or any("---" in c for c in cells[:2]):
            continue
        if RP.assess(cells[5:], "", threat=threat).get("priority") in ("P0", "P1"):
            out.append((i, cells, header))
    return out


def _line(cells: list[str], header: list[str]) -> str:
    """라인 칸 값 — 표마다 라인 칸 자리가 달라 머리에서 찾는다."""
    k = header.index("라인") if "라인" in header else 3
    return cells[k] if k < len(cells) else ""


def _where(cells: list[str], header: list[str]) -> str:
    """로그용 「파일:라인」."""
    return f"{cells[0]}:{_line(cells, header)}"


def _desc(cells: list[str], header: list[str]) -> str:
    """지적 설명 칸 — 안전성 표는 「설명」, 컨벤션 표는 「위반 내용」."""
    for h in _DESC_HEADERS:
        if h in header and header.index(h) < len(cells):
            return cells[header.index(h)]
    return cells[2] if len(cells) > 2 else ""


def build_prompt(threat: str, nature: str, rows: list[tuple[list[str], list[str]]]) -> str:
    """P0/P1 행 묶음(칸, 머리)에 「발생에 필요한 조건」 한 항목만 묻는 프롬프트.

    `#1358` — 안/밖 판정은 묻지 않는다(코드가 항목으로 정한다). 1차 판단 근거는 싣지 않는다 — 판단을 끌지 않게
    파일·라인·설명만 보낸다.
    """
    items = "\n".join(
        f"{n}. 파일: {c[0]} · 라인: {_line(c, head)} · 설명: {_desc(c, head)}"
        for n, (c, head) in enumerate(rows, 1))
    return (
        "아래는 자동 코드 리뷰가 높은 우선순위로 매긴 지적들이다. 각 지적이 실제로 일어나려면 무엇이 필요한지를 "
        "아래 항목 중 정확히 하나로 고른다. 안전한지·고칠지는 판정하지 않는다.\n\n"
        f"- 위협 모델: {threat}\n"
        + (f"- 작업 성격: {nature}\n" if nature else "")
        + "\n항목:\n"
        f"- {INSIDE}: 사람이 평소 쓰는 명령·입력 형태에서 실수로도 일어난다\n"
        f"- {OUTSIDE[0]}: 거의 쓰지 않는 철자·연산자·옵션 조합을 일부러 골라야 일어난다\n"
        f"- {OUTSIDE[1]}: 지금 환경에 없는 파일·링크·권한·설정이 먼저 있어야 일어난다\n"
        f"- {OUTSIDE[2]}: 보호를 피하려고 일부러 꾸민 입력이 있어야 일어난다\n\n"
        f"지적 목록:\n{items}\n\n"
        "답 형식 — 지적마다 정확히 한 줄, 다른 글은 쓰지 않는다:\n"
        "<번호> | <항목 이름 그대로> | <그 항목을 고른 근거 한 줄>\n")


def parse_answer(answer: str, count: int, outside: tuple = OUTSIDE) -> dict[int, str] | None:
    """답을 {번호: 「항목 — 근거」} 로 읽는다(밖 항목만). 번호 누락·중복·모르는 항목·빈 근거면 None(형식 위반)."""
    seen: dict[int, tuple[str, str]] = {}
    for ln in (answer or "").splitlines():
        m = _ANSWER.match(ln)
        if not m:
            continue
        n = int(m.group(1))
        if n in seen or not 1 <= n <= count:
            return None
        seen[n] = (m.group(2).strip().strip("*`「」 ").strip(), m.group(3))
    if sorted(seen) != list(range(1, count + 1)):
        return None
    out = {}
    for n, (item, why) in seen.items():
        if item not in ITEMS:
            return None
        if item in outside:
            why = why.replace("|", "/").strip()
            if not why or why == "-":
                return None
            out[n] = f"{item} — {why}"
    return out


def apply(md_path, *, chat, issue_context: str = "", logf=None) -> dict:
    """저장된 리뷰 MD 에 2차 판정을 적용한다. 반환 `state` = skip · done · failed."""
    log = logf or (lambda _m: None)
    path = Path(md_path)
    name = path.name
    text = path.read_text(encoding="utf-8")
    m = _MARKER.search(text)
    threat = m.group(1).strip() if m else ""
    if not threat:
        return {"state": "skip", "why": "표지 없음", "asked": 0, "out": 0}
    outside = OUTSIDE_BY_THREAT.get(threat, ())
    if not outside:
        log(f"[위협 2차] {name} — 위협 모델 {threat} 은 기준 밖 항목이 없다, 2차 판정 건너뜀(호출 0)")
        return {"state": "skip", "why": f"{threat} 기준 밖 없음", "asked": 0, "out": 0}
    rows = candidates(text, threat)
    if not rows:
        log(f"[위협 2차] {name} — P0/P1 없음, 호출 0")
        return {"state": "skip", "why": "P0/P1 없음", "asked": 0, "out": 0}
    nm = _NATURE_LINE.search(issue_context or "")
    prompt = build_prompt(threat, nm.group(1).strip() if nm else "", [(c, h) for _, c, h in rows])
    log(f"[위협 2차] {name} — 위협 모델 {threat} · P0/P1 {len(rows)}행 판정 호출")
    try:
        answer = chat(prompt)
    except Exception as e:                       # noqa: BLE001 — 실패는 1차 결과 유지로 흡수한다
        log(f"[위협 2차] {name} — 호출 실패, 1차 결과 유지: {type(e).__name__}: {e}")
        return {"state": "failed", "why": f"호출 실패 {type(e).__name__}", "asked": len(rows), "out": 0}
    verdicts = parse_answer(answer if isinstance(answer, str) else str(answer or ""), len(rows), outside)
    if verdicts is None:
        log(f"[위협 2차] {name} — 답 형식 위반, 1차 결과 유지 · 답 앞부분 {str(answer)[:200]!r}")
        return {"state": "failed", "why": "답 형식 위반", "asked": len(rows), "out": 0}
    lines = text.splitlines(keepends=True)
    for n, why in verdicts.items():
        i, cells, header = rows[n - 1]
        cells = list(cells)
        cells[_REASON_INDEX] = f"{RP.OUT_OF_SCOPE_PREFIX} {why}"
        end = "\n" if lines[i].endswith("\n") else ""
        lines[i] = "| " + " | ".join(cells) + " |" + end
        log(f"[위협 2차] {name} — {_where(cells, header)} 기준 밖 → {why[:120]}")
    if verdicts:
        tmp = path.with_name("_writing_" + name)
        tmp.write_text("".join(lines), encoding="utf-8")
        tmp.replace(path)
    log(f"[위협 2차] {name} — 판정 {len(rows)}행 중 기준 밖 {len(verdicts)}행 반영")
    return {"state": "done", "why": "", "asked": len(rows), "out": len(verdicts)}
