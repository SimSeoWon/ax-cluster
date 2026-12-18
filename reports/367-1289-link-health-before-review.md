# 367 — #1289 기존 일감 연결: H 먼저 잇고 실패면 리뷰 항목 쓰기 0

주간 플랜 P29(`master/context_synth/review_tickets.py`) 대응. 2026-12-19.

## 무엇이 틀렸나

`create_review_tickets(issue=N)` → `link_review_items` 는 #1274 ② 사용자 결정으로 「전부 아니면 무」다(ok:false = 쓰기 0).
#1281 T2(84928dc)가 확정 H 연결을 더하면서 R 상태를 먼저 저장(`FX._save`)한 뒤 H 를 이었다.
H 연결이 실패하면 ok:false 인데 R 은 이미 연결됐고, `linked` 에 실패한 H 가 남아 `health_failed` 와 모순됐다.

## 조사로 좁힌 범위

P29 의 지적 셋 중 이것만 남았다.

- 묶음(subject) 경로의 유효분 생성 — #1274 의도 동작(`test_bundle_rejects_concluded_1274`). 결함 아님.
- items 형식 검사 순서 — #1274 R906-5 가 이미 고쳤다.

## 재현 (main c0dc666 · 임시 색인)

항상 실패하는 H 연결 대역으로 `create_review_tickets(["H4","R2-3"], issue=31, confirm=True)`
→ ok False · linked [H4, R2-3] · health_failed [H4] · R2-3 accepted·#31 저장 (rc 1).

## 고친 것

| 커밋 | 내용 |
|---|---|
| 133f174 T1 | 거절 0건이면 확정 H 를 먼저 잇고, 하나라도 실패하면 R 을 저장하지 않는다. linked = 실제로 쓰인 H · health_failed = 실패 H · not_linked = 저장 안 한 R · reason 에 「저장하지 않았다」 |
| 3d21176 T2 | 회귀 검사 `test_health_link_failure_writes_no_review_1289` — 옛 코드에서 rc 1, 지금 통과 |

## 남는 것 (비범위)

- H 쓰기를 되돌리는 함수가 없다. H 여러 개 중 앞서 성공한 것은 남는다 — 응답 linked 에 드러난다.
  사전 `linkable` 검사를 통과한 뒤의 실패라 경합·저장 실패에서만 생긴다.
- 묶음 경로 · 단일 H 생성 경로(`_link_health` 361행)는 손대지 않았다.

## 검사

- `master/test_review_tickets.py` 22건 OK
- 전수 `master.sweep` 279파일 · 14973/14973 · unittest 899/899 · 실패 0
- 공식 통합 검사 rc 0

최종 결과는 Redmine 마감 노트.
