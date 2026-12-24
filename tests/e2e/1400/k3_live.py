"""`#1400` K3 — 실제 Redmine 시험 Root 에서 노드 제목을 바꾸고, 막힘 → 갱신 → 재검증 표 → 다음 선점까지 간다.

시험 Root 하나와 노드 셋을 쓴다. 없으면 만들고, 있으면 처음 상태로 되돌려 다시 쓴다. 일감은 늘 닫힌 채로 둔다.
도구는 세션이 부르는 MCP 함수 그대로다. 실행: .venv/bin/python tests/e2e/1400/k3_live.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")   # 일감 잠금과 Root 잠금은 운영 장부로 본다

from master import map_block as MB, redmine                        # noqa: E402
from master import wayfinder as WF                                 # noqa: E402
from master.projects import mcp_server as MCP                      # noqa: E402

FIND = "ax-e2e-1400-root"
TITLE = "#1400 시험 — 실제 작업이 아니다"
NODES = ("시험 노드 하나", "시험 노드 둘", "시험 노드 셋")
INTRO = f"`#1400` 노드 갱신 시험에 쓰는 일감이다({FIND}). 실제 작업이 아니다.\n"


def need(ok: bool, what: str) -> None:
    if not ok:
        raise SystemExit(f"실패 — {what}")


def write(iid: int, **kw) -> None:
    out = str(redmine.update_issue(iid, **kw))
    need(not out.startswith("[주의]"), f"#{iid} 쓰기 — {out}")


def call(tool, *args, **kw) -> dict:
    return json.loads(getattr(MCP, f"wayfinder_{tool}_tool")(*args, **kw))


def prepare() -> tuple[int, list[int]]:
    """시험 일감을 처음 상태로 둔다 → (Root, 노드 셋). 앞의 둘은 완료, 셋째는 Frontier 다."""
    got = redmine.find_issues(FIND, project="ax-cluster")
    need(not got.get("error"), f"Root 조회 — {got.get('error')}")
    found = [i["id"] for i in got["issues"] if i["subject"] == TITLE]
    need(len(found) < 2, f"시험 Root 가 여럿이다 — {found}")
    if found:
        root = found[0]
    else:
        made = redmine.create_issue(TITLE, INTRO, project="ax-cluster")
        need(bool(made.get("id")), f"Root 만들기 — {made}")
        root = made["id"]
    got = redmine.find_issues(f"ax:node v=1 root={root} ", project="ax-cluster")
    need(not got.get("error"), f"노드 조회 — {got.get('error')}")
    nodes = sorted(i["id"] for i in got["issues"] if i["parent"] == root)
    for title in NODES[len(nodes):]:                              # 지난 시험이 만들다 만 것부터 이어 만든다
        nid, why = WF._create_node_issue(redmine, root_id=root, title=title, type_="작업", summary="시험 설명",
                                         parent_id=root, version="", project="", log=WF._log_of(None))
        need(bool(nid) and not why, f"노드 만들기 — {why}")
        nodes.append(nid)
    need(len(nodes) == 3, f"시험 노드가 셋이 아니다 — {nodes}")
    block = MB.MapBlock(destination="시험이 끝까지 돈다", diagram="", nodes=[
        MB.MapNode(nid, title, "작업", None, state, [], "", "옛 요약")
        for nid, title, state in zip(nodes, NODES, ("완료", "완료", "대기"))])
    write(root, description=MB.put(INTRO, WF.compute_states(block)))
    for nid, title in zip(nodes, NODES):
        write(nid, subject=title, status_name="완료", done_ratio=100,
              description=MB.put_node("시험 설명", MB.NodeMarker(root, "작업")))
    write(root, status_name="완료", done_ratio=100)
    return root, nodes


def main() -> int:
    root, (a, b, c) = prepare()
    print(f"시험 Root #{root} · 노드 #{a} #{b} #{c}")
    need(call("status", root)["check"]["ok"], "처음 대조")
    new = f"바뀐 시험 노드 {int(time.time())}"
    write(a, subject=new)
    st = call("status", root)
    need(st["next"]["kind"] == "renew" and st["check"]["title_gaps"][0]["id"] == a, f"차이 알림 — {st}")
    out = call("claim", root, c, "claude")
    need(not out["ok"] and "ax-wayfinder-renew" in out["why"], f"선점 막기 — {out}")
    print("1 제목 차이를 알리고 다음 노드 선점을 막았다")

    p = call("renew_propose", root, a, summary="새 요약", description="바뀐 설명", reason="시험에서 내용을 바꿨다")
    need(p.get("ok") and p["proposal"]["reverify"] == [a, b], f"전후 보기 — {p}")
    need(WF.load(root).node(a).title == NODES[0], "전후 보기가 지도를 바꿨다")
    out = call("renew_apply", root, p["proposal"], "시험 동의")
    need(out.get("ok"), f"적용 — {out}")
    block, issue = WF.load(root), redmine.get_issue(a)
    need(block.node(a).title == new and block.node(a).summary == "새 요약", "지도 제목과 요약")
    need("바뀐 설명" in issue["description"] and MB.parse_node(issue["description"]).root == root, "일감 본문과 표지")
    need([block.node(x).state for x in (a, b)] == ["재검증"] * 2, "완료 노드 전부 재검증")
    need(all(redmine.get_issue(x)["status"] == "완료" for x in (a, b)), "닫힌 일감 유지")
    print("2 일감과 지도가 함께 바뀌고 완료 노드가 모두 재검증이 됐다")

    rows = [{"node": x, "verdict": "맞음", "evidence": "시험 확인"} for x in (a, b)]
    out = call("renew_review", root, rows, True, "시험 동의")
    need(out.get("ok") and [WF.load(root).node(x).state for x in (a, b)] == ["완료"] * 2, f"재검증 표 — {out}")
    out = call("claim", root, c, "claude")
    need(out.get("ok"), f"다음 노드 선점 — {out}")
    print("3 표 하나로 완료로 돌아가고 다음 노드를 선점했다")
    need(all(redmine.get_issue(x)["status"] == "완료" for x in (root, a, b, c)), "시험 일감이 모두 닫힘")
    print("K3 통과 — 막힘 확인 · 지도 제목 새것 · 재검증 뒤 전부 완료 · 다음 선점 통과 · 모두 닫힘")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
