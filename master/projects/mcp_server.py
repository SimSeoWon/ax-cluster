"""프로젝트·일감·진단을 다루는 마스터 MCP 서버 (PLAN §5.5).

주요 도구:
  · register_project — 디지털 트윈을 생성할 프로젝트를 등록한다(설정 파일 생성부터)
  · set_active       — 가리키는 프로젝트를 바꾼다
  · register_work    — 작업장이 일감을 등록한다 (§4.7 복구 ①)
  · plan_* · issue_* — AX 일감의 플랜과 작업 브랜치를 관리한다
  · health_*         — 저장된 코드 건강도 진단을 조회하고 사람의 결정을 기록한다

[주의] 이 서버가 프로젝트 레지스트리를 넘어 **작업장의 단일 창구**가 되고 있다. 의도된 통합이다 —
작업장이 엔드포인트를 여러 개 물게 하는 것보다 낫다. 엔드포인트는 하나로 두고 정의 파일만
도메인별로 나눴다(`#1279`, H4): `mcp_tools/` 의 registry(프로젝트·작업장·등록) · search(검색·RAG) ·
ontology(온톨로지) · conductor(지휘·워커 모드·버전) · plan(플랜·인터뷰) · health(건강도) ·
wayfinder(웨이파인더) · issue(일감 흐름). 이 모듈은 진입과 재수출만 한다 — `mcp_server.<도구>`
호출은 그대로 된다. 새 도구는 그 도메인 파일에 둔다.

[중요] **반환 규약** (`#1279`) — 새 도구는 dict 를 돌려주고 맨 위에 `ok` 를 둔다. 실패는
`{"ok": False, "error": …}`. 문자열을 돌려주면 MCP 가 `{"result": "<문자열>"}` 로 한 번 더 감싸
실패가 문자열 안에 묻힌다(`#1273`). 기존 도구의 JSON 문자열 응답은 호출자 계약이라 그대로 둔다.

읽기용(부수): list_projects · check_registry

[중요] **인증 필수** — `task_queue`(8101)·브로커(8102) 와 같은 베어러 토큰을 쓴다
(`master/auth.py`, 2026-08-08). 토큰이 없으면 **서비스가 뜨지 않는다**(fail-closed).
방화벽(LAN 한정)은 그와 **별개의 두 번째 층**이다 —
`ufw allow from 192.168.0.0/24 to any port 8103` 을 `Anywhere` 로 넓히지 말 것.

[중요] **분산 작업 등록은 티켓으로만 한다**(`#1518`). 등록이 하는 것은 Root 티켓과 분산작업 브랜치,
큐의 태스크를 만드는 일이고 코드는 만지지 않는다.

MCP 도구는 `mcp.server.MCPServer` 로 등록한다(`mcp_tools/app.py`).
"""
from __future__ import annotations

from .mcp_tools import conductor, health, issue, ontology, plan, registry, search, wayfinder
from .mcp_tools.app import _fail, mcp  # noqa: F401 — 진입(`projects/__main__.py`)과 검사가 쓴다

# 도구와 예전부터 이 모듈 이름으로 불리던 검색 보조 둘을 다시 내보낸다(`mcp_server.<이름>` 호출 유지).
_DOMAINS = (registry, search, ontology, conductor, plan, health, wayfinder, issue)
for _module in _DOMAINS:
    globals().update({n: v for n, v in vars(_module).items() if n.endswith("_tool") and callable(v)})
_search_context = search._search_context
_search_links = search._search_links
del _module
