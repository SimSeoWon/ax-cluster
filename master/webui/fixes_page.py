"""리뷰·플랜 게시판 (`/reviews` 목록 · `/reviews/<번호>` 상세, `#629`).

사용자 요청 2026-09-16:
    *"코드 작업을 메인 브랜치에 커밋하면 자동으로 리뷰를 작성하는데, 이걸 보여주는 웹UX와 [이때 각
    리뷰나 플랜 문서마다 인덱스나 시리얼 넘버가 있고]"*
    *"웹 화면에서 게시판처럼 클릭하면 상세 페이지가 떠지면 좋겠다고"* ·
    *"클릭하면 해당 시리얼넘버[R32]를 캡처해서 클로드에 붙여넣을 수 있다던지"*

    목록   번호·날짜·작성자·항목 수·심각도·결정 상태 — 번호를 누르면 상세, [복사]는 `R32 검토해볼까?`
    상세   복사 상자(요청 문구·번호) · 항목 표 + 결정 · 리뷰·플랜 원문 전체

[중요] **상세는 LAN 공개다 — 사용자 결정 2026-09-16.** 처음엔 「요약만」(본문은 8101 토큰 경로로만)
이었고, 상세 페이지를 요청하며 공개 범위를 다시 물었을 때 사용자가 **LAN 공개(클릭하면 바로)** 를
골랐다. 8103 은 인증이 없고 남은 방어는 ufw LAN 한 겹이다(`machines/sim-desktop.md`).
[주의] 목록은 여전히 요약만 싣는다 — 본문은 번호를 눌러 들어간 자리에서만 나온다.
[주의] **예외 문자열을 화면에 싣지 않는다** — `str(OSError)` 에 절대 경로가 들어 있다
(`orchestration.py` 머리말과 같은 이유). 사유는 고정 문구, 실제 예외는 로그(stderr → 저널)다.
[주의] **복사는 `navigator.clipboard` 만으로는 안 된다** — `http://192.168.0.57` 은 보안 문맥이
아니라 그 API 가 막힌다. `execCommand('copy')` 로 떨어지고, 그것도 안 되면 버튼이 직접 선택하라고 말한다.
"""
from __future__ import annotations

import html
import re
import sys
from urllib.parse import quote

from ..status import _CSS
from .nav import SIDE_CSS, nav_html

_EXTRA = """
.tabs{display:flex;gap:.4rem;flex-wrap:wrap;margin:0 0 1rem}
.tabs a{font-size:.8rem;padding:.2rem .7rem;border-radius:6px;border:1px solid var(--line);
 color:var(--dim);text-decoration:none}
.tabs a.on{color:var(--fg);border-color:var(--accent)}
.stats{display:flex;gap:.7rem;flex-wrap:wrap;margin:.2rem 0 1rem}
.stat{border:1px solid var(--line);border-radius:10px;background:var(--card);padding:.55rem .85rem;
 min-width:7.5rem}
.stat b{display:block;font-size:1.25rem;font-variant-numeric:tabular-nums}
.stat span{color:var(--dim);font-size:.78rem}
.note{border:1px solid var(--line);border-left:4px solid var(--accent);background:var(--card);
 border-radius:8px;padding:.7rem .9rem;margin:.9rem 0;font-size:.88rem}
.note code{color:var(--accent)}
.wrap{overflow-x:auto;border:1px solid var(--line);border-radius:10px;background:var(--card)}
table.fx{border-collapse:collapse;width:100%;font-size:.84rem}
table.fx th,table.fx td{padding:.42rem .6rem;border-bottom:1px solid var(--line);text-align:left;
 white-space:nowrap;vertical-align:top}
table.fx th{color:var(--dim);font-weight:600;font-size:.76rem}
table.fx tr:last-child td{border-bottom:0}
table.fx tr.row:hover td{background:rgba(88,166,255,.06)}
table.fx td.wide{white-space:normal;min-width:16rem}
.serial a{font-family:ui-monospace,Menlo,monospace;font-weight:650;color:var(--accent);
 text-decoration:none}
.serial a:hover{text-decoration:underline}
.mono{font-family:ui-monospace,Menlo,monospace;color:var(--dim)}
.num{font-variant-numeric:tabular-nums;text-align:right}
.sev-high{color:var(--danger,#f85149);font-weight:650}
.sev-mid{color:var(--warning)}
.zero{color:var(--dim)}
.chip{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:0 .45rem;
 margin-right:.25rem;font-size:.74rem;white-space:nowrap}
.chip.open{color:var(--dim)}
.chip.applied{border-color:var(--accent);color:var(--accent)}
.chip.dismissed{color:var(--dim);text-decoration:line-through}
.chip.stale{border-style:dashed;color:var(--warning)}
.chip.failed{border-color:var(--warning);color:var(--warning)}
.chip.accepted{color:var(--fg)}
.missing{color:var(--dim);font-style:italic}
.pri{display:inline-block;border:1px solid var(--line);border-radius:6px;padding:0 .4rem;margin-right:.25rem;
 font-size:.74rem;white-space:nowrap;font-variant-numeric:tabular-nums}
.pri.p0{border-color:var(--danger,#f85149);color:var(--danger,#f85149);font-weight:650}
.pri.p1{border-color:var(--warning);color:var(--warning);font-weight:650}
.pri.p2{color:var(--fg)}
.pri.wait{border-style:dashed;color:var(--warning)}
.pri.p3,.pri.info,.pri.none{color:var(--dim)}
.pfilter a,.pfilter b{margin-right:.45rem}
.empty{color:var(--dim);padding:.8rem}
button.cp{font:inherit;font-size:.74rem;padding:.12rem .55rem;border-radius:6px;cursor:pointer;
 border:1px solid var(--line);background:transparent;color:var(--dim)}
button.cp:hover{color:var(--accent);border-color:var(--accent)}
.copybox{display:flex;gap:.6rem;flex-wrap:wrap;align-items:center;border:1px solid var(--accent);
 border-radius:10px;background:var(--card);padding:.75rem .9rem;margin:.4rem 0 1rem}
.copybox .phrase{font-family:ui-monospace,Menlo,monospace;font-size:1.15rem;font-weight:650;
 color:var(--accent);user-select:all;padding:.15rem .5rem;border:1px dashed var(--line);border-radius:6px}
.copybox button.cp{font-size:.82rem;padding:.3rem .8rem;color:var(--fg)}
.copybox .hint{color:var(--dim);font-size:.8rem;flex-basis:100%}
.meta{color:var(--dim);font-size:.85rem;margin:.2rem 0 .6rem}
.meta b{color:var(--fg);font-weight:600}
.decision{font-size:.78rem;color:var(--dim);margin-top:.2rem;white-space:normal}
.back{font-size:.82rem;color:var(--dim);text-decoration:none}
details.src{margin:1rem 0}
details.src summary{cursor:pointer;color:var(--dim);font-size:.85rem}
.doc{border:1px solid var(--line);border-radius:10px;background:var(--card);padding:.4rem 1rem 1rem;
 margin-top:.5rem;font-size:.88rem;line-height:1.55}
.doc h2,.doc h3,.doc h4,.doc h5{margin:1rem 0 .4rem}
.doc h3{font-size:1rem;color:var(--accent)}
.doc h4,.doc h5{font-size:.9rem}
.doc code{color:var(--accent)}
.doc pre.fm{color:var(--dim);font-size:.8rem;white-space:pre-wrap}
.doc .wrap{margin:.3rem 0 .6rem}
.doc .mod{border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:10px;
 background:var(--bg);margin:1rem 0;padding:.2rem .9rem .7rem;min-width:0;max-width:100%}
.doc .mod-head{display:flex;flex-wrap:wrap;gap:.3rem .8rem;align-items:baseline;
 border-bottom:1px solid var(--line);padding:.55rem 0 .45rem;margin-bottom:.3rem}
.doc .mod-name{font-family:ui-monospace,Menlo,monospace;font-size:1.08rem;font-weight:700;
 color:var(--fg);overflow-wrap:anywhere;min-width:0}
.doc .mod-count{font-size:.78rem;color:var(--dim);font-variant-numeric:tabular-nums}
.doc .mod-count b{color:var(--fg);font-weight:650}
.doc .mod h4.sub{font-size:.84rem;font-weight:600;color:var(--dim);margin:.8rem 0 .3rem}
"""

