# #1089 — Claude Code `Skills over MCP` 리서치 및 AX 클러스터 활용 분석 보고서

> 작성일: 2026-12-01 · 작성: Antigravity (Gemini 4 Neon) 리서치 보고서  
> 관련 일감: Redmine `#1089` (`아이디어 — 추후 검토 수집`)  
> 연관 일감: `#1047` (`reports/research/2026-11-28-1041-e-mcp-surface-curation.md`) · `#1053` (`reports/research/2026-11-28-1053-claude-code-code-mode.md`) · `#939` (`reports/research/2026-11-13-939-agent-skills-interview-analysis.md`)  
> `.57` 마스터 환경 실측: `Claude Code 2.1.332` (지원 버전 충족) · Python `mcp 2.0.0` (`Tasks`·`Elicitation` 타입 내장, `skills` 타입 미내장)

---

## 1. 개요: `Skills over MCP`란 무엇인가?

**`Skills over MCP`** (프로토콜 확장 식별자: `io.modelcontextprotocol/skills`, SEP-2640 계열)는 MCP(Model Context Protocol) 2주년(2026년 11월 말)에 맞춰 Anthropic이 **Claude 및 Claude Code (`v2.1.332+` Public Beta)** 에 도입한 아키텍처 확장이다.

기존 MCP 서버는 에이전트에게 **원시 도구(Tools)와 데이터(Resources)** 만 제공했고, *"이 도구들을 어떤 순서와 규칙으로 조합해 업무를 수행해야 하는가"* 는 에이전트의 추론이나 로컬에 별도 설치한 `SKILL.md`에 의존했다. **`Skills over MCP`는 MCP 서버가 자체 도구와 함께 표준 Agent Skills(`SKILL.md` + `references/` + `scripts/`)를 프로토콜로 직접 배포**하게 해준다.

| 구분 | 기존 로컬 스킬 + MCP 분리 | **`Skills over MCP` (신규)** |
|---|---|---|
| **배포 방식** | 각 PC/저장소(`.claude/skills`, `.agents/skills`)에 파일 복사·배달 | **MCP 서버가 직접 서빙** (클라이언트 설치 불필요) |
| **버전 동기화** | 커밋·배달(`master.client update`)로 수동/주기 동기화 | **서버 업데이트 즉시 모든 클라이언트에 자동 반영** |
| **컨텍스트 로딩** | 로컬 frontmatter 스캔 후 필요 시 읽기 | **점진적 공개(Progressive Disclosure)**: 시작 시 카탈로그만, 실행 시 본문 on-demand 로드 |
| **Claude Code UI** | `/스킬명` | **`/server:skill`** 네임스페이스로 자동 노출 (예: `/ax-projects:ax-plan`) |

---

## 2. 프로토콜 동작 원리 및 동반 기능

### 2.1 `io.modelcontextprotocol/skills` 프로토콜 흐름
1. **능력 선언**: 서버가 `server/discover`에서 `io.modelcontextprotocol/skills` 확장을 선언한다.
2. **경량 목록 조회 (`skills/list`)**: 세션 시작 시 스킬 이름(최대 64자)과 발동 설명(최대 1024자)만 받아 컨텍스트 비대화를 막는다.
3. **온디맨드 본문 취득 (`skills/get` + `resources/read`)**: 실제 작업과 매칭되거나 사용자가 `/server:skill`을 호출할 때 `skill://<server>/<skill>/SKILL.md` 리소스를 읽는다.

### 2.2 동반 출시된 MCP 핵심 기능 2종
- **`Tasks` (장기 비동기 작업)**: MCP 서버가 긴 백그라운드 작업을 실행하고 상태 조회/취소(`CreateTask`, `GetTask`, `CancelTask`)를 표준 프로토콜로 제공.
- **`Elicitation` (실행 중 사람 확인·입력 요청)**: MCP 서버가 파괴적 작업 실행 직전 클라이언트 UI를 멈추고 사용자에게 확인이나 입력(폼/URL)을 직접 요청.

