# 351 — #1271 리뷰 게시판 심각도를 미결 기준으로 — 상태별 심각도 집계

- 일감: #1271 (버그) · 시작 리비전 `9fad80c` · 작업 위치 `.ax-issues/1271`
- 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 문제

목록 요약 심각도(`severity`)가 항목 결정 상태와 무관하게 문서 전체를 셌다(`fix_index._summary`).
「미결만」 목록의 심각도 합에 결론 난 지적이 섞였다 — 2026-12-16 「높음 12건」 중 열린 것 2건.
운영 실측(2026-12-18): open_only 리뷰 170건 high 합 11 = applied 6·dismissed 5, 실제 미결 high 0.

재현(`9fad80c`, 임시 색인 `repro_1271.py`): low·high 두 항목 리뷰에서 high applied → 요약 severity {high:1, low:1} · 실제 미결 high 0 · 상태별 집계 없음.

## 2. 결정 (인터뷰)

- 기존 `severity`(전체)는 그대로 — 리뷰 생성 노트(review_runner·issue_progress)가 그 리뷰의 전체 지적 수로 쓴다.
- 상태별 집계 `severity_by_state` 를 더하고, 표시 표면은 미결(open+stale, #1270 정의) 합을 쓴다.
- 전략 C0 기존 구조 유지 · 상세 검사 생략(사용자).

## 3. 구현

| 자리 | 변경 |
|---|---|
| `master/context_synth/fix_index.py` `_summary` | 리뷰 요약·상세에 `severity_by_state`(결정 상태별 high/mid/low) |
| `master/webui/fixes_page.py` | 목록 high/mid/low 칸 = 미결 수 · 칸 제목 「전체 N」 · 머리칸 「미결 high」 · 상세 상단 「높음 N (미결 M)」 · 옛 응답은 전체 수 |
| `client/runtime/fix_flow.py` | `list` 가 전체 옆에 「미결 {…}」 |
| `master/client/skills/ax-fix/SKILL.md` | ① 심각도는 미결 합으로 센다 · 「높음 N건」 보고도 미결 합 |

8101 GET /fixes·`list_fixes` 는 필드가 그대로 실린다(스키마 변경 없음).

## 4. 검사

- test_fix_index 90/90(고치기 전 88/90) · test_fixes_surface 275/275(신규 3건 고치기 전 실패) · test_skill_conventions 56/56
- 전수 `master.sweep` 277파일 14860/14860 · unittest 883/883 · 실패 0 / 공식 통합 단독 rc 0
- 고친 뒤 재현: severity_by_state open {low:1}·applied {high:1} → 미결 high 0.

## 5. 남은 것

- C4 실측(마감 뒤): 재기동·배달·MCP 재연결 뒤 `list_fixes(open_only=true)` 리뷰의 미결 high 합 = 항목별 실측 · 8103 목록 칸이 미결 수.
