# 370 — #1294 구조 증감 `_clean_path` 경로 검증

일감: #1294 (주간 플랜 P31 · 원 리뷰 R874-1·R877-3) · 분류: 버그 · 2026-12-19

## 범위를 좁힌 이유

플랜 P31 의 세 지적 중 첫째(기준에 이미 2곳 있던 중복 블록을 또 복사해도 신규가 아님)는 2026-12-16 #1260 사용자 결정
「base 에서 중복이 아니던 블록만 신규」 유지(리포트 344)와 같은 지적이라 범위 밖이다. 미결 플랜 대조 때 리포트 344 를
보지 않고 유효로 판정해 일감에 넣었던 것을 조사 단계에서 바로잡았다. 둘째(파싱 분리·ValueError)는 #1260 `0c14a3f` 로
이미 해소. 남은 셋째만 고쳤다.

## 재현 (main 4263d56)

`_clean_path` 직접 호출 — 거절돼야 할 11개 중 7개 통과: 개행·CR·NUL·선행 따옴표·`.`·`./`(→`.`)·`pkg/.git/config`.
이 값들은 `git update-index --index-info` 줄 입력을 깨거나 ValueError 대신 git 실패(HealthError)로 이어진다.

## 고친 것

- T1 `f84759d` (Fixes-Review: R874-1, R877-3) — 빈 값·절대·..·경로 어디든 .git·부분 없음·개행·CR·NUL·선행 따옴표를
  ValueError 로 거절. 정상 경로·./ 접두 제거는 그대로. 라우트는 이미 ValueError 를 200 + ok:false 생략 한 줄로 바꾸므로
  응답 형태 불변.
- T2 `ae66f06` — test_base_missing_and_bad_paths 에 일곱 값과 정상 경로 단언. 고치기 전 코드에서 7건 실패.

## 검사

- test_health_delta OK · master.sweep 279파일 14978/14978 · unittest 903/903 · 실패 0 · 공식 통합 검사 rc 0

## 남는 것

- 비범위: R874-2·R877-4(ls-files glob — `:(literal)` pathspec) · R877-5·6(routes_fixes 응답).

최종 결과는 Redmine #1294 마감 노트.
