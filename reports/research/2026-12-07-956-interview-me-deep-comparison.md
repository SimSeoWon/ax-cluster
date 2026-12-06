# #956 후속 상세 리서치 — Addy Osmani `interview-me` vs 현재 AX 클러스터 초반 인터뷰 정밀 대조 및 보강 포인트

> 2026-12-07 · Antigravity 상세 리서치 보고서
> 관련 일감: Redmine `#956` (부모 아카이브) · `#939` (1차 이식) · `#960` (단계 강제·분류 문서·재료 수집·스펙 영역) · `#1040`·`#1051` (대화 장부·입력 훅 원문 대조·Stop 훅)
> 선행 보고서: `reports/research/2026-11-13-939-agent-skills-interview-analysis.md`
> 분석 대상:
> - 외부: `addyosmani/agent-skills` `skills/interview-me/SKILL.md`
> - 내부(현재 코드·문서 정본):
>   - `master/interview.py` · `master/interview_categories.py` · `master/interview_ledger.py` · `master/interview_materials.py` · `master/spec_block.py`
>   - `master/skills/ax-plan/SKILL.md` · `master/skills/ax-plan/reference/category-{bug,feature,modify,verify}.md`
>   - `docs/issue-spec.md` · `AXCluster/config.yaml` (`interview_gate: enforce`)

---

## 1. 분석 배경

2026-11-13 선행 리서치(`#939`) 이후, AX 클러스터의 착수 전 인터뷰는 단순 프롬프트 지침을 넘어 다음 3단계로 크게 진화했다.

1. **`#939` (2026-11-14)**: `docs/issue-spec.md` §4·§5 및 `ax-plan` 스킬에 `interview-me` 6단계 요약·기능 분해 표·3단 경계 이식 (`reports/190-939-interview-capability-map.md`).
2. **`#960`·`#969`·`#982`·`#1025`**: `master/interview.py`·`interview_categories.py`·`interview_materials.py`·`spec_block.py` 도입 — 고정 단계 순서, 분류별 문서 분리, 파이썬 사전 재료 수집, Redmine 노트 기반 중단 복원, `ax:spec` 6항목 영역 강제.
3. **`#1040`·`#1051` (2026-11-28)**: `master/interview_ledger.py` 및 입력/Stop 훅 도입 — 질문 선등록(`interview_ask`), `UserPromptSubmit` 훅 실제 입력 원문 대조, 모델 의미 판단(`confirm`/`followup`/`stop`), 미처리 답 Stop 차단 (`AXCluster/config.yaml`에 `interview_gate: enforce` 활성).

이 보고서는 **진화한 현재 AX 클러스터 초반 인터뷰**를 원본 `interview-me`와 다시 정밀 대조하여, **이미 추월한 영역**과 **아직 미반영이거나 운영 과정에서 약화된 보강 포인트**를 분리 정리한다.

---

## 2. Addy Osmani `interview-me` 핵심 메커니즘 요약

`interview-me`는 `Define → Plan → Build → Verify → Review → Ship` 생명주기의 `Define` 단계 최전단에 놓이는 요구사항 발굴 스킬로, **“사용자가 말한 것(what they asked)”이 아니라 “진짜 원하는 것(what they actually want)”**을 스펙·코드 작성 전에 추출하는 데 초점을 둔다.

