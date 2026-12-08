# 코드베이스 건강도 검사 보강 리서치 및 현행 대조 리포트

- 작성일: 2026-12-09
- 대조 대상 소스: `master/health_check.py`, `master/batch/health.py`, `reports/260-1111-health-check-context-pollution.md`, `reports/research/2026-12-03-1097-p1-codebase-health.md`
- 목적: 코드베이스 손상 증거의 다양성과 경중(확신도·폭발 반경·활성도·권장 조치)을 소프트웨어 공학 이론·실증 연구와 대조하고, 현행 AXCluster 건강도 검사(`hc2`)의 구조적 갭과 보강 방향을 정리한다.

---

## 1. 문제 의식

현행 건강도 검사(`master/health_check.py`)는 크기·복잡도·주석 비율·중복·로그 수치를 모아 상용 LLM에 넘기고, **단일 스칼라 점수(`0.0~1.0`)**와 **단일 판정(`의심`, `>= 0.6`)**으로 귀결시킨다.

그러나 실제 코드베이스가 망가졌다는 증거는 성격과 경중이 다르다.
- **파일 라인 수가 많다** → 정당한 예외(데이터 테이블, 프로토콜 정의 등)가 많으므로 단독 결함이 아니라 **의심·조사 트리거**다.
- **불필요하거나 낡은 주석·주석 처리된 코드가 많다** → 가독성과 에이전트 컨텍스트를 흐리는 **위생·청소 대상**이다.
- **연결이 끊긴 레거시·Dead Code가 남아 있다** → 오탐이 적고 혼선·유지비용만 남기므로 **확정 제거 대상**이다.
- **책임 혼재·순환 의존·허브 병목이 쌓였다** → 단순 청소로 안 끝나며 **아키텍처 리뷰·분할 대상**이다.

---

## 2. 이론 및 실증 리서치 요약

| 분야 / 출처 | 핵심 개념 | 건강도 검사 설계 시사점 |
|---|---|---|
| **Robert C. Martin**, *Clean Code* Ch. 17 | `C1~C5`(부적절·낡은·중복·주석 처리된 코드), `G4`(안전장치 무력화), `G5`(중복), `G6`(추상화 수준 혼재), `G9`(Dead Code), `G12`(Clutter) | 주석은 비율이 아니라 **낡은 주석(C2)·주석 처리된 코드(C5)** 여부가 핵심. Dead Code(G9)는 즉시 제거 대상. |
| **Martin Fowler & Kent Beck**, *Refactoring* | 5대 코드 스멜: Bloaters / OO Abusers / Change Preventers(Divergent Change, Shotgun Surgery) / Dispensables(Dead Code, Comments) / Couplers | 원전은 수치 심각도가 없으며, 업계·학계는 **변경 비용(인지 부하)**과 **폭발 반경(Blast Radius)**으로 경중을 구분. |
| **El Emam 외**, 실증 소프트웨어 공학 | LOC의 **크기 교란(Size Confounder)** 효과 및 **스멜 복합 발생(Co-occurrence)** | 파일 크기(LOC)를 통제하면 단일 스멜의 결함 예측력은 약해짐. 반대로 **여러 스멜이 같은 파일에 겹칠 때** 유지보수 비용·결함률이 급증. |
| **G. Ann Campbell (SonarSource)**, Cognitive Complexity | 순환 복잡도(테스트 가능성) vs **인지 복잡도**(흐름 단절 + 중첩 깊이 페널티) | 평탄한 Guard Clause와 깊은 중첩을 구분. 개발자 이해 시간(r≈0.65)과 강한 상관. |
| **Adam Tornhill & Markus Borg (CodeScene)**, *Code Red* (39개 프로덕션 DB) | **Hotspot = Complexity × Git Churn**, Code Health(1~10) 복합 점수 | 아무도 안 건드리는 복잡한 코드보다 **복잡하면서 자주 바뀌는 파일**이 실제 비용·결함(최대 15배)·속도 저하(43~100%+)의 주원인. AI 에이전트 정확도에도 영향. |
| **아키텍처 스멜 연구** (Arcan, Designite 등) | 미시 Code Smells vs 거시 **Architectural Smells**(Cyclic Dependency, Hub-like Dependency, God Component) | 파일 단위 린팅과 의존성 그래프 기반 아키텍처 검사는 범위·심각도·수정 비용이 완전히 다름. |
| **주석·데드 코드 실증 연구** | 코드-주석 공진화 단절, *"거짓말하는 주석은 없는 것보다 나쁘다"* | 유지보수 시간의 50~58%가 코드 이해에 쓰임. 주석 처리된 옛 코드는 컴파일 검증에서 빠져 빠르게 부패하고 모호성을 유발. |
| **SonarQube Clean Code Taxonomy (MQR)** | 3대 품질 축(Security / Reliability / Maintainability) × 5단계 심각도(Blocker~Info) | 1차원 점수 대신 **품질 축별·맥락별 심각도**를 분리 매핑. |
| **Caitlin Sadowski 외**, *Google Tricorder* (ICSE 2015 / CACM 2018) | **실효 오탐(Effective FP)** 정의, **10% 미만 규칙**(플랫폼 5% 이하), Actionable Fix, `"NOT USEFUL"` 피드백 루프 | 문법적으로 맞아도 개발자가 보고 싶지 않으면 오탐. 실행 가능한 조치와 규칙별 오탐 피드백이 없으면 검사 신뢰가 붕괴. |

