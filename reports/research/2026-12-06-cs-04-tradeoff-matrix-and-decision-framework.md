# 세부 리포트 04: CS 트레이드오프 매트릭스 및 의사결정 프레임워크

- **작성일**: 2026-12-06
- **상위 총괄 리포트**: [2026-12-06-cs-engineering-overview.md](2026-12-06-cs-engineering-overview.md)
- **핵심 대상**: 1인 분산 시스템(4대 머신)의 품질 속성 충돌, Sensitivity Point, ATAM-Lite 및 경량 ADR 도입

---

## 1. 1인 분산 시스템의 본질적 딜레마

소프트웨어 아키텍처의 제1법칙은 **"모든 설계 결정은 트레이드오프이며, 은탄환(No Silver Bullet)은 없다"**는 것이다. 특히 AX Cluster처럼 **1인 개발자가 4대의 물리 머신과 다중 AI 에이전트를 운영하는 분산 시스템**에서는 우발적 복잡성(Accidental Complexity)이 인지 부하를 기하급수적으로 증폭시킨다.

- **관측성 세금 (Observability Tax)**: 장애 1건을 추적하기 위해 `.57` systemd 로그, `.2`/`.33` Windows 예약 작업(Session 1) 로그, `.43` Fedora Ollama/SSH 로그, Gitea/Redmine 상태를 교차 확인해야 한다. (예: `.2` 시계 20초 오차 보정, Windows Session 0 vs 로그인 세션 문제 등)
- **부분 실패 (Partial Failure)**: 분산 환경에서는 "배달 성공 여부", "워커 OAuth 만료", "oneshot 900초 타임아웃" 같은 부분 실패가 상시 발생하며, 이를 방어하는 코드(방어적 게이트·재시도·정리 로직)가 전체 코드의 상당 비중을 차지한다.

---

## 2. AX Cluster 6대 핵심 트레이드오프 매트릭스

현재 시스템의 아키텍처와 운영 규칙을 CS 품질 속성(Quality Attributes) 관점에서 해부한 매트릭스다.

| 트레이드오프 축 | 현재 선택 (AX Cluster) | 얻는 품질 속성 | 지불하는 비용 (Trade-off) | 권장 균형점 (Target State) |
|---|---|---|---|---|
| **1. 안전성(Fail-Closed) vs 개발 속도** | 극단적 안전성 (모든 일감에 6단계 인터뷰·리포트·2회 wrapup·게이트 강제) | 무인 사고 0, 높은 감사 추적성 | 프로세스 세금 **60%**, 소규모 수정 피로도, `refactor` 0.6% | **위험도 차등 게이트** (Track S/M/L) 도입 |
| **2. 문서 SSOT vs 코드/DB SSOT** | 다층 수동 문서 (`README`, `HANDOFF`, `PLAN`, `reports`, Redmine) | 세션/지휘자 교대 시 높은 맥락 보존 | 인수인계 단독 커밋 **10.5%**, 드리프트 감시(`doc_sync`) 유지비 | **상태/메트릭은 코드·DB 동적 뷰**, 문서는 **설계 결정(ADR)만** 보관 |
| **3. 테스트 격리 vs 피드백 속도** | 237개 파일마다 별도 Python 프로세스 기동 | 전역 상태 오염 원천 차단 | 프로세스 기동 오버헤드, 136종 정규식 유지, 미등록 26개 누락 | `pytest-xdist` 워커 풀 + `monkeypatch` + AST 기반 **Tier 0 TIA** |
| **4. 수평 분산 파견 vs 단일 세션 집중** | 7단계 분산 + Wayfinder 다중 사이클 | 증분 컴파일 안정성, UE 빌드 오프로딩 | 실측 **+90% 비용 / +12% 속도** (암달의 법칙 직렬 구간 지배) | **UE 빌드·대규모 독립 구현**만 분산, 일반 Python 수정은 로컬/단일 세션 |
| **5. 로컬 추론(BC-250) vs 클라우드 API** | 컨텍스트 합성·초안은 로컬(`gemma4`/`qwen`), 본문·판정은 클라우드(Claude/Codex/Neon) | 반복 색인·배치 API 비용 0 | BC-250 메모리 압박(35B 상주시 513MB 여유), 모델 적합도 관리 | **현재 하이브리드 유지** + 로컬은 14B 이하 안정권 고정, 클라우드는 캐시 히트율 최적화 |
| **6. 프로세스 분리 vs 모듈러 모놀리스** | 마스터 내 3개 상주 HTTP 서비스(`8101`/`8102`/`8103`) + 3개 oneshot 타이머 | 장애 격리, 독립 재기동 | 서비스 간 신선도 판정(`WAIT_FOR`), 재기동 대기, 인증·포트 관리 | **현재 경계 유지하되 내부 God Module을 Bounded Context별 패키지로 분해** |

