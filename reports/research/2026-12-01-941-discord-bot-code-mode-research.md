# #941 — 디스코드 봇 원격 관제 현황 및 Claude Code `Code Mode` 대응 아키텍처 리서치 보고서

> 작성일: 2026-12-01 · 작성: Antigravity (Gemini 4 Neon) 리서치 보고서  
> 관련 일감: Redmine `#941` (`마일스톤 9 — 개선·확장`, 신규·0%)  
> 선행·연관 일감: `#942` (`reports/180-942-relay-upper-layer.md`) · `#368` (`reports/184-368-relay-quota-handoff.md`) · `#1053` (`reports/research/2026-11-28-1053-claude-code-code-mode.md`)  
> 목적: Claude Code `Code Mode` 사용 시 공식 원격 제어(`Remote Control`) 및 헤드리스(`-p`) 실행이 불가능한 제약을 바탕으로, 기존 계획 중이던 디스코드 봇 관제방(`#941`)의 실제 현황을 점검하고 현실적인 구현 아키텍처와 의사결정 포인트를 정리함.

---

## 1. 배경: 왜 지금 디스코드 봇(`#941`)을 다시 검토해야 하는가?

`reports/research/2026-11-28-1053-claude-code-code-mode.md` 및 외부 리서치 결과, Claude Code의 원격 제어와 `Code Mode` 사이에는 다음과 같은 구조적 제약이 확인되었다.

| 항목 | 확인된 제약 | AX 클러스터에 미치는 영향 |
|---|---|---|
| **`Code Mode` × 공식 원격 제어** | `CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1` 활성 시 **공식 `Remote Control`, 세션 포크, 데스크톱 이전과 병용 불가** | `Code Mode`의 토큰 25~50% 절감·다단계 JS 오케스트레이션 이점을 쓰면서 스마트폰 원격 제어를 같이 쓸 수 없음 |
| **`Code Mode` × 헤드리스(`-p`)** | **`claude -p`(비대화형 출력 모드)에서 `Code Mode` 불가** — 네이티브 대화형 터미널(TTY) 세션 필수 | 기존 `#942`(`master/relay`)의 `claude -p` 중계 경로만으로는 `Code Mode`를 활용할 수 없음 |
| **공식 `Remote Control` 자체 한계** | 로컬 터미널 프로세스 상시 유지 필요 · Claude 단독 전용 · API 키/게이트웨이 불가 · 다중 세션 끊김 버그 · URL 탈취 시 전체 실행 권한 노출 | Codex·Antigravity와 세션을 교대하며 Redmine 일감 경계를 지키는 AX 워크플로와 맞지 않음 |

결론적으로 스마트폰에서 AX 에이전트를 원격 관제하려면 Anthropic 내장 원격 기능에 의존할 수 없으며, **자체 디스코드 봇 관제방(`#941`)** 이 유일한 범용 해법이다. 다만 **`Code Mode`까지 원격으로 쓰느냐 여부**에 따라 `#941`의 실행 엔진 구조가 근본적으로 갈린다.

---

## 2. 현재 상태 점검 (2026-12-01 실측)

### 2.1 Redmine `#941` 현황
- **제목**: `[AX] 디스코드 봇 기반 원격 에이전트 관제 데몬(.33 exe)·서비스(.57) 및 Antigravity 동작부 구축`
- **상태**: **신규 (진척 0%, 담당자 미지정)** · 마일스톤: `마일스톤 9 — 개선·확장` (2026-11-29 M8 마감 시 이관)
- **구현 현황**: **코드 0줄** (저장소 내 디스코드 연동 코드 없음).
- **`.57` Python `.venv` 패키지 실측**:
  - 미설치: `discord` (`discord.py`), `PyInstaller`
  - 설치됨: `httpx`, `aiohttp`, `websockets`, `requests`
- **`.57` 터미널 멀티플렉서 실측**: `tmux`, `screen` **미설치** (`which tmux screen` 출력 없음).

### 2.2 선행 기반 `#942` + `#368` (`master/relay/`) 현황
`#941`은 원래 `#942`의 자식 이슈였으며, 2026-11-14 `#942` 독립 마감을 위해 부모 연결만 해제하고 **「`#942` 구현 완료 후 그 입출력에 `#941`을 연결한다」** 는 선행 관계를 유지 중이다.

