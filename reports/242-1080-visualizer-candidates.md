# 242 — #1080 비주얼라이저 대상 후보 선행 조사 (#962 P1 프리필)

- 일감: #1080(Root #962 프리필 노드 P1) · 분류 검증 · 작성 2026-11-29 · 코드 변경 0
- 기준선(측정 전 스냅샷): HEAD `cf12393` · #962 지도 작업중 1(#1080)·완료 1(#1078)·재검증 2(#1074·#1076)·대조 차이 0 ·
  웹 UI 좌측 화면 10개(`master/webui/nav.py:19-30`) · Root 후보 6항목(#962 본문 §2-B와 완료 2화면)
- 출처: ① `PLAN.md`·`master/README.md` 모듈 표 ② `ax-projects` MCP 도구 68종(`master/projects/*.py` `*_tool`)·스킬(마스터 12 ·
  요청자 10 `master/client/skills` · 작업장 8 `master/client/workshop/skills`) ③ `master/systemd/` 유닛 18 ④ RAG
  `search_context_tool`(#1080 귀속, `request_id=9a989177896d47f8b4ad8c2de7cc9439`, 검색 4회) ⑤ 최근 마감 일감·리포트 238~241
- 상용 LLM 위임 0. 화면 대조는 소스·Markdown 정본 기준이고 운영 화면 캡처는 하지 않았다.

## 1. 기존 화면 10개 — 무엇을 보여 주나 (중복 판정 기준)

| 화면 | 보여 주는 것 | 흐름(과정) 설명 여부 |
|---|---|---|
| `/onboarding` | 지원 기능 4행·역할·시작 방법·플로우차트 목록(`docs/webui/onboarding-guide.md`) | 목록만 |
| `/distributed-work` | 분산 작업 9단계 스윔레인(`docs/webui/flows/distributed-work.md`) — **게이트 언급 0줄** | 예 |
| `/commit-flow` | 커밋→색인→합성→리뷰 큐→초고→퇴고→R번호→판정 9단계 | 예 |
| `/cluster` | 기계·서비스·지휘 상태(마스터 담당·워커 모드) 스냅샷 | 상태만 |
| `/reviews` | R·P 번호 리뷰·플랜 게시판 | 데이터만 |
| `/reports` | 작업 리포트 목록·본문 | 데이터만 |
| `/usage` | 기간별 작업·토큰 | 데이터만 |
| `/rag-logs` | RAG 원문·질의·반환 결과 | 데이터만 |
| `/ontology` | 도메인·클래스·액션 | 데이터만 |
| `/` | 컨텍스트 검색 | 도구 |

판정 규칙: 그 기능의 **과정**을 그린 화면이 있으면 「중복」, 결과 데이터·상태만 있으면 「부분」, 둘 다 없으면 「없음」.

## 2. 기능 인벤토리

「대면」= 사람이 직접 부르거나 보는 기능(Y) / 자동으로만 도는 기능(N).

| # | 기능 | 실제 근거(소스·도구·유닛) | 대면 | 기존 화면 |
|---|---|---|---|---|
| F1 | 분산 작업(정본 7단계·라운드) | `master/work/autodispatch.py`·`subbranch.py`·`wcommit.py`·`review.py` · 유닛 `ax-dispatch.*`·`ax-followup.*` · `register_work_tool` | Y | 중복(`/distributed-work`) |
| F2 | 커밋 자동 리뷰 | `master/context_synth/review_queue.py`·`review_runner.py` · `ax-review-queue.*` | Y | 중복(`/commit-flow`) |
| F3 | 색인·컨텍스트 합성 | `master/events/post_receive_hook.py`·`events/gate.py` · `context_synth/synth.py`(`SYNTH_CHAIN`) · `ax-indexer.path/.timer` | N | 부분(`/commit-flow` index·synthesize 2단계) |
| F4 | 하이브리드 검색(벡터+BM25 RRF·시소러스·로그) | `master/context_search/`·`search_log.py` · `search_context_tool`·`resolve_terms_tool`·`add_alias_tool` | Y | 부분(`/`·`/rag-logs`) |
| F5 | 일감 생명주기(인터뷰→스펙→플랜→시작→전이→마감→wrapup) | `master/interview.py`·`interview_ledger.py`·`spec_block.py`·`plan_start.py`·`plan_state.py`·`issue_flow.py`·`issue_lock.py`·`issue_wrapup.py` · 훅 `client/workshop/hooks/stop_gate.py` · 도구 `interview_*`·`plan_*`·`issue_*` 14종 | Y | 없음 |
| F6 | 웨이파인더 지도·분산 git 사이클 | `master/wayfinder.py`·`wayfinder_dispatch.py`·`wayfinder_branches.py`·`wayfinder_checks.py`·`map_diagram.py` · `wayfinder_*` 도구 14종 | Y | 없음 |
| F7 | 검증 게이트(kind별) | `master/work/layer1.py`·`layer2_verify.py`·`verdict.py`·`layer3_verify.py`·`work/pystatic.py`·`work/followup.py`(공식 통합) · PLAN 목표 문단 | N | 없음 |
| F8 | 지휘 교대·워커 지휘자 모드 | `master/work/conductor.py`·`work/mode.py`·`relay/`(`quota.py`) · `get_orchestration_tool`·`set_worker_mode_tool`·`record_master_conductor_tool` · 스킬 `ax-handoff`·`ax-mode` | Y | 부분(`/cluster` 지휘 상태) |
| F9 | LLM 레인·추론 브로커 라우팅 | `master/work/lanes.py`(`DEFAULT_LANES`)·`work/llm_policy.py`·`agy_models.py` · `master/broker/routing.py`(`choose`) · `ax-broker.service` | N | 부분(`/cluster` 상주 모델·`/usage`) |
| F10 | 온톨로지 구축·잠금·드리프트 | `master/ontology/`(사실 게이트·L1/L2/L3·`edit_field.py`) · 도구 `*_ontology_*`·`drift_audit_tool`·`lock_ontology_item_tool` 등 · 작업장 스킬 4종 | Y | 부분(`/ontology` 데이터) |
| F11 | 프로젝트 등록·마운트·요청 태그·워커 배달 | `master/projects/onboard.py`·`task_queue/tagging.py`·`master/client/`(deliver·check·`setup_host.py`) · `register_project_tool`·`set_active_tool` · 스킬 `ax-deliver`·`ax-worker-setup` · `docs/14-onboarding-runbook.md` | Y | 없음(허브 「시작 방법」 3줄뿐) |
| F12 | 백그라운드 유닛 생태계(누가 언제 깨우나) | `master/systemd/` 유닛 18(path 2·timer 6·service 10) · 종료코드 4 = 일시정지 게이트 | N | 부분(`/cluster` 서비스 상태) |
| F13 | 리뷰 후속(수집→주간 플랜 P→ax-fix 판정) | `context_synth/review_collector.py`·`planner.py`·`plan_register.py` · 요청자 스킬 `ax-fix` | Y | 부분(`/reviews` 데이터 · `/commit-flow` inspect·resolve 단계) |
| F14 | 문서 최신화(plan→draft→apply) | `master/doc_sync/` · `docs/document-registry.json`(8건) · 스킬 `ax-docsync` | Y | 없음 |
| F15 | 사용량 계측 | `work/session_usage.py`·`usage.py` | Y | 중복(`/usage`) |
| F16 | 운영 보조(BC-250 종료·서비스 재기동·debate) | 스킬 `ax-bc250-shutdown`·`service_restart.py`·`debate` | Y | 없음 — 단일 절차라 흐름도 가치 낮음 |

## 3. 비주얼라이저 후보와 우선순위

우선순위 축(명세 단계에서 고정): **A 처음 보는 사람의 이해 난이도 · B 연결되는 기능 수 · C 과정 화면 부재.** 셋 다 높음 → 상.

| 순위 | 후보 | 설명 가치 | 근거 | 중복 | A/B/C | 문서 최신화 연동 근거 |
|---|---|---|---|---|---|---|
| 1 | **일감 생명주기** (F5, 웨이파인더 진입 분기 포함) | 이 클러스터에서 사람이 가장 자주 지나는 길인데 인터뷰 장부·관문·잠금·worktree·wrapup이 어디서 막고 왜 다시 묻는지 화면이 없다. 이 세션에서도 장부 순서 때문에 같은 질문을 두 번 받았다(인수인계 관측 ④) | F5 행 | 없음 | 높음/높음(Redmine·worktree·리뷰 큐·배달)/없음 | 코드 자동 가능: `interview_categories.py` 분류별 단계·`plan_steps.py` 7단계·`plan_start.SPEC_SECTIONS` → 자리표시자 · 문서 갱신 필요: 단계 설명 문장 |
| 2 | **검증 게이트 — kind별** (F7) | PLAN 목표 문장 자체가 「kind마다 맞는 검증 게이트」인데 공개 화면 어디에도 없다. 분산 작업 흐름도도 게이트를 0줄 언급 | F7 행 | 없음 | 높음/중(F1·F2·F5 공통)/없음 | 코드 자동 가능: `plan_steps.py` kind별 단계·`work/pystatic.py` 차단 규칙·`lanes`/`layer2_verify` 체인 · 문서 갱신 필요: 게이트 의미 |
| 3 | **웨이파인더 지도·사이클** (F6) | Root·노드·Frontier·사이클·검수 머지는 새 개념이고 도구 14종에 걸쳐 있다. #1079가 실제로 이 개념을 헷갈려 생긴 절차 오류다 | F6 행 | 없음 | 높음/높음(일감·워커·git·검수)/없음 | 코드 자동 가능: `map_block.py` 노드 상태·타입 상수·`wayfinder_branches` 브랜치 규칙 · 문서 갱신 필요: 사이클 판정 설명 |
| 4 | **색인→검색 (디지털 트윈·RAG)** (F3+F4) | 질의가 어떻게 확장·융합되는지는 보이지 않고 결과만 보인다. 커밋 흐름도의 색인 2단계와 이어 그리면 「올린 코드가 어떻게 검색에 들어오나」가 닫힌다 | F3·F4 행 | 부분 | 중/높음/부분 | 코드 자동 가능: `context_synth/synth.SYNTH_CHAIN`·`context_search` 임베딩 모델·RRF 상수·`events/gate.py` · 문서 갱신 필요: 시소러스 절차 |
| 5 | **에이전트 역할 — 지휘·워커 모드·레인·브로커** (F8+F9) | 「누가 쓰고 누가 보나(교차 계열)」·지휘자와 레인이 다른 축이라는 점이 문서마다 반복 정정됐다. `/cluster` 는 현재 값만 보여 준다 | F8·F9 행 | 부분 | 높음/중/부분 | 코드 자동 가능: `lanes.DEFAULT_LANES`·`layer2_verify` 체인·`work/mode.py` 모드 목록·`broker/routing.choose` 우선순위 · 문서 갱신 필요: 교대 절차 |
| 6 | **프로젝트 붙이기 — 등록·마운트·배달** (F11) | 허브 「시작 방법」이 세 줄이라 새 프로젝트를 붙이는 길이 없다. 런북은 명령 단위라 개관이 없다 | F11 행 | 없음 | 중/중/없음 | 코드 자동 가능: `tagging.py` 정책·거절 사유 상수·`projects` kind 목록 · 문서 갱신 필요: 런북 단계(`docs/14`는 이미 docsync 등록 문서) |
| 7 | **백그라운드 시계 — 유닛 생태계** (F12) | 「사람이 안 눌렀는데 누가 이걸 했나」의 답. 유닛 18개·종료코드 4 관례 | F12 행 | 부분 | 중/높음/부분 | 코드 자동 가능: `master/systemd/*` `Description=`·타이머 주기를 읽어 표 생성 · 문서 갱신 필요 거의 없음 |
| 8 | 온톨로지 구축·잠금·드리프트 (F10) | 개념은 어렵지만 사용 대상이 `unreal` 게임 프로젝트이고 지금 마운트된 AXCluster에는 도메인 패키지가 0개다(`plan_start` 재료 「도메인 패키지가 없다」). `/ontology` 뷰어가 데이터를 이미 보인다 | F10 행 | 부분 | 높음/중/부분 | 코드 자동 가능: `ontology` 계층(L1/L2/L3)·잠금 상태 상수 · 문서 갱신 필요: 사실 게이트 설명 |
| 9 | 리뷰 후속 (F13) | 커밋 흐름도의 inspect·resolve 뒤를 잇는 확장으로 충분 — 별도 화면 대신 `/commit-flow` 에 단계 추가 | F13 행 | 부분 | 중/중/부분 | 코드 자동 가능: `planner` 주기·`plan_register` 트래커 · 문서 갱신 필요: 판정 3갈래 |
| 10 | 문서 최신화 흐름 (F14) | 내부 운영 절차라 공개 온보딩 가치는 낮다 | F14 행 | 없음 | 중/낮음/없음 | 코드 자동 가능: `document-registry.json` 목록 |
| — | 제외: F1·F2(완료) · F15(`/usage` 중복) · F16(단일 절차) | | | | | |

## 4. 기존 6항목 판정

| Root 후보 | 판정 | 이유 |
|---|---|---|
| 분산 작업 | **유지(완료)** | #1074·#1076·#1078 로 공개. 다만 게이트 0줄 — 후보 2가 보완 |
| 커밋 흐름 | **유지(완료)** · 후보 9를 단계로 덧붙일 수 있음 | |
| 디지털 트윈·RAG | **유지 → 후보 4** (커밋 흐름과 이음) | 결과 화면은 있으나 과정 화면 없음 |
| Redmine 일감 생명주기 | **유지 → 후보 1(최우선)** · 웨이파인더는 **분리** | 웨이파인더는 Root·노드·사이클이라 한 화면에 넣으면 생명주기가 묻힌다 — 별도 후보 3 |
| 멀티 에이전트·브로커 | **병합 재구성 → 후보 5** | 지휘 교대·워커 모드·레인·브로커를 「누가 무엇을 하나」 한 장으로 |
| 온톨로지 | **유지하되 하위(8위)** | 대상이 `unreal` 프로젝트, 뷰어가 데이터 제공 |

## 5. 6항목 밖 신규 후보 검토 결과

신규 5건을 검토해 4건을 후보로 올렸다 — **검증 게이트(2위)** · **웨이파인더(3위, 기존 「일감 생명주기」에서 분리)** · **프로젝트 붙이기(6위)** · **백그라운드 시계(7위)**. 문서 최신화 흐름(10위)은 올리되 하위. 사용량·운영 보조는 제외(§3 마지막 줄).

## 6. Root #962 목적지·완료 기준 수정안 (제안 — 지도 반영은 별도 동의)

- 목적지 문구 수정안: 「처음 보는 사람이 `:8103` 온보딩 허브에서 **일감 생명주기·검증 게이트·웨이파인더**를 포함한 핵심 흐름을 플로우차트로 이해할 수 있고, 각 흐름도의 사실값은 코드 상수에서, 설명 문장은 `ax-docsync` 등록 문서로 최신 상태를 유지한다.」
- 완료 기준 수정안:
  1. 상위 3후보(일감 생명주기·검증 게이트·웨이파인더) 흐름도 공개 + 허브 「플로우차트」 표에 등록
  2. 4~7위는 지도 노드로 등록하되 착수 여부는 사이클마다 사용자 결정
  3. 모든 흐름 Markdown(`docs/webui/flows/*.md`·`onboarding-guide.md`)이 `docs/document-registry.json` 에 등록되고 `ax-docsync plan` 이 그 코드 근거 경로를 추적
  4. 각 흐름도의 사실값(모델·체인·단계 목록)은 자리표시자로 코드 상수에서 읽는다(현재 `/commit-flow` 4개 `{{…}}` 방식)
- 지도에 올릴 노드 제안(4절 절차, 동의 뒤): 「일감 생명주기 흐름도」(작업) · 「검증 게이트 흐름도」(작업) · 「웨이파인더 흐름도」(작업) · 「흐름 문서 docsync 등록」(작업, 기존 미리보기 노드).

## 7. 판정 기준 대조

| 기준 | 결과 |
|---|---|
| (a) 후보마다 실제 동작 근거 1개 이상 | 충족 — §3 후보 10건 모두 §2 근거 행에 소스·도구·유닛 경로. 문서 근거만인 후보 없음 |
| (b) 기존 화면 10개 대비 중복 판정 | 충족 — §1 규칙으로 §2·§3 전 행 없음/부분/중복 |
| (c) 기존 6항목 판정 | 충족 — §4 |
| (d) 6항목 밖 신규 후보 | 충족 — §5(검토 5 · 채택 4 · 하위 1) |
| (e) 우선순위 축 고정·근거 | 충족 — §3 A/B/C 열 |
| (f) 후보마다 문서 최신화 연동 근거 | 충족 — §3 마지막 열(코드 자동 가능 / 문서 갱신 필요 구분) |

## 8. 후속 일감 후보 (이 일감에서 고치지 않음)

- `docs/webui/flows/*.md`·`onboarding-guide.md` 가 docsync 등록부에 없다 — #962 docsync 노드의 입력.
- 레인 순서 서술 불일치: 소스 `master/work/lanes.py:54` `DEFAULT_LANES = ("agy", "codex", "claude", "qwen2.5-coder:14b")` 는 `master/README.md`(#788)와 맞고, 자동 로드 문서(저장소 `CLAUDE.md`·`machines/sim-desktop.md`)의 「`codex → agy → 로컬`」 서술이 낡았다 — 후보 5 흐름도는 반드시 상수에서 읽어야 하는 실례. 문서 수정은 자동 로드 문서라 별도 동의 대상.
- 인터뷰 장부: 질문 등록 전에 받은 답은 기록 불가 → 같은 질문 재요청(이번 #1080 분류 단계에서 재현, 인수인계 관측 ④와 동일).
