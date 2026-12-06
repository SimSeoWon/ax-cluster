# 289 — #1184 Python 리뷰의 코딩 컨벤션 지적 제외

- 일감: #1184 (마일스톤 9 - 버그/개선) · 분류 기존 기능 수정
- 커밋: e52fb42(T1 구현) · bf39fd9(T1 검사) · 04ca89e(T2 공백 · Fixes-Review: R665-2, R667-2)
- 수행: 이 세션 직접(사용자 2026-12-07 「1, A1」) · 건강도 재검사 생략

## 왜 (사용자 2026-12-07)

리뷰 4건(R663-1·R664-1·R665-2·R667-2)을 고치려다 「이번만 고쳐봐야 또 발생한다」로 범위를 근원으로 넓혔다.

| 실측 | 값 |
|---|---|
| 누적 Python 「코딩 컨벤션」 지적(리뷰 716회차) | 276 — applied 13(4.7%) · dismissed 178 · open 85 |
| 그중 test_*.py | 108 — applied 1 |
| ruff 0.17.6 E·W·F(임시 설치, 저장소·venv 무변경) | 567파일 25,998건 — E501 25,652 · E231 은 기본 규칙 밖 |

린터 일괄 도입은 이득이 작아(줄 길이가 거의 전부, 이번 공백 부류는 기본 규칙에 안 걸림) 비범위로 두고, 리뷰에서 Python 컨벤션을 뺐다.
작성 단계의 규범 스타일은 별 일감 #1185(PEP 8·PEP 257, 마일스톤 9 — 개선·확장).

## 무엇을

- `review_gen.drop_python_conventions` — 1절 표의 `.py` 행 제거, 헤더·구분선·C++ 행·다른 절 유지. 커밋·범위 리뷰 저장 직전(kind code)에 적용하고 지운 수를 로그.
- Python 프롬프트 한 줄(1절은 헤더만 · 스타일 의견을 2절로 옮기지 않음) · code 출력 예시에서도 컨벤션 행 제거.
- 하류(review_collector·fix_index·plan_generator·dismissal_candidates)는 저장본만 읽으므로 손대지 않았다.

## 리뷰 4건

- R663-1·R664-1: #1168 `8253f72` 에서 이미 해소 — 트레일러가 없어 open 이었다. `update_fix_status` applied + 그 커밋.
- R665-2·R667-2: `test_runner.py` 함수 목록 쉼표 뒤 공백 — 04ca89e 트레일러.

## 검사

- test_review_gen 142/142(골든 해시 3개는 의도된 변경으로 갱신 — 실패를 보고하고 사용자 승인 「1」 뒤) · test_python_commit_review OK · test_review_range 98/98 · test_runner 493/493
- master.sweep: SWEEP 265파일 · 13943/13943 통과(형식 A·B) · unittest 758/758 · 실패 파일 0개

## 남은 것

- 기존 open Python 컨벤션 지적 85건 일괄 dismissed — 마감 뒤(사용자 결정)

최종 결과는 Redmine 마감 노트에 있다.
