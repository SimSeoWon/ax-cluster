"""재기동 뒤 E2E 실패 — 기록 · Stop 멈춤 · Y/N 정리(`#1333`).

실행: .venv/bin/python master/test_post_e2e.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import interview_ledger as L         # noqa: E402
from master import post_e2e as PE                # noqa: E402

PASS = FAIL = 0
FAILED = [{"id": "K1", "level": "E2E", "command": "curl -s localhost:8103/cluster", "expect": "지휘 상태",
           "rc": 7, "tail": ["connection refused"]}]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def answered(root: Path, n: int, question: str, prompt: str) -> None:
    data = json.loads(L._path(root).read_text(encoding="utf-8"))
    data["questions"].append({"id": "qe", "issue_id": n, "stage": "decision", "question": question,
                              "status": "answered", "action": "confirm", "prompt_id": prompt, "pick": 1,
                              "at": "2000-01-01T00:00:00+09:00", "session": "S"})
    L._path(root).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def err(fn) -> str:
    try:
        fn()
    except PE.PostE2EError as e:
        return str(e)
    return ""


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        p = L.record_prompt(root, "마감 마무리 돌려", session="S")
        check("기록 없으면 멈추지 않는다(활성 일감 없음)",
              not L.stop_check(root, active_issue=None, verdict=None, session="S")["block"])
        L.record_post_e2e(root, 1333, FAILED, occupant=1400)
        got = L.stop_check(root, active_issue=1400, verdict={"verdict": "resume"}, session="S")
        check("[중요] 열린 기록 → Stop 차단 · 사실만", got["block"] and "#1333 재기동 뒤 E2E 실패: K1[E2E] rc=7" in got["reason"]
              and "#1400 보류 후 #1333 복귀 여부(Y/N) 답 대기" in got["reason"], str(got))
        L.ask(root, 1333, "decision", "#1333 재기동 뒤 E2E 실패 — #1400 보류하고 돌아갈까요? Y/N", "Y",
              alternatives=["N"], confidence=80, prompt_id=p["id"])
        got = L.stop_check(root, active_issue=1400, verdict={"verdict": "resume"}, session="S")
        check("질문을 보인 뒤(답 대기)는 멈출 수 있다", not got["block"], str(got))
        check("열린 기록 하나", [r["issue_id"] for r in L.open_post_e2e(root)] == [1333])

        notes, paused = [], []
        noter = lambda n, **kw: (notes.append((n, kw)) or "ok")     # noqa: E731
        call = lambda dec, pid="P1": PE.resolve(1333, dec, prompt_id=pid, ledger_root=root, noter=noter,  # noqa: E731
                                                pause=lambda m: (paused.append(m) or {"ok": True}),
                                                current=lambda: {"issue_id": 1400})
        check("[중요] 승인 기록 없으면 거절 · 쓰기 0", "승인 기록이 없다" in err(lambda: call("yes")) and not notes
              and not paused)
        answered(root, 1333, "#1333 재기동 뒤 E2E 실패 — #1400 보류하고 돌아갈까요? Y/N", "P1")
        check("다른 입력 ID 거절", "승인 기록이 없다" in err(lambda: call("yes", pid="P9")))
        out = call("yes")
        check("[중요] Y → #1400 보류 → #1333 「진행」 노트", out["ok"] and paused == [1400]
              and notes[-1][0] == 1333 and notes[-1][1].get("status_name") == "진행"
              and "K1[E2E] rc=7" in notes[-1][1]["notes"], str((out, notes)))
        check("Y 뒤 기록 닫힘 · Stop 통과", L.open_post_e2e(root) == []
              and not L.stop_check(root, active_issue=1400, verdict={"verdict": "x"}, session="S")["block"])
        check("닫힌 뒤 다시 부르면 거절", "열린 재기동 뒤 E2E 실패 기록이 없다" in err(lambda: call("yes")))

        L.record_post_e2e(root, 1333, FAILED, occupant=None)
        notes.clear()
        paused.clear()
        out = PE.resolve(1333, "no", prompt_id="P1", ledger_root=root, noter=noter, answer="N 다음에 본다",
                         pause=lambda m: (paused.append(m) or {"ok": True}), current=lambda: None)
        check("[중요] N → 보류 없음 · 상태 그대로 · 사유 노트", out["ok"] and not paused
              and "status_name" not in notes[-1][1] and "N 다음에 본다" in notes[-1][1]["notes"], str(notes))

        L.record_post_e2e(root, 1333, FAILED, occupant=1400)
        notes.clear()
        r = err(lambda: PE.resolve(1333, "yes", prompt_id="P1", ledger_root=root, noter=noter,
                                   pause=lambda m: {"ok": False, "why": "dirty"}, current=lambda: {"issue_id": 1400}))
        check("보류 실패 → #1333 안 연다 · 기록 열린 채", "보류 실패" in r and not notes and L.open_post_e2e(root), r)
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_post_e2e: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
