"""RAG 요청 원문·검색 질의·당시 반환 결과의 읽기 전용 화면 (#837).

프로젝트 해석은 호출자가 담당한다. 이 모듈은 전달받은 paths만 조회하며,
파일 경로를 사용자 입력에서 만들거나 현재 문서를 다시 읽지 않는다.
"""
from __future__ import annotations

import html
import re
from datetime import date
from urllib.parse import urlencode

from ..status import _CSS
from .nav import SIDE_CSS, nav_html

_FIELDS = ("project", "start", "end", "query", "task_type", "status", "request_id", "search_id", "issue_id",
           "offset", "limit")
# 원문 속 세 자리 이상 숫자 — 일감 번호 **후보** 표시용. 연결로 확정하지 않는다(#855)
_NUM = re.compile(r"(?<![\d.])(\d{3,5})(?![\d.])")
_SOURCE = {"issue_lock": "진행 중 일감 잠금", "interview": "착수 전 인터뷰 재료", "provided": "세션 명시"}
_CSS_EXTRA = """
.filters{display:flex;flex-wrap:wrap;gap:.7rem;margin:1rem 0;padding:1rem;background:var(--card);border:1px solid var(--line);border-radius:10px}
.filters label{display:flex;flex-direction:column;font-size:.8rem;gap:.25rem}
input,select,button{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:5px;padding:.35rem}
.note{padding:.7rem;border:1px solid var(--line);border-radius:8px;margin:.7rem 0;color:var(--dim)}
.wrap{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.85rem}th,td{padding:.5rem;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
td.query{min-width:15rem;white-space:pre-wrap}.group{border:1px solid var(--line);border-radius:10px;padding:1rem;margin:1rem 0;background:var(--card)}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.85rem;border:1px solid var(--line);border-radius:6px;padding:.7rem;background:var(--bg)}
.meta{font-size:.8rem;color:var(--dim);overflow-wrap:anywhere}.results td{overflow-wrap:anywhere;max-width:35rem}.results pre{min-width:15rem;margin:0}
.summary{margin:.5rem 0}.summary th{width:7rem;color:var(--dim)}.pager{display:flex;gap:1rem;margin:1rem 0}details{margin:.7rem 0}summary{cursor:pointer;color:var(--accent)}
"""


def _e(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _link(filters, **changes):
    values = {key: value for key, value in filters.items() if key in _FIELDS and value != ""}
    values.update(changes)
    return "/rag-logs?" + urlencode(values)


def _shell(body):
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>RAG 검색 로그</title><style>{_CSS}{SIDE_CSS}{_CSS_EXTRA}</style></head>'
            f'<body><div class="shell">{nav_html("/rag-logs")}<main><h1>RAG 검색 로그</h1>'
            f'{body}</main></div></body></html>').encode("utf-8")


def _options(options, selected):
    return "".join(f'<option value="{_e(value)}"{" selected" if value == selected else ""}>{_e(label)}</option>'
                   for value, label in options)


def _form(filters, projects):
    current = str(filters.get("project", ""))
    names = list(dict.fromkeys([current] + list(projects or [])))
    out = ['<form class="filters" method="get" action="/rag-logs">']
    out.append('<label>프로젝트<select name="project">' + _options([(p, p or "현재 마운트") for p in names], current) + '</select></label>')
    for key, label, kind in (("start", "시작일 (로그 기록일 기준)", "date"), ("end", "종료일 (로그 기록일 기준)", "date"),
                             ("query", "검색어·원문", "search"), ("task_type", "작업 분류", "text"),
                             ("request_id", "요청 ID", "text"), ("issue_id", "일감 번호(관측 연결)", "number")):
        out.append(f'<label>{label}<input type="{kind}" name="{key}" value="{_e(filters.get(key, ""))}"></label>')
    out.append('<label>상태<select name="status">' + _options(
        [("", "전체"), ("success", "결과 있음"), ("empty", "결과 없음"), ("error", "검색 오류"), ("missing_origin", "사용자 원문 미수집")],
        filters.get("status", "")) + '</select></label>')
    out.append('<button type="submit">조회</button></form>')
    out.append('<p class="meta">날짜는 저장 시각에 기록된 시간대의 날짜를 기준으로 조회합니다. 현재 서버 기록은 KST(+09:00)입니다.</p>')
    return "".join(out)


