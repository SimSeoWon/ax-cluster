# `#962` 웹 UI 프론트엔드 디자인 원칙 리서치 및 `ax-docsync` 연동 설계 보고서

> 작성일: 2026-11-29 · 작성: Antigravity (Gemini 4 Neon) 리서치 보고서  
> 관련 일감: Redmine `#962` (`[AX] 아이디어 — 웹UI 설명 페이지 상위 탭 통합 및 핵심 기능 플로우차트 비주얼라이저 확장`)  
> 참고 신뢰 출처:
> - **W3C WCAG 2.2** (Web Content Accessibility Guidelines — 명도 대비·가독성·포커스 국제 표준)
> - **Nielsen Norman Group (NN/g)** (다크 모드 UX·시각적 위계·점진적 공개·대시보드 내비게이션 연구)
> - **Google Material Design 3 (M3)** & **GitHub Primer** (다크 테마 Surface 계층·디자인 토큰·타이포 스케일·탭/레이아웃 규약)
> - **Diátaxis** (기술 문서 정보 구조 4분면 표준)
> - **C4 Model** (소프트웨어 아키텍처 다이어그램·플로우차트 가독성 UX 규약)  
> 대조 대상(AX 클러스터): `master/status.py` (`_CSS`), `master/webui/nav.py`, `master/webui/onboarding.py`, `master/webui/commit_flow.py`, `docs/document-registry.json`, `master/doc_sync/registry.py`  
> 목적: 웹 디자인 기초가 없어도 **왜 현재 AX 웹 UI의 시인성이 떨어지는지**를 공신력 있는 표준으로 이해하고, Codex가 `#962`를 구현할 때 바로 적용할 수 있는 **디자인 토큰·레이아웃·비주얼라이저·`ax-docsync` 연동 스펙**을 정리함.

---

## 1. 웹 디자인 기초 원칙 5가지 (신뢰 출처 핵심 요약)

웹 디자인은 "감각으로 예쁘게 꾸미는 일"이 아니라 **눈의 피로를 줄이고, 중요한 정보를 먼저 보게 만드는 공학적 규칙**입니다. 신뢰도 높은 5개 표준의 핵심만 추렸습니다.

### 1.1 명도 대비와 다크 모드 계층 (W3C WCAG 2.2 · Material Design 3 · GitHub Primer)
- **글자·요소 대비 기준 (WCAG 2.2 Level AA)**:
  - 일반 본문 글자: 배경 대비 **4.5:1 이상** (SC 1.4.3)
  - 큰 제목(24px 이상 또는 18.7px 굵게) · UI 테두리 · 다이어그램 선/화살표 · 포커스 표시: **3:1 이상** (SC 1.4.11)
- **다크 모드에서는 그림자 대신 '표면 밝기 단계(Tonal Elevation)'로 깊이를 만든다 (M3 · NN/g)**:
  - 다크 배경에서는 그림자(`box-shadow`)가 거의 보이지 않습니다.
  - 대신 **배경(가장 어두움) → 패널/카드(한 단계 밝음) → 강조 카드/선택 노드(두 단계 밝음)**처럼 3단계 밝기 차이를 주어야 화면이 평면적으로 뭉개지지 않습니다.
  - 완전한 순수 검정(`#000000`)과 완전한 순수 흰색(`#FFFFFF`)의 조합은 글자가 번져 보이는 **할레이션(halation)** 현상을 일으켜 눈이 빨리 피로해집니다. 채도를 살짝 뺀 다크 그레이와 오프화이트를 씁니다.
- **강조색의 채도 조절 (M3 · Primer)**:
  - 밝은 화면용 원색을 다크 배경에 그대로 올리면 눈이 시립니다. 다크 배경용 강조색은 채도를 낮추고 밝기를 올린 톤(파스텔·소프트 톤)을 씁니다.

### 1.2 시각적 위계와 읽기 폭 (NN/g · WCAG 2.2 · Primer)
- **위계(Visual Hierarchy) = 크기 · 굵기 · 밝기 · 여백의 질서**:
  - 사용자는 화면을 위에서 아래로 읽지 않고 **가장 크고 밝고 대비가 강한 요소부터 스캔**합니다.
  - 제목(`h1`·`h2`)은 반드시 본문보다 **크고, 굵고, 최소한 본문만큼 밝아야** 합니다. 제목을 흐린 회색으로 빼면 눈이 섹션 경계를 놓칩니다.
