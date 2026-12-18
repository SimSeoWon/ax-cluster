# 359 — #1281 건강도 H 번호도 대응 일감에 연결한다

일감: Redmine #1281 (마일스톤 9 — 개선·확장) · 2026-12-18 · 기존 기능 수정 · 전략 국소 개선(사용자)

## 왜

#1279 흐름 회고에서 나온 첫째 개선. `create_review_tickets` 가 R 형식만 받아 확정 H4·H8 을 일반 일감
#1279·#1280 으로 올렸고, #1279 마감 뒤에도 H4 는 「확정」 그대로였다 — H 와 일감 사이에 기계적 연결이 없었다.

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| e6130f8 T1 | `diagnostic_store.marks` 에 `issue` 열(기존 DB 는 첫 쓰기에서 ALTER TABLE) · `mark()` 가 직전 번호를 이어 받아 이후 상태에도 보존 · `health_check.linkable`(읽기)·`link_issue`(확정 유지, `{ok, reason}` 하나) · 의심 목록·`get` 에 `issue` |
| 84928dc T2 | `create_review_tickets` 가 확정 H 를 받는다 — H 하나에 일감 하나, R·H 묶음(subject), 기존 일감 연결(issue)의 전부 아니면 무에 H 거절도 포함. fix_index 에는 H 를 쓰지 않는다 |
| 1c9eabd T3 | `parse_review_items` 만 H 를 받는다(`Fixes-Review` 는 R 그대로) · 마감 누락 경고에서 H 제외 · 착수 관문이 본문의 확정 H 연결을 건강도 저장소로 대조 |
| 7e09257 T4 | 도구 설명·ax-fix SKILL 「H 번호 검토와 수정」 6번·README |

## 함정 — 파급 측정에서 잡은 것

`Review-Items` 와 `Fixes-Review` 가 같은 정규식(`_ITEM`)을 썼다. 그 정규식만 넓혔으면 트레일러의 H 가 마감에서
자동 적용되는 경로가 열린다 — 그건 #1282(재검사 뒤 사람이 고침 기록) 범위다. 그래서 `Review-Items` 쪽만 H 를 받게 갈랐다.
같은 이유로 마감 누락 경고는 H 를 대조하지 않는다(트레일러로 닫을 수 없으니 매번 경고가 뜬다).

`CREATE TABLE IF NOT EXISTS` 는 기존 DB 에 열을 더하지 않는다 — 운영 `diagnostics.db` 는 첫 쓰기에서 `_ensure_marks` 가 더한다.
읽기는 열이 없어도 `dict(row).get` 으로 그대로 돈다(검사로 확인).

## 국소 개선 — 따라 쓰지 않은 것

확정 H8(health_check.py)의 오류 반환 혼재(예외·health_warnings_error)를 새 함수에 들이지 않았다 — `linkable`·`link_issue` 는
`{ok, reason}` 하나. 경로 정규식은 더하지 않았다. H8 정리는 #1280 몫이다.

## 검증

전수 sweep 278파일 · 14942/14942 · unittest 894/894 · 실패 0 · 공식 통합 rc0. 신규 검사 14건
(LinkIssueTests 3 · HealthTicketsTest 4 · review_fixes 4 · issue_infra 3), 기존 R 흐름 기대값 불변.
실물 읽기: `linkable(AXCluster, H8)` ok · H4 는 「수정 완료」라 거절.

최종 결과는 Redmine 마감 노트.
