"""WebUI.__call__ 라우팅 동등성 기준선 검사 (#1312, Root #1309 N1).

H1(master/webui/app.py) 라우팅 분리 전후에 응답이 같음을 증명한다.
처리 함수는 전부 기록용 대역으로 바꿔 끼우고, 대표 요청마다
(상태 · 헤더 전부 · 본문 sha256 · 대역 호출 기록)을 기준선 JSON 과 비교한다.
처리 함수 자체의 정확성은 기존 webui 검사가 맡는다 — 여기서는 분기 · 파싱 ·
예외 변환만 본다(#1310 결과 ②).

기준선 생성:
    .venv/bin/python master/test_webui_route_baseline.py --write-baseline

[중요] 기준선 재생성은 사람 승인 뒤에만 한다 — 동작 변경을 기준선 갱신으로
덮지 않는다(#1310 ②). 실제 Redmine · git · SSH · 배경 수집은 부르지 않는다.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from master.context_search import rag_labels, search_log  # noqa: E402
from master.webui import (  # noqa: E402
    app, board, commit_flow, fixes_page, gate_flow_page, health_page,
    issue_flow_page, onboarding, onboarding_hub, rag_logs, reports_page,
    routes, usage_page, wayfinder_flow,
)
from master.work import session_usage, usage_dashboard  # noqa: E402

BASELINE = REPO / "master" / "testdata" / "webui_route_baseline.json"

# 이름 → (모듈, 속성). 이름은 기록과 기준선에 그대로 남는다.
MODULES = {
    "routes": routes, "reports_page": reports_page, "rag_logs": rag_logs,
    "rag_labels": rag_labels, "search_log": search_log,
    "session_usage": session_usage, "usage_dashboard": usage_dashboard,
    "usage_page": usage_page, "onboarding_hub": onboarding_hub,
    "onboarding": onboarding, "commit_flow": commit_flow,
    "wayfinder_flow": wayfinder_flow, "issue_flow_page": issue_flow_page,
    "gate_flow_page": gate_flow_page, "fixes_page": fixes_page,
    "health_page": health_page, "board": board,
}
# app 모듈 안의 도우미 중 외부(Registry · Redmine)를 읽는 것만 대역으로 바꾼다.
APP_HELPERS = ("_issue_titles", "rag_paths")
# 대역으로 바꾸지 않는 모듈 속성(예외 클래스 · 상수).
NOT_STUBBED = {("board", "BoardError")}


class FakePaths:
    """활성 프로젝트 paths 대역 — 이름과 루트만 있다."""

    def __init__(self, name="AXCluster"):
        self.name = name
        self.root = Path("/fake/root")


def norm(value):
    """기록용 정규화 — 기준선 JSON 에 결정적으로 남는 값."""
    if isinstance(value, FakePaths):
        return "<paths " + value.name + ">"
    if isinstance(value, Path):
        return "<path " + str(value) + ">"
    if getattr(value, "_stub_name", None):
        return "<stub " + value._stub_name + ">"
    if callable(value):
        return "<callable " + getattr(value, "__name__", type(value).__name__) + ">"
    if isinstance(value, dict):
        return {str(k): norm(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [norm(v) for v in value]
    if isinstance(value, bytes):
        return "<bytes " + hashlib.sha256(value).hexdigest()[:12] + ">"
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return "<" + type(value).__name__ + ">"


def _tag(name, args, kwargs):
    return name + json.dumps([norm(list(args)), norm(kwargs)], ensure_ascii=False, sort_keys=True)


def _html(name, args, kwargs):
    return ("<" + _tag(name, args, kwargs) + ">").encode("utf-8")


def _dict(name, args, kwargs):
    return {"stub": name, "args": norm(list(args)), "kwargs": norm(kwargs)}


def _pair(name, args, kwargs):
    return 200, _html(name, args, kwargs)


def _static(name, args, kwargs):
    return _html(name, args, kwargs), b"text/css; charset=utf-8"


def _doc(name, args, kwargs):
    return 200, _dict(name, args, kwargs)


def _entries(name, args, kwargs):
    return {"items": [
        {"search_id": "s1", "request_id": "r1", "query": "q", "secret": "x",
         "result_snapshot": [{"rank": 1, "file": "/abs/a.py", "file_id": "master/a.md", "extra": 1},
                             {"rank": 2, "file": "..\\b.py", "file_id": "C:/c.md"}, "skip"]},
        {"search_id": "s2", "status": "error", "error": "/abs/trace"},
    ], "total": 2, "offset": kwargs.get("offset", 0), "limit": kwargs.get("limit", 50)}


def _entry(name, args, kwargs):
    return {"search_id": args[1], "request_id": "r9", "user_request": "u", "server_path": "/abs",
            "result_details": [{"rank": 1, "file": "/abs/x.py", "body": "b"}]}


def _labels(name, args, kwargs):
    return {("search", "s1"): {"evidence": "e", "adoption": "a", "status": "s", "ts": "t", "memo": "m"}}


def _rag_paths(name, args, kwargs):
    return args[0], ["AXCluster", "Other"]


def _none(name, args, kwargs):
    return None


# 대역 반환 형태 — 실물의 반환 형식(#1312 조사)과 같게 맞춘다.
SHAPES = {
    "routes.read_static": _static, "routes.context_server_html": _html, "routes.page": _html,
    "routes.inject_cluster_link": lambda n, a, k: b"[inject]" + a[0], "routes.cluster_page": _pair,
    "routes.api_domains": _dict, "routes.api_domain": _dict, "routes.api_object": _dict,
    "routes.api_action": _dict, "routes.api_history": _dict, "routes.api_tasks": _dict,
    "routes.api_task": _dict, "routes.api_health": _dict, "routes.api_index_status": _dict,
    "routes.api_tags": _dict, "routes.api_context_doc": _doc, "routes.api_documents": _dict,
    "routes.api_search": _dict,
    "reports_page.page": _pair, "rag_logs.page": _pair, "rag_labels.latest": _labels,
    "search_log.get_entry": _entry, "search_log.list_entries": _entries,
    "session_usage.refresh_in_background": _none, "usage_dashboard.build_report": _dict,
    "usage_page.page": _pair, "onboarding_hub.page": _pair, "onboarding.page": _html,
    "commit_flow.page": _html, "wayfinder_flow.page": _html, "issue_flow_page.page": _html,
    "gate_flow_page.page": _html, "fixes_page.page": _pair, "fixes_page.page_candidates": _pair,
    "fixes_page.page_detail": _pair, "health_page.page": _pair,
    "board.list_board": _dict, "board.get_board_domain": _dict,
    "app._issue_titles": lambda n, a, k: {}, "app.rag_paths": _rag_paths,
}


class Recorder:
    """대역 묶음 — 호출을 순서대로 기록하고 시나리오대로 값을 돌려주거나 예외를 낸다."""

    def __init__(self):
        self.calls = []
        self.scenario = {}

    def make(self, name):
        shape = SHAPES[name]

        def stub(*args, **kwargs):
            self.calls.append([name, norm(list(args)), norm(kwargs)])
            mode = self.scenario.get(name)
            if mode == "none":
                return (None, None) if name == "routes.read_static" else None
            if mode == "ValueError":
                raise ValueError("stub value error")
            if mode == "Exception":
                raise RuntimeError("stub failure")
            if mode == "BoardError":
                raise board.BoardError("stub board error")
            return shape(name, args, kwargs)

        stub._stub_name = name
        stub.__name__ = name
        return stub

    def patches(self):
        out = []
        for name in SHAPES:
            owner, attr = name.split(".", 1)
            target = app if owner == "app" else MODULES[owner]
            out.append(patch.object(target, attr, self.make(name)))
        return out


def _paths_ok():
    return FakePaths()


def _paths_fail():
    raise RuntimeError("stub resolve failure")


# 대표 요청 — #1310 결과 ② 표. (이름, 메서드, 경로, 쿼리, 본문, 시나리오, 해석 실패, scope 종류)
def C(name, path, method="GET", query="", body=b"", scen=None, fail=False, kind="http"):
    return {"name": name, "method": method, "path": path, "query": query, "body": body,
            "scen": scen or {}, "fail": fail, "kind": kind}


Q_USAGE = "project=AXCluster&period=weekly&start=2026-12-01&end=2026-12-07&family=claude&source=s&evil=1"
CASES = [
    C("S0 websocket", "/", kind="websocket"),
    # 1 /reports
    C("1 GET /reports", "/reports", query="file=a.md&q=b&kind=c"),
    C("1 GET /reports/", "/reports/"),
    C("1 POST /reports", "/reports", "POST"),
    C("1 HEAD /reports", "/reports", "HEAD"),
    C("1 /reports raise", "/reports", scen={"reports_page.page": "Exception"}),
    # 2 /rag-logs
    C("2 GET /rag-logs", "/rag-logs", query="project=AXCluster&start=2026-12-01&issue_id=5&x=1"),
    C("2 GET /rag-logs/", "/rag-logs/"),
    C("2 POST /rag-logs", "/rag-logs", "POST"),
    C("2 /rag-logs ValueError", "/rag-logs", scen={"rag_logs.page": "ValueError"}),
    C("2 /rag-logs Exception", "/rag-logs", scen={"rag_logs.page": "Exception"}),
    C("2 /rag-logs resolve fail", "/rag-logs", fail=True),
    # 3 /api/v1/rag-logs
    C("3 GET /api/v1/rag-logs", "/api/v1/rag-logs"),
    C("3 /api/v1/rag-logs filters", "/api/v1/rag-logs",
      query="issue_id=7&query=x&task_type=t&status=ok&request_id=r&start=2026-12-01&end=2026-12-02&offset=10&limit=20"),
    C("3 /api/v1/rag-logs offset<0", "/api/v1/rag-logs", query="offset=-1"),
    C("3 /api/v1/rag-logs limit 0", "/api/v1/rag-logs", query="limit=0"),
    C("3 /api/v1/rag-logs limit 201", "/api/v1/rag-logs", query="limit=201"),
    C("3 /api/v1/rag-logs limit x", "/api/v1/rag-logs", query="limit=x"),
    C("3 /api/v1/rag-logs bad start", "/api/v1/rag-logs", query="start=2026-13-01"),
    C("3 /api/v1/rag-logs start>end", "/api/v1/rag-logs", query="start=2026-12-02&end=2026-12-01"),
    C("3 /api/v1/rag-logs issue<0", "/api/v1/rag-logs", query="issue_id=-1"),
    C("3 /api/v1/rag-logs issue 0", "/api/v1/rag-logs", query="issue_id=0"),
    C("3 /api/v1/rag-logs search_id", "/api/v1/rag-logs", query="search_id=s7"),
    C("3 /api/v1/rag-logs search_id none", "/api/v1/rag-logs", query="search_id=s8",
      scen={"search_log.get_entry": "none"}),
    C("3 /api/v1/rag-logs Exception", "/api/v1/rag-logs", scen={"search_log.list_entries": "Exception"}),
    C("3 /api/v1/rag-logs unknown project", "/api/v1/rag-logs", query="project=Nope",
      scen={"app.rag_paths": "ValueError"}),
    C("3 POST /api/v1/rag-logs", "/api/v1/rag-logs", "POST"),
    # 4 /usage
    C("4 GET /usage", "/usage", query=Q_USAGE),
    C("4 GET /usage/", "/usage/"),
    C("4 POST /usage", "/usage", "POST"),
    C("4 /usage ValueError", "/usage", scen={"usage_page.page": "ValueError"}),
    C("4 /usage Exception", "/usage", scen={"usage_page.page": "Exception"}),
    C("4 /usage refresh raises", "/usage", scen={"session_usage.refresh_in_background": "Exception"}),
    C("4 /usage resolve fail", "/usage", fail=True),
    # 5 /api/v1/usage
    C("5 GET /api/v1/usage", "/api/v1/usage", query=Q_USAGE),
    C("5 /api/v1/usage ValueError", "/api/v1/usage", scen={"usage_dashboard.build_report": "ValueError"}),
    C("5 /api/v1/usage Exception", "/api/v1/usage", scen={"usage_dashboard.build_report": "Exception"}),
    C("5 POST /api/v1/usage (O2)", "/api/v1/usage", "POST"),
    # S1 메서드 관문
    C("S1 POST /api/v1/x", "/api/v1/x", "POST"),
    C("S1 DELETE /api/v1/x", "/api/v1/x", "DELETE"),
    C("S1 PUT /api/v1/x", "/api/v1/x", "PUT"),
    C("S1 PATCH /ontology", "/ontology", "PATCH"),
    C("S1 HEAD /", "/", "HEAD"),
    C("S1 POST /api/v1/x resolve fail (O4)", "/api/v1/x", "POST", fail=True),
    # S2 프로젝트 해석 실패
    C("S2 GET /ontology resolve fail", "/ontology", fail=True),
    C("S2 GET /ontology-static resolve fail (O5)", "/ontology-static/app.css", fail=True),
    C("S2 GET / resolve fail (O5)", "/", fail=True),
    # 6 정적 자산
    C("6 GET /ontology-static/app.css", "/ontology-static/app.css"),
    C("6 GET /ontology-static missing", "/ontology-static/nope.css", scen={"routes.read_static": "none"}),
    # 7~16 페이지
    C("7 GET /", "/"),
    C("7 GET empty path", ""),
    C("8 GET /ontology", "/ontology"),
    C("8 GET /ontology/", "/ontology/"),
    C("9 GET /ontology/domain/d1", "/ontology/domain/d1"),
    C("10 GET /ontology/task/t1", "/ontology/task/t1"),
    C("11 GET /onboarding", "/onboarding"),
    C("11 GET /onboarding/", "/onboarding/"),
    C("12 GET /distributed-work", "/distributed-work"),
    C("12 GET /distributed-work/", "/distributed-work/"),
    C("12 GET /onboarding.html", "/onboarding.html"),
    C("13 GET /commit-flow", "/commit-flow"),
    C("13 GET /commit-flow/", "/commit-flow/"),
    C("14 GET /wayfinder-flow", "/wayfinder-flow"),
    C("14 GET /wayfinder-flow/", "/wayfinder-flow/"),
    C("15 GET /issue-flow", "/issue-flow"),
    C("15 GET /issue-flow/", "/issue-flow/"),
    C("16 GET /gate-flow", "/gate-flow"),
    C("16 GET /gate-flow/", "/gate-flow/"),
    # 17~19 리뷰 (O1)
    C("17 GET /reviews", "/reviews", query="project=P&view=all&page=2"),
    C("17 GET /reviews/", "/reviews/"),
    C("17 /reviews raise", "/reviews", scen={"fixes_page.page": "Exception"}),
    C("18 GET /reviews/candidates", "/reviews/candidates", query="project=P"),
    C("18 GET /reviews/candidates/ (O1)", "/reviews/candidates/"),
    C("19 GET /reviews/R12", "/reviews/R12", query="project=P"),
    C("19 GET /reviews/R12/", "/reviews/R12/"),
    C("19 GET /reviews/a%2Fb", "/reviews/a%2Fb"),
    # 20~21
    C("20 GET /health-check", "/health-check", query="project=P"),
    C("20 GET /health-check/", "/health-check/"),
    C("21 GET /cluster", "/cluster"),
    C("21 GET /cluster/", "/cluster/"),
    C("21 GET /cluster.html", "/cluster.html"),
    # 22~28 온톨로지 API
    C("22 GET /api/v1/ontology/domains", "/api/v1/ontology/domains"),
    C("23 GET /api/v1/ontology/domain/d1", "/api/v1/ontology/domain/d%201"),
    C("23 domain none", "/api/v1/ontology/domain/d1", scen={"routes.api_domain": "none"}),
    C("24 GET /api/v1/ontology/object/d1/o1", "/api/v1/ontology/object/d1/o1"),
    C("24 object none", "/api/v1/ontology/object/d1/o1", scen={"routes.api_object": "none"}),
    C("25 GET /api/v1/ontology/action/d1/a1", "/api/v1/ontology/action/d1/a1"),
    C("25 action none", "/api/v1/ontology/action/d1/a1", scen={"routes.api_action": "none"}),
    C("26 GET /api/v1/ontology/history/h1", "/api/v1/ontology/history/h1"),
    C("26 history limit 7", "/api/v1/ontology/history/h1", query="limit=7"),
    C("26 history limit x", "/api/v1/ontology/history/h1", query="limit=x"),
    C("27 GET /api/v1/ontology/tasks", "/api/v1/ontology/tasks"),
    C("28 GET /api/v1/ontology/task/t1", "/api/v1/ontology/task/t1"),
    C("28 task none", "/api/v1/ontology/task/t%201", scen={"routes.api_task": "none"}),
    # 29~32
    C("29 GET /api/v1/health", "/api/v1/health"),
    C("29 /api/v1/health raise", "/api/v1/health", scen={"routes.api_health": "Exception"}),
    C("30 GET /api/v1/index/status", "/api/v1/index/status"),
    C("31 GET /api/v1/tags", "/api/v1/tags"),
    C("32 GET /api/v1/context/doc", "/api/v1/context/doc", query="file=master/a.md"),
    # 33 READ_POST
    C("33 POST combined n_results", "/api/v1/search/combined", "POST",
      body=b'{"query": "q", "n_results": 7}'),
    C("33 POST combined n", "/api/v1/search/combined", "POST", body=b'{"query": "q", "n": 3}'),
    C("33 POST combined query string", "/api/v1/search/combined", "POST", query="query=qs&n=4"),
    C("33 POST combined q alias", "/api/v1/search/vector", "POST", query="q=alias&n_results=9"),
    C("33 POST combined broken json", "/api/v1/search/combined", "POST", body=b"{broken"),
    C("33 POST combined blank query", "/api/v1/search/combined", "POST", body=b'{"query": " ", "n_results": 48}'),
    C("33 POST combined bad n", "/api/v1/search/combined", "POST", body=b'{"query": "q", "n_results": "x"}'),
    C("33 POST combined tag mismatch", "/api/v1/search/combined", "POST",
      body=b'{"query": "q", "project": "Other"}'),
    C("33 POST combined tag match", "/api/v1/search/combined", "POST",
      body=b'{"query": "q", "project": "AXCluster"}'),
    C("33 POST combined trace", "/api/v1/search/combined", "POST",
      body=b'{"query": "q", "task_type": "t", "request_id": "r", "caller": 5, "session_id": "s"}'),
    C("33 GET search/vector", "/api/v1/search/vector", query="query=g"),
    # 34~35 게시판
    C("34 GET /api/v1/domains", "/api/v1/domains"),
    C("35 GET /api/v1/domains/d1", "/api/v1/domains/d1"),
    C("35 GET /api/v1/domains/d1/extra", "/api/v1/domains/d1/extra"),
    C("35 domains none", "/api/v1/domains/d1", scen={"board.get_board_domain": "none"}),
    C("35 domains BoardError", "/api/v1/domains/..", scen={"board.get_board_domain": "BoardError"}),
    # S3
    C("S3 GET /api/v1/nope", "/api/v1/nope"),
    C("S3 GET /nope", "/nope"),
]


def run_case(case):
    """요청 하나를 대역 아래에서 돌려 비교값을 낸다."""
    rec = Recorder()
    rec.scenario = case["scen"]
    web = app.WebUI(_paths_fail if case["fail"] else _paths_ok)
    scope = {"type": case["kind"], "method": case["method"], "path": case["path"],
             "query_string": case["query"].encode("utf-8"), "headers": []}
    out = {"start": None, "body": b""}
    sent = {"done": False}

    async def receive():
        if sent["done"]:
            return {"type": "http.disconnect"}
        sent["done"] = True
        return {"type": "http.request", "body": case["body"], "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["start"] = msg
        elif msg["type"] == "http.response.body":
            out["body"] += msg.get("body", b"")

    patches = rec.patches()
    for p in patches:
        p.start()
    raised = None
    try:
        asyncio.run(web(scope, receive, send))
    except Exception as e:                                   # noqa: BLE001 — 현 동작(전파)을 기록한다
        raised = type(e).__name__
    finally:
        for p in reversed(patches):
            p.stop()
    start = out["start"] or {}
    return {
        "status": start.get("status"),
        "headers": [[k.decode("latin-1"), v.decode("latin-1")] for k, v in start.get("headers", [])],
        "body_sha256": hashlib.sha256(out["body"]).hexdigest(),
        "calls": rec.calls,
        "raised": raised,
    }


def build():
    return {case["name"]: run_case(case) for case in CASES}


def stub_targets_in_app():
    """app.py 가 쓰는 처리 함수(모듈.속성 · app 도우미) 이름 — 대역 목록과 대조한다."""
    tree = ast.parse((REPO / "master" / "webui" / "app.py").read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in MODULES):
            if (node.value.id, node.attr) not in NOT_STUBBED:
                found.add(node.value.id + "." + node.attr)
        if isinstance(node, ast.Name) and node.id in APP_HELPERS:
            found.add("app." + node.id)
    return found


class RouteBaselineTests(unittest.TestCase):
    """기준선과 같은지 — 요청마다 하나의 검사."""

    @classmethod
    def setUpClass(cls):
        cls.baseline = json.loads(BASELINE.read_text(encoding="utf-8"))["cases"]

    def test_case_names_match_baseline(self):
        names = [case["name"] for case in CASES]
        self.assertEqual(len(names), len(set(names)), "요청 이름이 겹친다")
        self.assertEqual(sorted(names), sorted(self.baseline), "요청 목록과 기준선 목록이 다르다")

    def test_stubs_cover_app(self):
        missing = stub_targets_in_app() - set(SHAPES)
        self.assertFalse(missing, "대역이 없는 처리 함수: " + ", ".join(sorted(missing)))


def _make(case):
    def test(self):
        got = run_case(case)
        want = self.baseline.get(case["name"])
        self.assertIsNotNone(want, "기준선에 없는 요청: " + case["name"])
        diff = [key for key in ("status", "headers", "body_sha256", "calls", "raised")
                if got[key] != want[key]]
        self.assertFalse(diff, "기준선과 다름 — " + case["name"] + " · " + ", ".join(diff))
    return test


for _i, _case in enumerate(CASES):
    setattr(RouteBaselineTests, "test_route_%03d" % _i, _make(_case))


if __name__ == "__main__":
    if "--write-baseline" in sys.argv:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        data = {"note": "#1312 — WebUI.__call__ 라우팅 기준선. 재생성은 사람 승인 뒤에만.",
                "app_sha256": hashlib.sha256((REPO / "master" / "webui" / "app.py").read_bytes()).hexdigest(),
                "cases": build()}
        BASELINE.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                            encoding="utf-8")
        print("기준선 기록 — 요청 %d건 → %s" % (len(data["cases"]), BASELINE.relative_to(REPO)))
        sys.exit(0)
    unittest.main()
