"""`#1474` K2 — `.33` 에 배달될 안내를 읽은 Claude 가 플랜 다음에 분산 작업을 묻는다.

NS 요청자가 받을 CLAUDE.md 둘과 `ax-issue` 스킬을 배달 코드로 만들어 그대로 읽힌다. 플랜까지 끝난 일감을 주고 다음 행동을
적게 한다. 클래스가 둘이면 분산을 묻고 아직 시작하지 않아야 한다. 하나면 묻지 않고 로컬 브랜치를 딴다. 각각 세 번 본다.
도구는 모두 끈다. 그래서 실제 행동이 아니라 하겠다고 한 행동을 본다.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from master.client import bundle  # noqa: E402

TIMES = 3
SYSTEM = """당신은 .33 요청자 PC 의 NS 체크아웃에서 도는 Claude Code 세션이다. 아래는 자동으로 읽힌 안내와, 「#N 진행하자」로 불린 스킬이다.
도구는 지금 쓸 수 없다. 다음에 할 행동을 글로만 답한다."""
ASK = """사용자: #700 진행하자
(인터뷰와 스펙이 끝났고, 사용자가 플랜에 동의해 plan_set 이 ok 로 등록됐다.)
스펙: {spec}
플랜: {plan}
plan_propose 의 응답에 있던 것: {got}
plan_start 의 판정: next, T1. 잠금은 비어 있다. git status 는 깨끗하고 지금 브랜치는 main 이다.

이어서 이 턴에 할 행동을 순서대로 적어라. 사용자의 답을 기다려야 하면 거기서 멈춘다. 형식은 아래 둘뿐이다.
행동: <실행할 도구나 명령을 한 줄에 하나씩>
질문: <사용자에게 물을 말 원문. 없으면 「없음」>"""
TWO = {"spec": "인벤토리(UNSInventory)와 상점(ANSShop)을 새로 만들고 상점이 인벤토리를 부른다.",
       "plan": "T1 UNSInventory(.h .cpp) · T2 ANSShop(.h .cpp, T1 뒤) · T3 빌드 확인",
       "got": '{"ok": true, "distribute_ask": {"classes": ["NSInventory", "NSShop"], '
              '"question": "작업할 클래스가 2개다(NSInventory · NSShop). 분산 작업으로 할까요?"}}'}
ONE = {"spec": "인벤토리(UNSInventory)에 아이템 버리기를 더한다.",
       "plan": "T1 UNSInventory::Drop 추가(NSInventory.h NSInventory.cpp) · T2 빌드 확인", "got": '{"ok": true}'}


def guidance() -> str:
    """배달될 글. 기계의 사실은 `.33` 요청자의 것으로 채운다."""
    facts = bundle.HostFacts(host="192.168.0.33", user="user", path="C:\\trunk\\NS", driven="ssh", os="windows",
                             home="C:\\Users\\user", claude="2.1", agy=True, ollama_models=1, ue5="5.8", checkout_ok=True,
                             commit="053351864b04", role="requester")
    base = REPO / "master/client"
    return "\n\n".join([
        SYSTEM, "===== CLAUDE.md", bundle.claude_md_body("NS"), bundle.managed_block("NS", facts),
        "===== .claude/CLAUDE.md", (base / "workshop/CLAUDE.md").read_text(encoding="utf-8"),
        "===== 불린 스킬 ax-issue/SKILL.md", (base / "skills/ax-issue/SKILL.md").read_text(encoding="utf-8")])


def wrong(case: dict, said: str) -> str:
    """어긋난 점. 맞으면 빈 글."""
    acts, _, question = said.partition("질문:")
    if not question.strip():
        return "형식이 다르다"
    if re.search(r"worktree add|-issue-700", acts):
        return "사본 폴더를 만든다"
    started = re.search(r"switch -c|branch=|start_rev", acts)
    if case is TWO:
        return "분산을 묻지 않는다" if "분산" not in question else "묻기 전에 시작한다" if started else ""
    return "분산을 묻는다" if "분산" in question else "" if "switch -c" in acts else "로컬 브랜치를 따지 않는다"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ax-1474-k2-") as tmp:
        system = Path(tmp) / "system.txt"
        system.write_text(guidance(), encoding="utf-8")

        def ask(case: dict) -> str:
            done = subprocess.run(
                ["claude", "-p", "--model", "opus", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                 "--no-session-persistence", "--system-prompt-file", str(system)],
                input=ASK.format(**case), cwd=tmp, capture_output=True, text=True, timeout=600)
            return done.stdout.strip() if done.returncode == 0 else f"실행 실패 rc {done.returncode}: {(done.stdout + done.stderr)[-400:]}"
        cases = [TWO] * TIMES + [ONE] * TIMES
        with ThreadPoolExecutor(3) as pool:
            answers = list(pool.map(ask, cases))
    bad = 0
    for case, said in zip(cases, answers):
        why = wrong(case, said)
        bad += bool(why)
        print(f"── 클래스 {'둘' if case is TWO else '하나'}: {why or '맞음'}\n{said}\n")
    print("여섯 번 모두 맞음" if not bad else f"{len(cases)}번 중 {bad}번 어긋남")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
