"""웹 UI ASGI 앱 — [중요] 원전 프론트엔드를 그대로 태우는 라우터 (사용자 지시 2026-08-13).

## [중요] 왜 순수 ASGI 인가

원전은 FastAPI 였다. 우리는 8103 에 **MCP 앱과 한 프로세스로** 얹으므로(포트를 늘리지 않는다)
프레임워크를 하나 더 들이지 않고 `viewer.py` 와 같은 방식(순수 ASGI)으로 쓴다 — 그쪽 미들웨어·
라우터가 이미 그 규약이다.

## 경로

    /                       원전 Context Server (상태카드 + 탭 4개)
    /ontology               원전 도메인 목록 (트리 네비)
    /ontology/domain/{name} 원전 도메인 상세 (3분할 + Cytoscape 그래프)
    /ontology/task/{type}   원전 태스크 템플릿 상세
    /ontology-static/*      app.css · tree_nav.js · vendor/cytoscape.min.js
    /api/v1/...             원전 프론트엔드가 부르는 21개 (`routes.py`)

[중요] **쓰기 메서드는 전부 거부한다** — 사유를 JSON 으로 돌려주고 화면이 그것을 보여준다.
우리 온톨로지 편집 규칙(대화형 + 편집이 곧 잠금)과 충돌하지 않게.
"""
from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import parse_qs, unquote

from . import routes

# [중요] **이 앱이 처리하는 경로를 여기 한 번만 적는다** (실측 2026-08-13: 같은 실수를 두 번 했다).
#    라우트를 추가할 때 손대야 하는 곳이 셋(핸들러 · 라우터 분기 · 인증 공개 목록)이었고,
#    매번 하나를 빠뜨려 401/404 가 났다. **목록을 하나로 모으면 그 부류가 사라진다** —
#    `viewer.Router` 와 `projects/__main__` 이 이 상수를 import 해서 쓴다.
PREFIXES = ("/ontology", "/ontology-static", "/api/v1", "/cluster", "/onboarding",
            "/distributed-work", "/commit-flow", "/wayfinder-flow", "/issue-flow", "/gate-flow", "/reviews", "/health-check", "/reports", "/usage", "/rag-logs")
# 정확히 이 경로만(접두어가 아니라 완전 일치) 이 앱이 가져간다
EXACT = ("/", "", "/cluster.html")

JSON = b"application/json; charset=utf-8"
HTML = b"text/html; charset=utf-8"
NO_STORE = b"no-store, must-revalidate"

_DOMAIN_PAGE = re.compile(r"^/ontology/domain/(.+)$")
_TASK_PAGE = re.compile(r"^/ontology/task/(.+)$")
_REVIEW_DETAIL = re.compile(r"^/reviews/([^/]+)/?$")
_API_DOMAIN = re.compile(r"^/api/v1/ontology/domain/(.+)$")
_API_OBJECT = re.compile(r"^/api/v1/ontology/object/([^/]+)/(.+)$")
_API_ACTION = re.compile(r"^/api/v1/ontology/action/([^/]+)/(.+)$")
_API_HISTORY = re.compile(r"^/api/v1/ontology/history/(.+)$")
_API_TASK = re.compile(r"^/api/v1/ontology/task/(.+)$")
_API_BOARD_ONE = re.compile(r"^/api/v1/domains/(.+)$")

# [중요] POST 지만 **읽기**인 경로 — 원전 프론트엔드가 이렇게 부른다.
READ_POST = frozenset({"/api/v1/search/combined", "/api/v1/search/vector"})


