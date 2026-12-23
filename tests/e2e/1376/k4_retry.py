"""`#1376` K4 — 끊긴 웨이파인더 선점을 다시 부르면 일감이 늘지 않고, 애매하면 멈추는가.

메모리 Redmine 에서 돈다. 끊는 자리는 둘이다: 일감을 만든 뒤 관계를 거는 중, 지도(Root 본문)에 적는 중.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master")]

import test_wayfinder as T                                       # noqa: E402

WF, MB, ROOT = T.WF, T.MB, T.ROOT
SPECS = [{"key": "a", "title": "조사 하나", "type": "프리필", "parent": "Root", "deps": [], "summary": ""},
         {"key": "b", "title": "조사 둘", "type": "프리필", "parent": "Root", "deps": [], "summary": ""},
         {"key": "w", "title": "구현", "type": "작업", "parent": "Root", "deps": ["a", "b"], "summary": "한다"}]


def quiet(_line: str) -> None:
    pass


def claim(rm, node: str) -> dict:
    return WF.claim(ROOT, node, "codex", rm=rm, logf=quiet)


def ready():
    """선행 둘이 끝나 P3(구현)을 집을 수 있는 지도 — 실패 셈은 여기서부터 다시 센다."""
    rm = T._fresh()
    T._build(rm, "목적", SPECS)
    for key in ("P1", "P2"):
        nid = claim(rm, key)["id"]
        rm.issues[nid]["status"] = "완료"
        WF.on_node_closed(nid, rm=rm, logf=quiet)
        T._judge_none(rm)
    rm.counts.clear()
    return rm


def interrupted(call: str, nth: int):
    rm = ready()
    rm.fail[call] = nth
    out = claim(rm, "P3")
    assert not out["ok"] and len(out["created"]) == 1, out
    rm.fail.clear()
    return rm, out["created"][0]


def resumed(call: str, nth: int) -> bool:
    rm, left = interrupted(call, nth)
    rm.issues[left]["description"] += "\n사람이 덧붙인 글\n"
    body, count = rm.issues[left]["description"], len(rm.issues)
    out = claim(rm, "P3")
    rels = sorted(r["issue_id"] for r in rm.relations if r["issue_to_id"] == left)
    node = MB.parse(rm.issues[ROOT]["description"]).node(left)
    return (out["ok"] and out["id"] == left and out["created"] == [] and out["reused"] is True
            and len(rm.issues) == count and rm.issues[left]["description"] == body
            and rels == sorted(node.deps) and len(rels) == 2 and node.state == "작업중"
            and "이어 씀" in rm.issues[ROOT]["journals"][-1]["notes"] and WF.check(ROOT, rm=rm, logf=quiet)["ok"])


def stops(change, needle: str) -> bool:
    rm, left = interrupted("update_issue", 1)
    change(rm, left)
    before, writes = len(rm.issues), len(rm.writes())
    out = claim(rm, "P3")
    return (not out["ok"] and needle in out["why"] and out["created"] == []
            and len(rm.issues) == before and len(rm.writes()) == writes)


def fresh_when(change) -> bool:
    """다섯 조건 가운데 하나라도 어긋나면 남의 일감이다 — 새로 만든다."""
    rm, left = interrupted("update_issue", 1)
    change(rm, left)
    out = claim(rm, "P3")
    return out["ok"] and out["id"] != left and out["created"] == [out["id"]] and "reused" not in out


def edit(left_key: str, value):
    return lambda rm, left: rm.issues[left].update({left_key: value(rm.issues[left][left_key])})


def main() -> int:
    again = [resumed("create_relation", 2), resumed("update_issue", 1)]
    two = stops(lambda rm, left: rm.issues.update({7777: dict(rm.issues[left])}), "#7777")
    other = {
        "조회 실패면 멈춤": stops(lambda rm, _: rm.fail.update(find_issues=1), "HTTP 500"),
        "부모가 다르면 멈춤": stops(edit("parent", lambda _: None), "부모가 Root"),
        "표지가 깨졌으면 멈춤": stops(edit("description", lambda d: d + d), "표지가 깨졌다"),
        "다른 제목": fresh_when(edit("subject", lambda s: s + " 2")),
        "다른 타입": fresh_when(edit("description", lambda d: d.replace("type=작업", "type=검증"))),
        "다른 Root": fresh_when(edit("description", lambda d: d.replace(f"root={ROOT}", "root=5"))),
        "닫힌 일감": fresh_when(edit("status", lambda _: "완료")),
    }
    for name, ok in other.items():
        print(f"{'통과' if ok else '실패'} {name}")
    print(f"이어 쓰기 {sum(again)}/2 · 후보 둘 {'멈춤' if two else '안 멈춤'}")
    return 0 if all(again) and two and all(other.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
