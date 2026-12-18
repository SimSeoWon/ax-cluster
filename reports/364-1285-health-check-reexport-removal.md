# 364 — #1285 health_check 재노출 철거

일감: Redmine #1285 (마일스톤 9 — 개선·확장) · 2026-12-19 · 건강도 리팩터 · 계기 #1280(H8) 마감 뒤 재검사 지적

## 왜

#1280 은 health_check.py 를 health_common·health_metrics·health_marks·health_warnings 로 나누면서 동작 보존을 위해 옮긴 이름을
전부 health_check 로 다시 노출했다(25~115행, stdlib noqa import 포함). 재검사(agy 0.35)는 이 재노출이 후속 에이전트를 정본 모듈 대신
health_check 에 기대게 한다고 지적했다. 이번 일감은 그 재노출을 걷는다 — 책임 분할(판정·정적 선별·탐색·CLI)은 비범위.

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| 37e15a7 T2 | 비테스트 호출부 17곳이 정본 모듈을 직접 쓴다 · 테스트는 patch 대상만 이동(marks 4·linkable·ticket_warnings·dispatch_warnings·search_warnings·가져오기 실패 대역 fromlist) |
| 2f78497 T3 | health_check 재노출·noqa 삭제(689→643줄) · health_delta·health_experiment·health_static 이동 · 분리 모듈 머리말 갱신 · 테스트 호출 이동 · test_no_health_reexport 추가 |
| (이 커밋) | master/README.md 82행 한 문장 · 이 리포트 |

health_check 에 남긴 기준 값: RULE_VERSION·STATIC_PROJECT·STATIC_RULE_VERSION — health_common.setting() 이 호출 때 health_check 에서 읽고
테스트가 그 자리를 바꿔 끼운다. setting 구조는 비범위라 그대로 두고, 호출부(batch/health·webui/health_page)도 이 셋만은 health_check 로 읽는다.

## 함정

- 조사의 사용처 목록이 `master/health_*.py` 를 grep 에서 빼 health_delta·health_experiment·health_static 을 놓쳤다. 재노출을 지운 뒤
  test_fixes_surface 의 #1259 구조 증감이 「health_check has no attribute metrics」 로 실패해 드러났다 — 운영 경로였다.
  부활 방지 검사 ③ 이 이제 master·client 전체를 AST 로 훑어 같은 누락을 막는다.
- 테스트 일괄 치환 스크립트가 patch.object 인자의 닫는 따옴표를 한 번 더 붙였다(`"judge"""`). 문자열 연결이라 실행은 됐을 것이나
  스크립트 산출물만 되돌리고 고쳐 다시 돌렸다.

## 검사

- 동작 보존: CLI 5종(find 2·linked 1280·screen-files·run --dry-run) 변경 전후 출력 동일 — run 의 실행 id 줄만 다름
- test_no_health_reexport 5/5 — 변경 전 main 에 돌리면 2/5(①②③ 실패)
- 전수 sweep 279파일 14970/14970 · unittest 897/897 · 공식 통합 rc0

최종 결과는 Redmine #1285 마감 노트.
