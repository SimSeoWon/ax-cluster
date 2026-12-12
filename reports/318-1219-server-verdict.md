# 318 — task_queue server.py 현재 상태 판정표 (#1219)

## 범위와 승인

- 웨이파인더 Root #1217 의 바닥 쪽 프리필 P2 → #1219. 사용자 「1」(P2 단독 진행) · 분류 검증 · 조사(8행)·명세·파급·스펙·플랜 T1~T4/C1~C5 모두 추천 승인 · 안개 걷기 「1」(둘 다).
- 기준은 #1218(리포트 317)이 확정한 결정표 D1~D6. 결정과 같으면 맞음 · 다르면 틀림 · 결정이 없으면 모름. 코드 무변경.

## 판정표

| 대상 | 판정 | 근거 |
|---|---|---|
| ① 라우트 묶음 경계 — server.py _run_http_server 197~1785 한 함수에 라우트 90(D1 모듈 7개 기준) | 틀림 | `rag:6f9b607e863246cf8c92eb28f4970e06` |
| ② 공유 상태 전달 — 라우트가 클로저 root·idx 를 직접 씀, 컨텍스트 객체 없음(D3 ServerContext 기준) | 틀림 | `rag:1e2b1f7299d1498793d458e210360077` |
| ③ 헬퍼 13개 — 함수 안 클로저로 정의(_paths_for·_stamp_gate←idx, _issue_*·_plan_call←_mount_gate·root), 별도 모듈 없음(D3 gates 모듈 기준) | 틀림 | `rag:a13fd04ab4094ca7aba909f4bb862b92` |
| ④ _mount_gate — 호출 17곳은 한 줄 형태(D4 일치)이나 판정 결과를 함수 속성 .last 에 쓰고(1263·1266) getattr 로 5곳이 읽음(534·1038·1083·1166·1183), 반환값 아님 | 틀림 | `rag:9cd5bcf6b3944385b42754c9857c4683` |
| ⑤ CLI 복제 — _cli_reset(1813)·_cli_reverify(1835) 가 「HTTP 시도→실패면 직접 TaskIndex」 같은 흐름을 각각 가짐(D5 기준) | 틀림 | `rag:bf68bf20f5c441ebb0e0a336e9fe3487` |
| ⑥ 검사 결합 — TestClient 하네스 5 는 시그니처 유지로 보존되나 소스 문자열 검사 3(test_work_mode_patch·test_redmine_completion_gate·test_history_terminal)이 inspect.getsource(_run_http_server) 에 묶임(D6 기준) | 틀림 | `rag:5bca64bbb860450da66418ec9afd9b0b` |
| ⑦ 처리 로직 경계 — 라우트 대부분은 logic.py 함수를 상단 import 로 부르나 30줄 넘는 라우트 13개(fixes 3·wayfinder 2·history 2 등)가 본문에 처리 로직을 가짐 — 결정표가 이 로직의 이동 여부를 정하지 않음 | 모름 | `rag:ad5286bd771f4c33b4ea14e8b7156677` |
| ⑧ 인증 미들웨어 — 라우트 등록 뒤 _run_http_server 끝(1782)에서 BearerAuthMiddleware 로 감싸 uvicorn.run(D6 유지 대상과 일치) | 맞음 | `rag:9783fac2b5504e58bd65531ed9e5f030` |

## 실측에서 새로 본 것

- `_mount_gate.last` 는 쓰기 2곳(1263·1266)과 `getattr(_mount_gate, "last", "")` 읽기 5곳(534·1038·1083·1166·1183)이다 — 태그 없는 요청의 유효 프로젝트로 쓰인다. 동기 라우트는 스레드풀에서 돌아 두 요청 사이에 덮어쓸 수 있다는 가설이 실제 읽기 경로를 가진다. 재현은 하지 않았다.
  [정정] T1 노트에 「읽는 곳 0」으로 적었다가(`.last` 문자열 검색만 봄) T2 노트에서 바로잡았다.
- 라우트 본문 길이(AST): 30줄 넘는 라우트 13개 — fixes_list_ep 45 · usage_ep 43 · history_ep 41 · node_ticket_start_ep 37 · thesaurus_alias_ep 37 · node_ticket_submit_ep 34 · writer_signal_ep 34 · fixes_status_ep 33 · history_search_ep 33 · fixes_review_tickets_ep 31 · anti_patterns_notify_ep 31 · patch_work_ep 52 외. 나머지 라우트는 `logic.py` 함수를 모듈 상단 import 로 부른다.
- 인증은 라우트 등록 뒤 `BearerAuthMiddleware(app, _auth_token, scoped=…, node_ticket_grants=True)` 로 감싼다(1782) — 분리 뒤에도 `_run_http_server` 끝에 남기면 된다.

## 지도 반영

- 안개 F1·F2 를 #1218 결정 근거로 걷었다(fog_resolve, 사용자 「1」). 남은 안개 0.
- 다음 노드 후보(마감 뒤 제안·동의): 틀림 ①~⑥ → **기반 노드**(ServerContext·gates 모듈·`.last` 를 반환값으로·라우트 스냅샷 상시 검사·소스 문자열 검사 3개 전환) → 모듈별 이동 노드(wayfinder→fixes→redmine→issue_plan→works→ontology→core). 모름 ⑦ → 안개 후보 「30줄 넘는 라우트의 처리 로직을 그대로 옮길지 logic 으로 뺄지」.

최종 결과는 Redmine 마감 노트.