---

## 3. 현행 AXCluster 건강도 검사(`hc2`)와 리서치 대조

### 3.1 현행 구성 요약 (`master/health_check.py`, `master/batch/health.py`)

- **LLM-0 정적 수치 (`signals`, `LIMITS`) — 8종**
  - 크기: `file_lines > 800`, `class_lines > 400`, `class_methods > 30`, `function_lines > 120`
  - 복잡도: `function_complexity > 40` (**McCabe 순환 복잡도**, 중첩 페널티 없음)
  - 잡음: `function_logs > 10`, `comment_ratio > 0.5` (**주석 + docstring 단순 줄 비율**)
  - 복제: `duplicate_block` (정규화 연속 8줄, 120자 이상 — 저장소 전체 비교)
  - C++ 보조: `siblings_of` (동일 부모 형제 클래스 메서드 목록)
- **우선순위 (`severity()`)**: `sum(value / limit)` — **모든 지표를 동일 가중치로 단순 합산**. Git 이력(Churn) 미반영.
- **LLM 판정 (`judge`, `CRITERIA`)**: 단일 `score (0.0~1.0)` + `reason` 1~2문장. `>= 0.6`이면 모두 `의심`으로 단일 분류.
- **심각도 (`REVIEW_SEVERITIES`: high/mid/low)**: 자동 검사에는 없고, 사후 검토자 진위 검토(`record_review`)에만 존재.
- **오판 기록 (`set_state(dismissed)`)**: 해당 파일 변경 전까지 숨김 용도로만 사용되며, 규칙·신호별 오탐률 집계나 임계값 보정으로 연결되지 않음.

### 3.2 항목별 정밀 비교표

