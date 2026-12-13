# 322 — fixes·anti_patterns·recipes 라우트 8개 분리 (#1223)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 P1 → #1223 작업 노드. #1218 결정표 D1·D2·F2, #1222(리포트 321) 이동 방식을 따른다.
- 노드 등록 「1」 · 재검증 진행 「응 진행해줘」(#1219 판정표 서술 갱신 「1」) · 선점·단독 진행 「P1 선점하고 단독으로 진행해」.
- 착수 인터뷰(2026-12-13): 분류 modify 「1」 · 조사 「1」 · 명세 「1」(ⓐ root = ctx.root 한 줄 · ⓑ FixReviewTicketsReq → models.py) · 파급 「맞다, 두 검사 같이 고쳐」 · 스펙 「1」.
- 전략 C0 「국소 개선」, 상세 재검사 생략, 플랜 등록 「1」.
- `issue_start_tool`: `.ax-issues/1223` · `issue/1223` · 시작 `c6c3221`.

## 구현

| 태스크 | 결과 |
|---|---|
| T1 `f5d3031` | `test_fixes_surface` 가 `/fixes` 데코레이터 5개를 `server.py` + `routes_*.py` 에서 찾는다. `test_thesaurus_guard` 구간 끝 표지를 `anti_patterns/notify` → `history/search`. 이동 전 210/210 · 9/9. |
| T2 `38a84c9` | `server.py` 1198~1446행 8개를 `master/task_queue/routes_fixes.py` `register(app, ctx)` 로 본문 그대로 이동 — 첫머리 `root = ctx.root`(로그 인자 31곳 불변). `server.py` 는 같은 자리 `register` 한 줄, 쓰지 않게 된 모델 import 5개 제거. `FixReviewTicketsReq` 를 `models.py` 로(순환 import 회피). |

### 파급 측정에서 놓친 것 — test_mount_gate

T2 첫 실행에서 `master/test_mount_gate.py` `test_request_surface_gate` 가 `server.py` 소스에서 `def recipes_ep(` 를 찾다 `ValueError` 로 죽었다. 파급 측정은 소스 글자 검사를 둘(`test_fixes_surface`·`test_thesaurus_guard`)로 셌는데 셋이었다 — 탐색 명령이 이 파일을 거르지 못했다.
`check_result_tool` 기록 → 판정 `stop` → 전수 sweep 으로 실패가 이 파일 하나뿐임을 확인(14412/14412 · 실패 파일 1)하고 보고. 사용자 「test_mount_gate 범위에 더해서 고쳐」로 같은 커밋에서 ① `recipes_ep` 를 `server.py` + `routes_*.py` 에서 찾고 ② thesaurus 구간 끝 표지를 `def history_search_ep` 로 바꿨다. 끝 표지 변경으로 구간이 16,136자(옮겨진 fixes 본문 포함) → 2,938자(alias·not-a-class)로 좁아졌다 — 검사 대상 `resolve(req.project or "")` 는 옮긴 본문에도 없었다(실측).

## 검사

- 라우트 90개 스냅샷 SHA-256 `71905720fbea…` 불변(test_tagging 안).
- `test_tagging` 338/338 · `test_fixes_surface` 210/210 · `test_thesaurus_guard` 9/9 · `test_recipes_read` 42/42 · `test_client_spec` 227/227 · `test_auth` 93/93 · `test_mount_gate` 51/51 · `test_wayfinder` 433/433 — 모두 rc 0.
- `master.sweep` rc 0 · 272파일 · 14463/14463 · unittest 824/824 · 실패 파일 0 · 62.9초.
- 공식 통합 rc 0 · 271건 · 실패 0 · 36.0초.

## 남은 것

- 마감 뒤 `ax-task-queue` 재기동 판정과 운영 `GET /fixes` 200(C4).
- #1217 F2 다음 모듈은 redmine. 판정표 ⑦ 미결 유지.
- 교훈: 소스 글자 검사 탐색은 `server.py` 를 읽는 검사 파일 전체를 열거한 뒤 옮길 함수명으로 거른다(이번엔 두 조건을 한 파이프로 묶어 한 파일을 놓쳤다).

최종 결과는 Redmine 마감 노트.