1. **Detect before you ask**: 코드·문서·설정에서 읽어 알 수 있는 사실은 사람에게 묻지 않는다.
2. **Working Hypothesis + 방어 가능한 확신도(0~100%)**: 첫 질문 전 1문장 가설과 확신도를 제시하고, 70% 미만이면 무엇이 비었는지 1줄로 명시한다.
3. **1턴 1질문 + 추정 답(`GUESS`) + 유보 기본값(`DEFAULT if unsure`)**: 질문을 한 번에 묶지 않고 불확실성이 가장 큰 질문 1개만 던지되, 추정 근거와 유보 시 안전 기본값을 함께 제시한다.
4. **"Want vs. Should Want" 탐침**: 사용자가 관성적인 모범답안·유행어(*"확장성 있게"*, *"베스트 프랙티스대로"*)로 답하면 *"남에게 정당화할 필요가 없다면 지금 실제로 필요한 가장 단순한 동작은 무엇인가?"*로 한 번 더 확인한다.
5. **~95% 수렴 기준 & 정체(Plateau) 탈출**: *"다음 질문 3개에 대한 사용자 반응을 예측할 수 있는가?"*를 종료 기준으로 삼고, 여러 라운드에도 확신도가 오르지 않으면 남은 미확정 항목을 `Open assumptions`로 남기고 종료한다.
6. **5~8줄 구조화 요약(`Restate`) + 명시적 `Yes` + Terminal Turn**: `Outcome · User · Why now · Success · Constraint · Out of scope(생략 불가)`로 요약해 명시 승인을 받으며(*"알아서 해"*는 거절), 승인 직후 같은 턴에서 스펙·플랜·코드로 넘어가지 않고 턴을 완전히 종료한다.
7. **Anti-Rationalization 표 + 무인 환경 가드**: *"요청이 충분히 명확하다"*, *"질문을 묶어서 왕복을 줄이자"*, *"질문이 많으면 시간 낭비다"* 같은 모델의 자기합리화 변명을 표로 차단하며, CI·배치·무인 워커에서는 질문 대신 `ASSUMPTIONS` 블록을 적고 진행한다.

---

## 3. 정밀 비교 매트릭스: `interview-me` vs 현재 AX 클러스터

