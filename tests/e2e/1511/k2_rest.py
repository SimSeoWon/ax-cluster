"""`#1511` K2 — 재현한 나머지 셋이 사라졌다: 값 없는 「재기동 뒤:」 · 실패 때 생략한 이름 · 저장하지 못했을 때의 안내.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1511/k2_rest.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1363"))
from common import Run                           # noqa: E402
from master import finish_check as FC            # noqa: E402
from master import issue_wrapup as W             # noqa: E402
from master import spec_cases as SC              # noqa: E402
from master import test_issue_wrapup as TW       # noqa: E402

ok = 0


def show(name: str, good: bool, detail: str) -> None:
    global ok
    ok += bool(good)
    print(f"{name}: {'맞음' if good else '틀림'} — {detail}")


line = "- K1 [E2E] x · 경로: tests/e2e/a.py · 입력: i · 기대: ok · 명령: /usr/bin/python3 tests/e2e/a.py"
whys = []
for tail in (" · 재기동 뒤:", " · 재기동 뒤: ", " · 재기동 뒤: 다시"):
    try:
        SC.check(f"## 완료 조건\n\n{line}{tail}\n")
        whys.append("")
    except SC.CaseError as e:
        whys.append(str(e))
show("값 없는 칸", "「다시」 만" in whys[0] and "「다시」 만" in whys[1] and not whys[2], whys[0])

w = TW.World(e2e=[{"id": "K2", "level": "E2E", "command": "c", "expect": "x", "rc": 1, "ok": False, "tail": ["x"]}])
w.e2e_skipped = ["K1", "K3"]
res, log = TW.go(w)
show("생략한 이름", res.rc == W.RC_FAIL and "생략 K1, K3" in log, log.splitlines()[-1])

with tempfile.TemporaryDirectory() as d:
    r = Run(Path(d))
    (r.lk / "case_preview.json").mkdir(parents=True)          # 장부 자리에 폴더를 둬 쓰지 못하게 한다
    said = []
    got = FC.run(7, repo=r.repo, getter=r.get, lock_root=r.lk, out=said.append)
    show("저장하지 못했을 때", got["ok"] and not got["stored"] and "마감 때 같은 검사를 다시" in said[-1]
         and "마감이 이 결과를 쓴다" not in said[-1], said[-1])
print(f"나머지 문제 {ok}/3")
sys.exit(0 if ok == 3 else 1)
