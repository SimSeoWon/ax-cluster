# 330 — #1237 H7 Git 범위 검증을 읽기 전용 모듈로 분리

- 일감: [#1237](http://192.168.0.57:8080/issues/1237) (웨이파인더 Root [#1233](http://192.168.0.57:8080/issues/1233) 작업 노드 · 분류 기존 기능 수정 · 전략 국소 개선)
- 시작 리비전: `7df64c6600c5` (판정 기준 `fbe963529bca` 와 대상 파일 무변경)
- 근거: #1235 판정 01(틀림) · #1234 T2 설계 노트(note 10127)

## 무엇을 했나

| 전 | 후 |
|---|---|
| `master/issue_infra.py:852-935` 에 GIT_TIMEOUT·SPAN_MAX·SpanError·_run_git·span_source·verify_span 이 마감 기록·원격 요청과 함께 | 새 `master/issue_span.py` 로 본문 그대로 이동(옮긴 블록을 원본과 diff 해 동일 확인) |
| `_SHA`·`_sha` 가 issue_infra 에 | issue_span 으로 이동, issue_infra 가 import |
| — | issue_infra 는 `from master.issue_span import …` 로 기존 이름 유지(`issue_infra.verify_span` 등) · `import re` 제거(다른 사용 없음) |
| `task_queue/routes_wayfinder.py` 가 `issue_infra.verify_span`·`SpanError` | `issue_span.verify_span`·`SpanError` 직접 사용 |
| `task_queue/gates.py` 가 `issue_infra.span_source`·`SpanError` | **그대로** (아래 결정) |

issue_span 은 issue_infra·task_queue 를 import 하지 않는다 — 의존 방향은 issue_infra → issue_span 한쪽이다.

## 구현 중 결정 — gates.py 를 그대로 둔 이유

명세는 「호출부 2곳 전환」과 「테스트 파일 무변경」을 함께 요구했다. 그런데 `master/test_tagging.py:891` 이
`patch.object(issue_infra, "span_source", …)` 로 노드 티켓 경로(`gates.node_git`)를 바꿔치기한다. gates 가
issue_span 을 직접 부르면 그 패치가 먹지 않아 실제 AXCluster 저장소를 읽게 된다. 두 조건이 충돌해 구현 전에 멈추고
물었고, 사용자는 「gates.py 유지 · routes_wayfinder.py 만 전환」을 골랐다(#1237 결정 노트).
[주의] 조사 단계에서 사용처 4곳은 찾았지만 test_tagging 의 패치 **대상 경로**까지는 대조하지 않아 명세 단계에서 이 충돌을
못 봤다. 이동 영향 측정은 함수 이름·경로·고유 문구·`patch.object` 대상 넷을 함께 대조한다(#1217 교훈과 같은 자리).

## 검사

| 검사 | 기준선(`7df64c6`) | 변경 뒤 |
|---|---|---|
| test_issue_infra | 172/172 rc0 | 172/172 rc0 |
| test_tagging | 343/343 rc0 | 343/343 rc0 |
| test_wayfinder | 433/433 rc0 | 433/433 rc0 |
| test_issue_flow | 241/241 rc0 | 241/241 rc0 |

- 테스트 파일 git diff 0
- 전수 `master.sweep`: 272파일 · 14469/14469 · unittest 826/826 · 실패 0
- 공식 통합: Ran 271 OK
- pystatic(바뀐 .py 3개, base `7df64c6`): pyflakes 차단 0(노트 — issue_infra 의 GIT_TIMEOUT·SPAN_MAX·_run_git 재노출 미사용 3건, 기존 이름 유지 목적) · import 차단 0 · mypy 차단 0(var-annotated 노트 2건, 옮기지 않은 기존 줄)
- 잔존 참조: `gates.py:98-99`(결정으로 유지) · `test_tagging.py:880` `issue_infra._run_git`(재노출로 유지)

## 파급

- 상주 ax-task-queue·ax-projects 가 issue_infra(·routes_wayfinder)로 이 코드를 쓴다 — 마감 뒤 신선도 판정 대상.
- 워커 배달물 무관.

## 남은 것

- #1235 판정 02(마감 기록)·03(원격 요청)·04(잠금 후처리 공통화)는 이 노드 범위 밖.
- gates.py 의 issue_infra 경유는 test_tagging 패치 대상을 바꾸는 작업과 함께 다룰 후보.

최종 결과는 Redmine 마감 노트.