| 비교 축 | Addy Osmani `interview-me` | 현재 AX 클러스터 초반 인터뷰 | 비교 평가 |
| :--- | :--- | :--- | :--- |
| **강제 메커니즘** | 순수 마크다운 지시문 (LLM 자발 준수 의존) | **파이썬 상태 머신 + 훅 관문 강제**<br>`master/interview.py` (고정 순서·건너뜀·재기록 시 후속 무효화), `master/interview_ledger.py` (질문 선등록·`UserPromptSubmit` 원문 일치·`Stop` 훅 차단), `master/spec_block.py` (`ax:spec` 6항목) | **AX 압도적 우위.** 산문 규칙 우회(`#1037`)를 코드 관문으로 차단 |
| **선조회 방식** | LLM에게 코드·문서를 먼저 읽으라고 지시 | `master/interview_materials.py`가 일감·RAG·온톨로지·보고서·최근 완료 일감을 파이썬으로 직접 수집해 `plan_start`에 주입 (실패 출처는 `errors`에 노출) | **AX 우위.** 조회 누락과 거짓 선조회 보고를 구조적으로 차단 |
| **대화 구조와 초점** | **의도 수렴형 1축 루프**<br>고정 단계 없이 ~95% 확신도까지 1질문씩 수렴 | **엔지니어링 고정 5+1 파이프라인**<br>`분류 → 조사 → 명세 → 재현(버그만) → 파급 측정 → 스펙 영역` (`category-*.md`) | **목적 차이.** AX는 실무(버그 재현·파급 측정·웨이파인더 분기)에 강하지만 단순 일감에서도 최소 4~6왕복 피로 발생 |
| **질문 포맷 & 인지 부하** | `Q` 1개 + `GUESS`(추정 근거 1줄) + `DEFAULT if unsure`(유보 기본값) | `interview_ask_tool`: `question` · `recommended`(1번 필수) · `alternatives`(0~3) · `confidence`(0~100) · `gaps` | AX는 보기 구조화가 우수하나 **`hypothesis`·`default_if_unsure`가 장부 스키마에 부재** |
| **확신도(Confidence) 역할** | **종료·수렴 판정의 핵심 기준** (~95% + 다음 3반응 예측 + 정체 탈출) | `interview_ledger.py:243-250`에서 `confidence_after`(none:+20, add:-10, revise://2, flip:0)를 계산해 노트에 기록만 함 (**진행·경고·종료에 미사용**) | **`interview-me` 우위.** 점수를 관측만 하고 수렴/경고 신호로 미활용. `docs/issue-spec.md`(높음·중간·낮음)와 코드(0~100) 불일치도 존재 |
| **질적 탐침 & 변명 차단** | **"Want vs. Should Want"** 탐침 + **Anti-Rationalization 표** 전면 배치 | `docs/issue-spec.md:108-110`에 1줄만 잔존. 실행 스킬 `master/skills/ax-plan/SKILL.md`와 `category-*.md`에는 누락 | **`interview-me` 우위.** 형식(문답 존재)은 강제하지만 **질적 꼼수(질문 뭉뚱그리기·관성 수용)** 방어가 약함 |
| **산출물 및 중단 복원** | 대화 중 5~8줄 요약 (선택적으로 `docs/intent/[topic].md` 저장) | Redmine 단계 노트(`[ax:interview ...]`)에서 중단 상태 완전 복원 + 이슈 본문 `<!-- ax:spec:begin v=1 -->` 6항목 영구 기록 | **AX 우위.** 세션 교대·중단 재개 및 후속 `ax:plan` 연계에 최적화 |

---

## 4. AX 클러스터 잔여 보강 포인트 (우선순위별)

현재 AX 클러스터의 **코드·훅 강제 뼈대는 유지**하면서, `interview-me`의 장점인 **대화 품질·수렴 효율·인지 부하 관리**를 보강하는 5가지 항목이다.

### 보강 1. `[즉시 · 문서/스킬]` `ax-plan/SKILL.md` 및 `category-*.md`에 `Anti-Rationalization` + `Want vs. Should Want` 보강
- **근거**: `interview_ledger.py`는 질문 선등록과 원문 일치를 검증하지만, 모델이 `question` 문자열 하나에 3~4개 질문을 묶어 던지거나(batching) 사용자의 관성적 과잉 요구를 그대로 명세로 닫는 질적 꼼수는 코드로 막지 못한다. 또한 `docs/issue-spec.md:108-110`에만 적힌 규칙은 실제 착수 시 매번 로드되는 `master/skills/ax-plan/SKILL.md`에 빠져 있다.
- **적용안**:
  - `master/skills/ax-plan/SKILL.md` §2(질문하는 방식)에 4~5줄 **Anti-Rationalization 표** 추가:
    - *"한 단계에 확인할 항목이 여러 개니 묶어 묻자"* → *"사용자는 묶음 질문을 훑어 넘긴다. 가장 갈리는 1개만 묻고 필요하면 같은 단계에서 `followup`으로 이어간다."*
    - *"일감 본문이 충분히 명확하다"* → *"지금 1문장 가설과 비범위를 적지 못하면 명확한 것이 아니다."*
    - *"질문이 길어지면 시간 낭비다"* → *"4~6번의 짧은 질문보다 잘못된 구현의 되돌림 비용이 훨씬 크다."*
  - `category-feature.md`·`category-modify.md`의 `명세(specify)`에 **Want vs. Should Want** 탐침 문구 명시.

### 보강 2. `[즉시 · 문서/코드 정렬]` 확신도 표기 통일 + `low_confidence_warning` 활용
- **근거**:
  - **문서-코드 불일치**: `docs/issue-spec.md:102`는 `확신도: 높음·중간·낮음`으로 표기되어 있으나, `master/skills/ax-plan/SKILL.md:109-110`과 `master/interview_ledger.py:139`는 `0~100 정수`다.
  - **신호 미활용**: `interview_ledger.py:243-250`에서 `revise`(절반)나 `flip`(0점)으로 확신도가 급락해도 모델이 `action="confirm"`으로 단계를 닫으면 아무 경고 없이 통과된다.
- **적용안** *(기존 결정인 “확신도 점수로 진행을 막지 않는다” 유지)*:
  - `docs/issue-spec.md` §4의 확신도 표기를 `0~100`으로 통일.
  - `assess_answer` / `interview_step` 응답에 `low_confidence_warning` 추가: `confidence_after < 70`인데 `action="confirm"`이면 경고 문구와 함께 *“다음 질문 3개 반응을 예측할 수 있는지, 미확정 항목을 `열린 결정`에 남겼는지”* 확인 유도.

### 보강 3. `[소규모 코드]` `interview_ask_tool` 선택 필드(`hypothesis`, `default_if_unsure`) 및 정체(Plateau) 탈출 힌트
- **근거**:
  - `ax-plan/SKILL.md:110`은 질문 전에 `가설: …`을 먼저 보이라고 하지만 `interview_ask_tool` 스키마에 `hypothesis` 필드가 없어 자주 누락된다.
  - 사용자가 당장 결론을 내리기 어려운 갈림길에서 채택할 안전 기본값(`default_if_unsure`)이 없어 불필요한 재질문이 길어질 수 있다.
  - 같은 단계에서 `followup_required`가 반복될 때 언제 멈추고 `열린 결정`으로 넘길지 기준이 없다.
- **적용안**:
  - `interview_ask_tool`에 선택 필드 `hypothesis`(1문장 가설)와 `default_if_unsure`(유보 시 안전한 기본값) 추가.
  - 동일 일감·단계에서 `followup_required`가 2~3회 연속 발생하거나 확신도가 정체되면 응답에 `plateau_hint`를 실어, 억지 합의 대신 **`열린 결정`에 질문 형태로 기록하고 다음 단계로 탈출**하도록 유도.

### 보강 4. `[소규모 코드]` `spec_block.py`의 `비범위(Out of scope)` 실질 내용 경고
- **근거**: `master/spec_block.py:60-65`의 `missing()`은 `## 범위·비범위` 제목 줄의 존재 여부만 확인한다. `scope` 섹션 안에 범위만 적고 `interview-me`가 생략 불가로 못 박은 **비범위(이번에 안 하는 것)**를 비워도 경고 없이 통과한다.
- **적용안**: `interview_spec_tool` 응답에 `scope` 섹션 본문 내 `비범위`·`안 하는 것`·`제외`·`out of scope` 키워드 부재 시 경고(`out_of_scope_warning`)를 싣는다(거절이 아닌 경고).

### 보강 5. `[구조 검토]` 단순 일감의 왕복 피로 완화 (경량 분류 또는 수렴 기반 축약)
- **근거**: `interview-me`는 명확한 요청이면 1~2문답 만에 ~95%에 도달해 끝낼 수 있지만, AX 클러스터는 `분류 → 조사 → 명세 → 파급 측정 → 스펙 영역`이 모두 별도 단계와 문답을 요구해 단순 수정(문서 정비·1파일 오타 등)에서도 최소 5번의 왕복이 발생한다.
- **적용안**: `master/interview_categories.py`의 분류 문서 확장 구조를 활용해, 예컨대 코드 동작 변경이 없거나 범위가 단일 파일로 명백한 작업용 경량 분류(`category-*.md`, `steps: [specify]` 또는 `[investigate, specify]`) 도입 여부를 검토한다.

---

## 5. 적용 로드맵 요약

| 단계 | 대상 | 성격 | 기대 효과 |
| :--- | :--- | :--- | :--- |
| **1단계** | `docs/issue-spec.md`, `master/skills/ax-plan/SKILL.md`, `category-{feature,modify}.md` | 문서·스킬 보강 (코드 무변경) | 확신도 표기 불일치 해소, 질문 뭉뚱그리기·관성 수용 방어 |
| **2단계** | `master/interview_ledger.py`, `master/interview.py`, `master/spec_block.py` | 소규모 코드 개선 (경고·선택 필드) | 확신도 급락·정체 탈출 가시화, 가설·유보 기본값 구조화, 비범위 누락 방지 |
| **3단계** | `master/skills/ax-plan/reference/category-*.md` | 운영 정책 검토 | 단순 일감의 인터뷰 왕복 피로 완화 |
