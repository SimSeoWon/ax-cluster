"""요청자 인증을 거치는 지휘 상태 표면. 공개 /api/v1 아래에 쓰기를 놓지 않는다."""
import json
from .register_route import _read_body, _send_json
from ..work import conductor

PATHS = {"/control/orchestration": "GET", "/control/worker-mode": "POST",
         "/control/master-conductor": "POST", "/control/fixes/candidates/dismiss": "POST"}
# `#968` — 8103 리뷰 화면(`/reviews/candidates`)의 일괄 기각 버튼이 부른다. [중요] `/reviews` 는 공개 접두라
#    그 아래 두면 토큰 없이 열린다 — 쓰기는 이 `/control` 아래(요청자 토큰)에만 둔다.
DISMISS_PATH = "/control/fixes/candidates/dismiss"
DISMISS_BY = "web:8103"          # 결정자 표기 (사용자 2026-12-18, #968 D1)


def _dismiss(payload: dict) -> dict:
    """`#968` — 고른 기각 후보를 #967 `dismiss_candidates` 로 넘긴다. 판단은 그쪽 몫이다.

    project 태그를 마운트와 대조한다(`#257` — 태그 없음·비마운트는 200 + ok:false).
    색인 오류는 고정 문구만 돌려준다 — 예외 문자열에 절대 경로가 실려 화면에 그려지지 않게.
    """
    from ..context_search import paths as CP
    from ..context_synth import dismissal_candidates as DC
    from ..context_synth import fix_index as FX
    from ..projects.config import ConfigError
    from ..task_queue import tagging

    items = payload.get("items")
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
        raise ValueError("items 는 번호 문자열 목록이어야 한다 (예: [\"R12-3\"])")
    project = str(payload.get("project") or "").strip()
    if not project:
        try:
            mounted = CP.resolve_mounted_only("").name
        except ConfigError:
            mounted = ""
        print(f"[fix] 웹 일괄 기각 거부 — project 태그 없음 (마운트 {mounted or '-'})", flush=True)
        return tagging.reject_untagged(mounted)
    try:
        paths = CP.resolve_mounted_only(project)
    except ConfigError as e:
        print(f"[fix] 웹 일괄 기각 거부 — {e}", flush=True)
        return tagging.reject(str(e), project=project)
    print(f"[fix] 웹 일괄 기각 요청 {len(items)}건 by={DISMISS_BY} ({paths.name})", flush=True)
    try:
        out = DC.dismiss_candidates(paths.root, items, by=DISMISS_BY,
                                    logf=lambda m: print(f"{m} ({paths.name})", flush=True))
    except FX.FixIndexError as e:
        print(f"[fix] [중요] 웹 일괄 기각 실패 — {e} ({paths.name})", flush=True)
        return {"ok": False, "status": "index_error", "project": paths.name,
                "reason": "기각 기록에 실패했다 — 서버 로그(journalctl -u ax-projects)를 본다"}
    return {**out, "project": paths.name}


class ControlApp:
    def __init__(self, next_app):
        self.next_app = next_app

    async def __call__(self, scope, receive, send):
        path = scope.get("path")
        if scope.get("type") != "http" or path not in PATHS:
            return await self.next_app(scope, receive, send)
        if scope.get("method") != PATHS[path]:
            return await _send_json(send, {"ok": False, "error": "지원하지 않는 메서드"}, 405)
        try:
            if PATHS[path] == "GET":
                result = conductor.snapshot()
            elif path == DISMISS_PATH:
                payload = json.loads(await _read_body(receive))
                if not isinstance(payload, dict):
                    raise ValueError("본문은 JSON 객체여야 한다")
                result = _dismiss(payload)
            else:
                payload = json.loads(await _read_body(receive))
                if not isinstance(payload, dict):
                    raise ValueError("본문은 JSON 객체여야 한다")
                fn, field = ((conductor.set_worker, "mode") if path.endswith("worker-mode")
                             else (conductor.record_master, "agent"))
                result = fn(payload.get(field), payload.get("why"), payload.get("by", ""))
        except (ValueError, TypeError, OSError) as exc:
            return await _send_json(send, {"ok": False, "error": str(exc)}, 400)
        return await _send_json(send, result)
