# 327 — core 라우트 18개 분리 (#1229)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 P1 → #1229 작업 노드 — F2 순서의 마지막 모듈. #1218 결정표 D1·D2·F2, #1222~#1228(리포트 321~326) 이동 방식을 따른다.
- 노드 제안 「core 모듈 노드 제안해」(리포트 317 D1 이 core 를 7개 모듈의 하나로 정했으므로 「server.py 에 남기기」는 대안으로만 보였다) · 등록·재검증 「새 노드로 등록하고 재검증 진행해」(완료 노드 8개 재검증, #1219 판정표 서술 갱신 「이대로 쓰고 재검증 완료해」) · 선점 「P1 선점하고 단독으로 진행해」.
- 착수 인터뷰(2026-12-13): 분류 「modify로 진행해」 · 조사 「맞다, 명세로 진행해」 · 명세 「이대로, 명세 기록해」 · 파급 「맞다, 회귀만 돌려」 · 스펙 「이대로 기록해」.
- 전략 C0 「국소 개선」, 상세 재검사 생략 — 「국소 개선으로 등록하고 T1부터 진행해」.
- `issue_start_tool`: `.ax-issues/1229` · `issue/1229` · 시작 `494213c`.

## 앞 모듈과 다른 점

- 18개가 `server.py` **네 곳**에 있었다: livez(인덱스·ctx 생성 **전**) · health · tasks~directive 15개 · admin/workers(routes_fixes 등록 뒤). 네 자리를 지우고 health 자리(인덱스·부팅 복구·루프 스레드 뒤)에 register 한 줄을 뒀다.
- livez 는 등록 시점만 늦어졌다. 서빙은 `uvicorn.run` 뒤에 시작되고 인증 미들웨어가 앱 전체를 마지막에 감싸므로 「인증 없는 유일 경로」는 그대로다(test_tagging 실물 앱 /livez 응답 · test_auth 열린 경로 검사 통과).
- **고칠 검사가 0개**였다 — 앞 노드들이 소스 읽기 검사를 이미 `routes_*.py` 로 넓혔고, `patch.object(server, …)` 대상(TaskIndex·_bootstrap_log_rotation·recover_stuck_works·load_token·_tq_log)은 `server.py` 에 남는 설정 코드다. 그래서 태스크를 둘(이동+회귀 · 통합+리포트)로 줄였다.
- `_tasks_snapshot` 은 server.py 의 라우트가 더는 쓰지 않지만 `test_task_submission` 이 `SV._tasks_snapshot` 으로 부르므로 import 를 남기고 그 이유를 주석으로 적었다(검사 무변경 원칙). 함수 안 `from fastapi import` 는 FastAPI 만 남겼다 — `Request` 는 이번 전에도 쓰이지 않던 이름이다.
- 결과: `_run_http_server` 는 앱 조립 · 로그 회전 · 인덱스 · 부팅 복구 · 스레드 · register 호출 7개 · 미들웨어만 남는다. `server.py` 에 직접 선언된 라우트 0.

## 구현

| 태스크 | 결과 |
|---|---|
| T1 `f7d41d2` | 18개를 `master/task_queue/routes_core.py` `register(app, ctx)` 로 본문 그대로 — 첫머리 `idx = ctx.idx`(AST 자유 이름 검사 0). `server.py` 는 health 자리에 주석+register 한 줄, 그 라우트만 쓰던 import 제거(`_VALID_DIRECTIVES`·`admin_reset`·`reverify_task`·`recover_stuck_works` 는 CLI·부팅용으로 유지). |

## 검사

- 라우트 90개 스냅샷 SHA-256 `71905720fbea…` 불변 · `server.py` 의 `@app.` 0건, `routes_core.py` 18건.
- `test_tagging` 343/343 · `test_auth` 93/93 · `test_task_submission` 17/17 · `test_signals` 39/39 · `test_history_issue_link` 8 OK · `test_ontology_proxy` 13 OK · `test_mount_gate` 51/51 — 모두 rc 0.
- `master.sweep` rc 0 · 272파일 · 14468/14468 · unittest 824/824 · 실패 파일 0 (T1 커밋 전).
- 공식 통합 rc 0 · 271건 · 실패 0 · 42.6초.
- `server.py` 323줄(이번 −213) · `routes_core.py` 236줄. #1222 첫 커밋 직전(`0d23a29^`)에는 1,803줄이었다.

## 남은 것

- 마감 뒤 `ax-task-queue` 재기동 판정과 운영 `/livez` · `/api/v1/health` 실측(C4).
- #1217 은 F2 일곱 모듈이 모두 끝난다 — Root 마감·회고 노드·판정표 ⑦(처리 로직 경계)은 사용자 결정.

최종 결과는 Redmine 마감 노트.