- **한 줄 읽기 폭 제한 (WCAG SC 1.4.8 · Primer)**:
  - 문장 한 줄이 너무 길면(와이드 모니터 전체 폭) 다음 줄로 시선이 넘어갈 때 길을 잃습니다.
  - 영문 기준 **65~80자**, 한글 기준 **35~45자(약 `65ch~78ch`)** 안으로 본문 폭을 제한하고, 줄 간격(`line-height`)은 **1.5~1.65배**, 문단 간격은 글자 크기의 **1.5~2배**를 확보합니다.

### 1.3 점진적 공개 (Progressive Disclosure — NN/g)
- **한 화면에 모든 설명을 다 욱여넣지 않는다**:
  - 처음에는 **핵심 구조·요약·상태**만 시원하게 보여주고, 세부 설명·코드 상수·예외 분기는 **클릭(상세 패널), 탭 전환, 아코디언(`<details>`)** 뒤에 숨겨 필요할 때 펼쳐 보게 합니다.
  - 특히 다이어그램 안의 작은 박스에 장문을 넣으면 가독성이 급락합니다.

### 1.4 정보 구조와 내비게이션 (NN/g · GitHub Primer · Diátaxis)
- **운영 화면과 설명 화면의 분리 (Diátaxis)**:
  - 문서가 한 페이지에 "개념 설명 + 튜토리얼 + 레퍼런스"를 섞으면 실패합니다.
  - AX 웹 UI에서는 **① 온보딩 허브(시작하기/목차)**, **② 기능별 비주얼라이저(원리 설명)**, **③ 운영 대시보드(실시간 상태·리뷰·로그)**를 명확히 갈라야 합니다.
- **좌측 세로 메뉴 + 상단 서브탭 조합 (NN/g · Primer)**:
  - 항목이 늘어나는 관리 도구에서는 **좌측 세로 내비게이션을 카테고리 그룹으로 묶고**, 같은 주제 안의 하위 화면 전환은 **상단 `UnderlineNav`(밑줄형 탭 바)**로 처리하는 것이 가장 스캔 속도가 빠릅니다.

### 1.5 아키텍처 다이어그램·플로우차트 가독성 (C4 Model UX)
- **노드 카드 내부 규약**: 모든 박스는 **① 제목(무엇인가) ② 역할/유형 배지(`[사람]`·`[로컬]`·`[결정적]`) ③ 핵심 1줄 설명**만 담아 깔끔하게 통일합니다.
- **"벌거벗은 화살표 금지(No Naked Arrows)"**: 모든 화살표에는 *무엇이 어떤 경로로 흐르는지*(`git push`, `HTTP 8102` 등) 라벨을 붙이되, 선과 글자가 겹치지 않도록 어두운 배경 필(Pill) 위에 얹습니다.
- **범례(Legend) 필수 + 5~15개 요소 제한**: 색상·선 스타일(실선/점선)의 뜻을 다이어그램 상단에 범례로 명시하고, 한 다이어그램에 노드가 너무 많으면 기능별로 분리합니다.

---

## 2. 현행 AX 웹 UI 실측 진단 (표준 대비 문제점)

| 진단 항목 | 현행 AX 코드 실측 | 표준 기준 대비 문제점 |
| --- | --- | --- |
| **Surface 명도 계층** | `status.py:458` `--bg:#0d1117`, `--card:#161b22`; `commit_flow.py:115,127` 레인 `#161b22`/`#12171e`, 노드 `#0d1117`, 선 `#30363d` | 배경과 노드가 같은 `#0d1117`이고 테두리 `#30363d` 대비가 1.8:1 수준(WCAG 3:1 미달)이라 **박스가 배경에 묻힘** |
| **타이포그래피 위계** | `status.py:465-467` `h1: 1.35rem`, `h2: 0.95rem; color: var(--dim)` | 섹션 제목(`h2`)이 본문(`15px`, `#e6edf3`)보다 **작고 흐려 위계가 역전됨** |
| **레이아웃 폭 & 여백** | `status.py:463` `max-width` 없음; `nav.py:32` `230px 1fr` | 와이드 모니터에서 표·카드·SVG가 화면 끝까지 늘어나 시선 피로가 큼 |
| **좌측 사이드바 IA** | `nav.py:19-29` 9개 항목이 그룹 구분 없이 1단 나열 + 모든 항목에 `<small>` 부제 | 설명 화면(`/onboarding`, `/commit-flow`)과 운영 화면이 섞이고, 9개×2줄 텍스트로 시각 노이즈 과다 |
| **SVG 플로우차트** | `commit_flow.py:88-140` `_BOX_H=66`, 34자 강제 줄바꿈, 정적 SVG, 단색 화살표 `#8b949e` | 좁은 박스에 텍스트 과밀, 인터랙션(클릭 상세·경로 강조) 없음, 5~6개 확장 시 복제 피로 |
| **CSS 파편화** | `status._CSS` + `onboarding._EXTRA` + `commit_flow._EXTRA` 문자열 이어붙이기 | 화면마다 스타일이 제각각이고 공통 디자인 토큰 수정이 어려움 |
| **문서 최신화 연동** | 설명·노드 텍스트가 `.py` 파일 내부에 하드코딩 | `ax-docsync` (`docs/document-registry.json`) 대상에서 빠져 있어 코드 변경 시 웹 UI 설명만 낡음 |