def _results(entry):
    snapshot = entry.get("result_snapshot")
    if not isinstance(snapshot, list):
        snapshot = entry.get("result_details") or []
        note = '<p class="note">이전 형식 로그: 당시 반환 본문 전체는 미수집입니다. 보관된 결과 식별자·점수만 표시합니다.</p>'
    else:
        note = '<p class="meta">검색 당시 저장한 반환 결과입니다. 현재 문서를 다시 검색하거나 읽지 않습니다.</p>'
    out = [note, '<div class="wrap"><table class="results"><thead><tr><th>순위</th><th>문서</th><th>채널·점수</th><th>당시 본문</th></tr></thead><tbody>']
    for index, row in enumerate(snapshot, 1):
        if not isinstance(row, dict):
            continue
        scores = " · ".join(f"{key}: {_e(row[key])}" for key in
                            ("score", "rrf_score", "similarity", "bm25_score", "vector_rank", "bm25_rank") if row.get(key) is not None)
        channel = row.get("channel", row.get("source", ""))
        excerpt = row.get("excerpt", row.get("content_preview", row.get("body", "")))
        out.append(f'<tr><td>{_e(row.get("rank", index))}</td><td>{_e(row.get("file", row.get("file_id", "")))}</td>'
                   f'<td>{_e(channel)}<br>{scores}</td><td><pre>{_e(excerpt)}</pre></td></tr>')
    if not snapshot:
        out.append('<tr><td colspan="4">저장된 결과 없음</td></tr>')
    out.append('</tbody></table></div>')
    return "".join(out)


def _then(entries, n) -> str:
    """🔴 `#979` — 검색 **당시** 일감 스냅샷(제목 · 작업중 태스크 · 「문제·맥락」). 같은 요청 안에서 태스크가
    바뀌었으면 서로 다른 스냅샷을 모두 보인다. 스냅샷이 없는 옛 로그는 그렇다고 밝힌다(지어내지 않는다)."""
    seen, out = set(), []
    for e in entries:
        snap = e.get("issue_snapshot") if e.get("issue_id") == n else None
        if not isinstance(snap, dict):
            continue
        if snap.get("status") != "ok":
            key = ("fail",)
            text = '당시 일감 조회 실패' + (f' <span class="meta">({_e(snap.get("why"))})</span>' if snap.get("why") else '')
        else:
            tasks = snap.get("tasks") or []
            line = (" · ".join(f'{t.get("id")} {t.get("goal") or ""}'.strip() for t in tasks if isinstance(t, dict))
                    or snap.get("tasks_note") or "작업중 태스크 없음")
            key = (snap.get("subject"), line, snap.get("context"))
            text = (f'당시: {_e(snap.get("subject"))} · 작업중: {_e(line)}'
                    + (f'<br><span class="meta">문제·맥락: {_e(snap.get("context"))}</span>' if snap.get("context") else '')
                    + (f' <span class="meta">(조회 {_e(snap.get("fetched_at"))})</span>' if snap.get("fetched_at") else ''))
        if key not in seen:
            seen.add(key)
            out.append(text)
    if not out:
        return ' — <span class="meta">당시 일감 스냅샷 없음(#979 이전 기록)</span>'
    return ' — ' + '<br>'.join(out)


def _who(label) -> str:
    """`#980` — 자동 대조 판정(검증자 auto)은 사람 판정과 구분해 보인다."""
    return ' <span class="meta">(자동 대조 · 사람 확인 전)</span>' if str(label.get("reviewer") or "") == "auto" else ""


