"""웨이파인더 흐름 화면 — **목적지는 아는데 가는 길을 모를 때** (`/wayfinder-flow`, `#1081`).

사용자 정의 2026-11-29: *"웨이파인더는 목적지[골]은 명확하게 알지만 거기에 도달 할 방법을 모를 때
추가하는 기능으로 레드마인과 깃 인프라 서버가 한 스탭씩 모호하거나 모르는 부분을 명확하게 하는
작업 플로우"*. Root #962 노드 P3 · #1080 리포트 242 후보 3위.

## [중요] 사실은 코드에서 가져온다 — 여기서 지어내지 않는다

    WAYFINDER_NODE_TYPES   map_block.NODE_TYPES         노드 타입
    WAYFINDER_NODE_STATES  map_block.STATES             노드 상태
    WAYFINDER_*_BRANCH     wayfinder_branches.PREFIX    Root·사이클 자식 브랜치 이름 규칙

흐름 단계는 `docs/webui/flows/wayfinder.md` 가 정본이고 자리표시자는 `flow_guide._constants` 가 채운다.
이 모듈의 설명 문장도 같은 상수를 읽는다.

[주의] **토큰·경로·일감 본문은 싣지 않는다** — 8103 의 설명 화면은 무인증 공개다(`commit_flow` 와 같은 규약).
실제 지도(Root 일감 본문)를 읽어 그리는 라이브 뷰어는 이 화면의 범위가 아니다.
"""
from __future__ import annotations

import html

from ..map_block import NODE_TYPES, STATES
from ..status import _CSS
from ..wayfinder_branches import PREFIX
from .flow_guide import load as load_flow
from .flow_svg import render as render_flow
from .nav import nav_html, SIDE_CSS
from .onboarding import _EXTRA as _BASE_EXTRA
from .theme import FLOW_CSS

_EXTRA = _BASE_EXTRA + SIDE_CSS + """
.gates{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:.6rem;margin:.6rem 0}
.gates div{border:1px solid var(--warning);border-radius:10px;padding:.55rem .7rem}
.gates b{color:var(--warning)}
"""


def render() -> str:
    """자립형 HTML — 외부 자원 0 (온보딩·커밋 흐름 화면과 같은 규약)."""
    e = html.escape
    flow = render_flow(load_flow("wayfinder"), "wayfinder")
    types = e(" · ".join(NODE_TYPES))
    states = e(" · ".join(STATES))
    root_branch = e(f"{PREFIX}/<R>/root")
    child_branch = e(f"{PREFIX}/<R>/r<k>/n<N>")
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AX 클러스터 — 웨이파인더</title><style>{_CSS}{_EXTRA}{FLOW_CSS}</style></head><body>
<div class="shell">{nav_html("/wayfinder-flow")}<main>
<h1>목적지는 분명한데 가는 길을 모를 때</h1>
<div class="sub">웨이파인더 — Redmine 지도와 Git 서버 브랜치가 한 단계씩 모르는 것을 걷어 낸다</div>

<p class="lede">웨이파인더는 <b>골(목적지)은 분명하지만 거기에 이르는 방법을 모를 때</b> 쓴다.
처음부터 설계서를 다 쓰지 않는다. 목적지 하나와 <b>지금 집을 수 있는 첫 노드</b>로 시작하고,
노드 하나가 끝날 때마다 <b>무엇을 아직 모르는지</b>가 드러나면 그때 다음 노드를 붙인다.
Redmine 의 Root 일감 본문이 <b>지도</b>이고, Git 서버의 Root 브랜치가 그 지도를 따라 쌓인 <b>결과</b>다.</p>

<div class="note"><b>분산 작업과 무엇이 다른가</b>
<a href="/distributed-work">분산 작업</a>은 티켓으로 <b>할 일을 먼저 다 정한 뒤</b> 조각을 나눠 맡긴다.
웨이파인더는 <b>할 일을 아직 모르는 상태</b>에서 출발해, 노드 결과를 보고 다음 걸음을 정한다.</div>

<h2>흐름</h2>
{flow}
<div class="legend">
  <span><b>■</b> 사람이 정하는 자리</span>
  <span>고리 ① 새 노드 → Frontier 다시 계산 · 고리 ② 다음 사이클 → 새 자식 브랜치</span>
</div>

<h2>사람이 동의해야 쓰이는 자리 — 셋</h2>
<div class="gates">
  <div><b>지도 등록</b><br>목적지·첫 노드·안개를 Root 에 적기 전</div>
  <div><b>새 노드 등록</b><br>드러난 모름을 노드로 붙이기 전 — 중복 후보를 함께 본다</div>
  <div><b>마감</b><br>막는 노드·안개가 0 일 때만, Root 를 main 에 반영하고 닫기 전</div>
</div>

<h2>지도에 무엇이 적히나</h2>
<div class="note">Root 일감 본문의 지도 영역에는 <b>목적지 · 다이어그램 · 노드 표 · 안개 · 범위 밖</b>이 있다.
노드 타입은 <code>{types}</code> — 프리필은 「먼저 알아내야 하는 것」, 작업은 구현, 검증은 실물 확인,
회고는 열린 작업이 모두 끝난 뒤 중복·가독성·다른 방법을 점검하는 선택 노드다.
노드 상태는 <code>{states}</code> 이고, <b>Frontier</b> 는 선행이 모두 끝나 지금 집을 수 있는 노드다.
노드는 지도에 예정 키로 먼저 오르고, <b>선점할 때</b> Root 의 하위 일감이 된다.
노드가 마감되거나 목적지가 바뀌면 영향을 받을 수 있는 완료 노드가 <b>영향 판정 대기</b>에 오르고, 사람이 판정하기 전에는 선점·발주가 멈춘다 — 흔들렸다고 판정한 노드만 <b>재검증</b>으로 돌아가 근거와 함께 다시 확인한다.
노드의 내용 자체를 바꾸면 일감과 지도를 함께 갱신하고 <b>완료 노드를 모두</b> 표 하나로 다시 확인한다. 둘의 제목이 다르면 다음 노드로 갈 수 없다.
「모른다」고 분명히 한 것은 <b>안개</b>로 남고, 노드가 그것을 구체화하면 안개에서 걷힌다.</div>

<h2>한 사이클의 Git 흐름</h2>
<div class="note">Root 원격 브랜치 <code>{root_branch}</code> 가 이 지도의 결과를 모은다.
사이클마다 서버가 지금 Root 끝에서 노드별 자식 브랜치 <code>{child_branch}</code> 를 만들고,
워커는 자식 브랜치에 커밋·push 한 뒤 노드 티켓에 결과를 제출한다.
요청자가 시험 머지와 공식 통합 검사를 보고 <b>통과한 것만 Root 에 머지</b>한다.
배정이 모두 끝나면 <b>다음 사이클</b>(재작업 노드는 전진한 Root 의 새 자식으로)과
<b>마감</b>(Root 를 main 에 반영) 중에서 사람이 고른다.</div>

<h2>단독 처리</h2>
<div class="note">노드를 분산 발주하지 않고 한 세션이 맡을 수도 있다. 선점한 노드 일감을 보통의 일감 흐름
(인터뷰 · 플랜 · 시작 · 마감)으로 처리하면, 마감할 때 지도가 자동으로 갱신된다.
그다음 Frontier 가 비었는데 목적지에 아직 닿지 않았다면, 끝난 노드가 드러낸 모름으로 다음 노드를 제안한다.</div>
</main></div></body></html>"""


def page() -> bytes:
    return render().encode("utf-8")
