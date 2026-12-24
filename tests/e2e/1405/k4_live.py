"""`#1405` K4 — 0단계 뒤에 사이클 2 를 열어 실제 워커(`.43`)와 실제 Redmine 시험 일감으로 끝까지 돈다.

이어진 클래스 셋(아이템 · 인벤토리 · 상점)의 선언을 0단계 티켓 하나로 만들어 머지한 뒤, 클래스마다 티켓 하나씩 셋으로
나눠 안쪽을 채우고 합쳐서 검사하고 머지한다. 합친 코드는 실제로 불러 값을 본다. 층2 검증도 실제로 부른다.
큐와 Git 원격은 임시 폴더에 있다. 시험 Root 하나와 하위 넷은 다시 돌릴 때 재사용한다.
"""
from __future__ import annotations

import importlib.util
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1396", HERE.parent / "1396/k4_live.py")
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)

from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.work import prefill, prefill_close, register, work_tickets  # noqa: E402
from master.work.branch_names import durable_branch  # noqa: E402

L, RIG, redmine, need = P.L, P.RIG, P.redmine, P.need
L.SCRATCH = "ax-e2e-1405"
WORK = P.WORK = "e2e-1405"
P.FIND = "ax-e2e-1405-root"
TITLE = P.TITLE = "#1405 시험 — 실제 작업이 아니다"
ROOT = P.ROOT = f"`#1405` 사이클 2 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n클래스 셋을 만든다."
JOBS = P.JOBS = {
    "item": ("Item", "물건 하나. __init__(name: str, value: int) 로 만든다. price() 는 값을 int 로 돌려준다.", []),
    "inventory": ("Inventory", "가진 물건을 센다. __init__(slots: int) 로 만들고 slots 는 물건 종류의 최대 수다. pkg.item 의 Item 을 "
                               "받는다. add(item, count) 는 자리가 없으면 False, 넣었으면 True 를 돌려준다. count(item) 은 "
                               "가진 수를 int 로 돌려준다.", ["item"]),
    "shop": ("Shop", "물건을 판다. __init__() 로 만든다. pkg.item 의 Item 과 pkg.inventory 의 Inventory 를 받는다. "
                     "buy(item, inventory) 는 Inventory.add 에 하나를 넣어 달라고 요청하고 그 결과를 bool 로 돌려준다.", ["inventory"]),
}
FILLS = {
    "item": "이름과 값을 저장한다. price() 는 값을 돌려준다.",
    "inventory": "add(item, count) 는 이미 가진 이름이면 수를 더한다. 새 이름인데 종류 수가 slots 에 닿았으면 넣지 않고 False 를 "
                 "돌려준다. count(item) 은 가진 수를 돌려주고 없으면 0 이다. 물건은 이름으로 구분한다.",
    "shop": "buy(item, inventory) 는 inventory.add(item, 1) 의 결과를 돌려준다.",
}
TRY = """
from pkg.item import Item
from pkg.inventory import Inventory
from pkg.shop import Shop
a, b, bag, shop = Item("a", 3), Item("b", 5), Inventory(1), Shop()
print(a.price(), shop.buy(a, bag), shop.buy(a, bag), bag.count(a), shop.buy(b, bag), bag.count(b))
"""
WANT = "3 True True 2 False 0"


def fills(*names) -> list[dict]:
    """클래스마다 하나. 선언이 이미 있으므로 서로 부르는 클래스도 따로 채운다."""
    names = names or tuple(JOBS)
    return [RIG.spec(name, classes=[JOBS[name][0]], separate=[n for n in names if n != name],
                     contracts="실패는 예외 대신 돌려주는 값으로 알린다. 저장은 하지 않는다.",
                     items=[{"id": "A1", "type": TB.CHANGE, "kind": "클래스", "files": [f"pkg/{name}.py"],
                             "target": f"class {JOBS[name][0]}", "todo": FILLS[name]}]) for name in names]


def refresh(rig, no: int, base: str) -> None:
    """지난 시험의 하위 티켓을 지금 코드가 만드는 본문으로 바꾼다 — 발행은 이미 있는 티켓의 본문을 고치지 않는다."""
    have = {TB.marker(r["description"]).key: i for i, r in L.ours(WORK).items()}
    data = rig.api("GET", f"/api/v1/works/{WORK}")["task_data"]
    for task_id, given in data.items():
        key = f"{WORK}:r{no}:{task_id}"
        if key in have:
            child = work_tickets._child(key, no, f"task/{WORK}/base", base, durable_branch(WORK, task_id, no), given)
            said = redmine.update_issue(have[key], description=TB.render(child))
            need(not said.startswith("[주의]"), said)


