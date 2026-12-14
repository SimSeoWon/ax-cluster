# 341 — #1094 웨이파인더 사이클 발주는 예약될 노드에만 자식 브랜치를 만든다

- 일감: [#1094](http://192.168.0.57:8080/issues/1094) (마일스톤 9 - 버그/개선) · 분류: 버그
- 날짜: 2026-12-14 · 작성 계열: claude

## 무엇이 문제였나

`dispatch_cycle` 이 노드마다 `ensure_child`(원격 자식 브랜치 push) → `reserve_worker` 순으로 돌았다. 워커가 모자라
waiting 으로 밀린 노드에도 빈 브랜치 `wayfinder/<R>/r<k>/n<N>` 가 Gitea 에 남았다. 순서는 #1068(`a911fa9`)이 넣었다.
빈 브랜치는 사이클 마감 `prune_remote` 가 걷지만 그 전까지 남고, 대기 노드는 다음 사이클에 새 이름을 받는다.

## 재현

운영 main 코드 · 워커 1대 · 준비 노드 2건 · branches·실행 대역: `ensure_child` 가 9001·9002 두 번, 9002 는 waiting
(「배정 가능한 등록 워커가 없다」) — rc 1. 일감 초안의 「관측 결과」는 지금 동작이 아니라 바라는 결과였다.

## 사용자 결정

- 분류 버그(재현 단계 포함).
- 방식: **가용 확인 먼저**(안 1). 예약 → 브랜치 → 기록(안 2)은 `issue_lock` 에 기록·해제 함수 둘이 새로 필요해 범위가 커진다.
  받아들인 트레이드오프: 확인~예약 사이 같은 Root 동시 발주로 예약이 실패하면 그 브랜치가 남는다(마감 prune 이 정리).
- 상세 건강도 검사 없이 진행(정적 신호는 팬아웃 — 이번 수정과 무관).
- 초안의 `unittest discover -s master -p "test_wayfinder*.py"` 실패는 일감 밖 기존 결함으로 **기록만**.

## 바꾼 것 (커밋 b31844a)

- `_worker_pool` — 실행 중 제외·ssh·지휘자 모드 후보 풀. `reserve_worker` 와 새 `available_worker` 가 함께 쓴다(판정 규칙 하나).
- `available_worker` — 예약 없이 `pick_worker` 로 가용 확인.
- `dispatch_cycle` — 가용 워커가 없으면 브랜치 없이 waiting, 있으면 `ensure_child` → `reserve_worker`. 예약 기록의
  child_branch·child_base·원격 착수 계약 불변.
- 검사 `test_dispatch_branch_only_reserved_1094` — 변경 전 실패 → 변경 뒤 통과.

## 검사

test_wayfinder 498/498 · test_wayfinder_branches 35/35 · 전수 SWEEP 275파일 14633/14633 · unittest 839/839 · 실패 0 ·
공식 통합 단독 rc 0 · 재현 스크립트 rc 0.

## 함정

- 파이프(`… | tail`)의 rc 를 검사 rc 로 읽었다 — `unittest discover` 의 `FAILED (errors=3)` 를 통과로 보고 T1 을 커밋했다.
  커밋 내용과 근거는 스크립트 검사라 유효했지만, 실패를 뒤늦게 봤다. 판정 rc 는 명령 단독으로 받는다.
- `unittest discover -s master` 는 `master` 를 최상위로 잡아 하위 패키지(context_search·events·work) 상대 import 가 깨진다 —
  운영 main 에서도 같다. 스크립트형 `test_wayfinder*` 는 이 명령으로 0건 수집된다. 실패 장부에 열린 채 남는다.
- 공식 통합을 전수 sweep 과 동시에 돌리면 test_runner 의 #796 시간 의존 검사가 부하로 1건 실패했다 — 단독 재실행 통과.

최종 결과는 Redmine 마감 노트가 정본이다.
