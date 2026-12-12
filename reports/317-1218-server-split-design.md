# 317 — task_queue server.py 분리 구조 정밀 분석 (#1218)

## 범위와 승인

- 웨이파인더 Root #1217(H5 확정 오염 복구)의 골 쪽 프리필 P1 → #1218. 사용자 「웨이파인더로 하는게 좋지않아 아무래도 코드베이스를 복구하는거니까 정밀 분석을 하고 안전하게 처리할 수 있도록」 → 목적지·Root·맵 등록 → 「P1 단독으로 진행해」. 분류 검증(코드 무변경) · 조사·명세·파급·스펙·플랜 T1~T4/C1~C5 모두 추천 승인 · 결정표는 「이 결정표로 확정하고 진행해」.

## 실측 (T1·T2)

- `master/task_queue/server.py` 2,009줄 · `_run_http_server` 197~1785행(1,589줄) · 라우트 90(1,134줄) · 내부 헬퍼 13 · 지역 상태 7 · 함수 안 import 82 · 저장소에 APIRouter 없음.
- **의존표(AST, 90행·누락 0)**: 라우트가 쓰는 클로저는 `root`·`idx` 와 헬퍼 13 뿐 — `_auth_token`·스레드·`lease_seconds` 는 라우트가 안 쓴다. 헬퍼 의존: `_mount_gate`·`_mounted_paths` 클로저 0 · `_paths_for`·`_stamp_gate` ← idx · `_issue_gate`/`_issue_done`/`_issue_call`/`_plan_call` ← `_mount_gate`·root · `_ontology_proxy`/`_workshops_proxy` ← `_mount_gate`·`_mounted_paths`.

| 묶음 | 라우트 | 줄 | 쓰는 헬퍼·상태 |
|---|---|---|---|
| ontology | 17 | 34 | _ontology_proxy |
| tasks | 11 | 101 | idx · _mount_gate 1 |
| redmine | 11 | 166 | root 6 |
| works | 8 | 124 | idx · _paths_for·_stamp_gate·_mount_gate |
| interview | 6 | 61 | _plan_call 4 · _mount_gate 2 |
| plan | 5 | 27 | _plan_call |
| fixes | 5 | 158 | _mounted_paths 5 · _mount_gate 3 · root |
| wayfinder | 4 | 88 | node_ticket 4 · node_git 2 |
| issue | 4 | 21 | _issue_call |
| admin 3 · thesaurus 3 · history 2 · workshops 2 · anti_patterns 2 · livez·health·usage·status·workers·signals·recipes 각 1 | 19 | | |

- **진입 계약**: TestClient 하네스 5(test_signals·test_tagging·test_history_issue_link·test_ontology_proxy·test_task_submission — load_role_token·Thread.start·uvicorn.run 가로채기) · **소스 문자열 검사 3**(test_work_mode_patch·test_redmine_completion_gate·test_history_terminal 이 `inspect.getsource(_run_http_server)` 안의 구절을 요구 — 라우트를 옮기면 깨진다).
- **증명 후보 실제 추출**(임시 루트 TestClient): app.routes 90(의존표 일치) · 인자 없는 GET 9개 대표 응답 — /livez 200 · /api/v1/health 200 · works 200 · tasks 200 · status 200 · anti_patterns 200 · /fixes 200 · admin/workers 200 · works/duplicates 400.
- 검사 파일이 경로를 언급하는 라우트 80/90. 미언급 10: works/duplicates · works/{id}/rebase-pending · works/{id}/reopen · status · tasks/{id}/reverify · admin/workers/{id}/directive · wayfinder/issue/{id}/note·start·submit · admin/workers.
- [가설] `_mount_gate` 가 판정 결과를 함수 속성 `_mount_gate.last` 에 남긴다 — 동시 요청에서 덮어쓸 수 있다. 소스 읽기로 본 것이고 재현하지 않았다.
- `_mount_gate` 호출 17곳은 모두 `bad = _mount_gate(req.project, require=True)` 한 줄 형태다. `_cli_reset`·`_cli_reverify` 는 「HTTP 시도 → 실패면 직접 TaskIndex」 흐름이 같다.

## 설계 결정 (사용자 확정)

| 항목 | 결정 |
|---|---|
| D1 모듈 경계 | 7개 — core(livez·health·status·tasks·admin·workers, 18) · works(works·usage·signals·history, 12) · redmine(11) · issue_plan(issue·plan·interview, 15) · ontology(ontology·thesaurus·workshops, 22) · fixes(/fixes·anti_patterns·recipes, 8) · wayfinder(4) |
| D2 등록 방식 | 모듈마다 `register(app, ctx)` — 기존 데코레이터를 그대로 옮긴다 |
| D3 공유 상태 | `ServerContext(root, idx)` + 헬퍼 13개는 gates 모듈 |
| D4 마운트 관문 | 호출은 명시 한 줄 유지 · `.last` 함수 속성 대신 반환값 |
| D5 CLI 복제 | `via_daemon_or_direct` 하나로 |
| D6 진입 계약 | `_run_http_server` 시그니처·`uvicorn.run(미들웨어)` 유지 · 소스 문자열 검사 3개는 행동 검사로 |
| F1 증명 범위 | 라우트 스냅샷 동일 상시 검사 + GET 대표 응답 비교 + 기존 검사 + 미언급 10개 스모크 |
| F2 분리 순서 | 모듈별 사이클: 기반(ctx·gates·스냅샷 검사·소스 문자열 검사 전환) → wayfinder → fixes → redmine → issue_plan → works → ontology → core |

## 남은 것 (안개 후보)

- `_mount_gate.last` 동시 요청 경합 — 기반 노드에서 반환값으로 바꾸며 해소할지, 재현부터 할지.
- 지도의 F1·F2 는 이 결정으로 걷을 수 있다(사용자와).

최종 결과는 Redmine 마감 노트.
