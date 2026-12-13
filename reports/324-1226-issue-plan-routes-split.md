# 324 — 일감 흐름·플랜·인터뷰 대행 라우트 15개 분리 (#1226)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 P1 → #1226 작업 노드. #1218 결정표 D1·D2·F2, #1222·#1223·#1225(리포트 321·322·323) 이동 방식을 따른다.
- 노드 제안 「issue_plan 모듈 노드 제안해」 · 등록·재검증 「새 노드로 등록하고 재검증 진행해」(#1219 판정표 서술 갱신 「이대로 쓰고 재검증 완료해」) · 선점 「P1 선점하고 단독으로 진행해」.
- 착수 인터뷰(2026-12-13): 분류 modify 「1」 · 조사 「1」 · 명세 「1」 · 파급 「맞다, test_tagging 같이 고쳐」 · 스펙 「1」.
- 전략 C0 「국소 개선」, 상세 재검사 생략 — 「국소 개선으로 등록하고 T1부터 진행해」.
- `issue_start_tool`: `.ax-issues/1226` · `issue/1226` · 시작 `69c66ae`.

## 조사 정정 — 요청 모델의 위치

조사 단계에서 「요청 모델 15개는 모두 `models.py`」라고 보고했는데 **틀렸다**. `_IssueReq` 와 그 하위 15개는 `server.py` 40~170행에 있었고, 주석이 의도를 밝힌다 — *「모델을 `models.py` 가 아니라 여기 둔 것은 이 대행 표면 하나에만 쓰기 때문이다」*. 자유 이름 추출(AST)이 「바깥 이름」을 보여 줬을 뿐 **정의 위치**는 확인하지 않은 채 #1225 의 사실(모델 7개는 `models.py`)을 옮겨 적은 것이 원인이다.
T1 에서 `test_tagging` 이 `models` 에서 읽다 `AttributeError` 로 실패 → `check_result_tool` → 판정 `resume`(이번 변경 안) → 미커밋 상태에서 세 갈래를 물었고, 사용자 「routes_issue_plan으로 함께 옮겨」 — 모델 블록을 **유일한 표면 곁**으로 옮겨 주석의 의도를 유지했다. T1 은 함수 탐색만 고치고, 모델 출처 변경은 이동과 함께 T2 로 넘겼다.

## 구현

| 태스크 | 결과 |
|---|---|
| T1 `f7c6798` | `test_issue_routes_declared` 가 함수 11개를 `server.py` + `routes_*.py` 에서 찾는다. 이동 전 339/339. |
| T2 `554a2ac` | 「일감 흐름·플랜 대행」 머리 주석과 15개(issue start·finish·pause·cancel · plan start·set·propose·autonomy·transition · interview step·ask·answer·prompt·stop·spec)를 `master/task_queue/routes_issue_plan.py` `register(app, ctx)` 로 본문 그대로 이동 — 첫머리 `root = ctx.root`, 본문의 `ctx._issue_call`·`ctx._plan_call` 은 인자 `ctx` 그대로. 요청 모델 블록(`_IssueReq` + 15, 주석 포함)도 같은 모듈 위쪽으로. `server.py` 는 같은 자리 `register` 한 줄 · 쓰지 않게 된 `pydantic` import 제거. `test_tagging` 은 모델을 `routes_issue_plan` 에서 읽는다. |

- `server.py` 983줄(이번 −277) · 도메인 모듈 4개 합계 901줄.

## 검사

- 라우트 90개 스냅샷 SHA-256 `71905720fbea…` 불변.
- `test_tagging` 340/340 · `test_auth` 93/93 · `test_mount_gate` 51/51 · `test_redmine_completion_gate` 50/50 · `test_redmine_wiki` 12 OK · `test_fixes_surface` 210/210 · `test_wayfinder` 433/433 · `test_client_spec` 227/227 · `test_history_terminal` 29/29 · `test_work_mode_patch` 20/20 — 모두 rc 0.
- `master.sweep` rc 0 · 272파일 · 14465/14465 · unittest 824/824 · 실패 파일 0 · 63.0초.
- 공식 통합 rc 0 · 271건 · 실패 0 · 43.7초.

## 남은 것

- 마감 뒤 `ax-task-queue` 재기동 판정과 운영 `POST /api/v1/plan/start`(태그 없음) 200 + ok:false `no_project_tag`(C4).
- #1217 F2 다음 모듈은 works. 판정표 ⑦ 미결 유지.
- 교훈: 조사의 「바깥 이름」 표는 정의 위치까지 `rg 'class <이름>'` 로 확인해 적는다 — 앞 일감의 사실을 옮겨 적지 않는다.

최종 결과는 Redmine 마감 노트.
