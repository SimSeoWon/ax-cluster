"""흐름도 연결 라벨 겹침 검사 (`#1086`, 버그 `#1085`).

선 위 라벨 글자가 단계 상자나 다른 라벨에 가리지 않아야 한다. 라벨이 차지하는 칸은 렌더링 엔진 없이
근사한다 — 13px 글꼴에서 전각(한글 등) 13px · 그 밖 7.2px 폭, 기준선 위 15px·아래 5px 높이
(Chrome getBBox 실측: 폭은 근사보다 좁고 높이는 약 19px — 높이 14px 근사는 라벨끼리 겹침 2건을 놓쳤다).

검증하는 것:

    ① 다섯 흐름(분산 작업 · 커밋 흐름 · 웨이파인더 · 일감 생명주기 · 검증 게이트 — 뒤 둘은 #1087 에서 추가)에서 라벨 × 단계 상자 겹침 0
    ② 같은 흐름 안 라벨 × 라벨 겹침 0
    ③ 라벨이 흐름도 바깥(SVG 폭·높이 밖)으로 나가지 않는다

수정 전(main b84fd2c)에는 ①+② 가 12건이었다(재현 노트).

`.venv/bin/python master/test_flow_labels.py`
"""
from __future__ import annotations

import html
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.webui import flow_svg as FS                           # noqa: E402
from master.webui.flow_guide import load                          # noqa: E402

PASS = FAIL = 0
FLOWS = ("distributed-work", "commit-flow", "wayfinder", "issue-flow", "gate-flow")
_BOX = re.compile(r'class="flow-box" x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"')
_LABEL = re.compile(r'class="flow-edge-label" x="([\d.-]+)" y="([\d.-]+)" text-anchor="(\w+)">([^<]*)<')
_SIZE = re.compile(r'width="(\d+)" height="(\d+)"')


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def text_width(text: str) -> float:
    return sum(13 if unicodedata.east_asian_width(c) in "WF" else 7.2 for c in text)


def layout(name: str):
    svg = FS.svg(load(name), name)
    size = _SIZE.search(svg)
    assert size is not None, "SVG 크기 속성 없음"
    width, height = (int(v) for v in size.groups())
    boxes = [tuple(map(float, m)) for m in _BOX.findall(svg)]
    labels = []
    for x, y, anchor, raw in _LABEL.findall(svg):
        x, y, text = float(x), float(y), html.unescape(raw)
        w = text_width(text)
        left = x if anchor == "start" else x - w if anchor == "end" else x - w / 2
        labels.append((text, (left, y - 15, w, 20)))
    return width, height, boxes, labels


def overlaps(a, b) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def test_겹침_없음():
    for name in FLOWS:
        width, height, boxes, labels = layout(name)
        check(f"{name}: 라벨이 있다", len(labels) == len(load(name).edges), str(len(labels)))
        hit_box = [t for t, r in labels if any(overlaps(r, b) for b in boxes)]
        check(f"① {name}: 라벨 × 단계 상자 겹침 0", not hit_box, " / ".join(hit_box))
        hit_label = [f"{labels[i][0]} | {labels[j][0]}" for i in range(len(labels))
                     for j in range(i + 1, len(labels)) if overlaps(labels[i][1], labels[j][1])]
        check(f"② {name}: 라벨 × 라벨 겹침 0", not hit_label, " / ".join(hit_label))
        outside = [t for t, (x, y, w, h) in labels if x < 0 or y < 0 or x + w > width or y + h > height]
        check(f"③ {name}: 라벨이 흐름도 안에 있다", not outside, " / ".join(outside))


def test_간격():
    check("상자 사이 빈칸 56px", FS.ROW_HEIGHT - FS.BOX_HEIGHT == 56, f"{FS.ROW_HEIGHT}-{FS.BOX_HEIGHT}")


if __name__ == "__main__":
    for fn in (test_겹침_없음, test_간격):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
