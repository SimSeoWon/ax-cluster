# 271 — #1132 플랜 제안 진단에 확정 H 모방 금지 문구·의심 구분

웨이파인더 Root #1117 의 작업 노드(#1130 판정표 ② 틀림의 수정). 분류는 기존 기능 수정, 재검사 없음(대상 의심 0).

## 바뀐 것

- `master/health_check.py` `PLAN_NOTE` · `preflight` — 진단 지적마다 `note`: 확정 = `SEARCH_WARNING_NOTE`(「확정 오염 코드 — 패턴을 따라 쓰지 말 것」, #1131 과 같은 문구) · 의심 = 「모델의 예측 — 확정 아님, 확정은 사람만」. 오판 숨김·수정 완료 제외는 그대로. 공유 `say`(웹 건강도 화면·health_get·suspects)는 바꾸지 않았다.
- `master/plan_proposal.py` — `strategy_ask` 각 항목을 「say — note」로 잇는다. 전략 비교 키(`suspected`)는 say 그대로 두어, 이미 고른 전략이 note 때문에 다시 묻히지 않는다.

## 검증 (LLM 0 · 운영 쓰기 0)

- `test_health_check` `test_notes_by_state` — 임시 트윈에서 확정·오판·의심·수정 완료 각 하나: 확정·의심만 남고 각 note, say 불변.
- `test_plan_proposal` `test_strategy_ask_carries_notes_1132` — strategy_ask 문구 · 같은 의심 재질문 없음 · 전략 있으면 등록. 71/71.
- 회귀: test_wayfinder 392/392 · test_client_mcp 401/401 · test_mcp_servers 통과 · sweep 262파일 13700/13700 · unittest 736/736 · 실패 0.

## 한계

- 운영 `plan_propose` 실측은 일감 노트를 쓰므로 범위 밖 — 다음 플랜 제안에서 그대로 보인다.
- 웹 「코드 건강도」 화면 문구는 이번에 바꾸지 않았다(비범위).

최종 결과는 Redmine 마감 노트.
