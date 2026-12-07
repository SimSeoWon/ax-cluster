"""Render flow guides as accessible inline SVG with stage details."""
import re
from html import escape, unescape
from unicodedata import east_asian_width

from .flow_guide import Guide, KINDS


LANE_WIDTH, LANE_GAP, MARGIN = 290, 20, 12
HEAD_HEIGHT, ROW_HEIGHT, BOX_HEIGHT = 58, 104, 48
GAP = ROW_HEIGHT - BOX_HEIGHT   # #1086 — 상자 사이 빈칸 56px: 라벨이 상자에 닿지 않는 높이
# #1083 — 흐름도를 원래 크기보다 키우지 않고, 글자가 이 비율 아래로 줄어들 폭이면 칸 안에서 가로 스크롤한다.
MIN_SCALE = 0.85

_DIALOG_SCRIPT = """
<script>
(() => {
    const guide = document.currentScript.parentElement;
    const dialog = guide.querySelector(".flow-dialog");
    if (typeof dialog.showModal !== "function") return;

    const details = guide.querySelector(".flow-details");
    const content = dialog.querySelector(".flow-dialog-content");
    const fragment = link => link.getAttribute("href");
    const links = new Map(Array.from(guide.querySelectorAll(".flow-stage"), link => {
        link.setAttribute("aria-haspopup", "dialog");
        return [fragment(link), link];
    }));
    let activeLink;

    function openStage(link) {
        if (dialog.open && activeLink === link) return;
        const detail = document.getElementById(fragment(link).slice(1));
        if (!details.contains(detail)) return;
        if (content.firstElementChild) details.append(content.firstElementChild);
        content.append(detail);
        activeLink = link;
        dialog.setAttribute("aria-label", detail.querySelector("h4").textContent);
        if (!dialog.open) dialog.showModal();
        dialog.scrollTop = 0;
    }

    guide.addEventListener("click", event => {
        const link = event.target.closest(".flow-stage");
        if (!link || event.button !== 0 || event.ctrlKey || event.metaKey ||
            event.shiftKey || event.altKey) return;
        event.preventDefault();
        openStage(link);
        history.replaceState(history.state, "", fragment(link));
    });

    dialog.addEventListener("close", () => {
        if (dialog.open || !activeLink) return;
        details.append(content.firstElementChild);
        if (location.hash === fragment(activeLink)) {
            history.replaceState(history.state, "", location.pathname + location.search);
        }
        activeLink.focus({preventScroll: true});
        activeLink = undefined;
    });

    function syncHash() {
        const link = links.get(location.hash);
        if (link) openStage(link);
        else if (dialog.open) dialog.close();
    }
    window.addEventListener("hashchange", syncHash);
    syncHash();
})();
</script>
"""


def _lane_x(column):
    return MARGIN + column * (LANE_WIDTH + LANE_GAP)


def _row_y(row):
    return HEAD_HEIGHT + row * ROW_HEIGHT


def _edge(source, target, right):
    """연결선 경로와 라벨 자리 — `(경로, x, y, 기준, 종류, 대체 y)`.

    #1086: 라벨은 상자 사이 빈칸(GAP) 안에만 놓는다. 기본 자리는 가로선 위, 그 자리가 다른 라벨과
    겹치면 `svg` 가 대체 y(가로선 아래)로 옮긴다. 글자 높이는 기준선 위 15px·아래 5px 로 본다(Chrome
    getBBox 실측 약 19px).
    """
    x1, y1 = source
    x2, y2 = target
    if y1 < y2:
        y1 += BOX_HEIGHT
        mid = y1 + GAP // 2
        above, below = mid - 6, mid + 21
        if y2 - y1 > GAP:
            channel = x1 + LANE_WIDTH // 2 - MARGIN // 2
            turn = y2 - GAP // 2
            path = f"M{x1},{y1} V{mid} H{channel} V{turn} H{x2} V{y2}"
            return path, (x1 + channel) // 2, above, "middle", "", below
        if x1 == x2:
            return f"M{x1},{y1} V{y2}", x1 + 10, above, "start", "", below
        return f"M{x1},{y1} V{mid} H{x2} V{y2}", (x1 + x2) // 2, above, "middle", "", below

    y1 += BOX_HEIGHT + 6
    y2 += BOX_HEIGHT // 2
    d = f"M{x1},{y1 - 6} V{y1} H{right} V{y2} H{x2 + LANE_WIDTH // 2 - MARGIN}"
    return d, right - 8, y1 + 15, "end", " loop", y1 + 39


def _text_width(text: str) -> float:
    """13px 라벨 글자 폭 근사 — 전각 13px · 그 밖 7.2px (`test_flow_labels` 와 같은 기준)."""
    return sum(13 if east_asian_width(c) in "WF" else 7.2 for c in text)


def _label_box(text, x, y, anchor):
    w = _text_width(text)
    left = x if anchor == "start" else x - w if anchor == "end" else x - w / 2
    return (left, y - 15, w, 20)


def _overlaps(a, b) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


_BOX = re.compile(r'class="flow-box" x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"')
_LABEL = re.compile(r'class="flow-edge-label" x="([\d.-]+)" y="([\d.-]+)" text-anchor="(\w+)">([^<]*)<')
_SIZE = re.compile(r'width="(\d+)" height="(\d+)"')


