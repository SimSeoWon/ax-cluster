# AX Cluster — plan (index)

**Goal (2026-10-18, user — supersedes the original below):**
**AX 클러스터는 프로젝트 타입(`kind`)마다 맞는 검증 게이트를 갖춘 분산 코딩 클러스터다** (사용자 2026-10-18).
지금 정리하는 타입은 둘이다.
- **`unreal`** — UE5 게임 프로젝트(ModularStage 등). C++ 게이트: 층1 · 층2 · 조각별 UE5 빌드 · 통합 빌드
- **`code`** — 클러스터 자신(AXCluster)처럼 Python 코드 프로젝트. 게이트: 층1 · pyflakes · import · mypy(call-arg) · 층2 · 공식 통합 검사
- 원전(AgentTest) 포팅은 끝났다. 판단 기준은 우리 구조이고, 원전은 참고 자료다.
- 상용 LLM 이 주역이고, 로컬 LLM 은 합성과 폴백을 맡는다.
- 새 프로젝트는 이 두 타입 중 하나로 등록한다. 새 타입이 필요하면 게이트부터 정의한다.
- (유보) 플러그인·혼합 언어·외부 오픈소스 포크를 가진 `unreal` 프로젝트(MotionForge)의 관리 방식 — #771

**Original goal (2026-08-05, kept for history):** fundamentally raise AI usage across an entire Unreal Engine 5
game production pipeline — beyond coding assistance, unifying an ontology-based digital twin,
Unreal MCP (UE 5.8.1+), and code-writing agents into one pipeline. It began as a port of the
Windows `AgentTest` daemons to Linux; that port is finished.

**Started:** 2026-08-05 · **Split into sections:** 2026-08-08 (one 1,839-line file → 13 in `docs/`)

## Milestones

| | Document | State |
|---|---|---|
| **1 — Infrastructure** | [`docs/milestones/1-infrastructure.md`](docs/milestones/1-infrastructure.md) | [완료] **closed** 2026-08-08. Its section documents (`docs/1`–`docs/10`) **stay valid** — kept, not discarded |
| **2 — Digital twin restoration** | [`docs/milestones/2-twin-restoration.md`](docs/milestones/2-twin-restoration.md) | [완료] **closed** 2026-08-10 · 소 43/43. [중요] Read its **「여기서 배운 것」** section before repeating its mistakes |
| **3 — Work pipeline** | [`docs/milestones/3-work-pipeline.md`](docs/milestones/3-work-pipeline.md) | [완료] **closed** 2026-08-17 (user approval). It was halted as `locked` 2026-08-13 with 9 open issues; those were then disposed — **5 finished inside M4**, **4 carried to M6** (`#103`–`#106`). Its body (gates, measurements, traps) stays valid |
| **4 — 원전 대조·재이식** | [`docs/milestones/4-origin-reconciliation.md`](docs/milestones/4-origin-reconciliation.md) | [완료] **closed** 2026-08-17 (user decision) · 0 open. Not a feature milestone: **consistency**. [중요] Read its **「여기서 배운 것」** — 전제가 죽은 선택 · 허위 인용 · 왕복이 계약 |
| **5 — 두 버전 대조·머지** | [`docs/milestones/5-version-reconcile.md`](docs/milestones/5-version-reconcile.md) | [완료] **closed** 2026-08-17 — opened and closed the same day (user decision). 4 judgments: `#185` git-carried 전환 · `#194` 한글 베이스 머지 · `#189` edit_domain_field · `#210` 중앙화 갭. [중요] Read its **「여기서 배운 것」** |
| **6 — 개선·확장** | [`docs/milestones/6-improvements.md`](docs/milestones/6-improvements.md) | [완료] **closed** 2026-10-18 (user decision — one milestone ran too long). Open items moved to M7 as-is; bug version renamed *마일스톤 6 - 버그/개선* and closed. [중요] Read its **「여기서 배운 것」** |
| **7 — 개선·확장** | [`docs/milestones/7-improvements.md`](docs/milestones/7-improvements.md) | [진행] **open** 2026-10-18 — **read only this one.** Continues M6. Bugs go to version *마일스톤 7 - 버그/개선*. [주의] A separate dateless bucket *아이디어 — 추후 검토 수집* is **not work** |

[중요] **Milestone 1 wired the pipe. Milestone 2 made what flows through it.** The twin grows, is
indexed, and feeds code generation — both of M2's goals run end to end.

