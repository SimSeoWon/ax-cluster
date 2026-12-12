"""/usage LLM 작업·토큰 시각화 화면 골조.

[DOC] build_report(JSON 계약은 master/work/usage_dashboard.py의 모듈 설명에 동결됨)을
소비한다. 집계 구현은 다른 조각 소유. 이 파일과 master/test_usage_page.py만 변경한다.
참조: master/webui/fixes_page.py, nav.py, master/status.py. 기존 어두운 색·좌측 메뉴 사용.
불필요한 lambda 대신 이름 있는 함수. 외부 CDN/새 의존성 금지.

UI 계약:
- 한국어 신규 페이지 /usage, 일간/주간/월간 전환, 프로젝트·기간·모델 계열 필터,
  작업 실행 기록/대화 세션 기록 선택. 숫자·날짜만 표시, 비용·대화·내부 경로 없음.
- 모델 계열 Claude/Codex/Gemini/로컬 LLM/미상. 실제 model별 요약 표와 기간별 토큰
  SVG 또는 canvas 그래프. 계열 색 구분·축·범례·값 확인·그래프 대체 표 제공.
- 레드마인 일감 표: 번호 링크 http://192.168.0.57:8080/issues/<양의정수>, 큐 제목,
  프로젝트, 참여 모델 계열, 호출·실패·미계측 건수, 측정 토큰, 최근 작업 시각.
- tokens=None은 '미계측', 실제 0은 '0'. 부분 미계측 건수와 미연결 호출을 명시한다.
  Gemini 기록 없음은 '기록 없음'. 작업/세션 합산하지 않고, 세션의 일감 미연결을 설명.
- 사용자/로그 문자열 HTML escape. 임베드 JSON의 </script> 등 안전 처리. 경고·에러도
  escape. 실제 예외/절대 경로는 사용자에게 보내지 않는다. 작은 화면에서 표 스크롤.
- render(report)는 완전한 HTML bytes. page(query)는 (HTTP 상태,HTML bytes).
  query는 project/period/start/end/family/source만 읽는다. loader=None이면 build_report,
  주입 loader는 동일 키워드 입력->dict 계약. ValueError는 400, 읽기 예외는 고정 안내 503.
  렌더러는 로그/파일/네트워크를 직접 읽지 않는다. 필터 GET /usage 링크·form으로 동작.
- 그래프·표에 input/cache/reasoning의 중복 합산 방지와 측정 토큰 합계임을 간단히 설명.

- [중요] 모델 계열별 토큰 비율 도넛 (사용자 결정 2026-10-04): 화면의 기간·프로젝트 필터를 따르되
  **언제나 source=all(모두 보기)로 센다** — 작업 실행 기록과 대화 세션 기록을 섞어 같은 호출을 두 번
  세지 않기 위해서다. 계열 필터를 고르면 그 계열 **안의 모델별** 비율로 바꾼다(`#736`, 사용자 결정
  2026-10-05 — 종전엔 계열 필터를 무시해 표·막대와 범위가 달랐다). 모델은 토큰 순 상위
  `_PIE_MODELS` 개까지 조각을 주고 나머지는 「기타」로 접는다. 화면이 이미 all 이면 같은 보고서를 다시 쓴다. render(report, pie_report=None) 의 두 번째 인자로
  받고, page() 는 pie_loader(기본: loader 가 없을 때만 build_report)로 한 번 더 부른다. 주입 loader
  만 준 기존 호출은 두 번째 조회를 하지 않는다(그때 도넛은 「자료 없음」). 두 번째 조회가 실패해도
  화면은 200 이고 도넛 자리에 고정 안내만 둔다.

- 🔴 `#726` (사용자 결정 2026-10-09 (가)): 입력을 비캐시·캐시로 나눠 보인다(타일·모델 표 두 칸 —
  합계 정의는 그대로). 작업 실행 기록이면 「지휘 세션」 표를 붙인다 — session_id 가 있는 파견 기록에
  수집된 rollout 사본의 지표(호출·첫/끝 입력·입력 합·비캐시 합·출력·도구 호출). 사본이 없으면
  **「미수집」**이다(0 이 아니다). 세션 id 는 앞 8자만 보인다. 경로·예외 문자열은 그리지 않는다.

검사: python -B -m unittest master.test_usage_page -v. 주입 보고서로 검증, 라이브 조회 0.
"""
from __future__ import annotations

