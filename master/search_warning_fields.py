"""검색 응답의 확정 H 경고 필드 — MCP·웹 두 입구가 함께 쓰는 중립 헬퍼 (`#1131`·`#1302`).

웹 UI(`master.webui.routes`)에 있던 것을 옮겼다(R675-4·R676-4): MCP 검색이 웹 UI 모듈 import 에
묶이지 않게 한다. 맨 위에서는 표준 라이브러리만 부르고, 건강도 모듈은 호출 때 불러온다 — 그
import·조회가 실패해도 검색 결과는 유지하고 빈 경고와 사유를 싣는다.
"""
from __future__ import annotations

import logging


def search_warning_fields(paths, hits) -> dict:
    """MCP·웹 검색의 확정 H 경고 필드. 경고 조회가 실패해도 검색 결과는 유지한다."""
    try:
        from . import health_warnings
        return health_warnings.search_warnings(paths, [h.file_id for h in hits])
    except Exception as e:                                   # noqa: BLE001 — 검색 응답은 계속
        kind = type(e).__name__
        logging.getLogger(__name__).warning("검색 경고 조회 실패 — %s: %s", kind, e)
        return {"health_warnings": [], "health_warnings_error": f"{kind}: 저장된 진단을 읽지 못했다"}
