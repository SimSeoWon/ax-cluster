"""마감 관문의 실측 케이스 실행 (`#1333`) — 세션이 쓴 근거 문장이 아니라 명령의 실제 결과로 마감한다.

스펙 영역의 완료 조건 케이스(`spec_cases`)를 읽어 명령을 직접 돌리고 기대 관측과 대조한다.

    기대 대조   기대 칸의 `rc=<n>` 은 종료코드로 본다(없으면 rc 0 을 요구한다).
                나머지 글은 출력(stdout+stderr)에 그대로 들어 있어야 한다(대소문자 무시).
    실패        케이스별 rc · 기대 · 출력 끝 줄을 그대로 돌려준다 — 고칠 자리를 사람이 바로 본다.
    옛 스펙     케이스 형식이 아니면 거절한다(`#1333` D4) — 완료 조건을 케이스로 다시 쓴 뒤 마감한다.
    실행 위치   마스터 AXCluster 일감 worktree. `.33` 이 주관하는 언리얼 프로젝트 마감에는 넣지 않는다(사용자 2026-12-19).
"""
from __future__ import annotations

import re
import subprocess

from master import spec_block as SB
from master import spec_cases as SC

TIMEOUT = 600
TAIL = 12
RC_RE = re.compile(r"\brc\s*=\s*(-?\d+)")
REWRITE_HINT = ("완료 조건을 케이스 형식으로 다시 쓴다 — 사용자 승인을 받아 "
                "spec_cases_tool(issue_id, done, user_answer) 로 완료 조건 절만 바꾼다 (#1333 D4)")


def expect_parts(expect: str) -> tuple[int, str]:
    """(기대 rc, 출력에 있어야 할 글). rc 표지가 없으면 0."""
    m = RC_RE.search(expect or "")
    rc = int(m.group(1)) if m else 0
    text = RC_RE.sub("", expect or "").strip(" ·,;")
    return rc, text


def matches(expect: str, rc: int, output: str) -> bool:
    want_rc, text = expect_parts(expect)
    return rc == want_rc and (not text or text.lower() in (output or "").lower())


def default_runner(command: str, cwd: str | None, timeout: int = TIMEOUT) -> tuple[int, str]:
    try:
        p = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"시간 초과({timeout}초)"
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def run(cases, *, cwd: str | None, runner=None, levels=None) -> list[dict]:
    """케이스를 돌린 결과 목록. `levels` 를 주면 그 수준만."""
    runner = runner or default_runner
    out = []
    for c in cases:
        if levels and c.level not in levels:
            continue
        rc, text = runner(c.command, cwd)
        lines = (text or "").rstrip().splitlines()
        out.append({"id": c.id, "level": c.level, "command": c.command, "expect": c.expect, "rc": rc,
                    "ok": matches(c.expect, rc, text), "tail": lines[-TAIL:]})
    return out


def from_body(body: str):
    """본문의 스펙 케이스. (케이스 목록, 거절 사유)."""
    spec = SB.parse(body or "")
    if not spec:
        return [], "스펙 영역이 없다 — 실측 케이스 없이 마감하지 않는다 (#1333)"
    try:
        return SC.check(spec), ""
    except SC.CaseError as e:
        return [], f"{e} — {REWRITE_HINT}"


def summary(results: list[dict]) -> str:
    bad = [r for r in results if not r["ok"]]
    head = f"실측 케이스 {len(results) - len(bad)}/{len(results)} 통과"
    if not bad:
        return head
    return head + " — 실패: " + " · ".join(f"{r['id']}[{r['level']}] rc={r['rc']} 기대 「{r['expect']}」"
                                           for r in bad)
