# 357 — #1278 웨이파인더 노드 검수 review 를 wayfinder_review.py 로 분리

일감: Redmine #1278 (마일스톤 9 - 버그/개선) · 2026-12-18 · 기존 기능 수정 · 외부 동작 불변 리팩터링·모듈 이동

## 왜

#1277 마감 구조 점검의 기존 위반 — `master/wayfinder_dispatch.py` `review` 분기 복잡도 57(기준 40), 120줄.
#1050(통과·재작업)·#1068(Root 시험 머지)·#1093(잠금 순서)·#1095(프로젝트 해석)가 한 함수에 쌓였다. 파일이 799줄(기준 800)이라
같은 파일 안 분리는 줄 수 위반이 된다 — 사용자 결정(착수 조사): 새 모듈로 옮겨 나누고 기존 이름은 위임으로 남긴다.

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| dc868fb T2 | 새 `master/wayfinder_review.py` — `review`(입력 확인·node_guard) → `_review_locked`(관문·#1095 해석·미리보기/확정 분기) · `_review_problem` · `_review_preview` · `_rework` · `_pass`(`_merge_and_note` → 승인됨 → `_close_ticket` → 맵 → 해제) · `_advance`. `_review_view`·`_pass_note`·`_ReviewStop`·`VERDICTS`·`NEEDS_RESULT` 이동(밖 사용처 없음). `wayfinder_dispatch.review` 는 같은 이름·시그니처의 지연 import 위임 |
| 73e50fc T3 | `master/README.md` 모듈 표 · `docs/document-registry.json` 웨이파인더 evidence |

새 모듈은 `_root_project`·`GitBranches`·`_project_check`·`note_node` 를 `wayfinder_dispatch` 에서 **호출 시점에** 읽는다(`D.x`) —
검사가 `wayfinder_dispatch` 속성을 패치해도 그대로 먹는다. 순환 import 는 위임 쪽의 함수 안 import 로 피했다(저장소 선례: wayfinder.py·health_check.py).

## 수치

- 복잡도: review 57 → 최대 `_review_locked` 18 · `_review_problem` 12 · 나머지 9 이하.
- 비어 있지 않은 줄: `wayfinder_dispatch.py` 799 → 658 · `wayfinder_review.py` 178.

## 이어받은 제약 (그대로)

node_guard 안 실행·맵 잠금 node → Root(#1093) · 재시도 단계 건너뛰기·steps 이름·순서(#1050) · completion_gate 마감(#1050) · rework 재배정 없음(#1068) · 응답 키·거절 문구.

## 검증

- test_wayfinder 511/511 무수정 · test_mcp_servers rc0 · test_tagging 345/345 · wayfinder_branches 35/35 · flow_page 29/29 · wayfinder_project 18/18 · integration_coverage OK
- 전수 sweep · 공식 통합은 마감 전 · C5(운영 MCP 검수 미리보기 불변)는 마감·재기동 뒤.

최종 결과는 Redmine 마감 노트.
