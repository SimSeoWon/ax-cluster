# 334 — #1241 무변경 마감 본 실행 직접 회귀 (H7 판정 10)

일감: #1241 (웨이파인더 Root #1233 · 노드 P1) · 시작 리비전 `a9144bd` · 분류 기존 기능 수정(검사 보강) · 전략 C0 국소 개선(상세 건강도 검사 생략, 사용자 선택)

## 무엇을 더했나

`master/test_issue_flow.py` 에 `_no_code_live(when)`(verify 분류 · C2 「실측 대기 — 실측: <when>」 일감) 과 `t_finish_no_code_live_1241`(검사 9). verify·커밋 0 일감을 `issue_flow.finish(confirm=True)` 로 끝까지 돌린다 — `_finish_no_code` → `finish_no_code_record` → `_release_lock_text`(#1240).

| 경우 | 확인한 것 |
|---|---|
| ① 「실측: 마감 뒤」 | 닫힘 · `verify_held` · `lock_released` 아님 · `IL.verifying` 에 C2 · 노트 「잠금 실측 점유(C2)」 · 다른 일감 `acquire` → `verify_pending` |
| ② 「실측: #1300」 + #1193 이 넘긴 C5 | 해제 · 넘김 장부 #1300 에 C2 · #1193 실측 점유(C5) · 넘겨받기 소비 · 노트 두 줄 |
| ③ `issue_lock.release` 바꿔치기 실패 + 넘겨받을 C5 | `ok`·`closed`·`lock_released` 거짓 · `why` 에 사유 · 맵 미호출 · 노트 「잠금 해제 실패 — …」·「열어 둔다」·「완료」 아님 · 넘겨받기 미소비 · 활성 잠금 그대로 |

제품 코드는 바꾸지 않았다(diff 는 테스트 파일 하나). 세 경우 모두 첫 실행에 통과 — 현재 코드가 판정 10 이 묻던 계약을 지킨다. 해제 실패는 본 실행에서 자연히 만들 수 없어 바꿔치기로 유도했다(사용자 결정) — `_release_lock` 이 함수 안에서 `issue_lock` 을 import 하므로 `patch.object` 가 먹는다.

## 검사

| 검사 | 결과 |
|---|---|
| 기준선(`a9144bd`) 회귀 6종 | 179 · 241 · 343 · 433 · 89 · 62 |
| 변경 뒤 | 179 · **250**(새 검사 9) · 343 · 433 · 89 · 62 · rc0 |
| `master.sweep --changed` | 9파일 1187/1187 · unittest 21/21 · 실패 0 |
| 전수 `master.sweep`(AX_PROJECTS_ROOT 지정) | 272파일 · 14485/14485 · unittest 826/826 · 실패 0 |
| 공식 통합 | Ran 271 · OK |
| pystatic | pyflakes·import·mypy 차단 0 |

## 남은 것

- #1235 판정 10 은 이 검사로 근거가 생겼다 — 재검증 때 「맞음」 근거로 쓴다.
- 재기동·배달 대상 없음(테스트 파일만).

최종 결과는 Redmine #1241 마감 노트.