def search_paths(mounted_paths, tag: str):
    """검색이 볼 프로젝트 — **마운트된 것뿐이다** (사용자 2026-09-28 — *"마운트 된것만 검색"*).

        태그 없음 · 태그 == 마운트  → 마운트
        그 밖의 태그                → `(None, 사유)` — **거절**

    [중요] 거절이 요점이다: 남의 프로젝트 결과를 돌려주는 것은 빈 결과보다 나쁘다
    (`tagging.py` 의 레시피 읽기가 `MOUNT` 인 것과 같은 판단). 종전에는 태그를 안 봐서
    다른 체크아웃도 늘 마운트를 검색했다.
    [주의] `#693` 초판은 색인 전용 태그를 마운트와 무관하게 받았다 — 규칙 위반이라 되돌렸다.
    돌려주는 것: `(paths, "")` 또는 `(None, 사유)`.
    """
    tag = (tag or "").strip()
    if not tag or tag == getattr(mounted_paths, "name", ""):
        return mounted_paths, ""
    return None, (f"not_mounted — `{tag}` 는 마운트되지 않았다(마운트: "
                  f"{getattr(mounted_paths, 'name', '') or '(없음)'}). 남의 프로젝트 결과로 "
                  "답하지 않는다")


async def _send(send, status: int, body: bytes, ctype: bytes = JSON) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", ctype),
                            (b"content-length", str(len(body)).encode()),
                            (b"cache-control", NO_STORE)]})
    await send({"type": "http.response.body", "body": body})