- **`.57` 마스터 실측 결과**: 설치된 Python `mcp 2.0.0` SDK(`mcp.types`)를 직접 확인한 결과, **`Tasks`와 `Elicitation` 타입은 이미 `mcp 2.0.0`에 내장**되어 있다(`CreateTaskResult`, `ElicitRequest`, `FormElicitationCapability` 등). 반면 **`skills` (`skills/list`, `skills/get`) 타입은 아직 `mcp 2.0.0`에 내장되어 있지 않아** 서버 측 구현에는 SDK 업데이트 또는 커스텀 확장 핸들러가 필요하다.

---

## 3. 보안 모델: `PreSkillShellCommand` 훅

- **위협**: `SKILL.md` 내부의 인라인 셸 명령(`` !`command` ``)은 스킬 로딩 렌더링 단계에서 실행되므로 기존 `PreToolUse` 훅으로 가로챌 수 없다.
- **해결책 (`PreSkillShellCommand`, Claude Code `2.1.332` 도입)**: 스킬 로딩 중 인라인 셸 명령 실행 직전에 발동하는 전용 라이프사이클 훅. `.claude/settings.json`에 등록해 신뢰하지 않는 외부 MCP 서버 스킬의 셸 실행을 사전 검사·차단할 수 있다.

---

## 4. AX 클러스터 적용성 분석 (좋은 점 vs 현실적 제약)

### 4.1 장점
1. **스킬 배달·드리프트 부담 해소 가능성**: `ax-projects` / `ax-client` MCP 서버가 `master/skills/` 정본을 직접 서빙하면 서버 재기동만으로 모든 접속 클라이언트가 최신 스킬을 사용하게 된다.
2. **MCP 도구 표면 큐레이션(`#1047`)과의 시너지**: Claude Code의 **MCP Tool Search(지연 로딩)** + **Skills over MCP(절차적 플레이북 온디맨드 로딩)** 를 결합하면, 65~66개 도구 환경에서 컨텍스트 효율과 도구 선택 정확도를 동시에 높일 수 있다.
3. **동반 기능(`Tasks`·`Elicitation`)의 AX 정합성**: `Tasks`는 분산 작업 대기(`#798`), `Elicitation`은 마감(`finalize`)·파괴적 작업의 사람 게이트 확인 후보 기술이다.

### 4.2 제약 및 리스크
1. **멀티 하네스(Claude · Codex · Antigravity) 호환성 격차**: 현재 네이티브 `/server:skill`과 `PreSkillShellCommand`는 Claude Code `2.1.332+` Public Beta 기준이므로, 기존 `master.client deliver` 로컬 배달을 당장 대체할 수 없다.
2. **`.57` Python `mcp 2.0.0` SDK 미지원**: `skills/list`·`skills/get` 타입이 아직 없어 성급한 자체 구현은 표준 확정 시 재작업 위험이 크다.
3. **도구 분열 방지 원칙**: 로컬 파일 정본(`master/skills/`, `master/client/skills/`)을 단일 소스(SSOT)로 두고, MCP 서버는 그 디렉터리를 그대로 읽어 서빙하는 이중 배포 구조여야 지휘자 간 동작 분열을 막을 수 있다.

---

## 5. 결론 및 권장 전략

| 단계 | 권장 조치 | 시기 |
|---|---|---|
| **현재 (관찰·보안 가드)** | 외부 MCP 서버 연결 시 `.claude/settings.json`에 `PreSkillShellCommand` 훅 검토. AX 내부 스킬 정본은 기존 로컬(`master/skills/`) 유지. | 즉시 |
| **단기 (선행 정비)** | `#1047`(MCP 도구 표면 큐레이션)과 `mcp 2.0.0`에 이미 내장된 `Elicitation`/`Tasks` 활용 가능성 검토. | M9 아이디어 검토 시 |
| **중기 (파일럿)** | Python `mcp` SDK의 `io.modelcontextprotocol/skills` 정식 지원 및 Codex 호환성 확인 후, `ax-projects`가 `master/skills/` 정본을 그대로 서빙하는 이중 배포로 시범 도입. | SDK 정식 지원 후 |