def _summary(entries, labels, titles) -> str:
    """🔴 `#855` — 요청 묶음 머리 요약: 일감 연결 · 목적 · 판정 상태. 상세(질의·점수·발췌)는 아래 접힌 칸."""
    rows = []
    linked = {}
    for e in entries:
        if isinstance(e.get("issue_id"), int):
            linked.setdefault(e["issue_id"], _SOURCE.get(e.get("issue_id_source"), e.get("issue_id_source") or "출처 미상"))
    if linked:
        parts = []
        for n, src in sorted(linked.items()):
            title = (titles or {}).get(n)
            part = f'#{_e(n)} ({_e(src)})' + _then(entries, n)
            parts.append(part + (f'<br><span class="meta">참고 · 현재 제목: {_e(title)} (현재 조회값 · 검색 당시 요구가 아니다)</span>'
                                 if title else ''))
        rows.append('<tr><th>일감</th><td>' + "<br>".join(parts) + '</td></tr>')
    else:
        cands = sorted({m for e in entries for m in _NUM.findall(str(e.get("user_request") or ""))}, key=int)
        rows.append('<tr><th>일감</th><td>연결 없음(확인불가)'
                    + (f' · 원문 속 번호 후보: {_e(", ".join(cands))} <span class="meta">(후보 — 확정 아님)</span>' if cands else '')
                    + '</td></tr>')
    purposes = list(dict.fromkeys(str(e["purpose"]) for e in entries if e.get("purpose")))
    rows.append('<tr><th>검색 목적</th><td>' + (" · ".join(_e(p) for p in purposes) if purposes else "미기록") + '</td></tr>')
    labels = labels or {}
    rid = next((e.get("request_id") for e in entries if e.get("request_id")), None)
    req = labels.get(("request", rid)) if rid else None
    sids = [e.get("search_id") for e in entries if e.get("search_id")]
    judged = [labels[("search", s)] for s in sids if ("search", s) in labels]
    verdict = (f'요청 판정: 근거 {_e(req.get("evidence"))} · 채택 {_e(req.get("adoption"))} · {_e(req.get("status"))}'
               + _who(req) if req else "요청 판정 없음")
    rows.append('<tr><th>평가</th><td>' + verdict + f' · 검색 판정 {len(judged)}/{len(sids)}</td></tr>')
    return '<table class="summary">' + "".join(rows) + '</table>'


def render(report) -> bytes:
    filters = report.get("filters", {})
    out = [_form(filters, report.get("projects", [])),
           '<p class="note">원문 → LLM 검색 질의 → 처리된 질의 → 반환 결과를 연결합니다. '
           '결과가 있다는 사실은 정답 적중률을 뜻하지 않습니다. 자동 작업과 원문 미수집을 구분합니다.</p>']
    if report.get("message"):
        out.append(f'<p class="note">{_e(report["message"])}</p>')
    items = report.get("items", [])
    out.append(f'<p class="meta">조건에 맞는 검색 {int(report.get("total", 0))}건 · 이번 화면 {len(items)}건</p>')
    groups = {}
    for entry in items:
        groups.setdefault(str(entry.get("request_id") or entry.get("search_id") or "이전 로그"), []).append(entry)
    display_groups = [(request_id, entries, False) for request_id, entries in groups.items()]
    selected = report.get("selected_entry")
    if selected:
        display_groups.insert(0, (str(selected.get("request_id") or selected.get("search_id")), [selected], True))
    for request_id, entries, separate_selection in display_groups:
        out.append(f'<section class="group"><h2>요청 {_e(request_id)}</h2>')
        if separate_selection:
            out.append('<p class="note">선택한 검색 상세 · 아래 관련 검색 목록의 현재 페이지에 포함되지 않은 기록입니다. 목록 건수에는 추가하지 않습니다.</p>')
        out.append(_summary(entries, report.get("labels"), report.get("titles")))
        out.append(f'<a href="{_e(_link(filters, request_id=request_id, search_id="", offset=0))}">이 요청의 검색 모아 보기</a>')
        origins = list(dict.fromkeys(str(e.get("user_request")) for e in entries if e.get("user_request") is not None))
        if origins:
            for origin in origins:
                out.append('<h3>사용자 명령 원문</h3><pre>' + _e(origin) + '</pre>')
        else:
            automatic = all(str(e.get("task_type", "")).startswith("auto")
                            or e.get("task_type") in ("internal_collection", "context_synthesis") for e in entries)
            out.append('<p class="note">' + ("자동 작업 · 사용자 명령 원문 없음" if automatic else "사용자 명령 원문 미수집") + '</p>')
        for entry in entries:
            search_id = str(entry.get("search_id") or "")
            out.append('<details' + (' open' if filters.get("search_id") == search_id else '') + '><summary>'
                       + _e(entry.get("ts", "")) + ' · ' + _e(entry.get("task_type", "미분류"))
                       + ' · ' + _e(entry.get("status", "이전 로그")) + ' · ' + _e(entry.get("query", "")) + '</summary>')
            if entry.get("purpose"):
                out.append('<p class="meta">이 검색의 목적: ' + _e(entry["purpose"]) + '</p>')
            lab = (report.get("labels") or {}).get(("search", search_id))
            if lab:
                out.append('<p class="meta">판정: 근거 ' + _e(lab.get("evidence")) + ' · 채택 ' + _e(lab.get("adoption"))
                           + ' · ' + _e(lab.get("status")) + _who(lab) + '</p>')
            out.append('<p class="meta">검색 ID: ' + _e(search_id or "미수집")
                       + ' · 호출: ' + _e(entry.get("caller", "")) + ' · 원문 출처: ' + _e(entry.get("user_request_source", "미수집"))
                       + ' · 소요(ms): ' + _e(entry.get("duration_ms", "미수집")) + '</p>')
            for key, label in (("query", "LLM이 서버에 요청한 질의"), ("query_expanded", "시소러스 확장 질의"), ("query_used", "실제 검색 질의")):
                value = entry.get("llm_query", entry.get("query", "미수집")) if key == "query" else entry.get(key, "미수집")
                out.append(f'<h3>{label}</h3><pre>{_e(value)}</pre>')
            if entry.get("status") == "error":
                out.append('<p class="note">검색 실패 · 상세 오류는 서버 로그에서 확인하세요.</p>')
            out.append(_results(entry))
            if search_id:
                out.append(f'<p><a href="{_e(_link(filters, search_id=search_id))}">이 검색 상세 링크</a></p>')
            out.append('</details>')
        out.append('</section>')
    if not items and not selected:
        out.append('<p class="note">조건에 맞는 로그가 없습니다.</p>')
    offset, limit = int(report.get("offset", 0)), int(report.get("limit", 50))
    out.append('<div class="pager">')
    if offset:
        out.append(f'<a href="{_e(_link(filters, offset=max(0, offset-limit), search_id=""))}">이전</a>')
    if offset + len(items) < int(report.get("total", 0)):
        out.append(f'<a href="{_e(_link(filters, offset=offset+limit, search_id=""))}">다음</a>')
    out.append('</div>')
    return _shell("".join(out))