| 비교 축 | 리서치 권장 기준 | 현행 `master/health_check.py` 상태 | 갭 / 한계 |
|---|---|---|---|
| **증거별 경중·조치 분리** | 확신도 × 폭발 반경 × 활성도로 나누고, 조치(의심/청소/제거/분할)를 구조화 | 단일 `score (0~1)` + 단일 상태 `의심`으로 평탄화 | "800줄 넘음(의심)"과 "레거시 데드 코드(제거)"가 같은 버킷에 섞임. 실측(`260-1111`)에서 상위 5개 모두 `0.8`로 변별력 부족. |
| **연결 끊긴 레거시 / Dead Code** | 저장소 참조 그래프·AST로 참조 0 심볼·도달 불가 분기를 LLM-0으로 확정 탐지 | `CRITERIA` 문구에만 언급, LLM-0 정적 신호 **0건** | 단일 파일 본문만 받는 LLM은 프로젝트 전체에서 호출부가 끊긴 레거시인지 판단 불가. |
| **주석 품질 검사** | **주석 처리된 코드(C5)**, **낡은/모순 주석(C2)**, 방치된 TODO를 정상 문서 주석과 구분 | `comment_ratio > 0.5` (일반 주석 + docstring 합산 비율) | 정상 docstring이 충실한 파일이 오탐되고, 정작 위험한 주석 처리 코드 덩어리(10~30줄)는 비율이 낮으면 누락됨. |
| **복잡도 지표** | **인지 복잡도(Cognitive Complexity)** — 중첩 깊이 페널티 반영 | McCabe 순환 복잡도(`_complexity`, `_CPP_BRANCHES`) | 평탄한 분기(Guard Clause/dispatch table)와 4중 중첩 스파게티 코드를 동일 취급. (12-03 리서치 `1097` 지적 사항 미반영) |
| **크기(LOC) 해석** | 단독 판정 금지, **복합 발생(Co-occurrence)** 가중치로만 활용 | `severity()`에서 `file_lines / 800`을 다른 지표와 동등 합산 | 단순 장문 파일이 중복·복잡도·데드 코드가 겹친 파일보다 높은 순위를 차지할 수 있음. |
| **변경 활성도 (Hotspot)** | **Complexity × Git Churn**, 최근 급증 추세(Delta), 공동 변경(Co-change) | 미반영 (`batch/health.py`는 일감 마감 순서대로 FIFO 처리) | 자주 고장나며 매주 수정되는 Hotspot과, 건드리지 않는 안정된 대형 파일을 구분 못 함. |
| **아키텍처 / 결합 스멜** | 순환 의존(Cyclic), 허브형 의존(Hub-like), import 팬인/팬아웃 급증 | 미반영 (C++ `siblings_of`만 존재) | 모듈 간 순환 의존이나 중앙 허브 비대화 같은 고심각도 구조 침식을 포착 못 함. |
| **오탐 관리 피드백 루프** | Google Tricorder: 신호별 실효 오탐률(<10%) 추적 및 규칙 보정 | `dismissed` 사유가 DB에 쌓이나 신호별 오탐 통계·보정 없음 | 어떤 신호(`comment_ratio`, `file_lines` 등)가 오판을 유발하는지 정량화 불가. |

---

## 4. 보강 방향 제안 (Evidence-Tiered Health Model)

현행 `hc2`의 핵심 장점(**컨텍스트 오염 방지 목적, LLM-0 근거 + 상용 LLM 보조, 사람 확정 원칙**)을 유지하면서, 아래 4개 축으로 보강하는 방안을 제안한다.

### 4.1 증거 계층(Tier)과 조치 유형(Action) 분리

단일 `score`에 모든 문제를 뭉뚱그리지 않고, **증거의 성격에 따라 계층과 권장 조치를 구조화**한다.

| 계층 (Tier) | 대표 증거 (LLM-0 + LLM) | 오탐률 | 권장 조치 (Action) | 예시 |
|---|---|---|---|---|
| **T1. 확정 잔재 (Dead / Broken)** | 참조 0 내부 함수·클래스·모듈(고아 레거시), 미사용 import, 도달 불가 분기, 주석 처리된 옛 코드 블록(C5), 안전장치 무력화(G4) | 낮음 | **제거 / 즉시 수정 (`remove`)** | 연결 끊긴 레거시 함수, 주석 처리된 20줄 옛 구현 |
| **T2. 위생·잡음 (Hygiene)** | 코드와 모순되는 낡은 주석(C2), 자명한 중복 주석(C3), 방치된 임시 우회·TODO, 과도한 디버그 로그, 국소 중복 블록 | 중간 | **청소 / 정리 (`clean`)** | 로직을 가리는 로그·불필요 주석, 복붙 블록 |
| **T3. 의심·조사 트리거 (Suspect / Heuristic)** | 파일/클래스/함수 길이 과다, 인지 복잡도 과다, 파라미터 과다, 형제 클래스 책임 중복 | 높음 (단독) | **의심·관찰 (`inspect`)** — 복합 신호 시 승격 | 900줄 파일(단독은 참고, 복잡도+Churn 겹치면 승격) |
| **T4. 구조 침식 (Architectural Drift)** | 순환 의존성(Cyclic), 허브형 의존(Hub-like), 단일 파일 내 이질적 책임 혼재(Divergent Change), Hotspot 악화 추세 | 낮음~중간 | **설계 리뷰·분할 (`refactor`)** | 3개 모듈 순환 참조, 매주 수정되는 거대 서버 파일 |

