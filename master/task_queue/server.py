"""AX 작업 큐와 요청자 API를 제공한다.

HTTP 모드는 작업 큐, 프로젝트 도구 대행, 리뷰·플랜·건강도 번호의 `/fixes`를 제공한다.
MCP stdio 모드는 큐 도구를 제공하고, CLI에는 큐 상태·작업 목록 조회도 있다.
"""
import sys
import json
import threading
from pathlib import Path

from .models import _VALID_DIRECTIVES
# `#1229` — _tasks_snapshot 은 routes_core 가 쓰고, 검사가 server 모듈 이름으로 부른다(SV._tasks_snapshot)
from .persistence import (
    TaskIndex, _project_root, _tasks_dir, _tq_log,
    _bootstrap_log_rotation, _tasks_snapshot
)
from .logic import admin_reset, recover_stuck_works, reverify_task
from ..auth import BearerAuthMiddleware, auth_headers, load_token
from .reclaim import _verify_loop, _reclaim_loop



# ─────────────────────────────────────────
# HTTP 서버 (--serve)
# ─────────────────────────────────────────

def _run_http_server(root: Path, port: int, host: str, lease_seconds: int = 1200):
    from fastapi import FastAPI
    import uvicorn

    from .gates import ServerContext

    # 데몬 부팅 — 기존 동일-날짜 로그가 있으면 _N 접미사로 백업 후 새 파일 생성
    _bootstrap_log_rotation(root)

    app = FastAPI(title="task_queue")

    # [중요] 인증 (PLAN §9.5.6). 토큰이 없으면 여기서 예외가 나고 데몬이 뜨지 않는다.
    #    `/api/v1/health` 는 work/task 개수를 드러내므로 **인증 뒤에** 둔다.
    _auth_token = load_token()

    idx = TaskIndex(root)
    idx.rebuild()
    ctx = ServerContext(root, idx)
    _tq_log(f"[serve] starting on {host}:{port}, root={root}, indexed works={len(idx.works)} tasks={len(idx.tasks)}", root)

    # 부팅 시 stuck work 자동 복구 — 이전 버전이 failed task 때문에 ready_for_review 로
    # flip 못했던 work 들을 새 terminal-카운트 로직으로 회복. 1회성, lock 안에서 빠르게.
    recovered = recover_stuck_works(idx)
    if recovered:
        _tq_log(f"[boot-recover] {len(recovered)}개 stuck work 자동 복구 트리거: {recovered}", root)

    stop_event = threading.Event()
    reclaim_thread = threading.Thread(
        target=_reclaim_loop, args=(idx, lease_seconds, 30, stop_event), daemon=True
    )
    reclaim_thread.start()
    # 자동 verify 데몬 — submitted 가 쌓이면 30초마다 master_orch --verify-all 호출
    verify_thread = threading.Thread(
        target=_verify_loop, args=(idx, 30, stop_event), daemon=True
    )
    verify_thread.start()

    # `#1229` — core 라우트 18개(livez·health·tasks·status·admin·workers)는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_core
    routes_core.register(app, ctx)

    # `#1227` — works·history·usage·signals 라우트 12개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_works
    routes_works.register(app, ctx)

    # `#1225` — redmine 대행 라우트 11개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_redmine
    routes_redmine.register(app, ctx)

    # `#1222` — 웨이파인더 노드 티켓 라우트 4개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_wayfinder
    routes_wayfinder.register(app, ctx)

    # `#1386` — 분산 작업 하위 티켓 라우트 5개
    from . import routes_work_ticket
    routes_work_ticket.register(app, ctx)

    # `#1226` — 일감 흐름·플랜·인터뷰 대행 라우트 15개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_issue_plan
    routes_issue_plan.register(app, ctx)

    # `#1228` — ontology·workshops·thesaurus 라우트 22개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_ontology
    routes_ontology.register(app, ctx)

    # `#1223` — fixes·anti_patterns·recipes 라우트 8개는 도메인 모듈에 선언한다(`#1218` D1·D2)
    from . import routes_fixes
    routes_fixes.register(app, ctx)

    print(f"task_queue serving at http://{host}:{port} (root={root})")
    try:
        # [중요] 라우트를 전부 등록한 **뒤** 감싼다.
        # 역할 스코프 토큰 (소 3.8.2) — requester 토큰 파일이 있으면 그 스코프의 경로가
        # 열린다. 없으면 닫힌 것이다(fail-closed) — 서비스는 그대로 뜬다(뷰 토큰과 같은 결).
        from ..auth import REQUESTER_SCOPE, WORKER_SCOPE, load_role_token
        _scoped = []
        for _role, _scope in (("requester", REQUESTER_SCOPE), ("worker", WORKER_SCOPE)):
            _tok = load_role_token(_role)
            if _tok:
                _scoped.append((_tok, _scope))
        uvicorn.run(BearerAuthMiddleware(app, _auth_token, scoped=tuple(_scoped), node_ticket_grants=True),
                    host=host, port=port, log_level="info")
    finally:
        stop_event.set()


