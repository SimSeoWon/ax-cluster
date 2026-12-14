# 342 — #1093 웨이파인더 Root 지도 쓰기를 Root 단위 잠금으로 직렬화

- 일감: [#1093](http://192.168.0.57:8080/issues/1093) (마일스톤 9 - 버그/개선) · 분류: 버그
- 날짜: 2026-12-14 · 작성 계열: claude

## 무엇이 문제였나

웨이파인더 Root 지도 본문 쓰기는 #982 부터 잠금 없이 「읽기 → 계산 → update_issue(description)」다. 검수 확정
(`review`, #1050 T3)은 `node_guard`(노드 단위)만 잡는다. 같은 Root 에 두 쓰기가 겹치면 나중 쓰기가 옛 본문을 기준으로
덮어 앞 쓰기를 잃는다 — 두 호출 모두 `ok: True` 라 호출자는 모른다. 운영 유실 관측은 없었다.

## 재현

운영 main 코드 · 시험 지도 hud·inv Redmine 완료 · 두 스레드 `on_node_closed` 가 Root 를 읽은 뒤 쓰기 직전에 Barrier 로
맞물림 → 지도 hud 완료 · inv 차단(유실, rc 1). 일감 초안의 「관측 결과」는 바라는 결과였다.

## 사용자 결정

- 분류 버그 · 방식 안 1 — 모든 Root 지도 쓰기 구간에 짧은 Root 잠금(안 2 마감 경로만 · 안 3 review 전체 잠금 대신).
- D1 검사 격리: 검사 대역(rm 주입)에 lock_root 가 없으면 잠그지 않는다 — 같은 모듈 `_distributed_nodes` 규약.
  운영 경로는 모두 잠근다(MCP·단독 마감은 rm 없음 → 트윈 default_root, rm 을 넘기는 운영 호출자 review 는 lock_root 전달).
  스펙 문구 「rm 주입 여부와 무관」을 이렇게 좁혀 읽는 안으로 합의했다.
- D2: close_root 도 같은 잠금 안.
- 상세 건강도 검사 없이 진행.

## 바꾼 것 (커밋 c42d179)

- `wayfinder._root_lock` — `<트윈>/.root_locks/<Root>` flock. 같은 스레드 재진입은 통과(같은 프로세스의 두 번째 open 도
  flock 이 막으므로). `@_root_locked` 가 8함수(create_map·sync·register_node·apply_edit·claim·mark_verified·judge_impact·
  close_root)를 감싸고 `on_node_closed` 는 sync 구간을 잠근다. 모두 `lock_root` 키워드를 받는다.
- 순서 node_guard → Root → 상태 잠금. `review` 는 기본 마감 반영 훅을 `partial(on_node_closed, lock_root=lock_root)` 로 부른다.
- 시험 머지·통합 검사는 잠금 밖(마감 반영만 잡는다).

## 검사

- 새 검사 셋 + review 잠금 위치 검사 — 두 노드 동시 마감 보존 · 마감+선점 겹침 보존 · 잠금 위치(대역 생략·운영 default_root·재진입).
- test_wayfinder 504/504 · 전수 SWEEP 275파일 14639/14639 · unittest 839/839 · 실패 0 · 공식 통합 단독 rc 0 · 재현 rc 0.
- 운영 AXCluster 트윈: 전수 검사 전후 최상위 목록 동일 · `.root_locks` 생기지 않음.

## 함정

- `review` 검수 검사의 첫 confirm 은 Redmine 대역 실패로 마감 반영 전에 멈추도록 짜여 있다 — 잠금 위치 검사를 그 뒤에 두면
  거짓 실패가 난다. 성공한 재시도 뒤에 둔다.
- 재현 스크립트도 lock_root 를 넘겨야 잠금이 걸린다(대역 rm 규약) — 운영 트윈을 건드리지 않게 임시 디렉토리를 준다.
- 비범위: Redmine 서버 측 조건부 갱신(ETag) · 웹 UI 수동 편집 경합 — 이 잠금은 마스터 프로세스 사이만 막는다.

최종 결과는 Redmine 마감 노트가 정본이다.