| 모듈 | 상태 | 주요 기능 | 근거 |
|---|---|---|---|
| `master/relay/store.py` | 완료 | 일감별 `log.jsonl`(공유 메모리)·`state.json`·`debug.log` 관리 및 완료 시 `archive/` 이동 | `reports/180-942-relay-upper-layer.md` |
| `master/relay/agents.py` | 완료 | `claude -p` · `codex exec` · `agy -p=` 비대화형 호출 및 공통 이벤트 파서 | `reports/180-942-relay-upper-layer.md` |
| `master/relay/boundary.py` | 완료 | `.57` AX 일감 경계(`AxIssueBoundary`: 후보 조회·잠금 충돌 거절·완료+리포트 보관 판정) | `reports/180-942-relay-upper-layer.md` |
| `master/relay/console.py` | 완료 | `/issue`·`/agent`·`/status`·`/reset`·`/close` 콘솔 중계 및 3-CLI 교대 실증 완료 | `reports/180-942-relay-upper-layer.md` |
| `master/relay/quota.py` | 완료 | Claude/Codex 5시간·7일 잔여 한도 표시 및 20% 이하 교대 제안 (`#368`) | `reports/184-368-relay-quota-handoff.md` |
| `master/test_relay.py` | 완료 | **147/147 통과**, `tests/integration/checks.json` 공식 통합 등록 | `reports/184-368-relay-quota-handoff.md` |

- **실운영 흔적**: `~/ax-state/relay/relay.log`에 2026-11-14 12:31 기동 1회(`AX_PROJECTS_ROOT` 미설정 경고)만 남아 있으며, 실제 운영 세션 디렉터리는 아직 생성되지 않은 **대기 상태**다.

### 2.3 `#941` 원안 vs `#942` 확정안 사이의 설계 간극 (반드시 정리 필요)
1. **`agy` 자동 라우팅 & Handoff Brief**: `#941` 본문·노트 1에는 `agy`가 자연어를 해석해 라우팅하고 Handoff Brief를 압축 생성한다고 되어 있으나, `#942` 사용자 결정에서 **제거**되고 단일 `log.jsonl` 직접 미러링 방식으로 단순화되었다.
2. **터미널 창 기동 vs 비대화형 중계**: `#941` 원안은 작업 경로에 실제 터미널 창을 띄우는 방식이었으나, `#942`는 `claude -p`/`codex exec`/`agy -p=` 비대화형 서브프로세스 중계로 구현되었다. (단, **`Code Mode`를 원격으로 쓰려면 대화형 TTY/터미널 경로가 다시 필요**해진다.)
3. **Windows(`.33`) 호환성**: 현재 `master/relay/store.py`의 `fcntl.flock`과 `agents.py`의 `os.killpg`는 **리눅스 전용**이며, `boundary.py`도 `.57` AX 일감(`AxIssueBoundary`)만 구현되어 있다.
4. **동기 I/O 결합**: `console.py`의 `Relay` 클래스는 `input()`/`print()` 동기 콘솔 중심이라 Discord 비동기 이벤트 루프(`asyncio`)에 붙이려면 어댑터 분리가 필요하다.
5. **최신 AX 관문(`#1040`)과의 접점**: `#942` 이후 도입된 `#1040` 인터뷰 관문(`interview_gate: enforce`, `UserPromptSubmit` `prompt_ledger.py`, `Stop` `stop_gate.py`)은 **대화형 세션 훅**을 전제로 동작한다.

---

## 3. 기술 리서치: 디스코드 봇 원격 관제 아키텍처

### 3.1 실행 엔진 전략 비교 (`Code Mode` 공존 여부 기준)

| 비교 항목 | 전략 A: `#942` Relay 직결 (`-p` / `exec`) | 전략 B: 대화형 PTY / `tmux` 브리지 | **전략 C: 하이브리드 2-모드 (권장)** |
|---|---|---|---|
| **Claude `Code Mode` 지원** | **불가** (`-p` 미지원) | **가능** (대화형 TTY 세션) | **가능** (전용 모드로 분리) |
| **3-LLM 교대·공유 메모리** | **즉시 사용** (`#942` `log.jsonl`·`#368` 한도) | 별도 로그 브리지 구축 필요 | 기본 작업은 Relay, 대형 조사/지휘는 `tmux` |
| **AX 훅(`#1040` 관문) 호환** | 비대화형 훅 동작 미실측 | **네이티브 호환** (실제 대화형 세션) | 각 모드 특성에 맞게 활용 |
| **Discord 출력 품질** | **매우 깔끔** (구조화 JSON → Embed/요약) | ANSI/TUI 화면 스크래핑 노이즈 처리 필요 | Relay는 깔끔, `tmux`는 훅 알림+스냅샷 요약 |
| **구현 난이도 / 기간** | 낮음 (기존 `master/relay` 147 테스트 재사용) | 높음 (`tmux`/ConPTY 제어 + TUI 파싱) | **단계적 구축 가능** (1차 A → 2차 B 추가) |

