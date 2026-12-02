# #1104 agy 기본 모델 교체 — gemini-3.8-flash-medium → gemini-4-neon-medium

#1103 실물 실행에서 agy 3/3 이 `model absent from agy models (aliases rejected): gemini-3.8-flash-medium` 으로
실패한 것을 분리한 버그다. `issue_start_tool` 응답 `repo=/home/sim/ax-cluster/.ax-issues/1104`, `start_rev=bba3872`.

## 원인

- agy CLI 카탈로그에서 `gemini-3.8-*` 가 빠지고 `gemini-4-{neon,carbon,hydrogen}-*` 가 들어왔다. 마지막 agy 성공
  2026-12-01 00:30:42(usage_log review), 첫 실패 2026-12-01 23:06:54(journalctl — 합성·층2 동시).
- 우리 코드 회귀가 아니다. #830(`e6033ba`)의 명시 정본 모델·별칭 거절 정책은 설계대로 막았고, 값이 낡았다.
- 영향: 기본 모델을 쓰는 agy 자동 호출 전부(층2·컨텍스트 합성·리뷰 큐·health_check) + 워커·`.33` 에 배달된
  `backends.agy_model` + `gemini_report` 의 Argon 한도 폴백 상수.

## 결정 (사용자 2026-12-03)

- 정책은 유지하고 값만 바꾼다. 실측 비교 없이 **neon** 으로 정했다(추천했던 3종 실측은 하지 않음).
- 「아르곤 이제 안 써 — 네온으로 통일」 — 기본 `gemini-4-neon-medium`, 폴백 상수 `gemini-4-neon-high`.
  Argon 경로 걷어내기는 **#1105** 로 뗐다.

## 변경

- `305388b` — `master/agy_models.py` `DEFAULT_MODEL` · `master/work/gemini_report.py` `ARGON_FALLBACK` ·
  배달 스킬 `ax-gemini`·`ax-work` · `client/runtime/session1_conductor.py` 설명 · `master/README.md` ·
  테스트 8개 대역 카탈로그·기대값(3.8 flash medium/high/low → 4 neon medium/high/low, 라벨 동일 매핑).
  agy 라벨 변환 `agy_model_id('Gemini 4 Neon (Medium)') = gemini-4-neon-medium` 확인.
- `cd2f729` — 공식 통합에서 잡힌 `master/test_context_synth.py` 대역 라벨 4줄(대상 목록 밖 → 보고 → 사용자 승인으로 추가).
  남은 `gemini-3.8` 참조는 `reports/` 이력 문서와 `test_usage_dashboard.py` 의 파싱 데이터뿐(통과).

## 검사

- 재현(교체 전, main `bba3872`): `call_agy_why('Reply with OK.')` → model absent · out None · 상용 0.
- 영향 테스트: agy_models OK · gemini_report 122 · runner 475 · usage_sink 35 · review_runner 200 ·
  usage_cli_paths 57 · review_queue 80 · usage_accounting OK · skill_conventions 54 · context_synth 285.
- 공식 통합: 1차 Ran 197 실패 1(test_context_synth) → 수정 뒤 Ran 235 OK 실패 0(29.4초).
- 실호출(worktree 코드): `call_agy_why('Reply with exactly: OK')` → `'OK\n'` · usage_log 02:13:28 lane agy ·
  model gemini-4-neon-medium · rc 0 · 입력 17,328 토큰(agy 시스템 프롬프트 포함).
- health_check 재실행 `--base f4ef159`: 미러 HEAD 가 `bba3872` 로 전진해 대상 5(#1103 파일 포함) · **agy success 5** ·
  codex·claude 0 · 163.7초 · success 기록. 판정은 전부 「의심」(확인 0).

## 발견 (가설 — 범위 밖)

- agy 가 `master/health_check.py:187` `_complexity` 를 지적: `ast.walk` 는 하위 트리 전체를 평탄하게 돌므로 중첩 함수·
  클래스·람다에서 `continue` 해도 그 본문 노드가 바깥 함수 복잡도에 합산된다. 코드를 읽으면 지적이 맞다 —
  #1103 의 지표 계산 결함 후보(잠정 임계치라 영향은 「의심」 과다). 별도 처리 여부는 사용자 결정.
- `gemini-4` 계열 간 품질·속도는 재지 않았다. 이번 5파일 판정은 파일당 19~42초.

최종 결과는 Redmine 마감 노트.
