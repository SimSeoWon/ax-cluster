# 396 — #1326 골 리서치: 결정론적 강제 가능 규칙의 판정 기준과 색인·색인 검사 계약

- 일감: #1326 (웨이파인더 Root #953 의 골 쪽 노드 P1) · 분류: 검증(코드 무변경)
- 시작 리비전: d3cd65e · 작성: 2026-12-19
- 결론 요약: 규칙을 **네 계층 + 「강제 가능하나 비강제 결정」 + 모름**으로 가르는 기준을 세웠다. 선례 4종은 모두 「이미 강제됨」으로 일관 분류되고, 표본 12개가 전부 한 칸에 들어갔다. 색인은 **별도 데이터 파일 + 문서 쪽 앵커**를 추천한다. 표본 적용 중 **문서-코드 드리프트 1건**(작성 레인 순서)을 찾았다 — 이 일감에서는 고치지 않고 후속 후보로 낸다.

## 1. 근거 (T1)

### 저장소 안

| 출처 | 쓰는 근거 |
|---|---|
| `reports/research/2026-11-13-911-pstack-playbook-analysis.md` §2.6 | `/correct` 4계층: ① 아키텍처(잘못된 호출을 구조적으로 불가능하게) ② 타입·린트·CI 정적 검사(에러에 대안 호출법) ③ 행동 기반 회귀 테스트 ④ 문서 — 1~3으로 못 잡는 순수 판단 영역에만, 규칙마다 강제 검사를 표로 매핑 |
| `reports/research/2026-12-03-1097-pstack-codebase-health-analysis.md` §3.1 | 승격 계기 = 같은 규칙 ID 반복 적발(2회 이상·복수 모듈) · `enforcement: llm / static / architectural` 메타 필드 아이디어 · 승격된 규칙은 LLM 프롬프트에서 덜어낸다 |
| `reports/395-1313-git-paths-z-deterministic-guard.md` | 리뷰 지적 4건(#1103·#1205·#1215·#1259) → AST 검사. 기존 위반은 파일별 기준선으로 고정하고 새 위반만 막는다 · 예외 표지에 사유 필수 · 고칠 방향을 출력 |
| `master/test_no_integrator.py` · `test_no_worker_daemon.py` · `test_no_health_reexport.py` docstring | 「메모리·문서는 무시하면 그만이므로 **기계가 막는다**」 · 계약을 ①②③ 로 나열하고 각각 검사로 집행 |
| `docs/skill-authoring.md` 머리말 · `master/test_skill_conventions.py` ⑦ | 「규약은 test_skill_conventions 가 강제한다 — 이 문서는 그 검사의 설명이다」 · **규약을 어긴 표본이 항목별로 잡힌다(검사 자체의 검사)** |

### 외부 (web-fetch 로 확인한 문장만)

- Martin Fowler 사이트, Birgitta Böckeler 「Harness engineering」(2026-04-02, HTTP 200):
  - 계산적 검사는 "deterministic and fast, run by the CPU." / 추론적 검사는 "results are more non-deterministic." (Computational vs Inferential)
  - "Whenever an issue happens multiple times, the feedforward and feedback controls should be improved" (The steering loop)
  - 같은 절의 표가 「Coding conventions(AGENTS.md·Skills)」를 추론적 feedforward 로, 「Structural tests」를 계산적 feedback 으로 분류한다. 지침 파일 길이에 대한 서술은 없다.
- OpenAI, Ryan Lopopolo 「Harness engineering」(2026-02-11, HTTP 200):
  - "give Codex a map, not a 1,000-page instruction manual."
  - "Because the lints are custom, we write the error messages to inject remediation instructions into agent context."
  - "Dedicated linters and CI jobs validate that the knowledge base is up to date, cross-linked, and structured correctly."

## 2. 판정 기준표 (T2)

규칙 한 줄을 아래 순서로 묻는다. 먼저 「예」가 나온 칸이 판정이다.

| 순서 | 질문 | 「예」면 | 판정 |
|---|---|---|---|
| ① | 규칙을 어기는 행동을 **코드 경로가 아예 못 하게** 하는가(서버 거절·훅 거절·호출 경로 부재)? | 그 거절 지점이 검사 | **1 구조** |
| ② | 위반이 **저장소의 정적 사실**(파일 존재·import·AST·문자열·설정 값)로 드러나고, 그것을 읽는 검사가 `master.sweep`·`checks.json` 에 있는가? | 검사 파일 | **2 정적** |
| ③ | 위반이 **실행했을 때의 출력·부수효과**로만 드러나고 그것을 재는 회귀 검사가 있는가? | 검사 파일 | **3 동작** |
| ④ | ①~③ 중 하나로 **만들 수 있지만** 사용자가 막지 않기로 결정했는가? | 결정 출처 | **비강제 결정** (판단 영역과 구별해 표시) |
| ⑤ | 위반 여부가 **대화 맥락·의도·사람의 판단**에 달려 있어 저장소·실행 결과로 결정할 수 없는가? | — | **4 판단** |
| — | 위 다섯을 가를 근거를 못 찾았다 | 이유를 적는다 | **모름(이유)** |

**강제 가능 후보**(문서만인데 ②·③ 으로 옮길 수 있음)의 조건 — 셋 다 「예」여야 한다:
1. 위반이 저장소 상태나 명령 출력으로 **관측 가능**하다(대화가 아니라 파일·출력에 흔적이 남는다).
2. 오탐 시 무엇이 죽는지 말할 수 있고, 기준선·예외 표지(#1313 방식)로 오탐 비용을 묶을 수 있다.
3. 반복 근거가 있다 — 같은 위반이 2회 이상 (Fowler "happens multiple times", 1097 §3.1 「2회 이상 또는 복수 모듈」).

### 선례 4종 적용 (C2)

| 선례 | 규칙 | 판정 | 근거 |
|---|---|---|---|
| `test_skill_conventions.py` | 스킬 작성 규약 | 이미 강제됨 · 2 정적 | 모든 스킬 폴더의 frontmatter·구획·길이를 파일에서 읽음 · 위반 표본 ⑦ |
| `test_no_integrator.py` | 통합자 없음 | 이미 강제됨 · 2 정적 | 통합자 선택·호출 코드 부재를 소스에서 검사 |
| `test_no_worker_daemon.py` | 워커 상주 데몬 없음 | 이미 강제됨 · 2 정적 | 지운 모듈 넷 부재·import 부재·배달 표 부재 |
| `test_no_health_reexport.py` | health_check 재노출 금지 | 이미 강제됨 · 2 정적 | `noqa: F401` 재노출 부재를 AST 로 검사 |

넷 다 ② 에서 갈린다(같은 질문에 같은 답) — 기준이 선례를 일관되게 가른다.

## 3. 표본 적용 (T3) — `docs/orchestrator-rules.md` 규칙 12개 (C1)

| # | 규칙 (절) | 판정 | 근거 |
|---|---|---|---|
| S1 | `requester: master` 에 `ax-client:issue_start` 등 거절 (§1.10) | 1 구조 | `master/issue_infra.py:39` `step: requester` 거절(fail-closed) |
| S2 | 인수인계 묻지 않고 마무리 부르면 rc 2 (§1.9) | 1 구조 | `master/issue_wrapup.py` HANDOFF 확인 · `--no-handoff` |
| S3 | 인터뷰 질문 선등록·미처리 답 금지 (§1.9 `#1040`) | 1 구조 | `master/client/workshop/hooks/stop_gate.py` — 이번 세션에서 실제로 턴 종료를 막았다 |
| S4 | 통합자는 없다 (§1.5) | 2 정적 | `test_no_integrator.py` |
| S5 | 서비스 재시작 성공 판정은 `ExecMainStartTimestamp` (§1.6) | 3 동작 | `master/service_restart.py:23` · `test_service_restart.py` |
| S6 | 커밋 제목 `종류(#N T#): 제목` (§1.9) | 비강제 결정 | `master/commit_scope.py:12` 「게이트가 아니다 — 사용자 결정: 규약 기록 + 리뷰 로그만」(2026-11-14) |
| S7 | 커밋·푸시 자율 실행 금지 (§1.1) | 4 판단 | 「진행해」 승인 여부는 대화에 있다 |
| S8 | 애매하면 묻는다 (§1.1) | 4 판단 | 애매함은 대화 맥락 |
| S9 | 게이트를 더 만들지 않는다 (§1.2) | 4 판단 | 「게이트인가」 자체가 설계 판단 |
| S10 | 리포트는 한국어 (§1.4) | 4 판단 · 강제 가능 후보 아님 | 관측은 가능(한글 비율)하나 반복 위반 근거 없음 — 조건 3 불충족 |
| S11 | 작성 레인 `codex → agy → 로컬`, `claude` 체인 밖 (§1.5) | 1 구조(코드가 정본) · **문서 드리프트** | 코드 `master/work/lanes.py:54` `DEFAULT_LANES = ("agy", "codex", "claude", "qwen2.5-coder:14b")` — `3123389`(#839·#840, 2026-10-22 cloud-first) 이후 문서 문구와 다르다 |
| S12 | `~/CLAUDE.md` 는 심볼릭 링크 (§1.6) | 모름(이유) | `test_client_master_local.py` 의 `is_symlink` 는 `~/.claude/skills` 링크 검사다. 홈 `CLAUDE.md` 링크를 검사하는 곳을 찾지 못했다 — P2 판정표에서 확인할 대상 |

12개 전부 한 칸에 들어갔다(1 구조 4 · 2 정적 1 · 3 동작 1 · 비강제 결정 1 · 4 판단 4 · 모름 1).

**S11 에서 배운 것**: 문서가 **코드가 소유한 값을 다시 적으면** 코드가 바뀔 때 문서가 낡는다. 색인의 「강제 검사」 칸은 검사 이름뿐 아니라 **값의 정본 위치**를 가리켜야 하고, 문서 문구는 값을 다시 적지 말고 그 위치를 가리키는 한 줄이어야 한다(목적지의 「검사 이름을 가리키는 한 줄」과 같은 방향).

## 4. 색인 형식 초안과 색인 검사 계약 (T4)

### 색인 한 행

```yaml
- id: R-1.5-lanes            # 규칙 식별자: R-<절>-<짧은 키>, 문서 안 앵커와 1:1
  doc: docs/orchestrator-rules.md
  layer: structural          # structural | static | behavioral | waived | judgment | unknown
  check: master/work/lanes.py:DEFAULT_LANES   # structural/static/behavioral 필수 — 검사 파일 또는 정본 위치
  decision: ""               # waived 필수 — 사용자 결정 출처(날짜·일감)
  reason: ""                 # judgment·unknown 필수 — 왜 코드로 못 가르나
```

문서 쪽에는 규칙 줄 끝에 앵커 `<!-- rule:R-1.5-lanes -->` 를 둔다(사람이 읽는 문구는 바꾸지 않는다).

### 색인 검사 계약 (C3)

`master.sweep` 에 도는 검사 하나가 아래를 본다. 하나라도 걸리면 rc 1, 메시지는 「무엇이 틀렸나 + 고칠 방향」(OpenAI "inject remediation instructions" · #1313 출력 형식).

| # | 조건 | rc 1 메시지의 고칠 방향 |
|---|---|---|
| K1 | **검사 없는 새 규칙** — 대상 문서에 앵커 없는 규칙 줄(표의 규칙 칸·`**…**` 굵은 규칙 문장)이 기준선보다 늘었다 | 앵커를 달고 색인에 행을 추가한다(판단 영역이면 `layer: judgment` + `reason`) |
| K2 | **사라진 검사** — 색인 `check` 가 가리키는 파일·이름이 없다 | 검사를 되살리거나, 규칙이 바뀌었으면 행을 고친다 |
| K3 | 앵커 ↔ 색인 불일치 — 문서 앵커에 색인 행이 없거나, 색인 행의 앵커가 문서에 없다 | 둘 중 남길 쪽에 맞춘다 |
| K4 | 계층별 필수 칸 누락 | `check` / `decision` / `reason` 을 채운다 |

**판단 영역 표기 규칙**: `layer: judgment` 는 `reason` 이 필수이고, 그 이유는 위 기준표 ⑤ 의 언어(「대화 맥락·의도·사람 판단에 달림」)로 쓴다. `waived` 는 사용자 결정 출처 없이는 쓸 수 없다 — 「강제 가능하지만 귀찮다」를 판단 영역으로 숨기지 못하게 하는 장치다. 기존 규칙 줄은 #1313 처럼 **기준선**으로 고정해 첫 도입이 전체를 막지 않게 한다.

**검사 자체의 검사**: `test_skill_conventions` ⑦ 처럼 K1~K4 를 일부러 어긴 임시 문서·색인 표본이 각각 잡히는지 함께 검사한다.

### 안개 F1 — 색인 위치 후보

| 후보 | 장점 | 단점 |
|---|---|---|
| A. 문서 안 표(각 절에 「검사」 칸) | 읽는 사람이 한 곳에서 본다 | 자동 로드 문서가 길어진다(OpenAI "map, not manual" 과 반대) · CLAUDE.md 수정마다 동의 필요 |
| **B. 별도 데이터 파일**(`docs/rule-index.yaml`) + 문서 앵커 (추천) | 자동 로드 문서 길이 거의 불변 · 검사가 YAML 을 바로 읽는다 · `health_rules.yaml` 과 같은 방식 | 두 파일을 맞춰야 한다 → K3 가 강제 |
| C. 검사 파일 docstring 에서 역추적 | 새 파일 없음 | 판단 영역 규칙은 둘 곳이 없다 · 사라진 검사(K2)를 못 잡는다 |

결정은 맵 단계에서 사용자가 한다.

## 5. 후속 노드 후보 (맵 제안용 — 등록은 사용자 동의 뒤)

1. **문서 드리프트 S11** — `orchestrator-rules.md` §1.5 와 `CLAUDE.md` 들의 작성 레인 문구가 `lanes.py:54`(#840 이후)와 다르다. #840 이 사용자 결정인지 확인 후 문구를 정본 위치를 가리키는 한 줄로 바꾸는 작업 — 자동 로드 문서라 계획·동의 필요.
2. **P2 바닥 판정** — 이 기준표로 세 문서 전체를 판정(맞음=강제 있음 / 틀림=강제 가능 후보 또는 드리프트 / 모름). S12 처럼 근거를 못 찾은 규칙이 그 대상이다.
3. **작업 노드(색인 + 색인 검사)** — F1 결정 뒤, 이 리포트 4절 계약을 구현.

## 6. 체크리스트 대조

| 항목 | 결과 |
|---|---|
| C1 표본 8개 이상이 한 칸 또는 모름(이유) | 충족 — 12개(3절) |
| C2 선례 4종이 「이미 강제됨」 일관 분류 | 충족 — 넷 다 2 정적(2절) |
| C3 rc1 조건 둘 + 판단 영역 표기 규칙 | 충족 — K1·K2 + K3·K4, 표기 규칙(4절) |
| C4 외부 인용은 web-fetch 확인 문장만 | 충족 — 1절 인용 6개 전부 이번 세션 web-fetch 결과의 인용 문장 |

최종 결과는 Redmine 마감 노트에 있다.
