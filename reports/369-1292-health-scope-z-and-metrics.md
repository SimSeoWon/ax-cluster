# 369 — #1292 건강도 범위(-z·교집합)와 수치(중첩·중복) 정정

일감: #1292 (주간 플랜 P18 · 원 리뷰 R610-4·5·7·8) · 분류: 버그 · 2026-12-19

## 무엇이 틀렸나 (재현, main e053753)

test_health_check 의 Base 대역(임시 git 저장소)으로 네 경우를 쟀다 — 모두 실패(rc 1).

| 항목 | 자리 | 관측 |
|---|---|---|
| R610-4 | health_check.resolve_scope | -z 없이 파싱해 `pkg/한글.py` 가 따옴표·이스케이프 이름이 되어 대상 `[]` |
| R610-5 | health_check.resolve_scope | --base 가 있으면 --paths 를 조용히 무시 — `pkg/a.py` 지정에 `[a, b]` |
| R610-7 | health_metrics._complexity | ast.walk 가 중첩 정의를 continue 해도 자손을 돌아 안쪽 10분기가 바깥 11 로 합산 |
| R610-8 | health_metrics.duplicates | 같은 창 k곳마다 k-1 목록(O(k²)) — 600곳에 최대 메모리 102.5MB |

## 고친 것

- T1 `df5c0ce` (Fixes-Review: R610-4, R610-5) — diff --name-status·ls-tree 를 `-z` 로 받아 NUL 로 나눈다.
  --base 와 --paths 를 함께 주면 `git diff … -- <paths>` 교집합이고 라벨에 지정 경로를 덧붙인다.
- T2 `06345cf` (Fixes-Review: R610-7, R610-8) — `_own_nodes` 가 중첩 함수·클래스·람다 안으로 내려가지 않는다.
  duplicates 는 위치마다 다른 위치를 최대 3곳만 모은다(보고는 원래도 [:3]) — 600곳 최대 메모리 1.2MB.
- T3 `61612d3` — `Review610Tests` 네 경우. 고치기 전 코드로 되돌려 돌리면 네 건 모두 FAIL.

#1280 모듈 경계(범위=health_check, 수치=health_metrics)를 지켰고 재노출은 되살리지 않았다(#1285).

## 검사

- test_health_check 67 OK · test_health_delta·experiment·page rc 0
- master.sweep 279파일 · 14978/14978 · unittest 903/903 · 실패 0
- 공식 통합 검사 rc 0

## 파급과 남는 것

- 중첩 함수가 있는 파일은 복잡도 수치가 낮아질 수 있다. 증감(health_delta)은 기준·끝을 같은 함수로 재므로 일관된다.
  저장된 과거 진단은 다시 계산하지 않았다(비범위).
- 상주 ax-projects 는 마감 때 신선도 판정으로 재기동, ax-batch 는 oneshot 이라 다음 실행부터 새 코드다.
- 비범위: R610-6·9·10·12·13.

최종 결과는 Redmine #1292 마감 노트.
