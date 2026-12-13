# 321 — wayfinder 노드 티켓 라우트 4개 분리 (#1222)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 P1 작업 노드. 리포트 317 결정표 D1·D2·F2와 #1220 기반(리포트 319)을 따른다.
- 착수 인터뷰(2026-12-13): 분류 기존 기능 수정 「1」 · 조사 「1」 · 명세 「1」(판정표 ⑦ 미결 유지 — 본문 그대로 이동) · 파급 「맞다, test_tagging 두 곳만 같이 고쳐」 · 스펙 「1」.
- 전략 C0 「국소 개선」, 상세 재검사 생략(사용자 「국소 개선으로 가, 재검사는 생략」). 플랜 동의 「이대로 등록하고 T1부터 진행해」.
- `issue_start_tool`: `repo: /home/sim/ax-cluster/.ax-issues/1222` · `branch: issue/1222` · `start_rev: 0d23a29` · 작성 계열 claude.

## 구현

| 태스크 | 결과 |
|---|---|
| T1 `5af5a6b` | `master/test_tagging.py` `_routes()` 가 `server.py` 와 `master/task_queue/routes_*.py` 의 `@app.*` 데코레이터를 함께 읽고, 파싱 검사가 `routes_*.py` 도 본다. 이동 전 336/336 rc 0(변경 전과 같음). |
| T2 `d50c173` | 노드 티켓 GET 1개와 note·start·submit POST 3개를 새 `master/task_queue/routes_wayfinder.py` `register(app, ctx)` 로 본문 그대로 옮겼다. `server.py` 는 같은 자리에서 `routes_wayfinder.register(app, ctx)` 를 부르고, 쓰지 않게 된 `NodeTicket*Req` import 를 뺐다(4줄 추가 · 98줄 삭제). |

판정표 ⑦(start·submit 의 30줄 넘는 처리 로직을 따로 뺄지)은 정하지 않았다 — 위치 이동과 로직 이동을 섞으면 「계약이 같다」의 증명이 흐려진다.

## 검사

- 라우트 90개 경로·메서드 스냅샷 SHA-256 `71905720fbea…` 이동 뒤 동일(test_tagging 안).
- `test_tagging.py` 337/337(새 모듈 파싱 +1 — 노드 티켓 live 2개 · 422 거절 3건 · test_every_route_declared 포함) · `test_auth.py` 93/93 · `test_wayfinder.py` 433/433 · `test_mount_gate.py` 51/51 · `test_work_mode_patch.py` · `test_redmine_completion_gate.py` 50/50 · `test_history_terminal.py` 29/29, 모두 rc 0.
- `AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -B -m master.sweep` · rc 0 · 272파일 · 14462/14462 · unittest 824/824 · 실패 파일 0 · 63.3초.
- 공식 통합 검사 `unittest discover -s tests/integration -p test_axcluster.py -f` · rc 0 · 271건 · 실패 0 · 42.8초.

## 남은 것

- 마감 뒤 `ax-task-queue` 재기동 판정과 노드 티켓 GET 운영 응답 확인(C4).
- #1217 F2 다음 모듈은 fixes.

최종 결과는 Redmine 마감 노트.
