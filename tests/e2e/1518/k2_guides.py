"""`#1518` K2 — 스킬 · 도구 설명 · 안내 문서 · 웹 안내 화면 · 배달 문서에 골조로 작업하라는 절차가 없다.

같은 판정을 고치기 전 리비전에도 돌려, 옛 절차가 있으면 실제로 잡는지 함께 본다.
지난 기록과 옛 코드의 모듈 설명은 다음 노드에서 지운다. 문서 전체가 기록인 절은 기록이라고 적혀 있는지만 본다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1518/k2_guides.py
"""
import asyncio
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "client/runtime")]
START = "8f2538e5"                                       # 이 일감의 시작 리비전

OLD = re.compile(r"골조|\[PSEUDO\]|\[FEEDBACK\]|skeleton_gate|\[skeleton\]|skeletons?\b.*(push|build|register|commit)", re.I)
# 골조가 이제 없다고 알리는 줄, 날짜가 붙은 지난 기록, 원전과 남은 코드의 설명
FINE = re.compile(r"골조를 먼저 올리는 옛 방식은 없다|지시서는 골조 주석이 아니라|골조로 등록하던 옛 방식의 코드는|"
                  r"오래된 골조|\*\*2026-09-01\*\* 첫 실전 파견|the skeleton contract hole|old skeleton (gates|path)|원전 로컬 오케스트레이션|NS 실측 2026-09-01|`run_build_on_workshop` 으로 `.2` 에 SSH 빌드를|"
                  r"Measured on one skeleton|With `\[DOC\]`|SOMA30|skeleton bone")
GUIDES = ("master/client/skills", "master/skills", "master/client/workshop", "master/client/payload/claude_md", "docs/webui")
FILES = ("CLAUDE.md", "machines/sim-desktop.md", "machines/sim-desktop-agents.md", "machines/win-main-33.md",
         "docs/14-onboarding-runbook.md", "docs/issue-spec.md", "client/README.md",
         "master/webui/onboarding.py", "master/webui/gate_flow_page.py", "master/webui/wayfinder_flow.py")
PROCEDURE = {"README.md": ("## 개요", "## "), "docs/orchestrator-rules.md": ("### 1.5", "### 1.6")}
RECORDS = {"docs/4-work-loop.md": "이 절은 옛 방식의 기록이다", "docs/8-git-authority.md": "절차로 쓰지 않는다",
           "docs/16-worker-orchestrator-mode.md": "당시의 기록"}
bad = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[통과] " if ok else "[실패] ") + name + ("" if ok else f" — {detail}"))
    if not ok:
        bad.append(name)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout


def found(name: str, text: str) -> list[str]:
    return [f"{name}:{n} {ln.strip()[:90]}" for n, ln in enumerate(text.splitlines(), 1) if OLD.search(ln) and not FINE.search(ln)]


def section(text: str, start: str, end: str) -> str:
    i = text.index(start)
    j = text.find("\n" + end, i + len(start))
    return text[i:j if j > 0 else len(text)]


def now(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8")


def names(rev: str = "") -> list[str]:
    listed = git("ls-tree", "-r", "-z", "--name-only", rev, *GUIDES) if rev else git("ls-files", "-z", *GUIDES)
    return [f for f in listed.split("\0") if f.endswith(".md") and (rev or (REPO / f).is_file())]


def scan(read, files) -> list[str]:
    out = [hit for f in [*files, *FILES] for hit in found(f, read(f))]
    return out + [hit for f, (a, b) in PROCEDURE.items() for hit in found(f, section(read(f), a, b))]


def pages() -> dict[str, str]:
    from master.webui import gate_flow_page, onboarding, wayfinder_flow
    return {"/distributed-work": onboarding.render(), "/gate-flow": gate_flow_page.render(),
            "/wayfinder-flow": wayfinder_flow.render()}


def tools() -> dict[str, str]:
    import client_mcp
    from master.projects import mcp_server
    got = {f"ax-client:{t['name']}": str(t) for t in client_mcp.TOOLS}
    server = next(v for v in vars(mcp_server).values() if hasattr(v, "list_tools"))
    return got | {f"ax-projects:{t.name}": f"{t.description}\n{t.input_schema}" for t in asyncio.run(server.list_tools())}


if __name__ == "__main__":
    files = names()
    hits = scan(now, files)
    check(f"안내 문서 {len(files) + len(FILES) + len(PROCEDURE)}개에 골조 절차가 없다", not hits, " / ".join(hits))
    before = scan(lambda f: git("show", f"{START}:{f}"), names(START))
    check(f"같은 판정이 고치기 전 문서에서는 잡는다 ({len(before)}줄)", len(before) > 50, len(before))
    for name, text in pages().items():
        hits = found(name, text)
        check(f"웹 안내 화면 {name}", not hits, " / ".join(hits))
    described = tools()
    hits = [h for name, text in described.items() for h in found(name, text)]
    check(f"도구 설명 {len(described)}개", len(described) > 60 and not hits, " / ".join(hits))
    for f, mark in RECORDS.items():
        text = now(f)
        check(f"{f} 의 옛 서술에 기록이라고 적혀 있다", mark in text, mark)
    print("K2 실패 — " + ", ".join(bad) if bad else "K2 통과")
    sys.exit(1 if bad else 0)
