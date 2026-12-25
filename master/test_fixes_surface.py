"""리뷰·플랜 수정 워크플로우의 표면 (`#629`·`#630`) — 토큰 · 공개 화면 · 클라 도구 · `.33` 흐름.

검증하는 것:

    ① 스코프 — 요청자만 `/fixes` 를 연다 (토큰 없음 401 · 워커 403) · `/api/v1` 밖이다
    ② 8103 — `/reviews` 는 공개 접두에 있고 `/fixes` 는 없다 · 태그 정책이 선언돼 있다
    ③ [중요] 공개 목록에 본문·지적 설명·소스 경로가 없다 · 작성자 이름은 이스케이프된다
       · 상세(`/reviews/R12`)는 **LAN 공개**(사용자 결정 2026-09-16)라 본문이 실린다 —
         [중요] 대신 본문의 태그는 전부 이스케이프한다 · 번호·요청 문구를 복사할 수 있다
    ④ 클라 도구 — 경로·인코딩·상태 검증 · 결정 도구 금지어에 걸리지 않는다
    ⑤ fix_flow 대조 — **실제 git 저장소**에서 단서 넷(unchanged·line_present·line_missing·gone)
       · [중요] fetch 가 실패하면 낡은 main 으로 대조하지 않고 멈춘다
    ⑥ fix_flow prepare — [중요] **깨끗하면 사람 체크아웃 그 자리**(`#660`) · 더러우면 **거절**
       · `--mode worktree` 는 사람의 미커밋 작업을 그대로 둔다 · 재사용은 리셋하지 않는다
       · `release` 가 브랜치 점유를 풀어 사람이 자기 폴더에서 연다
    ⑦ 배달 — 스킬·payload 가 요청자에게 가고 fix_flow 는 stdlib 만 쓴다

`.venv/bin/python master/test_fixes_surface.py`
"""
from __future__ import annotations

import ast
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.auth import BearerAuthMiddleware, REQUESTER_SCOPE, WORKER_SCOPE   # noqa: E402
from master.context_synth import fix_index as FX                             # noqa: E402
from master.test_fix_index import SECRET_DESC, SECRET_PATH, make_root, review_text   # noqa: E402
from client.runtime import client_mcp as M                                    # noqa: E402
from client.runtime import fix_flow as FF                                     # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


# ── ① 스코프 ────────────────────────────────────────────────────────────────

def _status(method: str, path: str, token) -> int:
    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})
    app = BearerAuthMiddleware(inner, "admin-token-xxxxxxxx",
                               scoped=(("requester-token-xx", REQUESTER_SCOPE),
                                       ("worker-token-xxxxx", WORKER_SCOPE)))
    out = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(ev):
        out.append(ev)
    headers = [] if token is None else [(b"authorization", f"Bearer {token}".encode())]
    asyncio.run(app({"type": "http", "method": method, "path": path, "headers": headers},
                    receive, send))
    return out[0]["status"]


def test_scope():
    rq, wk = "requester-token-xx", "worker-token-xxxxx"
    check("① 요청자 GET /fixes 200", _status("GET", "/fixes", rq) == 200)
    check("① 요청자 GET /fixes/R12 200", _status("GET", "/fixes/R12", rq) == 200)
    check("① 요청자 POST /fixes/R12-3/status 200", _status("POST", "/fixes/R12-3/status", rq) == 200)
    check("① 요청자라도 다른 쓰기 경로는 403", _status("POST", "/fixes/R12-3/delete", rq) == 403)
    check("① #967 요청자 POST /fixes/candidates/dismiss 200",
          _status("POST", "/fixes/candidates/dismiss", rq) == 200)
    check("① #967 [중요] 일괄 기각 하위 경로는 403 (정확 일치)",
          _status("POST", "/fixes/candidates/dismiss/x", rq) == 403)
    check("① #967 [중요] 워커는 일괄 기각 403", _status("POST", "/fixes/candidates/dismiss", wk) == 403)
    check("① #1177 요청자 POST /fixes/review-tickets 200",
          _status("POST", "/fixes/review-tickets", rq) == 200)
    check("① #1177 [중요] 리뷰 대응 일감 하위 경로는 403 (정확 일치)",
          _status("POST", "/fixes/review-tickets/x", rq) == 403)
    check("① #1177 [중요] 워커는 리뷰 대응 일감 403", _status("POST", "/fixes/review-tickets", wk) == 403)
    check("① #1177 무토큰은 리뷰 대응 일감 401", _status("POST", "/fixes/review-tickets", None) == 401)
    check("① [중요] 워커는 403", _status("GET", "/fixes", wk) == 403)
    check("① [중요] 토큰 없으면 401", _status("GET", "/fixes", None) == 401)
    check("① [중요] `/api/v1` 아래가 아니다 (8103 무인증 접두 회피)",
          not any(r[1].startswith("/api/v1/fixes") for r in REQUESTER_SCOPE))


# ── ② 8103 공개 접두 · 태그 정책 ────────────────────────────────────────────

def test_public_prefix_and_policy():
    from master.webui.app import PREFIXES
    from master.task_queue import tagging
    check("② /reviews 는 8103 공개 화면이다", "/reviews" in PREFIXES, str(PREFIXES))
    check("② [중요] /fixes 는 8103 공개 접두에 없다", not any(p.startswith("/fixes") for p in PREFIXES))
    for key in ("GET /fixes", "GET /fixes/{serial}", "POST /fixes/{item}/status",
                "POST /fixes/candidates/dismiss", "POST /fixes/review-tickets",
                "POST /fixes/{serial}/structure"):
        check(f"② 태그 정책 선언: {key}", tagging.POLICY.get(key) == tagging.MOUNT,
              str(tagging.POLICY.get(key)))
    # `#1223` — 라우트는 server.py 와 도메인 모듈(routes_*.py 의 register(app, ctx))에 선언된다
    pkg = Path(__file__).parent / "task_queue"
    src = "".join(p.read_text(encoding="utf-8")
                  for p in (pkg / "server.py", *sorted(pkg.glob("routes_*.py"))))
    for deco in ('@app.get("/fixes")', '@app.get("/fixes/{serial}")',
                 '@app.post("/fixes/{item}/status")', '@app.post("/fixes/candidates/dismiss")',
                 '@app.post("/fixes/review-tickets")', '@app.post("/fixes/{serial}/structure")'):
        check(f"② 서버 라우트가 정책 키와 같은 글자다: {deco}", deco in src)


def test_nav_links_everywhere():
    """② [중요] 입구가 `/cluster` 한 곳뿐이라 사용자가 못 찾았다 (2026-09-16) — 모든 화면에서 간다.

    2026-10-04 (사용자 결정 「a-1」) — 화면마다 끼우던 링크 버튼을 걷고 **공용 좌측 목록**
    (`nav.py`) 하나로 모았다. 그래서 리뷰·플랜 입구는 목록의 한 항목이다.
    """
    from master.webui import onboarding, routes
    check("② 첫 화면(/) 메뉴에 리뷰·플랜", b'href="/reviews"' in routes.context_server_html())
    for name in ("index.html", "domain.html", "task.html"):
        body = routes.inject_cluster_link(routes.page(name))
        check(f"② 온톨로지 {name} 메뉴에 리뷰·플랜", b'href="/reviews"' in body)
        check(f"② 온톨로지 {name} 은 공용 좌측 목록이다",
              b'<nav class="side">' in body and body.count(b'class="item on"') == 1
              and b'class="item on" href="/ontology"' in body)
    check("② 온보딩 메뉴에 리뷰·플랜", b'href="/reviews"' in onboarding.page())
    ctx = routes.context_server_html()
    check("② [중요] 첫 화면의 옛 주입 버튼(온보딩 →·리뷰·플랜 →)은 걷혔다",
          "온보딩 →".encode() not in ctx and "리뷰·플랜 →".encode() not in ctx)


# ── ③ 공개 화면 ─────────────────────────────────────────────────────────────

class FakeRegistry:
    def __init__(self, dirs: dict, active: str):
        self._dirs = dirs
        self.active = active

    @property
    def names(self):
        return list(self._dirs)

    def dir_of(self, name):
        return self._dirs[name]


def test_public_page_has_no_body():
    from master.webui import fixes_page
    root = make_root()
    FX.set_status(root, "R1-1", "applied", branch="fix/R1")
    reg = FakeRegistry({"NS": root, "ModularStage": root}, "NS")
    st, text = fixes_page.render("", registry=reg)
    check("③ 200", st == 200, text[:200])
    check("③ [중요] 지적 설명이 화면에 없다", SECRET_DESC not in text)
    check("③ [중요] 소스 경로가 화면에 없다", SECRET_PATH not in text)
    check("③ 번호가 보인다", "R1" in text and "P1" in text)
    check("③ 결정 상태 칩이 보인다", "적용됨 1" in text and "미결 2" in text, text[-1500:])
    check("③ 프로젝트 탭이 있다", "/reviews?project=ModularStage" in text)
    # #1270 — stale 은 결론 아님: 취소선 없이 「대조 대기」, 상단 통계에 따로 센다
    FX.set_status(root, "R1-2", "stale", note="지금 main 에 해당 없음")
    st, text = fixes_page.render("", registry=reg)
    css = [ln for ln in text.splitlines() if ".chip.stale" in ln]
    check("③ #1270 stale 칩에 취소선이 없다", css and all("line-through" not in ln for ln in css), str(css))
    check("③ #1270 stale 칩 라벨 「대조 대기 1」", "대조 대기 1" in text, text[-1500:])
    check("③ #1270 상단 통계 「대조 대기」 N",
          "<b>1</b><span>대조 대기</span>" in text, text[:3000])
    # #1271 — 목록 칸은 미결(open+stale) 심각도, 전체 수는 칸 제목 · 상세 상단은 「높음 N (미결 M)」
    high_open = [it["id"] for it in FX.get_doc(root, "R1")["items_detail"]
                 if it["severity"] == "high" and (it.get("status") or {}).get("state", "open") == "open"]
    FX.set_status(root, high_open[0], "dismissed", note="오탐")
    st, text = fixes_page.render("", registry=reg)
    r1 = next(d for d in FX.list_docs(root)["docs"] if d["serial"] == "R1")
    sbs = r1.get("severity_by_state") or {}
    un_high = sum(int((sbs.get(k) or {}).get("high") or 0) for k in ("open", "stale"))
    tot_high = r1["severity"]["high"]
    check("③ #1271 대역 전제: 결론 난 high 가 있다", un_high < tot_high, str(r1))
    check("③ #1271 목록 high 칸 = 미결 수 · 칸 제목 = 전체",
          f'<td class="num sev-high" title="전체 {tot_high}">{un_high}</td>' in text
          or (un_high == 0 and f'<td class="num zero" title="전체 {tot_high}">0</td>' in text), text[-2500:])
    st, det = fixes_page.render_detail("R1", "NS", registry=reg)
    check("③ #1271 상세 상단 「높음 (미결 M)」", f"높음 (미결 {un_high})" in det, det[:3000])

    evil = [{"serial": "R9", "kind": "review", "author": "<script>x</script>", "created": "",
             "commit": "", "files": 0, "items": 0, "severity": {}, "states": {}}]
    st, text = fixes_page.render("NS", registry=reg, list_docs=lambda r: {"docs": evil}, view="all")   # #1276 결론만 → 전체 보기
    check("③ [중요] 작성자 이름을 이스케이프한다", "<script>x</script>" not in text
          and "&lt;script&gt;" in text)

    def boom(r):
        raise OSError(f"{root}/fixes/index.json 권한 없음")
    st, text = fixes_page.render("NS", registry=reg, list_docs=boom)
    check("③ [중요] 실패해도 예외 문자열(절대 경로)을 싣지 않는다",
          st == 500 and str(root) not in text, text[-300:])
    shutil.rmtree(root)


