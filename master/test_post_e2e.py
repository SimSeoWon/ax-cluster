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


def answered(root: Path, n: int, question: str, prompt: str, *, yes: bool = True, at: str = "",
             approves=("post-e2e",), qid: str = "") -> None:
    """#1337 — post-e2e 승인 질문(Y/N)의 답. 기본 등록 시각은 지금(기록 뒤)."""
    data = json.loads(L._path(root).read_text(encoding="utf-8"))
    now = at or L._now()
    data["questions"].append({"id": qid or f"q{len(data['questions'])}", "issue_id": n, "stage": "decision",
                              "question": question, "approves": list(approves),
                              "status": "answered" if yes else "stopped", "action": "confirm" if yes else "stop",
                              "prompt_id": prompt, "pick": 1 if yes else 2, "at": now, "answered_at": now,
                              "session": "S"})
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
        check("#1337 지난 기록의 승인(P1)은 새 기록에 못 쓴다", "승인 기록이 없다" in err(lambda: PE.resolve(
            1333, "no", prompt_id="P1", ledger_root=root, noter=noter, current=lambda: None)) and not notes)
        answered(root, 1333, "#1333 E2E 실패 — 그대로 둘까요? Y/N", "P2", yes=False)
        check("#1337 N 답인데 yes 요청 → 거절 · 쓰기 0", "다르다" in err(lambda: PE.resolve(
            1333, "yes", prompt_id="P2", ledger_root=root, noter=noter, current=lambda: None)) and not notes)
        out = PE.resolve(1333, "no", prompt_id="P2", ledger_root=root, noter=noter, answer="N 다음에 본다",
                         pause=lambda m: (paused.append(m) or {"ok": True}), current=lambda: None)
        check("[중요] N → 보류 없음 · 상태 그대로 · 사유 노트", out["ok"] and not paused
              and "status_name" not in notes[-1][1] and "N 다음에 본다" in notes[-1][1]["notes"], str(notes))

        L.record_post_e2e(root, 1333, FAILED, occupant=1400)
        answered(root, 1333, "#1333 E2E 실패 — #1400 보류하고 돌아갈까요? Y/N", "P3")
        notes.clear()
        r = err(lambda: PE.resolve(1333, "yes", prompt_id="P3", ledger_root=root, noter=noter,
                                   pause=lambda m: {"ok": False, "why": "dirty"}, current=lambda: {"issue_id": 1400}))
        check("보류 실패 → #1333 안 연다 · 기록 열린 채", "보류 실패" in r and not notes and L.open_post_e2e(root), r)
        check("#1362 단계 없이 실패 → claim 해제", not L.open_post_e2e(root)[-1].get("claim"),
              str(L.open_post_e2e(root)[-1]))
        r = err(lambda: PE.resolve(1333, "yes", prompt_id="P3", ledger_root=root, noter=noter,
                                   pause=lambda m: {"ok": True}, current=lambda: {"issue_id": 1401}))
        row = L.open_post_e2e(root)[-1]
        check("#1337 점유가 바뀌면(1400→1401) 거절", "점유 일감이 바뀌었다" in r and not notes, r)
        check("#1362 거절하며 기록 occupant 를 지금 값으로 갱신 · 바뀐 시각 · claim 해제",
              row.get("occupant") == 1401 and row.get("occupant_at") and not row.get("claim")
              and row.get("occupants", [{}])[-1].get("from") == 1400, str(row))
        r = err(lambda: PE.resolve(1333, "yes", prompt_id="P3", ledger_root=root, noter=noter,
                                   pause=lambda m: {"ok": True}, current=lambda: {"issue_id": 1401}))
        check("#1362 점유가 바뀐 뒤엔 그 전 승인(P3)은 못 쓴다", "승인 기록이 없다" in r and not notes, r)
        answered(root, 1333, "#1333 E2E 실패 — #1401 보류하고 돌아갈까요? Y/N", "P3")
        paused.clear()
        bad = lambda n, **kw: "[주의] 레드마인 끊김"                  # noqa: E731
        r = err(lambda: PE.resolve(1333, "yes", prompt_id="P3", ledger_root=root, noter=bad,
                                   pause=lambda m: (paused.append(m) or {"ok": True}),
                                   current=lambda: {"issue_id": 1401}))
        row = L.open_post_e2e(root)[-1]
        check("#1362 갱신 뒤 새 승인 Y 로 새 점유(#1401) 보류 진행", paused == [1401], str(paused))
        check("#1337 보류 뒤 Redmine 실패 → 단계 기록 · 기록 열린 채 · claim 유지", "Redmine 기록 실패" in r
              and row.get("steps") == ["#1401 보류"] and row.get("claim"), str((r, row)))
        held = row["claim"]
        answered(root, 1333, "#1333 E2E 실패 — 다시 묻습니다, 돌아갈까요? Y/N", "P3b")
        out = PE.resolve(1333, "yes", prompt_id="P3b", ledger_root=root, noter=noter,
                         pause=lambda m: (paused.append(m) or {"ok": True}), current=lambda: None)
        check("#1362 더 늦은 승인이 claim 을 넘겨받고 끝난 보류는 건너뛴다", out["ok"] and paused == [1401]
              and L.open_post_e2e(root) == [] and "#1401 보류" in out["done"], str(out))
        closed = [x for x in L._load(root)["post_e2e"] if x.get("rid") == row["rid"]][0]
        check("#1362 넘겨받기 이력", closed.get("claims", [{}])[-1].get("from") == held, str(closed.get("claims")))
        L.record_post_e2e(root, 1333, FAILED, occupant=1400)
        answered(root, 1333, "#1333 E2E 실패 — #1400 보류하고 돌아갈까요? Y/N", "P5")
        r = err(lambda: PE.resolve(1333, "yes", prompt_id="P5", ledger_root=root, noter=bad,
                                   pause=lambda m: {"ok": True}, current=lambda: {"issue_id": 1400}))
        check("#1362 (준비) 보류 뒤 실패로 claim 이 남는다", L.open_post_e2e(root)[-1].get("claim"), r)
        answered(root, 1333, "#1333 E2E 실패 — 그만두고 그대로 둘까요? Y/N", "P6", yes=False)
        notes.clear()
        out = PE.resolve(1333, "no", prompt_id="P6", ledger_root=root, noter=noter, current=lambda: None)
        check("#1362 claim 이 남은 기록도 더 늦은 N 으로 포기(닫힘)", out["ok"] and L.open_post_e2e(root) == []
              and notes and "그대로 둔다" in notes[-1][1]["notes"], str(out))
        L.record_post_e2e(root, 1333, FAILED, occupant=None)
        rid = L.open_post_e2e(root)[-1]["rid"]
        L.claim_post_e2e(root, rid, "qA")
        try:
            L.claim_post_e2e(root, rid, "qB")
            dup = False
        except L.LedgerError:
            dup = True
        check("#1337 다른 승인 질문이 처리 중인 기록은 못 잡는다(장부에 없는 질문)", dup)
        answered(root, 1333, "옛 질문", "PA", qid="qOld", at="2000-01-01T00:00:00+09:00")
        answered(root, 1333, "새 질문", "PB", qid="qNew")
        L.claim_post_e2e(root, rid, "qNew")
        try:
            L.claim_post_e2e(root, rid, "qOld")
            back = False
        except L.LedgerError:
            back = True
        check("#1362 더 이른 질문은 늦은 질문의 claim 을 못 넘겨받는다", back)
        L.record_post_e2e(root, 1333, FAILED, occupant=None)
        check("#1337 처리 중 기록은 새 기록이 덮지 않는다", [r["rid"] == rid for r in L.open_post_e2e(root)].count(True) == 1)
        check("#1337 approves 칸 — post-e2e·spec-rewrite", "post-e2e" in L.APPROVE_KINDS and "spec-rewrite" in L.APPROVE_KINDS)
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_post_e2e: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
