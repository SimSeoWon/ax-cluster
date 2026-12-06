# 288 — #1167 건강도 진단 오입력·불일치는 멈추고 원인을 알린다

- 일감: #1167 (마일스톤 9 - 버그/개선) · 분류 버그 · 리뷰 지적 9건(R662-1 · R663-2·3 · R664-2·3 · R665-1 · R667-1 · R671-2 · R672-2)
- 커밋: b3f06ba(T1) · 36c9b48(T2) · 92ab194(T3) — `Fixes-Review:` 트레일러는 각 경로를 고친 커밋에 그 항목만 실었다(합쳐서 9항목)
- 수행: 이 세션 직접(사용자 2026-12-06 「1」) · 건강도 재검사 생략

## 결정 (사용자 2026-12-06)

오입력은 모호한 상태다 — 결과를 임의로 확정하거나 다음 단계로 넘기지 않고 멈추고 원인을 알린다. 경로별 경계:

| 경로 | 오입력 | 멈추는 경계 | 고지 |
|---|---|---|---|
| ①② 플랜 진단 (`plan_proposal`) | 사전 아닌 항목 · 문자열 아닌 say/unit · 문자열/None 아닌 note · 같은 (파일,단위) 중복 | 플랜 제안 거절(쓰기 0) · 진단 **조회 예외**는 종전대로 `diagnostics.error` 로 계속 | 거절 사유에 파일·단위·칸 |
| ③ 검색 경고 (`search_warnings`) | 문자열 아닌·빈 히트(반복자는 목록화해 정상) | 경고 계산 중단 · 검색 본체 계속 | `health_warnings_error` 「입력 불일치: 문자열 아닌 히트 N건」 |
| ④ 세션1 파견 (`session1_conductor`) | 형식 어긋난 확정 H 1건 이상 | 지휘자 미기동 · RESULT: BLOCKED(rc 4) | 런처 로그·결과에 어긋난 수 |
| ⑤ 형제 비교 (`siblings_of`) | 부모 목록이 있는데 parent 빈 값·첫 원소와 다름 | 그 클래스 형제 비교만 중단(다른 클래스 계속) · SQL 에도 `mine.parent != ''` | 건강도 결과 `graph_mismatch` · 보고 「[그래프 불일치]」 |

## 재현 → 고친 뒤 (scratchpad 재현 스크립트, 임시 픽스처)

| | 고치기 전 | 고친 뒤 |
|---|---|---|
| ① note=3 | diag.error 인데 suspected 노트 잔존·strategy_ask 빈 항목 | ProposalError 「a.py U: note 칸이 문자열이 아니다(int)」 |
| ② (a.py,U) 중복 | 질문 중복·suspected 1개 | ProposalError 「중복됐다」 |
| ③ 반복자 / None | 경고 0 + 「TypeError: 저장된 진단을 읽지 못했다」 | 반복자 1건 정상 · None → 「입력 불일치: 문자열 아닌 히트 1건」 |
| ④ 한글 H | 붙인 문장 없음인데 「H 1건 붙였다」 | `health_marks_of` ([], 1) → BLOCKED |
| ⑤ parent "" | 무관한 UOrphanA·UOrphanB 형제 | 형제 {} · 불일치 ['UMine'] |

## 검사

- test_plan_proposal 83/83 · test_plan_tools 107/107 · test_health_check 44/44 · test_runner 493/493
- master.sweep: SWEEP 265파일 · 13935/13935 통과(형식 A·B) · unittest 758/758 · 실패 파일 0개

## 남은 것

- 재기동 판정(ax-task-queue·ax-projects) · 배달(session1_conductor) — 마감 뒤 wrapup

최종 결과는 Redmine 마감 노트에 있다.