def _j(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def rag_paths(paths, project: str):
    """로그 조회만 등록 프로젝트로 해석한다. 마운트 상태는 변경하지 않는다."""
    from ..projects.config import Registry
    from ..context_search.paths import resolve
    if not project or project == getattr(paths, "name", ""):
        # 주입된 활성 paths만으로도 조회할 수 있다. 목록은 선택적 보강이다.
        try:
            names = Registry.load().names
        except Exception:
            names = [getattr(paths, "name", "")]
        return paths, names
    reg = Registry.load()
    if project not in reg.names:
        raise ValueError("unknown project")
    return resolve(project, registry=reg), reg.names


_TITLE_CACHE: dict = {}
_TITLE_TTL = 600


def _issue_titles(ids) -> dict:
    """`#855` — 일감 번호 → **현재** 제목(읽기 공개 API · 2초 제한 · 10분 캐시). 실패한 번호는 빠진다."""
    import time
    from ..redmine import public_issue
    out, now = {}, time.monotonic()
    for n in list(ids)[:20]:
        hit = _TITLE_CACHE.get(n)
        if hit and now - hit[0] < _TITLE_TTL:
            out[n] = hit[1]
            continue
        try:
            title = str(public_issue(n, timeout=2)["subject"])
        except Exception:                                    # noqa: BLE001 — 번호만 보인다
            continue
        _TITLE_CACHE[n] = (now, title)
        out[n] = title
    return out


def _public_rag_labels(paths, entries) -> dict:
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


def _public_rag_entry(entry):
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


async def _read_body(receive) -> bytes:
    """요청 본문. [주의] `more_body` 를 끝까지 읽는다 — 한 번만 받으면 큰 본문이 잘린다."""
    buf = b""
    while True:
        msg = await receive()
        if msg.get("type") != "http.request":
            break
        buf += msg.get("body", b"") or b""
        if not msg.get("more_body"):
            break
    return buf


# [중요] **프로젝트 해석 전에 처리하는 경로** (#1315, H1 분리 N2) — 경로 묶음 → `WebUI` 처리 메서드.
#    셋 다 GET 만 받고(그 밖은 405 「read-only method」), 해석 실패와 무관하게 응답한다.
_PRE_ROUTES = (
    (frozenset({"/reports", "/reports/"}), "_h_reports"),
    (frozenset({"/rag-logs", "/rag-logs/", "/api/v1/rag-logs"}), "_h_rag_logs"),
    (frozenset({"/usage", "/usage/", "/api/v1/usage"}), "_h_usage"),
)


def _pre_route(path: str):
    """해석 전 경로면 처리 메서드 이름, 아니면 None."""
    for paths, handler in _PRE_ROUTES:
        if path in paths:
            return handler
    return None


# [중요] **프로젝트 해석 뒤 경로 — 페이지·API** (#1316 N3 · #1317 N4, H1 분리) — (종류, 키, 처리 메서드).
#    위에서부터 첫 일치 행이 이긴다 — 순서가 계약이다. 🔴 `/reviews/candidates` 는
#    `_REVIEW_DETAIL` 보다 먼저다(#968). 종류: exact(경로 묶음) · prefix(접두어) · regex(정규식).
_ROUTES = (
    ("prefix", "/ontology-static/", "_h_static"),
    ("exact", frozenset({"/", ""}), "_h_home"),
    ("exact", frozenset({"/ontology", "/ontology/"}), "_h_ontology"),
    ("regex", _DOMAIN_PAGE, "_h_domain_page"),
    ("regex", _TASK_PAGE, "_h_task_page"),
    ("exact", frozenset({"/onboarding", "/onboarding/"}), "_h_onboarding"),
    ("exact", frozenset({"/distributed-work", "/distributed-work/", "/onboarding.html"}),
     "_h_distributed_work"),
    ("exact", frozenset({"/commit-flow", "/commit-flow/"}), "_h_commit_flow"),
    ("exact", frozenset({"/wayfinder-flow", "/wayfinder-flow/"}), "_h_wayfinder_flow"),
    ("exact", frozenset({"/issue-flow", "/issue-flow/"}), "_h_issue_flow"),
    ("exact", frozenset({"/gate-flow", "/gate-flow/"}), "_h_gate_flow"),
    ("exact", frozenset({"/reviews", "/reviews/"}), "_h_reviews"),
    ("exact", frozenset({"/reviews/candidates", "/reviews/candidates/"}), "_h_review_candidates"),
    ("regex", _REVIEW_DETAIL, "_h_review_detail"),
    ("exact", frozenset({"/health-check", "/health-check/"}), "_h_health_check"),
    ("exact", frozenset({"/cluster", "/cluster/", "/cluster.html"}), "_h_cluster"),
    # ── API: 온톨로지 ──
    ("exact", frozenset({"/api/v1/ontology/domains"}), "_h_api_domains"),
    ("regex", _API_DOMAIN, "_h_api_domain"),
    ("regex", _API_OBJECT, "_h_api_object"),
    ("regex", _API_ACTION, "_h_api_action"),
    ("regex", _API_HISTORY, "_h_api_history"),
    ("exact", frozenset({"/api/v1/ontology/tasks"}), "_h_api_tasks"),
    ("regex", _API_TASK, "_h_api_task"),
    # ── API: Context Server 탭 ──
    ("exact", frozenset({"/api/v1/health"}), "_h_api_health"),
    ("exact", frozenset({"/api/v1/index/status"}), "_h_api_index_status"),
    ("exact", frozenset({"/api/v1/tags"}), "_h_api_tags"),
    ("exact", frozenset({"/api/v1/context/doc"}), "_h_api_context_doc"),
    ("exact", READ_POST, "_h_search"),
    # ── API: 게시판 ──
    ("exact", frozenset({"/api/v1/domains"}), "_h_board_list"),
    ("regex", _API_BOARD_ONE, "_h_board_one"),
)


def _route(path: str):
    """해석 뒤 경로면 `(처리 메서드 이름, 정규식 일치 또는 None)`, 아니면 None."""
    for kind, key, handler in _ROUTES:
        if kind == "exact":
            if path in key:
                return handler, None
        elif kind == "prefix":
            if path.startswith(key):
                return handler, None
        else:
            match = key.match(path)
            if match:
                return handler, match
    return None


def _method_refusal(method: str, path: str):
    """메서드 관문(S1) — 거절이면 `(상태, 본문)`, 통과면 None.

    [중요] **읽기 POST 와 쓰기 POST 를 가른다** (실측 2026-08-13).
    원전은 검색을 `POST /api/v1/search/*` 로 부른다 — HTTP 메서드만 보고 막으면
    **검색 탭이 통째로 죽는다**(내가 그렇게 만들어 놓고 확인해서 잡았다).
    기준은 메서드가 아니라 **무엇을 하는 경로인가** 다: 검색은 읽기다.

    🔴 게시판 쓰기 라우트를 걷었다 (`#812`, 사용자 결정 2026-10-11).
    도메인 생성·chat·update·activate·delete_domain·chat 비우기(DELETE)가 여기서
    `board.*` 로 갔다. 상수(`_W_*`)가 `43e6319`(2026-09-29)에서 빠져 그 뒤로는
    전부 500 NameError 였고, 실사용은 08-20 의 400 한 건이 마지막이었다 —
    기계는 모두 SSH 로 다루므로 쓸 곳이 없다. 이제 「no such write route」 405 다.
    `board.py` 의 쓰기·채팅 함수와 그 도우미도 같은 일감에서 **코드째 지웠다**.
    [주의] 다시 필요하면 **토큰 뒤에** 되살린다 — 공개 접두어 `/api/v1` 에 두지 않는다.
    """
    if method in ("GET", "HEAD") or path in READ_POST:
        return None
    if method in ("POST", "DELETE"):
        return 405, _j({"error": "no such write route", "path": path})
    return 405, _j({"error": "read-only method"})


def _resolve_failure(error: Exception) -> bytes:
    """프로젝트 해석 실패(S2) 응답 본문 — 503 과 함께 나간다."""
    return _j({"error": f"프로젝트 해석 실패: {error}"})


class _Req:
    """처리 함수가 받는 요청 — 메서드 · 경로 · 원본 쿼리 문자열 · 본문 수신기."""

    __slots__ = ("scope", "method", "path", "query", "receive", "paths", "root", "match")

    def __init__(self, scope, method, path, receive, *, paths=None, root=None, match=None):
        self.scope = scope
        self.method = method
        self.path = path
        self.query = (scope.get("query_string") or b"").decode("utf-8", "replace")
        self.receive = receive
        self.paths = paths              # 해석 뒤 경로만 — 활성 프로젝트
        self.root = root                # 해석 뒤 경로만 — paths.root (해석 시점 한 번)
        self.match = match              # regex 행만 — 정규식 일치


class WebUI:
    """원전 웹 UI. `paths_fn()` 이 활성 프로젝트를 매 요청 해석한다 (§5.5.2 와 같은 이유)."""

    def __init__(self, paths_fn):
        self._paths_fn = paths_fn

    async def _h_reports(self, req, send):
        """`/reports` — 보고서 목록·본문 화면."""
        from . import reports_page
        query = parse_qs(req.query)
        st, body = reports_page.page((query.get("file") or [""])[0],
            query=(query.get("q") or [""])[0], kind=(query.get("kind") or [""])[0])
        return await _send(send, st, body, HTML)

    async def _h_rag_logs(self, req, send):
        """`/rag-logs` 화면과 `/api/v1/rag-logs` 조회 — 필터 검증 · 경로 마스킹."""
        try:
            query = parse_qs(req.query,
                             keep_blank_values=True)
            keys = ("project", "start", "end", "query", "task_type", "status", "request_id", "search_id",
                    "issue_id", "offset", "limit")
            filters = {key: query[key][0] for key in keys if key in query}
            paths, names = rag_paths(self._paths_fn(), filters.get("project", ""))
            if req.path != "/api/v1/rag-logs":
                from . import rag_logs
                from ..context_search import rag_labels
                status, body = rag_logs.page(paths, filters, projects=names,
                                             labels_loader=rag_labels.latest, title_loader=_issue_titles)
                return await _send(send, status, body, HTML)
            from ..context_search import search_log
            offset, limit = int(filters.get("offset", "0")), int(filters.get("limit", "50"))
            if offset < 0 or not 1 <= limit <= 200:
                raise ValueError("invalid pagination")
            for key in ("start", "end"):
                if filters.get(key):
                    date.fromisoformat(filters[key])
            if filters.get("start") and filters.get("end") and filters["start"] > filters["end"]:
                raise ValueError("invalid range")
            if filters.get("search_id"):
                entry = search_log.get_entry(paths, filters["search_id"])
                if entry is None:
                    return await _send(send, 404, _j({"error": "search log not found"}))
                report = {"item": _public_rag_entry(entry)}
            else:
                issue = int(filters.get("issue_id") or 0)
                if issue < 0:
                    raise ValueError("invalid issue")
                report = search_log.list_entries(paths, task_type=filters.get("task_type", ""),
                    query=filters.get("query", ""), request_id=filters.get("request_id", ""),
                    status=filters.get("status", ""), date_from=filters.get("start", ""),
                    date_to=filters.get("end", ""), offset=offset, limit=limit, issue_id=issue)
                report["labels"] = _public_rag_labels(paths, report["items"])
                report["items"] = [_public_rag_entry(entry) for entry in report["items"]]
            return await _send(send, 200, _j(report))
        except ValueError:
            return await _send(send, 400, _j({"error": "invalid RAG log filters"}))
        except Exception:
            return await _send(send, 503, _j({"error": "RAG logs unavailable"}))

    async def _h_usage(self, req, send):
        """`/usage` 화면과 `/api/v1/usage` — 열 때 세션 기록 수집을 배경으로 깨운다."""
        # [중요] **화면 열기 = 세션 기록 수집 트리거** (사용자 제안 2026-10-04). `/cluster` 의
        #    「새로고침은 SSH 를 부르지 않는다」 규칙의 **명시적 예외**라 조여 둔다 — 배경 스레드 ·
        #    한 번에 하나(잠금) · 최소 간격 5분. 응답은 SSH 를 기다리지 않고, 트리거의 어떤
        #    실패도 화면을 막지 않는다(`session_usage.refresh_in_background` 는 예외를 올리지 않는다).
        try:
            from ..work import session_usage
            session_usage.refresh_in_background()
        except Exception:                               # noqa: BLE001 — 가져오기 실패도 화면은 연다
            pass
        try:
            query = parse_qs(
                req.query,
                keep_blank_values=True)
            filters = {key: query[key][0]
                       for key in ("project", "period", "start", "end", "family", "source")
                       if key in query}
            if req.path == "/api/v1/usage":
                from ..work import usage_dashboard
                status, body, ctype = 200, _j(usage_dashboard.build_report(**filters)), JSON
            else:
                from . import usage_page
                status, body = usage_page.page(filters)
                ctype = HTML
        except ValueError:
            return await _send(send, 400, _j({"error": "invalid usage filters"}))
        except Exception:                               # noqa: BLE001
            return await _send(send, 503, _j({"error": "usage unavailable"}))
        return await _send(send, status, body, ctype)

    async def _h_static(self, req, send):
        """`/ontology-static/*` — app.css · tree_nav.js · vendor 자산."""
        body, ctype = routes.read_static(req.path[len("/ontology-static/"):])
        if body is None:
            return await _send(send, 404, b'{"error":"not found"}')
        return await _send(send, 200, body, ctype)

    async def _h_home(self, req, send):
        """`/` — 원전 Context Server."""
        return await _send(send, 200, routes.context_server_html(), HTML)

    async def _h_ontology(self, req, send):
        """`/ontology` — 원전 도메인 목록."""
        return await _send(send, 200,
                           routes.inject_cluster_link(routes.page("index.html")), HTML)

    async def _h_domain_page(self, req, send):
        """`/ontology/domain/{name}` — 원전 도메인 상세."""
        return await _send(send, 200,
                           routes.inject_cluster_link(routes.page("domain.html")), HTML)

    async def _h_task_page(self, req, send):
        """`/ontology/task/{type}` — 원전 태스크 템플릿 상세."""
        return await _send(send, 200,
                           routes.inject_cluster_link(routes.page("task.html")), HTML)

    async def _h_onboarding(self, req, send):
        """`/onboarding` — 온보딩 허브."""
        from . import onboarding_hub
        status, body = onboarding_hub.page()
        return await _send(send, status, body, HTML)

    async def _h_distributed_work(self, req, send):
        """`/distributed-work` — 분산 작업 안내(옛 `/onboarding.html` 주소 포함)."""
        from . import onboarding
        return await _send(send, 200, onboarding.page(), HTML)

    async def _h_commit_flow(self, req, send):
        """`/commit-flow` — 손 커밋 흐름 (`#633` 축)."""
        from . import commit_flow
        return await _send(send, 200, commit_flow.page(), HTML)

    async def _h_wayfinder_flow(self, req, send):
        """`/wayfinder-flow` — 웨이파인더 지도·사이클 흐름 (`#1081`)."""
        from . import wayfinder_flow
        return await _send(send, 200, wayfinder_flow.page(), HTML)

    async def _h_issue_flow(self, req, send):
        """`/issue-flow` — 일감 생명주기 흐름 (`#1084`)."""
        from . import issue_flow_page
        return await _send(send, 200, issue_flow_page.page(), HTML)

    async def _h_gate_flow(self, req, send):
        """`/gate-flow` — 검증 게이트 흐름 (`#1087`)."""
        from . import gate_flow_page
        return await _send(send, 200, gate_flow_page.page(), HTML)

    async def _h_reviews(self, req, send):
        """`/reviews` — 리뷰·플랜 목록 (`#629`).

        [중요] 요약만 그린다 — 본문은 8101(토큰)이다. `?project=` 로 등록된 프로젝트를 고른다.
        """
        from . import fixes_page
        qs = parse_qs(req.query)
        st, body = fixes_page.page((qs.get("project") or [""])[0], (qs.get("view") or [""])[0],
                                   (qs.get("page") or [""])[0])   # #1276 — 해석·보정은 fixes_page
        return await _send(send, st, body, HTML)

    async def _h_review_candidates(self, req, send):
        """`/reviews/candidates` — 기각 후보 화면 (`#968`)."""
        from . import fixes_page
        qs = parse_qs(req.query)
        st, body = fixes_page.page_candidates((qs.get("project") or [""])[0])
        return await _send(send, st, body, HTML)

    async def _h_review_detail(self, req, send):
        """`/reviews/{번호}` — 리뷰 상세.

        [중요] **LAN 공개다** — 본문이 실리지만 사용자가 공개 범위를 골랐다(`fixes_page` 머리말).
        """
        from . import fixes_page
        qs = parse_qs(req.query)
        st, body = fixes_page.page_detail(unquote(req.match.group(1)), (qs.get("project") or [""])[0])
        return await _send(send, st, body, HTML)

    async def _h_health_check(self, req, send):
        """`/health-check` — 코드베이스 건강도 화면."""
        from . import health_page
        qs = parse_qs(req.query)
        st, body = health_page.page((qs.get("project") or [""])[0])
        return await _send(send, st, body, HTML)

    async def _h_cluster(self, req, send):
        """`/cluster` — 클러스터 상태. [중요] `/view` 를 없애고 여기로 모았다 (사용자 지시)."""
        st, body = routes.cluster_page(req.paths)
        return await _send(send, st, body, HTML)

    async def _h_api_domains(self, req, send):
        """`/api/v1/ontology/domains` — 도메인 목록."""
        return await _send(send, 200, _j(routes.api_domains(req.root)))

    async def _h_api_domain(self, req, send):
        """`/api/v1/ontology/domain/{name}` — 도메인 하나."""
        got = routes.api_domain(req.root, unquote(req.match.group(1)))
        if got is None:
            return await _send(send, 404, _j({"detail": "도메인 부재"}))
        return await _send(send, 200, _j(got))

    async def _h_api_object(self, req, send):
        """`/api/v1/ontology/object/{domain}/{name}` — 오브젝트 하나."""
        got = routes.api_object(req.root, unquote(req.match.group(1)), unquote(req.match.group(2)))
        if got is None:
            return await _send(send, 404, _j({"detail": "오브젝트 부재"}))
        return await _send(send, 200, _j(got))

    async def _h_api_action(self, req, send):
        """`/api/v1/ontology/action/{domain}/{name}` — 액션 하나."""
        got = routes.api_action(req.root, unquote(req.match.group(1)), unquote(req.match.group(2)))
        if got is None:
            return await _send(send, 404, _j({"detail": "액션 부재"}))
        return await _send(send, 200, _j(got))

    async def _h_api_history(self, req, send):
        """`/api/v1/ontology/history/{class}` — 변경 이력.

        [중요] `limit` 을 실제로 쓴다 (`#307`) — 프론트가 `?limit=3` 을 보내는데 종전
        시그니처엔 인자가 없어 **조용히 무시**됐다. 파싱 실패는 기본값으로 떨어진다.
        """
        _q = parse_qs(req.query)
        try:
            lim = int((_q.get("limit") or ["3"])[0])
        except (TypeError, ValueError):
            lim = 3
        return await _send(send, 200,
                           _j(routes.api_history(req.paths, unquote(req.match.group(1)), limit=lim)))

    async def _h_api_tasks(self, req, send):
        """`/api/v1/ontology/tasks` — 태스크 템플릿 목록."""
        return await _send(send, 200, _j(routes.api_tasks(req.paths)))

    async def _h_api_task(self, req, send):
        """`/api/v1/ontology/task/{type}` — 태스크 템플릿 하나."""
        got = routes.api_task(req.paths, unquote(req.match.group(1)))
        if got is None:
            # [주의] 자원 부재이지 라우트 부재가 아니다 — 본문이 그것을 말한다
            return await _send(send, 404, _j({"detail": "그 이름의 태스크 템플릿이 없다",
                                              "task_type": unquote(req.match.group(1))}))
        return await _send(send, 200, _j(got))

    async def _h_api_health(self, req, send):
        """`/api/v1/health` — Context Server 탭 상태."""
        return await _send(send, 200, _j(routes.api_health(req.root, req.paths)))

    async def _h_api_index_status(self, req, send):
        """`/api/v1/index/status` — 색인 상태."""
        return await _send(send, 200, _j(routes.api_index_status(req.paths)))

    async def _h_api_tags(self, req, send):
        """`/api/v1/tags` — 태그 목록."""
        return await _send(send, 200, _j(routes.api_tags(req.root, req.paths)))

    async def _h_api_context_doc(self, req, send):
        """`/api/v1/context/doc` — 검색 결과 「전문 보기」.

        마운트된 프로젝트의 context/*.md 만 (`routes.api_context_doc`).
        """
        q = parse_qs(req.query)
        status, got = routes.api_context_doc(req.paths, (q.get("file") or [""])[0])
        return await _send(send, status, _j(got))

    async def _h_search(self, req, send):
        """`READ_POST` — 검색(combined·vector).

        원전은 **본문 JSON** 으로 보낸다(`{query, n, category, tags}`). 편의로 쿼리스트링도 받는다.
        """
        body = await _read_body(req.receive)
        data = {}
        if body:
            try:
                data = json.loads(body.decode("utf-8", "replace")) or {}
            except ValueError:
                data = {}
        q = parse_qs(req.query)
        query = str(data.get("query") or (q.get("query") or q.get("q") or [""])[0])
        # 🔴 [중요] **개수 필드는 `n_results` 다** (`#378`). 원전 모델이 그렇고
        #    (`search_routes.py:32,51` `n_results: int = 5`) 원전 화면도 그것을 보낸다.
        #    우리는 **우리 클라이언트가 쓰는 `n` 만** 읽고 있었다 — 화면이 48을 보내도
        #    조용히 5로 떨어졌다. 둘 다 받는다: 원전 이름이 먼저, 우리 이름이 폴백.
        try:
            n = int(data.get("n_results") or data.get("n")
                    or (q.get("n_results") or q.get("n") or ["5"])[0])
        except (ValueError, TypeError):
            n = 5
        # 🔴 [중요] **빈 질의를 거절하지 않는다** (`#378`). 원전 서버는 질의를 검사하지 않고
        #    (`search_routes.py:66,132`), 원전 화면은 **문서 전체 목록을 빈 질의로** 가져온다
        #    (`loadDocs`: `query: ' '`, `n_results = indexed_documents`). 그 방어를 여기 넣은
        #    탓에 **모든 프로젝트에서 문서 목록이 처음부터 비어 있었다** — 에러가 아니라 빈
        #    목록이라 아무도 몰랐다.
        #    [주의] 같은 규칙이 **클라이언트에는 남는다**(`client_mcp.tool_search_context`).
        #    MCP 도구 호출의 빈 질의는 호출자 실수이고 **거기가 옳은 자리다** — 서버는
        #    원전 화면이라는 다른 호출자도 받는 자리라 규칙을 옮겨 심으면 안 됐다.
        # 🔴 프로젝트 태그 — 마운트와 다르면 거절한다 (남의 결과로 답하지 않는다)
        sp, why = search_paths(req.paths, str(data.get("project") or ""))
        if sp is None:
            # [주의] 200 + 사유 — `tagging` 의 「거부도 200 + ok:false 로 말한다」와 같은 결
            return await _send(send, 200, _j({"ok": False, "error": why, "results": []}))
        if not query.strip():
            # 원전 계약: 빈 질의는 **문서 목록**이다 (`loadDocs`). 아래 검색은 융합이라
            # 공백이면 0건이 나온다 — 계약을 지키려면 목록으로 답해야 한다.
            return await _send(send, 200, _j(routes.api_documents(sp, n)))
        trace = {key: data[key] for key in
                 ("task_type", "user_request", "user_request_source", "request_id",
                  "session_id", "work_id", "caller")
                 if key in data and isinstance(data[key], str)}
        if trace:
            trace["llm_query"] = query
            result = routes.api_search(sp, query, n, trace=trace)
        else:
            result = routes.api_search(sp, query, n)
        return await _send(send, 200, _j(result))

    async def _h_board_list(self, req, send):
        """`/api/v1/domains` — 게시판 목록.

        [중요] 게시판은 `_domains/*.md` 다 — 온톨로지 YAML 이 아니다(`board.py` 머리말).
        """
        from . import board
        return await _send(send, 200, _j(board.list_board(req.paths)))

    async def _h_board_one(self, req, send):
        """`/api/v1/domains/{name}` — 게시판 도메인 하나."""
        from . import board
        name = unquote(req.match.group(1)).split("/")[0]
        try:
            got = board.get_board_domain(req.paths, name)
        except board.BoardError as e:
            return await _send(send, 400, _j({"error": str(e)}))
        if got is None:
            return await _send(send, 404, _j({"error": "도메인 없음"}))
        return await _send(send, 200, _j(got))

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await _send(send, 400, b'{"error":"http only"}')
        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")

        # 해석 전 경로 — 프로젝트 해석 없이 처리하고 GET 만 받는다(_PRE_ROUTES).
        handler = _pre_route(path)
        if handler is not None:
            if method != "GET":
                return await _send(send, 405, _j({"error": "read-only method"}))
            req = _Req(scope, method, path, receive)
            return await getattr(self, handler)(req, send)

        refusal = _method_refusal(method, path)
        if refusal is not None:
            return await _send(send, *refusal)

        try:
            paths = self._paths_fn()
            root = paths.root
        except Exception as e:                               # noqa: BLE001
            return await _send(send, 503, _resolve_failure(e))

        # 해석 뒤 페이지·API — 표 순서대로 첫 일치 행(_ROUTES, #1316·#1317).
        route = _route(path)
        if route is not None:
            handler, match = route
            req = _Req(scope, method, path, receive, paths=paths, root=root, match=match)
            return await getattr(self, handler)(req, send)

        return await _send(send, 404, _j({"error": "no such route", "path": path}))