def test_detail_page_and_copy():
    """③ 게시판 상세 — 번호를 누르면 뜨고, 번호·요청 문구를 복사해 .33 에 붙여넣는다 (사용자 2026-09-16)."""
    from master.webui import fixes_page
    root = make_root()
    FX.set_status(root, "R1-1", "applied", branch="fix/R1", commit="c" * 40, by="ax-fix", note="널 가드")
    reg = FakeRegistry({"NS": root}, "NS")

    st, lst = fixes_page.render("", registry=reg)
    check("③ 목록 번호가 상세로 링크된다", 'href="/reviews/R1?project=NS"' in lst, lst[-2000:])
    check("③ 목록 [복사]는 요청 문구", 'data-copy="R1 검토해볼까?"' in lst)
    check("③ [중요] http(비보안 문맥)에서도 복사되게 execCommand 폴백", "execCommand('copy')" in lst)
    check("③ 목록에는 여전히 지적 설명이 없다", SECRET_DESC not in lst)
    for label, text in (("목록", lst),):
        check(f"③ {label}은 공용 좌측 목록 — /reviews 하나만 켜진다",
              '<nav class="side">' in text and text.count('class="item on"') == 1
              and 'class="item on" href="/reviews"' in text and 'href="/usage"' in text)
        check(f"③ {label}에 옛 `.nav` 줄이 없다", 'class="nav"' not in text)

    st, det = fixes_page.render_detail("r1", "NS", registry=reg)
    check("③ 상세 200 (번호 대소문자 무관)", st == 200, det[:300])
    check("③ 상세도 공용 좌측 목록 — /reviews 가 켜진다",
          '<nav class="side">' in det and det.count('class="item on"') == 1
          and 'class="item on" href="/reviews"' in det and 'href="/usage"' in det)
    check("③ 상세 복사 상자 — 요청 문구·번호",
          'data-copy="R1 검토해볼까?"' in det and 'data-copy="R1"' in det)
    check("③ 항목 번호도 복사", 'data-copy="R1-3"' in det)
    check("③ 상세에는 지적·경로·권장 수정이 실린다 (LAN 공개 결정)",
          SECRET_DESC in det and SECRET_PATH in det and "IsValid 추가" in det)
    check("③ 결정이 누구·브랜치·커밋·메모와 함께",
          "적용됨" in det and "fix/R1" in det and "c" * 12 in det and "널 가드" in det and "ax-fix" in det)
    check("③ 원문이 렌더링된다 (모듈 카드·소제목·표)",
          '<span class="mod-name">Source/NS/AI</span>' in det and '<h4 class="sub">' in det
          and '<table class="fx">' in det and "원문 전체" in det)
    check("③ 목록으로 돌아가는 링크", 'href="/reviews?project=NS"' in det)

    evil = root / "reviews" / "Simkung" / "2026-09-14_0000_eeeeeeee.md"
    evil.write_text(review_text("e" * 40, "Simkung").replace(SECRET_DESC, "<img src=x onerror=alert(1)>")
                    + "\n# <script>alert(1)</script>\n본문 `<b>코드</b>`\n", encoding="utf-8")
    FX.sweep(root)
    serial = FX.serial_for_commit(root, "e" * 40)
    st, det = fixes_page.render_detail(serial, "NS", registry=reg)
    check("③ [중요] 본문·항목의 태그를 이스케이프한다 (공개 상세)",
          st == 200 and "<script>alert(1)</script>" not in det and "<img src=x" not in det
          and "&lt;script&gt;" in det and "&lt;img src=x" in det, det[-800:])
    check("③ [중요] 인라인 코드 안의 태그도 이스케이프", "<code>&lt;b&gt;코드&lt;/b&gt;</code>" in det)

    st, det = fixes_page.render_detail("R99", "NS", registry=reg)
    check("③ 없는 번호는 404", st == 404 and "없는 번호" in det, det[-300:])
    st, det = fixes_page.render_detail("../etc", "NS", registry=reg)
    check("③ 형식이 아니면 404", st == 404)
    st, det = fixes_page.render_detail("P1", "NS", registry=reg)
    check("③ 플랜 상세 — 대상 파일·플랜 상태·복사",
          st == 200 and SECRET_PATH in det and "pending" in det and 'data-copy="P1 검토해볼까?"' in det,
          det[-800:])

    def boom(r, s):
        raise OSError(f"{root}/fixes/index.json 권한 없음")
    st, det = fixes_page.render_detail("R1", "NS", registry=reg, get_doc=boom)
    check("③ [중요] 상세 실패도 예외 문자열(절대 경로)을 싣지 않는다",
          st == 500 and str(root) not in det, det[-300:])

    import types
    from master.projects import config as PC
    from master.webui.app import WebUI
    orig = PC.Registry.load
    PC.Registry.load = classmethod(lambda cls, root_=None: reg)
    try:
        app = WebUI(lambda: types.SimpleNamespace(root=root, name="NS"))
        out = []

        async def rcv():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def snd(ev):
            out.append(ev)
        asyncio.run(app({"type": "http", "method": "GET", "path": "/reviews/R1",
                         "query_string": b"project=NS", "headers": []}, rcv, snd))
        text = b"".join(e.get("body", b"") for e in out[1:]).decode("utf-8")
        check("③ 실제 라우트 /reviews/R1 → 상세", out[0]["status"] == 200 and "R1 — 자동 리뷰" in text,
              str(out[0].get("status")))
        # #968 — /reviews/candidates 는 상세(번호) 라우트가 아니라 후보 화면이다
        out.clear()
        asyncio.run(app({"type": "http", "method": "GET", "path": "/reviews/candidates",
                         "query_string": b"project=NS", "headers": []}, rcv, snd))
        text = b"".join(e.get("body", b"") for e in out[1:]).decode("utf-8")
        check("③ #968 실제 라우트 /reviews/candidates → 후보 화면",
              out[0]["status"] == 200 and "기각 후보" in text and "결정 이력" in text, text[-800:])
        # #1276 — 목록 라우트가 view·page 쿼리를 넘긴다
        out.clear()
        asyncio.run(app({"type": "http", "method": "GET", "path": "/reviews",
                         "query_string": b"project=NS&view=all&page=1", "headers": []}, rcv, snd))
        text = b"".join(e.get("body", b"") for e in out[1:]).decode("utf-8")
        check("③ #1276 실제 라우트 /reviews?view=all → 전체 보기",
              # #1308 R932-1 — 전체 보기면 「미결만」이 링크이고 「전체」로 가는 링크는 없다(종전 단언은 항상 참)
              out[0]["status"] == 200 and "<b>전체 " in text
              and '<a href="/reviews?project=NS">미결만 ' in text and 'view=all">전체 ' not in text,
              text[-1500:])
        out.clear()
        asyncio.run(app({"type": "http", "method": "GET", "path": "/reviews",
                         "query_string": b"project=NS", "headers": []}, rcv, snd))
        text = b"".join(e.get("body", b"") for e in out[1:]).decode("utf-8")
        check("③ #1276 실제 라우트 /reviews 기본 → 미결만", out[0]["status"] == 200 and "<b>미결만 " in text,
              text[-1500:])
    finally:
        PC.Registry.load = orig
    shutil.rmtree(root)


def test_review_module_cards():
    """③ 리뷰 원문 — `### 모듈` 절마다 카드 · 소제목은 모듈 머리보다 작다 · 개수 · 이스케이프 (사용자 2026-10-05)."""
    import contextlib
    import io
    from master.webui import fixes_page as FP
    conv = "## 1. 변경분 코딩 컨벤션\n| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n"
    safe = "## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n|---|---|---|---|---|\n"
    body = ("# 자동 코드 리뷰 — 5223cfbf9b2b\n- 커밋: `5223cfbf9b2b`\n- 파일: 2개\n"
            "### master/client\n" + conv + "| master/client/__main__.py | 타입 힌팅 | 누락 | 750 | 낮음 |\n"
            + safe + "## 3. 영향 분석\n자유 서술.\n"
            "### master\n" + conv + safe + "## 3. 영향 분석\n없음.\n")
    out = FP.render_review(body, "R7")
    check("③ 모듈 둘 → 카드 둘", out.count('<section class="mod">') == 2, out)
    a = out.find('<span class="mod-name">master/client</span>')
    b = out.find('<span class="mod-name">master</span>')
    check("③ 카드 순서와 모듈 이름", 0 <= a < b, out)
    check("③ 첫 `###` 앞(제목·메타)은 카드 밖에서 종전대로",
          out.startswith("<h2>자동 코드 리뷰") and out.find("<ul>") < out.find('<section class="mod">'), out[:300])
    cards = out.split('<section class="mod">')[1:]
    check("③ 카드 안 `##` 은 <h4 class=\"sub\"> 소제목 — 모듈 머리보다 큰 h2/h3 가 없다",
          all('<h4 class="sub">1. 변경분 코딩 컨벤션</h4>' in c and "<h3>" not in c and "<h2>" not in c
              for c in cards), out)
    check("③ CSS — 소제목(.84rem)이 모듈 이름(1.08rem)보다 작다",
          ".doc .mod-name{" in FP._EXTRA and "font-size:1.08rem" in FP._EXTRA
          and ".doc .mod h4.sub{font-size:.84rem" in FP._EXTRA)
    check("③ 개수 — 컨벤션 1 · 안전성 0", "컨벤션 <b>1</b> · 안전성 <b>0</b>" in cards[0], cards[0][:300])
    check("③ 개수 — 빈 표 둘은 0 · 0", "컨벤션 <b>0</b> · 안전성 <b>0</b>" in cards[1], cards[1][:300])
    # `#815` ④ — 4절(골조 지시 이행) 표도 센다. 표가 없는 카드는 종전 출력 그대로다.
    from master.context_synth import review_gen as RG
    check("③ 4절 표지 칸이 review_gen 계약과 같다", FP._INTENT_CELL in RG._INTENT_HEADER, RG._INTENT_HEADER)
    intent = "## 4. 골조 지시 이행\n" + RG._INTENT_HEADER + "\n|---|---|---|---|---|\n"
    with_intent = FP.render_review(
        "### master/work\n" + conv + safe + "## 3. 영향 분석\n없음.\n" + intent
        + "| master/work/a.py | 목록을 정렬 | 정렬 없음 | 12 | 불이행 |\n"
        + "| master/work/a.py | dict 반환 | 골조와 동결이 다르다 | 30 | 골조 모순 |\n", "R10")
    check("③ 4절 행 수 — 지시 이행 2", "컨벤션 <b>0</b> · 안전성 <b>0</b> · 지시 이행 <b>2</b>" in with_intent,
          with_intent[:300])
    empty_intent = FP.render_review("### m\n" + conv + safe + intent, "R11")
    check("③ 4절 빈 표 — 지시 이행 0", "지시 이행 <b>0</b>" in empty_intent, empty_intent[:300])
    check("③ 4절이 없는 카드에는 지시 이행을 싣지 않는다", "지시 이행" not in cards[0] and "지시 이행" not in cards[1])
    bare = FP.render_review("### only\n자유 서술\n", "R8")
    check("③ 표가 없으면 개수를 싣지 않는다", "mod-count" not in bare, bare)
    evil = FP.render_review("### <script>alert(1)</script>\n" + conv, "R9")
    check("③ [중요] 모듈 이름의 태그를 이스케이프한다",
          "<script>" not in evil and '<span class="mod-name">&lt;script&gt;alert(1)&lt;/script&gt;</span>' in evil,
          evil)

    plain = "# 제목\n## 1. 절\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        got = FP.render_review(plain, "R10")
    check("③ `###` 없는 리뷰는 종전 렌더링 그대로", got == FP.render_markdown(plain) and "mod" not in got, got)
    check("③ 그 경우 로그 한 줄",
          err.getvalue().strip() == "[fix] 웹 상세 — 리뷰 원문에 모듈 절(###) 없음 R10", err.getvalue())

    check("③ render_markdown 기본값은 종전 제목 단계 (### → h4)",
          FP.render_markdown("### m\n## s\n") == "<h4>m</h4>\n<h3>s</h3>")

    root = make_root()
    reg = FakeRegistry({"NS": root}, "NS")
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        st, det = FP.render_detail("P1", "NS", registry=reg)
    check("③ 플랜 상세는 카드 없이 종전 렌더링", st == 200 and 'class="mod"' not in det
          and "<h3>원본 리뷰 지적</h3>" in det and "모듈 절" not in err.getvalue(), det[-600:])
    shutil.rmtree(root)


# ── ④ 클라 도구 ─────────────────────────────────────────────────────────────