# ── 공개 응답 도우미 (#1318 — app.py 에서 옮겼다, 안개 F1) ──
# app 은 같은 이름(_issue_titles·_public_rag_labels·_public_rag_entry)으로 재수출한다 — 패치·호출 지점.

_TITLE_CACHE: dict = {}
_TITLE_TTL = 600


def issue_titles(ids) -> dict:
    """`#855` — 일감 번호 → **현재** 제목(읽기 공개 API · 2초 제한 · 10분 캐시). 실패한 번호는 빠진다.

    실패도 같은 TTL 로 캐시한다(`#1302`) — 매 요청 최대 20건 × 2초 재시도를 막는다.
    """
    import time
    from ..redmine import public_issue
    out, now = {}, time.monotonic()
    for n in list(ids)[:20]:
        hit = _TITLE_CACHE.get(n)
        if hit and now - hit[0] < _TITLE_TTL:
            if hit[1] is not None:
                out[n] = hit[1]
            continue
        try:
            title = str(public_issue(n, timeout=2)["subject"])
        except Exception:                                    # noqa: BLE001 — 번호만 보인다
            _TITLE_CACHE[n] = (now, None)                    # R448-7 — 실패도 TTL 동안 다시 묻지 않는다
            continue
        _TITLE_CACHE[n] = (now, title)
        out[n] = title
    return out


def public_rag_labels(paths, entries) -> dict:
    """`#855` — 보이는 검색·요청의 최신 판정 요지만(근거 인용·검증자 메모는 싣지 않는다)."""
    try:
        from ..context_search import rag_labels
        latest = rag_labels.latest(paths)
    except Exception:                                        # noqa: BLE001
        return {}
    out = {}
    for e in entries:
        for target, tid in (("search", e.get("search_id")), ("request", e.get("request_id"))):
            rec = latest.get((target, tid)) if tid else None
            if rec:
                out[f"{target}:{tid}"] = {k: rec.get(k) for k in ("evidence", "adoption", "status", "ts")}
    return out


def public_rag_entry(entry):
    """원본 로그는 유지하고 공개 응답에서 서버 메타·오류 경로를 제외한다."""
    keys = ("schema_version", "ts", "project", "search_id", "request_id", "parent_search_id",
            "session_id", "work_id", "task_type", "user_request", "user_request_missing",
            "user_request_source", "llm_query", "query", "query_expanded", "query_used", "caller", "status",
            "duration_ms", "issue_id", "issue_id_source", "purpose")
    result = {key: entry[key] for key in keys if key in entry}
    for collection in ("result_snapshot", "result_details"):
        if not isinstance(entry.get(collection), list):
            continue
        rows = []
        for row in entry[collection]:
            if not isinstance(row, dict):
                continue
            fields = ("rank", "file_id", "file", "source", "channel", "rrf_score", "score", "similarity",
                      "bm25_score", "vector_rank", "bm25_rank", "excerpt", "content_preview", "body")
            public = {key: row[key] for key in fields if key in row}
            for key in ("file", "file_id"):
                value = str(public.get(key, ""))
                if value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", value) or ".." in value.replace("\\", "/").split("/"):
                    public[key] = "[비공개 경로]"
            rows.append(public)
        result[collection] = rows
    if entry.get("status") == "error":
        result["error"] = "search failed"
    return result