_COPY_JS = """<script>
function axFallbackCopy(t){var a=document.createElement('textarea');a.value=t;
a.setAttribute('readonly','');a.style.position='fixed';a.style.opacity='0';
document.body.appendChild(a);a.select();var ok=false;
try{ok=document.execCommand('copy');}catch(e){ok=false;}document.body.removeChild(a);return ok;}
function axCopy(btn){var t=btn.getAttribute('data-copy');var label=btn.textContent;
function done(ok){btn.textContent=ok?'복사됨 ✓':'복사 실패 — 직접 선택';
setTimeout(function(){btn.textContent=label;},1600);}
if(navigator.clipboard&&window.isSecureContext){
navigator.clipboard.writeText(t).then(function(){done(true);},function(){done(axFallbackCopy(t));});
}else{done(axFallbackCopy(t));}}
</script>"""

STATE_LABEL = {"open": "미결", "accepted": "적용 예정", "applied": "적용됨",
               "dismissed": "기각", "stale": "대조 대기", "failed": "실패"}
# `#1270` — stale 은 결론이 아니다(지금 main 대조 뒤 applied·dismissed 로 옮긴다) — 미결 쪽에 둔다
_STATE_ORDER = ("open", "stale", "accepted", "applied", "failed", "dismissed")
_SEV_LABEL = {"high": "높음", "mid": "중간", "low": "낮음"}


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def ask_phrase(serial: str) -> str:
    """`.33` 에 붙여넣을 요청 문구 — `ax-fix` 스킬의 발동 문구와 같은 모양이다."""
    return f"{serial} 검토해볼까?"


def _copy_btn(text: str, label: str = "복사") -> str:
    return (f'<button class="cp" type="button" data-copy="{html.escape(text, quote=True)}" '
            f'onclick="axCopy(this)">{html.escape(label)}</button>')


def _detail_href(serial: str, project: str) -> str:
    return f"/reviews/{quote(serial)}?project={quote(project)}"


def _chips(states: dict) -> str:
    out = []
    for k in _STATE_ORDER:
        n = (states or {}).get(k)
        if n:
            out.append(f'<span class="chip {k}">{STATE_LABEL[k]} {n}</span>')
    return "".join(out) or '<span class="zero">—</span>'


def _sev(n: int, cls: str, total: int | None = None) -> str:
    title = f' title="전체 {total}"' if total is not None else ""
    return f'<td class="num {cls if n else "zero"}"{title}>{n}</td>'


def _unresolved(d: dict) -> dict:
    """`#1271` — 미결(open+stale) 심각도. 상태별 집계가 없는 옛 응답은 전체 수로 둔다."""
    sbs = d.get("severity_by_state")
    if not isinstance(sbs, dict):
        return d.get("severity") or {}
    return {k: sum(int((sbs.get(st) or {}).get(k) or 0) for st in ("open", "stale"))
            for k in ("high", "mid", "low")}


# `#1342` — 우선순위 표시 순서와 칩 색. 값 목록은 `review_priority.PRIORITIES` 가 정본이다
_PRI_CLASS = {"P0": "p0", "P1": "p1", "P2": "p2", "P3": "p3", "검증 대기": "wait", "정보": "info", "미평가": "none"}


def _pri_chip(p: str, n: int | None = None) -> str:
    cls = _PRI_CLASS.get(p, "none")
    return f'<span class="pri {cls}">{html.escape(p)}{"" if n is None else " " + str(int(n))}</span>'


def _open_priority(d: dict) -> dict:
    """`#1342` — 미결(open+stale) 우선순위 건수. 집계가 없는 옛 응답은 빈 dict 다."""
    pbs = d.get("priority_by_state")
    if not isinstance(pbs, dict):
        return {}
    out: dict = {}
    for st in ("open", "stale"):
        for k, v in (pbs.get(st) or {}).items():
            out[k] = out.get(k, 0) + int(v or 0)
    return out


def _priority_chips(d: dict) -> str:
    from ..context_synth.review_priority import PRIORITIES
    got = _open_priority(d)
    return "".join(_pri_chip(p, got[p]) for p in PRIORITIES if got.get(p)) or "<span class=zero>—</span>"


