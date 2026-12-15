# 345 — #1261 anti_patterns notify 감사 기록 복구 — 라우트 이동 때 빠진 `_tasks_dir` import

- 일감: [#1261](http://192.168.0.57:8080/issues/1261) (마일스톤 9 - 버그/개선) · 분류: 버그
- 날짜: 2026-12-16 · 작성 계열: claude

## 무엇이 문제였나

#1223 T2(`38a84c9`)가 fixes·안티패턴·레시피 라우트를 `server.py` 에서 `routes_fixes.py` 로 옮길 때 `_tasks_dir` import 를
빠뜨렸다(이동 전 `server.py:22` 는 import). `POST /api/v1/anti_patterns/notify` 는 `ok:true` 를 내지만 감사 기록
`.claude/tasks/_anti_patterns_audit.md` 가 NameError 로 늘 실패했고, 그 예외는 except 에 삼켜져 큐 로그 한 줄로만 남았다.
리뷰 R810-1(범위)·R806-1(커밋)이 같은 결함을 두 번 잡았다.

## 사용자 결정

- 분류 버그 · 범위는 import 수정 + 실물 앱 검사만. 엔드포인트 폐기·호출자 이식·pyflakes 재발 방지 검사는 범위 밖.
- R810 으로 일감 하나, R806-1 은 같은 일감에 합침 · 상세 건강도 검사 생략.

## 바꾼 것

- T1 `57948b6` — `routes_fixes.py` 17행 `from .persistence import _tasks_dir, _tq_log` · `test_fixes_surface` 에
  실물 앱 검사(첫 호출 머리말+한 줄 · 두 번째 호출 한 줄만 추가). `Fixes-Review: R810-1, R806-1`.

## 검사

새 검사는 고치기 전 코드에서 2건 실패(큐 로그 `name '_tasks_dir' is not defined`) → 고친 뒤 test_fixes_surface 243/243 ·
pyflakes `master`·`client` 미정의 이름 0. 전수 SWEEP 276파일 14714/14714 · unittest 862/862 · 실패 0 · 공식 통합 rc 0.

## 함정

- 저장소 안에는 이 엔드포인트의 호출자가 없다(원전 `executor_review_finalize.py` 호출자는 이식되지 않음) — 그래서 잃은 기록이
  없고(`~/ax-state/.claude/tasks/_anti_patterns_audit.md` 부재), 실호출 검사가 없어 #1223 sweep 이 누락을 못 잡았다.
- 조사 단계에서 감사 파일 경로를 `~/ax-state/tasks/` 로 잘못 봤다 — 실제는 `_tasks_dir` = `<루트>/.claude/tasks`. 그 경로에도 파일이
  없어 「잃은 기록 없음」 결론은 그대로다.
- 라우트는 작업 폴더를 만들지 않는다(이동 전과 같다). 운영 큐에는 그 폴더가 이미 있어 검사도 임시 루트에 폴더를 먼저 만든다 —
  폴더 생성을 라우트에 넣는 것은 동작 변경이라 범위 밖이다.

최종 결과는 Redmine 마감 노트가 정본이다.
