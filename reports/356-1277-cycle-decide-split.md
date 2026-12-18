# 356 — #1277 웨이파인더 cycle_decide 판정·단계별 분리

일감: Redmine #1277 (마일스톤 9 - 버그/개선) · 2026-12-18 · 기존 기능 수정 · 외부 동작 불변 리팩터링

## 왜

#1095 마감 구조 점검(LLM 0)이 `master/wayfinder_dispatch.py` `cycle_decide` 의 분기 복잡도 42(기준 40, `health_check.LIMITS`)를
「신규 1」로 잡았다. 한 함수에 #1068(판정)·#1070(정리)·#1071(마감 추적)·#1092(이전 사이클)·#1095(프로젝트 해석) 분기가
쌓였다. 사용자 결정(2026-12-18): 일감으로 올리고 분류 modify · 상세 건강도 검사 생략.

## 무엇을 바꿨나 (4e2ff0e)

| 함수 | 하는 일 | 복잡도 |
|---|---|---|
| `cycle_decide` | Root·판정 확인 → 현황 → 공용 관문 → next/close 로 잇기만 | 42 → 6 |
| `_cycle_refusal` | 마감됨·미완료·재작업 대기 거절 문구 | 5 |
| `_cycle_next` | 미리보기 / 승인 확인 / 사이클 번호 올리기 | 4 |
| `_close_trial` | Root 프로젝트 해석(#1095) · 시험 머지(push 0) | 8 |
| `_cycle_close` | 대역/실경로 판정(한 곳) · 미리보기 정리 목록 · push · 마감 기록 · 운영 main ff | 18 |
| `_after_close` | 마감 추적 · 정리 · Root 노트 — 실패해도 마감 불변(#1070) | 8 |

외부 계약(인자·응답 키·거절 문구)은 그대로다. 바꾼 파일은 이것 하나다.

마감 미리보기 구조 점검이 새 위반 하나를 잡았다 — 분리로 파일의 비어 있지 않은 줄이 770 → 812(기준 800). 사용자 결정
(「800줄 이하로 줄이고 마감」): 동작 불변으로 docstring·주석 압축, 승인 확인 헬퍼 인라인, `_CloseTrial` 한 줄 정의로 799 줄.
남은 기존 위반 `review` 복잡도 57 은 이번 범위 밖이다.

## 이어받은 제약 (그대로 지킴)

- 대역 branches 면 워커 SSH·운영 트윈 마감 추적 등록 0 (#1068·#1070·#1071) — `real` 판정을 `_cycle_close` 한 곳으로 모았다.
- 마감 기록 뒤 정리·노트 실패는 마감을 되돌리지 않는다 (#1070) — `_after_close` 가 예외를 `cleanup.errors`·`redmine` 필드로만 남긴다.

## 검증

- test_wayfinder 511/511 무수정 · test_mcp_servers rc0 · test_wayfinder_branches 35/35 · flow_page 29/29 · wayfinder_project 18/18 · test_health_check OK
- 전수 `master.sweep` 278파일 14926/14926 · unittest 887/887 · 공식 통합 rc0
- C4(운영 MCP `wayfinder_cycle_tool` status 불변)는 마감·재기동 뒤.

최종 결과는 Redmine 마감 노트.