---

## 3. `#962` 프론트엔드 디자인 구현 스펙 (Codex 전달용)

> **AX 불변 제약 유지**: 외부 CDN·JS 프레임워크·웹폰트 **0개** (자립형 HTML + 인라인 CSS/SVG + 최소 바닐라 JS), `:8103` 무인증 공개 보안 규약(절대경로 `/home/sim`·내부 IP·계정·토큰 금지), 색 단독 정보 전달 금지(텍스트 배지·아이콘 병기).

### 3.1 공통 디자인 토큰 (`master/webui/theme.py` 신설 권장)
페이지별 CSS 문자열 덧붙이기를 중단하고 공통 토큰 파일로 통일합니다.

```css
:root {
  /* Surface 3단계 계층 (M3 Tonal Elevation) */
  --bg: #0b0f14;                /* 최하단 캔버스 */
  --surface: #131922;           /* 사이드바·카드·스윔레인 */
  --surface-elevated: #1c2532;  /* SVG 노드·호버·활성 패널 */
  --surface-subtle: #0f141c;    /* 교차 스윔레인·코드 블록 */

  /* 테두리 (WCAG Non-Text 3:1 근접) */
  --line: #2b3648;
  --line-strong: #46566e;

  /* 텍스트 (WCAG AA 4.5:1 이상) */
  --fg: #eaf0f6;                /* 주 본문·제목 */
  --fg-muted: #9aa7b8;          /* 보조 설명 (기존 #8b949e 대비 가독성 상향) */

  /* 시맨틱 액센트 (다크 배경용 소프트 톤) */
  --accent: #6cb6ff;            /* 링크·활성 탭·상용 LLM */
  --accent-soft: rgba(108, 182, 255, 0.14);
  --good: #57d171;              /* 정상·로컬 무료 LLM */
  --good-soft: rgba(87, 209, 113, 0.12);
  --warning: #e6b450;           /* 사람 게이트·주의 */
  --warning-soft: rgba(230, 180, 80, 0.14);
  --purple: #b891ff;            /* 추론/합성·에이전트 */
  --purple-soft: rgba(184, 145, 255, 0.13);
  --critical: #ff7b72;

  /* 레이아웃·타이포 스케일 */
  --max-w: 1360px;
  --prose-w: 74ch;
  --radius-sm: 8px;
  --radius-md: 12px;
}
```
- **타이포 위계**:
  - `h1`: `1.55rem`, `font-weight: 700`, `color: var(--fg)`, `letter-spacing: -0.015em`
  - `h2`: `1.1rem`, `font-weight: 650`, `color: var(--fg)`, 하단 `1px solid var(--line)` + 상단 여백 `2rem`
  - `body`: `15px / 1.65`, 본문 문단 `max-width: var(--prose-w)`
- **선택 기능**: `[data-theme="light"]` CSS 변수 세트 + 우측 상단 라이트/다크 토글 버튼(바닐라 JS 10줄, `localStorage` 저장)을 추가하면 주간·문서 열람 시인성이 크게 올라갑니다.

