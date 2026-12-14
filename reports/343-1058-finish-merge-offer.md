# 343 — #1058 마감 base 거절에 겹침 계산·머지 커밋 안, 승인 뒤 merge_main

- 일감: [#1058](http://192.168.0.57:8080/issues/1058) (마일스톤 9 - 버그/개선) · 분류: 기존 기능 수정
- 날짜: 2026-12-14 · 작성 계열: claude

## 무엇이 문제였나

일감 잠금 중 main 에 다른 커밋이 들어오면 `issue_finish` 가 base 단계에서 「fast-forward 불가, rebase·머지는 사람이 정한다」로
거절했다. 미리보기도 같은 자리에서 거절해 판단 재료가 없었고, 같은 거절을 손 머지로 네 번 풀었다
(9acea56 #1050 · e531c91 #964 · f321141 #906 · b16de06 #1107). #879(2026-11-03)가 막으려던 것은 강제 push·이력 재작성이고
머지 커밋 금지는 없었다.

## 사용자 결정

- 분류 기존 기능 수정 · 후보 1(겹침 계산·머지 안)만, 후보 2(잠금 중 main 직접 커밋 경로)는 범위 밖.
- 머지는 별도 호출 `merge_main=True` — 머지 → 검사 → 미리보기 → confirm(머지와 push 분리).
- 전략 국소 개선(건강도 의심 H6 `finish` 230줄·분기 63 / H4 mcp_server 혼재 — 확정 아님) · 상세 건강도 검사 생략.

## 바꾼 것

- T1 `de39ac4` — `_incoming`(들어온 커밋·파일·겹침, 읽기만) · `_behind_refusal`: 겹치면 거절 + 목록, 겹치지 않으면 `merge_offer`.
  미리보기·승인 모두 쓰기 0.
- T2 `f457d47` — `_merge_main`: 일감 작업 트리에 `origin/main` 머지 커밋만(push 0). 겹침이면 거절, 머지 실패면
  `merge --abort` 후 거절, confirm 동반·ff 가능이면 거절. MCP `issue_finish_tool(merge_main)` · ax-plan 스킬 절차 세 줄.
- 머지 뒤 범위는 `merge-base(main, 브랜치)` = origin/main 끝부터라 들어온 커밋은 일감 범위(리뷰 추적 해시)에 들지 않고 머지 커밋 1개만 더해진다.

## 검사

test_issue_flow 269/269(새 검사 2묶음 — 겹침 유무 × 미리보기/승인, merge_main 전 경로) · test_skill_conventions 56/56 ·
전수 SWEEP 275파일 14658/14658 · unittest 839/839 · 실패 0 · 공식 통합 단독 rc 0.

## 함정

- 로컬 main ≠ origin/main 거절이 조상 검사보다 먼저다 — 다른 클론에서 push 된 경우는 여전히 「동기화는 사람이 정한다」로 멈춘다.
  #1050 처럼 운영 체크아웃 main 에서 직접 커밋·push 한 경우에만 이 안이 나온다(검사는 로컬 main 을 원격 끝으로 맞춰 재현).
- 겹침이 없으면 텍스트 충돌도 없으므로 충돌·abort 경로는 겹침 판정을 대역으로 비켜 검사했다.
- test_issue_flow 의 「이벤트 기록 실패 … JSON serializable」 경고 1줄은 운영 main 에서도 같다(이번 변경과 무관).

최종 결과는 Redmine 마감 노트가 정본이다.
