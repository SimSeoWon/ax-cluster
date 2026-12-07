"""커밋 흐름 화면 — **손으로 커밋한 코드가 어떻게 문서·리뷰가 되나** (`/commit-flow`).

사용자 요청 2026-09-19: *"사용자가 .33 메인 컴퓨터에서 작업하고 코드를 커밋하면 1차로
큐에서 .2번이나 BC250을 활용해 로컬LLM으로 컨텍스트 문서를 생성하고, 리뷰 큐에서 역시
동일하게 리뷰 초안을 생성하는걸 … 다이어그램으로"*.

## 분산 작업과 커밋 흐름

    /distributed-work  **분산 작업** — 사람이 일감을 나눠 워커에게 맡기는 흐름 (7단계)
    /commit-flow   **손 커밋** — 사람이 그냥 커밋했을 때 자동으로 도는 흐름

둘은 **겹치지 않는다.** 분산 작업 커밋은 3층 게이트를 지나지만, `.33` 에서 손으로 한 커밋은
**어느 게이트도 안 지난다** — 이 화면의 흐름이 그 구멍을 덮는 장치다(`review_gen` 머리말).

## [중요] 사실은 코드에서 가져온다 — 여기서 지어내지 않는다

    SYNTH_MODEL         context_synth/synth.py        컨텍스트 합성 모델
    SYNTH_CHAIN         context_synth/synth.py        합성 순서 — 1차와 실패 시 대체 사슬 (`#727`)
    LOCAL_MODEL         context_synth/synth.py        사슬 안의 로컬 폴백 모델 (브로커 경유)
    DRAFT_MODEL         context_synth/review_runner.py 초고 모델
    broker.choose()     broker/routing.py             어느 노드가 받는지의 규칙

🔴 [주의] **노드를 「BC250 전용」으로 그리지 않는다.** 브로커는 ①상주 → ②`prefer` →
③폴백 순으로 고르고(`routing.py:45`), `.2`·`.43` **둘 다 `gemma4:e4b` 를 갖고 있다**(실측
2026-09-19). 평소엔 `.43` 이 상주라 거기로 가고, `.43` 이 죽으면 `.2` 가 받는다. 그림이
그걸 말하지 않으면 다음 사람은 「BC250 전용」으로 읽는다.

[주의] **토큰·경로·본문은 싣지 않는다** — 이 포트의 `/api/v1` 은 무인증 공개이고 이 화면도
같은 층이다(`onboarding` 과 같은 규약).
"""
from __future__ import annotations

import html

from ..status import _CSS
from .flow_guide import load as load_flow
from .flow_svg import render as render_flow
from .onboarding import _EXTRA as _BASE_EXTRA
from .theme import FLOW_CSS
from .nav import nav_html, SIDE_CSS

# 🔴 사실은 코드에서 읽는다 — 이 화면이 자기 값을 따로 적으면 모델이 바뀔 때 화면만 낡는다.
from ..context_synth.synth import LOCAL_MODEL, SYNTH_CHAIN

_EXTRA = _BASE_EXTRA + SIDE_CSS + """
.badge{display:inline-block;border:1px solid var(--line);border-radius:999px;
 padding:.1rem .5rem;font-size:.72rem;font-family:ui-monospace,Menlo,monospace;color:var(--dim)}
.badge.local{border-color:#3fb950;color:#3fb950}
.badge.human{border-color:var(--warning);color:var(--warning)}
"""

# 사슬 표기 — `agy → e4b → codex → 12b`. 상용 레인은 화면에서 이름을 알아보게 바꿔 적는다.
_LANE_LABEL = {"agy": "Antigravity", "codex": "Codex"}
_CHAIN_TEXT = " → ".join(_LANE_LABEL.get(m, m) for m in SYNTH_CHAIN)

def render() -> str:
    """자립형 HTML — 외부 자원 0 (온보딩·상태 화면과 같은 규약)."""
    flow = render_flow(load_flow("commit-flow"), "commit-flow")
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AX 클러스터 — 커밋 흐름</title><style>{_CSS}{_EXTRA}{FLOW_CSS}</style></head><body>
<div class="shell">{nav_html("/commit-flow")}<main>
<h1>손으로 커밋하면 무슨 일이 벌어지나</h1>
<div class="sub">컨텍스트 문서 · 로컬 1차 초고 · 상용 2차 퇴고 · 최종 리뷰</div>

