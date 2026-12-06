# 세부 리포트 01: CI/CD 파이프라인·테스트 하네스·재현성 현대화

- **작성일**: 2026-12-06
- **상위 총괄 리포트**: [2026-12-06-cs-engineering-overview.md](2026-12-06-cs-engineering-overview.md)
- **핵심 진단 대상**: `tests/integration/checks.json`, `tests/integration/test_axcluster.py`, `master/issue_wrapup.py`, `.venv` (110개 패키지)

---

## 1. 현황 실측 (Empirical Baseline)

### 1.1 테스트 인프라 실측
저장소(`/home/sim/ax-cluster`)의 테스트 구조를 전수 조사한 결과는 다음과 같다.

| 항목 | 실측 수치 | 비고 |
|---|---:|---|
| `master/` 내 `test_*.py` 총 개수 | **263개** | 전체 테스트 266개 (testkit·integration 포함, 86,541 LOC) |
| `checks.json` 공식 등록 수 | **237개** | 누락(missing) 파일 0건 |
| **미등록(Unregistered) 테스트** | **26개 (9.9%)** | `test_issue_flow.py`, `test_issue_infra.py`, `test_issue_lock.py`, `test_ontology.py`, `test_plan_block.py` 등 핵심 모듈 포함 |
| `checks.json` 내 고유 `count_pattern` 정규식 | **136종** | `unittest` 51개, `N/M 통과` 31개, `통과 N · 실패 M` 22개, 파일별 고유 문자열 133개 |
| 설치된 품질 도구 (`.venv`) | `mypy`, `unittest` | `pytest`, `pytest-xdist`, `ruff`, `coverage` **미설치** |
| 선언적 의존성·CI 설정 파일 | **0개** | `pyproject.toml`, `requirements.txt`, `Makefile`, `.pre-commit-config.yaml`, `.gitea/` 모두 부재 |
| `.venv` 설치 패키지 수 | **110개** | `chromadb`, `fastapi`, `fastembed`, `grpcio` 등 네이티브/ML 의존성 다수 포함 |

### 1.2 현재 CI/CD 실행 흐름의 구조적 특성
현재 AX Cluster의 CI/CD는 전통적인 외부 CI 서버(GitHub/Gitea Actions)가 아니라 **로컬 `unittest` 통합 래퍼 + 지휘자 호출형 CD 스크립트(`master/issue_wrapup.py`)**로 구성되어 있다.

```text
[현재 동기 결합형 CI/CD]
일감 구현(.ax-issues/<N>)
  → test_axcluster.py (8스레드 × 237회 Python 프로세스 신규 기동, 전체 고정 실행)
  → issue_finish_tool (main 머지 + push + worktree 삭제)
  → master.issue_wrapup <N> (1차 호출: 신선도 판정 → oneshot 최대 900초 대기 → 재기동 → rc=2 멈춤)
  → 지휘자가 인수인계서 편집 + 커밋 + push
  → master.issue_wrapup <N> (2차 호출: master.client update 최대 1,800초 → master-local 정렬 → Redmine 노트)
```

### 1.3 실측에서 드러난 3대 결함
1. **테스트 사각지대(Silent Unregistered Tests)**: 수동 화이트리스트(`checks.json`) 방식 때문에 26개의 `test_*.py`(전체의 약 10%)가 공식 통합 게이트에서 빠져 있다. 특히 `test_issue_flow.py`, `test_issue_lock.py` 같은 핵심 일감 흐름 테스트가 누락되어 회귀(Regression)가 통과할 위험이 있다.
2. **하네스 유지비와 프로세스 기동 오버헤드**: 136종류의 출력 정규식을 유지해야 하며, 237개 파일마다 OS가 Python 인터프리터를 새로 띄우고 모듈을 재임포트한다(C-extension 및 `chromadb`/`sqlite` 초기화 비용 × 237).
3. **LLM 세션과 CD의 동기 결합**: `issue_wrapup.py`의 oneshot 대기(최대 900초)와 원격 워커 배달(최대 1,800초)이 비싼 지휘자 LLM 세션의 턴·컨텍스트 안에서 동기적으로 실행된다. 게다가 인수인계서 커밋 때문에 `wrapup`을 매번 2회 왕복 호출해야 한다.

---

## 2. CS·산업계 리서치 근거 (State of the Art)

### 2.1 Test Impact Analysis (TIA) & 병렬 실행
대규모 Python 테스트 스위트(수백~수천 케이스)에서 전체 실행은 개발 피드백 루프의 최대 병목이다. 현대 Python CI는 두 기법을 계층적으로 결합한다.
- **동적 커버리지 기반 TIA (`pytest-testmon`)**: `coverage.py` 추적으로 테스트-코드 라인 매핑 DB(`.testmondata`)를 구축하고, 변경된 코드 블록과 교집합이 있는 테스트 + 직전 실패 테스트만 선별 실행한다.
- **정적 AST 기반 TIA (`pytest-impact` / 커스텀 import 그래프)**: 사전 실행 DB 없이도 `git diff`와 Python AST import 그래프를 교차해 영향권 테스트를 $O(V+E)$로 즉시 계산한다. **AX Cluster는 이미 `dependency_graph.db`와 AST 파서를 보유하고 있어 정적 TIA 구현 비용이 극히 낮다.**
- **프로세스 풀 재사용 병렬화 (`pytest-xdist`)**: `pytest -n auto --dist=loadscope`는 CPU 코어 수만큼 워커 프로세스를 한 번만 띄워 재사용하므로, 파일당 프로세스 생성 비용을 237회에서 8회로 96% 줄인다.
- **조건부 계층 전략**:
  - PR/작업 중(Tier 0): `TIA + 정적 분석`으로 수 초 내 피드백.
  - Main 머지 직전(Tier 1): `pytest -n auto` 전체 병렬 실행으로 TIA 거짓 음성(False Negative) 방지.

