# 422. 원격 브랜치 공용 git 모듈 (#1375)

> 2026-12-23 · 웨이파인더 #1314 노드(리포트 421 의 N1) · 건강도 리팩터(동작 불변)
> 기준선 `1347cf5` · 최종 결과는 Redmine 마감 노트

## 무엇을 했나

웨이파인더와 골조 분산이 따로 갖고 있던 git 동작 셋을 `master/git_branches.py` 로 모았다.

| 공용 함수 | 부르는 곳 |
|---|---|
| `create_branch` — 있으면 손대지 않는다 | `wayfinder_branches._create` · `work/subbranch.create` |
| `merge_one` — `--no-ff`, 실패하면 되돌린다 | `wayfinder_branches._merge` · `work/review.integrate_durables`(머지 네 자리) |
| `delete_branch` — 확인한 팁일 때만 지운다 | `wayfinder_branches.prune_remote` · `work/review.prune_merged_subbranches` · `work/cleanup._push_delete` |

`review.py` 가 `.33` 에 배달되므로 새 모듈도 요청자 배달 목록에 넣었다.

## 통째로 합치지 않은 이유

두 경로는 커밋 신원(`AX Master` / `ax-cluster`) · 시간 제한(없음 / 120초) · 실패 방식(예외 / 사유) ·
쓰기 가드 · 머지 폴더 관리가 다르다. 그래서 git 실행 함수를 부르는 쪽이 넘기고, 이 차이는 각 경로에 남겼다.
새 모듈은 표준 라이브러리만 쓴다 — 웨이파인더가 분산작업을 import 하지 않는다는 결정(2026-11-29)을 지킨다.

## 동작 보존을 어떻게 쟀나

`tests/e2e/1375/k1_compare.py` 가 기준선 코드와 지금 코드를 같은 시나리오 48개로 돌린다. 커밋 시각을 고정해
결과가 같으면 해시까지 같다. 원격 브랜치 · 커밋 신원과 글 · 반환값 · 로그 · 남은 머지 폴더의 상태를 비교한다.

- 옮긴 뒤 차이 0.
- 도구 자체의 확인: 신원 · 가드 · 대조 삭제 · 충돌 되돌리기 등을 일부러 바꾼 사본 13개를 잡았다(T1 커밋 글과 노트의
  「14개」는 잘못 센 것이다). 대조 값만 뺀 사본 2개는 차이가 나지 않았다 — git 이 로컬 추적 값으로 대신 대조해서
  이 시나리오에서는 결과가 같고, 대조를 완전히 뺀 사본은 잡힌다.
- 첫 판은 충돌 되돌리기를 뺀 사본을 놓쳤다. 남은 머지 폴더를 보지 않았기 때문이고, 비교 대상에 넣어 고쳤다.

## 남겨 둔 것

- 팁을 대조하지 않는 원격 삭제 3곳: `review.apply_branch_cleanup` · `attempt.apply_remote_cleanup` · `cleanup.apply_remote`.
  대조를 넣으면 동작이 바뀌므로 이번 범위 밖이다. 리포트 421 은 분산 쪽 원격 삭제를 이보다 적게 적었다.
- `review_work` 와 `finalize_work` 안의 push 방식이 아닌 work 용 단일 머지.
- 0 으로만 된 해시를 넘기면 git 은 만들기를 「삭제」로 읽는다. 지금 부르는 두 곳은 push 전에 커밋이 있는지 확인해
  막는다. `create_branch` 를 새로 부를 때도 `before_push` 에서 확인해야 한다.
