# 켄트 벡의 기능과 여지(Optionality) 리서치 및 웨이파인더 선택적 회고 노드 제안

- **작성일**: 2026-12-08
- **관련 이슈**: Redmine `#1189` (*아이디어 — 추후 검토 수집*)
- **작성 모델**: Gemini 4 Neon (Medium)
- **참조 저장소 근거**:
  - `docs/webui/flows/wayfinder.md`
  - `master/wayfinder.py` (`next_action`, L326–L374)
  - `reports/245-1075-wayfinder-next-action.md`
  - `reports/246-1091-bidirectional-wayfinder.md`
  - `reports/266-1092-wayfinder-multicycle-tracking.md`

---

## 1. 배경

AX Cluster는 여러 LLM·에이전트를 디지털 트윈(컨텍스트·관계 그래프·RAG), 격리된 브랜치/워크트리, 결정적 검증 게이트, 사람 게이트로 감싸 조율하는 **분산 에이전트 하네스(Meta-Harness)** 구조를 갖고 있다.

에이전트 하네스가 고도화되어 기능 구현 속도가 빨라질수록, 반대로 **구조적 유연성(여지)이 빠르게 소진되는 문제**가 커진다. 이 지점에서 켄트 벡(Kent Beck)의 저서 *Tidy First?*와 2025~2026년 최근 강연(*Features Versus Futures*, *Augmented Coding*, *Sustainable Augmented Development*)의 핵심 개념을 리서치하고, 이를 AX Cluster의 **웨이파인더(Wayfinder)**에 부담 없이(강제 없이) 녹이는 방안을 정리한다.

---

## 2. 켄트 벡 강의·저서 리서치 요약

### 2.1 소프트웨어의 가치 방정식: Features vs. Futures (Optionality)

켄트 벡은 소프트웨어 시스템의 총 가치를 두 축의 합으로 정의한다.

> **Total Value = 지금의 기능(Features) + 미래의 여지(Futures / Optionality)**

- **기능(Features / Behavior)**: 소프트웨어가 *지금 당장* 수행해 눈에 보이는 가치를 만드는 행동. 이해관계자에게 쉽게 측정되고 요구된다.
- **여지(Futures / Structure / Optionality)**: 미래의 불확실한 변화가 닥쳤을 때 *얼마나 적은 비용으로 방향을 틀 수 있는가*에 대한 선택권. 금융의 옵션(Option)처럼 **미래의 불확실성이 클수록 옵션 가치는 올라간다.**

켄트 벡은 이를 두 가지 게임으로 대비한다:
1. **결승선 게임(Finish Line Game)**: 한 번 쓰고 버릴 스크립트처럼 끝점만 통과하면 되는 작업. 구조가 거칠어도 결승선만 넘으면 된다.
2. **복리 게임(Compounding Game)**: 오래 키우는 시스템. 앞선 기능이 다음 기능의 발판이 되어야 하며, 기능 투자와 구조(여지) 투자를 번갈아 해야 속도가 유지된다.

### 2.2 AI 코딩(“지니, Genie”)과 씨앗 옥수수(Seed Corn)

- 켄트 벡은 AI 코딩 도구를 예측하기 어렵지만 소원(기능)을 순식간에 들어주는 **“지니(Genie)”**에 비유한다.
- **Vibe Coding vs. Augmented Coding**:
  - *Vibe Coding*은 겉으로 동작하는 기능(Behavior)만 보고 코드 구조·테스트·이해도를 놓치는 방식이다.
  - *Augmented Coding*은 인간 개발자가 주도권을 쥐고 작은 단계(Baby Steps), 테스트, 구조 보존 규율을 유지하며 AI를 증폭기로 쓰는 방식이다.
- **씨앗 옥수수 태우기(Burning Seed Corn)**: 배고프다고 내년 농사에 심을 씨앗 옥수수까지 먹어치우면 다음 해 수확이 불가능하듯, AI로 기능만 빠르게 찍어내면 테스트·낮은 결합도·읽기 쉬운 구조라는 **여지(Optionality)**가 급속히 소진된다. 결과적으로 **이해 부채(Comprehension Debt)**가 쌓여 코드베이스가 과거보다 훨씬 빠르게 경직된다.

### 2.3 음표 사이의 쉼표(Rest Between the Notes)

