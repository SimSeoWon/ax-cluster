# 350 — #1270 stale 리뷰 항목을 「대조 대기」로 — 미결 집계·필터·게시판·대조 절

- 일감: #1270 (버그) · 시작 리비전 `8f536c3` · 작업 위치 `.ax-issues/1270`
- 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 문제

자동 리뷰 대응 장부의 stale(「지금 main 에 해당 없음」)은 결론이 아닌데(사용자 2026-12-18) 코드는 닫힘으로 다뤘다.
「미결만」 필터는 open 만 셌고(`fix_index.py:459`), 게시판은 stale 을 기각처럼 취소선으로 그리고 미결 수에서 뺐으며,
stale 만 고르는 필터가 없어 대조할 목록을 낼 수 없었다. 2026-12-16 보고는 stale 을 「처리됨」으로 셌다.

재현(`8f536c3`, 임시 색인): 항목 전부 stale 인 리뷰 — states {'stale': 2} · open_only 결과 [] · stale 필터 없음 · 취소선.

## 2. 결정 (인터뷰)

- stale 은 결론 아님 — 대조 경로를 둔다(사용자).
- 완료 판정은 막지 않는다. `issue_review_status` 는 #889 이후 운영 호출자가 0 이라 손대지 않고,
  「대조 대기 N」은 게시판 상단 통계로(사용자).
- 남은 stale 12건 처리는 이 일감 밖 — 새 경로로 따로.

## 3. 구현

| 자리 | 변경 |
|---|---|
| `master/context_synth/fix_index.py` `filter_docs` | open_only: 리뷰는 open·stale 을 미결로(플랜·건강도는 open 만) · `stale_only`(리뷰만) |
| `master/task_queue/routes_fixes.py` GET /fixes | `stale_only` 쿼리 |
| `client/runtime/client_mcp.py` | `list_fixes` `stale_only`(불리언, 아니면 거절) · 스키마·설명 |
| `client/runtime/fix_flow.py` | `list --stale-only` |
| `master/webui/fixes_page.py` | stale 칩 취소선 제거(점선·경고색) · 라벨 「대조 대기」 · 상단 통계 「대조 대기」(리뷰 stale 수) |
| `master/client/skills/ax-fix/SKILL.md` | 필터 표 · 새 절 「stale 대조」(목록 → main 대조 → applied+commit / dismissed+사유, #1269 관문) |

전략 C0: 기존 구조 유지(client_mcp H3 의심 0.75·fix_index 정적 13.33 — 고친 함수 한 곳씩, 상세 검사 생략 · 사용자 결정).

## 4. 검사

- test_fix_index 85/85(고치기 전 82/85) · test_fixes_surface 270/270(고치기 전 신규 실패 4+3+1) · test_client_mcp 432/432 · test_skill_conventions 56/56
- 전수 `master.sweep` 277파일 14850/14850 · unittest 883/883 · 실패 0 / 공식 통합 단독 Ran 276 OK
- 고친 뒤 재현: open_only ['R1'] · stale_only ['R1'] · 취소선 없음 · 라벨 「대조 대기」.

## 5. 남은 것

- C4 실측(마감 뒤): 재기동·배달·MCP 재연결 뒤 `list_fixes(stale_only=true)` 가 남은 stale 12건 문서를 내고 8103 /reviews 에 「대조 대기 12」.
- 남은 stale 12건 대조는 ax-fix 「stale 대조」 절로 따로.
