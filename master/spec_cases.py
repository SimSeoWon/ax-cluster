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
    #1337   번호 목록 줄 · 케이스 앞의 들여쓴 줄 · 빈 명령(백틱만) · 케이스 ID 중복 ·
            E2E 명령이 「경로」 칸의 운영 경로 식별자(파일·모듈·도구 이름·URL)를 하나도 담지 않음(`echo 성공` 류).
            대역 표지는 단어 경계로 찾는다 — 주소 속 `mockup` 은 대역이 아니다.
    #1362   식별자는 실행하는 단순 명령 안에서만 센다 — `echo master/issue_flow.py` 처럼 출력·읽기만 하는 명령
            (NON_EXEC) 안의 경로는 부른 것이 아니다. 케이스 모양의 들여쓴 줄은 위치와 무관하게 거절한다.
    #1366   `executable=True`(마스터가 케이스를 돌리는 프로젝트)면 실행하지 않고 실행 가능성도 본다 —
            명령 안에서 대입되지 않은 변수(표준 환경 `ENV_ALLOW` 밖) · 찾을 수 없는 프로그램(절대 경로는 실행 가능한
            파일, 이름은 검사 프로세스의 PATH — 마감 관문과 같은 ax-projects 서비스 환경). 상대 경로 프로그램은
            일감이 만들 파일이라 통과한다. #1321 의 `${PY} -B …` 가 기록을 지나 마감에서 rc 127 로 드러난 자리.
    #1466   재기동 뒤에는 운영 서비스를 부르는 E2E(명령에 `master.mcp_call`·운영 포트)만 다시 돈다. 그 밖에 다시
            돌릴 케이스는 「 · 재기동 뒤: 다시」를 적는다 — 스크립트 안에서 서비스를 부르면 여기서 보이지 않는다.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
from dataclasses import dataclass

LEVELS = {"단위": "단위", "unit": "단위", "통합": "통합", "integration": "통합", "e2e": "E2E"}
CASE_RE = re.compile(r"^\s*[-*+]\s+(?P<id>[A-Za-z]+\d+)\s*[\[(](?P<level>[^\])]+)[\])]\s*(?P<rest>.*)$")
BULLET_RE = re.compile(r"^\s*[-*+]\s+\S")
NUMBERED_RE = re.compile(r"^\s*\d+[.)]\s+\S")
FIELD_RE = re.compile(r"(경로|입력|기대|명령|재기동 뒤)\s*:\s*(.+?)"
                      r"(?=\s+[·|]\s+(?:경로|입력|기대|명령|재기동 뒤)\s*:|$)")
# #1511 — 줄 끝의 값 없는 「재기동 뒤:」. FIELD_RE 는 값이 있어야 잡으므로 따로 본다
BLANK_AGAIN_RE = re.compile(r"\s[·|]\s+재기동 뒤\s*:\s*$")
# E2E 명령에 있으면 대역으로 본다 — 실경로를 돌지 않는 표지들
# 영문 표지는 단어 경계로 찾는다(#1337 — 주소 속 mockup 오탐), 한글 표지는 그대로 포함 검사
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
# 「경로」 칸의 운영 경로 식별자 — 파일 경로 · 모듈 · MCP 도구 이름 · URL·포트
PATH_ID_RE = re.compile(r"https?://[^\s,;)]+|(?:localhost|\d{1,3}(?:\.\d{1,3}){3}):\d+[^\s,;)]*"
                        r"|[\w.-]*/[\w./-]*\w|\b\w+_tool\b|\b[a-z_]\w*(?:\.[a-z_]\w*)+\b")
TEST_FILE_RE = re.compile(r"(?:^|[\s/])test_[\w]+\.py\b")
# #1362 — 단순 명령 경계(연산자·파이프·서브셸·명령 치환)와 경로를 「부르지」 않는 출력·읽기 명령
SEGMENT_RE = re.compile(r"\|\||&&|\$\(|[;|&\n()`]")
ASSIGN_RE = re.compile(r"^[A-Za-z_]\w*=")
NON_EXEC = frozenset({"echo", "printf", "true", "false", ":", "test", "[", "cat", "head", "tail", "grep", "rg",
                      "ls", "wc", "stat", "file", "diff", "sed", "awk"})
