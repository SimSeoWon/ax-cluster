"""분산 작업 플로우차트와 역할 안내 (`/distributed-work`).

사용자 요청 2026-09-05: *"웹UX에 에이전트를 설명할 수 있는 온보딩 페이지가 추가되어야해!"*

## 이 화면이 답하는 것

처음 보는 사람이 `http://192.168.0.57:8103` 을 열었을 때 **여기서 무슨 일이 벌어지는지**를
한 화면에서 알게 한다. 상태(`/cluster`)는 *"지금 어떤가"* 를 말하고, 여기는 *"무엇인가"* 를
말한다 — 둘을 섞지 않는다.

## [중요] 사실은 코드에서 가져온다 — 여기서 지어내지 않는다

기계 목록·역할·레인 순서 같은 값은 **한 곳에 있어야 한다**. 이 모듈이 자기 사실을 따로 적으면
파이프라인이 바뀔 때마다 화면만 낡는다(그 부류를 이 저장소가 이미 여러 번 치렀다). 그래서
`status` 의 팔레트를 그대로 쓰고, 파이프라인 7단계는 **정본 문구**를 인용한다.

[주의] **토큰·경로·본문은 싣지 않는다.** 이 포트의 `/api/v1` 은 무인증 공개이고 이 화면도
같은 층이다 — 개념과 역할까지만 적는다(민감한 본문은 8101 의 토큰 잠긴 자리에 있다).
"""
from __future__ import annotations

import html

from ..status import _CSS
from .flow_guide import load as load_flow
from .flow_svg import render as render_flow
from .nav import nav_html, SIDE_CSS
from .theme import FLOW_CSS

_EXTRA = """
.nav{display:flex;gap:.5rem;flex-wrap:wrap;margin:1rem 0 1.4rem}
.nav a{border:1px solid var(--line);border-radius:999px;padding:.35rem .85rem;
 font-size:.82rem;text-decoration:none;background:var(--card);color:var(--fg)}
.nav a.on{border-color:var(--accent);color:var(--accent)}
.lede{font-size:1.02rem;max-width:62ch;color:var(--fg)}
.steps{counter-reset:s;display:grid;gap:.5rem;margin:.6rem 0 0}
.step{display:grid;grid-template-columns:2.1rem 1fr;gap:.7rem;border:1px solid var(--line);
 border-radius:10px;background:var(--card);padding:.7rem .85rem}
.step .n{font-variant-numeric:tabular-nums;font-weight:650;color:var(--accent);
 font-size:1.05rem;text-align:center}
.step b{font-weight:650}
.step .who{color:var(--dim);font-size:.78rem;font-family:ui-monospace,Menlo,monospace}
.step p{margin:.25rem 0 0;font-size:.87rem;color:var(--fg)}
.step.human{border-left:4px solid var(--warning)}
.cols{display:grid;gap:.7rem;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
.card{border:1px solid var(--line);border-radius:10px;background:var(--card);padding:.85rem .9rem}
.card h3{margin:0 0 .35rem;font-size:.92rem}
.card .role{font-family:ui-monospace,Menlo,monospace;font-size:.78rem;color:var(--dim)}
.card ul{margin:.45rem 0 0;padding-left:1.05rem;font-size:.85rem}
.card li{margin:.15rem 0}
.no{color:var(--dim)}
.callrow{display:grid;grid-template-columns:auto 1fr;gap:.2rem .8rem;font-size:.87rem;
 align-items:baseline}
.callrow code{color:var(--accent)}
.note{border:1px solid var(--line);border-left:4px solid var(--accent);background:var(--card);
 border-radius:8px;padding:.7rem .9rem;margin:.9rem 0;font-size:.88rem}
.note.warn{border-left-color:var(--warning)}
.legend{display:flex;gap:1rem;flex-wrap:wrap;color:var(--dim);font-size:.78rem;margin:.45rem 0 0}
.legend b{color:var(--warning)}
"""

