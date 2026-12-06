# 세부 리포트 03: God Module 아키텍처 부채 및 리팩터링 설계

- **작성일**: 2026-12-06
- **상위 총괄 리포트**: [2026-12-06-cs-engineering-overview.md](2026-12-06-cs-engineering-overview.md)
- **핵심 진단 대상**: 프로덕션 상위 10개 대형 모듈 (AST 복잡도·함수 길이·Import Fan-out·Git Churn 실측)

---

## 1. 현황 실측: AST 복잡도 및 God Module 프로파일

상위 10개 대형 프로덕션 파일에 대해 Python `ast` 모듈로 라인 수(LOC), 함수/클래스 수, Import Fan-out, 최장 함수 길이(MaxFnLOC), 최대 순환 복잡도(MaxCC, 중첩 블록 포함)를 실측한 결과다.

| 파일 | LOC | Churn | 함수 수 | 클래스 | Imports | 최장 함수 (LOC / CC) | 병목 유형 |
|---|---:|---:|---:|---:|---:|---|---|
| `master/client/bundle.py` | **2,841** | **93** | 109 | 3 | 21 | `_deliver` (201L / CC 44) | **다중 책임 집적** (OS·스킬·권한·배달 혼재) |
| `client/runtime/client_mcp.py` | **2,448** | **54** | 78 | 1 | 10 | `dispatch_tool` (176L / **CC 116**) | **거대 조건 분기 디스패처** |
| `master/task_queue/server.py` | **1,930** | **76** | 111 | 15 | **30** | `_run_http_server` (**1,533L / CC 295**) | **클로저 중첩 모놀리스** (파일의 79%가 단일 함수 내부) |
| `master/work/review.py` | **1,923** | 28 | 45 | 6 | 10 | `advance_work` (269L / CC 77) | **거대 절차적 상태 머신** |
| `master/projects/mcp_server.py` | **1,804** | **87** | 81 | 0 | 22 | `_search_context` (55L / CC 12) | **평면적 툴 집적** (함수는 작으나 81개 툴이 한 파일) |
| `master/work/runner.py` | **1,759** | **55** | 63 | 5 | 24 | `run_worker_session1` (173L / CC 51) | **실행·회수·세션 관리 혼재** |
| `master/work/followup.py` | **1,754** | — | 61 | 4 | 22 | `prepare_round` (129L / CC 55) | **후속 검사·통합·노트 혼재** |
| `master/work/infer.py` | **1,691** | **53** | 43 | 3 | 18 | `commit_task` (**437L / CC 94**) | **Git·파견·응답 파싱 거대 함수** |
| `master/wayfinder.py` | **1,662** | — | 83 | 5 | 8 | `claim` (79L / CC 28) | **도메인 로직 집적** (함수 크기는 양호) |
| `master/events/consumer.py` | **1,396** | 33 | 45 | 3 | 19 | `process_event` (306L / CC 58) | **이벤트 라우팅·색인·게이트 혼재** |

> **[참고]** 4개월간 전체 1,992 커밋 중 `refactor` 커밋은 **12건(0.6%)**에 불과했으며, `master/` 루트 직하에 64개 프로덕션 모듈(23,021 LOC)이 평면 배치되어 있다.

---

## 2. CS·산업계 리서치 근거: LLM 시대의 모듈성(Modularity)

### 2.1 Context Window Illusion & Context Rot
최신 LLM 코딩 에이전트 연구(2025–2026)는 대형 컨텍스트 윈도우(128k~1M)가 모듈성의 필요성을 없애지 않고 오히려 **더 중요하게 만든다**는 사실을 입증했다.
- **공유 토큰 예산(Shared Token Budget)**: 시스템 프롬프트, MCP 툴 스키마, 대화 이력, 테스트 로그가 같은 윈도우를 공유한다. `bundle.py`(2,841 LOC ≈ 25,000+ 토큰) 하나를 읽는 것만으로 프롬프트 캐시와 어텐션 예산의 상당 부분이 소모된다.
- **위치 편향(Lost-in-the-Middle / Context Rot)**: 파일이 1,500줄을 넘어가면 파일 중간에 있는 불변식이나 에지 케이스 분기를 LLM이 놓치고 환각이나 부분 패치를 낼 확률이 급증한다.
- **비대칭 입출력 한계**: 읽기는 길게 가능해도 안전하게 패치할 수 있는 출력 범위는 작다. **단일 책임·400~600 LOC 이하의 모듈**이 LLM의 최고 정확도(High-Recall Sweet Spot)와 최저 토큰 단가를 동시에 달성한다.

### 2.2 Strangler Fig + Test-Driven Refactoring
AX Cluster는 이미 **Test/Prod LOC 비율 0.78 (86,541 LOC 테스트)**이라는 강력한 안전망을 보유하고 있다. 이는 AI 에이전트를 활용한 **Strangler Fig(교살자 무화과) 점진적 분해**에 이상적인 조건이다.
- **원칙**: 한 번에 전면 재작성(Big-Bang Rewrite)하지 않는다. 기존 파일의 외부 인터페이스(import 경로·함수 시그니처)를 파사드(Facade)로 유지한 채, 내부 구현을 Bounded Context별 서브모듈로 한 슬라이스씩 추출하고 기존 테스트가 100% 통과함을 매 단계 검증한다.

