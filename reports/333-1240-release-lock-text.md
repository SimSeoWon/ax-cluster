# 333 — #1240 잠금 해제 뒤 처리 공통화 (H7 판정 04)

일감: #1240 (웨이파인더 Root #1233 · 노드 P1) · 시작 리비전 `eba9f5f` · 분류 기존 기능 수정 · 전략 C0 국소 개선(상세 건강도 검사 생략, 사용자 선택)

## 무엇을 바꿨나

두 마감 경로 — 코드 변경 `_finish_lock_text` 와 코드 무변경 `finish_no_code_record`(둘 다 `master/issue_record.py`) — 가 각자 구현하던 「`_release_lock` → 실패 「해제 실패 — 사유」 / 실측 점유 `VERIFY_LOCK_TEXT` / 일반 해제 문구 → `pass_handover` 인계 줄 「\n- 」」를 `_release_lock_text(lroot, n, *, why, plain, log, done, problems, by, live) -> (released, text)` 하나로 모았다.

- 해제 이유 `why` 와 일반 해제 문구 `plain` 은 경로별 인자다(사용자 결정 — 무변경 노트의 「해제(finish)」 와 코드 변경의 「해제(finish) — 다음 일감을 시작할 수 있다」 를 그대로 둔다).
- 대역 실행·잠금 기록 없음·등록 실패 분기는 제자리(해제할지는 호출자가 정한다).
- 무변경 경로는 돌려받은 `released` 로 닫기를 정한다 — 종전과 같다.
- 호출자 시그니처 무변경. `issue_record.py` 436 → 444줄.

## 동작 보존 확인

옛 코드(`eba9f5f`, git archive 로 따로 풀어 import)와 새 코드에 같은 입력을 주고 비교했다 — `_finish_lock_text` 문구 · `finish_no_code_record` 노트의 잠금 문구·`closed`·`lock_released`(성공·해제 실패) 세 경우 모두 같다.

직접 회귀 `t_release_lock_text_1240`(검사 7): 해제 성공 · 실측 점유 · 인계 줄 · 해제 실패(인계 줄 없음·넘겨받기 미소비) · 두 경로 문구 · 무변경 해제 실패 → 열어 둔다.

## 실수

- 플랜 등록 전에 사용자 답을 결정 기록 도구로 먼저 소비해 `plan_set` 이 「같은 턴의 사용자 답변이 이미 처리됐다」로 거절됐다(쓰기 0). 재승인을 받아 등록했다 — `plan_set` 은 답을 직접 받는다.
- 스펙 영역 첫 기록이 템플릿 제목(초반 분류·관측 결과·열린 결정) 누락으로 거절됐다 — 승인받은 내용을 `docs/issue-spec.md` §2 제목으로 옮겨 다시 썼다.
- 직접 회귀 첫 실행에서 기대값 오기 2건(인계 줄 접두 「실측 넘김: 」 · 무변경 노트의 「· 잠금 」 형식) — check_result 기록, 판정 resume, 기대값만 정정.

## 검사

| 검사 | 결과 |
|---|---|
| 기준선(`eba9f5f`) 회귀 6종 | 172 · 241 · 343 · 433 · 89 · 62 |
| 변경 뒤 회귀 6종 | 179(새 검사 7) · 241 · 343 · 433 · 89 · 62 · rc0 |
| `master.sweep --changed` | 55파일 3420/3420 · unittest 215/215 · 실패 0 |
| 전수 `master.sweep`(AX_PROJECTS_ROOT 지정) | 272파일 · 14476/14476 · unittest 826/826 · 실패 0 |
| 공식 통합 | Ran 271 · OK |
| pystatic | pyflakes·import·mypy 차단 0 |

## 남은 것

- C5: 재기동 뒤 ax-task-queue·ax-projects 기동 확인 — 마감 뒤 실측.
- H7 남은 판정: 10 회귀 기준(모름).

최종 결과는 Redmine #1240 마감 노트.