import html
import math
import sys
from urllib.parse import urlencode

from ..status import _CSS
from .nav import SIDE_CSS, nav_html


_FAMILIES = ("claude", "codex", "gemini", "local", "unknown")
_FAMILY_LABEL = {
    "claude": "Claude", "codex": "Codex", "gemini": "Gemini",
    "local": "로컬 LLM", "unknown": "미상",
}
_FAMILY_COLOR = {
    "claude": "#d2a8ff", "codex": "#58a6ff", "gemini": "#3fb950",
    "local": "#e3b341", "unknown": "#8b949e",
}
_PERIOD_LABEL = {"daily": "일간", "weekly": "주간", "monthly": "월간"}
_SOURCE_LABEL = {"dispatch": "작업 실행 기록", "session": "대화 세션 기록", "all": "모두 보기"}

_EXTRA = """
.filters{display:flex;gap:.7rem;flex-wrap:wrap;align-items:end;margin:1rem 0;
 border:1px solid var(--line);border-radius:10px;background:var(--card);padding:.8rem}
.filters label{display:flex;flex-direction:column;gap:.25rem;color:var(--dim);font-size:.76rem}
.filters input,.filters select,.filters button{font:inherit;color:var(--fg);background:var(--bg);
 border:1px solid var(--line);border-radius:6px;padding:.35rem .45rem}
.filters button{cursor:pointer;background:var(--card);color:var(--accent)}
.periods{display:flex;gap:.35rem}.periods a{border:1px solid var(--line);border-radius:999px;
 color:var(--dim);text-decoration:none;padding:.25rem .65rem;font-size:.8rem}
.periods a.on{color:var(--accent);border-color:var(--accent)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:.6rem;margin:1rem 0}
.stat{border:1px solid var(--line);border-radius:10px;background:var(--card);padding:.65rem .8rem}
.stat b{display:block;font-size:1.25rem;font-variant-numeric:tabular-nums}.stat span{color:var(--dim);font-size:.76rem}
.note,.warning{border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:8px;
 background:var(--card);padding:.65rem .8rem;margin:.7rem 0;font-size:.84rem}
.warning{border-left-color:var(--warning)}
.wrap{overflow-x:auto;border:1px solid var(--line);border-radius:10px;background:var(--card)}
table.usage{border-collapse:collapse;width:100%;font-size:.82rem}
table.usage th,table.usage td{padding:.42rem .55rem;border-bottom:1px solid var(--line);
 text-align:left;white-space:nowrap;vertical-align:top}
table.usage th{color:var(--dim);font-size:.74rem}table.usage tr:last-child td{border-bottom:0}
.num{text-align:right!important;font-variant-numeric:tabular-nums}.dim{color:var(--dim)}
.families{display:flex;gap:.75rem;flex-wrap:wrap;margin:.5rem 0;font-size:.8rem;color:var(--dim)}
.swatch{display:inline-block;width:.7rem;height:.7rem;border-radius:2px;margin-right:.25rem}
.chart{overflow-x:auto;border:1px solid var(--line);border-radius:10px;background:var(--card);padding:.5rem}
.chart svg{display:block;min-width:620px;width:100%;height:260px}.chart text{fill:var(--dim);font-size:11px}
.chart .axis{stroke:var(--line);stroke-width:1}.chart .grid{stroke:var(--line);stroke-width:.5}
.pie{display:flex;gap:1.2rem;flex-wrap:wrap;align-items:center;border:1px solid var(--line);
 border-radius:10px;background:var(--card);padding:.8rem}
.pie svg{width:180px;height:180px;flex:none}.pie svg text{fill:var(--fg);font-size:13px}
.pie svg .sub{fill:var(--dim);font-size:10px}.pie table.usage{width:auto;flex:1;min-width:260px}
.issue a{color:var(--accent);text-decoration:none}.issue a:hover{text-decoration:underline}
@media(max-width:760px){.filters{align-items:stretch}.filters label{min-width:45%}}
"""