def tried(tree) -> dict:
    """합친 폴더에서 클래스 셋을 실제로 써 본다."""
    r = subprocess.run([sys.executable, "-B", "-c", TRY], cwd=tree, capture_output=True, text=True)
    got = r.stdout.strip()
    return {"passed": got == WANT, "summary": f"실행 결과 {got}" if got else r.stderr.strip()[-300:]}


def run(rig, facts, no: int) -> list[dict]:
    """이 사이클의 조각을 모두 끝낸다. 검사가 막으면 다시 맡긴다."""
    for _ in range(3):
        L.dispatch(rig, facts, WORK)
        tasks = [t for t in rig.tasks() if t["round"] == no]
        if all(t["status"] not in ("pending", "needs_revision") for t in tasks):
            break
    need(all(t["status"] == "verified" for t in tasks),
         f"사이클 {no} 조각 — {[(t['status'], t.get('fail_reason'), str(t.get('fail_detail'))[:300]) for t in tasks]}")
    return tasks


def close(rig, build, opinion: str) -> dict:
    repo = rig.paths().repo
    ready = prefill_close.load(repo, WORK, api=rig.api, rm=redmine)
    print(ready.text() + "\n")
    if ready.cycle.phase != TB.PREFILL:
        passed, said = prefill_close.trial(repo, ready, build_fn=build, api=rig.api)
        print(said + "\n")
        need(passed and rig.heads()[ready.branch] == ready.tip, said)
    got = prefill_close.merge(repo, WORK, seen=ready.seen, opinion=opinion, build_fn=build, api=rig.api, rm=redmine)
    need(got["ok"], f"머지 — {got['why']}")
    return got


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = P.root()
    args = {"title": TITLE, "original_request": "#1405 사이클 2 시험이다. 실제 작업이 아니다.", "redmine": redmine,
            "prefill": True, "parent_issue": parent}
    with tempfile.TemporaryDirectory(prefix="ax-1405-") as td, RIG.Rig(Path(td), work_id=WORK).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:
        need(rig.register(P.specs(), draft=rig.register(P.specs(), **args).draft.id, **args).ok, "0단계 등록")
        refresh(rig, 1, rig.main)
        run(rig, facts, 1)
        zero = close(rig, P.build, "시험 — 선언이 맞다")

        def improve(given, draft=""):
            return register.improve_work(
                WORK, [register.TaskSpec(**s) for s in given], round=2, paths=rig.paths(), queue_url=RIG.QUEUE, poster=rig.post,
                patch=rig.patch_, getter=lambda url: rig._call("GET", url.removeprefix(RIG.QUEUE)), redmine=redmine, draft=draft)

        was = redmine.get_issue(parent)["description"]
        less, draft = improve(fills("item", "inventory")).draft, improve(fills()).draft
        need(any("Shop.buy" in d for d in less.left) and not draft.left, f"빠진 함수 — {less.left} · {draft.left}")
        need([t["names"] for t in draft.tickets] == [[n] for n in JOBS], f"초안 — {draft.tickets}")
        need(rig.work(WORK)["round"] == 1 and redmine.get_issue(parent)["description"] == was, "초안이 무언가를 썼다")
        need(improve(fills(), draft.id).ok, "사이클 2 등록")
        refresh(rig, 2, zero["end_rev"])
        tasks = run(rig, facts, 2)
        got = close(rig, tried, "시험 — 결과가 맞다")
        files = {f"pkg/{n}.py": RIG.git(rig.bare, "show", f"{got['end_rev']}:pkg/{n}.py") + "\n" for n in JOBS}
        attempts, untouched = [t["attempt_count"] for t in tasks], rig.heads()["main"] == rig.main
    body = redmine.get_issue(parent)["description"]
    cycles = CB.read(body).cycles
    kids = {w.issue: redmine.get_issue(w.issue) for c in cycles for w in c.works}
    under = all(k.get("parent") == parent for k in kids.values())
    said = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not said.startswith("[주의]"), said)
    good = {
        "앞 기록 보존": (cycles[0].phase, cycles[0].state, cycles[0].end_rev) == (TB.PREFILL, CB.DONE, zero["end_rev"]),
        "하위 셋": len(cycles) == 2 and len(cycles[1].works) == 3 and under,
        "빈 함수 없음": not prefill.empty(files),
        "main 그대로": untouched,
        "Root 본문 그대로": TB._lf(body).startswith(ROOT),
        "모두 닫힘": all(k["status"] == TK.CLOSED for k in [*kids.values(), redmine.get_issue(parent)]),
        "사이클 2 끝남": (cycles[-1].no, cycles[-1].state, cycles[-1].end_rev) == (2, CB.DONE, got["end_rev"]),
    }
    print(f"Root #{parent} · 하위 {', '.join(f'#{i}' for i in kids)} · 사이클 2 시도 {attempts}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("사이클 2 완료" if all(good.values()) else "사이클 2 를 끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