- 첼리스트 파블로 카잘스(Pablo Casals)의 *"빠른 음표들이 빛나는 것은 음표 사이의 쉼표 덕분"*이라는 비유를 들어, 켄트 벡은 **기능(확장, Expansion)과 정리(수축, Contraction) 사이의 의식적인 멈춤**을 강조한다.
- AI를 쓸수록 한 기능 프롬프트에서 다음 기능 프롬프트로 쉬지 않고 내달리기 쉬운데, 바로 그 **사이의 쉼표**에서 구조를 복구해야 복리 게임을 이어갈 수 있다.
- 핵심 원칙은 **구조 변경(Structural Change)과 동작 변경(Behavioral Change)의 분리**다. 기능을 통과시켜 안전망을 확보한 뒤, 동작을 바꾸지 않고 구조만 다듬는 별도 단계를 둔다.

### 2.4 멈춤에서 점검하는 3가지 질문과 4가지 시점 선택지

멈춰 섰을 때 여지를 회복하기 위한 실무 기준은 다음 세 가지로 압축된다:

1. **중복 제거 (Duplication)**
   - LLM은 장황하고 절차적인 코드를 여러 파일에 흩뿌리는 경향이 있다.
   - 켄트 벡은 막연히 *"코드를 깨끗하게 해줘"*라고 하기보다, 복붙/정적 탐지 신호 등 구체적 경계를 주고 **구조 정리 전용 턴**에서 중복을 제거한다. 단, 모든 중복을 교조적으로 없애기보다 *의도를 가리고 한 개념의 변경이 여러 곳을 건드리게 만드는 중복*을 우선 정리한다.
2. **가독성 (Readability / Cost of Understanding)**
   - 소프트웨어 유지보수의 가장 큰 숨은 비용은 **이해 비용**이다.
   - 작은 함수, 명확한 이름, 높은 응집도와 낮은 결합도를 통해 *다음 기능을 넣을 때 5개 파일을 고쳐야 할 것을 1개 파일만 고치게 만드는 것*이 곧 여지를 늘리는 일이다.
3. **다른 방법이 있는지 (Other Ways — 구조 대안 & 시점 대안)**
   - **구조의 대안 탐색**: AI가 처음 제시한 1안을 그대로 채택하지 않고, 경쟁/비교(Competing Solutions / Adversarial Review)를 통해 더 단순하고 유연한 추상화가 있는지 살펴본다.
   - **시점의 4선택지 (*Tidy First?*)**:
     - **Tidy First**: 다음 기능을 넣기 *전에* 정리하면 기능 구현이 더 쉬워질 때
     - **Tidy After**: 기능을 *방금 끝낸 직후*, 맥락이 가장 선명할 때 작게 정리
     - **Tidy Later**: 정리가 필요하지만 지금 당장은 아니므로 근거만 남기고 미룸
     - **Tidy Never**: 앞으로 거의 바뀌지 않을 안정적/레거시 코드라면 정리 ROI가 0이므로 건드리지 않음

---

## 3. AX Cluster 웨이파인더 현재 구조와의 대조

우리 저장소의 웨이파인더는 이미 단순한 선형 작업 목록이 아니라 **노드를 오가며 안개를 걷어내는 동적 지도 + 사람 게이트 + 다중 사이클 엔진**이다.

| 웨이파인더 기존 요소 | 근거 파일 | 켄트 벡 개념과의 접점 |
|---|---|---|
| **`review → learn` (다음 모름 발견)** | `docs/webui/flows/wayfinder.md` | 노드가 끝날 때마다 결과를 되돌아보며 `틀림 → 수정 후보`, `모름 → 안개 후보`, 중복·재검증 대상을 제안 |
| **`next_action(block)`의 `kind: "decide"`** | `master/wayfinder.py` L368–L373, `reports/245-1075-wayfinder-next-action.md` | 열린 노드가 0개일 때 코드가 임의로 닫지 않고 사람에게 **다음 노드 제안(`wayfinder_propose_tool`)** 또는 **Root 마감(`wayfinder_close_tool`)**을 묻는 관문 |
| **양방향 탐색 + 재검증(`reverify`)** | `reports/246-1091-bidirectional-wayfinder.md` | 골과 바닥 양쪽에서 중간 경유지를 찾고, 필요 시 이전 노드로 되돌아가 재검증하는 ‘노드 간 이동’ 구조 |
| **다중 사이클 추적** | `reports/266-1092-wayfinder-multicycle-tracking.md` | 기능 사이클 뒤에 별도의 짧은 정비 사이클을 열어도 커밋·작성 계열·마감 추적이 자연스럽게 이어짐 |