def _int(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def _token(value) -> str:
    return "미계측" if value is None else f"{_int(value):,}"


def _split(value) -> str:
    """`#726` — 입력 나눔 칸. 나눌 수 없으면(None) 「—」 — 0 이 아니다."""
    return "—" if value is None else f"{_int(value):,}"


def _family(value) -> str:
    value = str(value or "unknown").lower()
    return value if value in _FAMILIES else "unknown"


def _label(value) -> str:
    return _FAMILY_LABEL[_family(value)]


def _options(values, selected, labels=None) -> str:
    out = []
    for value in values:
        label = (labels or {}).get(value, value)
        sel = " selected" if value == selected else ""
        out.append(f'<option value="{html.escape(value, quote=True)}"{sel}>{html.escape(label)}</option>')
    return "".join(out)


def _period_links(report: dict) -> str:
    current = str(report.get("period") or "daily")
    base = {key: str(report.get(key) or "") for key in ("project", "start", "end", "family", "source")}
    links = []
    for period, label in _PERIOD_LABEL.items():
        query = urlencode({**base, "period": period})
        on = " on" if period == current else ""
        links.append(f'<a class="{on.strip()}" href="/usage?{html.escape(query, quote=True)}">{label}</a>')
    return '<div class="periods" aria-label="집계 기간">' + "".join(links) + "</div>"


def _filters(report: dict) -> str:
    projects = [str(p) for p in (report.get("projects") or [])]
    project_values = [""] + projects
    project_labels = {"": "전체 프로젝트", **{p: p for p in projects}}
    return f"""<form class="filters" method="get" action="/usage">
<label>프로젝트<select name="project">{_options(project_values, str(report.get('project') or ''), project_labels)}</select></label>
<label>시작일<input type="date" name="start" value="{html.escape(str(report.get('start') or ''), quote=True)}"></label>
<label>종료일<input type="date" name="end" value="{html.escape(str(report.get('end') or ''), quote=True)}"></label>
<label>모델 계열<select name="family">{_options([''] + list(_FAMILIES), str(report.get('family') or ''), {'': '전체 계열', **_FAMILY_LABEL})}</select></label>
<label>기록<select name="source">{_options(list(_SOURCE_LABEL), str(report.get('source') or 'dispatch'), _SOURCE_LABEL)}</select></label>
<input type="hidden" name="period" value="{html.escape(str(report.get('period') or 'daily'), quote=True)}">
<button type="submit">적용</button></form>"""


def _legend() -> str:
    return '<div class="families" aria-label="모델 계열 범례">' + "".join(
        f'<span><i class="swatch" style="background:{_FAMILY_COLOR[k]}"></i>{_FAMILY_LABEL[k]}</span>'
        for k in _FAMILIES) + "</div>"


def _chart(report: dict) -> str:
    buckets = report.get("buckets") or []
    dates = sorted({str(b.get("date") or "") for b in buckets if b.get("date")})
    values = {(str(b.get("date") or ""), _family(b.get("family"))):
              (None if b.get("tokens") is None else _int(b.get("tokens"))) for b in buckets}
    maximum = max((v for v in values.values() if v is not None), default=0)
    width, height, left, top, bottom = max(620, 90 + len(dates) * 70), 260, 60, 20, 48
    plot_h = height - top - bottom
    scale_max = maximum or 1
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="기간별 측정 토큰 그래프">']
    for step in range(5):
        y = top + plot_h * step / 4
        val = round(scale_max * (4 - step) / 4)
        parts.append(f'<line class="grid" x1="{left}" y1="{y:.1f}" x2="{width-10}" y2="{y:.1f}"/><text x="4" y="{y+4:.1f}">{val:,}</text>')
    parts.append(f'<line class="axis" x1="{left}" y1="{top}" x2="{left}" y2="{top+plot_h}"/>')
    group_w = (width - left - 15) / max(1, len(dates))
    bar_w = max(2, min(10, (group_w - 8) / len(_FAMILIES)))
    for di, date in enumerate(dates):
        gx = left + di * group_w + 4
        for fi, family in enumerate(_FAMILIES):
            value = values.get((date, family))
            if value is None:
                continue
            bar_h = (value / scale_max) * plot_h
            x, y = gx + fi * bar_w, top + plot_h - bar_h
            title = html.escape(f"{date} · {_FAMILY_LABEL[family]} · {value:,} 토큰")
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(1, bar_w-1):.1f}" height="{bar_h:.1f}" fill="{_FAMILY_COLOR[family]}"><title>{title}</title></rect>')
        parts.append(f'<text x="{gx:.1f}" y="{height-25}">{html.escape(date)}</text>')
    parts.append("</svg>")
    if not dates:
        parts.append('<div class="note">선택한 조건에 기간별 기록이 없다.</div>')
    return '<div class="chart">' + "".join(parts) + "</div>"


