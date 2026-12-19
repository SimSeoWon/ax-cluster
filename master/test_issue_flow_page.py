"""일감 생명주기 화면 (`/issue-flow`, `#1084`).

검증하는 것:

    ① 자립형이다 — 외부 자원 0 · 인라인 SVG · 단계 팝업 스크립트 하나
    ② 흐름이 스펙대로다 — 레인 4 · 단계 11 · 고리 1(진행 마킹→다음 태스크) · 단계마다 상세 하나
    ③ 🔴 사실을 지어내지 않는다 — 분류·인터뷰 단계·태스크 상태·7단계가 코드 상수에서 온다
    ④ 사람 게이트 셋(인터뷰 답·플랜 동의·마감 승인)과 웨이파인더 갈래를 말한다
    ⑤ 🔴 토큰·절대경로·IP 가 없다 (이 포트는 무인증 공개다)
    ⑥ 좌측 목록·허브 플로우차트 표·앱 라우트가 이 화면을 가리킨다
    ⑦ 크기 규칙(#1083)과 라벨 겹침 0(#1086)이 이 흐름도에도 선다

`.venv/bin/python master/test_issue_flow_page.py`
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import interview as IV                                # noqa: E402
from master import interview_categories as IC                     # noqa: E402
from master import plan_state as PS                               # noqa: E402
from master import plan_steps as PST                              # noqa: E402
from master import test_flow_labels as FL                         # noqa: E402
from master.webui import app as APP                               # noqa: E402
from master.webui import flow_guide as FG                         # noqa: E402
from master.webui import flow_svg as FS                           # noqa: E402
from master.webui import issue_flow_page as IF                    # noqa: E402
from master.webui import nav as NAV                               # noqa: E402
from master.webui import onboarding_hub as HUB                    # noqa: E402

PASS = FAIL = 0
ROUTE = "/issue-flow"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def test_자립형():
    h = IF.render()
    check("① 한 화면이 한 파일이다", h.startswith("<!doctype html") and h.endswith("</html>"))
    check("① 인라인 스크립트 하나, 외부 src 없음", h.count("<script>") == 1 and not
          re.search(r"<script\b[^>]*\bsrc\s*=", h, re.IGNORECASE))
    check("① 외부 스타일·이미지·iframe 없음", not re.search(r'rel="stylesheet"|<img|<iframe', h))
    check("① 외부 URL 없음", "://" not in h)
    check("① SVG 가 인라인 하나다", h.count("<svg") == 1)


def test_흐름이_스펙대로다():
    g = FG.load("issue-flow")
    check("② 레인 4", [l.key for l in g.lanes] == ["person", "conductor", "redmine", "git"],
          str([l.key for l in g.lanes]))
    check("② 단계 11", len(g.stages) == 11, str(len(g.stages)))
    order = [s.key for s in g.stages]
    back = [(e.source, e.target) for e in g.edges if order.index(e.target) < order.index(e.source)]
    check("② 고리 하나 — 진행 마킹 → 다음 태스크", back == [("mark", "work")], str(back))
    h = IF.render()
    targets = re.findall(r'href="#(issue-flow-stage-[a-z-]+)"', h)
    details = re.findall(r'class="flow-detail" id="([^"]+)"', h)
    check("② 단계마다 상세 하나", len(set(targets)) == 11 and sorted(set(targets)) == sorted(details),
          f"{len(set(targets))} / {len(details)}")
    check("② 팝업 대화상자 하나", h.count('<dialog class="flow-dialog"') == 1)


def test_사실은_코드에서_온다():
    h = IF.render()
    labels = [c.label.split(" — ")[0] for c in IC.load().values()]
    check("③ 분류 전부", all(x in h for x in labels), str(labels))
    check("③ 인터뷰 단계 전부", all(IV.LABELS[s] in h for s in IV.ORDER))
    states = (PS.WAITING, PS.WORKING, PS.DONE, PS.BLOCKED, PS.SKIPPED)
    check("③ 태스크 상태 전부", all(s in h for s in states), str(states))
    check("③ 7단계 전부", all(name in h for _n, name in PST.STEPS))
    with patch.object(PST, "STEPS", ((1, "가단계"), (2, "나단계"))), patch.object(PS, "BLOCKED", "막힘"):
        g = FG.load("issue-flow")
        text = " ".join(s.consumes for s in g.stages)
        check("③ 흐름 Markdown 자리표시자가 상수를 따른다", "가단계 → 나단계" in text and "막힘" in text, text[:160])


def test_게이트와_갈래():
    h = IF.render()
    for gate in ("인터뷰 답", "플랜 동의", "마감 승인"):
        check(f"④ 사람 게이트 「{gate}」", f"<b>{gate}</b>" in h)
    check("④ 웨이파인더 갈래 링크", '<a href="/wayfinder-flow">웨이파인더</a>' in h)
    check("④ 코드가 막는 자리 절", "<h2>코드가 막는 자리</h2>" in h)
    check("④ 실측 케이스 갈래(#1333)", "<b>실측 케이스</b>" in h and "<b>직접 돌려</b>" in h
          and "실측 대기" not in h and "실측 점유" not in h)


def test_민감정보_없음():
    h = IF.render()
    check("⑤ IP 없음", not re.search(r"(?:\d{1,3}\.){3}\d{1,3}", h))
    check("⑤ 절대경로 없음", not re.search(r"/(?:home|root|etc|tmp|var|mnt|srv|Users)/", h))
    check("⑤ 토큰·키 없음", not re.search(r"(?i)bearer\s+\S+|api[_ -]?key\s*[:=]|token\s*[:=]", h))


def test_연결():
    on = re.findall(r'<a class="item on" href="([^"]+)"', IF.render())
    check("⑥ 좌측 목록에서 이 화면만 on", on == [ROUTE], str(on))
    check("⑥ 좌측 목록 가이드 묶음에 있다", any(p == ROUTE for p, _n, _d in NAV._GUIDE_ITEMS))
    check("⑥ 앱이 공개 경로로 서빙한다", ROUTE in APP.PREFIXES)
    status, body = HUB.page()
    links = re.findall(r'class="hub-card hub-flow" href="([^"]+)"', body.decode("utf-8"))
    check("⑥ 허브 플로우차트 표가 가리킨다", status == 200 and ROUTE in links, f"{status} {links}")


def test_크기와_라벨():
    tag = re.search(r"<svg [^>]*>", IF.render()).group(0)
    width = int(re.search(r'width="(\d+)"', tag).group(1))
    check("⑦ 크기 규칙(max/min-width)", f"max-width:{width}px;min-width:{round(width * FS.MIN_SCALE)}px" in tag, tag[:140])
    w, h, boxes, labels = FL.layout("issue-flow")
    hit_box = [t for t, r in labels if any(FL.overlaps(r, b) for b in boxes)]
    hit_label = [f"{labels[i][0]} | {labels[j][0]}" for i in range(len(labels))
                 for j in range(i + 1, len(labels)) if FL.overlaps(labels[i][1], labels[j][1])]
    check("⑦ 라벨 × 단계 상자 겹침 0", not hit_box, " / ".join(hit_box))
    check("⑦ 라벨 × 라벨 겹침 0", not hit_label, " / ".join(hit_label))


if __name__ == "__main__":
    for fn in (test_자립형, test_흐름이_스펙대로다, test_사실은_코드에서_온다, test_게이트와_갈래,
               test_민감정보_없음, test_연결, test_크기와_라벨):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