def test_client_tools():
    calls = []

    def api(m, p, pl=None):
        calls.append((m, p, pl))
        return {"ok": True}
    M.dispatch_tool("list_fixes", {}, api=api)
    check("④ list_fixes → GET /fixes", calls[-1] == ("GET", "/fixes", None), str(calls[-1]))
    M.dispatch_tool("get_fix", {"serial": "R12"}, api=api)
    check("④ get_fix → GET /fixes/R12", calls[-1] == ("GET", "/fixes/R12", None), str(calls[-1]))
    M.dispatch_tool("update_fix_status", {"item": "R12-3", "state": "applied",
                                          "branch": "fix/R12", "note": ""}, api=api)
    check("④ update_fix_status → POST /fixes/R12-3/status (빈 값은 안 싣는다)",
          calls[-1] == ("POST", "/fixes/R12-3/status", {"state": "applied", "branch": "fix/R12"}),
          str(calls[-1]))
    for args in ({"item": "R12-3", "state": "done"}, {"item": "", "state": "applied"}):
        try:
            M.dispatch_tool("update_fix_status", args, api=api)
            check(f"④ 거절: {args}", False)
        except M.ClientError:
            check(f"④ 거절: {args}", True)
    try:
        M.dispatch_tool("get_fix", {"serial": " "}, api=api)
        check("④ 빈 번호 거절", False)
    except M.ClientError:
        check("④ 빈 번호 거절", True)
    M.dispatch_tool("dismiss_fix_candidates", {"items": ["R12-3", " P3 ", ""], "by": "사람"}, api=api)
    check("④ #967 dismiss_fix_candidates → POST /fixes/candidates/dismiss (빈 번호는 뺀다)",
          calls[-1] == ("POST", "/fixes/candidates/dismiss", {"items": ["R12-3", "P3"], "by": "사람"}),
          str(calls[-1]))
    M.dispatch_tool("dismiss_fix_candidates", {"items": "R1-1, R2-2"}, api=api)
    check("④ #967 문자열 목록도 받는다 · 사유는 싣지 않는다(서버가 판정 사유로 채운다)",
          calls[-1] == ("POST", "/fixes/candidates/dismiss", {"items": ["R1-1", "R2-2"]}), str(calls[-1]))
    try:
        M.dispatch_tool("dismiss_fix_candidates", {"items": []}, api=api)
        check("④ #967 빈 목록 거절", False)
    except M.ClientError:
        check("④ #967 빈 목록 거절", True)
    M.dispatch_tool("create_review_tickets", {"items": ["R12-3", " R12-4 ", ""]}, api=api)
    check("④ #1177 create_review_tickets 기본 → 미리보기(confirm 을 싣지 않는다)",
          calls[-1] == ("POST", "/fixes/review-tickets", {"items": ["R12-3", "R12-4"]}), str(calls[-1]))
    M.dispatch_tool("create_review_tickets", {"items": "R1-1, R2-2", "confirm": True, "by": "사람",
                                              "milestone": "마일스톤 9 - 버그/개선"}, api=api)
    check("④ #1177 불리언 true 만 생성으로 싣는다 · 문자열 목록 · #1183 milestone",
          calls[-1] == ("POST", "/fixes/review-tickets",
                        {"items": ["R1-1", "R2-2"], "milestone": "마일스톤 9 - 버그/개선", "confirm": True,
                         "by": "사람"}), str(calls[-1]))
    for bad in ({"items": []}, {"items": ["R1-1"], "confirm": "true"}, {"items": ["R1-1"], "confirm": 1},
                {"items": ["R1-1"], "confirm": True}, {"items": ["R1-1"], "confirm": True, "milestone": "  "}):
        n = len(calls)
        try:
            M.dispatch_tool("create_review_tickets", bad, api=api)
            check(f"④ #1177 거절: {bad}", False)
        except M.ClientError:
            check(f"④ #1177 거절: {bad} (요청 없음)", len(calls) == n)
    M.dispatch_tool("list_fixes", {"issue": "#1177", "serial": "R1, R2", "since": "2026-12-01",
                                   "until": "", "open_only": True}, api=api)
    check("④ #1180 list_fixes 필터 → 쿼리(빈 값은 안 싣는다)",
          calls[-1] == ("GET", "/fixes?issue=1177&serial=R1%2C%20R2&since=2026-12-01&open_only=true", None),
          str(calls[-1]))
    M.dispatch_tool("list_fixes", {"author": "SimSeoWon,Simkung"}, api=api)
    check("④ #1181 list_fixes author → 쿼리", calls[-1] == ("GET", "/fixes?author=SimSeoWon%2CSimkung", None),
          str(calls[-1]))
    M.dispatch_tool("list_fixes", {"open_only": False, "issue": 0}, api=api)
    check("④ #1180 거짓·0 은 싣지 않는다 → 전체", calls[-1] == ("GET", "/fixes", None), str(calls[-1]))
    M.dispatch_tool("list_fixes", {"stale_only": True}, api=api)
    check("④ #1270 list_fixes stale_only → 쿼리", calls[-1] == ("GET", "/fixes?stale_only=true", None),
          str(calls[-1]))
    M.dispatch_tool("list_fixes", {"stale_only": False}, api=api)
    check("④ #1270 stale_only 거짓은 싣지 않는다", calls[-1] == ("GET", "/fixes", None), str(calls[-1]))
    spec = next(t for t in M.TOOLS if t["name"] == "list_fixes")
    check("④ #1270 스키마 stale_only(boolean)",
          spec["inputSchema"]["properties"].get("stale_only", {}).get("type") == "boolean", str(spec["inputSchema"]))
    M.dispatch_tool("list_fixes", {"priority": "P0,검증 대기"}, api=api)
    check("④ #1342 list_fixes priority → 쿼리(한글·공백 인코딩)",
          calls[-1] == ("GET", "/fixes?priority=P0%2C%EA%B2%80%EC%A6%9D%20%EB%8C%80%EA%B8%B0", None), str(calls[-1]))
    M.dispatch_tool("list_fixes", {"priority": "  "}, api=api)
    check("④ #1342 빈 priority 는 싣지 않는다", calls[-1] == ("GET", "/fixes", None), str(calls[-1]))
    check("④ #1342 스키마 priority(string) · 설명에 우선순위 값",
          spec["inputSchema"]["properties"].get("priority", {}).get("type") == "string"
          and "검증 대기" in spec["description"] and "미평가" in spec["description"], str(spec["inputSchema"]))
    gspec = next(t for t in M.TOOLS if t["name"] == "get_fix")
    check("④ #1342 get_fix 설명에 우선순위·평가", "우선순위" in gspec["description"] and "판단 근거" in gspec["description"])
    for bad in ({"issue": "abc"}, {"open_only": "yes"}, {"stale_only": "yes"}):
        n = len(calls)
        try:
            M.dispatch_tool("list_fixes", bad, api=api)
            check(f"④ #1180 거절: {bad}", False)
        except M.ClientError:
            check(f"④ #1180 거절: {bad} (요청 없음)", len(calls) == n)
    names = {t["name"] for t in M.TOOLS}
    fix_tools = ("list_fixes", "get_fix", "update_fix_status", "dismiss_fix_candidates", "create_review_tickets")
    check("④ 도구 셋이 등록돼 있다", set(fix_tools) <= names)
    for banned in ("decide", "patch", "merge", "reject", "finalize", "approve"):
        check(f"④ 결정 도구 금지어에 걸리지 않는다: {banned}",
              not any(banned in n for n in fix_tools))


# ── ⑤⑥ fix_flow — 실제 git ──────────────────────────────────────────────────

def _git(cwd, *a) -> str:
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo(tmp: Path) -> tuple:
    bare = tmp / "remote.git"
    work = tmp / "Game"
    _git(tmp, "init", "--bare", "-b", "main", str(bare))
    _git(tmp, "init", "-b", "main", str(work))
    _git(work, "config", "user.email", "t@t")
    _git(work, "config", "user.name", "t")
    # 🔴 [중요] **요청자 체크아웃과 같은 조건으로 만든다** — 온보딩이 `.ax/` 를 여기에 넣는다.
    #    이 한 줄이 없어서 `#662`(in-place 커밋이 **항상** 실패)가 테스트를 통과했다.
    (work / ".git" / "info" / "exclude").write_text("/.ax/\n", encoding="utf-8")
    src = work / "Source"
    src.mkdir()
    (src / "A.cpp").write_text("void A() {\n  auto* P = Get();\n  P->Run();\n}\n", encoding="utf-8")
    (src / "B.cpp").write_text("int B = 0;\nint C = 1;\n", encoding="utf-8")
    (src / "D.cpp").write_text("int D = 0;\n", encoding="utf-8")
    (src / "E.cpp").write_text("int E = 0;\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "reviewed")
    reviewed = _git(work, "rev-parse", "HEAD")
    (src / "A.cpp").write_text("// 머리\nvoid A() {\n  auto* P = Get();\n  P->Run();\n}\n",
                               encoding="utf-8")
    (src / "B.cpp").write_text("int B = 0;\nint C = 2;\n", encoding="utf-8")
    (src / "D.cpp").unlink()
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "later")
    _git(work, "remote", "add", "origin", str(bare))
    _git(work, "push", "-q", "origin", "main")
    return work, reviewed


def _doc(work: Path, commit: str) -> None:
    items = [{"id": "R1-1", "file": "Source/A.cpp", "line": "3", "severity": "high",
              "description": "null 역참조", "recommendation": "IsValid"},
             {"id": "R1-2", "file": "`Source/B.cpp`", "line": "2", "severity": "mid",
              "description": "C 값 | 파이프", "recommendation": ""},
             {"id": "R1-3", "file": "Source/D.cpp", "line": "1", "severity": "low",
              "description": "D", "recommendation": ""},
             {"id": "R1-4", "file": "Source/E.cpp", "line": "1", "severity": "low",
              "description": "E", "recommendation": ""}]
    d = FF.work_dir(work, "R1")
    (d / "doc.json").write_text(json.dumps({"ok": True, "serial": "R1", "kind": "review",
                                            "commit_full": commit, "items_detail": items},
                                           ensure_ascii=False), encoding="utf-8")


