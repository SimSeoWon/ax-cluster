"""검증 게이트 화면 — **분산 작업의 무엇이 무엇을 막는가** (`/gate-flow`, `#1087`).

Root #962 노드 P2 · #1080 리포트 242 후보 2위. 분산 작업 흐름도(`/distributed-work`)가 한 칸으로
보이는 「검증」을 펼쳐 — 티켓 확정 · 실패 갈래 · 티켓 대조 · 종류별 합친 검사 · 사람이 정하는 자리
둘을 한 장에 보인다.

## [중요] 코드가 하는 대로 그린다 (사용자 결정 2026-11-30)

티켓 방식은 커밋 전에 검사하지 않고(`work.ticket_run`), 머지하기 전에 한 번 대조하고 합쳐 검사한다
(`work.prefill_close`, `#1412`). 조각별 UE5 빌드와 RunTests 는 부르는 곳이 없어 「배선되지 않았다」로 적는다.

## [중요] 사실은 코드에서 가져온다 — 여기서 지어내지 않는다

    시도 상한       work.revise.MAX_ATTEMPTS
    정적 차단 규칙  work.pystatic.BLOCKING_FLAKES · BLOCKING_MYPY
    kind 목록       work.followup.KINDS

흐름 단계는 `docs/webui/flows/gate-flow.md` 가 정본이고 자리표시자는 `flow_guide.gate_constants` 가 채운다.
이 모듈의 설명 문장도 같은 함수를 읽는다.

[주의] **토큰·경로·LAN 주소는 싣지 않는다** — 8103 의 설명 화면은 무인증 공개다.
"""
from __future__ import annotations

import html

from ..status import _CSS
from .flow_guide import gate_constants
from .flow_guide import load as load_flow
from .flow_svg import render as render_flow
from .nav import nav_html, SIDE_CSS
from .onboarding import _EXTRA as _BASE_EXTRA
from .theme import FLOW_CSS

_EXTRA = _BASE_EXTRA + SIDE_CSS + """
.gates{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:.6rem;margin:.6rem 0}
.gates div{border:1px solid var(--warning);border-radius:10px;padding:.55rem .7rem}
.gates b{color:var(--warning)}
.blocks{margin:.4rem 0 0;padding-left:1.2rem}
.blocks li{margin:.2rem 0}
"""


def render() -> str:
    """자립형 HTML — 외부 자원 0 (다른 흐름 화면과 같은 규약)."""
    e = html.escape
    c = {k: e(v) for k, v in gate_constants().items()}
    flow = render_flow(load_flow("gate-flow"), "gate-flow")
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AX 클러스터 — 검증 게이트</title><style>{_CSS}{_EXTRA}{FLOW_CSS}</style></head><body>
<div class="shell">{nav_html("/gate-flow")}<main>
<h1>분산 작업의 무엇이 무엇을 막는가</h1>
<div class="sub">티켓 확정 · 실패 갈래 · 티켓 대조 · 합친 검사 · 사람이 정하는 자리</div>

<p class="lede">분산 작업의 조각 하나는 <b>티켓 확정 → 구현 → 커밋</b>을 지난다. 태스크 브랜치는 문제가 있으면
버리는 자리라서 <b>커밋하기 전에는 검사하지 않는다</b>. 티켓이 모두 끝나면 요청자가 티켓과 결과를
<b>한 번 대조하고 합쳐 검사</b>하며, 그 결과를 본 <b>사람이 버릴 티켓과 머지를 정한다</b>.</p>

<div class="note"><b>다른 흐름과의 관계</b>
요청·파견·완료 공지의 큰 흐름은 <a href="/distributed-work">분산 작업</a>에, 일감 하나의 인터뷰·플랜·마감은
<a href="/issue-flow">일감 생명주기</a>에, 웨이파인더 노드의 검수(시험 머지와 공식 통합)는
<a href="/wayfinder-flow">웨이파인더</a>에 있다.</div>

<h2>흐름</h2>
{flow}
<div class="legend">
  <span><b>■</b> 사람이 정하는 자리</span>
  <span>고리: 실패 갈래 → 티켓 구현(재시도) · 버리기·머지 → 티켓 확정(다음 사이클)</span>
</div>

<h2>조각마다 — 막는 자리</h2>
<div class="note"><ul class="blocks">
  <li><b>티켓 확정</b> — 작업 항목이 없거나 고칠 대상이 시작 지점의 코드와 맞지 않으면 등록이 거절된다. 사용자가
      초안을 확정하기 전에는 아무것도 쓰지 않는다.</li>
  <li><b>티켓 대조</b> — 티켓마다 항목이 됐는지, 티켓에 없는 기존 코드가 바뀌었는지 본다. 문제가 있는 티켓은
      버려야 나머지를 머지할 수 있다.</li>
</ul></div>

<h2>실패 갈래</h2>
<div class="gates">
  <div><b>재시도</b><br>고칠 수 있는 실패는 사유를 티켓에 적어 다시 맡긴다. 최대 {c["GATE_MAX_ATTEMPTS"]}회, 넘으면 끝낸다</div>
  <div><b>즉시 멈춤</b><br>실행 환경·인증 실패와 「티켓대로는 할 수 없다」는 다시 맡겨도 같아 첫 번에 멈춘다</div>
  <div><b>다른 워커로</b><br>사용 한도 소진은 조각을 죽이지 않고 넘긴다 — 한도는 공용 자원이다</div>
</div>

<h2>머지하기 전 — 종류별 합친 검사</h2>
<div class="note"><ul class="blocks">
  <li><b>unreal</b> — 요청자 PC 에서 UE5 빌드를 한 번 돌린다. 판정 줄이 없으면 실패다.</li>
  <li><b>code</b> — 공식 통합 검사 · 바뀐 파일의 회귀 검사 · 정적 검사(pyflakes <code>{c["GATE_FLAKES"]}</code> ·
      import · mypy <code>{c["GATE_MYPY"]}</code>)가 모두 통과해야 한다. <b>못 돌린 것도 실패</b>다.</li>
  <li><b>index_only</b> — 분산 작업을 받지 않는다. 종류 목록은 <code>{c["GATE_KINDS"]}</code>.</li>
</ul>
조각별 UE5 빌드와 RunTests 는 지금 배선되지 않았다 — 빌드 판정은 위 합친 빌드 하나다.</div>

<h2>사람이 정하는 자리 — 둘</h2>
<div class="gates">
  <div><b>버리기·머지</b><br>티켓별 결과와 합친 검사를 보고 버릴 티켓을 고른 뒤 분산작업 브랜치에 머지한다</div>
  <div><b>메인 브랜치 적용</b><br>만족했을 때만 메인 브랜치와 합친 결과를 다시 확인하고 적용한 뒤 Root 티켓을 닫는다</div>
</div>
</main></div></body></html>"""


def page() -> bytes:
    return render().encode("utf-8")