### 4.2 LLM-0 정적 신호 보강 (우선순위 순)
1. **Dead Code / 연결 끊긴 레거시 탐지 (Python·C++)**:
   - Python: AST + 저장소 내 심볼 참조 그래프(엔트리포인트·`__all__`·동적 디스패치 예외 목록 반영)로 미참조 내부 함수/클래스/모듈 후보 추출.
   - C++: 기존 `class_graph.db`의 클래스·메서드·include 그래프를 활용해 고아 파일/미참조 내부 헬퍼 후보 추출.
2. **주석 신호 정밀화 (`comment_ratio` 교체/보완)**:
   - 정상 docstring을 분리하고, **주석 처리된 코드 패턴(C5)**(연속 주석 내 구문 토큰 비율), **장기 방치 TODO/FIXME**, **인라인 주석 밀도**를 별도 신호로 분리.
3. **인지 복잡도(Cognitive Complexity) 도입**:
   - `_complexity` 및 `_CPP_BRANCHES`에 중첩 깊이(`nesting`) 페널티를 추가해 순환 복잡도를 인지 복잡도로 교체(또는 병기).
4. **Hotspot(Churn) & 가중치 `severity()`**:
   - `git log` 기반 최근 N일 변경 횟수(상대 변경량)를 수집해 `severity()`에 **신호별 가중치 × Churn**을 반영.
5. **의존성 그래프 기반 아키텍처 신호**:
   - Python `import` 그래프 / C++ `include` 그래프에서 **순환 의존(SCC)**과 **팬인·팬아웃 상위 허브**를 자동 추출.

### 4.3 LLM 출력 스키마 및 판정 정교화
- 기존 `{"name", "score", "line", "reason"}`에서 **증거별 구조화 항목**을 추가:
  - `findings: [{"kind": "dead_code|comment_noise|duplication|responsibility_mix|...", "tier": "remove|clean|inspect|refactor", "severity": "high|mid|low", "line": ..., "reason": ...}]`
- `score`는 유지하되(하위 호환), **상위 5개 파일이 모두 `0.8`로 몰리는 현상**을 해소하기 위해 티어·심각도·복합 신호 기반 정렬 기준을 도입.

### 4.4 오탐 피드백 루프 (Google Tricorder 원칙)
- `diagnostic_store`의 `marks(state='dismissed')` 기록에 **발동된 LLM-0 신호 목록**을 함께 연결해, 신호별 실효 오탐률을 집계할 수 있게 한다.
- 실효 오탐률이 높은(예: >10%) 신호는 임계값 상향·예외 조건 추가·비활성화 근거로 삼는다.

---

## 5. 단계적 구현 후보 (후속 일감 분해용)

1. **Phase 1 — 신호 정밀화 (LLM-0)**: 인지 복잡도 도입, 주석 처리 코드(C5)·docstring 분리, 연결 끊긴 레거시(Dead Code) 정적 탐지 추가.
2. **Phase 2 — 증거 티어·경중 체계 (`RULE_VERSION` 업그레이드)**: `remove / clean / inspect / refactor` + `high / mid / low` 구조화 출력 및 `severity()` 가중치·복합 신호(Co-occurrence) 반영.
3. **Phase 3 — 행동·구조 신호 (Hotspot & Dependency)**: Git Churn 기반 Hotspot 우선순위, import/include 순환 의존·허브 탐지.
4. **Phase 4 — 오탐률 계측 루프**: `dismissed`와 발동 신호 연계 집계, 신호별 실효 오탐률 리포트.