**Milestone 3 built the production pipeline** — decompose → skeleton + **frozen interface** →
generate across workers → apply sequentially → **3-layer deterministic gate** (L1 self-check /
L2 commercial model / L3 UE5 build + RunTests) — and then **it was halted.**

[중요] **Milestone 4 is why.** An origin-citation census (report 14) measured **74 files / 23,710 lines
of `~/AgentTest` never once mentioned in this repo**, and what was lost was not three mistakes but
a **pattern** — the three losses in report 13 §18 only surfaced because the user *saw* those screens.
The worst hit: `cluster_coordinator.verify_and_merge` already said *"durable 단일 writer 보존"*.
🔴 [중요] **And M4's reading of it — *"that writer is the server"* — is itself wrong** (원문 확인
2026-09-02): the docstring says *"**검증 워커**: …"* and Plan v5 C.3 says *"verify 를 서버 단독에서
**워커 역할로 풀었다**"*. That writer is the **verifying worker**, and *"단일 writer"* is an
**epoch-fencing invariant**, not a one-writer pipeline. **정본 = the user's 7 steps (사용자 확정
2026-09-02): the worker commits to its own sub-branch.** This project is an
**OS/environment port** (Windows+UE5 daemon → Linux+Gitea) and Linux forces exactly **one** change:
the UE5 build step inside `verify_and_merge`. Everything redesigned beyond that was redesign.
→ M4 restored the origin's shape, turned M3's four open items into **ports**, recovered un-ported
assets, and reclaimed the origin's **method and norms**. [완료] It closed 2026-08-17 with 0 open.