def _priority_cell(d: dict) -> str:
    from ..context_synth.review_priority import PRIORITIES
    total = d.get("priority") or {}
    title = " · ".join(f"{p} {int(total[p])}" for p in PRIORITIES if total.get(p))
    return (f'<td title="{html.escape("전체 " + title, quote=True) if title else ""}">'
            f'{_priority_chips(d)}</td>')


def _serial_cell(d: dict, project: str) -> str:
    s = d["serial"]
    return (f'<td class="serial"><a href="{_detail_href(s, project)}">{html.escape(s)}</a></td>')


def _review_rows(docs: list, project: str, empty: str = "자동 리뷰가 아직 없다") -> str:
    rows = []
    for d in docs:
        sev = d.get("severity") or {}
        un = _unresolved(d)
        miss = ' <span class="missing">(파일 없음)</span>' if d.get("missing") else ""
        rows.append(
            '<tr class="row">' + _serial_cell(d, project)
            + f'<td>{html.escape(d.get("created") or "")}</td>'
            f'<td>{html.escape(d.get("author") or "")}</td>'
            f'<td class="mono">{html.escape(d.get("commit") or "")}</td>'
            f'<td class="num">{int(d.get("files") or 0)}</td>'
            f'<td class="num">{int(d.get("items") or 0)}</td>'
            + _sev(int(un.get("high") or 0), "sev-high", int(sev.get("high") or 0))
            + _sev(int(un.get("mid") or 0), "sev-mid", int(sev.get("mid") or 0))
            + _sev(int(un.get("low") or 0), "", int(sev.get("low") or 0))
            + _priority_cell(d)
            + f'<td>{_chips(d.get("states"))}{miss}</td>'
            f'<td>{_copy_btn(ask_phrase(d["serial"]))}</td></tr>')
    if not rows:
        return f'<tr><td colspan="12" class="empty">{html.escape(empty)}</td></tr>'
    return "".join(rows)


def _plan_rows(docs: list, project: str) -> str:
    rows = []
    for d in docs:
        rid = str(d.get("redmine_issue_id") or "")
        miss = ' <span class="missing">(파일 없음)</span>' if d.get("missing") else ""
        rows.append(
            '<tr class="row">' + _serial_cell(d, project)
            + f'<td>{html.escape(d.get("week") or "")}</td>'
            f'<td>{html.escape(d.get("author") or "")}</td>'
            f'<td>{html.escape(d.get("category") or "")}</td>'
            f'<td>{html.escape(d.get("severity_label") or "")}</td>'
            f'<td class="mono">{html.escape(d.get("plan_status") or "")}</td>'
            f'<td class="mono">{"#" + html.escape(rid) if rid else "—"}</td>'
            f'<td>{_chips(d.get("states"))}{miss}</td>'
            f'<td>{_copy_btn(ask_phrase(d["serial"]))}</td></tr>')
    if not rows:
        return '<tr><td colspan="9" class="empty">주간 플랜이 아직 없다 — 주말 배치가 만든다</td></tr>'
    return "".join(rows)


