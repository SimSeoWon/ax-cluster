# AX Cluster 프로젝트 상세 분석 및 CS 기반 개발 공정 개선안 (총괄 리포트)

- **작성일**: 2026-12-06
- **대상 저장소**: `/home/sim/ax-cluster` (기준 커밋: `8d4a3b6`, 총 1,992 commits)
- **진입 지침**: `/home/sim/ax-cluster/AGENTS.md` (`AX-ENTRY-MARK: repo`)
- **세부 리포트 목차**:
  1. [01. CI/CD 파이프라인·테스트 하네스·재현성 현대화](2026-12-06-cs-01-cicd-and-test-harness.md)
  2. [02. 맨먼스·토큰 경제학 및 프로세스 경량화 (Track S/M/L)](2026-12-06-cs-02-manmonth-token-economics-and-process.md)
  3. [03. God Module 아키텍처 부채 및 리팩터링 설계](2026-12-06-cs-03-god-module-architecture-refactoring.md)
  4. [04. CS 트레이드오프 매트릭스 및 의사결정 프레임워크](2026-12-06-cs-04-tradeoff-matrix-and-decision-framework.md)

---

## 1. 프로젝트 상세 분석 (현황 및 실측 메트릭)

### 1.1 시스템 정체성과 아키텍처
**AX Cluster**는 1인 개발자가 이기종 홈 클러스터 4대(`.57` Ubuntu 마스터, `.2` Windows UE5 워커+추론, `.33` Windows 게임 요청자/워커, `.43` Fedora BC-250 추론+워커)를 묶어 **코드베이스의 디지털 트윈(AST 그래프 + 컨텍스트 + 온톨로지 + 하이브리드 RAG)**을 자동 유지하고, 이를 바탕으로 **다중 AI 에이전트(Claude / Codex / Gemini Neon / 로컬 LLM)의 코드 작성·검증을 지휘하는 자체 호스팅 소프트웨어 공장**이다.

핵심 데이터·제어 흐름은 두 축으로 분리되어 있다.
1. **트윈 성장 루프 (Event-Driven, 비동기)**: Gitea `post-receive` → 스풀 → `inotify`(`ax-indexer`) → Tree-sitter 관계 그래프(LLM 0) → 로컬 LLM 컨텍스트 합성 + 사실 게이트(`master/context_synth/verify.py`) → A/B 더블버퍼 재색인 → 별도 타이머 기반 커밋 리뷰 큐(`master/context_synth/review_runner.py`).
2. **작업 실행 루프 (Human-in-the-loop, 동기/분산)**: 요청자 골조 작성 및 인터페이스 동결 → 마스터 조각 분해·파견(`master/work/`) → 워커 격리 worktree/브랜치 구현 → 3층 검증 게이트(정적/동결 → LLM 판정 → 빌드/테스트) → 요청자 통합 및 2개 사람 게이트(전진 / finalize). 탐색형 일감은 DAG 기반 **Wayfinder**(`master/wayfinder.py`)로 확장되어 있다.

### 1.2 실측 코드베이스 메트릭 (2026-12-06 기준)

| 지표 | 실측 수치 | 비고 |
|---|---:|---|
| **총 커밋 수** | **1,992 commits** | 약 4개월(`2026-08` ~ `2026-12`), Redmine 이슈 #1174+, 리포트 280편+ |
| **프로덕션 Python** | **299 files / 110,315 LOC** | `master/` 290개 + `client/` 9개 |
| **테스트 Python** | **266 files / 86,541 LOC** | `Test/Prod LOC 비율 = 0.78` |
| **총 코드 규모** | **565 files / 196,856 LOC** | 전통적 1인 개발 기준 **약 3~5 Man-Year** 규모 |
| **공식 통합 검사** | **237 suites** | `tests/integration/checks.json` 등록 기준, 8스레드 병렬 실행 |
| **상위 대형 패키지** | `master/work` (24,044 LOC), `master/` 루트 (23,021), `context_synth` (13,161), `master/client` (8,115), `ontology` (7,433), `task_queue` (6,755) | 상위 6개 영역이 프로덕션 전체의 ~75% |

