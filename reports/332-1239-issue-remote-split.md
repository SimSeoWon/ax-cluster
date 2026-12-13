# 332 — #1239 원격 요청 계층 분리 (H7 판정 03)

일감: #1239 (웨이파인더 Root #1233 · 노드 P1) · 시작 리비전 `cc8626f` · 분류 기존 기능 수정 · 전략 C0 국소 개선(상세 건강도 검사 생략, 사용자 선택) · 범위 B(진입점 넷 전부, 사용자 선택)

## 무엇을 바꿨나

| 전 | 후 |
|---|---|
| `master/issue_infra.py` 730줄 — 시작·잠금·보류·취소 헬퍼와 `.33` 원격 진입점·요청자 판정이 한 모듈 | `issue_infra.py` 383줄 · `issue_remote.py` 386줄(신규) |

- `issue_remote.py`: `infra_start`·`infra_finish`·`infra_pause`·`infra_cancel`·`infra_fixes_hook`·`REMOTE_DELETED` 와 원격 공통 구획(`MASTER_ONLY_WHY`·`MASTER_TOOLS`·`OP_KO`·`requester_is_master`·`requester_gate`·`_remote_setup`) — 본문 그대로. `issue_infra` 헬퍼 34개를 from-import 한다(한 방향).
- `issue_infra.py`: 첫머리에서 `issue_remote` 를 import 하지 않는다(순환). 대신 모듈 `__getattr__`(PEP 562)가 옮긴 12개 이름을 같은 객체로 꺼내 준다 — `routes_issue_plan`·`test_issue_infra` 의 `INF.infra_*` 호출부 약 70곳 무변경. 쓰지 않게 된 `sys`·`partial` import 제거.
- [중요] `__getattr__` 안의 import 는 **정적 문장**이다 — `service_freshness` 가 함수 안 import 도 따라가므로 `ax-task-queue`·`ax-projects` 의존에 `master/issue_remote.py` 가 잡힌다(확인함). 문자열 import 로 바꾸면 issue_remote 를 고쳐도 상주가 「최신」으로 남는다.
- 테스트 두 곳: `test_issue_infra.py:437` 이 `issue_remote.py` 를 읽어 `_remote_setup` 계약을 본다. `test_tagging.py:621` 은 `INF` 패치를 그대로 두고 `issue_remote.default_getter`·`default_noter` 패치를 **더했다**.

## 스펙과 달라진 점 — test_tagging 패치는 「바꾸기」가 아니라 「더하기」

스펙은 「INF → issue_remote 로 바꾼다」였다. 구현 중 두 가지를 확인했다.
1. 바꾸기 전에도 343/343 이 통과했는데 **우연**이었다 — `issue_remote` 가 `INF.infra_*` 첫 접근(= 패치 안쪽)에서 import 되며 패치된 함수를 물었다. 같은 프로세스에서 먼저 import 됐다면 바꿔치기가 우회돼 운영 Redmine #7 에 쓸 수 있었다.
2. 대상을 `issue_remote` 로 바꾸기만 하면 `issue_infra` 에 남은 `body_reader` 가 `INF.default_getter` 를 써서 마감 성공 경로가 운영 #7 을 읽는다.

그래서 둘 다 패치한다(사용자 결정 12-13). `issue_remote` 를 먼저 import 한 뒤 돌려도 343/343 — 순서에 기대지 않는다.

## 진행 기록 사고

태스크 전이 보조 함수를 #1238 에 묶인 채 썼다 — T1 완료·C1·T2 작업중/완료가 #1238 로 가서 거절됐다(#1238 기록 무변경, 노트 되읽어 확인). T2 는 「작업중」 표시 없이 구현됐고, 사용자 지시로 정정 기록을 남겼다. 같은 때 test_issue_infra:437 실패(T3 대상)가 「변경 밖」 판정 stop 을 냈다 — 테스트 파일을 아직 안 고쳤기 때문.

## 검사

| 검사 | 결과 |
|---|---|
| 기준선(`cc8626f`) 회귀 6종 | 172 · 241 · 343 · 433 · 89 · 62 |
| 변경 뒤 회귀 6종 | 같은 수 · rc0 · 테스트 diff 2파일(+5 −1) |
| issue_remote 선import 뒤 test_tagging | 343/343 |
| 조각 원본 일치 · 의존 | 6조각 assert · 튜플 대입 포함 AST 조사 · pyflakes undefined 0 |
| 지연 노출 | `INF.<12개> is issue_remote.<같은 이름>` · 없는 이름은 AttributeError |
| 신선도 의존 | ax-task-queue·ax-projects 에 issue_remote.py |
| `master.sweep --changed` | 55파일 3413/3413 · unittest 215/215 · 실패 0 |
| 전수 `master.sweep`(AX_PROJECTS_ROOT 지정) | 272파일 · 14469/14469 · unittest 826/826 · 실패 0 |
| 공식 통합 | Ran 271 · OK |
| pystatic | pyflakes·import·mypy 차단 0(노트만) |

## 남은 것

- C5: 재기동 뒤 ax-task-queue·ax-projects 기동 확인 — 마감 뒤 실측.
- H7 남은 판정: 04 잠금 후처리 공통화(이제 `issue_record` 안) · 10 회귀 기준(모름).

최종 결과는 Redmine #1239 마감 노트.
