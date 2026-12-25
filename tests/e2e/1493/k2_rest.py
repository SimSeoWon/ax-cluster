"""`#1493` K2 — 게임 장부에도 같은 번호로 적고, 멈춤 확인이 AXCluster 를 보고, 까닭이 보이고, 배달된 훅은 그대로다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1493/k2_rest.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rig import Rig  # noqa: E402

rig, ok = Rig(), 0


def show(title, good, detail):
    global ok
    ok += bool(good)
    print(f"{title}: {'맞음' if good else '틀림'} — {detail}")


try:
    from master import interview_ledger as L

    rig.mount("NS")
    rig.tag("NS")
    pid, _, _ = rig.say("시작해")
    show("두 장부에 같은 번호", pid and rig.ids("AXCluster") == rig.ids("NS") == [pid],
         {n: len(rig.ids(n)) for n in ("AXCluster", "NS")})

    L.ask(L.default_root(), 7, "decision", "할까요?", "예", ["아니오"], 90, prompt_id=pid, require_prompt=True)
    rig.say("예")
    p = rig.hook("stop_gate.py", {"hook_event_name": "Stop", "session_id": "s1"})
    got = json.loads(p.stdout or "{}")
    show("멈춤 확인", got.get("decision") == "block" and "#7" in got.get("reason", ""), got.get("reason", p.stderr))

    before = rig.ids("AXCluster")
    pid, _, _ = rig.say("워커의 말", session="w", master=False)
    q = rig.hook("stop_gate.py", {"hook_event_name": "Stop", "session_id": "s1"}, master=False)
    same = pid and rig.ids("NS")[-1] == pid and rig.ids("AXCluster") == before and q.stdout == ""
    rig.mount("AXCluster")
    _, ctx, p = rig.say("어긋난 워커", session="w", master=False)
    show("배달된 훅", same and ctx == "" and "not_mounted" in p.stderr, p.stderr.strip())

    pid, ctx, p = rig.say("어긋난 마스터")
    partial = pid and "마운트된 프로젝트 장부에는 기록 안 됨 — NS not_mounted" in ctx
    rig.stop_server()
    pid, ctx, p = rig.say("서버가 멈췄다")
    show("못 적은 까닭", partial and not pid and p.returncode == 0 and "AX 입력 장부: 기록 안 됨 — " in ctx,
         ctx.replace(str(rig.port), "<포트>"))
finally:
    rig.close()
print(f"나머지 동작 {ok}/4")
sys.exit(0 if ok == 4 else 1)