def _shell(body: str, *, title: str = "리뷰·플랜", heading: str = "리뷰·플랜 — 번호로 부르는 수정 항목",
           sub: str = "로컬 초고를 상용 리뷰어가 퇴고한 자동 리뷰 · 주말 플랜 · 번호로 적용 여부 검토") -> str:
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AX 클러스터 — {html.escape(title)}</title><style>{_CSS}{_EXTRA}{SIDE_CSS}</style>{_COPY_JS}</head><body>
<!-- 좌측 목록은 공용(nav.py) — 종전의 화면별 .nav 줄을 대신한다 (사용자 결정 2026-10-04) -->
<div class="shell">{nav_html("/reviews")}<main>
<h1>{html.escape(heading)}</h1>
<div class="sub" style="margin-bottom:1.2rem">{html.escape(sub)}</div>
{body}
</main></div>
</body></html>"""


def _resolve(project: str, registry):
    from ..context_search.paths import resolve
    from ..projects.config import Registry
    reg = registry or Registry.load()
    names = list(reg.names)
    name = project if project in names else (reg.active or (names[0] if names else ""))
    return reg, names, resolve(name, registry=reg)


# ── 목록 ─────────────────────────────────────────────────────────────────────

PAGE_SIZE = 100   # `#1276` — 자동 리뷰 표 한 화면


def _page_no(raw, pages: int) -> int:
    """`#1276` — 쿼리의 page 를 1..pages 로 맞춘다. 숫자가 아니면 1 · 범위 밖이면 가까운 끝(오류 화면 아님)."""
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        return 1
    return min(max(n, 1), max(pages, 1))


def _review_nav(project: str, view_all: bool, page: int, pages: int, total: int,
                n_unresolved: int, n_all: int, priority: str = "") -> str:
    """`#1276` — 표 위·아래 줄: 미결만/전체 전환 · 범위 · 이전/다음 100건. 링크는 project·view 를 유지한다.

    `#1342` — 우선순위 필터가 걸려 있으면 링크가 `priority` 도 유지한다."""
    base = f"/reviews?project={quote(project)}" + (f"&priority={quote(priority)}" if priority else "")
    cur = base + ("&view=all" if view_all else "")

    def a(href: str, text: str) -> str:
        return f'<a href="{html.escape(href, quote=True)}">{html.escape(text)}</a>'

    only = f"미결만 {n_unresolved}건"
    full = f"전체 {n_all}건"
    toggle = (f"{a(base, only)} / <b>{html.escape(full)}</b>" if view_all
              else f"<b>{html.escape(only)}</b> / {a(base + '&view=all', full)}")
    lo = (page - 1) * PAGE_SIZE + 1 if total else 0
    hi = min(page * PAGE_SIZE, total)
    parts = [toggle, f"{lo}–{hi} / {total}"]
    if page > 1:
        parts.append(a(f"{cur}&page={page - 1}", f"← 이전 {PAGE_SIZE}건"))
    if page < pages:
        parts.append(a(f"{cur}&page={page + 1}", f"다음 {PAGE_SIZE}건 →"))
    return '<div class="note">' + " · ".join(parts) + "</div>"


def _priority_filter_nav(project: str, view_all: bool, priority: str) -> str:
    """`#1342` — 우선순위 필터 줄. 미결만/전체 선택은 유지하고 page 는 처음으로 돌린다."""
    from ..context_synth.review_priority import PRIORITIES
    base = f"/reviews?project={quote(project)}" + ("&view=all" if view_all else "")

    def link(value: str, text: str) -> str:
        if value == priority:
            return f"<b>{html.escape(text)}</b>"
        href = base + (f"&priority={quote(value)}" if value else "")
        return f'<a href="{html.escape(href, quote=True)}">{html.escape(text)}</a>'
    return ('<div class="note pfilter">우선순위 · ' + link("", "전체")
            + "".join(link(p, p) for p in PRIORITIES) + "</div>")


def render(project: str = "", *, registry=None, list_docs=None, view: str = "", page="",
           priority: str = "") -> tuple:
    """(상태코드, HTML). `registry`/`list_docs` 주입은 테스트 자리.

    `#1342` — `priority` 가 우선순위 목록 값이면 그 우선순위 항목이 있는 리뷰만 보인다(미결만 보기는
    미결 항목으로만 본다). 목록 밖 값은 거르지 않고 안내 줄만 낸다.

    `#1276` — 자동 리뷰 표는 기본이 미결(open·stale) 리뷰만이고 `view="all"` 이면 전체다. 한 화면
    `PAGE_SIZE` 건 · `page` 는 1부터(잘못된 값은 맞춘다). 상단 통계·주간 플랜 표는 전체 기준 그대로다.
    """
    try:
        reg, names, paths = _resolve(project, registry)
    except Exception as e:                                   # noqa: BLE001
        _log(f"[fix] 웹 목록 — 프로젝트 해석 실패: {type(e).__name__}: {e}")
        return 503, _shell('<div class="note">프로젝트를 해석하지 못했다 — 마스터 로그를 본다.</div>')

    if list_docs is None:
        from ..context_synth.fix_index import list_docs
    try:
        got = list_docs(paths.root)
    except Exception as e:                                   # noqa: BLE001
        _log(f"[fix] [중요] 웹 목록 실패 ({paths.name}): {type(e).__name__}: {e}")
        return 500, _shell('<div class="note">목록을 읽지 못했다 — 마스터 로그를 본다.</div>')
    swept = got.get("swept") or {}
    if swept.get("assigned"):
        _log(f"[fix] 웹 목록이 번호를 붙였다 ({paths.name}): {', '.join(swept['assigned'])}")

    docs = got.get("docs") or []
    candidates = got.get("dismissal_candidates") or {}
    candidate_note = ""
    if candidates.get("error"):
        candidate_note = '<div class="note">기각 후보 수집 결과를 읽지 못했다.</div>'
    elif candidates.get("count") or candidates.get("resolved_count"):
        stale = sum(bool(c.get("stale")) for c in candidates.get("candidates", []))
        candidate_note = (f'<div class="note">주말 기각 후보 {int(candidates.get("count") or 0)}건'
                          f' · 이미 해소 후보 {int(candidates.get("resolved_count") or 0)}건'
                          f' · 재확인 필요 {stale}건 · 기준 '
                          f'{html.escape(str(candidates.get("main_sha") or "")[:12])}'
                          f' · {html.escape(str(candidates.get("collected_at") or ""))}'
                          ' · 상태는 변경되지 않았다 · '
                          f'<a href="/reviews/candidates?project={quote(paths.name)}">후보 목록·결정 이력 →</a></div>')
    else:   # #968 — 후보가 없어도 결정 이력으로 가는 길은 둔다
        candidate_note = (f'<div class="note">주말 기각 후보 없음 · '
                          f'<a href="/reviews/candidates?project={quote(paths.name)}">결정 이력 →</a></div>')
    reviews = [d for d in docs if d.get("kind") == "review"]
    plans = [d for d in docs if d.get("kind") == "plan"]
    open_items = sum(int((d.get("states") or {}).get("open") or 0) for d in docs)
    applied = sum(int((d.get("states") or {}).get("applied") or 0) for d in docs)
    to_check = sum(int((d.get("states") or {}).get("stale") or 0) for d in reviews)

    from ..context_synth.fix_index import filter_docs
    view_all = str(view or "") == "all"
    priority = str(priority or "").strip()
    bad_priority = ""
    if priority:
        try:
            filter_docs(paths.root, [], priority=priority)
        except ValueError:
            bad_priority = ('<div class="note">우선순위 값을 알아보지 못했다 — 거르지 않고 보인다.</div>')
            _log(f"[fix] 웹 목록 우선순위 거름 무시 ({paths.name}): {priority!r}")
            priority = ""
    unresolved = filter_docs(paths.root, reviews, open_only=True, priority=priority)
    all_reviews = filter_docs(paths.root, reviews, priority=priority) if priority else reviews
    listed = all_reviews if view_all else unresolved
    pages = max(1, -(-len(listed) // PAGE_SIZE))
    page_no = _page_no(page, pages)
    shown = listed[(page_no - 1) * PAGE_SIZE:page_no * PAGE_SIZE]
    nav = _review_nav(paths.name, view_all, page_no, pages, len(listed), len(unresolved), len(all_reviews),
                      priority)
    pnav = _priority_filter_nav(paths.name, view_all, priority) + bad_priority
    empty = ("자동 리뷰가 아직 없다" if view_all or not reviews
             else "미결 항목이 있는 리뷰가 없다 — 전체 보기에서 결론 난 리뷰를 본다")

    tabs = "".join(
        f'<a class="{"on" if n == paths.name else ""}" href="/reviews?project={quote(n)}">'
        f'{html.escape(n)}</a>' for n in names)
    body = f"""<div class="tabs">{tabs}</div>
<div class="stats">
  <div class="stat"><b>{len(reviews)}</b><span>자동 리뷰</span></div>
  <div class="stat"><b>{len(plans)}</b><span>주간 플랜</span></div>
  <div class="stat"><b>{open_items}</b><span>미결 항목</span></div>
  <div class="stat"><b>{to_check}</b><span>대조 대기</span></div>
  <div class="stat"><b>{applied}</b><span>적용됨</span></div>
