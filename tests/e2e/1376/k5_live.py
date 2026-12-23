"""`#1376` K5 — 실제 Redmine 에서 발행 → 끊김 → 이어서 발행 → 읽기 → 노트 → 닫기.

    k5_live.py            실제 Redmine(ax-cluster) — 시험 티켓 3개를 만들고 닫는다. 마감 도구가 돌린다.
    k5_live.py --fake     메모리 Redmine 에서 같은 흐름을 두 번(다시 돌린 경우 포함)

키가 고정이라 몇 번을 돌려도 티켓은 3개다. 두 번째부터는 닫힌 티켓을 찾아 이어 쓴다.
[주의] `#1381` 에서 부모 양식이 바뀌었다 — 실물 부모 #1378 은 옛 형식이라 실제 Redmine 으로는 다시 돌리지 않는다.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master")]
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import ticket_block as TB                            # noqa: E402
from master import tickets as TK                                 # noqa: E402

PROJECT, LIVE_ROOT, KEY = "ax-cluster", 1314, "e2e-1376"
REV = "02a3f8f96783a4d339919d14d122478d742a98b8"
NOTE = "#1376 K5 시험 노트"


def need(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"실패: {what}")


def tickets() -> list[tuple[str, TB.Parent | TB.Child]]:
    parent = TB.Parent(KEY, "#1376 공용 티켓 함수 시험이다. 실제 작업이 아니다.", "AXCluster", ".57", REV,
                       "1. 티켓을 만들고 닫는다")
    code = 'def f(a: int | None) -> str:\n    """시험_선언"""\n\n    ...'
    made = [("[시험 #1376] 부모 티켓", parent)]
    for name in "ab":
        items = (TB.Item("A1", "수정", "함수", ("master/__init__.py",), "def f(a: int | None)", "선언을 고친다.", code),
                 TB.Item("A2", "제거", "구간", ("a_b.py", "c_d.py"), "# *끝*", "지운다.\n\n- 남기는 것 없음"))
        made.append((f"[시험 #1376] 하위 티켓 {name}",
                     TB.Child(f"{KEY}:r1:{name}", 1, "task/e2e-1376/base", REV, f"task/e2e-1376/r1/{name}", items,
                              "이름을 바꾸지 않는다", "시험용")))
    return made


class Cut:
    """n 번째 생성에서 끊기는 Redmine. 나머지는 그대로 넘긴다."""

    def __init__(self, rm, at: int):
        self._rm, self._left = rm, at

    def __getattr__(self, name):
        return getattr(self._rm, name)

    def create_issue(self, *a, **kw):
        self._left -= 1
        return {"error": "일부러 끊음"} if self._left == 0 else self._rm.create_issue(*a, **kw)


def publish(rm) -> list[dict]:
    """차례로 발행하고 실패하면 거기서 멈춘다."""
    done: list[dict] = []
    for title, ticket in tickets():
        parent = done[0]["id"] if done else None
        done.append(TK.publish(ticket, title=title, project=PROJECT, parent_id=parent, rm=rm))
        if not done[-1]["ok"]:
            break
    return done


def ours(rm) -> dict[int, dict]:
    rows, why = TK.find(rm, f"key={KEY}", project=PROJECT)
    need(not why, f"조회 — {why}")
    return {r["id"]: r for r in rows if (m := TB.marker(r["description"])) and m.key.split(":")[0] == KEY}


def run(rm) -> None:
    before = ours(rm)
    cut = publish(Cut(rm, 3))
    if before:
        need(len(before) == 3 and all(x["ok"] and x["reused"] for x in cut), f"앞서 만든 티켓을 이어 쓴다 — {cut}")
    else:
        need([x["ok"] for x in cut] == [True, True, False] and cut[2]["step"] == "생성", f"셋째에서 끊긴다 — {cut}")
        need(len(ours(rm)) == 2, "끊긴 뒤 티켓은 둘이다")
    done = publish(rm)
    need(all(x["ok"] for x in done), f"다시 부르면 끝난다 — {done}")
    need([x["reused"] for x in done] == [True, True, bool(before)], f"빠진 것만 만든다 — {done}")
    ids = [x["id"] for x in done]
    need(sorted(ours(rm)) == sorted(ids) and len(set(ids)) == 3, "같은 키의 티켓이 더 생기지 않는다")

    got = [rm.get_issue(i) for i in ids]
    same = sum(TB.parse(g["description"]) == t for g, (_, t) in zip(got, tickets()))
    need([g["parent"] for g in got] == [None, ids[0], ids[0]], "부모가 붙어 있다")

    if not any(NOTE in j["notes"] for j in got[1]["journals"]):
        need(TK.note(ids[1], NOTE, rm=rm)["ok"], "노트")
    need(any(NOTE in j["notes"] for j in rm.get_issue(ids[1])["journals"]), "노트가 읽힌다")

    for i in reversed(ids):                            # 하위부터 — 열린 하위가 있으면 부모가 안 닫힌다
        if not ours(rm)[i]["closed"]:
            out = rm.update_issue(i, status_name="완료", done_ratio=100)
            need(not out.startswith("[주의]"), out)
    closed = sum(r["closed"] for r in ours(rm).values())
    print("티켓 " + " · ".join(f"#{i}" for i in ids) + (" (앞서 만든 것)" if before else " (새로 만듦)"))
    print(f"시험 티켓 {len(ids)}개 · 왕복 {same}/3 · {'모두 닫힘' if closed == 3 else f'닫힘 {closed}/3'}")
    need(same == 3 and closed == 3, "왕복과 닫힘")


def live_root(rm) -> None:
    """운영 웨이파인더 노드가 이어 쓰기 조회로 읽힌다(쓰지 않는다)."""
    from master import map_block as MB
    rows, why = TK.find(rm, f"root={LIVE_ROOT} type=작업 -->")
    nodes = [r for r in rows if MB.parse_node(r["description"]) == MB.NodeMarker(LIVE_ROOT, "작업")]
    need(not why and bool(nodes) and all(r["parent"] == LIVE_ROOT for r in nodes), f"운영 Root 조회 — {why or rows}")
    print(f"운영 Root #{LIVE_ROOT} 작업 노드 {len(nodes)}개 조회")


def fake():
    from test_tickets import FakeRM

    class Full(FakeRM):
        def get_issue(self, iid):
            return {"journals": [], **super().get_issue(iid)}

        def update_issue(self, iid, *, notes="", status_name="", done_ratio=None):
            if notes:
                self.issues[iid].setdefault("journals", []).append({"notes": notes})
            if status_name:
                self.issues[iid]["closed"] = True
            return f"레드마인 #{iid} 갱신"

    return Full()


if __name__ == "__main__":
    if "--fake" in sys.argv[1:]:
        memory = fake()
        run(memory)
        run(memory)
    else:
        from master import redmine
        live_root(redmine)
        run(redmine)
