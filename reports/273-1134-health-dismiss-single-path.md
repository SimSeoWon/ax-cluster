# 273 — #1134 오판 기록 한 경로로 (⑦)

웨이파인더 #1117 의 작업 노드. #1130 판정표 ⑦(오판 쓰기 두 경로)을 고친다.

## 결정

- 쓰기는 `marks`(H 번호 상태) 하나다. `health_check.dismiss(finding_id)` 는 지적을 찾은 뒤 `set_state(H 번호, "dismissed", note=reason, by=user_answer)` 를 부르는 얇은 포장이 됐다.
- `dismissals` 표의 정의·쓰기(`diagnostic_store.dismiss`)·읽기(`dismissals`, `suspects` 의 오판 판정)를 지웠다. 옛 기록 호환 읽기는 두지 않는다 — 운영 진단 DB 두 곳(AXCluster·ModularStage)에 `dismissals`·`marks` 표가 없었다(오판·확정 기록 0건 실측).
- MCP `health_dismiss_tool` 은 이름·인자를 유지한다. 응답은 path·unit·line·detail 에 `id`(H 번호)를 더했다. `set_state` 가 거절하면 그 사유를 `HealthError` 로 돌려준다.
- 코드가 바뀌면 오판이 풀려 다시 보이는 규칙은 `marks` 의 기존 판정(`unchanged`) 그대로다.
- C0 국소 개선(H4 `mcp_server.py` 의심) — mcp_server 는 도구 설명 문자열만 고쳤다.

## 검증

- test_health_check 38/38 — `dismiss` 뒤 `marks` 에 dismissed · `get` 상태 「오판」 · `dismissals` 표 없음 · `set_state(open)` 로 되돌리면 다시 보이고 `dismiss` 로 다시 오판 → 상태 하나
- test_diagnostic_store 7/7 · test_mcp_servers 101/101
- sweep 262파일 13721/13721 · unittest 738/738 · 실패 0
- 운영 쓰기 0 · 상용 LLM 0

최종 결과는 Redmine #1134 마감 노트.
