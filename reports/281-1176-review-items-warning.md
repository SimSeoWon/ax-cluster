# 281 — #1176 트레일러 누락 경고 (Review-Items)

일감: [#1176](http://192.168.0.57:8080/issues/1176) · 웨이파인더 Root #1170 노드(P2 → #1176) · 2026-12-06 · Claude

## 왜

일감이 고치기로 한 리뷰 지적(R 항목)이 커밋 트레일러(`Fixes-Review`)에서 빠지면 그 항목은 open 으로 남고 아무도 모른다.
#1170 리뷰 대응 흐름의 E4(트레일러 마감)에 붙는 경고다 — P1 #1172 노드 후보, P2 #1173 판정 「review_fixes 맞음 — 더하기만」.

## 결정 (사용자 2026-12-06)

- 기존 기능 수정 · 일감 본문의 줄 머리 `Review-Items: R12-3, R12-4` 한 줄만 읽는다(트레일러와 같은 문법) — #1169 의
  「트레일러 줄 밖 R 번호는 추론하지 않는다」 원칙 유지.
- 경고만 — 마감 노트 한 줄. 마감·applied 적용·응답 `ok`·`problems` 를 바꾸지 않는다. 트레일러에만 있는 항목은 알리지 않는다.
- 마스터·`.33` 마감 둘 다. 전략: 기존 구조 유지(H6·H7 의심은 따라 쓰지도 고치지도 않음) · 재검사 생략.

## 한 것

| 태스크 | 커밋 | 검사 |
|---|---|---|
| T1 `review_fixes.parse_review_items`·`missing_line` (순수) | `6a13261` | test_review_fixes 28/28 |
| T2 `issue_infra.body_reader` · `finish_record`/`_run_fixes` `body_get` · 호출자 둘 | `26fad6a` | test_issue_infra 150/150(실제 bare 저장소 .33 경로) · test_issue_flow 221/221(마스터 경로) |
| T3 ax-plan 3-1절 · ax-fix 안내 · 이 리포트 | (이 커밋) | test_skill_conventions 55/55 · master.sweep 263파일 13832/13832 · unittest 744/744 · 실패 0 |

- 대역 실행(getter 없음)은 대조를 건너뛴다 — 기존 검사 기대값 불변.
- 본문을 못 읽으면 「[주의] 본문을 못 읽어 Review-Items 대조를 하지 못했다」 한 줄(마감은 그대로).
- `test_issue_flow` 실행 중 「이벤트 기록 실패 … TypeError」 한 줄은 이 변경 전 main 에서도 같은 1건 — 이번 범위 밖.

## 남은 것

- `Review-Items` 줄을 쓰는 쪽은 Root #1170 P1(R → Redmine 일감 생성, 안개 F3 뒤).
- 첫 운영 확인은 Review-Items 가 실린 첫 일감의 마감.

최종 결과는 Redmine #1176 마감 노트.
