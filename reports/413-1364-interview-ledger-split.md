# 413 — #1364 interview_ledger 구조 위반 4건 정리

일감: [#1364](http://192.168.0.57:8080/issues/1364) · 분류 건강도 리팩터(동작 보존) · #1341 마감 구조 증감 「기존 위반 4」

## 왜

#1341(pre_tool_guard 4분할) 마감 구조 증감이 남긴 기존 위반 4건이 모두 `master/interview_ledger.py` 에 있었다:
`ask` 분기 복잡도 43 · `_stop_check` 66 · 중복 블록 둘(import 머리 · `_save`/`_locked`). 인수인계서의 「judge_bash 등」은
틀린 기록이었다(재계산 결과 4건 모두 이 파일).

## 정한 것 (사용자)

- 경계: ① `ask` 보조 함수 ② `_stop_check` 보조 함수(카운터 하나로) ③ `_save`/`_locked` 공용 모듈 + 네 모듈 래퍼 ④ import 머리는 범위 밖.
- 동작 보존 = 기존 검사 무변경 + 분할 전후 차분 + 구조 지표 셋 다.
- 상세 건강도 검사(상용 LLM)는 돌리지 않음.
- T4 도중 결정(2026-12-23): 분할 뒤 파일이 상한 800 을 넘어(797 → 821) Stop 판정 본체를 `master/stop_judge.py` 로 옮김.

## 한 일

| 태스크 | 커밋 | 내용 |
|---|---|---|
| T1 | `6fe48d0` | `tests/e2e/1364/` — K1 시작 리비전 모듈을 `git show` 로 불러 같은 무작위 연산에 돌리는 차분 · K2 네 모듈 `_save` 바이트·잠금 이름 · K4 구조 지표 |
| T2 | `ff1dea1` | `master/json_state.py`(`write_json`·`locked`) · 네 모듈 `_save`/`_locked` 를 래퍼로 · `test_json_state` 23건 · checks.json |
| T3 | `ef6d1af` | `ask` → `_ask_item`·`_ask_approval`·`_ask_spec_body`·`_ask_lightweight`·`_ask_store` |
| T4 | `5bbd70a` | `_stop_check` → `_stop_context`·`_stop_early`·`_stop_post_e2e`·`_stop_reason`·`_count_block` · `stop_judge.py` 이동(장부 끝에서 같은 이름 재노출) |
| T5 | (이 커밋) | README 줄 · 이 리포트 |

## 실측

- K1 차분: 시퀀스 400 · 연산 13,970 · 다름 0 — 경로별: ask 정상 1,251 · 경량 통과 45 · 답 판정 정상 350 ·
  stop_check post-e2e 차단 924 · 미처리 답 107 · 진행 307 · 답 대기 197 · 멈춤 125 · 상한 29 · 일감 없음 712 · 판정 900
- K2 바이트 동일 4/4(잠금 파일 이름 포함)
- K4 함수 지표·중복 ④·신규 위반 0 · `interview_ledger.py` 비어 있지 않은 줄 797 → 724

## 함정

- 같은 파일 안 분할은 함수 머리·docstring 만큼 파일 줄 수를 늘린다. 시작이 상한 바로 아래(797)면 함수 지표를 고치는 순간
  파일 지표가 새로 터진다 — 착수 조사에서 파일 줄 수 여유도 함께 볼 것.
- `stop_judge` ↔ `interview_ledger` 는 서로 이름을 쓴다. 장부는 끝에서 판정 이름을 다시 노출하고, `stop_judge` 는 장부 import 를
  맨 끝에 둬서 어느 쪽을 먼저 불러도 순환이 풀린다. 장부 함수는 `L._locked` 처럼 호출 때 속성으로 읽어 검사의 바꿔 끼우기가 그대로 먹는다.
- 검사가 `L._guard_notice` 를 바꿔 끼우므로 입구 `stop_check`·가드 고지는 장부에 남겼다.
- 차분 입력은 처음에 거절 경로만 돌았다(ask 정상 8건). 경로별 건수를 찍어 보강했다 — 「다름 0」만으로는 경로를 지났는지 모른다.

최종 결과는 Redmine 마감 노트.
