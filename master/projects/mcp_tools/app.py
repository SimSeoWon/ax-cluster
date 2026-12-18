"""ax-projects MCP 서버 인스턴스와 공용 실패 응답 (#1279 분할).

도구 파일(`mcp_tools/*.py`)은 모두 여기의 `mcp` 하나에 등록한다 — 엔드포인트는 하나다.
"""
from __future__ import annotations

import json

from mcp.server import MCPServer

mcp = MCPServer(
    name="ax-projects",
    instructions=(
        "AX 클러스터 마스터가 보유한 디지털 트윈 디렉토리를 관리한다. "
        "프로젝트를 등록하면 그 디렉토리에 컨텍스트 문서와 온톨로지가 쌓이고, "
        "가리키는 프로젝트(active)는 한 번에 하나뿐이다."
    ),
)


def _fail(e: Exception) -> str:
    return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)
