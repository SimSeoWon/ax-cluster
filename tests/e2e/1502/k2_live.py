"""`#1502` K2 — 실제 #1473 에 스펙 질문이 등록되지 않고, 남은 질문 둘을 닫으면 멈춤 훅이 막지 않는가.

운영 질문 장부와 Redmine #1473 에 쓴다. 이미 닫혀 있으면 쓰지 않고 확인만 한다. 멈춤 판정은 장부의 사본으로 본다.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import interview as IV                  # noqa: E402
from master import interview_ledger as L            # noqa: E402

ISSUE = 1473
LEFT = {"ed2bc2a1a47f": "플랜이 있는 일감에 등록된 스펙 질문이다. 완료 조건은 spec_cases_tool 로 바꿨다",
        "8c2ca18ba359": "초안 확정을 확인하던 질문이다. 일감이 끝났고 물은 세션도 끝났다"}


def ledger(root) -> dict:
    return json.loads((Path(root) / L.STATE_NAME).read_text(encoding="utf-8"))


def refused() -> bool:
    try:
        IV.ask_order(ISSUE, "spec")
    except IV.InterviewError as e:
        print(f"등록 거절 · {e}")
        return True
    return False


def main() -> int:
    root = L.default_root()
    good = refused()
    rows = {q["id"]: q for q in ledger(root)["questions"] if q["id"] in LEFT}
    sessions = {q.get("session") for q in rows.values()}
    for qid, q in rows.items():
        if q["status"] != "closed":
            now = next(p for p in reversed(ledger(root)["prompts"]) if p.get("session") not in {"", None, *sessions})
            IV.close_question(ISSUE, qid, LEFT[qid], prompt_id=now["id"])
    after = {q["id"]: q for q in ledger(root)["questions"] if q["id"] in LEFT}
    for qid, q in after.items():
        print(f"{qid} · {q['stage']} · {q['status']} · {q.get('closed_why')}")
    left = [qid for qid, q in after.items() if q["status"] != "closed"]
    noted = [n for n in ((j.get("notes") or "") for j in IV._default_getter(ISSUE)["journals"])
             if n.startswith(IV.CLOSE_MARK)]
    with tempfile.TemporaryDirectory(prefix="ax-1502-") as td:
        shutil.copy(root / L.STATE_NAME, td)
        stopped = []
        for session in sessions:
            L.record_prompt(td, "다음 일", session=session)
            got = L.stop_check(td, active_issue=None, verdict=None, session=session)
            print(f"세션 {session[:8]} 의 다음 턴 · 막음 {got['block']} · {got['reason']}")
            stopped.append(got["block"])
    good = good and not left and not any(stopped) and all(any(qid in n for n in noted) for qid in after)
    print(("남은 질문 없음" if not left else f"남은 질문 {left}") + " · " + ("막지 않음" if not any(stopped) else "막음"))
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