---

## 3. Top 5 God Module 맞춤형 분해 설계

### 3.1 `master/projects/mcp_server.py` (1,804 LOC / Churn 87회 — 가장 쉽고 ROI가 높음)
- **진단**: 개별 함수는 55L 이하 / CC 12 이하로 이미 깔끔하다. 다만 RAG, 온톨로지, 플랜, 인터뷰, 웨이파인더, 건강도, 일감 제어 등 **7개 도메인의 81개 MCP 툴이 한 파일에 모여 있어** 어떤 도메인을 고쳐도 이 파일이 매번 충돌/변경된다.
- **분해안**: `master/projects/tools/` 패키지를 신설해 도메인별 레지스트리로 분리.
  - `tools/rag.py`, `tools/ontology.py`, `tools/plan.py`, `tools/wayfinder.py`, `tools/health.py`, `tools/issue.py`, `tools/orchestration.py`
  - `mcp_server.py`는 각 모듈의 `register(mcp)`를 호출하는 **100줄 미만의 조립기(Assembler)**로 축소.

### 3.2 `master/task_queue/server.py` (1,930 LOC / Churn 76회 / `_run_http_server` 1,533L, CC 295)
- **진단**: HTTP 서버 기동 함수 `_run_http_server` 내부에 클로저 형태로 모든 엔드포인트 핸들러와 상태 전이 로직이 중첩되어 있다. 단위 테스트 시 HTTP 레이어와 도메인 로직을 분리하기 어렵다.
- **분해안**: **Hexagonal / 3-Layer 분리**
  - `routes_work.py`, `routes_task.py`, `routes_admin.py` (HTTP 요청 파싱·응답 직렬화만 담당)
  - `service.py` (claim/lease/fencing/heartbeat 순수 도메인 로직 — HTTP 무의존)
  - `server.py` (앱 팩토리 + 미들웨어/인증 바인딩, <200 LOC)

### 3.3 `master/client/bundle.py` (2,841 LOC / Churn 93회 — 변경 빈도 1위)
- **진단**: Windows/Linux 머신 프로파일, Claude/Codex/Antigravity 설정 생성, 스킬 복사, 권한/ACL 설정, 원격 배달(`_deliver` 201L/CC 44)이 한 파일에 결합되어 있다.
- **분해안**: **Strategy + Builder 패턴**으로 타겟별 분리.
  - `master/client/targets/windows.py`, `targets/linux.py`
  - `master/client/assets/skills.py`, `assets/codex_config.py`, `assets/claude_config.py`
  - `master/client/deliver.py` (전송·체크섬 대조 엔진)
  - `bundle.py`는 기존 호출 호환용 파사드 유지.

### 3.4 `client/runtime/client_mcp.py` (2,448 LOC / `dispatch_tool` CC 116)
- **진단**: `dispatch_tool` 함수가 거대한 조건 분기(`if name == ...`)로 116개의 분기 경로를 가진다.
- **분해안**: **Command Registry (Dictionary Dispatch) 패턴** 적용.
  - `@tool("name")` 데코레이터 또는 핸들러 맵으로 `dispatch_tool`을 **15줄 / CC 3**으로 축소하고, 도메인별 핸들러를 `client/runtime/handlers/`로 분리.

### 3.5 `master/work/infer.py` (`commit_task` 437L / CC 94) & `review.py` (`advance_work` 269L / CC 77)
- **진단**: 하나의 거대 함수가 Git 워크트리 조작, 에이전트 실행, 출력 파싱, 게이트 검증, Redmine 기록을 모두 순차 처리한다.
- **분해안**: **Pipeline Stage 패턴** — 각 단계를 입출력 데이터클래스가 명확한 순수 함수(`prepare → execute → verify → persist`)로 분리. (참고: 최근 `#1171`의 `finish_record` 단계 분리 커밋 `4f0d5fa`가 정확히 이 방향의 모범 사례다.)

---

## 4. 지속 가능한 아키텍처 가드레일 (재발 방지)

리팩터링은 한 번으로 끝나지 않으므로 기존 `master/health_check.py`에 정량 가드레일을 추가한다.
1. **모듈 소프트 캡 (Soft Cap)**: 프로덕션 파일 **800 LOC**, 단일 함수 **80 LOC**, 함수 순환 복잡도 **CC 15** 초과 시 건강도 리포트에 경고 표시.
2. **리팩터링 예산제 (15% Rule)**: 매 마일스톤(또는 20개 일감)마다 최소 2~3개 일감을 순수 구조 개선(Churn Top 파일 분할)에 배정. (`refactor` 비율 0.6% → 10~15% 정상화)
3. **네임스페이스 정리**: `master/` 루트에 흩어진 64개 모듈을 장기적으로 `master/core/`, `master/wayfinder/`, `master/issue/` 등 도메인 패키지로 점진 이동.