# #1466 — 재기동된 서비스를 부르는 명령
OPS_CALL_RE = re.compile(r"\bmaster\.mcp_call\b|\bmaster/mcp_call\.py\b|:810[123]\b")
AGAIN = "다시"
DONE_WORDS = ("완료 조건", "완료 기준", "증명")
# #1366 — 실행 가능성 검사. 케이스는 ax-projects 서비스 환경의 /bin/sh 로 돈다
ENV_ALLOW = frozenset({"HOME", "PATH", "USER", "LOGNAME", "PWD", "SHELL", "LANG", "TMPDIR"})
VAR_REF_RE = re.compile(r"\$\{?([A-Za-z_]\w*)")
VAR_SET_RE = re.compile(r"(?:^|[\s;&|(])(?:export\s+)?([A-Za-z_]\w*)=|\bfor\s+([A-Za-z_]\w*)\s+in\b"
                        r"|\bread\s+(?:-\w+\s+)*([A-Za-z_]\w*)")
SINGLE_QUOTED_RE = re.compile(r"'[^']*'")
SHELL_LEAD = frozenset({"do", "then", "else", "elif", "if", "while", "until", "!", "{", "time"})
SHELL_SKIP = frozenset({"for", "case", "select", "done", "fi", "esac", "}", "in", "function"})
SHELL_BUILTINS = frozenset({"cd", "export", "set", "unset", "exit", "return", "source", ".", "eval", "exec", "shift",
                            "read", "wait", "trap", "umask", "alias", "pwd", "type", "command", "kill", "test", "[",
                            "echo", "printf", "true", "false", ":"})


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

    @property
    def after_restart(self) -> bool:
        """재기동 뒤에 다시 돌릴 케이스인가 (`#1466`)."""
        if self.fields.get("재기동 뒤"):
            return True
        return self.level == "E2E" and any(OPS_CALL_RE.search(s) for s in _exec_segments(self.command))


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
    """완료 조건 절의 케이스. 형식이 틀린 줄은 CaseError.

    `#1337` — 번호 목록 줄은 거절한다(검사에서 빠지던 완료 조건). 들여쓴 줄은 바로 앞 케이스의 하위 메모로만
    받는다 — 케이스 앞에 들여쓴 줄이 오면 거절한다.
    """
    cases: list[Case] = []
    for line in done_section(content).splitlines():
        if NUMBERED_RE.match(line):
            raise CaseError(f"번호 목록 줄은 실측 케이스로 읽지 않는다 — 「- K<n> [단위|통합|E2E] …」로 쓴다: "
                            f"{line.strip()[:80]} (#1337)")
        if not BULLET_RE.match(line):
            continue
        if line.startswith((" ", "\t")):
            if CASE_RE.match(line):
                raise CaseError(f"들여쓴 케이스 줄은 검사에서 빠진다 — 최상위 「- K<n> [수준] …」로 쓴다: "
                                f"{line.strip()[:80]} (#1362)")
            if not cases:
                raise CaseError(f"케이스 앞의 들여쓴 줄은 검사하지 않는다 — 최상위 「- K<n> [수준] …」로 쓴다: "
                                f"{line.strip()[:80]} (#1337)")
            continue
        m = CASE_RE.match(line)
        level = LEVELS.get(m.group("level").strip().lower()) if m else None
        if not m or level is None:
            raise CaseError(f"실측 케이스가 없다 — 완료 조건 줄에 케이스 ID 와 수준 [단위|통합|E2E] 가 없다: "
                            f"{line.strip()[:80]} (#1333)")
        fields = {k: v.strip() for k, v in FIELD_RE.findall(m.group("rest"))}
        if BLANK_AGAIN_RE.search(m.group("rest")):
            fields["재기동 뒤"] = ""
        cases.append(Case(m.group("id"), level, line.strip(), fields))
    return cases