---

## 3. CS·산업계 리서치 기반 의사결정 프레임워크: ATAM-Lite + ADR

전통적인 SEI **ATAM(Architecture Tradeoff Analysis Method)**은 다수의 이해관계자와 수일간의 워크숍을 전제로 하므로 1인 프로젝트에 부적합하다. 대신 핵심 원리만 추출한 **ATAM-Lite**와 **경량 ADR(Architecture Decision Record)**을 AX Cluster의 설계 프로세스(Track L 및 `docs/settled-decisions.md`)에 결합한다.

### 3.1 ATAM-Lite: 착수 전 5분 자가 진단 체크리스트 (Track L 전용)
새 아키텍처나 운영 규칙을 도입하기 전, 다음 3가지만 명시적으로 답한다.

1. **품질 드라이버 2개 선정 (Zero-Sum 강제)**:
   - *"이 변경은 무엇을 얻고, **무엇을 의도적으로 포기**하는가?"*
   - (예: *"비동기 CD로 지휘자 세션 속도를 얻는 대신, 배포 실패의 즉시 동기 차단을 포기하고 Redmine/웹 경보로 대체한다."*)
2. **민감도 지점(Sensitivity Point) 식별**:
   - *"이 변경이 실패하거나 부하가 걸릴 때 시스템에서 가장 먼저 깨지는 1곳은 어디인가?"*
   - (예: *BC-250 메모리 513MB 여유, SQLite WAL 동시 쓰기, Windows Session 1 비로그인 상태 등*)
3. **인지 부하 / 운영성 게이트 (Operational Excellence)**:
   - *"6개월 뒤 새 세션의 AI 에이전트(또는 나)가 이 구조를 이해하고 고치는 데 몇 개의 파일과 문서를 읽어야 하는가?"*
   - 파일 5개 이상을 동시에 고쳐야 한다면(Change Amplification) 설계를 재검토한다.

### 3.2 경량 ADR (Michael Nygard 포맷) 표준화
현재 AX Cluster의 설계 결정은 `PLAN.md`, `docs/settled-decisions.md`, `docs/1~17-*.md`, `reports/NNN-*.md`, `AGENTS.md`에 흩어져 있어 "왜 이 규칙이 생겼는지" 찾으려면 여러 문서를 뒤져야 한다.
- Track L 아키텍처 결정에 한해 `docs/adr/NNNN-<slug>.md` (20~40줄 내외)로 고정 포맷 기록:
  - **Status**: Proposed / Accepted / Superseded by ADR-XXXX
  - **Context**: 문제 상황과 실측 수치
  - **Decision**: 선택한 대안
  - **Consequences (Trade-offs)**: 얻는 것(+) / 포기하는 것(−) / 감시 지표(KPI)

---

## 4. 종합 우선순위 및 실행 제언

4편의 세부 리포트를 종합할 때, **가장 적은 비용으로 가장 큰 공학적 레버리지**를 내는 실행 순서는 다음과 같다.

1. **[1순위 · 프로세스] Track S 경량 경로 + Zero-Commit Handoff** (세부 리포트 02)
   - 프로세스 세금(60%)을 즉시 절반 이하로 낮춰 향후 리팩터링과 기능 개발의 여력을 확보한다.
2. **[2순위 · 재현성/품질] `pyproject.toml` + lockfile + 미등록 26개 테스트 편입** (세부 리포트 01)
   - 환경 재현성과 9.9%의 회귀 사각지대를 단기간에 제거한다.
3. **[3순위 · 구조] `mcp_server.py` → `task_queue/server.py` → `bundle.py` 순 Strangler 분해** (세부 리포트 03)
   - Churn 최상위 파일의 크기를 1/5로 줄여 LLM 컨텍스트 토큰 비용과 Context Rot를 근본적으로 개선한다.
4. **[4순위 · 자동화] `pytest-xdist` + AST TIA + 비동기 CD(`ax-deploy`) 분리** (세부 리포트 01·04)
   - 개발 피드백 루프를 수 초대로 단축하고 지휘자 세션을 인프라 대기로부터 완전히 해방한다.