### 1.3 CS 관점에서 이미 확보한 핵심 강점
- **무중단 A/B 세대 교체 (Double Buffering)**: `master/context_search/generation.py`로 벡터/BM25 색인을 포인터 스위칭하여 읽기 무중단 보장.
- **분산 동시성 제어 (Epoch Fencing + Lease)**: `master/task_queue/`에서 좀비 워커의 지연 쓰기를 epoch으로 차단.
- **결정적 사실 게이트 (Deterministic Grounding)**: LLM 환각을 Tree-sitter AST와 실측 심볼 테이블로 $O(N)$ 정적 차단(`verify.py`, `layer1.py`).
- **Fail-Closed 보안 및 WAL 동시성**: 베어러 토큰 부재 시 기동 거부(`auth.py`), SQLite WAL + `busy_timeout` 공통화(`sqlite_util.py`).
- **규율의 코드화 (Policy-as-Code)**: 문서 규칙 누락을 `master/issue_wrapup.py` 코드 상태 머신으로 강제.

---

## 2. 실측 데이터로 드러난 4대 공학적 병목

### ① 프로세스 세금(Process Tax) 급증과 리팩터링 고갈
```text
2026-08: total=482  feat= 93  fix= 45  refactor=6  docs/handoff=134 (28%)
2026-09: total=250  feat= 56  fix= 72  refactor=0  docs/handoff= 93 (37%)
2026-10: total=450  feat= 70  fix=100  refactor=1  docs/handoff=156 (35%)
2026-11: total=652  feat=138  fix=112  refactor=3  docs/handoff=355 (54%)
2026-12: total=158  feat= 37  fix= 16  refactor=2  docs/handoff= 95 (60%)
```
- `docs/handoff` 커밋 비중이 **28% → 60%**로 급증한 반면 순수 `refactor`는 4개월간 **12건(0.6%)**에 불과하다.

### ② God Module과 변경 증폭 (Change Amplification)
- `master/client/bundle.py` (2,841 LOC / Churn 93회, 1위), `master/projects/mcp_server.py` (1,804 LOC / 87회, 2위), `master/task_queue/server.py` (1,930 LOC / 76회, 3위), `client/runtime/client_mcp.py` (2,448 LOC / 54회, 6위), `master/work/runner.py` (1,759 LOC / 55회, 5위) 등 **크기 상위 파일이 곧 변경 빈도 최상위**다.

### ③ 테스트 하네스 파편화와 피드백 루프 비용
- `tests/integration/checks.json`에 등록된 237개 테스트가 **서로 다른 136종의 `count_pattern` 정규식**으로 파싱되며, 실행 시 매번 별도 Python 프로세스를 기동한다.

### ④ 패키징·재현성 부재 및 CI/CD의 대화 세션 결합
- `pyproject.toml`, `requirements.txt`/lockfile, `Makefile`, `.pre-commit-config.yaml`, `.gitea/workflows`가 부재하다.
- CD(`issue_wrapup.py`)가 LLM 대화 세션에 동기 결합되어 토큰·컨텍스트·대기 시간을 소모한다.

---

## 3. 개선 방향 요약 및 우선순위 로드맵

| 단계 | 핵심 과제 | 기대 효과 | 상세 리포트 |
|---|---|---|---|
| **Quick Win (1~2주)** | Track S 경량 마감 경로 도입, `pyproject.toml` + lockfile 고정, Tier 0 로컬 빠른 검증 | 프로세스 세금 60%→30% 이하, 환경 재현성 확보 | [01](2026-12-06-cs-01-cicd-and-test-harness.md), [02](2026-12-06-cs-02-manmonth-token-economics-and-process.md) |
| **중기 (1개월)** | Churn Top 3 God Module Strangler Fig 분할, `pytest-xdist` 기반 테스트 하네스 표준화 | LLM 컨텍스트 토큰 절감, 테스트 실행 5~10배 단축 | [01](2026-12-06-cs-01-cicd-and-test-harness.md), [03](2026-12-06-cs-03-god-module-architecture-refactoring.md) |
| **장기 (지속)** | `issue_wrapup` 비동기 CD 분리(Gitea/systemd), AST 그래프 기반 TIA(Test Impact Analysis), ADR 기반 트레이드오프 관리 | 지휘자 세션과 배포 디커플링, 지속 가능한 아키텍처 거버넌스 | [01](2026-12-06-cs-01-cicd-and-test-harness.md), [04](2026-12-06-cs-04-tradeoff-matrix-and-decision-framework.md) |
