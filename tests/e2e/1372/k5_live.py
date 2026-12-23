"""`#1372` K5 — 실제 .43 에서 실행 중에는 두 공정이 모두 제외하고, 종료 확인 뒤 다시 고른다.

실제 SSH 로 짧은 대기 명령만 돌린다(LLM 0 · 저장소 변경 0 · 임시 장부).
실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1372/k5_live.py
"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import IL, R, WR, main      # noqa: E402

from master import wayfinder_dispatch as WD      # noqa: E402
from master.client import bundle                  # noqa: E402

HOST = "192.168.0.43"


def picks(root, facts):
    """(골조 분산이 고르나, 웨이파인더가 고르나)."""
    free, _ = WR.available([facts], root=root)
    skeleton = R.pick_worker(free, clean=None).chosen is not None
    mode = "claude" if facts.claude else "codex"
    return skeleton, WD.available_worker(root, [facts], mode=mode)["ok"]


def cases(root):
    facts = next(bundle.probe(*w) for w in bundle.workshops("AXCluster") if w[0] == HOST)
    print(f"워커 {facts.summary}")
    hold = WR.reserve(facts, project="AXCluster", root=root)
    hold.took({"task_id": "e2e-1372", "work_id": "e2e"})
    got = {}

    def run():
        got["rc"], got["out"] = R._ssh_stoppable(facts.host, facts.user, "sleep 12; echo finished", timeout=60,
                                                 task_id="", stop=lambda: False, **hold.watch())
    t = threading.Thread(target=run)
    t.start()
    time.sleep(5)
    rec = IL.piece_reservations(root)[HOST]
    alive, why = R.remote_ended(facts, rec["runs"][0])
    print(f"실행 {rec['runs'][0]['run_id'][:8]} 조회 — 끝남={alive} · {why}")
    during = picks(root, facts)
    t.join()
    ended, why = R.remote_ended(facts, rec["runs"][0])
    print(f"원격 rc={got['rc']} 출력={got['out']!r} · 끝남={ended} · {why}")
    released = hold.finish()
    after = picks(root, facts)
    sure = not alive and ended and released and got["rc"] == 0 and got["out"] == "finished"
    print(f"실행 중 제외 {sum(not x for x in during)}/2 · 종료 뒤 선택 {sum(after)}/2")
    return [("실행 중 골조 분산 제외", not during[0]), ("실행 중 웨이파인더 제외", not during[1]),
            ("종료 뒤 골조 분산 선택", after[0]), ("종료 뒤 웨이파인더 선택", after[1]),
            ("실제 원격 조회가 실행 중·종료를 구분하고 확인 뒤 해제", sure)]


main(cases, "실제 워커")