즉, **새 파이프라인을 만들 필요 없이 `next_action`의 `kind: "decide"` 분기가 바로 켄트 벡이 말한 ‘음표 사이의 쉼표’ 자리**에 해당한다.

---

## 4. 제안: 개발 완료 후 선택적 회고·여지 정비 노드 추천 (`#1189`)

### 4.1 핵심 설계 원칙

1. **각 노드에 강제하지 않는다 (Opt-in, 피로도 0)**: 사소한 작업이나 작은 노드마다 회고를 끼워 넣지 않는다.
2. **개발 완료 시점의 `decide`에서 선택지로 추천한다**:
   - 조건 예:
     - 완료된 작업 노드가 1개 이상 존재
     - 열린 노드 0개, 남은 안개 0개
     - 이 Root 지도에서 아직 회고(정비) 노드가 수행되지 않음
   - 추천 동작: `next_action`이 `kind: "decide"`를 반환할 때 기존 두 선택지(다음 노드 제안 / Root 마감)와 함께 **“회고(여지 정비) 노드를 열어 중복·가독성·다른 방법을 점검해 볼까요?”**를 안내한다.
3. **무한 루프 방지**: 회고 노드가 한 번 완료된 뒤 다시 `decide`에 도달하면 회고 추천을 생략하고 바로 Root 마감 미리보기를 안내한다.

### 4.2 회고 노드의 3축 점검과 4가지 결론 매핑

사용자가 회고 노드 열기에 동의하면, 해당 Root의 변경 범위(커밋·수정 파일·리뷰 큐 신호)를 입력으로 다음 3가지를 점검한다:

1. **중복 제거**: 새로 추가된 코드와 기존 코드 사이에 생긴 중복·유사 패턴
2. **가독성**: 책임이 커진 함수/모듈, 다음 변경 시 여러 파일을 함께 건드리게 된 결합 지점
3. **다른 방법(대안)**: 방금 구현을 더 단순하거나 유연하게 바꿀 구조적 대안이 있는지 1~2개 비교

점검 결과는 사용자의 판단으로 켄트 벡의 4선택지 중 하나를 고르며, 웨이파인더 흐름에 그대로 매핑된다:

| 사용자 선택 (켄트 벡) | 웨이파인더에서의 동작 |
|---|---|
| **Tidy After (지금 작게 정리)** | 지도 위에 동작 변경 없는 작은 정비 노드를 1개 추가해 정리·검증 후 마감 |
| **Tidy First (다음 기능 전 정리)** | 예정된 후속 기능 노드가 있다면 그 노드의 **선행 노드**로 정비 노드를 연결 |
| **Tidy Later (나중으로)** | 지금 손대기 큰 구조 개선은 Redmine 후속 일감/아이디어로 근거만 남기고 Root 마감 |
| **Tidy Never (안 함)** | 여지 손실이 작거나 변경 빈도가 낮은 영역이므로 추가 작업 없이 바로 Root 마감 |

### 4.3 추후 착수 시 검토할 열린 질문

- **노드 표현 방식**: 지도 문법에 `회고`(또는 `정비`) 노드 타입을 새로 추가할지, 기존 노드 타입 + 관례 태그/메타로 표현할지
- **회고 입력 범위**: Root 브랜치 기준 `main..root` diff를 기본 입력으로 쓸지, 다중 사이클 마감 전 누적 커밋과 리뷰 큐 초안을 함께 끌어올지
- **정비 범위 상한**: 회고에서 파생되는 `Tidy After` 노드가 대규모 재설계로 번지지 않도록 “동작 변경 금지·기존 테스트 통과 유지”를 체크리스트로 고정할지 여부

---

## 5. 참고 자료

- Kent Beck, *Tidy First?: A Personal Exercise in Empirical Software Design* (O'Reilly, 2023)
- Kent Beck, *Features Versus Futures* / *Features with Futures* (QCon San Francisco / Enterprise AI Summit / Prodacity, 2026)
- Kent Beck, *Sustainable Augmented Development* (YOW! 2025) & *The Augmented Forest* (GOTO Copenhagen, 2026)
- Kent Beck, Substack *Software Design: Tidy First?* — Augmented Coding, Copy/Paste Detector, Competing AI Agents 관련 아티클
