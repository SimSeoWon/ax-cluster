"""`#1503` K1 — 저장소 밖 파일의 검사 실패를 플랜 대상과 대조하는가.

임시 실패 장부에 실제 기록 함수로 적고, 메모리 일감의 플랜으로 시작 판정을 낸다. Redmine 과 운영 장부에 쓰지 않는다.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import interview_ledger as L            # noqa: E402
from master import plan_block as PB                 # noqa: E402
from master import plan_tools as PT                 # noqa: E402

HOME, OPS = str(Path.home()), "/home/sim/ax-cluster"
BOX = f"{HOME}/ax-scratch/9"
CHANGED = ["master/a.py", ".agents/skills/x.md"]
GO, STOP = "next", "stop"
# (이름, 플랜 대상 칸들, 실패 경로들, 기대)
CASES = [
    ("대상에 똑같이 있다", [f"{BOX}/k.py"], [f"{BOX}/k.py"], GO),
    ("(신규)와 가운뎃점이 붙은 대상 (#1473)", [f"{BOX}/a.py(신규) · {BOX}/k.py(신규) · 사이클 기록 코드(읽기만)"], [f"{BOX}/k.py"], GO),
    ("백틱으로 감싼 대상", [f"`{BOX}/k.py`"], [f"{BOX}/k.py"], GO),
    ("~ 로 적은 대상", ["~/ax-scratch/9/k.py"], [f"{BOX}/k.py"], GO),
    ("~ 로 적은 실패 경로", [f"{BOX}/k.py"], ["~/ax-scratch/9/k.py"], GO),
    ("끝난 태스크의 대상", [f"{BOX}/k.py", "master/a.py"], [f"{BOX}/k.py"], GO),
    ("뒤 태스크의 대상", ["master/a.py", f"{BOX}/k.py"], [f"{BOX}/k.py"], GO),
    ("폴더 안 파일 — 끝에 / 가 있다 (#1355)", [f"{BOX}/"], [f"{BOX}/k.py"], GO),
    ("폴더 안의 폴더 — 끝에 / 가 없다 (#1356)", [BOX], [f"{BOX}/out/run1"], GO),
    ("저장소 파일과 대상인 바깥 파일", [f"{BOX}/k.py"], ["master/a.py", f"{BOX}/k.py"], GO),
    ("저장소 안 변경 파일", ["master/a.py"], ["master/a.py"], GO),
    ("./ 가 붙은 저장소 파일", ["master/a.py"], ["./master/a.py"], GO),
    ("점으로 시작하는 저장소 폴더", ["master/a.py"], [".agents/skills/x.md"], GO),
    ("대상에 없는 바깥 파일", ["master/a.py"], [f"{BOX}/k.py"], STOP),
    ("같은 폴더의 다른 파일만 대상", [f"{BOX}/a.py"], [f"{BOX}/k.py"], STOP),
    ("이름이 앞부분만 같은 폴더", [BOX], [f"{BOX}9/k.py"], STOP),
    ("이름만 적은 대상 (#1354)", ["k.py"], [f"{BOX}/k.py"], STOP),
    ("(읽기만) 대상", [f"{BOX}/k.py(읽기만)"], [f"{BOX}/k.py"], STOP),
    ("고칠 폴더 안의 (읽기만) 파일", [f"{BOX}/ · {BOX}/k.py (읽기만)"], [f"{BOX}/k.py"], STOP),
    ("맨 위 단계 폴더", ["/tmp"], ["/tmp/k.py"], STOP),
    ("홈 폴더", [HOME], [f"{BOX}/k.py"], STOP),
    ("홈의 위 폴더", ["/home/"], [f"{BOX}/k.py"], STOP),
    ("운영 저장소 파일을 전체 경로로", [f"{OPS}/master/b.py"], [f"{OPS}/master/b.py"], STOP),
    (".. 로 대상 폴더를 벗어난다", [BOX], [f"{BOX}/../8/k.py"], STOP),
    ("../ 로 시작하는 경로", ["master/a.py"], ["../master/a.py"], STOP),
    ("대상인 바깥 파일과 아닌 파일", [f"{BOX}/k.py"], [f"{BOX}/k.py", "/etc/x/y.conf"], STOP),
    ("저장소 안 안 바뀐 파일", ["master/b.py"], ["master/b.py"], STOP),
    ("경로 없음", [f"{BOX}/k.py"], [], STOP),
]


def body(cells) -> str:
    states = [("완료", "근거")] * (len(cells) - 1) + [("대기", "")]
    tasks = [PB.IssuePlanTask(f"T{n}", state, "목표", target=cell, evidence=why)
             for n, (cell, (state, why)) in enumerate(zip(cells, states), 1)]
    if len(cells) == 2 and "/k.py" in cells[1]:                       # 뒤 태스크의 대상 — 앞 태스크가 아직 대기다
        tasks[0].state, tasks[0].evidence = "대기", ""
    return PB.append("## 스펙\n\n글\n", tasks)


def verdict(cells, paths, *, changes=CHANGED, getter=None) -> tuple[str, list]:
    text = body(cells)
    with tempfile.TemporaryDirectory() as root:
        L.record_check(root, 9, "K", 1, paths=paths)
        got = PT.start(9, project="AXCluster", getter=getter or (lambda n: {"id": 9, "subject": "s", "description": text}),
                       kind_of=lambda p: "code", materials=False, failures=L.open_failures(root, 9),
                       changes=changes if callable(changes) else (lambda *_: changes))
    return got["verdict"], got.get("detail") or []


def main() -> int:
    rows = [(name, want, verdict(cells, paths)[0]) for name, cells, paths, want in CASES]
    rows.append(("변경 목록을 모른다", STOP, verdict([f"{BOX}/k.py"], [f"{BOX}/k.py"], changes=lambda *_: None)[0]))
    calls = []

    def once(n):                                                     # 두 번째 읽기부터 실패한다
        calls.append(n)
        return {"error": "끊김"} if len(calls) > 1 else {"id": 9, "subject": "s", "description": body([f"{BOX}/k.py"])}

    rows.append(("플랜을 다시 읽지 못했다", STOP, verdict([f"{BOX}/k.py"], [f"{BOX}/k.py"], getter=once)[0]))
    said = verdict([f"{BOX}/k.py"], [f"{BOX}/k.py"])[1]
    rows.append(("고치고 다시 검사하라는 안내에 전체 경로가 있다", True, any(f"({BOX}/k.py)" in d and "record_check" in d for d in said)))
    for name, want, got in rows:
        print(f"{'맞음' if want == got else '안 됨'} · {name} · 기대 {want} · 실제 {got}")
    good = sum(want == got for _n, want, got in rows)
    print(f"{good}/{len(rows)}")
    return 0 if good == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
