"""Serve the public Markdown introduction to AX Cluster."""
from html import escape
from pathlib import Path
import re

from ..status import _CSS
from .flow_guide import markdown_table, public_text
from .nav import SIDE_CSS, nav_html
from .theme import HUB_CSS

_SOURCE = Path(__file__).resolve().parents[2] / "docs" / "webui" / "onboarding-guide.md"
_FLOW_PATHS = {"/distributed-work", "/commit-flow", "/wayfinder-flow", "/issue-flow", "/gate-flow"}


def _sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"": []}
    current = ""
    for raw in public_text(text).splitlines():
        line = raw.strip()
        if line.startswith("## "):
            current = line[3:]
            if current in sections:
                raise ValueError("Duplicate onboarding section")
            sections[current] = []
        elif line:
            sections[current].append(line)
    if set(sections) != {"", "지원 기능", "역할", "시작 방법", "플로우차트"}:
        raise ValueError("Invalid onboarding sections")
    return sections


def _cards(rows: list[list[str]]) -> str:
    return "".join(
        f'<article class="hub-card"><h3>{escape(title)}</h3><p>{escape(summary)}</p></article>'
        for title, summary in rows
    )


def _body(text: str) -> tuple[str, str]:
    sections = _sections(text)
    intro = sections[""]
    if len(intro) < 2 or not intro[0].startswith("# "):
        raise ValueError("Missing onboarding title or introduction")
    title = escape(intro[0][2:])
    lead = escape(" ".join(intro[1:]))
    features = markdown_table(sections, "지원 기능", ["기능", "설명"])
    roles = markdown_table(sections, "역할", ["역할", "설명"])
    flows = markdown_table(sections, "플로우차트", ["제목", "주소", "설명"])
    if len(flows) != len(_FLOW_PATHS) or {path for _, path, _ in flows} != _FLOW_PATHS:
        raise ValueError("Invalid onboarding flow links")
    steps = []
    for line in sections["시작 방법"]:
        step = re.fullmatch(r"\d+\.\s+(.+)", line)
        if step is None:
            raise ValueError("Invalid onboarding step")
        steps.append(f"<li>{escape(step[1])}</li>")
    if not steps:
        raise ValueError("Missing onboarding steps")
    links = "".join(
        f'<a class="hub-card hub-flow" href="{path}"><h3>{escape(label)}</h3>'
        f'<p>{escape(summary)}</p></a>'
        for label, path, summary in flows
    )
    return title, (
        f'<header><h1>{title}</h1><p>{lead}</p></header>'
        f'<h2>지원 기능</h2><div class="hub-grid">{_cards(features)}</div>'
        f'<h2>역할</h2><div class="hub-grid">{_cards(roles)}</div>'
        f'<h2>시작 방법</h2><ol class="hub-steps">{"".join(steps)}</ol>'
        f'<h2>플로우차트</h2><div class="hub-grid">{links}</div>'
    )


def _shell(title: str, body: str) -> str:
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{_CSS}{SIDE_CSS}{HUB_CSS}</style></head><body>
<div class="shell">{nav_html("/onboarding")}<main class="onboarding-hub">{body}</main></div>
</body></html>"""


def render() -> str:
    return _shell(*_body(_SOURCE.read_text(encoding="utf-8")))


def page() -> tuple[int, bytes]:
    try:
        return 200, render().encode("utf-8")
    except (OSError, ValueError):
        body = "<h1>AX Cluster 온보딩</h1><p>공개 온보딩 문서를 열 수 없습니다.</p>"
        return 503, _shell("AX Cluster 온보딩", body).encode("utf-8")
