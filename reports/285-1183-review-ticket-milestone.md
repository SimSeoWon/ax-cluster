# 285 — #1183 리뷰 대응 일감은 고른 마일스톤 없이 생기지 않는다

- 일감: #1183 (마일스톤 9 - 버그/개선) · 분류 버그 · 전략 「기존 구조 유지」(사용자 2026-12-06 「1」)
- 계기: #1182·#1179 가 마일스톤 없이 생겼다. 사용자 지적 — 묻지 않은 것은 스킬 쪽이고, 세션 메모리는 `.33` 등 배달처에 닿지 않는다. 그래서 **코드가 거절**하고 **스킬이 묻는다.**

## 무엇을 바꿨나

| 자리 | 변경 |
|---|---|
| `master/context_synth/review_tickets.py` | `create_review_tickets(..., milestone, versions)` · 미리보기에 `milestones`(그 Redmine 프로젝트 열린 버전)·`milestone_recommended`(이름에 「버그」, 없으면 빈 값) · 생성은 milestone 없음/열린 버전 아님/조회 실패 → 쓰기 0 거절 · 통과 시 `create(..., fixed_version=milestone)` |
| `master/task_queue/server.py` | `FixReviewTicketsReq.milestone` → 코어 · 요청 로그에 마일스톤 |
| `client/runtime/client_mcp.py` | `create_review_tickets` 에 `milestone` · confirm true 인데 비었으면 요청 없이 거절 · 설명에 「생성 전에 사용자에게 묻는다」 |
| `master/client/skills/ax-fix/SKILL.md` | ④ 「일감으로」 — 미리보기와 함께 마일스톤을 묻고(추천 1번) 고른 값을 싣는다 |

## 검사

- test_review_tickets 9/9 — 신규 `test_milestone_required_and_passed`(빈 값·공백·닫힌 버전·없는 버전·빈 목록·조회 예외 → create 0·색인 불변 / 통과 → fixed_version)
- test_fixes_surface 210/210 · test_client_mcp 401/401 · test_tagging 310/310 · test_skill_conventions 55/55
- master.sweep 265파일 · 13914/13914 · unittest 756/756 · 실패 0
- 도중 실패 1건: 기존 검사가 create kwargs 를 `{project}` 로만 기대 — 이번 변경 안이라 판정 resume, 기대값 갱신

## 남은 것

- 재기동 뒤 실물 미리보기(쓰기 없음)에서 추천 확인 · 배달 check — 마감 뒤 wrapup
- 세션 메모리 `review_ticket_milestone_ask_first` 삭제(코드가 강제하므로)

최종 결과는 Redmine 마감 노트에 있다.