def label_layout(guide: Guide, prefix: str = "layout"):
    """그린 SVG 에서 크기·상자·라벨 칸을 읽는다 (`#1187`).

    `test_flow_labels` 와 `doc_sync.apply` 가 같은 기준으로 판정하도록 여기 둔다.
    라벨 칸은 `_label_box` 와 같은 근사(전각 13px · 그 밖 7.2px · 높이 20px)다.
    """
    out = svg(guide, prefix)
    size = _SIZE.search(out)
    if size is None:
        raise ValueError("SVG 크기 속성 없음")
    width, height = (int(v) for v in size.groups())
    boxes = [tuple(map(float, m)) for m in _BOX.findall(out)]
    labels = []
    for x, y, anchor, raw in _LABEL.findall(out):
        text = unescape(raw)
        labels.append((text, _label_box(text, float(x), float(y), anchor)))
    return width, height, boxes, labels


def label_problems(guide: Guide) -> list[str]:
    """라벨 배치 위반 문장 목록 — 상자 겹침 · 라벨 겹침 · 흐름도 밖 (`#1187`). 비면 통과."""
    width, height, boxes, labels = label_layout(guide)
    problems = [f"상자와 겹침: {text}" for text, box in labels
                if any(_overlaps(box, other) for other in boxes)]
    problems += [f"라벨끼리 겹침: {labels[i][0]} | {labels[j][0]}"
                 for i in range(len(labels)) for j in range(i + 1, len(labels))
                 if _overlaps(labels[i][1], labels[j][1])]
    problems += [f"흐름도 밖: {text}" for text, (x, y, w, h) in labels
                 if x < 0 or y < 0 or x + w > width or y + h > height]
    return problems


def svg(guide: Guide, prefix: str) -> str:
    width = _lane_x(len(guide.lanes)) + MARGIN
    height = _row_y(len(guide.stages) - 1) + BOX_HEIGHT + 32
    columns = {lane.key: i for i, lane in enumerate(guide.lanes)}
    points = {stage.key: (_lane_x(columns[stage.lane]) + LANE_WIDTH // 2, _row_y(i))
              for i, stage in enumerate(guide.stages)}
    marker = escape(f"{prefix}-arrow")
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'style="max-width:{width}px;min-width:{round(width * MIN_SCALE)}px" role="group" '
        f'aria-label="{escape(guide.title)}">',
        f'<defs><marker id="{marker}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
        'markerHeight="6" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/>'
        '</marker></defs>',
    ]
    for i, lane in enumerate(guide.lanes):
        x = _lane_x(i)
        parts.extend([
            f'<rect class="flow-lane" x="{x}" y="1" width="{LANE_WIDTH}" height="{height - 2}" rx="10"/>',
            f'<text class="flow-label" x="{x + 14}" y="23">{escape(lane.title)}</text>',
            f'<text class="flow-summary" x="{x + 14}" y="42">{escape(lane.summary)}</text>',
        ])
    placed: list[tuple[float, float, float, float]] = []
    for edge in guide.edges:
        path, x, y, anchor, kind, alt = _edge(points[edge.source], points[edge.target], width - 9)
        if any(_overlaps(_label_box(edge.label, x, y, anchor), other) for other in placed):
            y = alt   # 같은 빈칸의 다른 라벨과 겹치면 가로선 아래로 옮긴다(#1086)
        placed.append(_label_box(edge.label, x, y, anchor))
        parts.extend([
            f'<path class="flow-edge{kind}" d="{path}" marker-end="url(#{marker})"/>',
            f'<text class="flow-edge-label" x="{x}" y="{y}" text-anchor="{anchor}">{escape(edge.label)}</text>',
        ])
    for stage in guide.stages:
        center, y = points[stage.key]
        x = center - LANE_WIDTH // 2 + MARGIN
        target = escape(f"{prefix}-stage-{stage.key}")
        title = escape(stage.title)
        parts.extend([
            f'<a class="flow-stage {stage.kind}" href="#{target}" aria-label="{title} 상세 보기">',
            f'<rect class="flow-box" x="{x}" y="{y}" width="{LANE_WIDTH - 2 * MARGIN}" height="{BOX_HEIGHT}" rx="9"/>',
            f'<text class="flow-kind" x="{x + 12}" y="{y + 16}">{KINDS[stage.kind]}</text>',
            f'<text class="flow-title" x="{x + 12}" y="{y + 36}">{title}</text>',
            '</a>',
        ])  # 요약은 상자에 쓰지 않는다 — 단계 상세 팝업에만 있다(#1083).
    return "".join(parts) + "</svg>"


def render(guide: Guide, prefix: str) -> str:
    lanes = {lane.key: lane.title for lane in guide.lanes}
    details = []
    for stage in guide.stages:
        target = escape(f"{prefix}-stage-{stage.key}")
        details.append(
            f'<article class="flow-detail" id="{target}" tabindex="-1"><h4>{escape(stage.title)}</h4>'
            f'<p>{escape(stage.summary)}</p><dl>'
            f'<dt>역할</dt><dd>{escape(lanes[stage.lane])} · {KINDS[stage.kind]}</dd>'
            f'<dt>입력</dt><dd>{escape(stage.consumes)}</dd>'
            f'<dt>출력</dt><dd>{escape(stage.produces)}</dd></dl></article>'
        )
    return (
        f'<div class="guide-flow"><div class="flow-diagram">{svg(guide, prefix)}</div>'
        '<div class="flow-details">'
        + "".join(details)
        + '</div><dialog class="flow-dialog" aria-label="단계 상세">'
        '<form class="flow-dialog-controls" method="dialog"><button autofocus>닫기</button></form>'
        '<div class="flow-dialog-content"></div></dialog>'
        + _DIALOG_SCRIPT
        + '</div>'
    )