def _family_tokens(report) -> dict:
    """보고서의 models 에서 계열별 측정 토큰. 미계측(None)은 0 으로 세지 않고 빠진다."""
    out: dict[str, int] = {}
    for m in (report or {}).get("models") or []:
        if not isinstance(m, dict) or m.get("tokens") is None:
            continue
        family = _family(m.get("family"))
        out[family] = out.get(family, 0) + _int(m.get("tokens"))
    return out


_PIE_TITLE = "모델 계열별 토큰 비율 — 모두 보기 기준"
_PIE_NOTE = ("이 그림은 화면의 기간·프로젝트 필터를 따르되, 선택한 기록과 무관하게 언제나 "
             "모두 보기(Claude·Codex는 대화 세션 기록, 그 밖은 작업 실행 기록)로 센다 — 같은 호출을 두 번 세지 않는다.")
_PIE_FAMILY_NOTE = ("계열 필터를 골랐으므로 그 계열 안의 모델별 비율을 그린다. 상위 {n}개 밖의 모델은 「기타」로 묶는다.")
_PIE_MODELS = 6
_MODEL_COLORS = ("#58a6ff", "#3fb950", "#d2a8ff", "#e3b341", "#f778ba", "#ff7b72")
_OTHER_COLOR = "#8b949e"


def _pie_title(family: str) -> str:
    if not family:
        return _PIE_TITLE
    return f"{_FAMILY_LABEL[_family(family)]} 모델별 토큰 비율 — 모두 보기 기준"


def _model_tokens(report, family: str) -> list[tuple[str, int]]:
    """그 계열 안의 모델별 측정 토큰(큰 순). 미계측(None)은 빠진다."""
    out: dict[str, int] = {}
    for m in (report or {}).get("models") or []:
        if not isinstance(m, dict) or m.get("tokens") is None or _family(m.get("family")) != family:
            continue
        name = str(m.get("model") or "모델 미상")
        out[name] = out.get(name, 0) + _int(m.get("tokens"))
    return sorted(((k, v) for k, v in out.items() if v > 0), key=lambda kv: (-kv[1], kv[0]))


def _pct(value: int, total: int) -> str:
    share = value / total * 100
    return "&lt;0.1%" if 0 < share < 0.05 else f"{share:.1f}%"    # 0이 아닌데 0.0%로 읽히지 않게


