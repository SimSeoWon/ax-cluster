"""웨이파인더 흐름 화면 (`/wayfinder-flow`, `#1081`).

검증하는 것:

    ① 자립형이다 — 외부 자원 0 · 인라인 SVG · 단계 팝업 스크립트 하나
    ② 흐름이 스펙대로다 — 레인 4 · 단계 10 · 고리 2 · 단계마다 상세 하나
    ③ 🔴 **사실을 지어내지 않는다** — 노드 타입·상태·브랜치 규칙이 코드 상수에서 온다
    ④ 사람 게이트 셋(지도 등록 · 새 노드 등록 · 마감)과 단독 처리 갈래를 말한다
    ⑤ 🔴 **토큰·절대경로·IP 가 없다** (이 포트는 무인증 공개다)
    ⑥ 좌측 목록·허브 플로우차트 표·앱 라우트가 이 화면을 가리킨다

`.venv/bin/python master/test_wayfinder_flow_page.py`
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import map_block as MB                                # noqa: E402
from master import wayfinder_branches as WB                       # noqa: E402
from master.webui import app as APP                               # noqa: E402
from master.webui import flow_guide as FG                         # noqa: E402
from master.webui import nav as NAV                               # noqa: E402
from master.webui import onboarding_hub as HUB                    # noqa: E402
from master.webui import wayfinder_flow as WF                     # noqa: E402

PASS = FAIL = 0
ROUTE = "/wayfinder-flow"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def test_자립형():
    h = WF.render()
    check("① 한 화면이 한 파일이다", h.startswith("<!doctype html") and h.endswith("</html>"))
    check("① 인라인 스크립트 하나, 외부 src 없음", h.count("<script>") == 1 and not
          re.search(r"<script\b[^>]*\bsrc\s*=", h, re.IGNORECASE))
    check("① 외부 스타일·이미지·iframe 없음",
          not re.search(r'rel="stylesheet"|<img|<iframe', h))
    check("① 외부 URL 없음", "://" not in h)
    check("① SVG 가 인라인 하나다", h.count("<svg") == 1)


def test_흐름이_스펙대로다():
    g = FG.load("wayfinder")
    check("② 레인 4", [l.key for l in g.lanes] == ["person", "master", "redmine", "git"],
          str([l.key for l in g.lanes]))
    check("② 단계 10", len(g.stages) == 10, str(len(g.stages)))
    order = [s.key for s in g.stages]
    back = [(e.source, e.target) for e in g.edges if order.index(e.target) < order.index(e.source)]
    check("② 고리 둘 — 새 노드→Frontier · 다음 사이클→브랜치",
          sorted(back) == [("cycle", "branch"), ("learn", "frontier")], str(back))
    check("② 단독 처리 갈래가 선점에서 나간다",
          any(e.source == "claim" and e.target == "learn" and "단독" in e.label for e in g.edges))
    h = WF.render()
    targets = re.findall(r'href="#(wayfinder-stage-[a-z-]+)"', h)
    details = re.findall(r'class="flow-detail" id="([^"]+)"', h)
    check("② 단계마다 상세 하나", len(set(targets)) == 10 and sorted(set(targets)) == sorted(details),
          f"{len(set(targets))} / {len(details)}")
    check("② 팝업 대화상자 하나", h.count('<dialog class="flow-dialog"') == 1)


def test_사실은_코드에서_온다():
    h = WF.render()
    check("③ 노드 타입 전부", all(t in h for t in MB.NODE_TYPES), str(MB.NODE_TYPES))
    check("③ 노드 상태 전부", all(s in h for s in MB.STATES), str(MB.STATES))
    child = WB.child_branch(962, 1, 1081)
    shape = f"{WB.PREFIX}/&lt;R&gt;/r&lt;k&gt;/n&lt;N&gt;"
    check("③ 자식 브랜치 규칙이 코드와 같은 모양",
          shape in h and re.fullmatch(rf"{re.escape(WB.PREFIX)}/\d+/r\d+/n\d+", child) is not None,
          child)
    check("③ Root 브랜치 규칙이 코드와 같은 모양",
          f"{WB.PREFIX}/&lt;R&gt;/root" in h and WB.root_branch(962) == f"{WB.PREFIX}/962/root")
    # 상수가 바뀌면 화면도 바뀐다 — 화면이 자기 값을 따로 적지 않았다는 증거
    with patch.object(MB, "NODE_TYPES", ("조사", "구현")), patch.object(MB, "STATES", ("가", "나")):
        g = FG.load("wayfinder")
        text = " ".join(s.consumes for s in g.stages)
        check("③ 흐름 Markdown 자리표시자가 상수를 따른다", "조사 · 구현" in text and "가 · 나" in text, text[:120])


def test_게이트와_갈래():
    h = WF.render()
    for gate in ("지도 등록", "새 노드 등록", "마감"):
        check(f"④ 사람 게이트 「{gate}」", f"<b>{gate}</b>" in h)
    check("④ 목적지는 알고 길을 모를 때라는 정의", "가는 길을 모를 때" in h)
    check("④ 단독 처리 설명", "<h2>단독 처리</h2>" in h)
    check("④ 분산 작업과의 차이를 링크로", '<a href="/distributed-work">분산 작업</a>' in h)


def test_민감정보_없음():
    h = WF.render()
    check("⑤ IP 없음", not re.search(r"(?:\d{1,3}\.){3}\d{1,3}", h))
    check("⑤ 절대경로 없음", not re.search(r"/(?:home|root|etc|tmp|var|mnt|srv|Users)/", h))
    check("⑤ 토큰·키 없음", not re.search(r"(?i)bearer\s+\S+|api[_ -]?key\s*[:=]|token\s*[:=]", h))


def test_연결():
    on = re.findall(r'<a class="item on" href="([^"]+)"', WF.render())
    check("⑥ 좌측 목록에서 이 화면만 on", on == [ROUTE], str(on))
    check("⑥ 좌측 목록 가이드 묶음에 있다", any(p == ROUTE for p, _n, _d in NAV._GUIDE_ITEMS))
    check("⑥ 앱이 공개 경로로 서빙한다", ROUTE in APP.PREFIXES)
    status, body = HUB.page()
    links = re.findall(r'class="hub-card hub-flow" href="([^"]+)"', body.decode("utf-8"))
    check("⑥ 허브 플로우차트 표가 가리킨다", status == 200 and ROUTE in links, f"{status} {links}")


if __name__ == "__main__":
    for fn in (test_자립형, test_흐름이_스펙대로다, test_사실은_코드에서_온다, test_게이트와_갈래,
               test_민감정보_없음, test_연결):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
