# 294 — #1057 진행 중 결정(decision) 질문의 답 기록 도구

일감: [#1057](http://192.168.0.57:8080/issues/1057) (마일스톤 9 - 버그/개선, 분류 버그) · 2026-12-08

## 무엇이 틀렸나

`interview_ask_tool(stage="decision")` 으로 질문은 등록되지만 답을 기록하는 경로가 없었다 — `assess_answer` 는
인터뷰 단계·스펙·플랜 등록에서만 불렸다. 운영 장부 decision 77건 중 answered 0(replaced 55 · open 22, 11-05~12-07).
결정 내용은 Redmine 노트·태스크 전이 노트에 손으로 남겨 왔다. 멈춤 관문 GATED 에 decision 이 없어 누락도 잡히지 않았다.
재현: 임시 장부에서 decision 등록 → 같은 세션 답 「1」 뒤에도 open · stop_check block=False. 운영 #1188 C3 질문도 open.

## 바꾼 것

| 커밋 | 내용 |
|---|---|
| `24cb4f8` | `interview.record_decision` — assess_answer 로 닫기 + `[ax:decision v=1]` 결정 기록 노트 · GATED 에 decision · decision 중 멈춤 지시는 부분 일치 |
| `cab6daf` | 표면 — `ax-projects:interview_answer_tool` · 8101 `POST /api/v1/interview/answer`(MOUNT·필수 태그·요청자 범위) · `ax-client interview_answer` |
| `48be6b1` | 스킬 ax-plan·ax-issue — 「decision 답은 받은 턴에 기록 · 미기록 턴 종료는 Stop 이 막는다」 |
| `3d9d7a6` | `test_mcp_servers` 도구 수 74 → 75 (사용자 결정으로 범위 추가) |

전략: 기존 구조 유지(H3·H4·H5 의심은 이번 변경과 무관, 사용자 선택). 기존 open 22건은 이력으로 둔다(비범위).

마감 전 `0ff5706`(#1189 리서치 커밋) 위로 rebase 했다(사용자 승인) — 해시는 rebase 뒤 값이다.

## 검사

test_interview 63/63 · test_interview_ledger 74/74 · test_client_mcp 409/409 · test_tagging 315/315 · test_auth 93/93 ·
test_skill_conventions 55/55 · test_mcp_servers 102/102 · `master.sweep` 13985/13985 · unittest 784/784 · 실패 0.

## 실패와 결정

첫 전수에서 `test_mcp_servers.py` 의 도구 수 기대값(74)이 새 도구로 1건 실패 — 판정 stop(대상 밖)으로 멈춰 보고했고,
사용자가 「범위에 더해 75종으로」(보기 1)를 골랐다. [주의] 이 결정은 새 도구가 아직 배포 전이라 장부에 기록할 수
없었다 — 이 일감이 고치는 결함 그 자체다. 기록은 태스크 노트와 이 리포트에 남긴다.

## 남은 확인

C2 — 마감·재기동 뒤 실제 경로로 decision 1건을 닫아 장부 answered + Redmine 노트를 확인한다.
마스터 MCP(`ax-projects`)는 세션 stdio 라 새 도구는 재연결 뒤 보인다. 8101 경로는 ax-task-queue 재기동 뒤 바로 쓸 수 있다.

최종 결과는 Redmine 마감 노트.
