# 349 — #1269 리뷰 항목 직접 닫기에 원 일감 코멘트 관문

- 일감: #1269 (버그) · 시작 리비전 `cb5a35f` · 작업 위치 `.ax-issues/1269`
- 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 문제

`update_fix_status` → 8101 `/fixes/{item}/status` → `fix_index.set_status` 는 리뷰 항목(R)을 상태만 바꿔 닫았다.
검사는 dismissed 사유(#883 T3) 하나뿐이어서, 2026-12-16 높음 6건(R766-5·R765-3·R614-2·3·R610-2·3)이 대응 일감 없이
닫혔고 원 일감 #272·#1103 에는 아무것도 남지 않았다.

재현(`cb5a35f`, 임시 색인): applied 커밋 없음·stale 사유 없음·dismissed 사유만 모두 `ok: True` · Redmine 호출 0.

## 2. 결정 (인터뷰)

- 범위: 리뷰 항목을 applied·dismissed·stale 로 닫는 직접 경로 하나. 마감 트레일러(#1169)·일괄 기각(#967)·P·H 항목은 그대로.
- 원 일감: 커밋 리뷰는 마감 추적 라운드의 해시(`round_of_hash_any`), 범위 리뷰는 문서 머리 「일감: #N」, 없으면 라운드 `summary.serial`.
- 원 일감이 없으면(리뷰 문서 919 중 469) 호출자가 `note_issue` 를 준다 — 없으면 거절(사용자 2026-12-18).
- 순서: 코멘트 성공 → 상태 기록. 코멘트 실패면 거절·쓰기 0. 전부 아니면 무.

## 3. 구현

| 자리 | 변경 |
|---|---|
| `master/context_synth/review_close.py` (새) | `handles` · `original_issue` · `close_item`(검증 → 원 일감 → 코멘트 → `FX.set_status`) |
| `master/task_queue/routes_fixes.py` | R 닫기 요청만 `close_item` 으로 · 그 밖의 요청에 `note_issue` 가 오면 거절 |
| `master/task_queue/models.py` | `FixStatusReq.note_issue: StrictInt \| None` (불리언 422) |
| `client/runtime/client_mcp.py` | `update_fix_status` 에 `note_issue`(양의 정수, 불리언 거절) · 스키마·설명 |
| `client/runtime/fix_flow.py` | `status --note-issue` |
| `master/client/skills/ax-fix/SKILL.md` | ⑥ 기록에 #1269 단락 — 원 일감 못 찾으면 번호를 사용자에게 묻는다 |

전략 C0: 기존 구조 유지(client_mcp H3 의심 0.75 — 인자·스키마 한 곳만 고침, 상세 검사 생략 · 사용자 결정).

## 4. 검사

- `test_review_close` 8/8 (모듈 없을 때 8 실패) · `test_fixes_surface` 259/259 (⑫ 실물 앱 5건·⑥ fix_flow 2건) ·
  `test_client_mcp` 432/432 (고치기 전 426/432) · `test_skill_conventions` 56/56
- 전수 `master.sweep` 277파일 14834/14834 · unittest 883/883 · 실패 0 / 공식 통합 단독 Ran 276 OK
- [주의] 전수와 통합을 **동시에** 돌린 두 번은 통합에서 `test_residency`·`test_runner` 가 「0 checks exit 1」로 떨어졌다.
  단독 재실행은 둘 다 통과 — 부하 경합으로 보며 이번 변경과 무관하다(원인 미조사).
- 고친 뒤 재현: applied 근거 없음·원 일감 없음 거절 · 상태 {} · Redmine 호출 0.
- 실데이터 읽기: `original_issue` R765→#272 · R766→#272 · R610→#1103 · R614→#1103 (관측과 일치).

## 5. 남은 것

- C4 실측(마감 뒤): ax-task-queue 재기동·배달·세션 MCP 재연결 뒤, 원 일감 없는 항목을 `note_issue` 없이 닫으면 거절·쓰기 0.
