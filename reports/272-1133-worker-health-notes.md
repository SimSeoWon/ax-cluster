# 272 — #1133 워커 지시문에 확정 H 사실 기록 (③) · ⑧ 판정 정정

웨이파인더 #1117 의 작업 노드. #1130 판정표 ③(워커 지시문 건강도 언급 0)을 고치고, ⑧(C0 전략 워커 미전달)의 판정을 바로잡는다.

## 결정

- **⑧ 정정 — 범위 제외.** 노드 티켓 경로는 워커가 `wayfinder_get_node_ticket` 으로 일감 본문 전체를 읽는다. 그 본문의 플랜 체크리스트 `C0`(「전략 … 준수 — how (이유)」)가 곧 전달이다. `register_work` 경로(`distribute.stage_register` · `.33` 골조 등재)는 일감 플랜과 이어지지 않아 넘길 전략 자체가 없다. #1130 의 「틀림」은 `register_work` 만 본 판정이었다.
- **③ 세 표면.** 확정(accepted) H 만 싣고 의심·오판은 싣지 않는다. 자동 경로라 사실형이다(리포트 60 — 명령형은 주입으로 거부된 실측).

| 표면 | 위치 | 싣는 것 |
|---|---|---|
| lane 프롬프트 | `lanes.build_prompt(note)` ← `infer._health_note` | 한글 사실 블록 — H 번호·파일·이유 |
| 지휘자 지시문 | `runner.worker_command` · Windows 는 `job.json` 의 `health_marks`(데이터) → 런처 `session1_conductor.instruction` | ASCII 사실문 — 파일·H 번호(명령줄 제약으로 이유 없음) |
| 노드 티켓 GET | `task_queue/server.node_ticket_get_ep` ← `health_check.ticket_warnings` | `health_warnings` — 플랜 대상 칸의 파일 기준 |

- 조립은 `health_check` 에 모았다(`dispatch_warnings`·`lane_note`·`health_marks`·`plan_target_files`·`ticket_warnings`). 표면은 호출과 붙이기만 한다 — C0 「국소 개선」(H5 `server.py` 1493줄 함수에 로직을 더하지 않음).
- 확정이 없으면 세 표면 모두 종전 글자 그대로다. Windows `job.json` 도 키를 싣지 않아 옛 job 과 같은 모양이다.
- 조회 실패는 파견·응답을 막지 않는다 — 경고만 빠지고 `[dispatch]` 로그(티켓은 `health_warnings_error`)가 남는다.
- 노드 티켓의 명령줄 지시문(`NODE_TICKET_INSTRUCTION`)에는 붙이지 않는다 — 티켓 응답으로 간다.

## 검증

- test_health_check 38/38 · test_lanes 49/49 · test_infer 340/340 · test_runner 488/488 · test_tagging 308/308 · test_client_bundle 673/673 · test_residency 204/204 · test_orchestration_control OK
- 런처·마스터 같은 글자 검사(`test_health_note_1133`) · 비ASCII 경로 제외 · 노드 지시문 미부착
- sweep 262파일 13721/13721 · unittest 738/738 · 실패 0
- 운영 쓰기 0 · 상용 LLM 0(대역 트윈·패치로만 확인)

## 남은 것

- 실물: 확정 H 가 걸린 파일로 실제 파견을 돌린 적은 없다 — 지금 운영 진단에 확정이 있는 대상이 파견될 때 `[dispatch] 확정 H` 로그로 보인다.
- 지휘자 모드 워커가 H 번호의 이유를 조회할 ax-client 도구는 없다(비범위).

최종 결과는 Redmine #1133 마감 노트.