def _pie(pie_report, family: str = "") -> str:
    """측정 토큰 도넛(인라인 SVG) + 백분율·토큰 범례 표. 자료가 없으면 빈 상태.

    family 가 비면 계열별, 있으면 그 계열 안의 모델별(상위 `_PIE_MODELS` + 기타)."""
    family = _family(family) if family else ""
    note = f'<div class="sub">{html.escape(_PIE_NOTE)}</div>'
    if family:
        note += f'<div class="sub">{html.escape(_PIE_FAMILY_NOTE.format(n=_PIE_MODELS))}</div>'
    if pie_report is None:
        return note + '<div class="note">모두 보기 기준 비율 자료를 읽지 못했다.</div>'
    if family:
        models = _model_tokens(pie_report, family)
        rows = [(name, _MODEL_COLORS[i], v) for i, (name, v) in enumerate(models[:_PIE_MODELS])]
        rest = sum(v for _, v in models[_PIE_MODELS:])
        if rest:
            rows.append(("기타", _OTHER_COLOR, rest))
        head = "모델"
    else:
        tokens = _family_tokens(pie_report)
        rows = [(_FAMILY_LABEL[f], _FAMILY_COLOR[f], tokens[f]) for f in _FAMILIES if tokens.get(f, 0) > 0]
        head = "계열"
    total = sum(v for _, _, v in rows)
    if total <= 0:
        return note + '<div class="note">선택한 조건에 측정 토큰 기록이 없어 비율을 그리지 않는다.</div>'
    size, r, width = 180, 70, 26
    circ = 2 * math.pi * r
    gap = 2.0 if len(rows) > 1 else 0.0            # 조각 사이 2px 표면 틈 (한 계열이면 온전한 원)
    parts = [f'<svg viewBox="0 0 {size} {size}" role="img" aria-label="{html.escape(_pie_title(family), quote=True)}">',
             f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="var(--line)" stroke-width="{width}"/>']
    offset = 0.0
    for label, color, value in rows:
        share = value / total
        length = max(0.5, share * circ - gap)
        # 모델 이름은 기록에서 오므로 escape 한다 — `_pct` 는 이미 HTML(`&lt;0.1%`)이라 다시 감싸지 않는다(R57-1)
        title = f"{html.escape(label)} · {_pct(value, total)} · {value:,} 토큰"
        parts.append(
            f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="{color}" '
            f'stroke-width="{width}" stroke-dasharray="{length:.2f} {circ:.2f}" '
            f'stroke-dashoffset="{-offset:.2f}" transform="rotate(-90 {size/2} {size/2})">'
            f'<title>{title}</title></circle>')
        offset += share * circ
    parts.append(f'<text x="{size/2}" y="{size/2}" text-anchor="middle">{total:,}</text>'
                 f'<text class="sub" x="{size/2}" y="{size/2 + 15}" text-anchor="middle">측정 토큰</text></svg>')
    legend = "".join(
        f'<tr><td><i class="swatch" style="background:{c}"></i>{html.escape(label)}</td>'
        f'<td class="num">{_pct(v, total)}</td><td class="num">{v:,}</td></tr>' for label, c, v in rows)
    table = (f'<table class="usage"><caption>도넛 대체 표</caption><tr><th>{head}</th><th>비율</th>'
             f'<th>측정 토큰</th></tr>{legend}</table>')
    return note + '<div class="pie">' + "".join(parts) + table + "</div>"


def _bucket_table(report: dict) -> str:
    rows = []
    for b in report.get("buckets") or []:
        rows.append(f"<tr><td>{html.escape(str(b.get('date') or ''))}</td><td>{_label(b.get('family'))}</td>"
                    f"<td class=\"num\">{_int(b.get('calls'))}</td><td class=\"num\">{_int(b.get('failed_calls'))}</td>"
                    f"<td class=\"num\">{_int(b.get('unmeasured_calls'))}</td><td class=\"num\">{_token(b.get('tokens'))}</td></tr>")
    if not rows:
        rows.append('<tr><td colspan="6" class="dim">기록 없음</td></tr>')
    return '<div class="wrap"><table class="usage"><caption>그래프 대체 표</caption><tr><th>기간 시작</th><th>계열</th><th>호출</th><th>실패</th><th>미계측</th><th>측정 토큰</th></tr>' + "".join(rows) + "</table></div>"


def _model_table(report: dict) -> str:
    models = report.get("models") or []
    rows = []
    for m in models:
        rows.append(f"<tr><td>{_label(m.get('family'))}</td><td>{html.escape(str(m.get('model') or '모델 미상'))}</td>"
                    f"<td class=\"num\">{_int(m.get('calls'))}</td><td class=\"num\">{_int(m.get('measured_calls'))}</td>"
                    f"<td class=\"num\">{_int(m.get('unmeasured_calls'))}</td><td class=\"num\">{_int(m.get('failed_calls'))}</td>"
                    f"<td class=\"num\">{_token(m.get('tokens'))}</td>"
                    f"<td class=\"num\">{_split(m.get('input_uncached'))}</td>"
                    f"<td class=\"num\">{_split(m.get('input_cached'))}</td></tr>")
    if not rows:
        rows.append('<tr><td colspan="9" class="dim">기록 없음</td></tr>')
    if models and not any(_family(m.get("family")) == "gemini" for m in models):
        rows.append('<tr><td>Gemini</td><td colspan="8" class="dim">기록 없음</td></tr>')
    return '<div class="wrap"><table class="usage"><tr><th>계열</th><th>실제 모델</th><th>호출</th><th>측정</th><th>미계측</th><th>실패</th><th>측정 토큰</th><th>비캐시 입력</th><th>캐시 입력</th></tr>' + "".join(rows) + "</table></div>"


# `#1022` — 미분류 원인 이름(보고서의 cause 키 → 화면). 모르는 값은 그대로 이스케이프해 보인다
_CAUSE_LABEL = {
    "empty_cwd": "빈 작업 경로 (agy 헤드리스 등)",
    "master_home": "마스터 홈 (~)",
    "windows_double_slash": "Windows 이중 구분자",
    "ax_issues": "일감 worktree (.ax-issues) — 체크아웃 밖",
    "tmp_ax": "레인 임시 디렉터리 (/tmp/ax-* · .ax-worktrees/ax-*)",  # #1194 분류와 일치(#1199)
    "tmp_other": "기타 /tmp",
    "other": "기타 경로",
    "unknown": "원인 모름 — 원본 보존 기간 지남",
}


def _unassigned_table(report: dict) -> str:
    """`#1022` — 미분류 세션 원인별. 보고서에 키가 없거나 비면 「미분류 없음」(라우트 검사는 {} 를 준다)."""
    rows = []
    for row in report.get("unassigned") or []:
        if not isinstance(row, dict):
            continue
        cause = str(row.get("cause") or "")
        rows.append(f'<tr><td>{html.escape(_CAUSE_LABEL.get(cause, cause))}</td>'
                    f'<td class="num">{_int(row.get("sessions")):,}</td>'
                    f'<td class="num">{_int(row.get("calls")):,}</td>'
                    f'<td class="num">{_int(row.get("unmeasured_calls")):,}</td>'
                    f'<td class="num">{_token(row.get("tokens"))}</td></tr>')
    if not rows:
        rows.append('<tr><td colspan="5" class="dim">미분류 없음</td></tr>')
    return ('<div class="wrap"><table class="usage"><tr><th>원인</th><th>세션</th><th>호출</th>'
            '<th>미계측</th><th>측정 토큰</th></tr>' + "".join(rows) + "</table></div>")


def _unassigned_section(report: dict, source: str) -> str:
    if source not in ("session", "all") or report.get("project"):
        return ""
    return ('<h2>미분류 세션 — 원인별</h2><div class="sub">프로젝트에 귀속되지 않은 대화 세션이다. '
            '원인은 수집 때 작업 경로로 판정하며, 보존 기간이 지나 원본이 없는 옛 세션은 「원인 모름」이다.</div>'
            + _unassigned_table(report))


_CONDUCTOR_KEYS = ("calls", "first_input", "last_input", "input_sum", "uncached_sum",
                   "output_sum", "tool_calls")


def _conductor_table(report: dict) -> str:
    """`#726` — 지휘 세션 표. 사본이 없으면 「미수집」, 읽기 실패면 「읽기 실패」(0 이 아니다)."""
    rows = []
    for row in report.get("conductor_sessions") or []:
        if not isinstance(row, dict):
            continue
        sid = html.escape(str(row.get("session_id") or "")[:8])
        head = (f'<tr><td>{html.escape(str(row.get("at") or ""))}</td>'
                f'<td>{html.escape(str(row.get("task_id") or ""))}</td>'
                f'<td>{html.escape(str(row.get("worker") or ""))}</td>'
                f'<td>{html.escape(str(row.get("mode") or ""))}</td><td>{sid}</td>')
        metrics = row.get("metrics")
        if isinstance(metrics, dict):
            cells = "".join(f'<td class="num">{_split(metrics.get(k))}</td>' for k in _CONDUCTOR_KEYS)
        else:
            label = "읽기 실패" if row.get("read_error") else "미수집"
            cells = f'<td colspan="{len(_CONDUCTOR_KEYS)}" class="dim">{label}</td>'
        rows.append(head + cells + "</tr>")
    if not rows:
        rows.append(f'<tr><td colspan="{5 + len(_CONDUCTOR_KEYS)}" class="dim">세션 id 가 있는 작업 실행 기록 없음</td></tr>')
    return ('<div class="wrap"><table class="usage"><tr><th>시각</th><th>조각</th><th>워커</th><th>지휘</th>'
            '<th>세션</th><th>호출</th><th>첫 입력</th><th>끝 입력</th><th>입력 합</th><th>비캐시 합</th>'
            '<th>출력 합</th><th>도구 호출</th></tr>' + "".join(rows) + "</table></div>")


def _issue_table(report: dict) -> str:
    rows = []
    for issue in report.get("issues") or []:
        issue_id = _int(issue.get("issue_id"))
        number = (f'<a href="http://192.168.0.57:8080/issues/{issue_id}">#{issue_id}</a>'
                  if issue_id > 0 else '<span class="dim">미연결</span>')
        families = ", ".join(_label(v) for v in (issue.get("families") or [])) or "—"
        rows.append(f'<tr><td class="issue">{number}</td><td>{html.escape(str(issue.get("title") or ""))}</td>'
                    f'<td>{html.escape(str(issue.get("project") or ""))}</td><td>{html.escape(families)}</td>'
                    f'<td class="num">{_int(issue.get("calls"))}</td><td class="num">{_int(issue.get("failed_calls"))}</td>'
                    f'<td class="num">{_int(issue.get("unmeasured_calls"))}</td><td class="num">{_token(issue.get("tokens"))}</td>'
                    f'<td>{html.escape(str(issue.get("last_at") or ""))}</td></tr>')
    if not rows:
        rows.append('<tr><td colspan="9" class="dim">연결된 레드마인 일감 기록 없음</td></tr>')
    return '<div class="wrap"><table class="usage"><tr><th>번호</th><th>큐 제목</th><th>프로젝트</th><th>참여 모델 계열</th><th>호출</th><th>실패</th><th>미계측</th><th>측정 토큰</th><th>최근 작업 시각</th></tr>' + "".join(rows) + "</table></div>"


def _conductor_section(report: dict, source: str) -> str:
    if source != "dispatch":
        return ""
    return ('<h2>지휘 세션</h2><div class="sub">작업 실행 기록의 세션 id 로 수집된 워커 세션 사본을 읽어 붙인다. '
            '입력은 캐시를 포함한 값이고, 비캐시 합은 입력에서 캐시 읽기를 뺀 합이다. '
            '사본이 아직 없으면 미수집이다(0 이 아니다).</div>' + _conductor_table(report))


def _reusable_for_pie(report: dict) -> bool:
    # 도넛은 화면과 같은 계열 필터를 쓴다(#736) — 모두 보기면 계열과 무관하게 같은 보고서다
    return str(report.get("source") or "") == "all"


def _pie_family(report: dict) -> str:
    value = str(report.get("family") or "")
    return _family(value) if value else ""


def render(report: dict, pie_report: dict | None = None) -> bytes:
    # [DOC] 공용 nav.nav_html('/usage')와 SIDE_CSS 사용. 보고서의 숫자와 큐 제목만 표시.
    #    pie_report 가 없고 report 자체가 모두 보기면 그것으로 도넛을 그린다(계열 필터는 같다).
    if pie_report is None and _reusable_for_pie(report):
        pie_report = report
    totals = report.get("totals") or {}
    warnings = "".join(f'<div class="warning">{html.escape(str(w))}</div>'
                       for w in (report.get("warnings") or []))
    source = str(report.get("source") or "dispatch")
    session_note = ('<div class="note">작업 실행 기록과 대화 세션 기록은 서로 겹칠 수 있어 합산하지 않는다. '
                    '대화 세션은 확정 장부(session_id)로, 없으면 작업 디렉토리로 프로젝트를 판정하며, 판정되지 않은 세션은 '
                    '전체 프로젝트 보기의 「미분류 세션 — 원인별」 표로 나눈다. 일감에는 연결되지 않는다.</div>' if source == "session"
                    else '<div class="note">모두 보기는 Claude·Codex를 대화 세션 기록에서, 그 밖의 계열을 작업 실행 기록에서 센다 — '
                    '같은 호출을 두 번 세지 않는다. 일감별 표는 작업 실행 기록에서 본다.</div>' if source == "all"
                    else '<div class="note">작업 실행 기록과 대화 세션 기록은 서로 겹칠 수 있어 합산하지 않는다.</div>')
    body = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AX 클러스터 — LLM 사용량</title>
<style>{_CSS}{SIDE_CSS}{_EXTRA}</style></head><body><div class="shell">{nav_html('/usage')}<main>
<h1>LLM 사용량</h1><div class="sub">작업과 토큰을 기간·프로젝트·모델 계열별로 본다</div>
{_period_links(report)}{_filters(report)}{warnings}{session_note}
<div class="stats"><div class="stat"><b>{_int(totals.get('calls')):,}</b><span>호출</span></div>
<div class="stat"><b>{_int(totals.get('failed_calls')):,}</b><span>실패</span></div>
<div class="stat"><b>{_int(totals.get('unmeasured_calls')):,}</b><span>미계측 호출</span></div>
<div class="stat"><b>{_token(totals.get('tokens'))}</b><span>측정 토큰</span></div>
<div class="stat"><b>{_split(totals.get('input_uncached'))}</b><span>비캐시 입력</span></div>
<div class="stat"><b>{_split(totals.get('input_cached'))}</b><span>캐시 입력</span></div>
<div class="stat"><b>{_int(totals.get('issues')):,}</b><span>연결 일감</span></div>
<div class="stat"><b>{_int(totals.get('unlinked_calls')):,}</b><span>미연결 호출</span></div></div>
<div class="note">토큰은 측정된 호출만 합산하며 부분 미계측 건수는 따로 표시한다. Claude 입력에는 캐시 읽기·생성을 더하고, Codex의 캐시 입력은 다시 더하지 않는다. reasoning은 output의 부분집합이므로 중복 합산하지 않는다. <b>미계측</b>은 실제 0과 다르다.</div>
<h2>{html.escape(_pie_title(_pie_family(report)))}</h2>{_pie(pie_report, _pie_family(report))}
<h2>기간별 측정 토큰</h2>{_legend()}{_chart(report)}{_bucket_table(report)}
<h2>실제 모델별 요약</h2>{_model_table(report)}
{_unassigned_section(report, source)}
<h2>레드마인 일감별 작업</h2><div class="sub">제목은 작업 큐에 저장된 제목이다.</div>{_issue_table(report)}
{_conductor_section(report, source)}
</main></div></body></html>"""
    return body.encode("utf-8")


def page(query=None, *, loader=None, pie_loader=None) -> tuple:
    # [DOC] build_report와 동결 키워드로 연결. ValueError/IO 오류를 안전한 HTTP 안내로 변환.
    #    [중요] 도넛용 두 번째 조회(source=all·같은 family)는 pie_loader 로 한다. 기본은 loader 가
    #    없을 때만 build_report — 주입 loader 의 호출 계약(한 번, 같은 키워드)을 바꾸지 않는다.
    if loader is None:
        from ..work.usage_dashboard import build_report
        loader = build_report
        if pie_loader is None:
            pie_loader = build_report
    query = query or {}

    def one(key: str) -> str:
        value = query.get(key, "") if hasattr(query, "get") else ""
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        return str(value or "")

    params = {key: one(key) for key in ("project", "period", "start", "end", "family", "source")}
    params["period"] = params["period"] or "daily"
    params["source"] = params["source"] or "dispatch"
    try:
        report = loader(**params)
    except ValueError:
        return 400, _error_page("필터 값이 올바르지 않다. 날짜와 선택 항목을 확인한다.")
    except Exception:  # noqa: BLE001 - 저장소/로그 읽기 실패를 사용자에게 노출하지 않는다.
        return 503, _error_page("사용량 기록을 읽지 못했다. 잠시 뒤 다시 시도한다.")
    pie_report = None
    if isinstance(report, dict) and _reusable_for_pie(report):
        pie_report = report                      # 이미 모두 보기 — 다시 세지 않는다
    elif pie_loader is not None:
        try:
            pie_report = pie_loader(**{**params, "source": "all"})
        except Exception as exc:  # noqa: BLE001 - 도넛 실패가 화면을 막지 않는다. 안내는 고정 문구다.
            print(f"[usage-page] 모두 보기 비율 조회 실패: {type(exc).__name__}", file=sys.stderr)
            pie_report = None
    return 200, render(report, pie_report)


def _error_page(message: str) -> bytes:
    body = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AX 클러스터 — LLM 사용량</title>
<style>{_CSS}{SIDE_CSS}{_EXTRA}</style></head><body><div class="shell">{nav_html('/usage')}
<main><h1>LLM 사용량</h1><div class="warning">{html.escape(message)}</div></main></div></body></html>"""
    return body.encode("utf-8")
