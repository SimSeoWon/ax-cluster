# 326 — ontology·workshops·thesaurus 라우트 22개 분리 (#1228)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 P1 → #1228 작업 노드. #1218 결정표 D1·D2·F2, #1222~#1227(리포트 321~325) 이동 방식을 따른다.
- 노드 제안 「ontology 모듈 노드 제안해」 · 등록·재검증 「새 노드로 등록하고 재검증 진행해」(완료 노드 7개 재검증, #1219 판정표 서술 갱신 「1」) · 선점 「P1 선점하고 단독으로 진행해」.
- 착수 인터뷰(2026-12-13): 분류 「modify로 진행해」 · 조사 「맞다, 명세로 진행해」 · 명세 「이대로, 명세 기록해」 · 파급 「맞다, 검사 셋 같이 고쳐」 · 스펙 「이대로 기록해」.
- 전략 C0 「국소 개선」, 상세 재검사 생략 — 「국소 개선으로 등록하고 T1부터 진행해」.
- `issue_start_tool`: `.ax-issues/1228` · `issue/1228` · 시작 `d2a155d`.

## 앞 모듈과 다른 점

- 22개가 `server.py` 281~418행 **한 덩어리**였다. 20개는 `ctx._ontology_proxy`/`ctx._workshops_proxy` 한 줄 대행이고 본문이 있는 것은 thesaurus alias·not-a-class 둘뿐이다.
- 요청 모델 17개(`ontology_proxy.py` 15 · `models.py` 2)는 정의를 옮기지 않고 import 만 옮겼다.
- #1227 교훈대로 파급 측정에서 소스 읽기 검사를 **함수명 · 경로 · 고유 문구 · `patch.object` 대상** 네 축으로 대조했다. 그 결과 착수 전에 셋(`test_thesaurus_guard`·`test_mount_gate`·`test_ontology_proxy`)을 모두 범위에 넣었고, 이동 뒤 첫 검사와 전수 sweep 에서 추가 실패가 없었다.
- 플랜 제안 때 대상을 절대경로로 적었더니 진단이 붙지 않았다(#1227 은 파일 이름만 적어 같은 일). **저장소 기준 경로**(`master/task_queue/server.py`)여야 진단·전략 질문이 붙는다.

## 구현

| 태스크 | 결과 |
|---|---|
| T1 `3834e63` | `test_mount_gate` thesaurus 소스 확인 4곳(alias 구간 · `_mounted_paths(req.project)` 개수 · `not_mounted` 문구 · `reason` 문구)이 `routes_src`(server.py + routes_*.py)를 읽는다. alias 구간은 alias 함수부터 not-a-class 함수의 마지막 return 까지. 이동 전 51/51. |
| T2 `8754ef4` | 22개를 `master/task_queue/routes_ontology.py` `register(app, ctx)` 로 본문 그대로 — 첫머리 `root = ctx.root`. `server.py` 는 주석+register 한 줄, import 17개 제거. `test_thesaurus_guard` 는 alias 구간을 `routes_ontology.py` 에서(마지막 두 라우트라 끝 = 파일 끝). `test_ontology_proxy` 는 `routes_ontology._tq_log` 도 막는다(단언 아님 — 안 막으면 임시 디렉터리에 로그가 실제로 쓰였다). |

## 검사

- 라우트 90개 스냅샷 SHA-256 `71905720fbea…` 불변.
- `test_tagging` 342/342 · `test_thesaurus_guard` 9/9 · `test_mount_gate` 51/51 · `test_ontology_proxy` 13 OK · `test_auth` 93/93 · `test_signals` 39/39 · `test_project_affinity` 13/13 · `test_task_submission` 17/17 — 모두 rc 0.
- `master.sweep` rc 0 · 272파일 · 14467/14467 · unittest 824/824 · 실패 파일 0 (T2 커밋 전).
- 공식 통합 rc 0 · 271건 · 실패 0 · 42.9초.
- `server.py` 536줄(이번 −143) · `routes_ontology.py` 163줄. `server.py` 에 남은 라우트 18개(core).

## 남은 것

- 마감 뒤 `ax-task-queue` 재기동 판정과 운영 ontology 라우트 1건 실측(C4).
- #1217 F2 마지막 모듈은 core(18개 — livez·health·tasks·status·admin·workers). 판정표 ⑦ 미결 유지.

최종 결과는 Redmine 마감 노트.
