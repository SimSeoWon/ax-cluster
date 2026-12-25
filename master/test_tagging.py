"""요청 태그 (`#257`·`#258`) — **모든 라우트가 정책을 선언했는가**.

[중요] 이 파일의 첫 테스트가 이 작업의 핵심이다: **실물 라우트를 열거해 선언 표와 맞춘다.**
선언 없이 엔드포인트를 추가하면 여기서 깨진다 — `#243` 이 시소러스 둘만 배선하고
`signals`·`history`·`claim` 을 남긴 것이 정확히 그 사고였다.

`.venv/bin/python master/test_tagging.py`
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.task_queue import tagging as T                          # noqa: E402
from master.task_queue import models as M                           # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def _routes() -> set:
    """실물 라우트 `{"POST /api/v1/..."}` — 소스의 데코레이터에서 읽는다.

    [주의] 앱을 띄우지 않는다(토큰·상태 루트가 필요하다). 데코레이터는 **선언**이므로
    소스에서 읽는 편이 이 테스트의 목적(선언 누락 탐지)에 맞다.
    """
    import re
    pkg = Path(__file__).resolve().parent / "task_queue"
    # `#1222` — 라우트는 server.py 와 도메인 모듈(routes_*.py 의 register(app, ctx))에 선언된다
    files = [pkg / "server.py", *sorted(pkg.glob("routes_*.py"))]
    out = set()
    for f in files:
        src = f.read_text(encoding="utf-8")
        for m in re.finditer(r'@app\.(get|post|patch|put|delete)\("([^"]+)"\)', src):
            out.add(f"{m.group(1).upper()} {m.group(2)}")
    return out


def test_server_actually_compiles() -> None:
    """[중요] **소스를 텍스트로 읽는 테스트는 구문 오류를 못 잡는다** (실측 2026-08-22).

    이 파일의 다른 테스트들이 전부 통과하는 동안 `server.py` 는 `SyntaxError` 로
    기동조차 못 하고 있었다 — 다중행 `from .models import (...)` **가운데**에 import 를
    끼워 넣었기 때문이다. 텍스트 검사는 그것을 볼 수 없다. 그래서 **파싱한다.**
    [주의] `ActiveState=active` 도 속였다 — `Restart=always` 가 재기동을 반복하고 있었다.
    """
    import ast
    src = (Path(__file__).resolve().parent / "task_queue" / "server.py")
    try:
        ast.parse(src.read_text(encoding="utf-8"))
        check("[중요] server.py 가 파싱된다", True)
    except SyntaxError as e:
        check("[중요] server.py 가 파싱된다", False, f"{e.lineno}행: {e.msg}")
    mods = ["tagging.py", "models.py", "logic_claim.py", *sorted(p.name for p in src.parent.glob("routes_*.py"))]
    for mod in mods:
        f = src.parent / mod
        try:
            ast.parse(f.read_text(encoding="utf-8"))
            check(f"{mod} 가 파싱된다", True)
        except SyntaxError as e:
            check(f"{mod} 가 파싱된다", False, f"{e.lineno}행: {e.msg}")


def test_every_route_declared() -> None:
    """[중요] **선언 없는 라우트가 있으면 실패다** — 이것이 이 파일의 존재 이유다."""
    live, declared = _routes(), set(T.POLICY)
    check("라우트를 읽었다", len(live) > 20, f"{len(live)}개")
    missing = sorted(live - declared)
    check("[중요] 모든 라우트에 정책이 선언돼 있다", not missing,
          f"선언 누락 {len(missing)}: {missing[:5]}")
    stale = sorted(declared - live)
    check("[주의] 없어진 라우트가 표에 남아 있지 않다", not stale, f"유령 {stale[:5]}")
    check("정책 값은 넷 중 하나다",
          all(v in (T.OPEN, T.TAG, T.MOUNT, T.STAMP) for v in T.POLICY.values()))


def test_undeclared_is_an_error() -> None:
    """조용히 통과시키지 않는다 — 모르는 라우트는 **에러**다."""
    try:
        T.policy_for("POST", "/api/v1/made-up")
        check("[중요] 미선언 라우트를 거부한다", False, "통과해버렸다")
    except KeyError as e:
        check("미선언 라우트를 거부한다", "선언되지" in str(e), str(e)[:60])
        check("고칠 자리를 알려준다", "tagging.py" in str(e))


def test_models_carry_the_tag() -> None:
    """[중요] `OPEN` 이 아닌 표면의 요청 모델은 **`project` 를 받아야** 한다."""
    need = {n for n in dir(M)
            if n.endswith("Req") and hasattr(getattr(M, n), "model_fields")}
    without = sorted(n for n in need if "project" not in getattr(M, n).model_fields)
    check("[중요] 태그 없는 모델은 명시된 OPEN 표면에 한한다",
          without == ["AdminResetReq", "DirectiveReq", "NodeTicketNoteReq", "NodeTicketStartReq",
                      "NodeTicketSubmitReq", "WorkTicketBlockedReq", "WorkTicketStartReq"], str(without))
    check("기본값은 빈 문자열이다 (하위 호환 — 안 보내면 마운트로 해석)",
          M.ClaimReq(worker_id="w").project == "")


def test_reject_shape() -> None:
    """[중요] **거부 형태는 200 + `ok:false` + 사유** (§12.5-c). 409·500 이 아니다."""
    r = T.reject("사유", project="NS", mounted="ModularStage")
    check("ok:false", r["ok"] is False)
    check("사유가 있다", r["reason"] == "사유")
    check("어느 프로젝트를 물었는지 담는다", r["project"] == "NS" and r["mounted"] == "ModularStage")
    check("status 로 기계가 가른다", r["status"] == "not_mounted")


def test_stamp_check_does_not_use_mount() -> None:
    """[중요] `STAMP` 는 **스탬프와 대조**한다 — 마운트와 비교하면 `#210` 을 깨뜨린다."""
    check("어긋나면 사유", "다르다" in T.check_stamp("NS", "ModularStage"))
    check("같으면 통과", T.check_stamp("NS", "NS") == "")
    check("[중요] 태그가 없으면 통과 (하위 호환)", T.check_stamp("", "ModularStage") == "")
    check("[중요] 스탬프 없는 옛 work 는 통과 (`_paths_for` 와 같은 규칙)",
          T.check_stamp("NS", "") == "")
    check("사유가 #210 을 인용한다", "#210" in T.check_stamp("NS", "ModularStage"))


def test_twin_writers_are_gated() -> None:
    """[중요] **트윈에 쓰는 표면은 OPEN·TAG 일 수 없다** — 거기가 `#243` 의 구멍이었다."""
    twin = ("POST /api/v1/history", "POST /api/v1/signals", "POST /api/v1/usage",
            "POST /api/v1/thesaurus/alias", "POST /api/v1/thesaurus/not-a-class",
            "PATCH /api/v1/works/{work_id}")
    for k in twin:
        check(f"{k} 는 대조·거부 표면이다", T.POLICY[k] in (T.MOUNT, T.STAMP), T.POLICY[k])
    check("[중요] 등재는 MOUNT 다 (비마운트 work 를 만들 수 없다)",
          T.POLICY["POST /api/v1/works"] == T.MOUNT)
    check("[중요] 파견은 MOUNT 다 (#248 — 남의 태스크를 집지 않는다)",
          T.POLICY["POST /api/v1/tasks/claim"] == T.MOUNT
          and T.POLICY["POST /api/v1/workers/{worker_id}/poll"] == T.MOUNT)


def test_gates_are_actually_wired() -> None:
    """[중요] 표만 있고 배선이 없으면 선언은 거짓이다 — **서버 소스에서 확인한다.**

    [주의] 이번 세션의 실측이 정확히 이 부류였다: `#243` 이 배선됐다고 서술했는데 실제로는
    500 이 나고 있었고, 막은 것은 우리 코드가 아니라 systemd 샌드박스였다.
    """
    # `#1227` — 라우트는 server.py 와 도메인 모듈(routes_*.py 의 register(app, ctx))에 선언된다
    pkg = Path(__file__).resolve().parent / "task_queue"
    src = "".join(p.read_text(encoding="utf-8")
                  for p in [pkg / "server.py", *sorted(pkg.glob("routes_*.py"))])
    for fn in ("register_work_ep", "claim_ep", "worker_poll_ep"):
        i = src.index(f"def {fn}(")
        body = src[i:i + 1200]
        check(f"{fn} 에 마운트 관문이 있다", "_mount_gate(" in body, body[:80])
    for fn, gate in (("history_ep", "_stamp_gate("), ("writer_signal_ep", "_stamp_gate("),
                     ("usage_ep", "_stamp_gate("), ("patch_work_ep", "_stamp_gate(")):
        i = src.index(f"def {fn}(")
        check(f"{fn} 에 스탬프 대조가 있다", gate in src[i:i + 1600])
    for fn in ("history_ep", "writer_signal_ep", "usage_ep"):
        i = src.index(f"def {fn}(")
        check(f"[중요] {fn} 는 work 가 없으면 마운트를 강제한다 (태그만으로 남의 트윈에 쓰지 않는다)",
              "_mount_gate(req.project, require=True)" in src[i:i + 1800])
    check("[중요] 거부에 HTTPException 을 쓰지 않는다 (거절≠장애)",
          "_mount_gate" in src and "return bad" in src)


def test_claim_filters_by_project() -> None:
    """[중요] claim 이 **후보를 실제로 거른다** — 그리고 옛 work 는 계속 후보다."""
    from master.task_queue import logic_claim as C
    import inspect
    src = inspect.getsource(C.claim_task)
    check("project 인자를 받는다", "project: str" in inspect.signature(C.claim_task).__str__()
          or "project" in inspect.signature(C.claim_task).parameters)
    check("스탬프가 있고 다를 때만 건너뛴다", "if wp and wp != want_project" in src, "필터가 없다")
    check("[중요] 세고 **읽는다** (저장하고 안 읽는 값을 만들지 않는다)",
          "skipped_project 건" not in src and "skipped_project}건" in src)

    class _Idx:
        works = {"w1": {"project": "ModularStage"}, "w2": {"project": "NS"}, "w3": {}}
    check("work 의 스탬프를 읽는다",
          C._work_project(_Idx(), {"work_id": "w2"}) == "NS")
    check("[중요] 스탬프 없는 옛 work 는 빈 값 → 필터를 통과한다",
          C._work_project(_Idx(), {"work_id": "w3"}) == "")
    check("없는 work 도 빈 값 (죽지 않는다)", C._work_project(_Idx(), {"work_id": "zz"}) == "")


def test_untagged_is_rejected_on_write_surfaces() -> None:
    """[중요] **태그 없음 = 마운트 다름** (사용자 2026-08-22).

    > *"태그 없으면 동일하게 마운트 다름으로 처리해야지 그러다가 엉뚱한 데이터로
    > 오염되는거잖아"*

    사용자가 든 사유(오염)에서 규칙이 나온다: **오염 경로는 태그가 없어 마운트로
    「가정」하는 자리**다. 그래서 쓰는 표면은 필수, 읽는 표면은 선택이다.
    """
    for k in T.REQUIRE_TAG:
        m, path = k.split(" ", 1)
        check(f"{k} 는 태그가 필수다", T.requires_tag(m, path), k)
        check(f"{k} 는 MOUNT 정책이다", T.POLICY[k] == T.MOUNT, T.POLICY[k])
    # 읽기는 필수가 아니다 — 오염이 없다
    for m, path in (("GET", "/api/v1/works"), ("GET", "/api/v1/tasks"),
                    ("GET", "/api/v1/works/{work_id}")):
        check(f"{m} {path} 는 필수가 아니다", not T.requires_tag(m, path))
    # [중요] STAMP 쓰기는 필수가 아니다 — 스탬프가 판정한다(`#210`)
    for k in ("PATCH /api/v1/works/{work_id}", "POST /api/v1/tasks/{task_id}/submit"):
        check(f"{k} 는 필수가 아니다 (스탬프가 판정한다)", k not in T.REQUIRE_TAG)

    r = T.reject_untagged("ModularStage")
    check("거절 형태는 200 + ok:false", r["ok"] is False)
    check("[중요] 사유가 마운트 불일치와 구분된다", r["status"] == "no_project_tag")
    check("지금 마운트를 알려준다", "ModularStage" in r["reason"])
    check("고칠 자리를 말한다 (.ax/config.json)", "config.json" in r["reason"])


def test_path_normalization() -> None:
    """[중요] 실제 경로를 표의 템플릿으로 맞춘다 — **정확 일치를 먼저** 본다."""
    cases = (
        ("/api/v1/tasks/claim", "/api/v1/tasks/claim"),         # 실측: 이게 {task_id} 로 삼켜졌다
        ("/api/v1/tasks/abc/submit", "/api/v1/tasks/{task_id}/submit"),
        ("/api/v1/works/w1", "/api/v1/works/{work_id}"),
        ("/api/v1/works?project=NS", "/api/v1/works"),          # 쿼리를 뗀다
        ("/api/v1/workers/h1/poll", "/api/v1/workers/{worker_id}/poll"),
        ("/api/v1/works/w1/summary", "/api/v1/works/{work_id}/summary"),
    )
    for raw, want in cases:
        got = T.normalize_path(raw)
        check(f"{raw} → {want}", got == want, got)
    check("[중요] claim 이 필수 표면으로 잡힌다",
          T.requires_tag("POST", "/api/v1/tasks/claim"))
    check("submit 은 필수가 아니다", not T.requires_tag("POST", "/api/v1/tasks/x/submit"))


def test_senders_are_wired() -> None:
    """[중요] **보내는 쪽이 없으면 조임은 장애다** — 발신자를 소스로 확인한다.

    [주의] 마스터 쪽은 **필수 표면에만** 붙여야 한다 — `STAMP` 표면에 마운트를 붙이면
    미종결 work 를 둔 채 활성을 바꿨을 때 `project_mismatch` 가 나고, 그것이 `#210` 이
    지키려던 흐름이다.
    """
    root = Path(__file__).resolve().parent.parent
    runner = (root / "master" / "work" / "runner.py").read_text(encoding="utf-8")
    check("runner 가 관문에서 태그를 붙인다", "_tag(method, path, payload)" in runner)
    check("[중요] runner 는 필수 표면만 붙인다", "requires_tag(method, path)" in runner)
    check("붙이는 값은 마운트다", "Registry.load().active" in runner)

    # [중요] **claimer 발신자 검사 절이 여기 있었다** — `#320`(2026-08-27) 으로 상주가 철거되며
    #    같이 걷혔다. 그 절이 지키던 것(claim 이 `_call` 에서 태그를 붙인다 · 200+ok:false 를
    #    태스크로 착각하지 않는다 · 거절 사유를 파일 로그로 한 번만 찍는다)은 **push 파견에서는
    #    `runner.py` 가 같은 자리**다 — 바로 위 세 검사가 그것이다.
    #    [주의] 상주를 되살린다면 이 검사들도 같이 되살릴 것(`#320` 노트의 되살릴 조건).

    cmcp = (root / "client" / "runtime" / "client_mcp.py").read_text(encoding="utf-8")
    check("클라가 관문에서 붙인다", 'payload = {**payload, "project": project}' in cmcp)
    check("GET 은 쿼리로 붙인다", '"project=" not in path' in cmcp)

    # [주의] `buildjob` 발신자 검사 절이 여기 있었다 — `#861`(2026-10-31) 으로 `buildjob` 이
    #    데몬과 함께 삭제됐다(빌드는 서버가 SSH 로 건다, `plan_build`). 되살림은
    #    `test_no_worker_daemon.py` 가 막는다. 남은 등록 발신자는 아래 `register.py` 다.
    check("[중요] buildjob 발신자는 삭제됐다 (#861)",
          not (root / "master" / "work" / "buildjob.py").exists())

    reg = (root / "master" / "work" / "register.py").read_text(encoding="utf-8")
    check("태스크 등록도 스탬프를 싣는다", reg.count('"project": paths.name') >= 2,
          str(reg.count('"project": paths.name')))


def _live_queue(tmp: Path):
    """[중요] 실물 앱을 **프로세스 안에서** 띄운다 — `uvicorn.run` 만 가로채 감싼 앱(인증 미들웨어 포함)을 받는다.

    토큰은 가짜 값이고 큐 루트·트윈 루트는 임시 디렉토리다(실 큐 `~/ax-state`·실 트윈을 만지지 않는다).
    돌려주는 것: `(TestClient, 전권, requester, worker 토큰)`.
    """
    import os
    import types
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from master.task_queue import server as S
    master_t, req_t, wrk_t = "m" * 40, "r" * 40, "w" * 40
    got = {}
    fake_uv = types.ModuleType("uvicorn")
    fake_uv.run = lambda app, **kw: got.setdefault("app", app)
    (tmp / "queue").mkdir(parents=True, exist_ok=True)
    with patch.dict(sys.modules, {"uvicorn": fake_uv}), \
            patch.object(S, "load_token", return_value=master_t), \
            patch("master.auth.load_role_token",
                  side_effect=lambda role: {"requester": req_t, "worker": wrk_t}.get(role)):
        S._run_http_server(tmp / "queue", 0, "127.0.0.1")
    return TestClient(got["app"]), master_t, req_t, wrk_t


def test_mount_gate_returns_request_local_project() -> None:
    """Keep the resolved project with the request that obtained it."""
    from types import SimpleNamespace
    from unittest.mock import patch

    from master.projects.config import ConfigError
    from master.task_queue.gates import ServerContext

    with patch("master.context_search.paths.resolve_mounted_only", side_effect=[
        SimpleNamespace(name="first"),
        SimpleNamespace(name="second"),
        SimpleNamespace(name="second"),
        ConfigError("not_mounted"),
    ]):
        first = ServerContext._mount_gate("first", require=True)
        second = ServerContext._mount_gate("")
        missing_tag, missing_project = ServerContext._mount_gate("", require=True)
        rejected, rejected_project = ServerContext._mount_gate("other", require=True)

    check("후속 요청이 앞선 마운트 판정을 바꾸지 않는다",
          first == (None, "first") and second == (None, "second"))
    check("필수 태그 생략 거절은 현재 마운트를 알린다",
          missing_tag == T.reject_untagged("second") and missing_project == "")
    check("마운트 불일치 거절에는 유효 프로젝트가 없다",
          rejected == T.reject("not_mounted", project="other") and rejected_project == "")


def test_http_route_contract() -> None:
    """Pin the registered routes and representative responses before splitting the server."""
    from contextlib import closing
    from hashlib import sha256
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    from fastapi.routing import APIRoute

    from master.projects.config import ConfigError

    with TemporaryDirectory() as tmp:
        client, token, _, _ = _live_queue(Path(tmp))
        with closing(client), patch(
            "master.context_search.paths.resolve_mounted_only",
            side_effect=ConfigError("fixture: no mounted project"),
        ), patch("master.work.autodispatch.hold_state", return_value=None):
            routes = sorted(
                f"{method} {route.path}"
                for route in client.app.app.routes
                if isinstance(route, APIRoute)
                for method in route.methods
            )
            check("실물 API 라우트와 정책 선언 일치", set(routes) == set(T.POLICY))
            # Baseline captured from issue/1220 before any server changes.
            added = {"GET /api/v1/work-tickets/{issue_id}", "POST /api/v1/work-tickets/{issue_id}/start",
                     "POST /api/v1/work-tickets/{issue_id}/blocked", "POST /api/v1/work-tickets/sync",
                     "POST /api/v1/tasks/{task_id}/ticket",
                     "POST /api/v1/tasks/{task_id}/ticket/drop",                       # `#1461` 티켓 버리기
                     "POST /api/v1/works/{work_id}/ticket/finish",                     # `#1467` 티켓 작업 마감
                     # `#1479` 시작한 일감 번호 · 보인 기록 · 사용자의 말
                     "POST /api/v1/issue/active", "POST /api/v1/interview/shown", "POST /api/v1/interview/said"}
            check("더해진 경로 10개", added <= set(routes))
            routes = [r for r in routes if r not in added]
            signature = sha256("\n".join(routes).encode()).hexdigest()
            check("실물 API 경로·메서드 스냅샷 91개",
                  len(routes) == 91
                  and signature == "aa0e04f3e8e7bae0b57bb0c137f393cd0c06ab2c10202881aa78b3083a20029b",
                  f"{len(routes)}개 {signature}")

            headers = {"Authorization": f"Bearer {token}"}
            get_cases = {
                "/livez": {"ok": True},
                "/api/v1/health": {"ok": True, "service": "task_queue", "works": 0, "tasks": 0},
                "/api/v1/works": [],
                "/api/v1/tasks": [],
                "/api/v1/status": {"tasks_by_status": {}, "works": 0, "tasks": 0},
                "/api/v1/anti_patterns": {
                    "ok": False, "status": "not_mounted", "reason": "fixture: no mounted project", "project": "",
                },
                "/fixes": {
                    "ok": False, "status": "not_mounted", "reason": "fixture: no mounted project", "project": "",
                },
                "/api/v1/admin/workers": {"workers": [], "count": 0},
            }
            for path, expected in get_cases.items():
                response = client.get(path, headers=headers)
                check(f"GET {path} 응답 계약",
                      response.status_code == 200 and response.json() == expected, response.text)

            response = client.get("/api/v1/works/duplicates", headers=headers)
            check("중복 조회 필수 입력 누락은 400",
                  response.status_code == 400
                  and response.json() == {"detail": "slug (or title) and target_repo are required"},
                  response.text)

            posts = (
                ("/api/v1/works/missing/rebase-pending", {"base_commit": "1234567"}, 400),
                ("/api/v1/works/missing/reopen", {"round": 2}, 409),
                ("/api/v1/tasks/missing/reverify", None, 409),
                ("/api/v1/admin/workers/missing/directive", {"directive": "abort"}, 409),
                ("/api/v1/wayfinder/issue/999999/note", {"notes": " "}, 422),
                ("/api/v1/wayfinder/issue/999999/start", {"extra": True}, 422),
                ("/api/v1/wayfinder/issue/999999/submit", {"summary": " "}, 422),
            )
            for path, payload, status in posts:
                response = client.post(path, headers=headers, json=payload)
                check(f"POST {path} 응답 계약",
                      response.status_code == status and "detail" in response.json(), response.text)


def test_ledger_routes_live() -> None:
    """[중요] `#1040` — 질문·입력 장부 실물 라우트: requester 200 · worker 403 · 태그 없음 거절 · 원문은 장부에만."""
    import json
    import os
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="test_ledger_route_"))
    old_root = os.environ.get("AX_PROJECTS_ROOT")
    try:
        proots = tmp / "projects"
        (proots / "AXCluster").mkdir(parents=True)
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, wrk_t = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        ask = {"project": "AXCluster", "issue_id": 7, "stage": "classify", "question": "버그인가?",
               "recommended": "버그", "alternatives": ["수정"], "confidence": 80}
        r = c.post("/api/v1/interview/ask", json=ask, headers=H)
        check("[중요] 질문 장부 — requester 200 · ok", r.status_code == 200 and r.json().get("ok"), r.text[:200])
        r = c.post("/api/v1/interview/ask", json={**ask, "alternatives": ["a", "b", "c", "d"]}, headers=H)
        check("질문 장부 — 대안 4개 → ok:false 사유", r.json().get("ok") is False and "3개" in r.json().get("why", ""),
              r.text[:200])
        secret = "비밀 문장 1번으로 가자"
        r = c.post("/api/v1/interview/prompt", json={"project": "AXCluster", "text": secret, "source": "t"}, headers=H)
        check("[중요] 입력 장부 — requester 200 · ok", r.status_code == 200 and r.json().get("ok"), r.text[:200])
        led = json.loads((proots / "AXCluster" / "interview_ledger.json").read_text(encoding="utf-8"))
        check("  트윈 장부에 질문 1 · 입력 1", len(led["questions"]) == 1 and led["prompts"][0]["text"] == secret,
              str(led)[:200])
        tq_logs = "".join(p.read_text(encoding="utf-8", errors="replace")
                          for p in tmp.rglob("*.log") if p.is_file())
        check("[중요] 입력 원문은 큐 로그에 남지 않는다", secret not in tq_logs)
        r = c.post("/api/v1/interview/prompt", json={"project": "AXCluster", "text": "보기 A", "source": "t",
                                                      "kind": "choice"}, headers=H)
        led = json.loads((proots / "AXCluster" / "interview_ledger.json").read_text(encoding="utf-8"))
        check("[중요] #1340 선택 기록 — kind=choice 로 장부에", r.json().get("ok") and led["prompts"][-1].get("kind") == "choice",
              r.text[:200])
        r = c.post("/api/v1/interview/prompt", json={"project": "AXCluster", "text": "x", "kind": "bogus"}, headers=H)
        check("#1340 모르는 종류 → ok:false", r.json().get("ok") is False, r.text[:200])
        r = c.post("/api/v1/interview/prompt", json={"text": secret}, headers=H)
        check("[중요] 태그 없음 → no_project_tag", r.json().get("status") == "no_project_tag", r.text[:200])
        r = c.post("/api/v1/interview/stop", json={"project": "AXCluster", "session": "s"}, headers=H)
        j = r.json()
        check("[중요] 멈춤 판정 — 관문 꺼짐 → 200 · block False", r.status_code == 200 and j.get("block") is False
              and "관문 꺼짐" in j.get("reason", ""), r.text[:200])
        (proots / "AXCluster" / "config.yaml").write_text("interview_gate: enforce\n", encoding="utf-8")
        r = c.post("/api/v1/interview/stop", json={"project": "AXCluster", "session": "s"}, headers=H)
        j = r.json()
        check("[중요] 멈춤 판정 — 관문 켬 + 잠금 없음 → block False", r.status_code == 200 and j.get("block") is False
              and "활성 일감 없음" in j.get("reason", ""), r.text[:200])
        from master import interview_ledger as _IL
        _lr = _IL.default_root("AXCluster")
        with _IL._locked(_lr):
            _d = _IL._load(_lr)
            _d["guard_failures"] = [{"id": "g1", "at": "2026-12-20T00:00:00+00:00", "session": "s", "tool": "Bash",
                                     "error": "RuntimeError: x", "shown": False}]
            _IL._save(_lr, _d)
        r = c.post("/api/v1/interview/stop", json={"project": "AXCluster", "session": "s"}, headers=H)
        check("#1343 멈춤 판정 — 가드 실패 고지 ID 실림", r.json().get("guard_notice_ids") == ["g1"], r.text[:200])
        r = c.post("/api/v1/interview/stop", json={"project": "AXCluster", "session": "s", "seen": ["g1"]}, headers=H)
        check("[중요] #1343 R1121-56 표시 확인 seen → 1건 적음 · 판정 없음", r.status_code == 200
              and r.json().get("seen") == 1 and r.json().get("block") is False, r.text[:200])
        r = c.post("/api/v1/interview/stop", json={"project": "AXCluster", "session": "s"}, headers=H)
        check("표시 확인 뒤 고지 안 실림", "guard_notice" not in r.json(), r.text[:200])
        prompt = {"project": "AXCluster", "session": "s", "text": "진행해"}
        opened = c.post("/api/v1/interview/prompt", json=prompt, headers=H).json()
        r = c.post("/api/v1/interview/ask", json={**ask, "prompt_id": opened.get("id", "")}, headers=H)
        check("질문 장부 — 실제 입력 ID로 세션 연결", r.json().get("session") == "s", r.text[:200])
        c.post("/api/v1/interview/prompt", json={**prompt, "text": "응 신규 기능이야"}, headers=H)
        for session, expected in (("s", True), ("other", False)):
            r = c.post("/api/v1/interview/stop", json={"project": "AXCluster", "session": session}, headers=H)
            check(f"착수 전 Stop — 세션 {session} 의 미처리 답변만 차단",
                  r.json().get("block") is expected, r.text[:200])
        answer = {"project": "AXCluster", "issue_id": 7, "user_answer": "응 신규 기능이야", "divergence": "none",
                  "divergence_reason": "r", "answer_context": {"prompt_id": "x", "action": "confirm", "option": 1}}
        r = c.post("/api/v1/interview/answer", json=answer, headers=H)
        check("[중요] #1057 decision 답 — requester 200 · 질문 없음 → interview_refused",
              r.status_code == 200 and r.json().get("ok") is False
              and r.json().get("status") == "interview_refused", r.text[:200])
        r = c.post("/api/v1/interview/answer", json={k: v for k, v in answer.items() if k != "project"}, headers=H)
        check("#1057 decision 답 — 태그 없음 → no_project_tag", r.json().get("status") == "no_project_tag",
              r.text[:200])
        r = c.post("/api/v1/interview/stop", json={"session": "s"}, headers=H)
        check("멈춤 판정 — 태그 없음 → 거절이지만 block False(fail-open)",
              r.json().get("status") == "no_project_tag" and r.json().get("block") is False, r.text[:200])
        (proots / "NS").mkdir()
        books = {n: proots / n / "interview_ledger.json" for n in ("AXCluster", "NS")}

        def ids():
            return {n: [x["id"] for x in json.loads(p.read_text(encoding="utf-8"))["prompts"]] if p.is_file() else []
                    for n, p in books.items()}

        def mount(name):
            (proots / "projects.yaml").write_text(
                f"version: 1\nactive: {name}\nprojects:\n- AXCluster\n- NS\n", encoding="utf-8")

        mount("NS")
        said = {"project": "NS", "session": "m", "text": "진행해"}
        j = c.post("/api/v1/interview/prompt", json={**said, "master": True}, headers=H).json()
        check("[중요] #1493 마스터 입력 — 두 장부에 같은 번호", j.get("ok") and ids()["AXCluster"][-1] == j["id"]
              and ids()["NS"] == [j["id"]], str(j))
        before = ids()["AXCluster"]
        j = c.post("/api/v1/interview/prompt", json=said, headers=H).json()
        check("[중요] #1493 마스터가 아니면 태그 프로젝트에만", ids()["AXCluster"] == before
              and ids()["NS"][-1] == j["id"], str(j))
        j = c.post("/api/v1/interview/stop", json={"project": "NS", "session": "m", "master": True}, headers=H).json()
        check("#1493 마스터 멈춤 판정은 NS 마운트에서도 AXCluster 관문으로", "활성 일감 없음" in j.get("reason", ""), str(j))
        mount("AXCluster")
        n = len(ids()["NS"])
        j = c.post("/api/v1/interview/prompt", json={**said, "master": True}, headers=H).json()
        check("[중요] #1493 태그가 어긋나도 AXCluster 에는 적고 까닭을 준다", j.get("ok") and "NS" in j.get("mounted_why", "")
              and ids()["AXCluster"][-1] == j["id"] and len(ids()["NS"]) == n, str(j))
        for path, body in (("/api/v1/interview/ask", ask), ("/api/v1/interview/answer", answer),
                           ("/api/v1/interview/prompt", {"project": "AXCluster", "text": "x"}),
                           ("/api/v1/interview/stop", {"project": "AXCluster"})):
            r = c.post(path, json=body, headers={"Authorization": f"Bearer {wrk_t}"})
            check(f"[중요] worker 토큰 → 403 ({path})", r.status_code == 403, str(r.status_code))
    finally:
        if old_root is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old_root
        shutil.rmtree(tmp, ignore_errors=True)


def test_usage_route_live() -> None:
    """[중요] `POST /api/v1/usage` (`#763`) — 실물 라우트가 임시 트윈에 한 줄을 쓰고, 관문이 거절한다."""
    import json
    import os
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="test_usage_route_"))
    old_root = os.environ.get("AX_PROJECTS_ROOT")
    try:
        proots = tmp / "projects"
        for n in ("AXCluster", "NS"):
            (proots / n).mkdir(parents=True)
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n- NS\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        c, _m, req_t, wrk_t = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}
        log = proots / "AXCluster" / "usage_log.jsonl"
        body = {"project": "AXCluster", "source": "ax-gemini", "lane": "agy", "worker": "DESKTOP-FU2GNGL",
                "rc": 0, "seconds": 12.34, "model": "gemini-3.6-flash-high", "note": "n",
                "usage": {"input_tokens": 120, "output_tokens": 45, "cache_read_input_tokens": 7}}
        r = c.post("/api/v1/usage", json=body, headers=H)
        j = r.json()
        check("[중요] requester 토큰 200 · ok", r.status_code == 200 and j.get("ok"), f"{r.status_code} {j}")
        rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
        check("[중요] 마운트 트윈 usage_log 에 한 줄", len(rows) == 1, str(rows))
        if rows:
            w = rows[0]
            check("  레코드 — source·lane·worker·rc·model·note",
                  (w["source"], w["lane"], w["worker"], w["rc"], w["model"], w.get("note"))
                  == ("ax-gemini", "agy", "DESKTOP-FU2GNGL", 0, "gemini-3.6-flash-high", "n"), str(w))
            check("  토큰 측정 · 비용 미상(0 아님) · 초 반올림",
                  w["measured"] and w["input_tokens"] == 120 and w["output_tokens"] == 45
                  and w["cache_read"] == 7 and w["cost_known"] is False and w["seconds"] == 12.3, str(w))
            check("  응답 record 가 쓴 줄과 같다", j.get("record") == w, str(j.get("record")))
        n0 = len(rows)
        for label, b, status in (
                ("태그 없음 → no_project_tag", {k: v for k, v in body.items() if k != "project"}, "no_project_tag"),
                ("비마운트 태그 → not_mounted", {**body, "project": "NS"}, "not_mounted")):
            r = c.post("/api/v1/usage", json=b, headers=H)
            check(f"[중요] {label} (200 + ok:false)", r.status_code == 200 and r.json().get("status") == status,
                  f"{r.status_code} {r.text[:200]}")
        # STAMP — work 스탬프와 태그가 다르면 project_mismatch
        w = c.post("/api/v1/works", json={"title": "u", "target_repo": "R", "project": "AXCluster"},
                   headers={"Authorization": f"Bearer {_m}"}).json()
        r = c.post("/api/v1/usage", json={**body, "project": "NS", "work_id": w.get("work_id", "")}, headers=H)
        check("[중요] work 스탬프와 다른 태그 → project_mismatch", r.json().get("status") == "project_mismatch",
              r.text[:200])
        for label, b in (("source 비었음", {**body, "source": ""}),
                         ("모르는 키", {**body, "cost": 1}),
                         ("토큰이 문자열", {**body, "usage": {"input_tokens": "120"}}),
                         ("음수 토큰", {**body, "usage": {"input_tokens": -1}})):
            r = c.post("/api/v1/usage", json=b, headers=H)
            check(f"모양 검사 — {label} → 422", r.status_code == 422, f"{r.status_code} {r.text[:120]}")
        r = c.post("/api/v1/usage", json=body, headers={"Authorization": f"Bearer {wrk_t}"})
        check("[중요] worker 토큰 → 403", r.status_code == 403, str(r.status_code))
        r = c.post("/api/v1/usage", json=body)
        check("토큰 없음 → 401", r.status_code == 401, str(r.status_code))
        r = c.post("/api/v1/usage/x", json=body, headers=H)
        check("[중요] 하위 경로는 스코프 밖 → 403 (정확 일치)", r.status_code == 403, str(r.status_code))
        rows = log.read_text(encoding="utf-8").splitlines()
        check("[중요] 거절은 한 줄도 쓰지 않는다", len(rows) == n0, str(len(rows)))
        # 기록 실패 — 500 이 아니라 ok:false + 사유
        log.unlink()
        log.mkdir()                                    # 파일 자리에 디렉토리 → open 실패
        r = c.post("/api/v1/usage", json=body, headers=H)
        check("[중요] 기록 실패 → 200 + ok:false · record_error",
              r.status_code == 200 and r.json().get("status") == "record_error" and r.json().get("reason"),
              f"{r.status_code} {r.text[:200]}")
    finally:
        if old_root is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old_root
        shutil.rmtree(tmp, ignore_errors=True)


ISSUE_ROUTES = ("/api/v1/issue/start", "/api/v1/issue/finish", "/api/v1/issue/pause", "/api/v1/issue/cancel",
                "/api/v1/plan/start", "/api/v1/plan/set", "/api/v1/plan/transition")


def test_issue_routes_declared() -> None:
    """`#884` T6 — 일감 흐름·플랜 대행 일곱은 MOUNT · 태그 필수 · 서버에서 관문을 탄다."""
    for r in ISSUE_ROUTES:
        k = f"POST {r}"
        check(f"{k} 는 MOUNT", T.POLICY.get(k) == T.MOUNT, str(T.POLICY.get(k)))
        check(f"{k} 는 태그 필수", k in T.REQUIRE_TAG)
    # `#1226` — 라우트는 server.py 와 도메인 모듈(routes_*.py 의 register(app, ctx))에 선언된다
    pkg = Path(__file__).resolve().parent / "task_queue"
    src = "".join(p.read_text(encoding="utf-8")
                  for p in [pkg / "server.py", *sorted(pkg.glob("routes_*.py"))])
    gates = (Path(__file__).resolve().parent / "task_queue" / "gates.py").read_text(encoding="utf-8")
    i = gates.index("def _issue_gate(")
    check("[중요] 일감 관문이 마운트를 강제한다", "_mount_gate(req.project, require=True)" in gates[i:i + 400])
    for fn in ("issue_start_ep", "issue_finish_ep", "issue_pause_ep", "issue_cancel_ep"):
        i = src.index(f"def {fn}(")
        check(f"{fn} 가 관문을 지난다(_issue_call)", "_issue_call(" in src[i:i + 600])
    for fn in ("plan_start_ep", "plan_set_ep", "plan_transition_ep", "interview_step_ep", "interview_spec_ep",
               "plan_propose_ep", "plan_autonomy_ep"):
        i = src.index(f"def {fn}(")
        check(f"{fn} 가 관문을 지난다(_plan_call)", "_plan_call(" in src[i:i + 600])
    check("일감 대행은 _tq_log 한 줄을 남긴다", '_tq_log(f"[issue] {op}' in gates)
    from master.task_queue import routes_issue_plan as S   # `#1226` — 요청 모델은 유일한 표면 곁에 있다
    for n in ("IssueStartReq", "IssueFinishReq", "IssuePauseReq", "IssueCancelReq", "PlanStartReq",
              "PlanSetReq", "PlanTransitionReq", "InterviewStepReq", "InterviewSpecReq", "PlanProposeReq",
              "PlanAutonomyReq"):
        check(f"{n} 가 project 를 받는다", "project" in getattr(S, n).model_fields)


def test_issue_routes_live() -> None:
    """[중요] 실물 앱 — requester 200 · worker 403 · 무토큰 401 · 태그 없음/비마운트 거절 · 잠금·추적이 임시 트윈에."""
    import os
    import shutil
    import tempfile
    from unittest.mock import patch
    from master import issue_infra as INF
    from master import issue_lock as IL
    from master import issue_remote as IR
    from master import plan_tools as PT
    from master.context_synth import issue_track as IT
    tmp = Path(tempfile.mkdtemp(prefix="test_issue_routes_"))
    old_root = os.environ.get("AX_PROJECTS_ROOT")
    plan = ("## 목적\n\n무엇.\n\n<!-- ax:plan:begin v=1 -->\n"
            "| ID | 상태 | 목표 | 대상 | 선행 | 검증 | 근거 |\n|---|---|---|---|---|---|---|\n"
            "| T1 | 대기 | 한다 | x | — | y |  |\n<!-- ax:plan:end -->\n")
    bodies = {7: plan, 8: plan}
    notes: list = []

    def getter(iid):
        return {"id": iid, "subject": "s", "status": "신규", "description": bodies.get(int(iid), plan)}

    def noter(iid, *, notes: str = "", status_name: str = "", done_ratio=None):
        globals_notes.append((iid, notes, status_name))
        return "레드마인 갱신"

    def updater(iid, *, description: str, notes: str):
        bodies[int(iid)] = description
        globals_notes.append((iid, notes, ""))
        return "레드마인 갱신"
    globals_notes = notes
    try:
        proots = tmp / "projects"
        for n in ("AXCluster", "NS"):
            (proots / n).mkdir(parents=True)
        (proots / "projects.yaml").write_text(
            "version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n- NS\n", encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(proots)
        twin = proots / "AXCluster"
        # `#933` — 마감은 프로젝트의 Gitea 저장소(`track.bare_path`)에서 범위를 확인한다. 실제 임시 저장소를 둔다.
        from master.test_issue_infra import _mkrepo
        _git, c1, c2, c3, side = _mkrepo(tmp / "bare")
        (twin / "config.yaml").write_text(
            f"version: 1\nname: AXCluster\ntrack:\n  bare_path: {tmp / 'bare' / '.git'}\n  branch: main\n",
            encoding="utf-8")
        # #1239 — 원격 진입점은 issue_remote 에서 기본값을 찾는다(본문은 issue_infra 의 body_reader 도 쓴다) — 둘 다 바꾼다
        with patch.object(INF, "default_getter", getter), patch.object(INF, "default_noter", noter), \
                patch.object(IR, "default_getter", getter), patch.object(IR, "default_noter", noter), \
                patch.object(PT, "_default_getter", getter), patch.object(PT, "_default_updater", updater):
            c, _m, req_t, wrk_t = _live_queue(tmp)
            H = {"Authorization": f"Bearer {req_t}"}
            body = {"project": "AXCluster", "issue_id": 7}
            route_fields = {
                "/api/v1/issue/finish": {"base": "a" * 40, "end": "b" * 40, "hashes": ["b" * 40]},
                "/api/v1/plan/set": {"tasks": [{"id": "T1", "goal": "한다"}], "why": "검사"},
                "/api/v1/plan/transition": {"task_id": "T1", "to": "작업중"},
            }
            for r in ISSUE_ROUTES:
                route_body = {**body, **route_fields.get(r, {})}
                st = c.post(r, json=route_body, headers={"Authorization": f"Bearer {wrk_t}"}).status_code
                check(f"[중요] worker 토큰 {r} → 403", st == 403, str(st))
                st = c.post(r, json=route_body).status_code
                check(f"무토큰 {r} → 401", st == 401, str(st))
                untagged_body = {k: v for k, v in route_body.items() if k != "project"}
                j = c.post(r, json=untagged_body, headers=H).json()
                check(f"[중요] 태그 없음 {r} → no_project_tag", j.get("status") == "no_project_tag", str(j)[:160])
                j = c.post(r, json={**route_body, "project": "NS"}, headers=H).json()
                check(f"[중요] 비마운트 {r} → not_mounted", j.get("status") == "not_mounted", str(j)[:160])
            check("거절은 잠금 파일을 만들지 않았다", not IL.state_path(twin).exists() and not notes)
            r = c.post("/api/v1/issue/start/x", json=body, headers=H)
            check("[중요] 하위 경로는 스코프 밖 → 403 (정확 일치)", r.status_code == 403, str(r.status_code))
            r = c.post("/api/v1/issue/start", json={**body, "nope": 1}, headers=H)
            check("모르는 키 → 422", r.status_code == 422, str(r.status_code))

            j = c.post("/api/v1/plan/start", json=body, headers=H).json()
            check("plan/start → 판정 next · 프로젝트 7단계", j.get("verdict") == "next"
                  and j.get("project") == "AXCluster", str(j)[:200])
            j = c.post("/api/v1/issue/start", json={**body, "check_only": True}, headers=H).json()
            check("issue/start check_only → ok · free · 쓰기 0", j.get("ok") and j.get("lock_state") == "free"
                  and not notes, str(j)[:200])
            j = c.post("/api/v1/issue/start", json={**body, "branch": "issue/7", "start_rev": "a" * 40},
                       headers=H).json()
            check("[중요] issue/start → 마운트 트윈 잠금 · 시작 노트", j.get("ok") and (IL.current(twin) or {}).get("issue_id") == 7
                  and any("a" * 40 in n[1] for n in notes), str(j)[:300])
            check("흐름 로그가 그 트윈의 issue_flow.jsonl 에", (twin / "issue_flow.jsonl").is_file())
            j = c.post("/api/v1/plan/transition", json={"project": "AXCluster", "issue_id": 8, "task_id": "T1",
                                                        "to": "작업중"}, headers=H).json()
            check("[중요] 다른 일감 「작업중」 → plan_refused(#7 잠금 · 그 트윈)", j.get("ok") is False
                  and j.get("status") == "plan_refused" and "#7" in j.get("why", ""), str(j)[:300])
            j = c.post("/api/v1/plan/transition", json={**body, "task_id": "T1", "to": "작업중"}, headers=H).json()
            check("plan/transition 같은 일감 → ok", j.get("ok") and j.get("to") == "작업중", str(j)[:200])
            j = c.post("/api/v1/plan/set", json={**body, "tasks": [{"id": "T1", "goal": "한다"},
                                                                   {"id": "T2", "goal": "더"}], "why": "추가"},
                       headers=H).json()
            check("plan/set → ok · T2 추가", j.get("ok") and j.get("added") == ["T2"], str(j)[:200])
            j = c.post("/api/v1/plan/set", json={**body, "tasks": [{"id": "T1", "goal": "x", "state": "완료"}],
                                                 "why": "옆문"}, headers=H).json()
            check("plan/set 상태 옆문 → plan_refused", j.get("ok") is False and j.get("status") == "plan_refused",
                  str(j)[:200])
            j = c.post("/api/v1/issue/pause", json={**body, "end": "b" * 40}, headers=H).json()
            check("issue/pause → ok · 보류", j.get("ok") and 7 in IL.paused(twin), str(j)[:200])
            j = c.post("/api/v1/issue/start", json={**body, "branch": "issue/7", "start_rev": "a" * 40},
                       headers=H).json()
            check("issue/start(보류) → resumed", j.get("ok") and j.get("resumed"), str(j)[:200])
            n_notes = len(notes)
            j = c.post("/api/v1/issue/finish", json={**body, "base": "a" * 40, "end": "c" * 40,
                                                     "hashes": ["b" * 40, "c" * 40], "subjects": ["하나", "둘"]},
                       headers=H).json()
            check("🔴 #933 issue/finish 없는 해시 → 200 + ok:false(verify) · 잠금·추적·노트 무변경",
                  j.get("ok") is False and j.get("step") == "verify" and j.get("verify") == "mismatch"
                  and (IL.current(twin) or {}).get("issue_id") == 7 and IT.current(twin, 7) is None and len(notes) == n_notes,
                  str(j)[:300])
            j = c.post("/api/v1/issue/finish", json={**body, "base": c1, "end": side}, headers=H).json()
            check("#933 issue/finish main 밖 end → verify 거절", j.get("ok") is False and j.get("step") == "verify",
                  str(j)[:200])
            j = c.post("/api/v1/issue/finish", json={**body, "base": c1, "end": c3, "check_only": True},
                       headers=H).json()
            check("#933 issue/finish check_only → git 도출 · 쓰기 0", j.get("ok") and j.get("check_only")
                  and [x[:40] for x in j.get("commits", [])] == [c2, c3] and (IL.current(twin) or {}).get("issue_id") == 7
                  and IT.current(twin, 7) is None and len(notes) == n_notes, str(j)[:300])
            j = c.post("/api/v1/issue/finish", json={**body, "base": c1, "end": c3}, headers=H).json()
            check("[중요] issue/finish(end 만 · 해시 생략) → 등록 · 잠금 해제 · 리뷰 요청 노트", j.get("ok")
                  and j.get("registered") and j.get("lock_released") and IL.current(twin) is None
                  and [h["sha"] for h in (IT.current(twin, 7) or {}).get("hashes", [])] == [c2, c3]
                  and notes[-1][1].startswith("리뷰 요청:") and "셋째 커밋" in notes[-1][1], str(j)[:300])
            j = c.post("/api/v1/issue/finish", json={**body, "base": c1, "end": c3,
                                                     "hashes": [c3, c2]}, headers=H).json()
            check("issue/finish 범위 어긋남 → 200 + ok:false(span)", j.get("ok") is False and j.get("step") == "span",
                  str(j)[:200])
            j = c.post("/api/v1/issue/start", json={**body, "branch": "issue/7", "start_rev": "a" * 40},
                       headers=H).json()
            j = c.post("/api/v1/issue/cancel", json=body, headers=H).json()
            check("issue/cancel 미리보기 → 쓰기 0", j.get("ok") and j.get("confirmed") is False
                  and (IL.current(twin) or {}).get("issue_id") == 7, str(j)[:200])
            j = c.post("/api/v1/issue/cancel", json={**body, "confirm": True, "delete_branch": True,
                                                     "commits": ["d" * 40 + " 하나"]}, headers=H).json()
            check("issue/cancel 승인 → 해제 · 삭제 허용", j.get("ok") and j.get("branch_delete_allowed")
                  and IL.current(twin) is None, str(j)[:200])
            check("NS 트윈은 그대로", not (proots / "NS" / "issue_lock.json").exists())
            # 🔴 `#931` — `requester: master` 프로젝트는 일감 넷이 거절되고 플랜 대행은 그대로다 (실물 앱)
            j = c.post("/api/v1/issue/start", json={**body, "branch": "issue/7", "start_rev": "a" * 40},
                       headers=H).json()
            check("#931 준비 — 요청자 프로젝트일 때 잡은 잠금", j.get("ok") and (IL.current(twin) or {}).get("issue_id") == 7,
                  str(j)[:200])
            cfg_text = (twin / "config.yaml").read_text(encoding="utf-8")
            (twin / "config.yaml").write_text(cfg_text + "requester: master\n", encoding="utf-8")
            lock_before, n_notes = IL.state_path(twin).read_text(encoding="utf-8"), len(notes)
            track_before = (twin / "issue_track.json").read_text(encoding="utf-8")
            for r, extra, tool in (
                    ("/api/v1/issue/start", {"branch": "issue/7", "start_rev": "a" * 40}, "issue_start_tool"),
                    ("/api/v1/issue/start", {"check_only": True}, "issue_start_tool"),
                    ("/api/v1/issue/finish", {"base": c1, "end": c3}, "issue_finish_tool"),
                    ("/api/v1/issue/finish", {"base": c1, "end": c3, "check_only": True}, "issue_finish_tool"),
                    ("/api/v1/issue/pause", {"end": "b" * 40}, "issue_pause_tool"),
                    ("/api/v1/issue/cancel", {"confirm": True}, "issue_cancel_tool")):
                resp = c.post(r, json={**body, **extra}, headers=H)
                j = resp.json()
                check(f"🔴 #931 requester: master {r} {sorted(extra)} → 200 + ok:false(requester) · {tool} 안내",
                      resp.status_code == 200 and j.get("ok") is False and j.get("step") == "requester"
                      and f"ax-projects:{tool}" in j.get("why", ""), str(j)[:300])
            check("🔴 #931 거절 뒤 잠금·추적·노트 무변경",
                  IL.state_path(twin).read_text(encoding="utf-8") == lock_before and len(notes) == n_notes
                  and (twin / "issue_track.json").read_text(encoding="utf-8") == track_before)
            j = c.post("/api/v1/plan/start", json=body, headers=H).json()
            check("#931 requester: master 여도 plan/start 는 통과", j.get("ok") is not False
                  and j.get("project") == "AXCluster" and j.get("step") != "requester", str(j)[:200])
            # [주의] 깨진 config 는 여기까지 오지 않는다 — 마운트 관문(`_mount_gate` → `paths.resolve`)이 먼저
            #    읽다가 예외를 낸다(기존 동작). 판정 실패의 거절(fail-closed)은 `test_issue_infra.t_requester` 가 본다.
            (twin / "config.yaml").write_text(cfg_text, encoding="utf-8")
            j = c.post("/api/v1/issue/start", json={**body, "check_only": True}, headers=H).json()
            check("#931 설정을 되돌리면 다시 통과(요청자 프로젝트)", j.get("ok") and j.get("lock_state") == "active",
                  str(j)[:200])
    finally:
        if old_root is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old_root
        shutil.rmtree(tmp, ignore_errors=True)


def test_wayfinder_node_ticket_live() -> None:
    """실제 AX 앱과 워커 호출을 통과시키고 외부 Redmine만 대역으로 둔다."""
    import tempfile
    import time
    from unittest.mock import patch

    from client.runtime import client_mcp
    from master import issue_lock, redmine
    from master.auth import auth_headers, issue_node_ticket_grant

    iid = 1037
    base = f"/api/v1/wayfinder/issue/{iid}"
    description = "## 스펙\n계약\n## 플랜\n검증\n<!-- ax:node v=1 root=1008 type=작업 -->"
    notes = []

    def sender(method, url, payload=None):
        if method == "PUT":
            assert set(payload["issue"]) == {"notes"}, payload
            notes.append({"notes": payload["issue"]["notes"]})
            return {}
        return {"issue": {"id": iid, "parent": {"id": 1008}, "description": description,
                          "journals": [{"notes": "비공개", "private_notes": True}, *notes]}}

    with tempfile.TemporaryDirectory(prefix="ax-node-ticket-test-") as tmp:
        c, master, requester, worker = _live_queue(Path(tmp))
        lock_root = Path(tmp) / "node-locks"
        old = issue_lock.reserve_node(lock_root, iid, root_id=1008, worker="worker-2")["record"]
        H = auth_headers(issue_node_ticket_grant(master, iid, "worker-2",
                                               assignment_id=old["assignment_id"], expires_at=int(time.time()) + 60))

        def api(method, path, payload):
            return c.request(method, path, headers=H, json=payload).json()

        with patch.object(issue_lock, "default_root", return_value=lock_root), \
                patch.object(redmine, "api_key", return_value="test-key"), \
                patch.object(redmine, "_request", side_effect=lambda method, url, _key, payload=None, **kw:
                             sender(method, url, payload)):
            r = client_mcp.dispatch_tool("wayfinder_get_node_ticket", {"issue_id": iid}, api=api)
            check("#1037 배정 노드 티켓의 스펙·플랜 읽기, 비공개 노트 제외",
                  r.get("description") == description and r.get("journals") == [], str(r))
            check("#1133 플랜 대상이 없으면 health_warnings 빈 목록", r.get("health_warnings") == [], str(r)[:200])
            from master import health_warnings as _HW
            warn = [{"file": "a.py", "label": "H3", "reason": "섞는다"}]
            with patch.object(_HW, "ticket_warnings", return_value={"health_warnings": warn}):
                r2 = c.get(base, headers=H).json()
            check("#1133 노드 티켓 응답에 확정 H 가 실린다", r2.get("health_warnings") == warn
                  and r2.get("description") == description, str(r2)[:200])
            out = client_mcp.dispatch_tool("wayfinder_append_node_note", {"issue_id": iid, "notes": "검증 성공"}, api=api)
            check("#1037 배정 권한으로 노트 추가", out == {"ok": True, "issue_id": iid, "worker": "worker-2"}, str(out))
            r = c.get(base, headers=H).json()
            check("#1037 같은 티켓에서 서명된 워커와 노트 되읽기",
                  [j["notes"] for j in r.get("journals", [])] == ["[Wayfinder worker: worker-2]\n검증 성공"], str(r))
            for body in ({"notes": "x", "status_name": "완료"}, {"notes": "x", "description": "교체"},
                         {"notes": "x", "done_ratio": 100}, {"notes": " "}):
                res = c.post(base + "/note", headers=H, json=body)
                check("#1037 허용되지 않은 노트 요청 거절", res.status_code == 422 and len(notes) == 1, str(res.status_code))
            check("#1037 다른 티켓·공용 워커 토큰·일반 쓰기 경로 거절",
                  c.get(base.replace("1037", "1038"), headers=H).status_code == 403
                  and c.get(base, headers=auth_headers(worker)).status_code == 403
                  and c.post("/api/v1/redmine/note", headers=H, json={}).status_code == 403)
            res = c.get(f"/api/v1/redmine/issue/{iid}", headers=auth_headers(requester))
            check("#1037 기존 요청자 조회는 종전대로", res.status_code == 200
                  and res.json()["journals"][0]["notes"] == "비공개")
            with patch.object(redmine, "get_issue", return_value={"id": iid, "description": "일반 일감"}):
                check("#1037 권한이 있어도 노드 표지 없는 일감은 거절", c.get(base, headers=H).status_code == 403)
            for state in (issue_lock.NODE_REVIEW, issue_lock.NODE_REWORK):
                issue_lock.advance_node_assignment(lock_root, iid, assignment_id=old["assignment_id"],
                                                   to=state, by="master", why="검증")
            new = issue_lock.reserve_node(lock_root, iid, root_id=1008, worker="worker-3")["record"]
            H2 = auth_headers(issue_node_ticket_grant(master, iid, "worker-3",
                                                      assignment_id=new["assignment_id"], expires_at=int(time.time()) + 60))
            stale = c.post(base + "/note", headers=H, json={"notes": "이전 워커의 늦은 기록"})
            check("#1050 재배정 뒤 이전 권한은 만료 전이어도 쓰기 0",
                  stale.status_code == 403 and len(notes) == 1, stale.text)
            current = c.post(base + "/note", headers=H2, json={"notes": "새 배정의 기록"})
            check("#1050 재배정 뒤 새 워커만 같은 티켓에 기록",
                  current.status_code == 200 and len(notes) == 2 and "worker-3" in notes[-1]["notes"], current.text)


def test_wayfinder_node_start_submit_live() -> None:
    """`#1050` T2 — 실제 앱·실제 git 저장소로 원격 착수·결과 제출을 돈다. Redmine 만 대역이다.

    작성 계열은 배정의 family(발주 지휘자 모드)에서만 오고, 커밋 범위는 서버가 저장소에서 직접 구한다.
    """
    import subprocess
    import tempfile
    import time
    from unittest.mock import patch

    from client.runtime import client_mcp
    from types import SimpleNamespace

    from master import issue_infra, issue_lock, plan_block, redmine, spec_block, wayfinder_project
    from master.auth import auth_headers, issue_node_ticket_grant

    iid, root_id = 1050, 1008
    resolved = []   # #1095 — node_git 이 배정 Root 로 프로젝트를 해석한다
    base = f"/api/v1/wayfinder/issue/{iid}"
    spec = "\n".join(f"## {h}\n승인된 내용" for h in ("문제", "분류", "관측", "범위", "완료 조건", "열린 결정"))
    approved = plan_block.append(
        spec_block.put(f"노드\n\n<!-- ax:node v=1 root={root_id} type=작업 -->\n", spec),
        [plan_block.IssuePlanTask("T1", "대기", "구현")],
        checklist=[plan_block.IssuePlanCheck("C1", "미확인", "검사")])
    state = {"description": approved}
    notes = []

    def sender(method, url, payload=None):
        if method == "PUT":
            assert set(payload["issue"]) == {"notes"}, payload
            notes.append(payload["issue"]["notes"])
            return {}
        return {"issue": {"id": iid, "parent": {"id": root_id}, "description": state["description"],
                          "journals": []}}

    def run(*args, cwd):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    with tempfile.TemporaryDirectory(prefix="ax-node-start-test-") as tmp:
        tmp = Path(tmp)
        bare, work = tmp / "repo.git", tmp / "work"
        run("init", "--bare", "-b", "main", str(bare), cwd=tmp)
        run("clone", str(bare), str(work), cwd=tmp)
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid")):
            run("config", key, value, cwd=work)
        (work / "a.txt").write_text("a\n")
        run("add", "a.txt", cwd=work)
        run("commit", "-m", "기준", cwd=work)
        run("push", "origin", "HEAD:main", cwd=work)
        main_tip = run("rev-parse", "HEAD", cwd=work)
        git = lambda *a: issue_infra._run_git(str(bare), *a)

        c, master, _, _ = _live_queue(tmp)
        lock_root = tmp / "node-locks"

        def grant_for(record):
            return auth_headers(issue_node_ticket_grant(master, iid, record["worker"],
                                                        assignment_id=record["assignment_id"],
                                                        expires_at=int(time.time()) + 60))

        with patch.object(issue_lock, "default_root", return_value=lock_root), \
                patch.object(issue_infra, "span_source", return_value=(git, str(bare), "main")) as span, \
                patch.object(wayfinder_project, "for_root",
                             side_effect=lambda rid, **kw: resolved.append(rid) or SimpleNamespace(name="Proj1095")), \
                patch.object(redmine, "api_key", return_value="test-key"), \
                patch.object(redmine, "_request", side_effect=lambda method, url, _key, payload=None, **kw:
                             sender(method, url, payload)):
            bare_rec = issue_lock.reserve_node(lock_root, iid, root_id=root_id, worker="worker-2")["record"]
            res = c.post(base + "/start", headers=grant_for(bare_rec), json={})
            check("#1050 작성 계열 없는 배정은 착수 거절 · 노트 0",
                  res.status_code == 409 and "family" in res.text and not notes, res.text)
            for to in (issue_lock.NODE_REVIEW, "finished"):
                issue_lock.advance_node_assignment(lock_root, iid, assignment_id=bare_rec["assignment_id"],
                                                   to=to, by="master", why="검사 정리")

            nochild = issue_lock.reserve_node(lock_root, iid, root_id=root_id, worker="worker-2",
                                              family="codex")["record"]
            res = c.post(base + "/start", headers=grant_for(nochild), json={})
            check("#1068 자식 브랜치 없이 예약된 배정은 착수 거절 · 노트 0",
                  res.status_code == 409 and "child branch" in res.text and not notes, res.text)
            for to in (issue_lock.NODE_REVIEW, "finished"):
                issue_lock.advance_node_assignment(lock_root, iid, assignment_id=nochild["assignment_id"],
                                                   to=to, by="master", why="검사 정리")
            # `#1068` — 발주가 Root 와 사이클 자식을 만든다(여기서는 bare 에 직접 세운다)
            root_br, branch = f"wayfinder/{root_id}/root", f"wayfinder/{root_id}/r1/n{iid}"
            run("push", "origin", f"{main_tip}:refs/heads/{root_br}", cwd=work)
            rec = issue_lock.reserve_node(lock_root, iid, root_id=root_id, worker="worker-2", family="codex",
                                          cycle=1, child_branch=branch, child_base=main_tip)["record"]
            H = grant_for(rec)
            api = lambda method, path, payload: c.request(method, path, headers=H, json=payload).json()
            res = c.post(base + "/start", headers=H, json={"family": "claude"})
            check("#1050 착수 입력에 자기신고 계열을 실으면 거절", res.status_code == 422 and not notes, res.text)
            state["description"] = spec_block.put(f"<!-- ax:node v=1 root={root_id} type=작업 -->\n", spec)
            res = c.post(base + "/start", headers=H, json={})
            check("#1050 승인 플랜이 없으면 착수 거절 · 노트 0",
                  res.status_code == 409 and "plan" in res.text and not notes, res.text)
            state["description"] = approved

            res = c.post(base + "/submit", headers=H, json={"summary": "검사 통과"})
            check("#1050 착수 전 제출 거절", res.status_code == 409 and not notes, res.text)
            res = c.post(base + "/start", headers=H, json={})
            check("#1068 배정된 자식 브랜치가 저장소에 없으면 착수 거절 · 노트 0",
                  res.status_code == 409 and "missing" in res.text and not notes, res.text)
            run("push", "origin", f"{main_tip}:refs/heads/{branch}", cwd=work)
            started = client_mcp.dispatch_tool("wayfinder_node_start", {"issue_id": iid}, api=api)
            check("#1068 착수: 발주가 정한 사이클 자식 브랜치·Root 기준 리비전·배정 계열",
                  started == {"ok": True, "already": False, "issue_id": iid, "branch": branch,
                              "start_rev": main_tip, "family": "codex"} and len(notes) == 1
                  and "작성 계열 codex" in notes[0] and branch in notes[0], str(started))
            again = client_mcp.dispatch_tool("wayfinder_node_start", {"issue_id": iid}, api=api)
            check("#1050 같은 배정의 재착수는 처음 값 · 노트 추가 0",
                  again["already"] and again["start_rev"] == main_tip and len(notes) == 1, str(again))

            res = c.post(base + "/submit", headers=H, json={"summary": "검사 통과"})
            check("#1050 브랜치를 push 하기 전 제출 거절", res.status_code == 409 and len(notes) == 1, res.text)
            run("fetch", "origin", cwd=work)
            run("switch", "-c", branch, f"origin/{branch}", cwd=work)
            for name in ("b.txt", "c.txt"):
                (work / name).write_text(name)
                run("add", name, cwd=work)
                run("commit", "-m", f"{name} 추가", cwd=work)
            run("push", "origin", branch, cwd=work)
            want = run("rev-list", "--reverse", f"{main_tip}..HEAD", cwd=work).split()
            res = c.post(base + "/submit", headers=H, json={"summary": "검사 통과", "hashes": want})
            check("#1050 제출에 자기신고 해시를 실으면 거절", res.status_code == 422 and len(notes) == 1, res.text)
            out = client_mcp.dispatch_tool("wayfinder_node_submit",
                                           {"issue_id": iid, "summary": "test_x 3/3 rc0"}, api=api)
            stored = issue_lock.node_assignments(lock_root)[iid]
            check("#1050 제출: 범위를 저장소에서 구하고 배정 결과에 계열·범위·요약을 남긴다",
                  out.get("hashes") == want and out.get("end") == want[-1] and out.get("family") == "codex"
                  and stored["result"]["hashes"] == want and stored["result"]["authors"] == ["codex"]
                  and stored["result"]["summary"] == "test_x 3/3 rc0" and stored["state"] == issue_lock.NODE_RUNNING
                  and len(notes) == 2 and "커밋 2건" in notes[1] and "test_x 3/3 rc0" in notes[1], str(out))

            for to in (issue_lock.NODE_REVIEW, issue_lock.NODE_REWORK):
                issue_lock.advance_node_assignment(lock_root, iid, assignment_id=rec["assignment_id"],
                                                   to=to, by="master", why="검사")
            branch2 = f"wayfinder/{root_id}/r2/n{iid}"
            run("push", "origin", f"{want[-1]}:refs/heads/{root_br}", cwd=work)      # Root 가 전진했다
            run("push", "origin", f"{want[-1]}:refs/heads/{branch2}", cwd=work)
            new = issue_lock.reserve_node(lock_root, iid, root_id=root_id, worker="worker-3", family="claude",
                                          cycle=2, child_branch=branch2, child_base=want[-1])["record"]
            stale = [c.post(base + suffix, headers=H, json=body).status_code
                     for suffix, body in (("/start", {}), ("/submit", {"summary": "늦은 제출"}))]
            check("#1050 재배정 뒤 이전 권한의 착수·제출은 쓰기 0",
                  stale == [403, 403] and len(notes) == 2, str(stale))
            H3 = grant_for(new)
            res = c.post(base + "/start", headers=H3, json={})
            check("#1068 다음 사이클 재배정 착수는 전진한 Root 에서 갈라진 새 자식 브랜치",
                  res.status_code == 200 and res.json()["start_rev"] == want[-1]
                  and res.json()["branch"] == branch2
                  and res.json()["family"] == "claude" and len(notes) == 3, res.text)
            check("#1095 node_git 은 배정 Root 로 프로젝트를 해석해 그 프로젝트 저장소를 연다",
                  resolved and set(resolved) == {root_id}
                  and {call.args[0] for call in span.call_args_list} == {"Proj1095"}, f"{resolved} {span.call_args_list}")
            with patch.object(wayfinder_project, "for_root",
                              side_effect=wayfinder_project.RootProjectRefused("Root 프로젝트 X 가 마운트되어 있지 않다")):
                before = len(notes)
                res = c.post(base + "/submit", headers=H3, json={"summary": "비마운트"})
            check("#1095 Root 프로젝트 거절이면 409 · 쓰기 0",
                  res.status_code == 409 and "마운트" in res.text and len(notes) == before, res.text)


if __name__ == "__main__":
    for fn in (test_server_actually_compiles, test_every_route_declared, test_undeclared_is_an_error,
               test_models_carry_the_tag, test_reject_shape,
               test_stamp_check_does_not_use_mount, test_twin_writers_are_gated,
               test_gates_are_actually_wired, test_claim_filters_by_project,
               test_untagged_is_rejected_on_write_surfaces, test_path_normalization,
               test_senders_are_wired, test_usage_route_live, test_ledger_routes_live, test_issue_routes_declared,
               test_mount_gate_returns_request_local_project, test_http_route_contract,
               test_issue_routes_live, test_wayfinder_node_ticket_live,
               test_wayfinder_node_start_submit_live):
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_tagging: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
