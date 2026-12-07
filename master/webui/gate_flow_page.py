"""검증 게이트 화면 — **분산 작업의 무엇이 무엇을 막는가** (`/gate-flow`, `#1087`).

Root #962 노드 P2 · #1080 리포트 242 후보 2위. 분산 작업 흐름도(`/distributed-work`)가 한 칸으로
보이는 「검증」을 펼쳐 — 골조 게이트 · 층1 · 층2 · 실패 갈래 · 라운드 끝 kind 별 통합 검사 · 사람 게이트
둘을 한 장에 보인다.

## [중요] 코드가 하는 대로 그린다 (사용자 결정 2026-11-30)

스펙의 「조각별 UE5 빌드·RunTests」는 지금 호출부가 없다 — `wcommit` 은 층1 → 층2 → 커밋이고,
`layer3_verify.run_tests_on_workshop` 은 검사 밖 호출이 0 이며, ⑦ unreal 은 요청자 로컬 빌드뿐이다.
그래서 화면에는 그것을 「지금 배선되지 않았다」로 한 줄 적는다.

## [중요] 사실은 코드에서 가져온다 — 여기서 지어내지 않는다

    시도 상한       work.revise.MAX_ATTEMPTS
    층2 체인        layer2_verify.BACKENDS (이름만 — 원격 호스트 값은 읽지 않는다)
    정적 차단 규칙  work.pystatic.BLOCKING_FLAKES · BLOCKING_MYPY
    kind 목록       work.followup.KINDS
    골조 게이트     work.skeleton_gate.MODE_UHT · MODE_PY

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
<div class="sub">골조 게이트 · 층1 · 층2 · 통합 검사 · 사람 게이트</div>

<p class="lede">분산 작업의 조각 하나는 <b>골조 게이트 → 본문 작성 → 층1 → 층2 → 커밋</b>을 지난다.
막히면 커밋하지 않고 <b>실패 갈래</b>로 간다. 라운드의 조각이 모두 끝나면 요청자가 프로젝트 종류별로
<b>통합 검사를 한 번</b> 돌리고, 그 근거로 <b>사람이 전진과 마감을 정한다</b>.
판정은 모델의 말이 아니라 <b>결정적 검사와 근거가 붙은 판정</b>이 한다.</p>

<div class="note"><b>다른 흐름과의 관계</b>
요청·파견·완료 공지의 큰 흐름은 <a href="/distributed-work">분산 작업</a>에, 일감 하나의 인터뷰·플랜·마감은
<a href="/issue-flow">일감 생명주기</a>에, 웨이파인더 노드의 검수(시험 머지와 공식 통합)는
<a href="/wayfinder-flow">웨이파인더</a>에 있다.</div>

<h2>흐름</h2>
{flow}
<div class="legend">
  <span><b>■</b> 사람이 정하는 자리</span>
  <span>고리: 실패 갈래 → 본문 작성(재시도) · 전진 판단 → 골조 게이트(개선요청)</span>
</div>

<h2>조각마다 — 커밋 전에 막는 자리</h2>
<div class="note"><ul class="blocks">
  <li><b>골조 게이트</b> — 등재 뒤 골조를 커밋하고 <b>push 전에</b> 요청자가 본다. unreal 은 <code>{c["GATE_SKELETON_UNREAL"]}</code>,
      code 는 <code>{c["GATE_SKELETON_CODE"]}</code>. code 골조는 마스터가 파견 전에 한 번 더 본다. 막히면 파견되지 않는다.</li>
  <li><b>층1</b> — 마스터가 워커 디스크에서 <b>되읽은 본문</b>을 본다. LLM 없이 즉시 판정하고, 위반이면 커밋하지 않는다.</li>
  <li><b>층2</b> — 상용 모델이 <b>선언부를 근거로</b> 지어낸 멤버·호출을 찾는다. 체인은 <code>{c["GATE_LAYER2_CHAIN"]}</code>.
      판정을 받지 못한 것은 승인이 아니다.</li>
</ul></div>

<h2>실패 갈래</h2>
<div class="gates">
  <div><b>재시도</b><br>코드 실패는 피드백을 실어 같은 조각을 다시 보낸다. 최대 {c["GATE_MAX_ATTEMPTS"]}회, 넘으면 거절</div>
  <div><b>즉시 멈춤</b><br>실행 환경·인증 실패는 피드백으로 고칠 수 없어 첫 번에 멈춘다</div>
  <div><b>다른 워커로</b><br>사용 한도 소진은 조각을 죽이지 않고 넘긴다 — 한도는 공용 자원이다</div>
</div>

<h2>라운드 끝 — 종류별 통합 검사</h2>
<div class="note"><ul class="blocks">
  <li><b>unreal</b> — 요청자 PC 에서 UE5 빌드를 한 번 돌린다. 판정 줄이 없으면 실패다.</li>
  <li><b>code</b> — 공식 통합 검사 · 바뀐 파일의 회귀 검사 · 정적 검사(pyflakes <code>{c["GATE_FLAKES"]}</code> ·
      import · mypy <code>{c["GATE_MYPY"]}</code>)가 모두 통과해야 한다. <b>못 돌린 것도 실패</b>다.</li>
  <li><b>index_only</b> — 분산 작업을 받지 않는다. 종류 목록은 <code>{c["GATE_KINDS"]}</code>.</li>
</ul>
조각별 UE5 빌드와 RunTests 는 지금 배선되지 않았다 — 빌드 판정은 위 통합 빌드 하나다.</div>

<h2>사람이 정하는 자리 — 둘</h2>
<div class="gates">
  <div><b>⑦ 전진</b><br>통합 검사 근거를 보고 「버그냐 구조 수정이냐」 답한다. 승인해야 작업 브랜치가 전진한다</div>
  <div><b>마감</b><br>작업 전체가 끝났을 때만 main 에 머지하고 일감을 닫는다</div>
</div>
</main></div></body></html>"""


def page() -> bytes:
    return render().encode("utf-8")
