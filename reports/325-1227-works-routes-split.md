# 325 — works·history·usage·signals 라우트 12개 분리 (#1227)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 P1 → #1227 작업 노드. #1218 결정표 D1·D2·F2, #1222·#1223·#1225·#1226(리포트 321~324) 이동 방식을 따른다.
- 노드 제안 「works 모듈 노드 제안해」 · 등록·재검증 「새 노드로 등록하고 재검증 진행해」(#1219 판정표 서술 갱신 「이대로 쓰고 재검증 완료해」) · 선점 「P1 선점하고 단독으로 진행해」.
- 착수 인터뷰(2026-12-13): 분류 modify 「1」 · 조사 「1」 · 명세 「이대로, _tasks_snapshot은 persistence로 옮겨」 · 파급 「맞다, 검사 셋 같이 고쳐」 · 스펙 「이대로 기록해」.
- 전략 C0 「국소 개선」, 상세 재검사 생략 — 「국소 개선으로 등록하고 T1부터 진행해」.
- `issue_start_tool`: `.ax-issues/1227` · `issue/1227` · 시작 `9873d04`.

## 앞 모듈과 다른 점

- 12개가 `server.py` **세 곳**(92~319행 10개 · 507~542행 signals · 682~716행 history/search)에 흩어져 있었다. 첫 자리에 `register` 한 줄을 두고 두 자리는 지웠다.
- 본문이 `server.py` 모듈 함수 `_tasks_snapshot`(#970 D15 — 큐 잠금 안 사본)을 쓰는데, 남는 tasks·status 라우트와 `test_task_submission`(`SV._tasks_snapshot`)도 쓴다. 사용자 결정으로 `persistence.py`(`TaskIndex` 곁)로 옮기고 `server.py` 가 import 한다 — 순환 import 없이 기존 노출이 유지된다.
- 플랜 제안 때 T2 대상을 `server.py` 처럼 이름만 적었더니 진단(H5 전략 질문)이 붙지 않았다. 전체 경로로 다시 제안해 전략을 물었다 — 대상 경로는 저장소 기준 전체로 적는다.

## 구현

| 태스크 | 결과 |
|---|---|
| T1 `f532e05` | `test_tagging` 마운트·스탬프 관문 검사(148~160행)가 함수를 `server.py` + `routes_*.py` 에서 찾는다. 이동 전 340/340. |
| T2 `6edbb89` | 12개를 `master/task_queue/routes_works.py` `register(app, ctx)` 로 본문 그대로 — 첫머리 `root = ctx.root` · `idx = ctx.idx`. 바깥 이름은 `ctx` 메서드 5개 · `HTTPException` · logic 함수 6개 · 요청 모델 6개(`models.py`, 정의 위치 `rg` 확인) · `_tq_log`·`_slugify`·`_tasks_snapshot`. `server.py` 는 그 라우트만 쓰던 import 13개 제거. 끝 표지 두 곳(`test_thesaurus_guard`·`test_mount_gate`)은 not-a-class 다음 줄 `routes_fixes.register(app, ctx)` 로. |

### 파급 측정에서 놓친 것 — 두 파일

T2 검사에서 `test_signals`(37/39)가 실패했고 전수 sweep 이 `test_project_affinity`(11/13)를 더 잡았다(실패 파일 2개 · 14462/14466). `check_result_tool` → 판정 `stop` → 보고, 사용자 「두 파일 범위에 더해서 고쳐」.
- `test_signals`: `patch.object(server, "_tq_log")` 로 로그를 가로채는데 PATCH `/works` 본문이 `routes_works` 의 `_tq_log` 를 부른다 → `routes_works._tq_log` 를 patch.
- `test_project_affinity`: `server.py` 에서 `_paths_for(...)` 문구 수를 센다 → `server.py` + `routes_*.py`. 같은 검사의 `resolve("")` 부재 확인도 그 범위가 됐다(그대로 두면 옮긴 코드를 못 보고 통과했다).
- 경위: `server.py` 를 읽는 검사 19개를 전부 열거했지만 **함수명·경로로만** 걸렀다. 계약 문구(`_paths_for(`)를 세는 검사와 **모듈 속성을 patch** 하는 검사는 그 필터에 안 걸린다.

## 검사

- 라우트 90개 스냅샷 SHA-256 `71905720fbea…` 불변.
- `test_tagging` 341/341 · `test_thesaurus_guard` 9/9 · `test_mount_gate` 51/51 · `test_task_submission` 17/17 · `test_signals` 39/39 · `test_history_issue_link` 8 OK · `test_project_affinity` 13/13 · `test_auth` 93/93 — 모두 rc 0.
- `master.sweep` rc 0 · 272파일 · 14466/14466 · unittest 824/824 · 실패 파일 0 · 62.7초.
- 공식 통합 rc 0 · 271건 · 실패 0 · 42.5초.
- `server.py` 679줄(이번 −304) · `routes_works.py` 326줄.

## 남은 것

- 마감 뒤 `ax-task-queue` 재기동 판정과 운영 `GET /api/v1/works` 200(C4).
- #1217 F2 다음 모듈은 ontology. 판정표 ⑦ 미결 유지.
- 교훈: 파급 측정은 ① `server.py` 를 읽는 검사 전부 ② `patch.object(SV|S, …)` 로 서버 모듈 속성을 바꾸는 검사 전부를 열거하고, 옮길 본문의 **함수명 · 경로 · 고유 호출 문구 · 바깥 이름**으로 각각 대조한다.

최종 결과는 Redmine 마감 노트.