<p class="lede"><code>.33</code> 에서 코드를 고쳐 커밋하면, 마스터가 그것을 집어
<b>클래스별 컨텍스트 문서</b>와 <b>로컬 리뷰 초고</b>를 만든다. 이어 마스터의
<b>상용 리뷰어가 원본 diff와 초고를 대조</b>해 표가 있는 최종 리뷰로 퇴고한다. 리뷰어는 작성 계열과 다른 계열이다 —
기본은 Antigravity, 작성에 Antigravity 가 있으면 Codex(<code>#920</code>). 리뷰어 인증이 만료됐을 때만 남은 후보로 한 번 넘긴다(<code>#1072</code>).
사람이 번호로 부르는 단계는 리뷰 생성이 아니라 <b>지금 main에 적용할지 판단</b>하는 자리다.</p>

<div class="note"><b><a href="/distributed-work">분산 작업</a>과 커밋 흐름</b>
그쪽은 <b>일감을 쪼개 워커에게 맡기는</b> 흐름이고, 여기는 <b>그냥 커밋했을 때</b>
자동으로 도는 흐름이다. 🔴 분산 작업 커밋은 3층 게이트를 지나지만
<b>손 커밋은 어느 게이트도 안 지난다</b> — 이 흐름이 그 구멍을 덮는 장치다.</div>

<h2>흐름</h2>
{flow}
<div class="legend">
  <span><b class="ok">■</b> 로컬 LLM — 무료</span>
  <span><b>■</b> 사람이 정하는 자리</span>
  <span>자동 구간: 로컬 1차 → 상용 2차(Antigravity 또는 Codex) · Claude 자동 폴백 없음</span>
</div>

<h2>로컬 모델은 어느 기계가 받나 — 브로커가 모델로 고른다</h2>
<div class="note">합성의 로컬 폴백과 리뷰 초고는 브로커로 간다. <b>노드를 지정하지 않는다.</b> 마스터는 <b>모델 이름</b>으로
브로커(<code>8102</code>)에 청하고, 브로커가 ①<b>상주 중</b> → ②<code>prefer</code> 지정 →
③폴백 순으로 노드를 고른다.
<div class="callrow" style="margin-top:.5rem">
  <code>.43</code><span><span class="badge local">{html.escape(LOCAL_MODEL)} 상주</span>
    평소 여기로 간다 — 이미 올라가 있어 <b>적재 0초</b></span>
  <code>.2</code><span><span class="badge">{html.escape(LOCAL_MODEL)} 보유</span>
    <b><code>.43</code> 이 죽으면 받는다</b> — 재적재를 물지만 응답은 된다</span>
</div></div>

<h2>합성 순서 — 제미나이 1차, 실패하면 대체 사슬</h2>
<div class="note"><b>순서: <code>{html.escape(_CHAIN_TEXT)}</code></b> (<code>SYNTH_CHAIN</code>, <code>#727</code>).
1차는 마스터의 <b>Antigravity(제미나이)</b>다(사용자 결정 2026-10-08). 호출 실패·형식 거부·
사실 거부 어느 것이든 다음 모델로 넘어가고, 모델마다 그룹당 한 번씩만 돈다. 상용 1차일 때 그룹은
<b>직렬</b>로 합성된다. 어느 모델의 결과든 <b>같은 형식·사실 게이트</b>를 통과해야 문서가 된다.
<b>Claude 는 사슬에 없다.</b>
<code>gemma3:12b</code> 는 예시 태그를 베끼는 등 품질 문제가 실측돼 마지막 수단이다.</div>

<h2>머지 커밋은 어떻게 되나</h2>
<div class="note">색인기는 커밋마다 <b>그 커밋의 첫 부모</b>와 비교해 변경 파일을 센다(<code>#744</code>) —
옆 브랜치의 변경이 엉뚱한 커밋에 붙지 않는다. <b>깨끗한 머지</b>는 들어온 조각 커밋들이 이미
합성·리뷰됐으므로 건너뛴다(리뷰 큐에는 「스킵: 머지 — 조각 커밋이 리뷰했다」). 충돌을 손으로
해소했거나 머지 안에서 고친 부분이 있으면 <b>그 부분만</b> 리뷰한다.</div>

<h2>왜 로컬 1차와 상용 2차로 나누나</h2>
<div class="note warn"><b>로컬 모델이 표까지 만드는 길은 실측 뒤 접었다.</b>
형식은 스키마 강제로 지켜지지만
칸이 밀리고 <b>과생성이 2~6배</b>라 유령 항목이 진짜 지적의 4배가 된다 — 그 비용은
사람이 훑으며 치른다. 그래서 로컬 출력은 <b>중간 초고</b>로만 두고, 상용 리뷰어(Antigravity 또는 Codex)가
원본 diff·선언부를 다시 확인해 정형 리뷰를 만든다. <b>Claude 자동 폴백은 없다.</b></div>

<h2>초고는 게시하지 않고 최종 리뷰만 번호를 받는다</h2>
<div class="note"><b>초고에는 표도 R번호도 없다.</b> 상용 퇴고가 성공하면
최종 리뷰만 게시판에 올라가고 초고는 제거된다. 사람이 <code>R33</code>을 부르면 새 리뷰를
만드는 것이 아니라, 그 지적이 <b>현재 main에도 합당한가 / 이미 반영됐나 / 의도된 동작인가</b>를
검토해 수락분만 적용한다.</div>
</main></div></body></html>"""


def page() -> bytes:
    return render().encode("utf-8")
