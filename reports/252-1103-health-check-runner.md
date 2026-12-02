# #1103 코드베이스 건강도 검사 실행기 (Root #1097)

#1102 의 진단 저장소에 넣을 생산자를 만들었다. 사용자 결정(2026-12-03): 첫 대상 AXCluster(`kind: code`) ·
판정 LLM 순서 제미나이(agy) → 코덱스 → 클로드 · 승인 규칙 파일을 트윈에 둔다 · 기존 모듈은 고치지 않고 재사용.
`issue_start_tool` 응답 `repo=/home/sim/ax-cluster/.ax-issues/1103`, `start_rev=625ca56`, `author.family=claude`.

## 만든 것

- `master/health_check.py` — `python -m master.health_check run <마운트 프로젝트> --base <rev> | --paths …`
  (`--rev` · `--run-id` · `--no-llm` · `--dry-run`). 마운트되지 않은 프로젝트는 `resolve_mounted_only` 로 거절(rc 2).
- 범위: `base..rev` 사이 바뀐 `.py`(삭제는 보고만) 또는 지정 경로. `config.yaml` `source:` 경계 밖은 excluded.
  내용은 작업 트리가 아니라 대상 리비전 커밋에서 `git show` 로 읽는다(#976 과 같은 판단).
- 구조 지표(LLM 0, 잠정 임계치 `LIMITS`): 파일 줄 800 · 클래스 줄 400/메서드 30 · 함수 줄 120/분기 복잡도 15 ·
  주석·docstring 비율 0.5 · 8줄 중복 블록(파일 간). **전부 「의심」** — #1098 보고서 89–99행(지표는 의심 근거).
- 드리프트: `llm_policy.next_lane(allow_local=False)` — agy 먼저, codex 는 agy 시도 뒤, claude 는 앞 둘이 모두
  quota 일 때만. 형식 위반은 다음 계열. 승인 규칙 id + 유효 줄을 인용한 지적만 「확인」, 모르는 id 는 `cited` 로
  남기고 「의심」. 판정마다 `family`. `usage.sink(source=health_check)` 로 계측. 상용 경로라 입력 상한 없음(#823).
- 규칙: 트윈 `AXCluster/health_rules.yaml` R1~R8(자동 로드 문서 하드 룰, 사용자 승인). `rule_version` =
  `hc1:<규칙 파일 sha256 16>`(`--no-llm` 은 `:nollm`).
- 기록: `diagnostic_store.Attempt` success/partial/failed. 합성 MD·색인 입력·재색인 지문은 건드리지 않는다.

## 검사

- `master/test_health_check.py` 16/16 — 임시 트윈·실제 git·실제 SQLite, LLM 은 대역. 범위·지표 의심만·규칙 id 만 확인·
  순서/quota 폴백/error 는 claude 를 열지 않음·형식 위반 폴백·partial·재전송 False·lookup·마운트 거절·dry-run 무기록·
  `bm25.db`/`context_digest.json` 해시 불변. `checks.json` 등록.
- 공식 통합 `tests/integration` — Ran 235 · OK · 병렬 실패 0(30.8초).

## 실물 1회 (사전 고지 3회 · 사용자 승인)

`python -m master.health_check run AXCluster --base f4ef159` (01:56:51→01:57:47, 55.8초, rc 0)

| 파일 | 판정 | 계열 |
|---|---|---|
| `master/context_search/paths.py` | 확인 4(R8) · 의심 3 | codex 25.9s |
| `master/diagnostic_store.py` | 확인 1(R8) · 의심 1(`record` 분기 복잡도 22) | codex 10.9s |
| `master/test_diagnostic_store.py` | 미발견 | codex 8.2s |

- 호출: agy error 3 · codex success 3 (usage_log 입력 토큰 26,324 · 23,806 · 22,278).
- `diagnostics.db` 생성(실행 전 없음) · 실행 `hc-20261203-015651-6315ac` 시도 1 success ·
  `lookup(625ca56, hc1:35ff500152f9bef2, 3파일)` = applicable · `bm25.db`·`context_digest.json` sha256 전후 동일.

## 발견

- 🔴 **agy 자동 호출 전부 실패** — `master/agy_models.py:18` `DEFAULT_MODEL="gemini-3.8-flash-medium"` 이 현재
  `agy models` 카탈로그에 없다(gemini-4-* 로 바뀜). usage_log 의 마지막 agy 성공은 12-01 00:30. 범위 밖이라
  고치지 않고 **#1104** 로 등록했다(사용자 결정). 그래서 이번 실물에서 **제미나이 실판정은 관측하지 못했다** —
  #1104 수정 뒤 같은 범위 재실행으로 확인한다.
- 판정 내용은 가설이다. codex 의 R8 「확인」 4건(`paths.py` 의 설정 오류를 기본값으로 접는 자리)은 사람 대조 전.
  `diagnostic_store.lookup:203` 지적(같은 리비전·규칙에서 최신 시도가 실패로 남긴 대상을 이전 시도 결과가 채운다)은
  코드 동작 서술이 맞다 — #1102 의 「마지막 성공 기준 보존」 의도인지 결함인지는 사용자 판단.
- 잔여 계약: #1102 는 실행을 첫 `record` 때 등록하므로 동시 수동 실행의 순서는 기록 시점이 정한다(리포트 251).
  실행 시작 시 등록은 저장소 변경이라 이번 범위 밖.
- 임계치는 잠정값이다. 확정은 실측 표본(AX·UE5)을 모은 뒤 별도 노드.

최종 결과는 Redmine 마감 노트.