# 🔴 정본 7단계 — 사용자 확정 2026-09-02 (⑺ 은 2026-09-05 라이브 완주).
#    [중요] 여기 문구를 **고쳐 쓰지 않는다.** 화면이 정본을 재해석하기 시작하면 다음 사람은
#    코드와 화면 중 어느 쪽이 맞는지 알 수 없다.
_STEPS = [
    ("1", "요청", ".33 요청자",
     "사용자가 작업 PC에서 <code>claude</code> 를 켜고 요청한다. 마스터에 <b>컨텍스트를 묻고</b>, "
     "마스터는 <b>이미 색인해 둔</b> 컨텍스트 문서를 벡터+BM25 로 찾아 온톨로지·선언부와 함께 "
     "돌려준다 — 그 자리에서 문서를 만드는 것이 아니다(합성·색인은 push 이벤트로 따로 돈다)."),
    ("2", "작업 항목을 적는다", ".33 요청자",
     "할 일을 <b>작업 항목</b>으로 적는다. 작업할 클래스가 둘 이상이면 선언만 먼저 만드는 "
     "<b>0단계</b>를 쓸지 묻는다."),
    ("3", "티켓을 확정한다", ".33 요청자 · 사람",
     "<b>티켓 초안</b>을 사용자에게 보이고, 확정하면 등록한다. Root 티켓에 시작 리비전이 적히고 "
     "<b>분산작업 브랜치</b> <code>task/&lt;work&gt;/base</code> 가 만들어진다."),
    ("4", "하위 티켓을 발행한다", ".57 마스터",
     "관계 있는 조각을 묶어 <b>하위 티켓</b>을 발행하고, 분산작업 브랜치에서 갈라진 "
     "<b>태스크 브랜치</b>를 조각마다 만들어 워커에게 넘긴다 — <b>병렬이 기본</b>이다."),
    ("5", "티켓을 처리한다", ".2 · .43 워커",
     "워커가 하위 티켓을 읽고 항목을 처리해 <b>자기 태스크 브랜치에 커밋</b>하고 결과를 티켓에 남긴다. "
     "커밋 전에는 검사하지 않는다. 끝나면 <code>main</code> 으로 돌아가고, 다음 조각은 마스터가 배정한다."),
    ("6", "끝났다고 알린다", ".57 마스터",
     "티켓이 전부 끝나면 요청자에게 전달한다 — Root 티켓에 노트가 쌓이고 "
     "<code>.33</code> 세션 훅이 매 턴 고지한다."),
    ("7", "확인하고 머지한다", ".33 요청자 · 사람",
     "티켓마다 결과를 보이고 합쳐서 <b>한 번</b> 검사한다. 문제 있는 티켓은 버리고, 사용자가 확정하면 "
     "분산작업 브랜치에 머지한다. 그리고 다음 사이클 · 되돌림 · 메인 브랜치 적용 중 하나를 고른다."),
]

_MACHINES = [
    ("요청자", ".33 · 사용자의 작업 PC", "requester",
     ["언리얼 작업이 <b>들어오는 창구</b> — 요청·티켓 확정·검수가 여기서 난다",
      "UE5 가 있어 합친 빌드를 돌린다 (⑺ 머지 전)",
      "<span class='no'>파견받지 않는다</span> — 워커가 아니다"]),
    ("마스터", ".57 · 이 서버", "master",
     ["큐·브로커·파견과 <b>검색 색인</b>(컨텍스트 문서·온톨로지·그래프)을 돌린다",
      "하위 티켓과 태스크 브랜치를 만들어 워커에 넘긴다",
      "<span class='no'>티켓을 대신 확정하지 않는다</span> · "
      "<span class='no'>소스 저장소에 push 하지 않는다</span>"]),
    ("워커", ".2 (RTX 3060) · .43 (BC-250)", "worker",
     ["배정받은 하위 티켓을 읽고 코드를 고친다",
      "자기 태스크 브랜치에 커밋하고 결과를 티켓에 남긴다",
      "<span class='no'>임시 저장소다</span> — 커밋 뒤 브랜치·캐시를 지운다"]),
]