- **권장안(전략 C)**: 1차로 이미 완성된 `#942` `master/relay` 위에 Discord Gateway 봇을 얹어 스마트폰 원격 지휘·3-LLM 교대·한도 알림을 빠르게 개통하고, 2차로 `.57`에 `tmux`를 설치해 `/codemode` 전용 대화형 세션 브리지(`Stop` 훅 알림 + `tmux send-keys` 답장 주입)를 추가한다.

### 3.2 Discord 통신 방식: REST 폴링 vs Gateway WebSocket
- `#941` 원안의 **REST 폴링**은 단일 채널이라도 `HTTP 429` 레이트 리밋 및 Cloudflare `Error 1015` 차단 위험이 크고 2~5초 지연이 발생한다.
- **Gateway WebSocket (`discord.py`)** 은 수신 이벤트가 레이트 리밋에 잡히지 않고(<50ms 실시간), `asyncio` 기반으로 장시간 작업 중에도 하트비트와 상태 업데이트를 안정적으로 유지한다.

### 3.3 `.57` + `.33` 2대 환경 토폴로지 설계
- 같은 봇 토큰으로 `.57`과 `.33`이 동시에 Discord Gateway에 붙으면 중복 수신·레이스 컨디션이 발생한다.
- **권장안 (`.57` 중앙 단일 봇 + `.33` 내부 중계)**: `.57` `systemd` 서비스 1개만 Discord에 접속하고 `/target 57`·`/target 33` 상태에 따라 라우팅한다. 토큰 이중 관리와 Windows `PyInstaller` `.exe` 패키징 부담을 함께 제거할 수 있다.

### 3.4 보안 및 AX 운영 규칙 정합성
- **사설 서버 + `USER_ID` 화이트리스트 필수**: `--dangerously-skip-permissions` 사용 시 채널 노출 = 원격 셸 탈취.
- **AX 사람 게이트 보존**: 커밋·푸시·`finalize`·⑦ 전진은 명시적 확인 커맨드(`/confirm <토큰>`) 또는 Discord 버튼 인터랙션으로만 통과.
- **2,000자 제한 대응**: 긴 도구 출력은 요약 본문 + `.txt`/`.log` 파일 첨부 또는 웹UI 링크로 제공.

---

## 4. 착수 전 사용자 결정이 필요한 4가지 항목

| # | 결정 항목 | 권장 선택지 | 대안 |
|---|---|---|---|
| **D1** | **실행 엔진 & `Code Mode` 대응** | **전략 C (하이브리드)**: 1차 `#942` Relay 직결 → 2차 `.57` `tmux` 기반 `Code Mode` 브리지 | 전략 A (Relay 전용) / 전략 B (PTY 전용) |
| **D2** | **`.33` 연동 토폴로지** | **안 1 (`.57` 단일 봇 중앙 라우팅)** | 안 2 (`.57` systemd + `.33` 독립 `.exe` 봇 2개) |
| **D3** | **Discord 통신 방식** | **Gateway WebSocket (`discord.py`)** | 경량 자체 `websockets`+`aiohttp` |
| **D4** | **`agy` 자연어 두뇌 역할** | **`#942` 결정 유지** (`/` 커맨드 + 직접 중계) | `#941` 원안 복원 (`agy` 자연어 라우팅·Handoff Brief) |

---

## 5. 권장 단계별 로드맵 (전략 C + 안 1 기준)

1. **1단계 — `.57` Discord 봇 MVP (`master/relay` 직결)**: `console.py` 비동기 어댑터 분리 + `discord.py` Gateway 봇 + `USER_ID` 화이트리스트 + `systemd` 유닛.
2. **2단계 — `Code Mode` 원격 브리지 (`.57` `tmux` + AX 훅 알림)**: `.57` `tmux` 설치 + 대화형 `Code Mode` 세션 + `Stop`/`Notification` 훅 알림 및 `tmux send-keys` 주입.
3. **3단계 — `.33` 언리얼 작업 PC 확장**: `master/relay` Windows 호환성(`fcntl`/`killpg` 추상화) 및 `.33` 경계 클래스 추가 후 `/target 33` 라우팅 연결.