### 2.2 불변 환경과 재현 가능한 빌드 (Reproducible Builds)
- **단일 진실 공급원 (`pyproject.toml` + `uv.lock`)**: 110개 패키지가 암묵적으로 `.venv`에 깔린 상태는 전형적인 *Snowflake Server* 안티패턴이다.
- `pyproject.toml`에 런타임/개발 의존성을 선언하고 `uv.lock`(또는 `pip-compile`)으로 해시 잠금하면, 마스터(`.57`)나 신규 워커 재구축 시 **동일한 바이트 수준 환경**을 수 초 내에 재현할 수 있다. 이는 AGENTS.md의 *"한 PC에서 얻은 바이너리/환경을 정본으로 삼지 않는다"* 원칙을 코드로 완성하는 작업이다.

### 2.3 CI와 CD의 비동기 디커플링 (Event-Driven CD)
- `issue_wrapup.py`는 "문서 규칙의 코드화"라는 점에서 훌륭하지만, 실행 주체가 지휘자 세션에 묶여 있다.
- 현대 GitOps/CD 원칙상 **머지(`main` push)**가 곧 배포 트리거이며, 서비스 신선도 판정·oneshot 대기·재기동·원격 배달(`master.client update`)은 **비동기 데몬(Gitea webhook → systemd queue 또는 `ax-deploy.service`)**이 처리하고, 결과만 Redmine/웹 UI에 기록하는 것이 정석이다.

---

## 3. AX Cluster 맞춤형 개선 설계

### 3.1 3-Tier CI/CD 파이프라인 아키텍처

```text
[Tier 0: 로컬 즉시 피드백 (< 5초)]
  git diff → ruff check(변경 파일) + mypy(변경 파일) + AST 역의존 테스트 선별 실행(TIA)

[Tier 1: 일감 마감 게이트 (~15~30초)]
  pytest -n 8 --dist=loadscope --junitxml=result.xml (263개 전수 자동 디스커버리, 미등록 0건)

[Tier 2: 비동기 CD (main push 트리거, LLM 토큰 소모 0)]
  Gitea post-receive → ax-deploy.service
    ① service_freshness.check() → WAIT_FOR oneshot 대기 → 선택적 재기동
    ② master.client update (마운트 프로젝트 배달·대조)
    ③ master.client master-local --apply --check
    ④ Redmine 이슈 노트 자동 기록 + 실패 시 웹 UI/알림 게이트
```

### 3.2 `checks.json` 136종 정규식 → 표준 테스트 하네스 마이그레이션 전략
237개 기존 테스트를 한 번에 고치면 리스크가 크므로 **3단계 Strangler 마이그레이션**을 권장한다.

1. **1단계 (즉시, 1일)**: 미등록 26개 테스트 감사 — 실제로 살아있어야 할 테스트(`test_issue_flow.py`, `test_issue_lock.py` 등)를 즉시 공식 스위트에 편입하고, 폐기된 테스트는 정리.
2. **2단계 (1주)**: 신규 테스트는 `unittest.TestCase` 또는 `pytest` 표준만 허용(커스텀 `OK test_xxx: N/M 통과` 출력 금지). 기존 136종 커스텀 스크립트는 `pytest` 플러그인 또는 단일 래퍼(`run_legacy_script`)로 감싸 **JUnit XML 단일 계약**으로 통합.
3. **3단계 (2~4주)**: `pyproject.toml`에 `pytest`, `pytest-xdist`, `ruff`, `mypy` dev-dependency 추가 및 `test_axcluster.py`의 내부 실행기를 `pytest -n 8`로 전환.

### 3.3 `pyproject.toml` + Lockfile 도입 설계
현재 `.venv`의 110개 패키지를 직접 의존성(Direct Dependencies: `fastapi`, `chromadb`, `fastembed`, `tree-sitter`, `uvicorn`, `httpx` 등 약 15~20개)과 전이 의존성(Transitive Dependencies)으로 분리한다.
- `[project.dependencies]`: 마스터 서비스 핵심 런타임
- `[project.optional-dependencies.dev]`: `pytest`, `pytest-xdist`, `pytest-testmon`, `ruff`, `mypy`, `coverage`
- `[project.optional-dependencies.worker]`: 워커 클라이언트 최소 런타임(Windows `.2`/`.33` 및 BC-250 `.43` 경량화)

---

## 4. 기대 효과 및 리스크 관리

| 개선 항목 | 정량적 기대 효과 | 잠재 리스크 및 완화책 |
|---|---|---|
| 미등록 26개 테스트 편입 | 회귀 사각지대 9.9% → **0%** | 일부 구식 테스트 실패 가능 → 1회 전수 점검 후 편입 |
| `pytest-xdist` 전환 | 프로세스 기동 237회 → 8회, **통합 테스트 시간 60~80% 단축** | 전역 상태/환경변수 공유 테스트 간섭 → `monkeypatch` 및 `--dist=loadscope` 적용, 문제 파일만 `@pytest.mark.isolated` 유지 |
| AST 기반 Tier 0 TIA | 개발 중 피드백 **< 5초** | 동적 import/리플렉션 누락 가능 → Tier 1(마감 전) 전체 실행으로 보완 |
| 비동기 CD 분리 | 마감당 지휘자 대기 시간·토큰 **100% 절감**, 이중 wrapup 제거 | 배포 실패를 지휘자가 즉시 못 볼 수 있음 → 실패 시 `issue_lock` 유지 또는 Redmine/웹 대시보드 즉시 경고 |
