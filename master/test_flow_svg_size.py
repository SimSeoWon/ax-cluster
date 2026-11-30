"""흐름도 크기 규칙 (`#1083`) — 확대 금지 · 글자 하한 · 상자에는 요약 없음.

검증하는 것:

    ① 흐름 화면(#1087 부터 다섯)의 SVG 가 max-width = 원래 폭, min-width = 원래 폭 × MIN_SCALE 을 싣는다
    ② 원래 폭·높이는 레인·단계 수에서 계산된 값이다 (레인 3 = 954, 레인 4 = 1264)
    ③ 테마가 SVG 를 고정 최소 폭(48rem)으로 다시 묶지 않는다 — 칸(overflow:auto) 안 가로 스크롤
    ④ 🔴 단계 상자에는 유형·제목만 — 요약 문장은 상자에 없고 단계 상세 팝업에만 있다

`.venv/bin/python master/test_flow_svg_size.py`
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.webui import commit_flow as CF                        # noqa: E402
from master.webui import flow_svg as FS                           # noqa: E402
from master.webui import gate_flow_page as GF                     # noqa: E402
from master.webui import issue_flow_page as IF                    # noqa: E402
from master.webui import onboarding as OB                         # noqa: E402
from master.webui import theme as TH                              # noqa: E402
from master.webui import wayfinder_flow as WF                     # noqa: E402
from master.webui.flow_guide import load                          # noqa: E402

PASS = FAIL = 0
PAGES = (("distributed-work", OB), ("commit-flow", CF), ("wayfinder", WF), ("issue-flow", IF),
         ("gate-flow", GF))


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def _expected(guide):
    width = FS.MARGIN + len(guide.lanes) * (FS.LANE_WIDTH + FS.LANE_GAP) + FS.MARGIN
    height = FS.HEAD_HEIGHT + (len(guide.stages) - 1) * FS.ROW_HEIGHT + FS.BOX_HEIGHT + 32
    return width, height


def test_크기_한계():
    check("① 글자 하한 비율 0.85", FS.MIN_SCALE == 0.85, str(FS.MIN_SCALE))
    for name, module in PAGES:
        html = module.render()
        tag = re.search(r"<svg [^>]*>", html).group(0)
        width, height = (int(v) for v in re.search(r'width="(\d+)" height="(\d+)"', tag).groups())
        style = re.search(r'style="([^"]+)"', tag)
        check(f"① {name}: SVG 크기 한계가 있다", style is not None, tag[:120])
        if style:
            check(f"① {name}: max-width = 원래 폭", f"max-width:{width}px" in style.group(1), style.group(1))
            check(f"① {name}: min-width = 원래 폭 × 0.85",
                  f"min-width:{round(width * FS.MIN_SCALE)}px" in style.group(1), style.group(1))
        check(f"② {name}: 원래 크기가 레인·단계 수에서 온다", (width, height) == _expected(load(name)),
              f"{(width, height)} != {_expected(load(name))}")


def test_알려진_크기():
    sizes = {name: _expected(load(name)) for name, _m in PAGES}
    check("② 레인 3 흐름도 폭 954", sizes["distributed-work"][0] == 954 and sizes["commit-flow"][0] == 954,
          str(sizes))
    check("② 웨이파인더 폭 1264 · 높이 1074 (#1086 행 104)", sizes["wayfinder"] == (1264, 1074),
          str(sizes["wayfinder"]))
    check("② 레인 3 흐름도 높이 970 (#1086 행 104)",
          sizes["distributed-work"][1] == 970 and sizes["commit-flow"][1] == 970, str(sizes))


def test_테마():
    rule = re.search(r"\.flow-diagram svg\{([^}]*)\}", TH.FLOW_CSS)
    check("③ 흐름도 SVG 규칙이 있다", rule is not None)
    if rule:
        check("③ 고정 최소 폭(48rem) 없음", "min-width" not in rule.group(1), rule.group(1))
        check("③ 칸 폭에 맞춰 줄어든다(width:100%·height:auto)",
              "width:100%" in rule.group(1) and "height:auto" in rule.group(1), rule.group(1))
    check("③ 흐름도 칸이 넘치면 스크롤한다", re.search(r"\.flow-diagram\{[^}]*overflow:auto", TH.FLOW_CSS) is not None)


def test_상자에는_요약이_없다():
    for name, module in PAGES:
        html = module.render()
        svg = html[html.find("<svg"):html.find("</svg>")]
        boxes = re.findall(r'<a class="flow-stage[^"]*"[^>]*>(.*?)</a>', svg, re.S)
        guide = load(name)
        check(f"④ {name}: 단계 상자 수 = 단계 수", len(boxes) == len(guide.stages), str(len(boxes)))
        check(f"④ {name}: 상자에 요약 줄 없음", all("flow-summary" not in b for b in boxes))
        for stage in guide.stages:
            escaped = stage.summary.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            in_box = any(escaped in b for b in boxes)
            in_detail = f"<p>{escaped}</p>" in html
            if in_box or not in_detail:
                check(f"④ {name}/{stage.key}: 요약은 팝업에만", False, f"상자 {in_box} · 팝업 {in_detail}")
                break
        else:
            check(f"④ {name}: 모든 요약이 팝업에만 있다", True)


if __name__ == "__main__":
    for fn in (test_크기_한계, test_알려진_크기, test_테마, test_상자에는_요약이_없다):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
