# 323 — redmine 대행 라우트 11개 분리 (#1225)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 P1 → #1225 작업 노드. #1218 결정표 D1·D2·F2, #1222·#1223(리포트 321·322) 이동 방식을 따른다.
- 노드 제안 「redmine 모듈 노드 제안해」 · 등록·재검증 「새 노드로 등록하고 재검증 진행해」(#1219 판정표 서술 갱신 「이대로 쓰고 재검증 완료해」) · 선점 「P1 선점하고 단독으로 진행해」.
- 착수 인터뷰(2026-12-13): 분류 modify 「1」 · 조사 「1」 · 명세 「1」 · 파급 「맞다, test_redmine_wiki 같이 고쳐」 · 스펙 「1」.
- 전략 C0 「국소 개선」, 상세 재검사 생략 — 「국소 개선으로 등록하고 T1부터 진행해」.
- `issue_start_tool`: `.ax-issues/1225` · `issue/1225` · 시작 `849f982`.

## 구현

| 태스크 | 결과 |
|---|---|
| T1 `d54fc30` | `test_redmine_wiki` 의 `routes()` 가 `server.py` + `routes_*.py` 를 파싱해 wiki 함수 둘을 찾는다. 이동 전 12 OK. |
| T2 `674c7aa` | `server.py` 의 redmine 11개(note · wiki GET/PUT · issues · meta · issue GET/POST · version POST/PATCH/DELETE · link-commit)를 `master/task_queue/routes_redmine.py` `register(app, ctx)` 로 본문 그대로 이동 — 첫머리 `root = ctx.root`. 바깥 이름은 `root`·`_tq_log` 와 요청 모델 7개뿐(AST 자유 이름 실측). `server.py` 는 묶음 첫 자리에서 `routes_redmine.register` → `routes_wayfinder.register`(묶음 가운데 있던 #1222 호출을 뒤로) · 모델 import 7개 제거. |

- 파급 측정은 #1223 교훈대로 `server.py` 를 읽는 검사 파일을 먼저 전부 열거한 뒤 함수명·경로로 걸렀다 — 영향은 `test_redmine_wiki` 하나였고 실제로도 그 밖의 실패는 없었다.
- 등록 순서가 바뀌어도 스냅샷은 정렬 후 해시라 불변이다(`test_tagging` 실측). 경로 겹침 없음(`/api/v1/redmine/…` · `/api/v1/wayfinder/…`).

## 검사

- 라우트 90개 스냅샷 SHA-256 `71905720fbea…` 불변.
- `test_redmine_wiki` 12 OK · `test_tagging` 339/339(모듈 컴파일 검사 1건 증가) · `test_redmine_completion_gate` 50/50 · `test_auth` 93/93 · `test_mount_gate` 51/51 · `test_fixes_surface` 210/210 · `test_wayfinder` 433/433 · `test_client_spec` 227/227 — 모두 rc 0.
- `master.sweep` rc 0 · 272파일 · 14464/14464 · unittest 824/824 · 실패 파일 0 · 63.0초.
- 공식 통합 rc 0 · 271건 · 실패 0 · 43.0초.

## 남은 것

- 마감 뒤 `ax-task-queue` 재기동 판정과 운영 `GET /api/v1/redmine/meta` 200(C4).
- #1217 F2 다음 모듈은 issue_plan. 판정표 ⑦ 미결 유지.

최종 결과는 Redmine 마감 노트.