def test_flow_check_real_git():
    tmp = Path(tempfile.mkdtemp(prefix="fixflow-"))
    try:
        work, reviewed = _repo(tmp)
        _doc(work, reviewed)
        res = FF.cmd_check(work, "r1", fetch=True)
        hints = {r["id"]: r["hint"] for r in res["items"]}
        check("⑤ 줄이 밀렸지만 남아 있다 → line_present", hints.get("R1-1") == "line_present", str(hints))
        a = next(r for r in res["items"] if r["id"] == "R1-1")
        check("⑤ 지금 줄 번호를 찾는다 (3 → 4)", a.get("now_lines") == [4], str(a))
        check("⑤ 지적한 줄이 바뀌었다 → line_missing (백틱 경로도 푼다)",
              hints.get("R1-2") == "line_missing", str(hints))
        check("⑤ 파일이 지워졌다 → gone", hints.get("R1-3") == "gone", str(hints))
        check("⑤ 안 바뀌었다 → unchanged", hints.get("R1-4") == "unchanged", str(hints))
        check("⑤ 리뷰 커밋이 main 에 들어갔다", res.get("commit_in_main") is True, str(res))
        md = (work / ".ax" / "fixes" / "R1" / "check.md").read_text(encoding="utf-8")
        check("⑤ check.md 에 지적과 단서가 있다", "null 역참조" in md and "남아 있다" in md, md[:400])
        check("⑤ 표 칸의 파이프를 이스케이프한다", "C 값 \\| 파이프" in md, md)
        log = (work / ".ax" / "fixes" / "R1" / "flow.log").read_text(encoding="utf-8")
        check("⑤ 단계가 flow.log 에 남는다", "git fetch origin main rc=0" in log and "대조" in log, log)

        _git(work, "remote", "set-url", "origin", str(tmp / "없는원격.git"))
        try:
            FF.cmd_check(work, "R1", fetch=True)
            check("⑤ [중요] fetch 실패면 멈춘다", False)
        except FF.FlowError as e:
            check("⑤ [중요] fetch 실패면 멈춘다", "fetch" in str(e), str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_flow_prepare_inplace_is_the_default():
    """⑥ [중요] 깨끗한 체크아웃이면 **그 자리에** 붙인다 (`#660`, 사용자 결정 2026-09-22).

    종전 기본(옆 worktree)은 ⑴ 소스트리에 안 보이고 ⑵ git 이 같은 브랜치를 두 폴더에 못 붙여
    사람이 열 수도 없고 ⑶ Intermediate/Binaries 가 없어 증분 빌드도 못 하는 자리였다.
    """
    tmp = Path(tempfile.mkdtemp(prefix="fixinplace-"))
    try:
        work, _ = _repo(tmp)
        got = FF.cmd_prepare(work, "R1")
        check("⑥ [중요] 기본은 사람 체크아웃 그 자리",
              got["mode"] == "inplace" and Path(got["path"]) == work, str(got))
        check("⑥ 그 자리의 브랜치가 fix/R1",
              _git(work, "rev-parse", "--abbrev-ref", "HEAD") == "fix/R1")
        check("⑥ 돌아갈 곳을 말한다", got["previous_branch"] == "main", str(got))
        check("⑥ 옆에 worktree 를 만들지 않는다", not (tmp / "ax-fix-R1").exists())
        again = FF.cmd_prepare(work, "R1")
        check("⑥ 이미 그 브랜치면 재사용", again["reused"] is True, str(again))

        (work / "Source" / "A.cpp").write_text("void A() {\n  auto* P = Get();\n"
                                               "  if (P) P->Run();\n}\n", encoding="utf-8")
        d = FF.cmd_diff(work, "R1")
        check("⑥ 그 자리에서 diff 가 돈다", d["files"] == ["Source/A.cpp"], str(d))
        got = FF.cmd_commit(work, "R1", ["R1-1"], "그 자리 커밋")
        check("⑥ 그 자리에서 커밋된다", got["branch"] == "fix/R1" and got["commit"], str(got))

        rel = FF.cmd_release(work, "R1", to="main")
        check("⑥ release --to 가 체크아웃을 되돌린다",
              rel["branch"] == "main" and _git(work, "rev-parse", "--abbrev-ref", "HEAD") == "main",
              str(rel))
        check("⑥ [중요] 되돌려도 수정은 fix/R1 에 남는다",
              "R1-1" in _git(work, "log", "-1", "--format=%s", "fix/R1"))

        # 옆 worktree 가 그 브랜치를 물고 있으면 — git 제약을 **사유로** 말한다
        FF.cmd_prepare(work, "R2", mode="worktree")
        try:
            FF.cmd_prepare(work, "R2", mode="inplace")
            check("⑥ [중요] worktree 점유 중이면 거절하고 release 를 가리킨다", False)
        except FF.FlowError as e:
            check("⑥ [중요] worktree 점유 중이면 거절하고 release 를 가리킨다",
                  "점유" in str(e) and "release" in str(e), str(e))
        rel = FF.cmd_release(work, "R2")
        check("⑥ release 가 점유를 푼다",
              rel["removed"] and not (tmp / "ax-fix-R2").exists(), str(rel))
        got = FF.cmd_prepare(work, "R2", mode="inplace")
        check("⑥ 풀린 뒤에는 그 자리에서 열린다", got["mode"] == "inplace", str(got))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_flow_worktree_leaves_checkout_alone():
    """⑥ 사람이 고치던 중이면 — auto 는 **거절**하고, 명시한 worktree 만 옆으로 간다."""
    tmp = Path(tempfile.mkdtemp(prefix="fixwt-"))
    try:
        work, _ = _repo(tmp)
        (work / "Source" / "E.cpp").write_text("// 사람이 고치던 중\n", encoding="utf-8")
        head = _git(work, "rev-parse", "HEAD")
        try:
            FF.cmd_prepare(work, "R1")
            check("⑥ [중요] 더러운 체크아웃에는 붙지 않는다 — 몰래 옆으로 도망가지도 않는다", False)
        except FF.FlowError as e:
            check("⑥ [중요] 더러운 체크아웃에는 붙지 않는다 — 몰래 옆으로 도망가지도 않는다",
                  "worktree" in str(e) and "E.cpp" in str(e), str(e))
        check("⑥ 거절은 브랜치를 안 바꾼다",
              _git(work, "rev-parse", "--abbrev-ref", "HEAD") == "main")
        got = FF.cmd_prepare(work, "R1", mode="worktree")
        wt = Path(got["path"])
        check("⑥ 체크아웃 옆에 worktree", wt == (tmp / "ax-fix-R1").resolve() and wt.is_dir(), str(got))
        check("⑥ fix/R1 브랜치", _git(wt, "rev-parse", "--abbrev-ref", "HEAD") == "fix/R1")
        check("⑥ [중요] 사람 체크아웃의 브랜치·HEAD 그대로",
              _git(work, "rev-parse", "--abbrev-ref", "HEAD") == "main"
              and _git(work, "rev-parse", "HEAD") == head)
        check("⑥ [중요] 사람의 미커밋 변경 그대로",
              (work / "Source" / "E.cpp").read_text(encoding="utf-8") == "// 사람이 고치던 중\n")
        (wt / "Source" / "A.cpp").write_text("// 고침\n", encoding="utf-8")
        again = FF.cmd_prepare(work, "R1", mode="worktree")
        check("⑥ 두 번째는 재사용", again["reused"] is True, str(again))
        check("⑥ [중요] 재사용은 리셋하지 않는다",
              (wt / "Source" / "A.cpp").read_text(encoding="utf-8") == "// 고침\n")
        try:
            FF.cmd_release(work, "R1")
            check("⑥ [중요] 미커밋 worktree 는 지우지 않는다", False)
        except FF.FlowError as e:
            check("⑥ [중요] 미커밋 worktree 는 지우지 않는다", "커밋" in str(e), str(e))
        (tmp / "ax-fix-R2").mkdir()
        try:
            FF.cmd_prepare(work, "R2", mode="worktree")
            check("⑥ worktree 아닌 디렉토리는 덮지 않는다", False)
        except FF.FlowError:
            check("⑥ worktree 아닌 디렉토리는 덮지 않는다", True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_flow_diff_and_commit():
    """⑤ 확인·커밋 — 결과를 로그와 파일로 남기고, fix 브랜치에만 커밋한다 (2026-09-16 로그 점검)."""
    tmp = Path(tempfile.mkdtemp(prefix="fixcommit-"))
    try:
        work, _ = _repo(tmp)
        head = _git(work, "rev-parse", "HEAD")
        try:
            FF.cmd_diff(work, "R1")
            check("⑤ worktree 없으면 diff 거절", False)
        except FF.FlowError:
            check("⑤ worktree 없으면 diff 거절", True)
        wt = Path(FF.cmd_prepare(work, "R1", mode="worktree")["path"])
        try:
            FF.cmd_commit(work, "R1", ["R1-1"], "x")
            check("⑤ 변경이 없으면 커밋 거절", False)
        except FF.FlowError:
            check("⑤ 변경이 없으면 커밋 거절", True)
        (wt / "Source" / "A.cpp").write_text("void A() {\n  auto* P = Get();\n  if (P) P->Run();\n}\n",
                                             encoding="utf-8")
        (wt / "Source" / "New.cpp").write_text("int N = 0;\n", encoding="utf-8")
        d = FF.cmd_diff(work, "R1")
        check("⑤ diff 가 수정·새 파일을 모두 본다",
              set(d["files"]) == {"Source/A.cpp", "Source/New.cpp"}, str(d))
        patch = (work / ".ax/fixes/R1/diff.patch").read_text(encoding="utf-8")
        check("⑤ diff.patch 에 실제 변경", "if (P) P->Run();" in patch, patch[:300])
        check("⑤ diff.patch 에 CRLF 가 없다",
              b"\r\n" not in (work / ".ax/fixes/R1/diff.patch").read_bytes())
        # [중요] 바로 위 한 줄은 **리눅스에서 늘 통과한다** — 번역은 윈도우에서만 일어난다.
        #        그래서 원천을 막는다: 텍스트 모드로 되돌리면 `#660` 이 그대로 재발한다.
        ff_src = Path(FF.__file__).read_text(encoding="utf-8")
        check("⑤ [중요] diff.patch 는 바이트로 쓴다 (#660 윈도우 CRLF 재발 방지)",
              'out.write_bytes(patch.encode("utf-8"))' in ff_src
              and "out.write_text" not in ff_src)
        for bad in ((["R2-1"], "다른 번호"), (["R1"], "행 번호")):
            try:
                FF.cmd_commit(work, "R1", bad[0], "x")
                check(f"⑤ 커밋 거절: {bad[1]}", False)
            except FF.FlowError as e:
                check(f"⑤ 커밋 거절: {bad[1]}", True)
        got = FF.cmd_commit(work, "r1", ["R1-1", "R1-1", "r1-3"], "널 가드\n둘째 줄")
        check("⑤ 항목은 중복 없이 정규화", got["items"] == ["R1-1", "R1-3"], str(got))
        check("⑤ fix/R1 에 커밋됐다", _git(wt, "rev-parse", "HEAD") == got["commit"]
              and _git(wt, "log", "-1", "--format=%s") == "fix(R1-1,R1-3): 널 가드",
              _git(wt, "log", "-1", "--format=%s"))
        check("⑤ [중요] 사람 체크아웃의 main 은 그대로", _git(work, "rev-parse", "HEAD") == head)
        log = (work / ".ax/fixes/R1/flow.log").read_text(encoding="utf-8")
        check("⑤ [중요] diff 요지가 flow.log 에 남는다", "diff — 파일 2개" in log, log)
        check("⑤ [중요] 커밋 해시·항목이 flow.log 에 남는다",
              f"커밋 {got['commit'][:12]} on fix/R1 · 항목 R1-1,R1-3" in log, log)
        _git(wt, "checkout", "-q", "-b", "other")
        (wt / "Source" / "E.cpp").write_text("int E = 9;\n", encoding="utf-8")
        try:
            FF.cmd_commit(work, "R1", ["R1-4"], "x")
            check("⑤ fix/R1 이 아니면 커밋 거절", False)
        except FF.FlowError as e:
            check("⑤ fix/R1 이 아니면 커밋 거절", "fix/R1" in str(e), str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_flow_diff_structure_1259():
    """#1259 — diff 가 갈래점..작업 트리 본문을 보내 structure.md 를 남긴다 · 실패해도 diff 는 그대로."""
    import io
    from contextlib import redirect_stdout
    tmp = Path(tempfile.mkdtemp(prefix="ax-1259-diff-"))
    old_mcp = FF._mcp
    calls = []

    class FakeMcp:
        def __init__(self, reply):
            self.reply = reply

        def tool_fix_structure(self, api, serial, base, files):
            calls.append((serial, base, dict(files)))
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
    try:
        work, _ = _repo(tmp)
        wt = Path(FF.cmd_prepare(work, "R1", mode="worktree")["path"])
        fork = _git(wt, "merge-base", "HEAD", "origin/main")
        (wt / "Source" / "B.cpp").write_text("int B = 1;\n", encoding="utf-8")
        _git(wt, "commit", "-qam", "커밋분")
        (wt / "Source" / "A.cpp").write_text("void A() {}\n", encoding="utf-8")
        (wt / "Source" / "N.cpp").write_text("int N = 0;\n", encoding="utf-8")
        (wt / "Source" / "Bin.cpp").write_bytes("int 가 = 0;\n".encode("cp949"))
        (wt / "Source" / "E.cpp").unlink()
        FF._mcp = lambda: FakeMcp({"ok": True, "summary": "구조 증감(LLM 0) a..b — 신규 0",
                                   "text": "구조 증감(LLM 0) a..b — 신규 0 · 기존 위반 1 · 확정 H 변경 0"})
        with redirect_stdout(io.StringIO()):
            d = FF.cmd_diff(work, "R1", api=lambda *a, **k: None)
        serial, base, files = calls[-1]
        check("⑤ #1259 base = 갈래점", (serial, base) == ("R1", fork), str((serial, base, fork)))
        check("⑤ #1259 커밋분+미커밋분+새 파일+삭제", files.get("Source/B.cpp") == "int B = 1;\n"
              and files.get("Source/A.cpp") == "void A() {}\n" and "Source/N.cpp" in files
              and "Source/E.cpp" in files and files["Source/E.cpp"] is None, str(sorted(files)))
        check("⑤ #1259 비UTF-8 은 안 보내고 수만", "Source/Bin.cpp" not in files and d["structure"]["skipped"] == 1,
              str(d["structure"]))
        check("⑤ #1259 .ax/ 는 보내지 않는다", not any(k.startswith(".ax/") for k in files), str(sorted(files)))
        sm = (work / ".ax/fixes/R1/structure.md").read_text(encoding="utf-8")
        check("⑤ #1259 structure.md", sm.startswith("구조 증감(LLM 0) a..b") and "UTF-8 이 아닌 파일 1개" in sm, sm)
        log = (work / ".ax/fixes/R1/flow.log").read_text(encoding="utf-8")
        check("⑤ #1259 flow.log 한 줄", "구조 증감(LLM 0) a..b" in log, log)
        for reply, want in ((RuntimeError("404 Not Found"), "구조 증감 생략 — 404 Not Found"),
                            (RuntimeError("404\n  Not   Found"), "구조 증감 생략 — 404 Not Found"),   # #1260
                            ({"ok": False}, "구조 증감 생략 — 응답 형식이 다르다")):
            FF._mcp = lambda r=reply: FakeMcp(r)
            with redirect_stdout(io.StringIO()):
                d = FF.cmd_diff(work, "R1", api=lambda *a, **k: None)
            check(f"⑤ #1259 실패에도 diff 성공 · {want[:24]}",
                  d["structure"]["text"].startswith(want) and (work / ".ax/fixes/R1/diff.patch").is_file()
                  and "Source/A.cpp" in d["files"], str(d["structure"]))
            check(f"⑤ #1260 생략 요약은 한 줄 · {want[:24]}", d["structure"]["summary"].startswith(want),
                  str(d["structure"]))
        FF._mcp = lambda: FakeMcp({"ok": True, "text": "x"})
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = FF.main(["diff", "R9"])
        check("⑤ #1259 CLI diff 의 적용 자리 거절은 종전대로 rc 1", rc == 1, buf.getvalue()[-200:])
    finally:
        FF._mcp = old_mcp
        shutil.rmtree(tmp, ignore_errors=True)


def test_flow_diff_1264():
    """#1264 — 한글 경로는 원래 이름으로 보내고, 변경 목록 git diff 가 실패하면 생략 한 줄(diff 는 성공)."""
    import io
    from contextlib import redirect_stdout
    tmp = Path(tempfile.mkdtemp(prefix="ax-1264-diff-"))
    old_mcp, old_git = FF._mcp, FF.git
    calls = []

    class FakeMcp:
        def tool_fix_structure(self, api, serial, base, files):
            calls.append(dict(files))
            return {"ok": True, "text": "구조 증감(LLM 0) a..b — 신규 0"}
    try:
        work, _ = _repo(tmp)
        wt = Path(FF.cmd_prepare(work, "R1", mode="worktree")["path"])
        (wt / "Source" / "한글.cpp").write_text("int H = 1;\n", encoding="utf-8")
        FF._mcp = lambda: FakeMcp()
        with redirect_stdout(io.StringIO()):
            d = FF.cmd_diff(work, "R1", api=lambda *a, **k: None)
        check("⑤ #1264 한글 경로 원래 이름으로 전송", calls[-1].get("Source/한글.cpp") == "int H = 1;\n"
              and d["structure"]["skipped"] == 0, str(sorted(calls[-1])) + str(d["structure"]))

        def failing_git(root, *args, **kw):
            if "--name-status" in args:
                return 128, ""
            return old_git(root, *args, **kw)
        FF.git = failing_git
        calls.clear()
        patch_file = work / ".ax/fixes/R1/diff.patch"
        patch_file.unlink()          # #1272 R889-1 — 첫 diff 가 남긴 파일로 헛통과하지 않게 지우고 다시 쓰는지 본다
        with redirect_stdout(io.StringIO()):
            d = FF.cmd_diff(work, "R1", api=lambda *a, **k: None)
        check("⑤ #1264 git diff 실패 → 생략 한 줄 · 서버 호출 0 · diff 성공",
              d["structure"]["ok"] is False and d["structure"]["summary"].startswith("구조 증감 생략 — 변경 목록")
              and calls == [] and patch_file.is_file(), str(d["structure"]))
    finally:
        FF._mcp, FF.git = old_mcp, old_git
        shutil.rmtree(tmp, ignore_errors=True)


def test_flow_check_health_paths_1264():
    """#1264 R650-1 — H 문서 target_file 을 쉼표로 나눈 경로도 정리해 지적 파일의 줄을 잇는다."""
    import io
    from contextlib import redirect_stdout
    tmp = Path(tempfile.mkdtemp(prefix="ax-1264-health-"))
    try:
        work, reviewed = _repo(tmp)
        d = FF.work_dir(work, "H7")
        (d / "doc.json").write_text(json.dumps({
            "ok": True, "serial": "H7", "kind": "health", "revision": reviewed,
            "target_file": "Source/A.cpp, `Source/B.cpp`",
            "items_detail": [{"file": "Source/B.cpp", "line": "2", "description": "x"}]}, ensure_ascii=False),
            encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            got = FF.cmd_check(work, "H7", fetch=False)
        rows = {r["file"]: r for r in got["items"]}
        check("⑨ #1264 H 쉼표 경로 정리", sorted(rows) == ["Source/A.cpp", "Source/B.cpp"], str(sorted(rows)))
        check("⑨ #1264 지적 파일에만 줄", rows.get("Source/B.cpp", {}).get("line") == 2
              and rows.get("Source/A.cpp", {}).get("line") is None, str(rows))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_client_fix_structure_tool():
    calls = []
    M.tool_fix_structure(lambda *a: calls.append(a) or {}, "H12", "abc", {"a.py": "x", "b.py": None})
    check("④ #1259 fix_structure → POST /fixes/H12/structure",
          calls[-1] == ("POST", "/fixes/H12/structure", {"base": "abc", "files": {"a.py": "x", "b.py": None}}),
          str(calls[-1]))
    for bad in (("", "abc"), ("R1", "")):
        try:
            M.tool_fix_structure(lambda *a: {}, bad[0], bad[1], {})
            check(f"④ #1259 빈 값 거절 {bad}", False)
        except M.ClientError:
            check(f"④ #1259 빈 값 거절 {bad}", True)


def test_flow_fetch_and_status_with_fake_api():
    tmp = Path(tempfile.mkdtemp(prefix="fixapi-"))
    try:
        calls = []

        def api(m, p, pl=None):
            calls.append((m, p, pl))
            if p.startswith("/fixes/R7") and m == "GET":
                return {"ok": True, "serial": "R7", "kind": "review", "items": 2, "body": "# 본문\n"}
            if p.endswith("/status"):
                return {"ok": pl.get("state") != "failed", "reason": "막힘"}
            return {"ok": False, "reason": "R8 는 없는 번호다"}
        FF.cmd_fetch(tmp, "R7-2", api=api)
        check("⑤ 내려받기는 문서 번호로 부른다", calls[-1][1] == "/fixes/R7", str(calls[-1]))
        check("⑤ doc.md 에 본문", (tmp / ".ax/fixes/R7/doc.md").read_text(encoding="utf-8") == "# 본문\n")
        try:
            FF.cmd_fetch(tmp, "R8", api=api)
            check("⑤ 거절은 FlowError", False)
        except FF.FlowError as e:
            check("⑤ 거절은 FlowError (사유 포함)", "없는 번호" in str(e), str(e))
        FF.cmd_status(tmp, "R7-2", "applied", branch="fix/R7", commit="abc", api=api)
        check("⑥ 상태 기록 경로", calls[-1][1] == "/fixes/R7-2/status"
              and calls[-1][2]["branch"] == "fix/R7", str(calls[-1]))
        for bad in (("R7-2", "done"), ("X1", "applied"), ("R7-2", "failed")):
            try:
                FF.cmd_status(tmp, *bad, api=api)
                check(f"⑥ 거절: {bad}", False)
            except FF.FlowError:
                check(f"⑥ 거절: {bad}", True)
        log = (tmp / ".ax/fixes/R7/flow.log").read_text(encoding="utf-8")
        check("⑥ 기록도 flow.log 에 남는다", "상태 R7-2 → applied · 기록됨" in log, log)
        FF.cmd_status(tmp, "R7-1", "stale", note="이미 고쳐짐", note_issue=1269, api=api)
        check("⑥ #1269 note_issue 를 실어 보낸다", calls[-1][2].get("note_issue") == 1269, str(calls[-1]))
        FF.cmd_status(tmp, "R7-1", "stale", note="이미 고쳐짐", api=api)
        check("⑥ #1269 note_issue 없으면 싣지 않는다", "note_issue" not in calls[-1][2], str(calls[-1]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ── ⑦ 배달 ──────────────────────────────────────────────────────────────────

def test_delivery():
    from master.client import bundle
    check("⑦ 요청자 스킬에 ax-fix", "ax-fix" in bundle.skills_for("requester"))
    check("⑦ 워커에는 가지 않는다", "ax-fix" not in bundle.skills_for("worker"))
    text = bundle.skill_text("ax-fix")
    check("⑦ SKILL.md 머리말", text.startswith("---\nname: ax-fix\n"), text[:80])
    check("⑦ SKILL.md 가 ax-review 와의 경계를 적는다", "ax-review" in text)
    check("⑦ 요청자 payload 에 fix_flow", "clientside/fix_flow.py" in bundle.payloads_for("requester"))
    check("⑦ 워커 payload 에는 없다", "clientside/fix_flow.py" not in bundle.payloads_for("worker"))
    tree = ast.parse(Path(FF.__file__).read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add((node.module or "").split(".")[0] if node.level == 0 else ".")
    allowed = {"__future__", "argparse", "json", "re", "subprocess", "sys", "datetime",
               "pathlib", "importlib"}
    check("⑦ [중요] fix_flow 는 stdlib 만 (스크립트 모드 · 클라에 pip 없음)",
          mods <= allowed, str(mods - allowed))


def test_dismiss_endpoint_live():
    """#967 — 실물 앱(인증 미들웨어 포함)에서 일괄 기각 엔드포인트의 거절 경로와 항목별 응답을 본다."""
    import os
    import tempfile
    from master.test_tagging import _live_queue
    tmp = Path(tempfile.mkdtemp(prefix="ax-967-"))
    old = os.environ.get("AX_PROJECTS_ROOT")
    try:
        proots = tmp / "projects"
        for n in ("AXCluster", "NS"):
            (proots / n).mkdir(parents=True)
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n- NS\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, wrk_t = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        r = "/fixes/candidates/dismiss"
        body = {"project": "AXCluster", "items": ["R1-1"]}
        check("⑧ #967 [중요] 워커 토큰 → 403",
              c.post(r, json=body, headers={"Authorization": f"Bearer {wrk_t}"}).status_code == 403)
        check("⑧ #967 무토큰 → 401", c.post(r, json=body).status_code == 401)
        j = c.post(r, json={"items": ["R1-1"]}, headers=H).json()
        check("⑧ #967 [중요] 태그 없음 → no_project_tag", j.get("status") == "no_project_tag", str(j)[:160])
        j = c.post(r, json={**body, "project": "NS"}, headers=H).json()
        check("⑧ #967 [중요] 비마운트 → not_mounted", j.get("status") == "not_mounted", str(j)[:160])
        j = c.post(r, json=body, headers=H).json()
        check("⑧ #967 후보 없는 트윈 — 항목별 거절(목록에 없음) · 합계",
              j.get("ok") is True and j.get("dismissed") == 0 and j.get("rejected") == 1
              and "목록에 없다" in j["results"][0]["reason"], str(j)[:200])
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_anti_patterns_notify_live_1261():
    """#1261 — 실물 앱: notify 가 tasks 폴더 감사 파일에 머리말+한 줄, 다음 호출은 한 줄만 더한다."""
    import os
    from master.task_queue.persistence import _tasks_dir
    from master.test_health_check import CONFIG
    from master.test_tagging import _live_queue
    tmp = Path(tempfile.mkdtemp(prefix="ax-1261-"))
    old = os.environ.get("AX_PROJECTS_ROOT")
    try:
        proots = tmp / "projects"
        (proots / "AXCluster").mkdir(parents=True)
        (proots / "AXCluster" / "config.yaml").write_text(CONFIG, encoding="utf-8")
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, master_t, _req_t, _wrk_t = _live_queue(tmp)
        _tasks_dir(tmp / "queue").mkdir(parents=True, exist_ok=True)   # 운영 큐에는 작업 폴더가 이미 있다
        H = {"Authorization": f"Bearer {master_t}"}
        body = {"project": "AXCluster", "work_id": "W1", "commit_sha": "abcdef123456",
                "titles": ["함정 A"], "summary": "요약"}
        j = c.post("/api/v1/anti_patterns/notify", json=body, headers=H).json()
        audit = _tasks_dir(tmp / "queue") / "_anti_patterns_audit.md"
        text = audit.read_text(encoding="utf-8") if audit.is_file() else ""
        check("⑩ #1261 첫 호출 → 감사 파일 머리말+한 줄",
              j.get("ok") is True and text.startswith("# Anti-Pattern Audit Log")
              and text.count("work=`W1`") == 1 and "entries=함정 A — 요약" in text, str(j) + text[-200:])
        c.post("/api/v1/anti_patterns/notify", json={**body, "work_id": "W2", "summary": ""}, headers=H)
        text2 = audit.read_text(encoding="utf-8") if audit.is_file() else ""
        check("⑩ #1261 두 번째 호출 → 머리말 없이 한 줄만 더한다",
              text2.startswith(text) and text2.count("# Anti-Pattern Audit Log") == 1
              and text2[len(text):].count("\n") == 1 and "work=`W2`" in text2, text2[-200:])
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_structure_endpoint_live():
    """#1259 — 실물 앱: 본문 묶음 → 구조 증감(LLM 0) · 거절 경로 · 미러 무변경 · 스코프."""
    import os
    from unittest.mock import patch
    from master import health_check as HC
    from master.test_health_check import CONFIG, branchy
    from master.test_tagging import _live_queue
    tmp = Path(tempfile.mkdtemp(prefix="ax-1259-"))
    old = os.environ.get("AX_PROJECTS_ROOT")

    def git(*a):
        return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                              text=True).stdout.strip()

    def no_llm(*a, **k):
        raise AssertionError("구조 증감은 모델을 부르면 안 된다")
    try:
        proots = tmp / "projects"
        for n in ("AXCluster", "NS"):
            (proots / n).mkdir(parents=True)
        (proots / "AXCluster" / "config.yaml").write_text(CONFIG, encoding="utf-8")
        repo = proots / "AXCluster" / "repo"
        (repo / "pkg").mkdir(parents=True)
        git("init", "-q", "-b", "main")
        git("config", "user.email", "t@t")
        git("config", "user.name", "t")
        (repo / "pkg/a.py").write_text(branchy(50), encoding="utf-8")
        (repo / "pkg/gone.py").write_text("def ok(x):\n    return x\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "c0")
        base = git("rev-parse", "HEAD")
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n- NS\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, wrk_t = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        r = "/fixes/R9/structure"
        body = {"project": "AXCluster", "base": base,
                "files": {"pkg/b.py": branchy(50), "pkg/a.py": branchy(50) + "# 주석\n", "pkg/gone.py": None}}
        check("⑨ #1259 [중요] 워커 토큰 → 403",
              c.post(r, json=body, headers={"Authorization": f"Bearer {wrk_t}"}).status_code == 403)
        check("⑨ #1259 무토큰 → 401", c.post(r, json=body).status_code == 401)
        before = (git("for-each-ref"), git("count-objects", "-v"))
        with patch.object(HC, "judge", no_llm), patch.object(HC, "default_callers", no_llm):
            j = c.post(r, json=body, headers=H).json()
            check("⑨ #1259 신규 1 · 기존 1 · 삭제 포함 3파일",
                  j.get("ok") is True and "신규 1 · 기존 위반 1" in j.get("summary", "")
                  and "pkg/b.py" in j.get("text", ""), str(j)[:300])
            check("⑨ #1259 없는 번호면 계획 칸만 비고 계산은 한다",
                  j.get("planned") == [] and "계획 대상을 읽지 못함" in j.get("text", ""), str(j)[:300])
            check("⑨ #1259 [중요] 미러 ref·객체 무변경", (git("for-each-ref"), git("count-objects", "-v")) == before)
            j = c.post(r, json={**body, "base": "0" * 40}, headers=H).json()
            check("⑨ #1259 base 없음 → ok:false 생략 한 줄",
                  j.get("ok") is False and j.get("text", "").startswith("구조 증감 생략 —") and "미러에 없다" in j["text"],
                  str(j)[:300])
            j = c.post(r, json={**body, "files": {"../x.py": "x"}}, headers=H).json()
            check("⑨ #1259 잘못된 경로 → ok:false", j.get("ok") is False and "상대 경로" in j.get("text", ""), str(j)[:300])
            j = c.post(r, json={**body, "project": "NS"}, headers=H).json()
            check("⑨ #1259 비마운트 → not_mounted · 생략 한 줄",
                  j.get("status") == "not_mounted" and j.get("text", "").startswith("구조 증감 생략"), str(j)[:200])
            check("⑨ #1259 모르는 키 → 422", c.post(r, json={**body, "x": 1}, headers=H).status_code == 422)
            from master import health_delta as HDL

            def multiline(*a, **k):
                raise RuntimeError("git 실패:\n  둘째 줄\r\n셋째   줄")
            with patch.object(HDL, "files_delta", multiline):
                j = c.post(r, json=body, headers=H).json()
            check("⑨ #1260 계산 예외 → 생략 한 줄(줄바꿈 정규화)",
                  j.get("ok") is False and j.get("text") == "구조 증감 생략 — RuntimeError: git 실패: 둘째 줄 셋째 줄"
                  and j.get("summary") == j.get("text"), str(j)[:300])

            def boom(*a, **k):
                raise ValueError("렌더 실패")
            for fn in ("render", "summary"):
                with patch.object(HC, "judge", no_llm), patch.object(HC, "default_callers", no_llm), \
                        patch.object(HDL, fn, boom):
                    resp = c.post(r, json=body, headers=H)
                j = resp.json() if resp.status_code == 200 else {}
                check(f"⑨ #1307 R875-1 {fn} 예외 → 200 + ok:false 생략 한 줄",
                      resp.status_code == 200 and j.get("ok") is False and j.get("status") == "structure_error"
                      and j.get("summary") == j.get("text") and "렌더 실패" in j.get("text", ""),
                      f"{resp.status_code} {resp.text[:200]}")
            j = c.post(r, json={**body, "project": "Elsewhere"}, headers=H).json()
            check("⑨ #1307 R875-2 not_mounted 에도 summary = text",
                  j.get("status") == "not_mounted" and j.get("summary") == j.get("text")
                  and j.get("summary", "").startswith("구조 증감 생략"), str(j)[:200])
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_structure_plan_files():
    """#1259 — 번호 문서의 대상 파일이 계획 칸이 된다(P·R·H 모양 모두)."""
    from master.task_queue.routes_fixes import _doc_files
    check("⑨ #1259 P target_file 쉼표", _doc_files({"target_file": "a.h, `b.cpp`"}) == ["a.h", "b.cpp"])
    check("⑨ #1259 R 항목 file", _doc_files({"items_detail": [{"file": "x.py"}, {"file": "x.py"}, {}]}) == ["x.py"])
    check("⑨ #1259 H path+target_file", _doc_files({"path": "k.h", "target_file": "k.h,k.cpp"}) == ["k.h", "k.cpp"])


def test_flow_config_root():
    """#1180 — fix_flow --config-root: 큐 호출은 설정 루트로 · 체크아웃과 갈리면 적용 단계 거절."""
    import io
    from contextlib import redirect_stdout
    seen = []

    class FakeMcp:
        def queue_api(self, root):
            seen.append(Path(root))
            return lambda *a, **k: {"ok": True, "docs": []}

        def tool_list_fixes(self, api, args):
            seen.append(("list", dict(args)))
            return api("GET", "/fixes")
    old_mcp, old_root = FF._mcp, FF.CONFIG_ROOT
    tmp = Path(tempfile.mkdtemp(prefix="ax-1180-cfg-"))
    try:
        FF._mcp = lambda: FakeMcp()
        FF.CONFIG_ROOT = tmp
        FF.cmd_list(Path.cwd(), filters={"issue": "1177", "open_only": True})
        n0 = len(seen)
        with redirect_stdout(io.StringIO()):
            FF.main(["--config-root", str(tmp), "list", "--author", "Simkung"])
        check("⑥ #1181 CLI list --author 가 도구로 간다",
              any(isinstance(x, tuple) and x[1].get("author") == "Simkung" for x in seen[n0:]), str(seen[n0:]))
        n1 = len(seen)
        try:
            with redirect_stdout(io.StringIO()):
                FF.main(["--config-root", str(tmp), "list", "--stale-only"])
        except SystemExit:
            pass
        check("⑥ #1270 CLI list --stale-only 가 도구로 간다",
              any(isinstance(x, tuple) and x[1].get("stale_only") is True for x in seen[n1:]), str(seen[n1:]))
        n2 = len(seen)
        try:
            with redirect_stdout(io.StringIO()):
                FF.main(["--config-root", str(tmp), "list", "--priority", "P0,검증 대기"])
        except SystemExit:
            pass
        check("⑥ #1342 CLI list --priority 가 도구로 간다",
              any(isinstance(x, tuple) and x[1].get("priority") == "P0,검증 대기" for x in seen[n2:]), str(seen[n2:]))
        check("⑥ #1180 큐 호출은 설정 루트로", seen and seen[0] == tmp, str(seen))
        check("⑥ #1180 list 필터가 도구로 간다", seen[1] == ("list", {"issue": "1177", "open_only": True}), str(seen))
        for name, fn in (("prepare", lambda: FF.cmd_prepare(Path.cwd(), "R1")),
                         ("commit", lambda: FF.cmd_commit(Path.cwd(), "R1", ["R1-1"])),
                         ("release", lambda: FF.cmd_release(Path.cwd(), "R1"))):
            try:
                fn()
                check(f"⑥ #1180 갈린 루트에서 {name} 거절", False)
            except FF.FlowError as e:
                check(f"⑥ #1180 갈린 루트에서 {name} 거절", "거절" in str(e) and "ax-plan" in str(e), str(e))
        FF.CONFIG_ROOT = None
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = FF.main(["--config-root", str(tmp), "prepare", "R1"])
        check("⑥ #1180 CLI --config-root prepare → rc 1 · 거절 문장", rc == 1 and "prepare 거절" in buf.getvalue(),
              buf.getvalue()[-300:])
    finally:
        FF._mcp, FF.CONFIG_ROOT = old_mcp, old_root
        shutil.rmtree(tmp, ignore_errors=True)


def test_fixes_filter_live():
    """#1180 — 실물 앱 GET /fixes 쿼리 필터: 형식 오류 거절 · 필터 회신 · 인자 없음은 filter 키 없음."""
    import os
    import tempfile
    from master.test_tagging import _live_queue
    tmp = Path(tempfile.mkdtemp(prefix="ax-1180-"))
    old = os.environ.get("AX_PROJECTS_ROOT")
    try:
        proots = tmp / "projects"
        (proots / "AXCluster").mkdir(parents=True)
        (proots / "AXCluster" / "reviews" / "SimSeoWon").mkdir(parents=True)
        from master.test_fix_index import review_text
        (proots / "AXCluster" / "reviews" / "SimSeoWon" / "2026-12-01_1000_aaaaaaaa.md").write_text(
            review_text("a" * 40, "SimSeoWon"), encoding="utf-8")
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, _w = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        j = c.get("/fixes", params={"project": "AXCluster"}, headers=H).json()
        check("⑪ #1180 인자 없음 — 전체 · filter 키 없음", j.get("ok") and "filter" not in j
              and [d["serial"] for d in j["docs"]] == ["R1"], str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "serial": "R1", "open_only": "true",
                                    "since": "2026-09-13", "until": "2026-09-13"}, headers=H).json()
        check("⑪ #1180 필터 회신 · 통과 문서", j.get("ok") and j.get("filter", {}).get("serial") == "R1"
              and j["filter"].get("open_only") is True and [d["serial"] for d in j["docs"]] == ["R1"], str(j)[:300])
        j = c.get("/fixes", params={"project": "AXCluster", "since": "2026-09-14"}, headers=H).json()
        check("⑪ #1180 기간 밖 → 빈 목록", j.get("ok") and j["docs"] == [], str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "since": "12/01"}, headers=H).json()
        check("⑪ #1180 날짜 형식 오류 → bad_filter", j.get("ok") is False and j.get("status") == "bad_filter",
              str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "author": "simseowon"}, headers=H).json()
        check("⑪ #1181 작성자 필터(대소문자 무시) · filter 회신",
              j.get("ok") and j.get("filter", {}).get("author") == "simseowon"
              and [d["serial"] for d in j["docs"]] == ["R1"], str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "author": "Simkung"}, headers=H).json()
        check("⑪ #1181 다른 작성자 → 빈 목록", j.get("ok") and j["docs"] == [], str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "author": " , "}, headers=H).json()
        check("⑪ #1181 이름 없는 작성자 → bad_filter", j.get("ok") is False and j.get("status") == "bad_filter",
              str(j)[:200])
        for bad in ({"issue": "abc"}, {"open_only": "maybe"}, {"stale_only": "maybe"}):
            resp = c.get("/fixes", params={"project": "AXCluster", **bad}, headers=H)
            j = resp.json() if resp.status_code == 200 else {}
            check(f"⑪ #1307 R701-3 잘못된 {bad} → 200 + bad_filter",
                  resp.status_code == 200 and j.get("ok") is False and j.get("status") == "bad_filter",
                  f"{resp.status_code} {resp.text[:200]}")
        j = c.get("/fixes", params={"project": "AXCluster", "issue": ""}, headers=H).json()
        check("⑪ #1307 빈 issue 는 필터 없음", j.get("ok") and "filter" not in j, str(j)[:200])
        for blank in (" ", ",", " , "):
            j = c.get("/fixes", params={"project": "AXCluster", "serial": blank, "since": " "}, headers=H).json()
            check(f"⑪ #1307 R701-4 공백·구분자만 든 serial {blank!r} → 필터·회신 없음",
                  j.get("ok") and "filter" not in j and [d["serial"] for d in j["docs"]] == ["R1"], str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "issue": 1}, headers=H).json()
        check("⑪ #1180 마감 추적 없는 일감 → 빈 목록", j.get("ok") and j["docs"] == [], str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "stale_only": "true"}, headers=H).json()
        check("⑪ #1270 stale 없음 → stale_only 빈 목록 · filter 회신",
              j.get("ok") and j["docs"] == [] and j.get("filter", {}).get("stale_only") is True, str(j)[:200])
        from master.context_synth import fix_index as FXl
        FXl.set_status(proots / "AXCluster", "R1-1", "stale", note="지금 main 에 해당 없음")
        for i in range(2, 3):
            FXl.set_status(proots / "AXCluster", f"R1-{i}", "dismissed", note="테스트")
        j = c.get("/fixes", params={"project": "AXCluster", "stale_only": "true"}, headers=H).json()
        check("⑪ #1270 stale_only → stale 있는 R1", j.get("ok") and [d["serial"] for d in j["docs"]] == ["R1"],
              str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "open_only": "true"}, headers=H).json()
        check("⑪ #1270 open_only — stale 남은 R1 은 미결", j.get("ok") and [d["serial"] for d in j["docs"]] == ["R1"],
              str(j)[:200])
        # `#1342` — 우선순위 필터·요약·상세(옛 5열 리뷰는 미평가)
        j = c.get("/fixes", params={"project": "AXCluster", "priority": " P0 , 미평가 "}, headers=H).json()
        check("⑪ #1342 priority 필터 회신(쉼표 정리) · 옛 리뷰는 미평가로 통과",
              j.get("ok") and j.get("filter", {}).get("priority") == "P0,미평가"
              and [d["serial"] for d in j["docs"]] == ["R1"] and j["docs"][0].get("priority") == {"미평가": 3},
              str(j)[:300])
        j = c.get("/fixes", params={"project": "AXCluster", "priority": "P0"}, headers=H).json()
        check("⑪ #1342 P0 없음 → 빈 목록", j.get("ok") and j["docs"] == [], str(j)[:200])
        j = c.get("/fixes", params={"project": "AXCluster", "priority": "미평가", "open_only": "true"}, headers=H).json()
        check("⑪ #1342 미결만 + 미평가 → stale 남은 R1", j.get("ok") and [d["serial"] for d in j["docs"]] == ["R1"],
              str(j)[:200])
        for bad in ("P9", "높음"):
            resp = c.get("/fixes", params={"project": "AXCluster", "priority": bad}, headers=H)
            j = resp.json() if resp.status_code == 200 else {}
            check(f"⑪ #1342 잘못된 priority {bad!r} → 200 + bad_filter",
                  resp.status_code == 200 and j.get("ok") is False and j.get("status") == "bad_filter",
                  f"{resp.status_code} {resp.text[:200]}")
        j = c.get("/fixes", params={"project": "AXCluster", "priority": " , "}, headers=H).json()
        check("⑪ #1342 구분자만 든 priority → 필터 없음", j.get("ok") and "filter" not in j, str(j)[:200])
        j = c.get("/fixes/R1", params={"project": "AXCluster"}, headers=H).json()
        items = j.get("items_detail") or []
        check("⑪ #1342 상세 항목에 우선순위·평가 키(옛 리뷰 미평가)",
              j.get("ok") and items and all(i.get("priority") == "미평가" for i in items)
              and set(items[0].get("assessment") or {}) >= {"basis", "severity", "likelihood", "impact",
                                                             "change_risk", "reason", "error", "mismatch"},
              str(items[:1])[:300])
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_review_tickets_endpoint_live():
    """#1177 — 실물 앱에서 리뷰 대응 일감 엔드포인트의 거절 경로·미리보기 기본·불리언 판정을 본다.

    [중요] 코어는 대역으로 바꿔 Redmine 에 닿지 않는다 — 엔드포인트가 넘기는 confirm 값만 본다.
    """
    import os
    import tempfile
    from unittest.mock import patch
    from master.context_synth import review_tickets as RT
    from master.test_tagging import _live_queue
    tmp = Path(tempfile.mkdtemp(prefix="ax-1177-"))
    old = os.environ.get("AX_PROJECTS_ROOT")
    seen, extra = [], []

    def fake(paths, items, *, confirm=False, by="", milestone="", subject="", issue=0):
        seen.append((paths.name, list(items), confirm, by, milestone))
        extra.append((subject, issue))
        return {"ok": True, "preview": not confirm, "redmine_project": "ax-cluster",
                "groups": [{"review": "R1", "items": list(items),
                            "status": "created" if confirm else "preview"}], "rejected": []}
    try:
        proots = tmp / "projects"
        for n in ("AXCluster", "NS"):
            (proots / n).mkdir(parents=True)
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n- NS\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, wrk_t = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        r = "/fixes/review-tickets"
        body = {"project": "AXCluster", "items": ["R1-1"]}
        with patch.object(RT, "create_review_tickets", fake):
            check("⑩ #1177 [중요] 워커 토큰 → 403",
                  c.post(r, json=body, headers={"Authorization": f"Bearer {wrk_t}"}).status_code == 403)
            check("⑩ #1177 무토큰 → 401", c.post(r, json=body).status_code == 401)
            j = c.post(r, json={"items": ["R1-1"]}, headers=H).json()
            check("⑩ #1177 [중요] 태그 없음 → no_project_tag", j.get("status") == "no_project_tag", str(j)[:160])
            j = c.post(r, json={**body, "project": "NS"}, headers=H).json()
            check("⑩ #1177 [중요] 비마운트 → not_mounted", j.get("status") == "not_mounted", str(j)[:160])
            check("⑩ #1177 거절 경로는 코어를 부르지 않는다", seen == [], str(seen))
            check("⑩ #1177 모르는 키 → 422",
                  c.post(r, json={**body, "reason": "x"}, headers=H).status_code == 422)
            j = c.post(r, json=body, headers=H).json()
            check("⑩ #1177 기본은 미리보기", j.get("preview") is True and seen[-1][2] is False
                  and j.get("project") == "AXCluster", str(j)[:200])
            for v in ("true", 1):
                c.post(r, json={**body, "confirm": v}, headers=H)
                check(f"⑩ #1177 [중요] confirm={v!r} 은 미리보기다", seen[-1][2] is False, str(seen[-1]))
            j = c.post(r, json={**body, "confirm": True, "by": "사람", "milestone": "M9"}, headers=H).json()
            check("⑩ #1177 불리언 true 만 생성 · #1183 milestone 전달",
                  seen[-1] == ("AXCluster", ["R1-1"], True, "사람", "M9")
                  and j["groups"][0]["status"] == "created", str(seen[-1]))
            c.post(r, json={**body, "subject": "묶음"}, headers=H)
            check("⑩ #1268 subject 전달", extra[-1] == ("묶음", 0), str(extra[-1]))
            c.post(r, json={**body, "issue": 31}, headers=H)
            check("⑩ #1268 issue 전달", extra[-1] == ("", 31), str(extra[-1]))
        j = c.post(r, json={"project": "AXCluster", "items": ["R1-1"]}, headers=H).json()
        check("⑩ #1177 실물 코어 — Redmine 매핑 없는 트윈은 쓰지 않고 거절",
              j.get("ok") is False and j.get("preview") is True and j.get("reason"), str(j)[:200])
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_health_review_endpoint_live():
    """H 번호를 요청자 도구로 검토해도 사람의 확정은 별도로 필요하다."""
    import os
    from unittest.mock import patch
    from master import diagnostic_store as store, health_check as hc
    from master.test_health_check import Base
    from master.test_health_page import finding
    from master.test_tagging import _live_queue

    fixture = Base()
    fixture.setUp()
    try:
        (fixture.base / "projects.yaml").write_text("version: 1\nactive: AX\nprojects:\n- AX\n", encoding="utf-8")
        store.record(fixture.paths, store.Attempt("r", fixture.c0, hc.RULE_VERSION, 1, "success", checked={
            "pkg/a.py": [finding(0.8)]}))
        with patch.dict(os.environ, {"AX_PROJECTS_ROOT": str(fixture.base)}):
            client, _master, requester, worker = _live_queue(fixture.base)
            headers = {"Authorization": f"Bearer {requester}"}
            route = "/fixes/H1/status"

            def api(method, path, payload=None):
                if method == "POST":
                    return client.post(path, json={**payload, "project": "AX"}, headers=headers).json()
                return client.get(path, params={"project": "AX"}, headers=headers).json()

            payload = {"serial": "h1", "revision": fixture.c0, "verdict": "supported", "severity": "mid",
                       "impact": "공유 계산", "side_effects": "기존 입력 계약", "evidence": ["pkg/a.py:1"]}
            review = {k: v for k, v in payload.items() if k != "serial"}
            body = {"project": "AX", "state": "review", "review": review}
            check("⑨ 건강도 검토 — 워커 403",
                  client.post(route, json=body, headers={"Authorization": f"Bearer {worker}"}).status_code == 403)
            check("⑨ 건강도 검토 — 무토큰 401", client.post(route, json=body).status_code == 401)
            got = M.dispatch_tool("record_health_review", payload, api=api)
            check("⑨ 건강도 검토 — 요청자가 기록하고 상태는 의심", got.get("ok") and got.get("state") == "open",
                  str(got))
            doc = M.tool_get_fix(api, "H1")
            check("⑨ 건강도 검토 — 내려받기에 심각도와 부작용", doc.get("ok") and
                  doc["review"]["severity"] == "mid" and "기존 입력 계약" in doc["body"], str(doc))
            docs = M.tool_list_fixes(api).get("docs", [])
            check("⑨ 건강도 검토 — 목록에서 읽기", any(d["serial"] == "H1" and d["review"]["severity"] == "mid"
                                               for d in docs), str(docs))
            FF.cmd_fetch(fixture.repo, "H1", api=api)
            result = FF.cmd_check(fixture.repo, "H1", fetch=False, base="main", api=api)
            check("⑨ 건강도 검토 — 실제 git의 검사 리비전 대조", result["items"][0]["hint"] == "unchanged", str(result))
            try:
                FF.cmd_prepare(fixture.repo, "H1", base="main", api=api)
            except FF.FlowError as e:
                check("⑨ 건강도 검토 — 미확정 수정 준비 거절", "확정되지 않았다" in str(e), str(e))
            else:
                check("⑨ 건강도 검토 — 미확정 수정 준비 거절", False)
            check("⑨ 건강도 검토 — 거절 전 브랜치 미생성", not fixture.git("branch", "--list", "fix/H1"))
            got = M.tool_update_fix_status(api, {"item": "H1", "state": "accepted", "note": "확인", "by": "사용자"})
            check("⑨ 건강도 검토 — 사람의 확정은 별도", got.get("ok") and M.tool_get_fix(api, "H1")["status"] == "accepted",
                  str(got))
    finally:
        fixture.doCleanups()