_GATES = [
    ("등록", "작업 항목 검사", "작업 항목이 없거나 고칠 대상이 지금 코드와 맞지 않으면 등록이 거절된다"),
    ("대조", "티켓과 결과 대조", "항목이 됐는지, <b>티켓에 없는 것이 바뀌었는지</b> 티켓마다 본다"),
    ("합친 검사", "머지하기 전 한 번", "남은 티켓을 합쳐 빌드하거나 검사한다. <b>조각별로는 안 나오는 결함</b>이 여기서 난다"),
    ("사람", "버리기 · 머지 · 적용", "사용자가 결과를 보고 확정해야 분산작업 브랜치와 메인 브랜치가 움직인다"),
]


def _steps_html() -> str:
    out = []
    for n, title, who, body in _STEPS:
        human = " human" if n == "7" else ""
        out.append(
            f'<div class="step{human}"><div class="n">{n}</div><div>'
            f'<b>{html.escape(title)}</b> <span class="who">{html.escape(who)}</span>'
            f'<p>{body}</p></div></div>')
    return '<div class="steps">' + "".join(out) + "</div>"


def _machines_html() -> str:
    out = []
    for name, where, role, items in _MACHINES:
        lis = "".join(f"<li>{x}</li>" for x in items)
        out.append(f'<div class="card"><h3>{html.escape(name)}</h3>'
                   f'<div class="role">{html.escape(where)} · role={html.escape(role)}</div>'
                   f"<ul>{lis}</ul></div>")
    return '<div class="cols">' + "".join(out) + "</div>"


def _gates_html() -> str:
    rows = "".join(f"<tr><td><b>{html.escape(a)}</b></td><td>{html.escape(b)}</td>"
                   f"<td>{c}</td></tr>" for a, b, c in _GATES)
    return ("<table><tr><th>층</th><th>무엇</th><th>왜 있나</th></tr>"
            + rows + "</table>")


def render() -> str:
    """자립형 HTML — 외부 자원 0 (상태 화면과 같은 규약)."""
    flow = render_flow(load_flow("distributed-work"), "distributed-work")
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AX 클러스터 — 분산 작업</title>
<style>{_CSS}{_EXTRA}{SIDE_CSS}{FLOW_CSS}</style></head><body>
<div class="shell">{nav_html("/distributed-work")}<main>
<h1>분산 작업 — 일감 하나가 세 기계를 어떻게 도나</h1>
<div class="sub">에이전트 역할 · 파이프라인 7단계 · 사람이 개입하는 자리</div>
<div class="note">🔴 <b>손으로 그냥 커밋했을 때</b>의 흐름은 다른 화면이다 →
<a href="/commit-flow"><b>커밋 흐름</b></a> (컨텍스트 문서 · 로컬 초고 · 상용 2차 리뷰)</div>

<p class="lede">언리얼 프로젝트 한 덩어리의 작업을 <b>클래스 단위 조각</b>으로 쪼개
여러 기계의 에이전트에게 나눠 맡기고, 결과를 한 브랜치에 모아 <b>사람이 판단</b>하는
파이프라인이다. 자동화된 것은 <b>나르기와 채우기</b>이고, <b>무엇을 만들지</b>와
<b>이것으로 갈지</b>는 사람이 정한다.</p>

<div class="note"><b>세 종류의 에이전트가 있고, 역할이 겹치지 않는다.</b>
요청자는 <b>만들 것을 정하고 검수</b>하고, 마스터는 <b>쪼개서 나르고</b>, 워커는
<b>채운다</b>. 이 경계가 흐려지면 같은 일을 두 곳이 하거나 아무도 안 한다.</div>

<h2>플로우 — 요청 하나가 세 기계를 어떻게 도나</h2>
{flow}
<div class="legend"><span><b>■</b> 사람이 정하는 자리</span>
  <span>주황 점선 = 개선요청으로 되돌아가는 고리 (라운드 +1)</span></div>