### 3.2 내비게이션 & 정보 구조 (`nav.py` + 상단 `UnderlineNav`)
1. **좌측 사이드바 2단 그룹화 (`220px` 고정, `.shell` `max-width: 1360px; margin: 0 auto`)**:
   - **그룹 1 — `가이드`**:
     - `시스템 설명 · 온보딩` (`/guide` 또는 `/onboarding` 허브) — 1개 상위 진입점으로 통합
   - **그룹 2 — `운영 · 조회`**:
     - `클러스터 상태` (`/cluster`)
     - `리뷰 · 플랜` (`/reviews`)
     - `작업 리포트` (`/reports`)
     - `LLM 사용량` (`/usage`)
     - `RAG 검색 로그` (`/rag-logs`)
     - `온톨로지 뷰어` (`/ontology`)
     - `컨텍스트 검색` (`/`)
   - 사이드바 항목의 상시 `<small>` 2줄 설명은 제거하고 `title` 속성(툴팁) 또는 활성 상태 보조 텍스트로 축소해 시각적 밀도를 낮춥니다.
2. **설명 페이지 전용 상단 Sticky 서브탭 (`UnderlineNav` 패턴)**:
   - `[개요 · 온보딩]` · `[분산 작업]` · `[커밋 흐름]` · `[RAG · 색인]` · `[일감 생명주기]` · `[멀티 에이전트]` · `[온톨로지]`
   - 기존 `/onboarding`, `/commit-flow` URL은 그대로 유지(또는 해당 탭 활성 상태로 렌더링)해 하위 호환성 100% 유지.

### 3.3 온보딩 허브 페이지 UX (Diátaxis 기반)
- **① 상단 요약 배너**: AX 클러스터가 해결하는 문제와 전체 구조를 3줄 이내로 요약.
- **② 3역할 요약 카드 (`요청자` · `마스터` · `워커`)**: 역할별 컬러 상단 바 + 핵심 책임 2개 + "하지 않는 일" 1개.
- **③ 비주얼라이저 갤러리 카드 (2×3 그리드)**:
  - 각 카드: 제목 + 한 줄 목적 + 핵심 흐름 칩 3개(예: `push → 합성 → 리뷰`) + `플로우 보기 →` 링크.
- **④ 공개용 빠른 시작 체크리스트**: `<details>` 아코디언으로 접어두어 초심자만 펼쳐 보게 함(절대경로·내부 IP·토큰 제외).

### 3.4 공용 인라인 SVG 비주얼라이저 + 상세 패널 (`master/webui/flow_svg.py`)
- **2열 반응형 레이아웃 (`1fr 340px`, 1100px 이하에서 1열 스택)**:
  - **좌측**: 자립형 인라인 SVG 플로우차트 (`--surface-elevated` 노드, 역할별 좌측 4px 컬러 바 + 우측 상단 유형 배지 `[사람]`/`[로컬]`/`[상용]`/`[결정적]`, 박스 높이 `78~84px`, 폰트 `14px`, 화살표 라벨은 어두운 배경 Pill 위에 배치).
  - **우측 (Sticky 상세 패널 — Progressive Disclosure)**:
    - 기본 상태: 다이어그램 상단 3요약(*언제 실행되나 / 트리거 / 사람 게이트*) + 범례.
    - **노드 클릭(또는 키보드 Tab+Enter)** 시: 해당 노드의 상세 설명, 입출력, 예외 분기, **실제 파이썬 코드 상수(모델명·체인·모듈)**를 표시하고, SVG에서 연결된 앞뒤 화살표를 하이라이트(바닐라 JS 30~40줄).

---

## 4. `ax-docsync` 연동 아키텍처 (웹 UI 페이지 자동 최신화)

> 사용자 요구(2026-11-29): *"문서 갱신 스킬(`ax-docsync`)에서 이 웹 UI 쪽 페이지들도 갱신되어야 한다."*