</div>
{candidate_note}
<div class="note">자동 리뷰는 <b>로컬 1차 초고 → 상용 2차 퇴고</b>(작성 계열과 다른 Antigravity 또는 Codex)를 거친 최종본이다.
번호를 누르면 상세가 열린다. <b>[복사]</b>는 <code>R12 검토해볼까?</code>를 복사하며,
.33 의 <code>ax-fix</code>는 새 리뷰를 만들지 않고 지금 main 기준의 적용 여부를 검토한다.</div>
<h2>자동 리뷰</h2>
{pnav}
{nav}
<div class="wrap"><table class="fx">
<tr><th>번호</th><th>생성</th><th>작성자</th><th>커밋</th><th>파일</th><th>항목</th>
<th title="미결(open·stale) 수 — 전체 수는 칸 제목">미결 high</th><th title="미결(open·stale) 수 — 전체 수는 칸 제목">mid</th>
<th title="미결(open·stale) 수 — 전체 수는 칸 제목">low</th>
<th title="미결(open·stale) 우선순위 — 전체 수는 칸 제목 · 옛 리뷰는 미평가">미결 우선순위</th><th>결정</th><th></th></tr>
{_review_rows(shown, paths.name, empty)}
</table></div>
{nav}
<h2>주간 플랜</h2>
<div class="wrap"><table class="fx">
<tr><th>번호</th><th>주차</th><th>작성자</th><th>분류</th><th>심각도</th><th>플랜 상태</th>
<th>레드마인</th><th>결정</th><th></th></tr>
{_plan_rows(plans, paths.name)}
</table></div>"""
    return 200, _shell(body)


# ── 기각 후보 (#968) ─────────────────────────────────────────────────────────

DISMISS_PATH = "/control/fixes/candidates/dismiss"   # 8103 요청자 토큰 쓰기 경로(control_route)
HISTORY_LIMIT = 100                                    # 결정 이력 — 최근 100건
_VERDICT_LABEL = {"candidate": "기각 후보", "resolved": "이미 해소"}

_DISMISS_JS = """<script>
// #968 — 요청자 토큰은 이 탭(sessionStorage)에만 둔다. 서버로는 Authorization 헤더로만 간다.
function axTok(){var i=document.getElementById('ax-token');var v=(i.value||'').trim();
if(v){sessionStorage.setItem('axRequesterToken',v);}return v||sessionStorage.getItem('axRequesterToken')||'';}
function axForget(){sessionStorage.removeItem('axRequesterToken');document.getElementById('ax-token').value='';
document.getElementById('ax-result').textContent='토큰을 이 탭에서 지웠다.';}
function axEsc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){
return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function axDismiss(project){var out=document.getElementById('ax-result');
var ids=Array.prototype.map.call(document.querySelectorAll('input.ax-pick:checked'),function(b){return b.value;});
if(!ids.length){out.textContent='고른 후보가 없다.';return;}
var tok=axTok();if(!tok){out.textContent='요청자 토큰을 넣는다.';return;}
if(!confirm(ids.length+'건을 판정 사유로 기각할까요?')){return;}
out.textContent='보내는 중…';
fetch('""" + DISMISS_PATH + """',{method:'POST',headers:{'Content-Type':'application/json',
'Authorization':'Bearer '+tok},body:JSON.stringify({project:project,items:ids})})
.then(function(r){if(r.status===401){throw '토큰이 없거나 틀렸다(401)';}
if(r.status===403){throw '요청자 토큰이 아니다(403)';}if(!r.ok){throw '요청 실패 (HTTP '+r.status+')';}
return r.json();}).then(function(d){if(!d.ok){out.innerHTML='거절 — '+axEsc(d.reason||d.error||'');return;}
var rows=(d.results||[]).map(function(x){return '<tr><td class="mono">'+axEsc(x.id)+'</td><td>'+
(x.ok?'<span class="chip dismissed">기각</span>':'<span class="chip stale">거절</span>')+'</td><td class="wide">'+
axEsc(x.reason||'')+'</td></tr>';}).join('');
out.innerHTML='요청 '+d.requested+' · 기각 '+d.dismissed+' · 거절 '+d.rejected+
' — 새로고침하면 목록·이력에 반영된다.<div class="wrap"><table class="fx"><tr><th>항목</th><th>결과</th><th>사유</th></tr>'+
rows+'</table></div>';}).catch(function(e){out.textContent=String(e);});}
</script>"""


def _evidence(ev) -> str:
    bits = []
    for e in ev or []:
        if isinstance(e, dict) and e.get("file"):
            bits.append(f'{html.escape(str(e["file"]))}:{html.escape(str(e.get("line") or ""))}')
    return "<br>".join(bits) or '<span class="zero">—</span>'


def _candidate_rows(rows: list) -> str:
    if not rows:
        return '<tr><td colspan="6" class="empty">기각 후보가 없다 — 주말 수집이 만든다</td></tr>'
    out = []
    for r in sorted(rows, key=lambda x: (x.get("verdict") != "candidate", x["id"])):
        pick = (f'<input type="checkbox" class="ax-pick" value="{html.escape(r["id"], quote=True)}">'
                if r.get("verdict") == "candidate" else "")
        stale = ('<span class="chip stale">대조 대기</span>' if r.get("stale")
                 else '<span class="zero">—</span>')
        out.append(f'<tr class="row"><td>{pick}</td><td class="mono">{html.escape(r["id"])}</td>'
                   f'<td>{html.escape(_VERDICT_LABEL.get(r.get("verdict"), str(r.get("verdict") or "")))}</td>'
                   f'<td class="wide">{html.escape(str(r.get("reason") or ""))}</td>'
                   f'<td class="mono">{_evidence(r.get("evidence"))}</td><td>{stale}</td></tr>')
    return "".join(out)


def _history_rows(status: dict, from_candidates: set) -> tuple:
    decided = [(k, v) for k, v in (status or {}).items()
               if isinstance(v, dict) and v.get("state") in ("dismissed", "applied")]
    decided.sort(key=lambda kv: str(kv[1].get("at") or ""), reverse=True)
    rows = []
    for key, st in decided[:HISTORY_LIMIT]:
        origin = '<span class="chip">기각 후보에서</span>' if key in from_candidates else ""
        rows.append(f'<tr class="row"><td class="mono">{html.escape(key)} {origin}</td>'
                    f'<td>{_decision(st)}</td></tr>')
    if not rows:
        rows.append('<tr><td colspan="2" class="empty">결정된 항목이 없다</td></tr>')
    return "".join(rows), len(decided)


def render_candidates(project: str = "", *, registry=None) -> tuple:
    """(상태코드, HTML) — `#968` 기각 후보 목록·결정 이력·일괄 기각 버튼.

    사유·근거는 LAN 공개 범위(사용자 2026-09-16·2026-11-13)라 싣는다. 쓰기는 이 화면이 하지 않고
    요청자 토큰을 실은 `/control/fixes/candidates/dismiss` 가 한다(`/reviews` 는 공개 접두).
    """
    try:
        reg, names, paths = _resolve(project, registry)
    except Exception as e:                                   # noqa: BLE001
        _log(f"[fix] 웹 기각 후보 — 프로젝트 해석 실패: {type(e).__name__}: {e}")
        return 503, _shell('<div class="note">프로젝트를 해석하지 못했다 — 마스터 로그를 본다.</div>')
    from ..context_synth import dismissal_candidates as DC
    from ..context_synth import fix_index as FX
    back = f'<a class="back" href="/reviews?project={quote(paths.name)}">← {html.escape(paths.name)} 목록</a>'
    try:
        got = DC.read_results(paths.root, details=True)
        status = FX.load(paths.root).get("status") or {}
        try:
            from_candidates = DC.candidate_keys(paths.root)
        except Exception as e:                               # noqa: BLE001 — 출신 표시는 부가 정보(R934-1)
            _log(f"[fix] 웹 기각 후보 출신 표시 생략 ({paths.name}): {type(e).__name__}: {e}")
            from_candidates = set()
    except Exception as e:                                   # noqa: BLE001
        _log(f"[fix] [중요] 웹 기각 후보 실패 ({paths.name}): {type(e).__name__}: {e}")
        return 500, _shell(f'{back}<div class="note">기각 후보·결정 기록을 읽지 못했다 — 마스터 로그를 본다.</div>')
    rows = got.get("candidates") or []
    hist, n_decided = _history_rows(status, from_candidates)
    picks = sum(r.get("verdict") == "candidate" for r in rows)
    head = ('<div class="note">주말 수집이 고른 <b>기각 후보</b>다 — 조언일 뿐이고, 고른 것만 판정 사유로 기각된다. '
            '대조 대기(stale)는 판정 뒤 파일이 바뀐 것이라 서버가 거절한다. '
            + (f'수집 {html.escape(str(got.get("collected_at") or ""))} · 기준 '
               f'<span class="mono">{html.escape(str(got.get("main_sha") or "")[:12])}</span>'
               if got.get("collected_at") else "")
            + ('<br>후보 수집 결과를 읽지 못했다.' if got.get("error") else "") + '</div>')
    form = (f'<div class="copybox"><input id="ax-token" type="password" autocomplete="off" '
            f'placeholder="요청자 토큰" style="font:inherit;padding:.3rem .5rem;min-width:18rem;'
            f'background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px">'
            f'<button class="cp" type="button" onclick="axDismiss({html.escape(repr(paths.name), quote=True)})">'
            f'고른 후보 기각</button><button class="cp" type="button" onclick="axForget()">토큰 지우기</button>'
            '<span class="hint">요청자 토큰은 마스터의 <code>~/.config/ax-cluster/requester-token</code> 이다 — '
            '이 탭(sessionStorage)에만 남고 다른 곳에 저장하지 않는다. 결정자는 <code>web:8103</code> 으로 기록된다.'
            '</span></div><div id="ax-result" class="meta"></div>')
    body = (back + head
            + f'<h2>기각 후보 {picks}건</h2>' + form
            + '<div class="wrap"><table class="fx"><tr><th></th><th>항목</th><th>판정</th><th>판정 사유</th>'
              '<th>근거</th><th>대조</th></tr>' + _candidate_rows(rows) + '</table></div>'
            + f'<h2>결정 이력</h2><div class="meta">기각·반영 {n_decided}건 중 최근 '
              f'{min(n_decided, HISTORY_LIMIT)}건 — 전체는 리뷰 상세에서 본다</div>'
            + '<div class="wrap"><table class="fx"><tr><th>항목</th><th>결정</th></tr>' + hist + '</table></div>'
            + _DISMISS_JS)
    return 200, _shell(body, title="기각 후보", heading=f"기각 후보 — {paths.name}",
                       sub="주말 기각 후보 목록 · 결정 이력 · 고른 후보 일괄 기각")


def page_candidates(project: str = "") -> tuple:
    st, text = render_candidates(project)
    return st, text.encode("utf-8")


def page(project: str = "", view: str = "", page_no="", priority: str = "") -> tuple:
    st, text = render(project, view=view, page=page_no, priority=priority)
    return st, text.encode("utf-8")


# ── 상세 ─────────────────────────────────────────────────────────────────────

_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_HEAD = re.compile(r"^(#{1,4})\s+(.*)$")


def _inline(text: str) -> str:
    s = html.escape(text or "")
    s = _CODE.sub(lambda m: f"<code>{m.group(1)}</code>", s)
    return _BOLD.sub(lambda m: f"<b>{m.group(1)}</b>", s)


def render_markdown(text: str, *, sub_heads: bool = False) -> str:
    """리뷰·플랜 MD 를 읽기 좋게 — 제목 · 표 · 목록 · 문단 · 인라인 코드만. [중요] 전부 이스케이프한다.

    `sub_heads=True` 는 리뷰 모듈 카드 안쪽 자리다 — `#` 개수와 무관하게 제목을 모두
    `<h4 class="sub">` 로 낮춰, 모듈 머리보다 작게 보이게 한다. 기본값은 종전 그대로다."""
    lines = (text or "").splitlines()
    out, para, i = [], [], 0
    if lines and lines[0].strip() == "---":
        end = next((k for k in range(1, len(lines)) if lines[k].strip() == "---"), None)
        if end:
            out.append('<pre class="fm">' + html.escape("\n".join(lines[1:end])) + "</pre>")
            i = end + 1

    def flush():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(set(c) <= set("-: ") for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                head, body = rows[0], rows[1:]
                t = ('<div class="wrap"><table class="fx"><tr>'
                     + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr>")
                t += "".join("<tr>" + "".join(f'<td class="wide">{_inline(c)}</td>' for c in r)
                             + "</tr>" for r in body)
                if not body:
                    t += f'<tr><td colspan="{len(head)}" class="empty">없음</td></tr>'
                out.append(t + "</table></div>")
            continue
        m = _HEAD.match(s)
        if m:
            flush()
            if sub_heads:
                out.append(f'<h4 class="sub">{_inline(m.group(2))}</h4>')
            else:
                lvl = min(len(m.group(1)) + 1, 5)
                out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
        elif s.startswith(("- ", "* ")):
            flush()
            items = []
            while i < len(lines) and lines[i].strip().startswith(("- ", "* ")):
                items.append("<li>" + _inline(lines[i].strip()[2:]) + "</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif not s:
            flush()
        else:
            para.append(s)
        i += 1
    flush()
    return "\n".join(out)


_MOD = re.compile(r"^###\s+(.*)$")


_INTENT_CELL = "지시([PSEUDO])"      # `review_gen._INTENT_HEADER` 의 칸 — 4절 표를 알아보는 표지


def _table_counts(lines: list) -> dict:
    """모듈 절 안의 컨벤션·안전성·지시 이행 표 데이터 행 수 — 머리 행·구분 행은 빼고 센다.

    표를 헤더 칸으로 알아본다(`review_gen` 계약: 컨벤션은 `위반 내용`, 안전성은 `위험도`,
    4절 골조 지시 이행은 `지시([PSEUDO])` — `#815` ④). 알아본 표만 키가 생긴다 — 하나도 없으면
    빈 dict 이고 머리에 개수를 싣지 않는다. 4절은 워커 조각 리뷰에만 있어 그때만 키가 생긴다."""
    counts, kind, i = {}, None, 0
    while i < len(lines):
        s = lines[i].strip()
        if not s.startswith("|"):
            kind = None
            i += 1
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if kind is None:
            kind = ("conv" if "위반 내용" in cells else "safety" if "위험도" in cells
                    else "intent" if _INTENT_CELL in cells else "other")
            if kind != "other":
                counts.setdefault(kind, 0)
        elif kind != "other" and not all(set(c) <= set("-: ") for c in cells):
            counts[kind] += 1
        i += 1
    return counts


def _mod_count_html(counts: dict) -> str:
    bits = [f"{label} <b>{counts[k]}</b>" for k, label in (("conv", "컨벤션"), ("safety", "안전성"), ("intent", "지시 이행"))
            if k in counts]
    return f'<span class="mod-count">{" · ".join(bits)}</span>' if bits else ""


def render_review(text: str, serial: str = "") -> str:
    """자동 리뷰 원문 — `### <모듈>` 절마다 테두리 카드로 나눈다 (모듈 경계가 안 보이던 문제).

    첫 `###` 앞(제목·메타 목록)은 `render_markdown` 그대로다. 카드 안의 `## N.` 제목은
    `<h4 class="sub">` 로 낮춘다. `###` 가 하나도 없으면 로그 한 줄을 남기고 평문 렌더링으로 떨어진다."""
    lines = (text or "").splitlines()
    starts = [k for k, ln in enumerate(lines) if _MOD.match(ln.strip())]
    if not starts:
        _log(f"[fix] 웹 상세 — 리뷰 원문에 모듈 절(###) 없음 {serial}")
        return render_markdown(text)
    out = []
    pre = "\n".join(lines[:starts[0]])
    if pre.strip():
        out.append(render_markdown(pre))
    for n, k in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        name = _MOD.match(lines[k].strip()).group(1)
        inner = lines[k + 1:end]
        out.append('<section class="mod"><div class="mod-head">'
                   f'<span class="mod-name">{_inline(name)}</span>{_mod_count_html(_table_counts(inner))}'
                   f'</div>{render_markdown(chr(10).join(inner), sub_heads=True)}</section>')
    return "\n".join(out)


def _decision(st: dict) -> str:
    st = st or {}
    state = st.get("state") or "open"
    bits = []
    if st.get("by"):
        bits.append(html.escape(st["by"]))
    if st.get("at"):
        bits.append(html.escape(st["at"].replace("T", " ")))
    if st.get("branch"):
        bits.append(f'<span class="mono">{html.escape(st["branch"])}</span>')
    if st.get("commit"):
        bits.append(f'<span class="mono">{html.escape(st["commit"][:12])}</span>')
    extra = (" · ".join(bits))
    note = f"<br>{html.escape(st['note'])}" if st.get("note") else ""
    return (f'<span class="chip {state}">{STATE_LABEL.get(state, html.escape(state))}</span>'
            + (f'<div class="decision">{extra}{note}</div>' if (extra or note) else ""))


def _assessment_cell(it: dict) -> str:
    """`#1342` — 평가 근거 칸: 근거·평가 심각도·가능성·영향 · 판단 근거 · 오류/불일치. 옛 리뷰는 미평가."""
    a = it.get("assessment") or {}
    if (it.get("priority") or "미평가") == "미평가":
        return '<td class="wide"><span class="zero">미평가 — 평가 열 없는 옛 리뷰</span></td>'
    axes = " · ".join(html.escape(a[k]) for k in ("basis", "severity", "likelihood", "impact") if a.get(k))
    bits = [axes] if axes else []
    if a.get("reason"):
        bits.append(_inline(a["reason"]))
    if a.get("error"):
        bits.append(f'<span class="missing">평가 오류: {html.escape(a["error"])}</span>')
    if a.get("mismatch"):
        bits.append(f'<span class="missing">{html.escape(a["mismatch"])}</span>')
    return '<td class="wide">' + "<br>".join(bits) + "</td>"


def _item_rows(items: list) -> str:
    if not items:
        return '<tr><td colspan="9" class="empty">수정 항목 없음 — 이 리뷰는 지적한 행이 없다</td></tr>'
    rows = []
    for it in items:
        sev = it.get("severity") or ""
        a = it.get("assessment") or {}
        rows.append(
            f'<tr class="row"><td class="serial"><span class="mono">{html.escape(it["id"])}</span> '
            f'{_copy_btn(it["id"], "복사")}</td>'
            f'<td>{_pri_chip(it.get("priority") or "미평가")}</td>'
            f'<td class="sev-{html.escape(sev)}">{html.escape(_SEV_LABEL.get(sev, sev))}</td>'
            f'<td class="mono">{html.escape(it.get("file") or "")}:{html.escape(str(it.get("line") or ""))}</td>'
            f'<td class="wide">{_inline(it.get("description") or "")}</td>'
            f'<td class="wide">{_inline(it.get("recommendation") or "") or "<span class=zero>—</span>"}</td>'
            + _assessment_cell(it)
            + f'<td>{html.escape(a.get("change_risk") or "") or "<span class=zero>—</span>"}</td>'
            f'<td>{_decision(it.get("status"))}</td></tr>')
    return "".join(rows)


def render_detail(serial: str, project: str = "", *, registry=None, get_doc=None) -> tuple:
    """(상태코드, HTML). `registry`/`get_doc` 주입은 테스트 자리."""
    try:
        reg, names, paths = _resolve(project, registry)
    except Exception as e:                                   # noqa: BLE001
        _log(f"[fix] 웹 상세 — 프로젝트 해석 실패: {type(e).__name__}: {e}")
        return 503, _shell('<div class="note">프로젝트를 해석하지 못했다 — 마스터 로그를 본다.</div>')
    if get_doc is None:
        from ..context_synth.fix_index import get_doc
    try:
        d = get_doc(paths.root, serial)
    except Exception as e:                                   # noqa: BLE001
        _log(f"[fix] [중요] 웹 상세 실패 {serial!r} ({paths.name}): {type(e).__name__}: {e}")
        return 500, _shell('<div class="note">문서를 읽지 못했다 — 마스터 로그를 본다.</div>')
    back = f'<a class="back" href="/reviews?project={quote(paths.name)}">← {html.escape(paths.name)} 목록</a>'
    if not d.get("ok"):
        return 404, _shell(f'{back}<div class="note">{html.escape(d.get("reason") or "없는 번호다")}</div>')

    s = d["serial"]
    kind = d.get("kind")
    phrase = ask_phrase(s)
    copybox = (f'<div class="copybox"><span class="phrase">{html.escape(phrase)}</span>'
               f'{_copy_btn(phrase, "요청 문구 복사")}{_copy_btn(s, "번호만 복사")}'
               '<span class="hint">.33 의 claude 에 붙여넣으면 <code>ax-fix</code> 가 받아, 지금 main '
               '기준으로 합당한지 분석하고 적용할지 묻는다.</span></div>')
    if kind == "review":
        heading = f"{s} — 자동 리뷰"
        meta = (f'<div class="meta">커밋 <b class="mono">{html.escape(d.get("commit") or "")}</b> · '
                f'<b>{html.escape(d.get("author") or "")}</b> · {html.escape(d.get("created") or "")} · '
                f'파일 {int(d.get("files") or 0)}개 · 프로젝트 {html.escape(paths.name)}</div>')
        sev = d.get("severity") or {}
        un = _unresolved(d)
        stats = (f'<div class="stats"><div class="stat"><b>{int(d.get("items") or 0)}</b><span>수정 항목</span></div>'
                 f'<div class="stat"><b class="sev-high">{int(sev.get("high") or 0)}</b>'
                 f'<span>높음 (미결 {int(un.get("high") or 0)})</span></div>'
                 f'<div class="stat"><b class="sev-mid">{int(sev.get("mid") or 0)}</b>'
                 f'<span>중간 (미결 {int(un.get("mid") or 0)})</span></div>'
                 f'<div class="stat"><b>{int(sev.get("low") or 0)}</b>'
                 f'<span>낮음 (미결 {int(un.get("low") or 0)})</span></div>'
                 f'<div class="stat"><span>결정</span><div>{_chips(d.get("states"))}</div></div>'
                 f'<div class="stat"><span>미결 우선순위</span><div>{_priority_chips(d)}</div></div></div>')
        table = ('<h2>수정 항목</h2><div class="wrap"><table class="fx">'
                 '<tr><th>항목</th><th>우선순위</th><th>심각도</th><th>파일:라인</th><th>지적</th><th>권장 수정</th>'
                 '<th>평가 근거</th><th>수정 위험</th><th>결정</th></tr>'
                 + _item_rows(d.get("items_detail") or []) + "</table></div>")
    else:
        heading = f"{s} — 주간 플랜"
        rid = str(d.get("redmine_issue_id") or "")
        meta = (f'<div class="meta">주차 <b>{html.escape(d.get("week") or "")}</b> · '
                f'<b>{html.escape(d.get("author") or "")}</b> · 분류 {html.escape(d.get("category") or "")} · '
                f'심각도 {html.escape(d.get("severity_label") or "")} · 플랜 상태 '
                f'<span class="mono">{html.escape(d.get("plan_status") or "")}</span>'
                + (f' · 레드마인 #{html.escape(rid)}' if rid else "")
                + f' · 프로젝트 {html.escape(paths.name)}</div>')
        stats = ""
        srcs = "".join(f"<li class=mono>{html.escape(str(x))}</li>" for x in d.get("source_reviews") or [])
        table = ('<h2>대상과 결정</h2><div class="wrap"><table class="fx">'
                 '<tr><th>대상 파일</th><th>원본 리뷰</th><th>결정</th></tr>'
                 f'<tr><td class="wide mono">{html.escape(d.get("target_file") or "")}</td>'
                 f'<td class="wide"><ul style="margin:0;padding-left:1rem">{srcs}</ul></td>'
                 f'<td>{_decision(d.get("status"))}</td></tr></table></div>')
    missing = ('<div class="note">원본 파일이 없다 — 아카이브 보관 기간이 지났을 수 있다. '
               '번호와 결정 기록은 남아 있다.</div>') if d.get("missing") else ""
    body_md = d.get("body") or ""
    rendered = render_review(body_md, s) if kind == "review" else render_markdown(body_md)
    source = (f'<details class="src" open><summary>원문 전체</summary>'
              f'<div class="doc">{rendered}</div></details>'
              if d.get("body") else "")
    body = back + meta + copybox + missing + stats + table + source
    return 200, _shell(body, title=s, heading=heading,
                       sub="번호를 복사해 .33 에서 부른다 · 적용 여부는 사람이 정한다")


def page_detail(serial: str, project: str = "") -> tuple:
    st, text = render_detail(serial, project)
    return st, text.encode("utf-8")
