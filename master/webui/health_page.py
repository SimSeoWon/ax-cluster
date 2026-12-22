"""코드 건강도 화면 (`/health-check`, `#1115`) — 저장된 의심을 심한 순서로 보인다.

읽기만 한다. 화면을 열어도 검사(LLM 호출)나 마운트 전환은 일어나지 않는다.
예외 문자열은 절대 경로를 담을 수 있어 화면에 싣지 않고 로그에만 남긴다.
"""
from __future__ import annotations

import html
from urllib.parse import quote

from .. import diagnostic_store, health_check, health_common, health_marks
from ..status import _CSS
from .fixes_page import _COPY_JS, _EXTRA, _copy_btn, _resolve
from .nav import SIDE_CSS, nav_html

_e = html.escape
_STATIC_LABELS = {
    "S1": "코드 양·복잡도",
    "S2": "불필요 주석",
    "S3": "레거시",
    "S4": "의존성",
    "S5": "중요도",
    "S6": "중복",
    "S7": "린터 경고",
    "S8": "잦은 변경",
}

_HEALTH_CSS = """
details.hc{border:1px solid var(--line);border-radius:10px;background:var(--card);margin:.45rem 0}
details.hc summary{display:grid;grid-template-columns:3rem minmax(0,1fr);gap:.2rem .8rem;cursor:pointer;
 padding:.6rem .9rem;list-style:none}
details.hc summary::-webkit-details-marker{display:none}
details.hc .score{font-size:1.1rem;font-weight:650;color:var(--warning);font-variant-numeric:tabular-nums}
details.hc .name{font-weight:650;overflow-wrap:anywhere}
details.hc .why{grid-column:2;color:var(--dim);font-size:.84rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
details.hc[open] .why{display:none}
details.hc .all{padding:0 .9rem .7rem 4.7rem;font-size:.88rem;line-height:1.55;overflow-wrap:anywhere}
details.hc .all p{margin:.35rem 0}
@media (max-width:760px){details.hc .all{padding-left:.9rem}}
"""


def _row(item: dict) -> str:
    found = sorted(item["findings"], key=lambda f: -f["score"])
    stale = ' <span class="chip failed">검사 뒤 바뀜</span>' if item["stale"] else ""
    labels, reasons = [], []
    for f in found:
        label = f'{_e(f["label"])} {_e(f["state"])}'
        review = f.get("review")
        if review and review["severity_label"]:
            label += f' · 심각도 {_e(review["severity_label"])}'
        labels.append(label)
        reasons.append(f'<p><b>{label} · {f["score"]:g} · {_e(f["unit"] or "파일 전체")}</b> '
                       f'{_copy_btn(f["label"])}<br>{_e(f["detail"])}</p>')
        if review:
            old = " · 검토 뒤 변경 있음" if review["stale"] else ""
            evidence = "".join(f'<li>{_e(ref)}</li>' for ref in review["evidence"])
            reasons.append(f'<p><b>{_e(review["verdict_label"])}</b> · 검토 {_e(review["revision"][:12])}{old}'
                           f'<br>영향 범위 {_e(review["impact"])}<br>수정 부작용 {_e(review["side_effects"])}</p>')
            if evidence:
                reasons.append(f'<ul>{evidence}</ul>')
    return (f'<details class="hc"><summary><span class="score">{found[0]["score"]:g}</span>'
            f'<span class="name">{_e(item["path"].rsplit("/", 1)[-1])}{stale}</span>'
            f'<span class="why">{" · ".join(labels)} · {_e(found[0]["detail"])}</span></summary>'
            f'<div class="all"><p class="mono">{_e(item["path"])}</p>{"".join(reasons)}</div></details>')


def _static_section(paths) -> str:
    checked = diagnostic_store.latest_checked(paths, health_check.STATIC_RULE_VERSION)
    if not checked:
        return ""
    rows = []
    for path, result in checked.items():
        findings = result["findings"]
        if not findings:
            continue
        score = sum(finding["score"] for finding in findings)
        reasons = "".join(
            f'<p><b>{_e(_STATIC_LABELS.get(finding["signal"], finding["signal"]))} · {finding["score"]:.2f}</b>'
            f' · {_e(finding["detail"])}</p>' for finding in findings
        )
        rows.append((-score, path,
                     f'<details class="hc"><summary><span class="score">{score:.2f}</span>'
                     f'<span class="name">{_e(path)}</span></summary>'
                     f'<div class="all"><p>검사 리비전 {_e(result["revision"][:12])}</p>'
                     f'{reasons}</div></details>'))
    summary = f'<div class="note">정적 선별 · 검사 파일 {len(checked)}개 · 의심 {len(rows)}개</div>'
    return '<h2>정적 의심</h2>' + summary + "".join(row[2] for row in sorted(rows))


def _body(project: str, registry) -> str:
    _, names, paths = _resolve(project, registry)
    tabs = "".join(f'<a class="{"on" if n == paths.name else ""}" href="/health-check?project={quote(n)}">{_e(n)}</a>'
                   for n in names)
    tabs = f'<div class="tabs">{tabs}</div>'
    static = _static_section(paths) if paths.name == health_check.STATIC_PROJECT else ""
    if not diagnostic_store.latest_checked(paths, health_check.RULE_VERSION):
        if static:
            return tabs + static + '<div class="note">상세 검사 기록이 없습니다.</div>'
        return tabs + '<div class="note">아직 검사하지 않았다 — 정상이라는 뜻이 아니다.</div>'
    got = health_marks.suspects(paths)
    detail_heading = "<h2>상세 검사</h2>" if static else ""
    return (f'{tabs}{static}{detail_heading}<div class="note">{_e(got["summary"])}<br>{_e(got["note"])}</div>'
            + "".join(map(_row, got["files"])))


def render(project: str = "", *, registry=None) -> tuple:
    """(상태코드, HTML). `registry` 주입은 테스트 자리."""
    status = 200
    try:
        body = _body(project, registry)
    except Exception as e:                                   # noqa: BLE001
        health_common.log(f"웹 목록 실패 ({project or '마운트'}): {type(e).__name__}: {e}")
        status, body = 500, '<div class="note">목록을 읽지 못했다 — 마스터 로그를 본다.</div>'
    return status, f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AX 클러스터 — 코드 건강도</title><style>{_CSS}{_EXTRA}{SIDE_CSS}{_HEALTH_CSS}</style></head><body>
<div class="shell">{nav_html("/health-check")}<main>
<h1>코드 건강도</h1>
<div class="sub" style="margin-bottom:1.2rem">정적 선별은 징후별 점수를 표시한다. 상세 검사의 예측 점수는 0~1이며 확정은 사람이 한다.</div>
{body}
</main></div>{_COPY_JS}</body></html>"""


def page(project: str = "") -> tuple:
    status, text = render(project)
    return status, text.encode("utf-8")