def _has_mark(low: str, mark: str) -> bool:
    if not mark.isascii():
        return mark in low
    return re.search(r"(?<!\w)" + re.escape(mark.lower()) + r"(?!\w)", low) is not None


def proxy_marks(command: str) -> list[str]:
    """E2E 명령에 든 대역 표지 이름들 — 영문은 단어 경계(#1337)."""
    low = command.lower()
    found = [name for mark, name in PROXY_MARKS if _has_mark(low, mark)]
    if TEST_FILE_RE.search(command):
        found.append("단위 검사 파일(test_*.py)")
    return found


def path_ids(path: str) -> list[str]:
    """「경로」 칸의 운영 경로 식별자들(파일 · 모듈 · 도구 이름 · URL)."""
    return [m.rstrip(".") for m in PATH_ID_RE.findall(path or "") if m.rstrip(".")]


def _exec_segments(command: str) -> list[str]:
    """명령을 단순 명령으로 나눠 앞의 변수 대입을 뗀다 (`#1362`).

    프로그램이 NON_EXEC 이면 인자는 빼고 프로그램 낱말만 남긴다 — 경로 칸이 그 프로그램 자체(`/bin/echo`)면 부른 것이다.
    """
    out = []
    for seg in SEGMENT_RE.split(command or ""):
        words = seg.split()
        while words and ASSIGN_RE.match(words[0]):
            words.pop(0)
        if not words:
            continue
        out.append(words[0] if words[0].rsplit("/", 1)[-1] in NON_EXEC else " ".join(words))
    return out


def calls_path(command: str, path: str) -> bool:
    """E2E 명령이 경로 칸의 식별자 하나 이상을 그대로(파일은 모듈 표기도) 담는가 (`#1337`).

    `#1362` — 출력·읽기만 하는 명령(NON_EXEC)의 인자 속 식별자는 세지 않는다(프로그램 자체가 경로면 센다).
    """
    segments = _exec_segments(command)
    for ident in path_ids(path):
        forms = {ident}
        if ident.endswith(".py") and "/" in ident and "://" not in ident:
            forms.add(ident[:-3].lstrip("./").replace("/", "."))
        if any(f in seg for seg in segments for f in forms):
            return True
    return False


def undefined_vars(command: str) -> list[str]:
    """명령 안에서 대입되지 않고 `ENV_ALLOW` 에도 없는 변수 이름들 — 작은따옴표 안은 보지 않는다 (`#1366`)."""
    text = SINGLE_QUOTED_RE.sub("''", command or "")
    assigned = {name for groups in VAR_SET_RE.findall(text) for name in groups if name}
    return sorted({name for name in VAR_REF_RE.findall(text) if name not in assigned and name not in ENV_ALLOW})


def _program(seg: str) -> str:
    """단순 명령의 프로그램 낱말. 대입·셸 예약어를 떼고, 검사할 것이 없으면 ""."""
    try:
        words = shlex.split(seg)
    except ValueError:
        words = seg.split()
    while words and (ASSIGN_RE.match(words[0]) or words[0] in SHELL_LEAD):
        words.pop(0)
    if (not words or words[0] in SHELL_SKIP or words[0] in SHELL_BUILTINS or "$" in words[0]
            or words[0].startswith("-")):                   # 명령 치환 뒤 남은 인자 조각
        return ""
    return words[0]


def missing_programs(command: str) -> list[str]:
    """찾을 수 없는 프로그램들 — 절대 경로는 실행 가능한 파일, 이름은 PATH. 상대 경로는 통과 (`#1366`)."""
    out = []
    for seg in SEGMENT_RE.split(command or ""):
        prog = _program(seg)
        if not prog:
            continue
        if prog.startswith("/"):
            ok = os.path.isfile(prog) and os.access(prog, os.X_OK)
        elif "/" in prog:
            ok = True
        else:
            ok = shutil.which(prog) is not None
        if not ok and prog not in out:
            out.append(prog)
    return out


