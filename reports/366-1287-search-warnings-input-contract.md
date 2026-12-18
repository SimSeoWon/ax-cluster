# 366 — #1287 search_warnings 가 스스로 「실패는 검색을 막지 않는다」를 지킨다

날짜: 2026-12-19 · 일감 `#1287` (마일스톤 10 - 버그/개선) · 분류: 버그 · 리뷰 R716-1 대응

## 문제

`search_warnings`(`master/health_warnings.py`)의 문서와 #1167 T2 는 「실패는 검색을 막지 않는다」고 정했는데,
`items = list(files or ())` 가 `try` 밖(원인 36c9b48)이라 비반복 객체·반복 중 예외가 밖으로 전파됐고, 단일 문자열은
글자로 쪼개져 오입력 검사를 통과했다.

## 실제 영향 — 관측 장애 0

호출부 5곳(webui `search_warning_fields` · `ticket_warnings` · runner·infer 의 `dispatch_warnings`)이 모두 바깥 `try` 로
감싸고 목록을 넘긴다. 그래서 이번 수정은 **함수 계약** 결함을 닫는 것이다(사용자 결정: 계약을 고친다).

## 바꾼 것

- `f6d07a4` T1 — `test_input_shape_never_raises_1287`: 단일 str·bytes → 「입력 불일치: 히트 목록이 아니다」,
  비반복 42 → 「TypeError: 저장된 진단을 읽지 못했다」, 반복 중 예외 → 「RuntimeError: …」. 고치기 전 main 에서 실패.
- T2 — 단일 str·bytes 를 먼저 거르고, 목록화를 `try` 안으로. #1167 동작(문자열 아닌·빈 원소 「입력 불일치」 · 반복자 정상) 유지.
- 비범위: 호출부의 `try`(그대로) · 플랜 P25 의 다른 지적.

## 검사

- `test_health_check` 63/63(#1167 검사 포함)
- `master.sweep` 279파일 14973/14973 · unittest 898/898 · 실패 0
- 공식 통합 Ran 278 OK rc0

## 남은 것

- 같은 결함을 짚은 주간 플랜 P25 는 이 커밋으로 applied — P25 의 다른 지적(health_metrics 139-140행 등)은 남는다.

최종 결과는 Redmine #1287 마감 노트.
