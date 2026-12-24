"""`#1396` K4 — 0단계 한 사이클을 실제 워커(`.43`)와 실제 Redmine 시험 일감으로 끝까지 돈다.

이어진 클래스 셋(아이템 · 인벤토리 · 상점)과 관계없는 하나(시계)를 준다. 초안 → 확정 → Root 바로 아래 하위 둘 → 워커가
선언만 커밋 → 선언 확인 → 머지 → 0단계 끝남과 하위 티켓 닫힘까지 본다. 층2 검증도 실제로 부른다.
큐와 Git 원격은 임시 폴더에 있고, 연결 방법은 `#1386` 의 시험과 같다. 시험 Root 하나와 하위 둘은 다시 돌릴 때 재사용한다.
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
_spec = importlib.util.spec_from_file_location("ax_e2e_1386", HERE.parent / "1386/k4_live.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

from master import cycle_block as CB                # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.work import prefill, prefill_close, work_tickets  # noqa: E402
from master.work.branch_names import durable_branch  # noqa: E402

RIG, redmine, need = L.RIG, L.redmine, L.need
L.SCRATCH = "ax-e2e-1396"
WORK, FIND = "e2e-1396", "ax-e2e-1396-root"
TITLE = "#1396 시험 — 실제 작업이 아니다"
ROOT = f"`#1396` 0단계 시험에 쓰는 일감이다({FIND}). 실제 작업이 아니다.\n\n## 문제\n\n클래스 넷을 만든다."
JOBS = {
    "item": ("Item", "물건 하나. 이름(str)과 값(int)을 만들 때 받는다. price() 는 값을 int 로 돌려준다.", []),
    "inventory": ("Inventory", "가진 물건을 센다. pkg.item 의 Item 을 받는다. add(item, count) 는 자리가 없으면 False, "
                               "넣었으면 True 를 돌려준다.", ["item"]),
    "shop": ("Shop", "물건을 판다. pkg.item 의 Item 과 pkg.inventory 의 Inventory 를 받는다. buy(item, inventory) 는 "
                     "Inventory.add 에 요청하고, 담지 못했으면 False 를 돌려준다.", ["inventory"]),
    "clock": ("Clock", "지금 시각을 준다. now() 는 초를 float 로 돌려준다.", []),
}


def specs() -> list[dict]:
    return [RIG.spec(name, classes=[cls], depends_on=deps, contracts="실패는 예외 대신 돌려주는 값으로 알린다. 저장은 하지 않는다.",
                     items=[{"id": "A1", "type": "신규", "kind": "클래스", "files": [f"pkg/{name}.py"],
                             "target": f"class {cls}", "todo": todo}])
            for name, (cls, todo, deps) in JOBS.items()]


def root() -> int:
    """시험 Root 를 처음 상태로 둔다. 없으면 만든다."""
    got = redmine.find_issues(FIND, project="ax-cluster")
    need(not got.get("error"), f"Root 조회 — {got.get('error')}")
    found = [i for i in got["issues"] if i["subject"] == TITLE]
    need(len(found) < 2, f"시험 Root 가 여럿이다 — {[i['id'] for i in found]}")
    if not found:
        made = redmine.create_issue(TITLE, ROOT, project="ax-cluster")
        need(bool(made.get("id")), f"Root 만들기 — {made}")
        return made["id"]
    iid = found[0]["id"]
    for i in (iid, *sorted(set(L.ours(WORK)) - {iid})):        # 부모부터 연다
        said = redmine.update_issue(i, status_name="신규", **({"description": ROOT} if i == iid else {}))
        need(not said.startswith("[주의]"), said)
    return iid


def refresh(rig) -> None:
    """지난 시험의 하위 티켓을 지금 코드가 만드는 본문으로 바꾼다 — 발행은 이미 있는 티켓의 본문을 고치지 않는다."""
    have = {TB.marker(r["description"]).key: i for i, r in L.ours(WORK).items()}
    for t in rig.tasks():
        key = f"{WORK}:r1:{t['task_id']}"
        if key in have:
            child = work_tickets._child(key, 1, f"task/{WORK}/base", rig.main, durable_branch(WORK, t["task_id"], 1), t["task_data"])
            said = redmine.update_issue(have[key], description=TB.render(child))
            need(not said.startswith("[주의]"), said)


def build(tree) -> dict:
    """머지한 폴더에서 네 모듈을 실제로 불러 본다."""
    code = "; ".join(f"from pkg.{n} import {c}" for n, (c, *_) in JOBS.items())
    r = subprocess.run([sys.executable, "-B", "-c", code], cwd=tree, capture_output=True, text=True)
    return {"passed": r.returncode == 0, "summary": (r.stderr or "모듈 넷을 불러왔다").strip()[-300:]}


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = root()
    args = {"title": TITLE, "original_request": "#1396 0단계 시험이다. 실제 작업이 아니다.", "redmine": redmine,
            "prefill": True, "parent_issue": parent}
    with tempfile.TemporaryDirectory(prefix="ax-1396-") as td, RIG.Rig(Path(td), work_id=WORK).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:
        was = redmine.get_issue(parent)["description"]
        draft = rig.register(specs(), **args).draft
        need(draft and [t["names"] for t in draft.tickets] == [["item", "inventory", "shop"], ["clock"]], f"초안 — {draft}")
        need(not rig.idx.works and list(rig.heads()) == ["main"] and redmine.get_issue(parent)["description"] == was,
             "초안이 무언가를 썼다")
        need(rig.register(specs(), draft=draft.id, **args).ok, "등록")
        refresh(rig)
        for _ in range(3):                                  # 검사가 막으면 다시 맡긴다
            L.dispatch(rig, facts, WORK)
            if all(t["status"] not in ("pending", "needs_revision") for t in rig.tasks()):
                break
        tasks = rig.tasks()
        need(all(t["status"] == "verified" for t in tasks),
             f"조각 — {[(t['status'], t.get('fail_reason'), str(t.get('fail_detail'))[:300]) for t in tasks]}")
        repo = rig.paths().repo
        ready = prefill_close.load(repo, WORK, api=rig.api, rm=redmine)
        print(ready.text())
        early = prefill_close.merge(repo, WORK, seen="", opinion="시험", build_fn=build, api=rig.api, rm=redmine)
        need(not early["ok"] and rig.heads()[ready.branch] == rig.main, "확인 값 없이 머지했다")
        got = prefill_close.merge(repo, WORK, seen=ready.seen, opinion="시험 — 선언이 맞다", build_fn=build, api=rig.api,
                                  rm=redmine)
        need(got["ok"], f"머지 — {got['why']}")
        files = {f"pkg/{n}.py": RIG.git(rig.bare, "show", f"{got['end_rev']}:pkg/{n}.py") + "\n" for n in JOBS}
        attempts = [t["attempt_count"] for t in tasks]
    body = redmine.get_issue(parent)["description"]
    cycle = CB.read(body).cycles[-1]
    kids = {w.issue: redmine.get_issue(w.issue) for w in cycle.works}
    bad = prefill.check(files, lambda _p: "")
    names = {d.name for d in prefill.declared(files, lambda _p: "")}
    empty = not bad and {"Item.price", "Inventory.add", "Shop.buy", "Clock.now"} <= names
    kept = TB._lf(body).startswith(ROOT)
    under = all(k.get("parent") == parent for k in kids.values())
    done = (cycle.phase, cycle.state, cycle.end_rev) == (TB.PREFILL, CB.DONE, got["end_rev"])
    said = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not said.startswith("[주의]"), said)
    closed = all(k["status"] == TK.CLOSED for k in [*kids.values(), redmine.get_issue(parent)])
    korean = all(any("가" <= c <= "힣" for c in d.about) for d in prefill.declared(files, lambda _p: ""))
    print(f"Root #{parent} · 하위 {', '.join(f'#{i}' for i in kids)} · 시도 {attempts} · Root 본문 {'그대로' if kept else '바뀜'}"
          f" · 하위 위치 {'Root 바로 아래' if under else '다름'} · 설명 {'한글' if korean else '한글이 아닌 것이 있다'}")
    print(f"하위 {len(kids)}개 · {'새 함수 전부 비어 있음' if empty else f'비어 있지 않음 {bad or names}'} · "
          f"{'0단계 끝남' if done else f'0단계 {cycle.state}'} · {'모두 닫힘' if closed else '열린 티켓이 있다'}")
    return 0 if len(kids) == 2 and empty and done and closed and kept and under else 1


if __name__ == "__main__":
    raise SystemExit(main())
