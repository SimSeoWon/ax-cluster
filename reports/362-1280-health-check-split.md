# 362 — #1280 health_check.py 를 책임별 모듈로 나눈다 (H8)

일감: Redmine #1280 (마일스톤 9 — 개선·확장) · 2026-12-18 · **건강도 리팩터(첫 사용, #1283)** · 연결 H8(#1281) · 전략 질문 없음

## 왜

H8(확정·낮음): `master/health_check.py` 1,440줄·함수 65 에 지표·LLM 판정·실행·정적 선별·보고·경고·H 상태/검토/연결·탐색·CLI 가
섞여 후속 에이전트의 컨텍스트를 오염시킨다.

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| 9367eb8 T2·T3 | `health_common`(바닥) · `health_metrics`(수치) · `health_marks`(H 상태·검토·연결) · `health_warnings`(검색·발주·티켓·플랜 경고) 로 옮기고 `health_check` 가 같은 이름으로 다시 노출. 1,440 → 693줄 |
| 6edbfe4 T4 | README 모듈 안내 |

경로 정규식 통합·`dismiss` 오류 반환 정렬은 동작이 바뀌어 비범위(스펙).

## 동작 보존 — 스펙의 세 확인

1. 이름 스냅샷: 분할 전 `vars(health_check)` 120개(공개 99)가 전부 있고, 옮긴 함수·클래스는 옮긴 모듈의 같은 객체다(누락 0 · 차이 0).
2. 테스트 파일 무변경: sweep 278파일 14962/14962 · unittest 897/897 · 공식 통합 rc0.
3. LLM 0 CLI 5종(find 빈 주제 · find 「작업 큐」 · linked AXCluster 1280 · screen-files --rev 6335190 · run --paths --dry-run) 출력이
   같다. 다른 것은 `run --dry-run` 의 실행 id(시각·난수)뿐.

## 함정

- **바닥 모듈이 필요했다.** 옮길 세 구획이 상수·log·HealthError·_git·_tree·target_of 를 함께 쓰는데, 이것들을 health_check 에 두면
  순환 import 가 된다(기본 인자 `git=_git` 은 정의 때 평가). 스펙의 「3모듈」에 `health_common` 을 더했다(플랜 승인 때 사용자 동의).
- **검사가 모듈 상수를 patch 한다.** `test_health_check` 가 `hc.RULE_VERSION`·`hc.STATIC_PROJECT` 를 바꿔 끼우는데, 옮긴 함수는 자기 모듈의
  복사본을 읽어 두 검사가 실패했다(`need_check`·`static`). 함수의 patch 는 호출부가 `health_check.<이름>` 으로 찾아 문제 없었지만 상수는 아니다.
  `health_common.setting(name)` 이 호출 때 `health_check` 에서 읽게 했다 — 분할 전과 같은 자리가 기준이다.
- 분할은 AST 최상위 노드 경계로 스크립트가 옮겼다(앞 주석 포함) — 손으로 자르지 않아 본문 글자가 그대로다. 외부 import 는 쓰는 이름만.
- 쓰지 않게 된 표준 import(hashlib·io·subprocess·tokenize·Path·source_text)는 이름 스냅샷 유지를 위해 남기고 `noqa` 로 표시했다.

## #1279(H4) 흐름과 비교 — 착수부터 플랜 등록까지

| | #1279 H4 (기존 기능 수정) | #1280 H8 (건강도 리팩터) |
|---|---|---|
| 인터뷰 사용자 답 | 분류·조사·명세·파급·스펙 영역·스펙 승인 | 분류·조사·명세·스펙 승인 (파급은 조사에서) |
| 동작 보존 확인 | 사람이 스펙에 적을지 정함 | 완료 조건 「동작 보존」 없으면 스펙 기록 거절(#1283) |
| 플랜 전략 질문 | 고치려는 H4 자체로 전략을 다시 물음 | 연결 H8 은 `own` 표시만, 질문 없음(#1283) |
| H ↔ 일감 연결 | 손으로 기록 | create_review_tickets 가 연결(#1281) |
| 마감 뒤 재검사 | 사람이 떠올려 재검사·applied 기록 | 마감 응답 `health_ask` 가 묻는다(#1282, 이 일감이 첫 실측) |

최종 결과는 Redmine #1280 마감 노트.
