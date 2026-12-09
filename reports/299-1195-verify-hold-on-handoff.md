# 299 — #1195 인계 = 점유 · 실측 실패는 같은 일감에 태스크를 더한다

> 일감 [#1195](http://192.168.0.57:8080/issues/1195) · 2026-12-09 · Claude · 분류 버그 · 전략 국소 개선
> 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 무엇이 구멍이었나

#1060 의 「실측 대기」는 마감을 막지 않고 마감 노트에 목록만 남겼다. 마감은 일감을 「완료」로 닫고 잠금을 풀었으며,
그 목록을 다시 읽는 곳이 없었다. 12-09 #1193 C4 실측이 실패한 뒤 새 세션은 묻지 않고 #1194 를 만들었다.

재현(임시 잠금 루트, 고치기 전):

    acquire 1193: True
    release 1193 finish: True
    acquire 1194 after 1193 finish (실측 대기 남음): True

## 2. 바꾼 것 (커밋 7)

| 태스크 | 커밋 | 내용 |
|---|---|---|
| T0 | `4d50e6c` | `test_leftovers` 가 운영 잠금 장부를 읽어 오류 수가 달라지던 것 — `paused=set()` 주입(코드 무변경) |
| T1 | `f8c1f34` | `issue_lock`: 활성과 별도인 `verify`(실측 점유)·`handover`(넘겨받은 실측) 칸. 다른 일감 `acquire` 는 `verify_pending` 거절, 같은 일감은 `reopen` |
| T2 | `6774741` | `issue_infra._release_lock(live=)` — 「실측: 마감 뒤」가 남으면 release 대신 `hold_verify`(마스터·.33 공용 한 곳). 시작 관문·작업중 전이 관문이 거절 |
| T3 | `b22e657` | 체크리스트 「실측 실패」(원인:·태스크: + 사용자 답) → Redmine 「진행」 재개 · 충족이면 점유에서 빼고 0 이면 해제 · 실측 실패는 마감을 막는다 |
| T4 | `07e2823` | 「실측: #N」 은 점유하지 않고 장부에 넘겨받기로 적고, #N 마감 때 원래 일감의 실측 점유로 옮긴다(교착 방지) |
| T5 | `440aeef` | `get_orchestration_tool` `issue.verify` · ax-handoff 제안 ① 맨 앞 |
| T6 | `b760a12` | ax-plan §4 · plan_transition 도구 설명 · 일감 흐름 화면 |

고친 뒤 같은 시나리오(마감 경로 `_release_lock`):

    finish lock step: True ['verify']
    acquire 1194 after 1193 finish (실측 대기 남음): False verify_pending | #1193 실측 대기 중이다(C4 새 세션 실측) — …

## 3. 검사

- 대상: issue_lock 119 · issue_infra 166 · issue_flow 221 · plan_tools 126 · plan_state 30 · plan_checklist 16 ·
  conductor_issue_handoff 7 · leftovers 9 · skill_conventions 55 · issue_flow_page 31 · mcp_servers 102 — 전부 통과.
- 전수(`master.sweep`): 269파일 · 14042/14043 · unittest 806/806 · 실패 1 `test_handoff_size` — 인계서 마감 절 2건.
  원인은 이 일감 시작 전 인계서 커밋 `86a8e37`. 판정 stop → 사용자 결정: 마감 직후 인계서 커밋에서 고친다.

## 4. 결정과 남은 것

- 사용자 결정(12-09): 분류 버그 · 공용 경로 둘 다 · 별도 칸 · 「실측: #N」 비점유+넘겨받기 · T0 포함 · 건강도 검사 생략 ·
  국소 개선 · test_plan_checklist 기대값 수정 · sweep 실패는 인계서 커밋에서.
- 대상 밖이라 안 고친 것: `docs/issue-spec.md` 의 실측 대기 설명(실측 실패 미기재) — 후속 후보.
- [주의] #1195 자신의 마감은 지금 떠 있는 MCP(옛 코드)로 돌므로 실측 점유가 생기지 않는다. 새 동작은 재기동·`/mcp`
  재연결 뒤 마감하는 일감부터다.
