# 365 — #1286 착수 관문이 미연결 확정 H 를 통과시키던 결함

날짜: 2026-12-19 · 일감 `#1286` (마일스톤 10 - 버그/개선) · 분류: 버그 · 전략 기존 구조 유지(사용자) · 리뷰 R952-1 대응

## 문제

`#1281` T3(1c9eabd)의 착수 관문은 본문 `Review-Items` 의 확정 H 가 이 일감에 연결 안 됐으면 거절해야 한다.
`_unlinked_health`(`master/issue_infra.py`)가 `health_marks.linkable` 의 `ok` 를 「연결됨」으로 읽었는데,
`ok` 는 「연결 가능」이고 연결됨은 `already` 다. 그래서 확정·미연결 H 가 `ok: true` 로 통과했다.

## 왜 검사가 못 잡았나

`test_issue_infra` 의 #1281 검사 대역 linkable 이 확정·미연결 H4 에 `ok: false` 를 돌려 실물 계약과 달랐다 —
대역이 결함을 가린 부류다.

## 바꾼 것

- `a92525b` T1 — 대역을 실물 계약(`ok: true, already: false`)으로 바로잡고, 실물 linkable(`_lookup` 만 대역)
  검사 `t_unlinked_health_real_linkable_1286` 을 더했다(미연결 → 거절 · 이 일감 연결 → 통과 · 다른 일감 → `H4(#99)`).
  고치기 전 main 에서 201/203, 실패 2건(재현).
- `7095f0f` T2 — 통과 조건을 `got.get("already")` 로. `Fixes-Review: R952-1`.
- 비범위: `linkable` 계약 · `review_tickets.py:117`(ok 를 「연결 가능」으로 올바르게 씀) · H7(issue_infra.py 책임 혼재).

## 검사

- `test_issue_infra` 203/203
- `master.sweep` 279파일 14973/14973 · unittest 897/897 · 실패 0 (`AX_PROJECTS_ROOT` 지정 — 없이 돌리면
  test_sandbox·test_runner 가 운영 루트 부재로 실패한다)
- 공식 통합 Ran 278 OK rc0

## 남은 것

- 같은 결함을 짚은 주간 플랜 P28 은 마감 뒤 이 커밋으로 applied 기록.

최종 결과는 Redmine #1286 마감 노트.