<div class="note"><b>채널은 셋이고 방향이 비대칭이다.</b>
<code>HTTP + 토큰</code> — 워커·요청자가 마스터의 큐(8101)·브로커(8102)·등재(8103)를 부른다 ·
<code>SSH/scp</code> — <b>마스터가 워커에 미는 방향만</b> (파견·파일·UE5 빌드) ·
<code>git SSH</code> — 모든 기계가 Gitea(<code>gitea@…:Sim/&lt;프로젝트&gt;.git</code>)와 코드를 주고받는다.
[중요] <b><code>.33</code> 에서 마스터로 가는 SSH 는 없다</b> — 그래서 요청자는 마스터 로그를 볼 수 없고,
「왜 파견이 안 걸렸나」를 <b>큐가 말해 줘야</b> 한다. 마스터의 <code>origin</code> push 는 아예 막혀 있다
(<code>DISABLED://</code>) — 쓰기는 <code>gitea-write</code> 로만, 그것도 훅이 <code>task/*</code>·<code>attempt/*</code> 밖을 거절한다.</div>

<h2>에이전트 — 누가 무엇을 하나</h2>
{_machines_html()}

<h2>파이프라인 — 요청 하나가 도는 길</h2>
{_steps_html()}

<div class="note warn"><b>사람이 개입하는 자리는 둘이다.</b>
⑺ <b>전진</b>에서 「버그냐 구조 수정이냐」를 묻고, 마지막 <b>마감</b>에서 <code>main</code> 에
넣을지 정한다. 나머지는 승인 없이 돈다 — 대신 <b>게이트가 판정</b>한다.</div>

<h2>한 분산 작업은 여러 라운드를 돈다</h2>
<p class="lede">⑺ 에서 작업 브랜치를 한 칸 전진시킨 뒤 <b>더 고칠 것이 있으면 같은 작업에
조각을 더한다</b>. 그것이 라운드 2·3이고, 서브 브랜치 이름에 라운드 번호가 들어가
(<code>task/&lt;work&gt;/r2/&lt;조각&gt;</code>) 지난 라운드와 섞이지 않는다.
작업이 끝나는 것은 사람이 「더 없다」라고 할 때뿐이다.</p>
<div class="card" style="margin-top:.7rem">
  <div class="callrow">
    <code>등록</code><span>새 분산 작업을 연다 — <b>라운드 1</b></span>
    <code>개선요청</code><span>이미 있는 작업의 다음 사이클 — <b>사이클 = 현재 + 1</b>
      (값이 어긋나면 거절한다)</span>
    <code>마감</code><span><code>main</code> 머지 · 브랜치 정리 · 레드마인 이슈를 「완료」로</span>
  </div>
</div>

<h2>판정은 게이트가 한다 — 모델이 아니라</h2>
<p class="lede">결정적 검사(빌드·정적 분석)가 LLM 판단보다 위다. 모델은 <b>본문을 쓰고</b>,
통과 여부는 게이트가 말한다.</p>
{_gates_html()}

<h2>시작하려면</h2>
<div class="cols">
  <div class="card"><h3>작업을 요청하고 싶다</h3>
    <ul><li>작업 PC(<code>.33</code>)의 프로젝트 폴더에서 <code>claude</code> 를 켠다</li>
        <li>무엇을 만들지 한국어로 말한다 — 작업 항목·티켓 초안·등록은 스킬이 안내한다</li>
        <li>끝나면 세션이 <b>라운드 종결 대기</b>를 고지한다</li></ul></div>
  <div class="card"><h3>지금 상태가 궁금하다</h3>
    <ul><li><a href="/cluster">클러스터 상태</a> — 머신·서비스·큐에 열린 태스크</li>
        <li><a href="/ontology">온톨로지 뷰어</a> — 도메인·클래스·불변식</li>
        <li>일감과 진행은 레드마인(<code>:8080</code>)에 쌓인다</li></ul></div>
</div>

<div class="foot">이 화면은 <b>무엇인가</b>를 설명한다 — <b>지금 어떤가</b>는
<a href="/cluster">클러스터 상태</a>에 있다. 사실이 바뀌면 이 페이지가 아니라
파이프라인 정본(<code>~/CLAUDE.md</code> 7단계)이 먼저 바뀐다.</div>
</main></div></body></html>"""


def page() -> bytes:
    return render().encode("utf-8")
