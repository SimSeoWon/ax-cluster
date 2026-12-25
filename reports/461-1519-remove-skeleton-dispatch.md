# 461 — 옛 골조 방식의 파견 쪽 코드를 지웠다 (`#1519`)

지도 `#1314` 의 노드. 앞 노드 `#1518` 이 골조로 등록하는 입구를 닫아, 파견 쪽의 옛 코드는 부르는 곳이 없었다.

## 지운 것

- 파일째: `master/work/` 의 `decompose`·`distribute`·`batching`·`norms`·`failures`·`heuristics`·`porting`, 그 검사 7개,
  측정 스크립트 3개(`bench_skeleton`·`bench_skeleton_codex`·`bench_lane_codex`), `ax-infer` 스킬.
- 옛 부분만: `infer`·`wcommit`·`revise`·`runner`·세션 1 실행기의 골조 갈래와 커밋 전 검사, `register` 의 골조 인자,
  `skeleton`·`skeleton_gate`·`generate` 의 골조 생성·빌드 게이트, `twin_base` 의 동결 원본 읽기 2개, `llm_policy` 의 실패 표지 3개.
- `ax-infer` 는 배달 목록에서 빼고 지울 스킬 목록에 넣었다. 다음 배달 때 워커에서도 지워진다.

## 바뀐 동작

- 하위 티켓이 없는 태스크는 워커에 보내지 않고 이유를 남긴다. 세션 1 실행기도 티켓 번호가 없으면 `BLOCKED` 로 끝낸다.
- 티켓 태스크의 지시문과 파견 결과는 지우기 전과 같다.

## 남긴 것

- `layer1`·`skeleton` 의 선언 비교: 로컬 모델이 쓴 본문을 클라우드로 다시 보는 경로가 쓴다. 그 경로가 동작하지 않는
  것은 `#1520` 이다.
- `skeleton_gate` 의 빌드 타깃 이름·`Build.bat` 경로: `plan_build` 와 `build_local` 이 쓴다.
- 요청자 도구의 명세 칸 `source_files`, 재작업 등록 인자, `followup`·`review`·`advance_work`·`finalize_work`: 머지·마감 쪽 노드 몫이다.
- 큐의 옛 작업 기록, 지난 리포트와 닫힌 마일스톤 문서.

## 확인

- K1 `tests/e2e/1519/k1_dispatch.py`: 티켓 파견 결과를 지우기 전 저장분과 비교하고, 티켓 없는 태스크가 워커에 가지 않는지 본다.
- K2 `tests/e2e/1519/k2_removed.py`: 지운 이름 178개를 부르는 코드가 없다. 같은 판정이 지우기 전 코드에서는 158곳을 잡는다.
  지시문은 마스터와 세션 1 실행기 모두 글자까지 같다.
- 임시 큐와 가짜 워커로 돌린 시험이다. 실제 워커에는 보내 보지 않았다.

## 플랜 목록 밖에서 고친 것

`master/work/__init__.py`·`test_review`·`test_declarations`·`git_paths_rule`·`twin_base`·`llm_policy` 와 그 검사, `README.md`.
자동 로드 문서 문장 6곳과 함께 보이고 동의받았다.

최종 결과는 Redmine 마감 노트에 있다.
