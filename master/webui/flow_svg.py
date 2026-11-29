"""Render flow guides as accessible inline SVG with stage details."""
from html import escape
from textwrap import wrap

from .flow_guide import Guide, KINDS


LANE_WIDTH, LANE_GAP, MARGIN = 290, 20, 12
HEAD_HEIGHT, ROW_HEIGHT, BOX_HEIGHT = 58, 112, 76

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
    x1, y1 = source
    x2, y2 = target
    if y1 < y2:
        y1 += BOX_HEIGHT
        mid = y1 + (ROW_HEIGHT - BOX_HEIGHT) // 2
        if y2 - y1 > ROW_HEIGHT - BOX_HEIGHT:
            channel = x1 + LANE_WIDTH // 2 - MARGIN // 2
            turn = y2 - 9
            path = f"M{x1},{y1} V{mid} H{channel} V{turn} H{x2} V{y2}"
            return path, x2 + 10, turn - 6, "start", ""
        if x1 == x2:
            return f"M{x1},{y1} V{y2}", x1 + 10, mid + 4, "start", ""
        return f"M{x1},{y1} V{mid} H{x2} V{y2}", (x1 + x2) // 2, mid - 6, "middle", ""

    y1 += BOX_HEIGHT + 6
    y2 += BOX_HEIGHT // 2
    d = f"M{x1},{y1 - 6} V{y1} H{right} V{y2} H{x2 + LANE_WIDTH // 2 - MARGIN}"
    return d, right - 8, y1 + 15, "end", " loop"


def svg(guide: Guide, prefix: str) -> str:
    width = _lane_x(len(guide.lanes)) + MARGIN
    height = _row_y(len(guide.stages) - 1) + BOX_HEIGHT + 32
    columns = {lane.key: i for i, lane in enumerate(guide.lanes)}
    points = {stage.key: (_lane_x(columns[stage.lane]) + LANE_WIDTH // 2, _row_y(i))
              for i, stage in enumerate(guide.stages)}
    marker = escape(f"{prefix}-arrow")
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="group" '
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
    for edge in guide.edges:
        path, x, y, anchor, kind = _edge(points[edge.source], points[edge.target], width - 9)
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
        ])
        for i, line in enumerate(wrap(stage.summary, width=29, max_lines=2, placeholder="…")):
            parts.append(f'<text class="flow-summary" x="{x + 12}" y="{y + 53 + i * 15}">{escape(line)}</text>')
        parts.append('</a>')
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