현재 [document-registry.json](file:///home/sim/ax-cluster/docs/document-registry.json)과 [registry.py](file:///home/sim/ax-cluster/master/doc_sync/registry.py)를 대조한 결과, `ax-docsync`는 **등록된 Markdown 문서를 `evidence`와 `inventory: true` 근거로 `plan → draft → 사람 diff 검토 → apply`** 하는 파이프라인입니다.

### 핵심 해법: 렌더러(Python)와 콘텐츠 정본(Markdown) 분리

```
docs/webui/
├── onboarding-guide.md          ← 온보딩 허브 문서 정본 (ax-docsync 관리)
└── flows/
    ├── distributed-work.md      ← 분산 작업 비주얼라이저 정본 (ax-docsync 관리)
    ├── commit-flow.md           ← 커밋 흐름 비주얼라이저 정본 (ax-docsync 관리)
    ├── rag-pipeline.md          ← RAG·색인 비주얼라이저 정본
    ├── issue-lifecycle.md       ← 일감 생명주기 비주얼라이저 정본
    ├── multi-agent.md           ← 멀티 에이전트·브로커 정본
    └── ontology.md              ← 온톨로지·드리프트 정본
            │
            ▼ (런타임 파싱 + 화이트리스트 {{상수}} 주입)
master/webui/
├── theme.py                     ← 공통 디자인 토큰·레이아웃·탭 CSS
├── flow_svg.py                  ← 공용 인라인 SVG 렌더러 + 상세 패널 JS
└── guide_pages.py               ← docs/webui/*.md 로더 + 라우트 렌더링
```

1. **정형 Markdown 포맷으로 `ax-docsync` 100% 호환**:
   - 각 `docs/webui/flows/*.md`는 사람이 읽고 diff를 검토하기 쉬운 정형 Markdown(메타 요약, 레인 표, 노드 표, 엣지 표, 노드별 상세 설명 섹션)으로 작성합니다.
   - `ax-docsync`가 Python 소스를 건드리지 않고 Markdown만 갱신하므로 **구문 파손 위험이 0**입니다.
2. **`docs/document-registry.json` 등록**:
   - `webui-onboarding` 및 각 `webui-flow-*` ID를 등록하고, 관련 핵심 모듈(`master/work/*.py`, `master/wayfinder.py`, `master/context_synth/*.py`, `master/skills/*/SKILL.md`)을 `evidence`로 연결(필요 시 `inventory: true`).
   - `instructions`에 **`:8103` 공개 보안 규약**(절대경로·내부 IP·계정·토큰 금지)과 **정형 표/섹션 구조 및 `{{상수}}` 플레이스홀더 보존** 규칙을 명시합니다.
   - 이후 기능 코드가 바뀌면 `.venv/bin/python -B -m master.doc_sync plan --since <커밋>`이 웹 UI 설명 문서도 자동으로 갱신 대상에 올립니다.
3. **코드 상수 플레이스홀더 이중 안전장치**:
   - 모델명·합성 체인처럼 코드에서 자주 바뀌는 값은 Markdown 안에 `{{SYNTH_MODEL}}`, `{{SYNTH_CHAIN}}`, `{{DRAFT_MODEL}}` 같은 화이트리스트 플레이스홀더로 두고, Python 렌더러가 런타임에 실제 상수를 주입합니다.
4. **자동 검증 테스트 (`master/test_webui_guides.py`)**:
   - `docs/webui/**/*.md` 전체 파싱·SVG 렌더링 성공 여부
   - 미등록 플레이스홀더·깨진 탭 링크 0건
   - `:8103` 금지 문자열(`/home/sim`, 토큰, 내부 IP 등) 0건
   - `docs/document-registry.json` 누락 등록 0건
   을 통합 테스트(`checks.json`)에 편입해 `ax-docsync apply` 직후 회귀를 즉시 차단합니다.

---

## 5. Codex 착수 시 권장 단계 (`#962` 구현 순서)

1. **1단계 — 기반 분리**: `master/webui/theme.py`(토큰·타이포·레이아웃) + `master/webui/flow_svg.py`(공용 SVG + 클릭 상세 패널 JS) + `docs/webui/` 마크다운 파서 구현.
2. **2단계 — 네비게이션·허브·기존 2종 이전**: `nav.py` 2단 그룹화, 온보딩 허브(`docs/webui/onboarding-guide.md`) 신설, 기존 `/onboarding`·`/commit-flow`를 `docs/webui/flows/*.md` + 새 렌더러로 이전해 **시인성 개선을 브라우저에서 먼저 확인**.
3. **3단계 — `ax-docsync` 등록 및 검증 테스트**: `docs/document-registry.json` 등록, `master.doc_sync plan` 인식 확인, `test_webui_guides.py` 및 기존 3개 웹 UI 테스트(`test_usage_nav.py`, `test_commit_flow_page.py`, `test_webui_side_nav.py`) 통과 확인.
4. **4단계 — 신규 비주얼라이저 4종 확장**: `rag-pipeline.md`, `issue-lifecycle.md`, `multi-agent.md`, `ontology.md`를 같은 정형 포맷으로 순차 추가.
