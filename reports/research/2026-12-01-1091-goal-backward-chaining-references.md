# #1091 참고 자료 리서치 — 목적지 역추적(Backward Chaining) · 의존 그래프 · 골 리버스 엔지니어링

> 작성일: 2026-12-01 · 작성: Antigravity (Gemini 4 Neon)  
> 관련 일감: Redmine `#1091` (`마일스톤 9 — 개선·확장`)  
> 연관 보고서: `reports/research/2026-11-18-982-wayfinder-analysis.md`  
> 목적: "최종 목적지(Goal)에서 역으로 의존 그래프가 자라는 설계"와 "선행 조사(프리필)"의 절충 모델에 참고할 수 있는 고전 AI·프로젝트 관리·최신 LLM 에이전트 이론 5가지를 정리함.

---

## 1. 한눈에 보는 5대 핵심 참고 이론

| 분야 | 정식 명칭 | 핵심 메커니즘 | AX 웨이파인더(`#1091`)와의 1:1 매핑 |
|---|---|---|---|
| **게임 AI (고전)** | **GOAP** (Goal-Oriented Action Planning) | 각 노드를 `Precondition(선행조건)` + `Effect(결과)`로 정의하고 **Goal → 현재 상태**로 역추적(Backward Chaining) | 프리필 = 현재 `World State` 파악 · 노드 = Action · `blocks` = 미충족 `Precondition` |
| **프로젝트 관리 (TOC)** | **PRT** (Prerequisite Tree, 전제조건 트리) | `Goal`을 막는 **`Obstacle(장애물)`** 을 먼저 찾고, 각 장애물을 깨는 **`IO(중간목표)`** 를 역순 의존성으로 연결 | `Obstacle` = 웨이파인더의 **안개(Fog)** · `IO` = 안개를 걷는 노드 |
| **LLM 에이전트** | **ADaPT** (As-Needed Decomposition and Planning) | 처음부터 전체를 다 쪼개지 않고, **실행/조사 중 막히는 노드만 필요 시 동적으로 하위 그래프 분해** | 프리필 후 Frontier 착수 → 새 안개 발견 시에만 파생 노드 추가 |
| **그래프 추론** | **GoT** (Graph of Thoughts) & **HTN** | 단순 트리(분기)가 아닌 **DAG(분기 + 합류)** 로 독립 노드를 병렬 실행한 뒤 상위 노드로 집계 | 웨이파인더 병렬 워커 파견(`#1062`) → Root 사이클 머지(`#1068`) |
| **제품/SW 기획** | **Working Backwards** (Amazon PR/FAQ) & **Impact Mapping** | 최종 관측 결과(Destination)를 먼저 확정하고, 이를 달성할 최소 역량만 역설계(과잉 기능 차단) | `#911` 스펙의 `관측 결과(You see)` + `범위 밖(Out of scope)` 필터 |

---

## 2. 이론별 상세 및 `#1091` 설계 적용 포인트

### ① GOAP (Goal-Oriented Action Planning) — 게임 AI의 역추적 정본
- Jeff Orkin이 *F.E.A.R.* 게임 AI에서 대중화한 역추적 계획 알고리즘.
- **동작 원리**: 현재 상태(`World State`)와 목표(`Goal State`)를 정의 → 미충족 `Precondition` 탐색 → 그 조건을 `Effect`로 만드는 Action을 역으로 연결.
- **`#1091` 적용**:
  - **선행 조사(프리필) = `World State` 측정** (이미 있는 것과 없는 것 실측).
  - **역추적 분해 = `Goal → World State` 최소 경로 연결**.
  - **고아 노드 검증**: Goal에서 `blocks`를 거꾸로 따라갔을 때 도달하지 못하는 노드는 목표와 무관한 잉여 작업으로 경고 가능.

### ② PRT (Prerequisite Tree, 제약이론 TOC) — "안개(장애물) 기반 역추적"
- Eliyahu Goldratt의 제약이론(TOC) 도구.
- *"무엇을 만들까?"* 대신 **"목표를 가로막는 장애물(Obstacle = 안개)은 무엇인가?"** 를 먼저 찾고, 각 장애물을 깨는 **중간 목표(IO = 노드)** 를 역순 의존성으로 연결한다.
- **`#1091` 적용**: 새 노드 제안 시 ① 어떤 **안개(Obstacle)** 를 걷는지, ② 어떤 상위 노드/목적지의 **선행 조건(`blocks`)** 인지를 함께 명시.

### ③ ADaPT (As-Needed Decomposition and Planning) — 필요 시 동적 역분해
- 처음부터 거대한 계획을 다 쪼개면 초반 가정이 어긋날 때 전체가 무너지는 문제를 막기 위해, **실행/조사 중 막히거나 불확실한 노드만 동적으로 하위 DAG로 분해**한다.
- **`#1091` 적용**: 1차 맵에서는 Goal 기준 큰 마디 + 선행 조사(프리필) 노드만 잡고, 프리필 결과가 나오면 그 근거로 막힌 노드만 추가 분해.

### ④ GoT (Graph of Thoughts) & HTN (Hierarchical Task Network)
- **HTN**: 상위 목표를 정형 메서드로 하위 태스크에 위계 분해.
- **GoT (DAG)**: 독립된 병렬 경로(`A`, `B`)의 결과를 상위 노드(`C`)로 합류(Aggregation)시키는 그래프 구조(`#1062`·`#1068` 병렬 파견·합류와 직결).

### ⑤ Working Backwards (Amazon PR/FAQ) & Impact Mapping
- 코드를 쓰기 전에 **가상의 출시 보도자료(PR — 최종 관측 결과)** 와 **내부/외부 FAQ(리스크·안개·비범위)** 를 먼저 작성하고, PR 문장이 참이 되기 위한 최소 기능만 역설계한다.
- **`#1091` 적용**: Root의 `목적지(Destination)`를 추상 구호가 아닌 **반증 가능한 최종 관측 문장**으로 못 박아야 역추적 그래프가 날카롭게 자란다.

---

## 3. `#1091` 절충 모델 4단계 프로토콜 (제안)

1. **목적지 고정 (Working Backwards)**: 추상 구호 대신 "끝났을 때 무엇이 관측되는가"로 `Destination` 작성.
2. **선행 조사 프리필 (GOAP World State)**: 현재 실물 상태를 먼저 재서 이미 있는 것과 없는 것(안개)을 분리.
3. **목적지 역추적 (GOAP + PRT)**: `Destination`에서 거꾸로 내려오며 미충족 선행 조건과 안개를 깨는 노드만 `blocks`로 연결(도달 경로 없는 고아 노드는 `범위 밖`).
4. **점진적 동적 분해 (ADaPT + GoT)**: Frontier 병렬 실행 중 드러난 새 안개만 추가 분해.
