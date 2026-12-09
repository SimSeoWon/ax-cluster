# 암묵적 가정 노출 · 자기 확증 테스트 차단 · HCI 과신 방지 기법 리서치 보고서

> 2026-12-04 · Antigravity 리서치 보고서  
> 관련 일감: [`#938`](http://192.168.0.57:8080/issues/938) (인지적 부채·판단 포기 예방), [`#939`](http://192.168.0.57:8080/issues/939) (착수 전 인터뷰), [`#1097`](http://192.168.0.57:8080/issues/1097) (코드베이스 건강도·전략 게이트)  
> 선행 보고서: [`2026-12-03-938-cognitive-surrender-and-anthropic-field-synthesis.md`](2026-12-03-938-cognitive-surrender-and-anthropic-field-synthesis.md)  
> HTML 보기: [`2026-12-04-938-assumption-surfacing-and-overreliance-research.html`](2026-12-04-938-assumption-surfacing-and-overreliance-research.html)

---

## 1. 연구 배경 및 핵심 질문

장바구니 결제 함수 사례(*"10% 쿠폰 + 5만 원 이상 무료배송"* 1줄 요청 → 37초 만에 코드 및 테스트 16/16 통과 → 실제로는 할인 후 45,000원 기준 배송비 3,000원 부과)에서 드러난 문제를 풀기 위해, 다음 아이디어를 중심으로 학술 논문과 실전 기법을 조사했다.

> **핵심 아이디어**: 작업을 끝낸 뒤 보고서를 작성할 때 **어디까지가 `[사용자 지시]`이고 어디서부터가 `[에이전트 자체 판단]`인지** 작게 표기하면 어떨까?

---

## 2. 4개 연구 영역별 주요 논문 및 기법

### 2.1 암묵적 가정 추출·표기 (Explicit Assumption Layer) — 가장 직접 일치

| 논문 / 기법 | 출처 | 핵심 메커니즘 및 실측 결과 |
|---|---|---|
| **AssumptionMiner** (*Extracting, Tracing, and Revising Implicit Assumptions in LLM Code Generation*) | `arXiv:2607.22898` (2026) | 코드와 별도로 모델이 임의로 채운 제약·설계 결정을 **명시적 가정 계층(Explicit Assumption Layer)**으로 추출. **AST 의존성 그래프**로 가정 ↔ 코드 블록을 매핑(Localization)하고, 사용자가 가정을 수정하면 해당 블록만 **국소 재생성(Targeted Regeneration)**. 일반 가정 추출 F1 ~`0.816`이나 **세밀한 의사결정 단위 정확도는 아직 한계**가 있어 자가 보고 단독 의존은 위험. |
| **Semantic Collapse under Underspecification** (*Underspecification does not imply Incoherence*) | `arXiv:2607.01953` (2026) | 모호한 프롬프트에서 LLM이 다양한 답으로 불확실성을 드러내는 것이 아니라, **단 하나의 잘못된 해석으로 조용히 쏠리는「의미 붕괴(Detrimental Semantic Collapse)」**를 실증. 모델이 알아서 되묻지 않고 확신 있게 임의 결정해 버리는 구조적 원인. |

### 2.2 착수 전 모호성 탐지 및 요구사항 정렬 (`#939` 계열)

| 논문 / 기법 | 출처 | 핵심 메커니즘 및 실측 결과 |
|---|---|---|
| **ClarifyGPT** (*Empowering LLM-based Code Generation with Intention Clarification*) | `arXiv:2310.10996` | 텍스트만 보고 모호성을 추측하지 않고, **후보 코드를 여러 개($n$개) 생성해 동일 입력에서 출력이 갈리는지(Code Consistency Check)**로 모호성을 기계적 탐지 → 갈린 지점만 표적 질문 생성. MBPP-sanitized에서 GPT-4 Pass@1 **`70.96% → 80.80%`** 향상. |
| **Specine** (*Aligning Requirement for Large Language Model's Code Generation*) | `arXiv:2509.01313` (ICSE 2025) | LLM이 인식한 스펙을 역으로 끌어올려(Spec Lifting) 원래 사용자 요구사항과 대조·정렬함으로써 스펙 불일치(Specification Misalignment)를 조기 해소. |
| **ClarifyCodeBench** · **Orchid** | `arXiv:2607.00711` · `arXiv:2404.21505` | 어휘·구문·의미·모호함 4유형에 대해 LLM이 스스로 질문해 모호성을 해소하는 능력을 평가하는 벤치마크. |

### 2.3 자기 확증 테스트 및 오라클 문제 (장바구니 16/16 통과 계열)

| 논문 / 기법 | 출처 | 핵심 메커니즘 및 실측 결과 |
|---|---|---|
| **From Business Requirements to Test Assertions** | `arXiv:2607.10277` (2026) | 소스 코드를 보지 않고 비즈니스 요구사항에서 직접 테스트 오라클을 생성할 때, 요구사항의 의미적 구체성·모호성이 오라클 정확도를 지배함을 Defects4J 기반으로 실증. |
| **회귀 어서션 순환 & 검증자 컨텍스트 오염** (*Call-Chain-Aware Test Gen*, *Who Verifies the Agent's Success Claim?*) | `arXiv:2610.xxxx` 등 | 구현 자체의 동작을 기준으로 테스트를 생성하거나, 검증 에이전트가 **구현 에이전트의 컨텍스트·추론 과정을 그대로 넘겨받으면 같은 숨은 가정을 상속**해 오류를 통과시키는 순환 검증(Circular Validation)이 발생함. |

### 2.4 HCI 과신(Overreliance) 차단 이론 (`#938` 계열)

| 논문 / 기법 | 출처 | 핵심 메커니즘 및 실측 결과 |
|---|---|---|
| **Cognitive Forcing Functions (CFF)** (*To Trust or to Think*) | Buçinca et al. (Harvard, *PACMHCI / CSCW* 2021) | 수동적 설명(XAI)만 보여주면 System 1으로 넘겨버려 과신이 줄지 않고, **의도적 검증 마찰(CFF)**을 넣어야 과신이 감소. 단, **마찰이 큰 설계일수록 사용자 주관적 만족도가 하락**하는 트레이드오프 존재. |
| **Cost-Benefit Framework for Reliance** (*Explanations Can Reduce Overreliance*) | Vasconcelos et al. (Stanford·UW, *PACMHCI / CSCW* 2023) | 설명이 과신을 줄이려면 **사람의 검토 비용(Verification Cost)을 낮춰 "확인할 가치가 있게" 설계**해야 함을 실험으로 증명. |

---

## 3. AX 클러스터 적용 설계: `[사용자 지시]` vs `[에이전트 자체 판단]` 경량 표기

위 4개 영역의 연구를 결합하면, 사용자가 제안한 **마감 보고서 내 경량 표기**는 Buçinca의 마찰 피로와 Vasconcelos의 검토 비용 최소화 사이에서 가장 현실적인 최적점에 놓인다. 다만 `AssumptionMiner`와 검증자 오염 연구가 지적한 한계를 보완하기 위해 아래 **3가지 운영 규칙**을 함께 묶는 것을 권고한다.

### 3.1 표준 표기 형식 (완료 보고서·리포트 말미 2~5줄)
- **`[사용자 지시]`**: 요청 원문·인터뷰(`#939`)·승인 스펙(`#911`)에서 명시적으로 확정된 요구사항 요약.
- **`[에이전트 자체 판단]`**: 원래 요청에 없었으나 구현·테스트 과정에서 에이전트가 채택한 정책·기본값·상수·예외 분기.
  - 각 줄에 **`코드 위치(파일:줄)`**와 **`기각된 대안 1개`**를 짧게 붙여(`AssumptionMiner`의 Localization 개념) 수정 시 즉시 국소 교정 가능하게 한다.
  - 예시(장바구니 사례):
    - `[사용자 지시]` 10% 쿠폰 적용, 5만 원 이상 무료배송
    - `[에이전트 자체 판단]` 무료배송 기준을 **할인 후 결제액**으로 계산 (`cart.py:42` · 대안: 할인 전 원가 기준)

### 3.2 자가 보고 누락 방지 (독립 추출 · Diff 대조)
- `AssumptionMiner` 실측에서 세밀한 의사결정 추출의 어려움이 확인됐고, 검증자 오염 연구에서 구현 에이전트가 자기 가정을 놓치기 쉽다는 점이 드러났다.
- 따라서 완료 보고 작성 시 **원래 요청/스펙과 최종 `git diff`를 기계적으로 대조**해 요청에 없던 상수·조건 분기·기본값·예외 처리를 추려 적거나, 고위험 일감은 **구현 컨텍스트를 보지 않는 교차 계열 리뷰어(층2 / 자동 리뷰)**가 별도 패스로 `[에이전트 자체 판단]` 목록을 추출하도록 분리한다.

### 3.3 `#939` 착수 전 인터뷰와의 역할 분담
- **고위험·비가역 정책 갈림길** (금액·권한·스키마·공용 계약): 착수 전 **`#939` 인터뷰**로 먼저 확정 (필요 시 `ClarifyGPT`식 대안 시나리오 2개 제시).
- **저~중위험 세부 기본값·내부 구현 선택**: 인터뷰 피로를 줄이기 위해 진행하되, **마감 보고서의 `[에이전트 자체 판단]` 2~3줄**로 투명하게 노출해 사람이 1초 만에 검토·교정할 수 있게 한다.

---

## 4. 참고 문헌 (References)

1. **AssumptionMiner** — *Extracting, Tracing, and Revising Implicit Assumptions in LLM Code Generation* (`arXiv:2607.22898`, 2026)  
   - https://arxiv.org/abs/2607.22898
2. **Semantic Collapse** — *Underspecification does not imply Incoherence: The Risks of Semantic Collapse in Coding Models* (`arXiv:2607.01953`, 2026)  
   - https://arxiv.org/abs/2607.01953
3. **ClarifyGPT** — *Empowering LLM-based Code Generation with Intention Clarification* (`arXiv:2310.10996`)  
   - https://arxiv.org/abs/2310.10996
4. **Specine** — *Aligning Requirement for Large Language Model's Code Generation* (`arXiv:2509.01313`, ICSE 2025)  
   - https://arxiv.org/abs/2509.01313
5. **Orchid / ClarifyCodeBench** — *Requirement Ambiguity Benchmarks* (`arXiv:2404.21505`, `arXiv:2607.00711`)  
   - https://arxiv.org/abs/2404.21505  
   - https://arxiv.org/abs/2607.00711
6. **Requirements-Driven Oracles** — *From Business Requirements to Test Assertions: Evaluating LLM-Generated Oracles on Real Bugs* (`arXiv:2607.10277`, 2026)  
   - https://arxiv.org/abs/2607.10277
7. **Cognitive Forcing Functions** — Zana Buçinca, Maja Barbara Malaya, Krzysztof Z. Gajos, *To Trust or to Think: Cognitive Forcing Functions Can Reduce Overreliance on AI in AI-assisted Decision-making* (*PACMHCI / CSCW*, 2021)  
   - https://arxiv.org/abs/2102.09692
8. **Cost-Benefit Framework** — Helena Vasconcelos et al., *Explanations Can Reduce Overreliance on AI Systems During Decision-Making* (*PACMHCI / CSCW*, 2023)  
   - https://arxiv.org/abs/2212.06823