def window_filters(filters) -> tuple:
    """페이지 창·날짜 조건을 검증하고 `(offset, limit)` 를 돌려준다 — 화면·API 공통 (#1318).

    잘못되면 ValueError. `issue_id` 검증은 호출자마다 다르므로(API: 0 = 필터 없음 ·
    화면: 0 이하 거절) 여기서 하지 않는다.
    """
    offset, limit = int(filters.get("offset", "0")), int(filters.get("limit", "50"))
    if offset < 0 or not 1 <= limit <= 200:
        raise ValueError("invalid pagination")
    for key in ("start", "end"):
        if filters.get(key):
            date.fromisoformat(filters[key])
    if filters.get("start") and filters.get("end") and filters["start"] > filters["end"]:
        raise ValueError("invalid range")
    return offset, limit


def page(paths, filters, *, projects=None, loader=None, detail_loader=None, labels_loader=None,
         title_loader=None):
    """외부에서 등록·마운트 경계를 확인한 paths만 전달한다.

    `labels_loader(paths)` → `{(target, id): 판정}`, `title_loader(issue_ids)` → `{번호: 현재 제목}` (`#855`).
    둘 다 비우면 판정·제목 없이 그린다 — 읽기 실패도 화면을 막지 않는다.
    """
    filters = {key: str(filters[key]) for key in _FIELDS if key in filters}
    filters["project"] = str(getattr(paths, "name", filters.get("project", "")))
    try:
        offset, limit = window_filters(filters)
        if loader is None or detail_loader is None:
            from ..context_search import search_log
            loader = loader or search_log.list_entries
            detail_loader = detail_loader or search_log.get_entry
        if filters.get("search_id"):
            selected = detail_loader(paths, filters["search_id"])
            if selected is None:
                return 404, _shell('<p class="note">검색 기록이 없습니다.</p>')
            if selected.get("request_id"):
                filters["request_id"] = str(selected["request_id"])
                # 상세는 같은 요청에 연결된 검색들을 보여 준다.
                for key in ("query", "status", "task_type", "start", "end"):
                    filters.pop(key, None)
                offset = 0
        extra = {}
        if filters.get("issue_id"):
            extra["issue_id"] = int(filters["issue_id"])
            if extra["issue_id"] <= 0:
                raise ValueError("invalid issue")
        report = loader(paths, task_type=filters.get("task_type", ""), query=filters.get("query", ""),
                        request_id=filters.get("request_id", ""), status=filters.get("status", ""),
                        date_from=filters.get("start", ""), date_to=filters.get("end", ""), offset=offset, limit=limit,
                        **extra)
        if filters.get("search_id") and not selected.get("request_id"):
            report = {"items": [selected], "total": 1, "offset": 0, "limit": limit}
        elif filters.get("search_id") and not any(
                entry.get("search_id") == selected.get("search_id") for entry in report.get("items", [])):
            report = {**report, "selected_entry": selected}
        shown = list(report.get("items", [])) + ([report["selected_entry"]] if report.get("selected_entry") else [])
        labels, titles = {}, {}
        try:
            labels = labels_loader(paths) if labels_loader else {}
        except Exception:                                   # noqa: BLE001 — 판정을 못 읽어도 로그는 보인다
            labels = {}
        try:
            ids = sorted({e["issue_id"] for e in shown if isinstance(e.get("issue_id"), int)})
            titles = title_loader(ids) if (title_loader and ids) else {}
        except Exception:                                   # noqa: BLE001 — 제목 조회 실패면 번호만
            titles = {}
        return 200, render({**report, "filters": filters, "projects": projects or [filters["project"]],
                            "labels": labels, "titles": titles})
    except ValueError:
        return 400, _shell('<p class="note">조회 조건을 확인하세요.</p>')
    except Exception:  # 서버 경로·예외 문자열을 브라우저에 노출하지 않는다.
        return 503, _shell('<p class="note">RAG 로그를 읽을 수 없습니다.</p>')
