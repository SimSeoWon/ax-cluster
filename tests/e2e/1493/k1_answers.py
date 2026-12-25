"""`#1493` K1 — 무엇이 마운트돼 있든 마스터에서 한 답과 커밋 승인이 AXCluster 일감에 기록되고, 하지 않은 말은 거절된다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1493/k1_answers.py
"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rig import HOOKS, Rig  # noqa: E402

rig, ok = Rig(), 0
try:
    sys.path.insert(0, str(HOOKS))
    import guard_ledger as G
    from master import interview as I
    from master import interview_ledger as L

    repo = rig.tmp / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    scope = {"repo": str(repo), "branch": "main"}
    ctx = {"divergence": "none", "divergence_reason": "같다"}

    def answer(text, pid):
        return I.record_decision(7, text, answer_context={"prompt_id": pid, "action": "confirm", "option": 1},
                                 noter=lambda *_a, **_k: None, **ctx)["status"]

    for title, mount, tag in (("NS 마운트", "NS", "NS"), ("설정 어긋남", "AXCluster", "NS"),
                              ("평소", "AXCluster", "AXCluster")):
        rig.clear()
        rig.mount(mount)
        rig.tag(tag)
        got = {}
        try:
            pid, _, _ = rig.say("시작해")
            L.ask(L.default_root(), 7, "decision", "할까요?", "예", ["아니오"], 90, prompt_id=pid,
                  require_prompt=L.gate_enabled())
            got["답"] = answer("예", rig.say("예")[0]) == "answered"
            pid, _, _ = rig.say("커밋하자")
            L.ask(L.default_root(), 7, "decision", "커밋할까요?", "Y", ["N"], 90, prompt_id=pid,
                  require_prompt=L.gate_enabled(), approves=["commit"], scope=scope)
            answer("Y", rig.say("Y")[0])
            got["커밋 승인"] = G.chat_approved("s1", "commit", rig.root / "AXCluster" / "interview_ledger.json", scope={
                **scope, "repo": os.path.realpath(repo), "gitdir": os.path.realpath(repo / ".git")})
            pid, _, _ = rig.say("조사해")
            L.ask(L.default_root(), 7, "investigate", "맞나요?", "맞음", ["아니오"], 90, prompt_id=pid,
                  require_prompt=L.gate_enabled())
            pid, _, _ = rig.say("잠깐만")
            try:
                judged = L.check_answer(7, "investigate", "맞음", answer_context={
                    "prompt_id": pid, "action": "confirm", "option": 1}, **ctx)
                got["하지 않은 말 거절"] = False
                print("  통과한 판정:", judged)
            except L.LedgerError as e:
                got["하지 않은 말 거절"] = "일치하지 않는다" in str(e)
        except L.LedgerError as e:
            got["막힘: " + str(e)[:80]] = False
        except I.InterviewError as e:
            got["막힘: " + str(e)[:80]] = False
        good = len(got) == 3 and all(got.values())
        ok += good
        print(f"{title}: {'맞음' if good else '틀림'} — {got}")
finally:
    rig.close()
print(f"세 상황 {ok}/3")
sys.exit(0 if ok == 3 else 1)