def runs_cases(project: str = "") -> bool:
    """마스터가 이 프로젝트(빈 값이면 마운트된 것)의 케이스를 마감 때 돌리는가 — `requester: master` (`#1366`).

    판정하지 못하면 False 다 — 형식 검사만 하고, 케이스는 마감 관문에서 그대로 돈다.
    """
    try:
        from master.context_search.paths import resolve_mounted_only
        from master.issue_remote import requester_is_master

        return bool(requester_is_master(project or resolve_mounted_only().name))
    except Exception:                                    # noqa: BLE001 — 설정·등록부 읽기
        return False


def _check_executable(c: Case) -> None:
    names = undefined_vars(c.command)
    if names:
        raise CaseError(f"{c.id} 명령에 대입되지 않은 변수 {', '.join('$' + n for n in names)} 가 있다 — 케이스 명령은 "
                        "마감 관문이 /bin/sh 로 그대로 돌린다. 값을 명령에 직접 쓴다"
                        "(예: /home/sim/ax-cluster/.venv/bin/python) (#1366)")
    progs = missing_programs(c.command)
    if progs:
        raise CaseError(f"{c.id} 명령에 찾을 수 없는 프로그램 {', '.join(progs)} 가 있다 — 절대 경로는 실행 가능한 "
                        "파일이어야 하고, 이름은 마스터 PATH 에 있어야 한다. 절대 경로로 쓴다 (#1366)")


def check(content: str, *, executable: bool = False) -> list[Case]:
    """규칙을 어기면 CaseError, 맞으면 케이스 목록.

    `executable` 이면 케이스 명령의 실행 가능성(대입 없는 변수 · 찾을 수 없는 프로그램)도 본다 (`#1366`).
    """
    cases = parse(content)
    if not cases:
        raise CaseError("완료 조건에 실측 케이스가 없다 — 줄마다 "
                        "「- K1 [E2E] 설명 · 경로: … · 입력: … · 기대: … · 명령: …」로 쓴다 (#1333)")
    seen: set[str] = set()
    for c in cases:
        if c.id in seen:
            raise CaseError(f"케이스 ID 중복 — {c.id} 가 두 번 나온다 (#1337)")
        seen.add(c.id)
        lack = [k for k in ("기대", "명령") if not c.fields.get(k)]
        if c.level == "E2E":
            lack += [k for k in ("경로", "입력") if not c.fields.get(k)]
        if lack:
            raise CaseError(f"{c.id} [{c.level}] 에 {'·'.join(lack)} 가 없다 (#1333)")
        if not c.command:
            raise CaseError(f"{c.id} [{c.level}] 는 빈 명령이다(백틱만 있다) — 실행할 명령을 쓴다 (#1337)")
        if c.fields.get("재기동 뒤", AGAIN).strip() != AGAIN:
            raise CaseError(f"{c.id} 의 「재기동 뒤」 칸은 「{AGAIN}」 만 받는다 — 다시 돌리지 않을 케이스에는 적지 않는다 "
                            "(#1466)")
        if executable:
            _check_executable(c)
        if c.level == "E2E":
            marks = proxy_marks(c.command)
            if marks:
                raise CaseError(f"{c.id} 는 E2E 인데 명령이 대역이다 — {', '.join(marks)}. "
                                "배선된 운영 경로를 사용자 동작 그대로 부르는 명령으로 쓴다 (#1333)")
            if not calls_path(c.command, c.fields.get("경로", "")):
                raise CaseError(f"{c.id} 는 E2E 인데 명령이 「경로」 칸의 운영 경로를 부르지 않는다 — 경로 칸에 "
                                "파일·모듈·도구 이름·URL 을 적고 명령이 그것을 실제로 부르게 쓴다 (#1337)")
    if not any(c.level == "E2E" for c in cases):
        raise CaseError("E2E 케이스가 없다 — 관측 결과(사용자가 보는 동작)를 실제 운영 경로로 확인하는 "
                        "케이스가 하나 이상 있어야 한다 (#1333)")
    return cases
