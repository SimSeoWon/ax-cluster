# 381 — #1322 리뷰 큐 로그 리뷰어 표기 — 대체 뒤 실제 리뷰어

- 일감: #1322 (버그 · 마일스톤 10 - 버그/개선) — #1320 배포 뒤 첫 대체 회차 관측에서 나왔다

## 증상·원인

2026-12-19 16:05 리뷰 큐 회차에서 agy 쿼터 소진 → Codex 대체로 리뷰가 성공했는데, 같은 리뷰 안에서
대체 줄·「Codex 퇴고 저장」 줄은 Codex, review_gen 이 찍는 저장·[fix] 번호 줄은 Antigravity 였다.
review_runner 가 review_gen 에 넘기는 logf 가 대체 전 리뷰어 이름(label)을 고정해 썼고(#920 da43835 부터),
형식 위반 실패 사유 기본값도 'Antigravity 정형 리뷰 형식 위반' 고정이었다.
리뷰 파일 머리(provenance)·사용량 기록(lane codex)·판정은 정상 — 로그·실패 사유 문자열만 틀렸다.

## 고친 것 (353f61b)

커밋 리뷰(777·784)·범위 리뷰(1199·1205) 네 곳이 호출 시점의 실제 리뷰어(auth_fallback 의 used)를 쓴다.

## 측정

- 고치기 전: test_review_runner 218/221 — 대체 3건(커밋 정책·쿼터, 범위) 저장·[fix] 줄 'Antigravity'
- 고친 뒤: 221/221 · 대체 없음 경로 'Antigravity' 보존 · test_scope_plan 101/101 · test_fix_index 90/90
- 전수: SWEEP 280파일 · 15003/15003 통과(형식 A·B) · unittest 1025/1025 · 실패 파일 0개 · 92.1초 · 공식 통합 Ran 279 tests in 84.242s OK

## 남은 것

- 배포 뒤 다음 대체 회차 로그로 실물 확인(C5) — 리뷰 큐 oneshot 이라 다음 회차부터 새 코드

최종 결과는 Redmine 마감 노트.
