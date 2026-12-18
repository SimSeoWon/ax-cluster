# 363 — #1284 health_set_state_tool 이 수정 완료(applied)를 받는다

일감: Redmine #1284 (마일스톤 9 — 개선·확장) · 2026-12-18 · 기존 기능 수정 · 계기 #1280 마감 뒤 H8 기록

## 왜

#1280 마감 → health_ask → 재검사(H8 0.65→0.35) → 「고침 기록 제안」까지 이어졌는데, 기록 자리에서 `ax-projects:health_set_state_tool` 이
`applied` 를 검증 오류로 거절해 `ax-client:update_fix_status` 로 우회했다. #1282 T3(b6c0a0f)는 ax-plan SKILL 에 바로 이 도구로
applied 를 기록하라고 적어 두었다 — 안내와 코드가 어긋나 있었다.

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| a4b1cce T1 | MCP 래퍼가 `applied` 를 받고 선택 `commit`·`branch` 를 `set_state` 에 넘긴다(빈 값은 넘기지 않아 기존 호출 인자 그대로). 이유·사용자 답 필수 유지 |
| 2138e55 T2 | ax-health §4 · ax-codebase-recovery 3절 · ax-plan 도구 목록·health_ask 안내 |

저장 로직(`health_marks.set_state` — 확정한 H 만 applied)과 8101 `update_fix_status` 경로는 그대로다.

## 함정

- 새 검사를 기존 `#1116` 블록 가운데 넣었더니 그 뒤의 `set_state.call_count == 1` 단언(검토 도구가 상태를 건드리지 않음)이 깨졌다.
  기존 기대값을 고치지 않고 새 검사를 단언 뒤로 옮겼다(실패 장부 rc1 → 판정 resume → rc0).

## 검사

test_mcp_servers 116/116 · test_health_check 62 OK · test_skill_conventions 56/56 · sweep 278파일 14965/14965 · unittest 897/897 · 공식 통합 rc0.

## 남은 것

- C5: 재기동·/mcp 재연결 뒤 실제 도구 스키마에 applied (마감 뒤 실측).

최종 결과는 Redmine #1284 마감 노트.
