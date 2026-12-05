# 268 — #1129 확정 H 경고가 에이전트에게 보이는 길 판정과 성공 기준

웨이파인더 Root #1117 의 골 쪽 프리필 P1(#1129). 분류는 검증이라 코드를 바꾸지 않았다. 기준 리비전 `bfb21ea`, 작업 위치 `.ax-issues/1129`. RAG `705296ffcb3c48daa83949b6e9e972a5`·`0abdd9bfa7934eee8048d6909207d7f8` 결과를 현행 소스와 대조했다.

## 판정 기준 (측정 전에 확정 — 스펙)

- S1 길마다 확정 H 대상을 다룰 때 에이전트가 받는 글에 H 번호·이유·모방 금지 문구가 있으면 통과. 의심(open)·오판은 실리지 않아야 한다.
- S2 검색은 경고 유무와 무관하게 히트 ID·순서·점수·발췌가 같다(리포트 250).
- S3 길마다 판정(보임/안 보임/닿지 않음)과 근거 줄.

## 측정

임시 트윈(TemporaryDirectory, `master/test_health_check.py` 의 `FakeRegistry`·`Calls` 재사용)에 파일 셋을 검사해 H1 확정 · H2 오판 · H3 의심을 기록하고, 각 길의 출력을 받았다. 상용 LLM 0(가짜 호출기), 운영 쓰기 0. 스크립트는 아래 부록, 실행 rc 0.

## 판정표

| 길 | 에이전트가 받는 글 | 판정 | 근거 |
|---|---|---|---|
| A1 검색 — 마스터 입구 `ax-projects:search_context_tool` | `hits` = `Hit.to_dict`(file_id·source·rrf_score·similarity·meta·excerpt) | 안 보임 | `master/projects/mcp_server.py:625-646` · `master/context_search/search.py:59-67` — 진단 저장소를 읽는 코드 0 |
| A2 검색 — `.33`·워커 입구 `ax-client:search_context` | 8103 `POST /api/v1/search/combined` → `routes._api_search` 의 `results`(`_search_row`) | 안 보임 | `client/runtime/client_mcp.py:1199-1218` · `master/webui/app.py` 검색 분기 · `master/webui/routes.py:637-656` |
| B 플랜 제안 `plan_propose` diagnostics | H1: `state: 확정` · `say: "H1 pkg/a.py 의 코드베이스가 망가졌다 [0.8]"` · `detail`(이유) | 부분 — 번호·이유는 보이나 모방 금지 문구 없음. 의심 H3 도 보인다(`say: "… 의심 [0.8]"`). 오판 H2 는 숨김 | 실측 출력 · `master/health_check.py:664-728,742` |
| C1 워커 지시문 — lane 모드 | `lanes.build_prompt` = 지시문 + 골조 본문 | 닿지 않음 | 실측: 프롬프트에 `H1`·확정·health·모방 0건 · `master/work/lanes.py:93-158` |
| C2 워커 지시문 — 지휘자 모드 웨이파인더 티켓 | `runner.NODE_TICKET_INSTRUCTION` | 닿지 않음 | 실측: 건강도 언급 0 · `master/work/runner.py:66-79` |

S2: 경고(B 판)가 아직 없으므로 A/B 실측은 할 수 없다. 기준선은 비교할 필드 목록(위 A1·A2 의 `Hit.to_dict`·`_search_row`)과 리포트 250 「구현 후 회귀 기준」 3항으로 고정한다 — 실측은 구현 노드의 완료 조건이다.

## 조사 단계 서술의 정정 (이번에 실물로 확인)

1. **워커에 AX MCP 가 없다는 서술은 낡았다.** `runner.py:9` 는 2026-08-09 실측이다. 지금 지휘자 모드 워커는 `ax-client` 도구로 웨이파인더 티켓을 읽고 제출한다(`runner.py:66`). 따라서 A2 에 경고가 붙으면 지휘자 모드 워커가 검색할 때 닿을 수 있다. lane 모드는 여전히 프롬프트만 받는다.
2. **`register.py:527` 은 검색이 아니다.** `search_log.search_context` 는 등재 준비 중 일어나는 검색에 출처를 다는 로그 추적 컨텍스트다. 별도 길로 셀 대상이 아니다.
3. **검색 응답 직렬화는 두 벌이다** — A1(`mcp_server._search_context`)과 A2(`routes._api_search`). 둘 다 `ContextSearch.search` 를 쓰지만 응답 모양이 다르다. 경고를 한 곳에만 붙이면 `.33`·워커가 못 본다.

## 성공 기준 (목적지 「경고로 보인다」를 판정하는 문장)

- 검색: A1·A2 둘 다, 히트 파일에 확정 H 가 있으면 히트 밖 별도 필드에 H 번호·이유·모방 금지 문구가 실리고, 의심·오판은 실리지 않으며, 리포트 250 회귀 기준(히트 ID·순서·점수·발췌 불변)을 통과한다.
- 플랜 제안: 확정 H 의 `say` 에 모방 금지 문구가 있다. 의심 표시는 전략 질문(#1107)이 쓰므로 유지 여부를 사람이 정한다.
- 워커 지시문: 파견 대상 파일에 확정 H 가 있으면 lane 프롬프트와 지휘자 티켓 지시문에 H 번호·이유·모방 금지 문구가 실린다.
- 확인 방법: 이 리포트의 임시 트윈 방식(H 확정·의심·오판 각 하나)으로 길마다 출력을 받아 문자열 대조.

## 후속 노드 후보 (#1117 — 등록은 제안·동의 뒤)

1. 검색 두 입구(A1·A2)에 확정 H 경고 필드 — 리포트 250 경계와 회귀 기준을 완료 조건으로.
2. 플랜 제안 확정 문구에 모방 금지 추가, 의심 노출 유지 여부 결정.
3. 워커 지시문(lane·지휘자 티켓)에 대상 파일의 확정 H 주입 — #1117 항목 8(C0 전략 전달)과 합칠지 결정.

## 측정 전후 대조

| 값 | 전 | 후 |
|---|---|---|
| 운영 `AXCluster/diagnostics.db` sha256 | `79cc9d3e…0a87` | 같음 |
| 행 수 runs/attempts/targets | 7/22/30 | 같음 |
| Redmine 최신 이슈 | #1129 | #1129 |
| 큐 work 수 | 32 | 32 |

## 한계

- #1116 이 검색 경고를 비범위로 둔 사유는 기록에서 찾지 못했다(스펙 비범위 한 줄뿐).
- 경고의 효과(에이전트가 실제로 모방을 피하는지)는 범위 밖이다.

## 부록 — 측정 스크립트 요지

```text
임시 트윈 pkg/a.py·b.py·c.py 커밋 → hc.run(only=각 파일, 가짜 호출기 점수 0.8)
→ set_state(H1, accepted) · set_state(H2, dismissed) · H3 그대로(open)
→ hc.preflight(paths, [a,b,c]) · hc.suspects(paths)
→ lanes.build_prompt({pkg/a.py: 본문}) 에서 "H1"·"확정"·"health"·"모방" 검색
→ runner.NODE_TICKET_INSTRUCTION 에서 health·건강 검색
```

최종 결과는 Redmine 마감 노트.
