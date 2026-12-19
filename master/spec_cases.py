"""완료 조건 실측 케이스 판정 (`#1333`) — 스펙을 정하는 자리에서 사람과 만든 케이스만 기록된다.

#1331 은 완료 조건이 「훅이 차단하거나 승인 창을 띄운다(단위 검사 + 실물 1회)」였다. 수준·관측·명령이 없어
경로를 주입한 단위 검사가 실측 자리를 차지했고, 작동하지 않는 채 두 번 마감됐다. 그래서 완료 조건의 줄마다
수준과 확인 명령을 요구하고, E2E 라 적은 케이스가 대역으로 돌면 거절한다.

    형식    - <ID> [단위|통합|E2E] <설명> · 경로: <운영 경로> · 입력: <입력> · 기대: <관측> · 명령: <명령>
            (구분은 「 · 」 또는 「 | 」, 필드 순서는 자유)
    수준    단위 = 함수 하나, 대역 허용 · 통합 = 실제 모듈·파일 경로, 외부 경계만 대역 ·
            E2E = 배선된 실제 운영 경로로 사용자 동작 그대로, 대역 0
    거절    완료 조건에 케이스가 없다 · 수준 표지 없는 줄 · 기대·명령 없음 · E2E 인데 경로·입력 없음 ·
            E2E 명령에 대역 표지 · E2E 케이스가 하나도 없다(관측 결과는 사용자가 보는 동작이다)
"""
from __future__ import annotations

import re
from dataclasses import dataclass

LEVELS = {"단위": "단위", "unit": "단위", "통합": "통합", "integration": "통합", "e2e": "E2E"}
CASE_RE = re.compile(r"^\s*[-*+]\s+(?P<id>[A-Za-z]+\d+)\s*[\[(](?P<level>[^\])]+)[\])]\s*(?P<rest>.*)$")
BULLET_RE = re.compile(r"^\s*[-*+]\s+\S")
FIELD_RE = re.compile(r"(경로|입력|기대|명령)\s*:\s*(.+?)(?=\s+[·|]\s+(?:경로|입력|기대|명령)\s*:|$)")
# E2E 명령에 있으면 대역으로 본다 — 실경로를 돌지 않는 표지들
PROXY_MARKS = (
    ("--check", "설정 대조(--check)"),
    ("unittest", "unittest"),
    ("pytest", "pytest"),
    ("master.sweep", "전수 검사(master.sweep)"),
    ("mock", "mock"),
    ("fake", "fake"),
    ("stub", "stub"),
    ("주입", "주입"),
    ("대역", "대역"),
)
TEST_FILE_RE = re.compile(r"(?:^|[\s/])test_[\w]+\.py\b")
DONE_WORDS = ("완료 조건", "완료 기준", "증명")


class CaseError(ValueError):
    """케이스 규칙 위반 — 문장이 곧 거절 사유다."""


@dataclass
class Case:
    id: str
    level: str
    text: str
    fields: dict

    @property
    def command(self) -> str:
        return self.fields.get("명령", "").strip().strip("`")

    @property
    def expect(self) -> str:
        return self.fields.get("기대", "").strip()


def done_section(content: str) -> str:
    """스펙 글의 완료 조건 절 본문. 없으면 ""."""
    out, inside, level = [], False, 0
    for line in (content or "").splitlines():
        m = re.match(r"^\s*(#+)\s*(.*)$", line)
        if m:
            n = len(m.group(1))
            if inside and n <= level:
                break
            if not inside and any(w in m.group(2) for w in DONE_WORDS):
                inside, level = True, n
                continue
        if inside:
            out.append(line)
    return "\n".join(out)


def parse(content: str) -> list[Case]:
    """완료 조건 절의 케이스. 형식이 틀린 줄은 CaseError."""
    cases: list[Case] = []
    for line in done_section(content).splitlines():
        if not BULLET_RE.match(line) or line.startswith((" ", "\t")):
            continue
        m = CASE_RE.match(line)
        level = LEVELS.get(m.group("level").strip().lower()) if m else None
        if not m or level is None:
            raise CaseError(f"실측 케이스가 없다 — 완료 조건 줄에 케이스 ID 와 수준 [단위|통합|E2E] 가 없다: "
                            f"{line.strip()[:80]} (#1333)")
        fields = {k: v.strip() for k, v in FIELD_RE.findall(m.group("rest"))}
        cases.append(Case(m.group("id"), level, line.strip(), fields))
    return cases


def proxy_marks(command: str) -> list[str]:
    """E2E 명령에 든 대역 표지 이름들."""
    low = command.lower()
    found = [name for mark, name in PROXY_MARKS if mark.lower() in low]
    if TEST_FILE_RE.search(command):
        found.append("단위 검사 파일(test_*.py)")
    return found


def check(content: str) -> list[Case]:
    """규칙을 어기면 CaseError, 맞으면 케이스 목록."""
    cases = parse(content)
    if not cases:
        raise CaseError("완료 조건에 실측 케이스가 없다 — 줄마다 "
                        "「- K1 [E2E] 설명 · 경로: … · 입력: … · 기대: … · 명령: …」로 쓴다 (#1333)")
    for c in cases:
        lack = [k for k in ("기대", "명령") if not c.fields.get(k)]
        if c.level == "E2E":
            lack += [k for k in ("경로", "입력") if not c.fields.get(k)]
        if lack:
            raise CaseError(f"{c.id} [{c.level}] 에 {'·'.join(lack)} 가 없다 (#1333)")
        if c.level == "E2E":
            marks = proxy_marks(c.command)
            if marks:
                raise CaseError(f"{c.id} 는 E2E 인데 명령이 대역이다 — {', '.join(marks)}. "
                                "배선된 운영 경로를 사용자 동작 그대로 부르는 명령으로 쓴다 (#1333)")
    if not any(c.level == "E2E" for c in cases):
        raise CaseError("E2E 케이스가 없다 — 관측 결과(사용자가 보는 동작)를 실제 운영 경로로 확인하는 "
                        "케이스가 하나 이상 있어야 한다 (#1333)")
    return cases
