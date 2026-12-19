"""일감 생명주기 화면 — **일감 하나가 지시에서 main 반영까지** (`/issue-flow`, `#1084`).

Root #962 노드 P1 · #1080 리포트 242 후보 1위. 사람이 정하는 자리(인터뷰 답·플랜 동의·마감 승인)와
코드가 막는 자리(플랜 없는 시작·근거 없는 완료·미확인 체크리스트·잠금)를 한 장에 보인다.

## [중요] 사실은 코드에서 가져온다 — 여기서 지어내지 않는다

    ISSUE_CATEGORIES   interview_categories.load()   착수 전 인터뷰 분류
    INTERVIEW_STEPS    interview.ORDER · LABELS       인터뷰 단계 순서
    TASK_STATES        plan_state                     태스크 상태
    PLAN_STEPS         plan_steps.STEPS               태스크 실행 7단계 표

흐름 단계는 `docs/webui/flows/issue-flow.md` 가 정본이고 자리표시자는 `flow_guide._constants` 가 채운다.
이 모듈의 설명 문장도 같은 상수를 읽는다.

[주의] **토큰·경로·일감 본문은 싣지 않는다** — 8103 의 설명 화면은 무인증 공개다. 실제 일감을 읽어
그리는 라이브 뷰어와 `.33` 요청자 경로(`ax-issue`)는 이 화면의 범위가 아니다.
"""
from __future__ import annotations

import html

from .. import interview, interview_categories, plan_state
from ..plan_steps import STEPS
from ..status import _CSS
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
    flow = render_flow(load_flow("issue-flow"), "issue-flow")
    categories = e(" · ".join(c.label.split(" — ")[0] for c in interview_categories.load().values()))
    steps = e(" → ".join(interview.LABELS[s] for s in interview.ORDER))
    states = e(" · ".join((plan_state.WAITING, plan_state.WORKING, plan_state.DONE,
                           plan_state.BLOCKED, plan_state.SKIPPED)))
    seven = "".join(f"<li>{no}. {e(name)}</li>" for no, name in STEPS)
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AX 클러스터 — 일감 생명주기</title><style>{_CSS}{_EXTRA}{FLOW_CSS}</style></head><body>
<div class="shell">{nav_html("/issue-flow")}<main>
<h1>일감 하나가 지시에서 main 반영까지</h1>
<div class="sub">사람이 정하는 자리와 코드가 막는 자리</div>

<p class="lede">Redmine 일감 하나는 <b>인터뷰 → 스펙 → 플랜 → 시작 → 구현·마킹 → 마감 → 마무리</b>를 지난다.
지휘 세션(Claude 또는 Codex)이 묻고 구현하지만, <b>무엇을 할지·언제 끝낼지는 사람이 정한다</b>.
그 사이 순서를 건너뛰는 일은 사람의 기억이 아니라 <b>코드가 거절</b>한다.</p>

<div class="note"><b>웨이파인더와의 갈림</b>
분류가 신규 기능이면 인터뷰가 「웨이파인더로 진행할지」 묻는다. 목적지는 알지만 길을 모르면
<a href="/wayfinder-flow">웨이파인더</a> 지도로 넘어가고, 지도 노드 하나하나는 다시 이 흐름으로 처리된다.</div>

<h2>흐름</h2>
{flow}
<div class="legend">
  <span><b>■</b> 사람이 정하는 자리</span>
  <span>고리: 진행 마킹 → 다음 태스크</span>
</div>

<h2>사람이 정하는 자리 — 셋</h2>
<div class="gates">
  <div><b>인터뷰 답</b><br>단계마다 결과를 보고 답한다. 질문은 답보다 먼저 장부에 오른다</div>
  <div><b>플랜 동의</b><br>태스크·개발 완료 체크리스트·자율성을 보고 동의해야 등록된다</div>
  <div><b>마감 승인</b><br>main 반영·완료 닫기·재기동·배달 전에 묻는다</div>
</div>

<h2>코드가 막는 자리</h2>
<div class="note"><ul class="blocks">
  <li>스펙·플랜이 없으면 <b>일감 시작이 거절</b>된다. 인터뷰 단계도 순서를 건너뛸 수 없다.</li>
  <li>한 번에 <b>한 일감만</b> 잠금을 쥔다. 시작하면 깨끗한 main 에서 일감 브랜치 작업 트리가 따로 생긴다.</li>
  <li>태스크는 선행이 끝나야 작업중이 되고, <b>완료는 근거·차단은 사유</b>가 없으면 거절된다.</li>
  <li>검사 실패는 장부에 남는다. 실패한 경로가 모두 이번 일감 변경 안이면 고치고 계속, 아니면 보고하고 멈춘다.</li>
  <li>개발 완료 체크리스트에 <b>미확인이 하나라도 있으면 마감이 거절</b>된다.</li>
  <li>스펙 완료 조건은 <b>실측 케이스</b>(수준 단위·통합·E2E · 경로 · 입력 · 기대 · 명령)로 적는다. 케이스가 없거나, 대역 표지가 있거나, E2E 명령이 「경로」 칸의 운영 경로(파일·모듈·도구 이름·주소)를 부르지 않으면 스펙 기록이 거절된다. 이 판정은 글자 대조다 — 명령이 실제 사용자 동작을 재현하는지는 사람이 승인할 때 본다.</li>
  <li><b>마스터 AXCluster 마감</b>은 케이스 명령을 <b>직접 돌려</b> 기대와 맞아야 진행한다(승인 뒤 바뀐 스펙이면 돌리지 않고 거절). 재기동 뒤에는 E2E 를 운영 서비스로 다시 돌리고, 실패하거나 못 돌리면 상태를 바꾸지 않고 멈춰 사람에게 Y/N 으로 묻는다. <b>원격(<code>.33</code>) 게임 프로젝트 마감</b>은 케이스 명령을 돌리지 않는다 — 언리얼 실측은 작업자 몫이다.</li>
</ul></div>

<h2>값은 코드에서 온다</h2>
<div class="note">
인터뷰 분류는 <code>{categories}</code>, 단계는 <code>{steps}</code> 순서다(분류에 따라 재현 단계는 건너뛴다).
태스크 상태는 <code>{states}</code> 다. 태스크마다 아래 7단계 중 프로젝트 종류에 해당하는 단계만 실행한다.
<ul class="blocks">{seven}</ul>
</div>
</main></div></body></html>"""


def page() -> bytes:
    return render().encode("utf-8")