def test_create_issue_review_items_gate_1268():
    """#1268 — 일반 일감 생성은 본문에 Review-Items 줄이 있으면 쓰지 않고 거절한다(create_review_tickets 안내)."""
    import os
    import tempfile
    from unittest.mock import patch
    from master import redmine as RM
    from master.test_tagging import _live_queue
    tmp = Path(tempfile.mkdtemp(prefix="ax-1268-"))
    old = os.environ.get("AX_PROJECTS_ROOT")
    made = []
    try:
        proots = tmp / "projects"
        (proots / "AXCluster").mkdir(parents=True)
        (proots / "projects.yaml").write_text("version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n",
                                              encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, _w = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        body = {"project": "AXCluster", "subject": "[리뷰 대응] 우회",
                "description": "- R1-1 지적\n\nReview-Items: R1-1, R2-3"}
        with patch.object(RM, "create_issue", lambda *a, **k: made.append(a) or {"id": 77}), \
                patch.object(RM, "project_of", lambda _p: "ax-cluster"):
            j = c.post("/api/v1/redmine/issue", json=body, headers=H).json()
            check("⑪ #1268 [중요] Review-Items 본문 → 거절·쓰기 0",
                  j.get("ok") is False and "create_review_tickets" in str(j.get("error")) and made == [], str(j)[:200])
            j = c.post("/api/v1/redmine/issue", json={**body, "description": "  review-items:R1-1"}, headers=H).json()
            check("⑪ #1268 대소문자·공백 변형도 거절", j.get("ok") is False and made == [], str(j)[:200])
            j = c.post("/api/v1/redmine/issue", json={**body, "description": "본문에 Review-Items 라는 말만"},
                       headers=H).json()
            check("⑪ #1268 줄 머리가 아니면 그대로 생성", j.get("id") == 77 and len(made) == 1, str(j)[:200])
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_create_issue_ax_subject_1494():
    """#1494 — [AX] 로 시작하는 제목만 ax-cluster 로 간다. 설정 없는 태그는 그대로 거절."""
    from master.redmine import issue_project
    for subject, want in (("[AX] 일감", "ax-cluster"), ("  [ax][아이디어] 일감", "ax-cluster"),
                          ("점프 수정", "ns"), ("버그 [AX] 가 뒤에", "ns"), ("AX 일감", "ns"), ("", "ns")):
        got, why = issue_project(subject, "ns")
        check(f"⑪ #1494 제목 {subject!r} → {want}", got == want and bool(why) == (want != "ns"), f"{got} {why}")
    check("⑪ #1494 이미 ax-cluster 면 까닭 없음", issue_project("[AX] 일감", "ax-cluster") == ("ax-cluster", ""))


def test_review_close_endpoint_live_1269():
    """#1269 — 실물 앱: 리뷰 항목 직접 닫기는 원 일감 코멘트 뒤에만 쓴다 · 원 일감 없으면 note_issue 필수."""
    import os
    import tempfile
    from unittest.mock import patch
    from master import redmine as RM
    from master.context_synth import fix_index as FX
    from master.test_fix_index import review_text
    from master.test_tagging import _live_queue
    tmp = Path(tempfile.mkdtemp(prefix="ax-1269-"))
    old = os.environ.get("AX_PROJECTS_ROOT")
    notes = []
    try:
        proots = tmp / "projects"
        twin = proots / "AXCluster"
        (twin / "reviews" / "sim").mkdir(parents=True)
        (twin / "reviews" / "sim" / "2026-12-06_1101_aaaaaaaa.md").write_text(review_text("a" * 40, "sim"),
                                                                              encoding="utf-8")
        (proots / "projects.yaml").write_text("version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n",
                                              encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        FX.sweep(twin)
        before = FX.index_path(twin).read_bytes()
        c, _m, req_t, _w = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        r = "/fixes/R1-1/status"
        with patch.object(RM, "update_issue", lambda i, **k: notes.append((i, k.get("notes"))) or f"레드마인 #{i} 갱신"):
            j = c.post(r, json={"project": "AXCluster", "state": "stale", "note": "이미 고쳐짐"}, headers=H).json()
            check("⑫ #1269 [중요] 원 일감 없음 + note_issue 없음 → 거절·쓰기 0",
                  j.get("ok") is False and "note_issue" in str(j.get("reason")) and notes == []
                  and FX.index_path(twin).read_bytes() == before, str(j)[:200])
            code = c.post(r, json={"project": "AXCluster", "state": "stale", "note": "x", "note_issue": True},
                          headers=H).status_code
            check("⑫ #1269 note_issue 불리언 → 422", code == 422, str(code))
            j = c.post("/fixes/R1-2/status", json={"project": "AXCluster", "state": "accepted", "note_issue": 5},
                       headers=H).json()
            check("⑫ #1269 닫기 밖 상태에 note_issue → 거절", j.get("ok") is False and notes == [], str(j)[:200])
            j = c.post(r, json={"project": "AXCluster", "state": "stale", "note": "이미 고쳐짐", "note_issue": 1269},
                       headers=H).json()
            check("⑫ #1269 note_issue 지정 → 그 일감 코멘트 뒤 상태",
                  j.get("ok") is True and j.get("noted_issue") == 1269 and [n[0] for n in notes] == [1269]
                  and "R1-1" in notes[0][1]
                  and FX.load(twin)["status"].get("R1-1", {}).get("state") == "stale", str(j)[:200])
            j = c.post("/fixes/R1-2/status", json={"project": "AXCluster", "state": "accepted"}, headers=H).json()
            check("⑫ #1269 accepted 는 관문 밖 — 코멘트 없이 기록",
                  j.get("ok") is True and len(notes) == 1, str(j)[:200])
            from master import health_marks as HM
            hm_calls = []
            with patch.object(HM, "set_state", lambda *a, **k: hm_calls.append(a) or {"ok": True}), \
                    patch.object(HM, "record_review", lambda *a, **k: hm_calls.append(a) or {"ok": True}):
                for body_h in ({"project": "AXCluster", "state": "accepted", "note_issue": 5},
                               {"project": "AXCluster", "state": "review", "note_issue": 5,
                                "review": {"verdict": "uncertain", "impact": "x", "side_effects": "x",
                                           "evidence": ["x"], "revision": "a" * 40}}):
                    resp = c.post("/fixes/H1/status", json=body_h, headers=H)
                    j = resp.json() if resp.status_code == 200 else {}
                    check(f"⑫ #1307 R924-1 H 항목 {body_h['state']} 에 note_issue → 거절(무시하지 않는다)",
                          j.get("ok") is False and "note_issue" in str(j.get("reason")), f"{resp.status_code} {resp.text[:200]}")
            check("⑫ #1307 R924-1 거절이면 건강도 기록 0", hm_calls == [], str(hm_calls))
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_review_paging_1276():
    """`#1276` — 자동 리뷰 표: 기본 미결(open·stale)만 · view=all · 100건/화면 · page 보정 · 통계 불변."""
    import re as _re
    from master.webui import fixes_page
    root = make_root()
    reg = FakeRegistry({"NS": root}, "NS")
    docs = [{"serial": f"R{n}", "kind": "review", "author": "sim", "created": "2026-12-01 10:00",
             "commit": "a" * 12, "files": 1, "items": 1, "severity": {"high": 0, "mid": 1, "low": 0},
             "states": ({"open": 1} if n % 4 == 0 else {"stale": 1} if n % 4 == 2 else {"applied": 1})}
            for n in range(250, 0, -1)]
    docs.append({"serial": "P1", "kind": "plan", "author": "sim", "week": "2026-W49", "items": 1,
                 "severity": {}, "states": {"applied": 1}})
    lst = lambda r: {"docs": docs}                       # noqa: E731

    def rows(text):
        return _re.findall(r'href="/reviews/(R\d+)\?project=NS"', text)

    st, t1 = fixes_page.render("NS", registry=reg, list_docs=lst)
    r1 = rows(t1)
    check("⑬ #1276 기본은 미결(open·stale)만 100건", st == 200 and len(r1) == 100
          and all(int(s[1:]) % 2 == 0 for s in r1), str(len(r1)))
    check("⑬ #1276 전환 링크 · 건수", "미결만 125건" in t1 and "전체 250건" in t1
          and 'href="/reviews?project=NS&amp;view=all"' in t1, t1[-3000:])
    check("⑬ #1276 범위 표시 · 다음 링크", "1–100 / 125" in t1 and 'href="/reviews?project=NS&amp;page=2"' in t1,
          t1[-3000:])
    check("⑬ #1276 통계는 전체 기준", "<b>250</b><span>자동 리뷰</span>" in t1, t1[:2000])
    check("⑬ #1276 주간 플랜 표는 그대로", 'href="/reviews/P1?project=NS"' in t1)
    st, t2 = fixes_page.render("NS", registry=reg, list_docs=lst, page="2")
    check("⑬ #1276 page=2 → 나머지 25건 · 이전 링크 · 다음 없음",
          len(rows(t2)) == 25 and 'href="/reviews?project=NS&amp;page=1"' in t2 and "page=3" not in t2, str(len(rows(t2))))
    st, t3 = fixes_page.render("NS", registry=reg, list_docs=lst, view="all", page="3")
    check("⑬ #1276 view=all page=3 → 마지막 50건 · 링크가 view 유지",
          len(rows(t3)) == 50 and "201–250 / 250" in t3 and 'href="/reviews?project=NS&amp;view=all&amp;page=2"' in t3,
          str(len(rows(t3))))
    check("⑬ #1276 view=all 통계 동일", "<b>250</b><span>자동 리뷰</span>" in t3)
    for bad, want in (("abc", 1), ("0", 1), ("-3", 1), ("99", 2)):
        st, tb = fixes_page.render("NS", registry=reg, list_docs=lst, page=bad)
        got = rows(tb)
        check(f"⑬ #1276 잘못된 page={bad!r} → {want}쪽", st == 200 and got == (r1 if want == 1 else rows(t2)),
              str(len(got)))
    st, tv = fixes_page.render("NS", registry=reg, list_docs=lst, view="xyz")
    check("⑬ #1276 모르는 view → 기본(미결만)", rows(tv) == r1)
    shutil.rmtree(root)


def test_flow_list_unresolved_1271():
    """`#1271` — fix_flow list 는 전체 심각도와 함께 미결(open+stale) 심각도를 찍는다."""
    import io
    from contextlib import redirect_stdout
    from client.runtime import fix_flow as FF
    doc = {"serial": "R9", "kind": "review", "created": "2026-12-18 01:00", "author": "sim", "items": 3,
           "severity": {"high": 2, "mid": 0, "low": 1}, "states": {"open": 1, "applied": 1, "stale": 1},
           "severity_by_state": {"open": {"high": 0, "mid": 0, "low": 1},
                                 "applied": {"high": 1, "mid": 0, "low": 0},
                                 "stale": {"high": 1, "mid": 0, "low": 0}}}
    buf = io.StringIO()
    with redirect_stdout(buf):
        FF.cmd_list(Path.cwd(), api=lambda m, p, b=None: {"ok": True, "docs": [doc]})
    out = buf.getvalue()
    check("⑥ #1271 list 가 미결 심각도를 찍는다", "미결 {'high': 1, 'mid': 0, 'low': 1}" in out, out)
    check("⑥ #1271 list 가 전체 심각도도 남긴다", "{'high': 2, 'mid': 0, 'low': 1}" in out, out)


def test_web_priority_1342():
    """`#1342` — /reviews 목록 미결 우선순위 칩·필터·링크 유지 · 상세 우선순위·평가 근거·수정 위험·미평가 · 이스케이프."""
    import io
    from contextlib import redirect_stdout
    from master.webui import fixes_page
    root = make_root()
    reg = FakeRegistry({"NS": root}, "NS")
    tail = " 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |"
    sep = "|---|" + "---|" * 10
    body = (f"# 자동 코드 리뷰 — {'f' * 12}\n\n- 커밋: `{'f' * 40}`\n- 작성자: Simkung\n- 생성: 2026-12-20 10:00\n\n"
            "### m\n\n## 1. 변경분 코딩 컨벤션\n| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |" + tail + "\n" + sep + "\n\n"
            "## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |" + tail + "\n" + sep + "\n"
            "| m/a.py | 높음 | 9 | 승인 없이 삭제 | 가드 | 실측 | 치명적 | 일반 | 코어 | 제한적 | 근거<script>x</script>관측 |\n"
            "| m/a.py | 중간 | 12 | 평가 칸 누락 | 확인 |\n")
    (root / "reviews" / "Simkung" / "2026-12-20_1000_ffffffff.md").write_text(body, encoding="utf-8")
    FX.sweep(root)
    new = FX.serial_for_commit(root, "f" * 40)

    st, lst = fixes_page.render("NS", registry=reg)
    check("⑭ #1342 목록 칸 「미결 우선순위」", st == 200 and "미결 우선순위</th>" in lst, lst[-3000:])
    check("⑭ #1342 새 리뷰 P0 · 검증 대기 칩", '<span class="pri p0">P0 1</span>' in lst
          and '<span class="pri wait">검증 대기 1</span>' in lst, lst[-3000:])
    check("⑭ #1342 옛 리뷰는 미평가 칩", '<span class="pri none">미평가 ' in lst)
    check("⑭ #1342 [중요] 목록에 판단 근거가 없다(요약만)", "관측" not in lst and "평가 칸 누락" not in lst)
    check("⑭ #1342 우선순위 필터 줄", 'href="/reviews?project=NS&amp;priority=P0"' in lst
          and "우선순위 · <b>전체</b>" in lst, lst[-3000:])

    def rows(text):
        import re as _re
        return _re.findall(r'href="/reviews/(R\d+)\?project=NS"', text)
    st, only = fixes_page.render("NS", registry=reg, priority="P0")
    check("⑭ #1342 priority=P0 → 새 리뷰만", rows(only) == [new], str(rows(only)))
    check("⑭ #1342 필터 링크가 priority 를 유지", 'href="/reviews?project=NS&amp;priority=P0&amp;view=all"' in only
          and "<b>P0</b>" in only, only[-3000:])
    st, allp = fixes_page.render("NS", registry=reg, priority="미평가", view="all")
    check("⑭ #1342 전체 보기 + 미평가 → 옛 리뷰들", set(rows(allp)) == {"R1", "R2", "R3"}, str(rows(allp)))
    st, bad = fixes_page.render("NS", registry=reg, priority="P9<x>")
    check("⑭ #1342 모르는 우선순위 → 안내 · 거르지 않음 · 값 미노출",
          st == 200 and "우선순위 값을 알아보지 못했다" in bad and "P9<x>" not in bad and new in rows(bad))
    seen, real = [], fixes_page.render
    fixes_page.render = lambda *a, **k: (seen.append(k) or (200, "x"))
    try:
        fixes_page.page("NS", "", "", "P0")
    finally:
        fixes_page.render = real
    check("⑭ #1342 page() 가 priority 를 넘긴다", seen and seen[0].get("priority") == "P0", str(seen))
    import inspect
    from master.webui import app as WA
    check("⑭ #1342 /reviews 핸들러가 쿼리 priority 를 page() 로 넘긴다",
          '(qs.get("priority") or [""])[0]' in inspect.getsource(WA) and '{"priority": prio}' in inspect.getsource(WA))

    st, det = fixes_page.render_detail(new, "NS", registry=reg)
    check("⑭ #1342 상세 칸 우선순위·평가 근거·수정 위험",
          "<th>우선순위</th>" in det and "<th>평가 근거</th>" in det and "<th>수정 위험</th>" in det)
    check("⑭ #1342 상세 P0 · 평가 축 · 수정 위험", '<span class="pri p0">P0</span>' in det
          and "실측 · 치명적 · 일반 · 코어" in det and "<td>제한적</td>" in det, det[-4000:])
    check("⑭ #1342 [중요] 판단 근거 이스케이프", "<script>x</script>" not in det and "&lt;script&gt;" in det)
    check("⑭ #1342 평가 누락 행은 검증 대기 + 오류 사유", '<span class="pri wait">검증 대기</span>' in det
          and "평가 오류:" in det)
    check("⑭ #1342 상세 상단 미결 우선순위", "<span>미결 우선순위</span>" in det)
    st, old = fixes_page.render_detail("R1", "NS", registry=reg)
    check("⑭ #1342 옛 리뷰 상세는 미평가 안내", "미평가 — 평가 열 없는 옛 리뷰" in old
          and '<span class="pri none">미평가</span>' in old)

    doc = next(d for d in FX.list_docs(root)["docs"] if d["serial"] == new)
    buf = io.StringIO()
    with redirect_stdout(buf):
        FF.cmd_list(Path.cwd(), api=lambda m, p, b=None: {"ok": True, "docs": [doc]})
    check("⑥ #1342 list 가 미결 우선순위를 찍는다", "미결 우선순위 {'P0': 1, '검증 대기': 1}" in buf.getvalue(),
          buf.getvalue())
    shutil.rmtree(root)


if __name__ == "__main__":
    for fn in (test_scope, test_public_prefix_and_policy, test_nav_links_everywhere,
               test_public_page_has_no_body, test_detail_page_and_copy, test_web_priority_1342,
               test_review_module_cards,
               test_client_tools, test_flow_check_real_git,
               test_flow_prepare_inplace_is_the_default,
               test_flow_worktree_leaves_checkout_alone, test_flow_diff_and_commit,
               test_flow_fetch_and_status_with_fake_api,
               test_delivery, test_flow_config_root, test_dismiss_endpoint_live,
               test_structure_endpoint_live, test_anti_patterns_notify_live_1261, test_structure_plan_files,
               test_flow_diff_structure_1259, test_flow_diff_1264, test_flow_check_health_paths_1264,
               test_client_fix_structure_tool, test_fixes_filter_live, test_review_tickets_endpoint_live,
               test_health_review_endpoint_live, test_create_issue_review_items_gate_1268,
               test_create_issue_ax_subject_1494,
               test_review_close_endpoint_live_1269, test_flow_list_unresolved_1271, test_review_paging_1276):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