[중요] **「안 옮기는 판단」에도 근거가 필요하다** — 4 items were re-scoped, not ported, because the
**condition the origin's fix targeted does not exist here**: console-UTF8 (our master is already
utf-8), lone-surrogate replacement (**porting it would be a regression** — we already fail loudly),
`worker/safety` (no resident daemon), and the DB ontology tables (**not porting them removed the
origin's whole DB↔YAML drift problem**). κ.8 marks the same kind with *"리눅스로 옮기는 대상 아님,
혼동 주의"*. Re-scoped items stay **open**, not closed — the premise can change.

[중요] **What distribution buys is incremental progress, not throughput** (user-reframed 2026-08-11):
measured, two workers were 12% faster and **90% more expensive**, and the 3.2× saving came from
batching, not parallelism. See `docs/4-work-loop.md` §4.5.
[중요] **Neither the numerator nor the denominator is written in any document** — read both from Redmine
(version *마일스톤 7* — the open one). Hand-kept numerators drifted twice in M2, and the **denominator moves whenever
reading the origin uncovers work**: M3 went 32 → 36, and **M4 went 62 → 75 in one session** (three
separate reads each found real gaps), then **75 → 80** as later ports kept surfacing their own
missing halves. That movement is normal — record it, don't hide it.

> [중요] **This file is an index. The content lives in `docs/`.**
> **Section numbers are unchanged by the split** — cross-references like `§5.5.3-④` in other
> documents and commit messages remain valid.
> Edit the file under `docs/`, and add a row here when you add a section.
>
> The section documents are in Korean (they are the user's original prose, moved verbatim — not
> retranslated, to avoid drift in hard-won decisions). This index and the `CLAUDE.md` guidance
> files are English: only Claude reads those, and Korean costs ~2.7× the tokens.

---

## Contents

| § | Document | What you get from it | What it settled |
|---|---|---|---|
| 1 | [Background](docs/1-background.md) | What carries over from earlier projects; BC-250 infra status | ROCm impossible on GFX1013 → Ollama Vulkan backend instead |
| 2 | [Architecture](docs/2-architecture.md) | Role split and topology across master, 2 Windows workshops, BC-250 | Files stay on Windows; master is context infrastructure; BC-250 is an inference node |
| 3 | [Open items](docs/3-open-items.md) | Settled vs still-open status — **start here before working** | Inference requests go through the master broker |
| 4 | [Work loop](docs/4-work-loop.md) | The path one task travels, and the hallucination-verification pipeline | 3 verification layers — L1 self-check / L2 syntax+API / L3 UE5 build |
| 5 | [Master orchestration](docs/5-master-orchestration.md) | Language choice, what to port and in what order, systemd execution model | Python, plus a systemd+venv execution model |
| 5.5 | [Project isolation](docs/5_5-project-isolation.md) | Multi-project directory layout and the mount contract | Many directories, **one mount**. [완료] 2026-08-22 배선됨 — [주의] **거절 형태는 `409` 가 아니라 `200 + ok:false`** 이고, 태그가 **없어도** 쓰는 표면은 거절한다 → [`docs/13`](docs/13-request-tagging.md). 종전 서술(*"never wired"*)은 그 시점 실측이었다 |
| 6 | [Node failover](docs/6-node-failover.md) | Liveness detection and remote power recovery | Streaming chunk gap *is* the heartbeat (no separate comms infra) |
| 7 | [Master GPU](docs/7-master-gpu.md) | Whether to add a GTX 1070 Ti for RAG/CUDA | **Open** — confirming the PSU's PCIe aux connector comes first |
| 8 | [git authority](docs/8-git-authority.md) | The permission boundary between human sessions and the pipeline | Humans: no destructive git. Pipeline: autonomous on `task/` branches only. Also the **branch lifecycle** (durable `task/<id>` → attempt → `main` return) and [중요] **who may delete branches** — workers may not; the master cleans, and only when the tip is reachable from `origin/<base>` |
| 9 | [gajae-code (gjc)](docs/9-gajae-code.md) | Where `gjc` runs, and why 14b blocked it | `gjc` runs on Windows; L2 gets a fail-closed VERDICT contract |
| 9.5 | [task_queue port](docs/9_5-task-queue.md) | Port stage 1 and service registration | Ported, `ax-task-queue` live, 8101 LAN-only |
| — | [Settled decisions](docs/settled-decisions.md) | Closed calls, gathered in one place | Don't relitigate without new measurements |
| 10 | [References](docs/10-references.md) | Original design, reports, external repos | — |
| 11 | [Agent conduct](docs/11-agent-conduct.md) | [중요] **행동 수칙** — 묻기(설계 갈림길 *및* 「지시인지 질문인지」) · 만들기 전에 읽기 · 수정 권한 · 승인과 검토 비용 · 실행 권한. 원전 `.agents/AGENTS.md` 5조 이식분이 여기 모여 있다 | 1조는 **범위 좁혀** 이식(자동 로드 문서 + 게임 소스) · 3·4조 이식 · 5조는 빌드 조항만 · [중요] **2조는 안 옮긴다**(Claude Code 는 툴 호출을 전부 띄운다 — 「몰래 호출」이 구조적으로 불가능) |
| 12 | [Multi-project](docs/12-multi-project.md) | 다중 프로젝트 운영 — 갈린 축과 안 갈린 축, 네 부모 일감의 지도 | [중요] **항목·진행은 레드마인만** (사용자 2026-08-22) · §12.4 가 「안 된 것을 됐다고 적은」 거짓 서술 네 곳을 정정한다 · 마운트 강제는 [완료] **2026-08-22 배선**(3단계 전부) |
| 13 | [Request tagging](docs/13-request-tagging.md) | **기능 정본** — 요청 태그: 네 정책 · 필수 표면 · 거절 사유 셋 · 발신자 · 순서 규칙 | [중요] `MOUNT`(마운트 대조, **태그 없음도 거절**) vs `STAMP`(work 스탬프로 판정 — 마운트를 강제하면 `#210` 이 깨진다) · [주의] **발신자 배달이 서버 조임보다 먼저다**(어겨서 사고 §13.6) |
| 14 | [Onboarding runbook](docs/14-onboarding-runbook.md) | **실행용** — 신규 프로젝트를 붙이는 절차를 **명령 단위로** | [중요] 각 단계에 **「안 됐으면 무엇이 안 보이나」**가 붙는다 · 산문만 있거나 「어느 문서를 보라」로 넘기면 미완(`#256`) · [주의] 런북이 실물과 어긋나면 `test_runbook` 이 깨진다 |
| 15 | [Orchestrator handoff](docs/15-orchestrator-handoff.md) | Claude ↔ Codex 마스터 지휘 교대 계획 — 공용 지침·인수인계·서브 에이전트 결과 회수 | 사용자 2026-09-07: 토큰/사용량 한도에 따라 교대. 수동 교대와 양방향 실증부터, 자동 선택 실행기는 #368 후속 검토 |
| 15r | [Orchestrator rules](docs/orchestrator-rules.md) | **공용 규칙** — Claude·Codex 두 지휘자가 함께 지키는 사용자 결정 + 도구별로 다른 것 + 미실증 | [중요] **여기엔 사용자 결정만.** 도구 하나에서만 되는 기능은 「도구별」로 따로 적고 공통 규칙으로 쓰지 않는다 · §5 는 **기록의 「완료」를 믿지 않는 이유**(Claude 기억 안의 실제 모순) |
| 15s | [Issue spec template](docs/issue-spec.md) | **일감 스펙 템플릿** — Redmine 이슈 본문의 여섯 항목(문제·맥락 · 초반 분류 · 관측 결과 · 범위·비범위 · 완료 조건 · 열린 결정) | `#911` · `plan_start` 응답의 `spec_missing` 은 **경고만**(판정 불변, 사용자 2026-11-14) · 인터뷰 절차(#939)·완료 근거 관문(#908)은 범위 밖 |
| 15h | [Orchestrator handoff record](docs/orchestrator-handoff.md) | **지금 무엇이 진행 중인가** — 한 벌만 유지하는 인수인계 기록 | [주의] **새 파일을 만들지 말고 덮어 쓴다** · 받는 쪽은 HEAD·dirty diff·이슈·프로세스를 **직접 대조**한다 · 이 기록은 **잠금이 아니다** |
| 16 | [Worker orchestrator mode](docs/16-worker-orchestrator-mode.md) | **구현·배포됨** — SSH 파견 실행 주체(워커 지휘자)를 Claude/Codex 로 고른다 · `.33` 에서 바꾸고 `/cluster` 에서 본다 · 층1 차단 시 **상한 있는 revise** · 모드는 **work 에 박힌다** | [중요] `#384`(마스터 **대화 세션** 인수인계)와 **별개 축** · E 는 **② 병존 결정**(사용자 2026-09-08) · [완료] 지휘 상태 표면(§16.6, `54a0669`) — 요청자 200 · 무인증 401 · 워커 403 실측 · 🔴 **`reverify` 는 커밋 전 차단에 못 쓴다**(§16.8) → **`#388`** 상한 있는 재시도로 해결(`4970a94`, 39/39) · 🔴 **모드가 조각마다 전역을 읽던 것**(§16.9) → **`#389`** per-work 스탬프로 해결(`e037184`, 11/11) · [주의] **둘 다 라이브 미실증** · **계측 결함 `#387`**(§16.5) · **기본값 미결정** · 리포트 `56`·`58` |

---

## Currently running (updated 2026-08-14)

[주의] **This table was stale for six days** — it listed only the three HTTP services while five more
units had been added. Same recurrence as report 14 §26.4 (*"README 둘이 또 낡아 있었다"*).

| Service | Port | Unit | Defence |
|---|---|---|---|
| task_queue | 8101 | `ax-task-queue.service` | [완료] Bearer token + ufw LAN-only |
| Inference broker | 8102 | `ax-broker.service` | [완료] Bearer token + ufw LAN-only |
| Project registry (MCP) + web UI | 8103 | `ax-projects.service` | [완료] Bearer token on API paths + ufw LAN-only. [중요] The **status/ontology screens are login-free on purpose** (one person, four machines) |

**Event-driven and periodic units** (no polling daemons — PLAN §5.4.2·§5.4.3):

| Unit | Wakes on | What it does |
|---|---|---|
| `ax-indexer.path` | inotify on the event spool | push → mirror fetch → context synthesis → reindex |
| `ax-indexer.timer` | every 10 min | [중요] catch-up for what the pause gate deferred — **a guard without a waker never runs** |
| `ax-status.timer` | every 5 min | cluster status snapshot for `/cluster` (a browser refresh never triggers SSH polling) |
| `ax-batch.timer` | every 1 h | [중요] **checks** whether an idle batch is due; the ported **time gates** decide (원전 `watch_state`). Currently one batch: RAG channel analysis (stdlib, LLM 0) |

[중요] **Exit code 4 means "paused by the in-progress gate", not a failure** — both `ax-indexer` and
`ax-batch` use it with `SuccessExitStatus=4`. *"늘 빨간 유닛은 유닛이 아니다."*

**One inference endpoint:** BC-250 #1 (`gemma4:e4b` pinned). The Windows PCs serve no local LLM (`#1529`).
All three now require `Authorization: Bearer <token>` (`~/.config/ax-cluster/token`, 0600);
only `/livez` is open. **Still never widen the ufw rules to `Anywhere`** — the token is a
second layer, not a replacement for the first.

Per-machine operating guides: [`machines/`](machines/README.md). Session work reports:
**저장소 작업분은 [`reports/`](reports/) — 동기 대상이다.** 하드웨어·인프라 로그는
`~/claude-workspace/reports/` 와 `sim@192.168.0.43:~/bc250-backup-staging/reports/`.