# ─────────────────────────────────────────
# CLI
# ─────────────────────────────────────────

def _cli_status(root: Path):
    idx = TaskIndex(root)
    idx.rebuild()
    print(f"Root: {root}")
    print(f"Works: {len(idx.works)}, Tasks: {len(idx.tasks)}")
    by_status: dict[str, int] = {}
    for t in idx.tasks.values():
        s = t.get("status", "unknown")
        by_status[s] = by_status.get(s, 0) + 1
    for s in ("pending", "claimed", "submitted", "verified", "failed",
              "awaiting_dependency", "cancelled", "stuck"):
        print(f"  {s:24s}: {by_status.get(s, 0)}")


def _cli_reset(root: Path, purge: bool = False, port: int = 8101, cleanup_branches: bool = False):
    """task_queue 비우기 + (선택) feature/worker 브랜치 삭제. 데몬 떠있으면 HTTP, 아니면 직접."""
    payload = {"purge": purge, "cleanup_branches": cleanup_branches}
    try:
        import urllib.request as _ur
        body = json.dumps(payload).encode("utf-8")
        req = _ur.Request(f"http://localhost:{port}/api/v1/admin/reset",
                          data=body, headers={"Content-Type": "application/json", **auth_headers()},
                          method="POST")
        with _ur.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            print(f"[via daemon @{port}] {json.dumps(result, ensure_ascii=False, indent=2)}")
            return
    except Exception:
        pass
    print(f"[direct] daemon not responding on :{port}, performing file ops directly")
    idx = TaskIndex(root)
    idx.rebuild()
    result = admin_reset(idx, purge=purge, cleanup_branches=cleanup_branches)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _cli_reverify(root: Path, task_id: str, port: int = 8101):
    """failed → submitted flip. 데몬 떠있으면 HTTP, 아니면 직접 디스크."""
    try:
        import urllib.request as _ur
        body = json.dumps({}).encode("utf-8")
        req = _ur.Request(f"http://localhost:{port}/api/v1/tasks/{task_id}/reverify",
                          data=body, headers={"Content-Type": "application/json", **auth_headers()},
                          method="POST")
        with _ur.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            print(f"[via daemon @{port}] {json.dumps(result, ensure_ascii=False, indent=2)}")
            return
    except Exception:
        pass
    print(f"[direct] daemon not responding on :{port}, performing file ops directly")
    idx = TaskIndex(root)
    idx.rebuild()
    result = reverify_task(idx, task_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _cli_send_directive(worker_id: str, directive: str, port: int = 8101):
    """관리자 → 데몬 → 워커 directive push. 데몬 떠있어야 함 (in-memory 큐)."""
    if directive not in _VALID_DIRECTIVES:
        print(f"invalid directive: {directive} (allowed: {','.join(_VALID_DIRECTIVES)})")
        sys.exit(2)
    try:
        import urllib.request as _ur
        body = json.dumps({"directive": directive}).encode("utf-8")
        req = _ur.Request(f"http://localhost:{port}/api/v1/admin/workers/{worker_id}/directive",
                          data=body, headers={"Content-Type": "application/json", **auth_headers()},
                          method="POST")
        with _ur.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as e:
        print(f"daemon not responding on :{port} or push failed: {e}")
        print("note: directive 큐는 in-memory 라 데몬 떠있어야 동작함 · "
              "그 워커에 도는 조각이 없으면 409 로 거절된다(#344)")
        sys.exit(1)


def _cli_list_workers(port: int = 8101):
    try:
        import urllib.request as _ur
        _req = _ur.Request(f"http://localhost:{port}/api/v1/admin/workers",
                           headers=auth_headers())
        with _ur.urlopen(_req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        rows = result.get("workers") or []
        if not rows:
            print("(no known workers)")
            return
        print(f"{'worker_id':<32s} {'last_seen':<26s} {'active':<10s} pending")
        for r in rows:
            print(f"{r['worker_id']:<32s} {(r.get('last_seen') or '-'):<26s} "
                  f"{','.join(r.get('active_tasks') or []) or '-':<10s} "
                  f"{','.join(r.get('directives_pending') or []) or '-'}")
    except Exception as e:
        print(f"daemon not responding on :{port}: {e}")
        sys.exit(1)


def _cli_list(root: Path, status: str = ""):
    idx = TaskIndex(root)
    idx.rebuild()
    tasks = list(idx.tasks.values())
    if status:
        tasks = [t for t in tasks if t.get("status") == status]
    if not tasks:
        print("(no tasks)")
        return
    tasks.sort(key=lambda t: (t.get("work_id", ""),
                              int(t.get("hierarchy_level", 0)),
                              t.get("created", "")))
    for t in tasks:
        target = t.get("target_file") or t.get("header_file") or "-"
        print(f"  {t.get('task_id','-'):10s} {t.get('status','-'):20s} "
              f"L{t.get('hierarchy_level',0)} work={t.get('work_id','-'):28s} "
              f"target={target}")


def main():
    args = sys.argv[1:]
    if not args:
        # MCP stdio 모드 — Claude Code 가 자식 프로세스로 spawn
        # 부팅 시 1회 rotate (기존 동일-날짜 로그를 _N 으로 백업)
        _bootstrap_log_rotation(_project_root())
        # cold boot 진단용 부팅 완료 로그
        _tq_log(f"[boot] stdio MCP ready (exe={sys.executable})", _project_root())
        # 지연 import — `mcp` 패키지는 stdio 모드에서만 필요하다. systemd 로 도는
        # 주 모드(--serve)가 MCP SDK 미설치로 기동 실패하지 않게 한다.
        from .mcp_server import run_stdio
        run_stdio()
        return
    cmd = args[0]
    if cmd == "--serve":
        if len(args) < 2:
            print("usage: task_queue --serve <project_root> [port=8101] [host=0.0.0.0]")
            sys.exit(1)
        root = Path(args[1]).resolve()
        port = int(args[2]) if len(args) > 2 else 8101
        host = args[3] if len(args) > 3 else "0.0.0.0"
        _run_http_server(root, port, host)
    elif cmd == "--status":
        if len(args) < 2:
            print("usage: task_queue --status <project_root>")
            sys.exit(1)
        _cli_status(Path(args[1]).resolve())
    elif cmd == "--list":
        if len(args) < 2:
            print("usage: task_queue --list <project_root> [status]")
            sys.exit(1)
        root = Path(args[1]).resolve()
        st = args[2] if len(args) > 2 else ""
        _cli_list(root, st)
    elif cmd == "--reset":
        if len(args) < 2:
            print("usage: task_queue --reset <project_root> [--purge] [--cleanup-branches] [--port <port>]")
            print("  기본: <project_root>/.claude/tasks/<work>/* 를 _archive/_purge_<ts>/ 로 이동")
            print("  --purge: archive 없이 완전 삭제")
            print("  --cleanup-branches: archive 대상 work 들의 feature 브랜치 + 모든 worker/* 브랜치 삭제 (로컬 + 원격)")
            print("  --port: 데몬이 8101 외 포트면 명시 (기본 8101)")
            sys.exit(1)
        root = Path(args[1]).resolve()
        purge = "--purge" in args[2:]
        cleanup_branches = "--cleanup-branches" in args[2:]
        port = 8101
        if "--port" in args[2:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_reset(root, purge=purge, port=port, cleanup_branches=cleanup_branches)
    elif cmd == "--reverify":
        if len(args) < 3:
            print("usage: task_queue --reverify <project_root> <task_id> [--port <port>]")
            print("  failed task 를 submitted 로 flip — verify-loop 가 다음 사이클에 재검증.")
            print("  데몬이 떠있으면 HTTP, 아니면 디스크 직접 (이 경우 데몬 재기동 필요).")
            sys.exit(1)
        root = Path(args[1]).resolve()
        task_id = args[2]
        port = 8101
        if "--port" in args[3:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_reverify(root, task_id, port=port)
    elif cmd == "--send-directive":
        if len(args) < 3:
            print("usage: task_queue --send-directive <worker_id> <directive> [--port <port>]")
            print(f"  directive: {' | '.join(_VALID_DIRECTIVES)}")
            sys.exit(1)
        worker_id = args[1]
        directive = args[2]
        port = 8101
        if "--port" in args[3:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_send_directive(worker_id, directive, port=port)
    elif cmd == "--list-workers":
        port = 8101
        if "--port" in args[1:]:
            i = args.index("--port")
            if i + 1 < len(args):
                port = int(args[i + 1])
        _cli_list_workers(port=port)
    else:
        print(f"unknown command: {cmd}")
        print("commands: --serve, --status, --list, --reset, --reverify, --send-directive, --list-workers  (no args = MCP stdio)")
        sys.exit(1)


if __name__ == "__main__":
    main()
