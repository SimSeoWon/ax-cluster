# 331 — #1238 마감 기록 계층 분리 (H7 판정 02)

일감: #1238 (웨이파인더 Root #1233 · 노드 P1) · 시작 리비전 `c06d23c` · 분류 기존 기능 수정 · 전략 C0 국소 개선(상세 건강도 검사 생략, 사용자 선택)

## 무엇을 바꿨나

| 전 | 후 |
|---|---|
| `master/issue_infra.py` 1,188줄 — 시작·보류·취소·원격 진입점과 마감 기록 계층(「종료」 구획 442–848)·공용 헬퍼가 한 모듈 | `issue_infra.py` 730줄 · `issue_common.py` 54줄(신규) · `issue_record.py` 436줄(신규) |

- `issue_common.py`: `NO_LOCK`·`Log`·`call_redmine`·`lock_logf` — 본문 그대로. `issue_infra`·`issue_record` 를 import 하지 않는다.
- `issue_record.py`: 마감 기록 함수 17개(`finish_record`·`finish_no_code_record`·`handover_preview` 등) + 마감 노트 상수 9개 — 본문 그대로. 의존은 `issue_common` 뿐(함수 안 지연 import 는 종전과 같다).
- `issue_infra.py`: 두 모듈에서 import 해 **기존 이름을 같은 객체로 다시 노출**한다. `issue_flow`·`issue_wrapup`·테스트는 고치지 않았다 — `test_issue_infra.py:486-489` 의 「`INF.<함수>(`」 문자열 검사와 `:479` 의 `is` 동일성 검사가 그대로 통과한다.
- 옮기면서 쓰지 않게 된 `import json`·`from datetime import datetime` 을 `issue_infra` 에서 뺐다(바깥에서 `INF.json`·`INF.datetime` 을 쓰는 곳 0건, rg).

## 스펙과 달라진 점 — 상수 7개 → 9개

이동 대상 조사(AST)가 **튜플 대입**(`CLOSE_STATUS, CLOSE_RATIO = "완료", 100`)의 이름을 세지 않아 의존 목록에서 빠졌다. 첫 회귀가 `NameError: CLOSE_STATUS` 로 잡았고(test_issue_infra·test_issue_flow rc1, test_tagging 342/343 — `check_result` 기록, 판정 resume), 두 이름은 `issue_record` 만 쓰므로 `#889` 주석째 `issue_record` 로 옮기고 `issue_infra` 가 재노출했다.

[주의] 교훈 — 의존 조사를 AST `Name` 대입만으로 세면 튜플·언팩 대입이 빠진다. 옮긴 뒤 pyflakes `undefined name` 0 을 먼저 보면 회귀 전에 잡힌다.

## 검사

| 검사 | 결과 |
|---|---|
| 기준선(`c06d23c`) 회귀 6종 | test_issue_infra 172/172 · test_issue_flow 241/241 · test_tagging 343/343 · test_wayfinder 433/433 · test_service_freshness 통과 89·실패 0 · test_issue_wrapup 62/62 |
| 변경 뒤 회귀 6종 | 같은 수 · 모두 rc0 · 테스트 파일 diff 0 |
| 이동 조각 원본 일치 | 조각 7개(+CLOSE 줄)가 원본에 그대로 있고 새 모듈에 그대로 있다(스크립트 assert) |
| import 방향 | `issue_record` → `issue_infra` 0건 · `issue_common` → `issue_infra`·`issue_record` 0건 |
| `master.sweep --changed` | 55파일 · 3413/3413 · unittest 215/215 · 실패 0 |
| 전수 `master.sweep` | 272파일 · 14469/14469 · unittest 826/826 · 실패 0 (`AX_PROJECTS_ROOT=/home/sim/ax-cluster`) |
| 공식 통합 | Ran 271 · OK |
| pystatic | pyflakes·import·mypy 차단 0 (노트: 재노출 미사용 import, 기존 mypy 노트 2) |

[주의] 첫 전수 sweep 은 `AX_PROJECTS_ROOT` 없이 돌려 `test_sandbox` 1건이 「운영 루트를 모른다」로 실패했다(판정 stop → 사용자 지시로 변수를 주고 재실행, 코드 무변경).

## 남은 것

- C5: 재기동 뒤 `ax-task-queue`·`ax-projects` 기동 확인 — 마감 뒤 실측.
- H7 남은 판정: 03 원격 요청 분리 · 04 잠금 후처리 공통화 · 10 회귀 기준(모름).

최종 결과는 Redmine #1238 마감 노트.
