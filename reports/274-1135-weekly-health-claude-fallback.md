# 274 — #1135 주말 건강도 배치의 claude 폴백 (⑥)

웨이파인더 #1117 의 작업 노드. #1130 판정표 ⑥(주말 배치 codex 단일)을 고친다.

## 원인

claude 호출기를 더하는 것만으로는 열리지 않았다. `judge` 는 호출기 밖 계열을 `excluded` 로 넘겼고, `llm_policy.eligible` 은 claude 를 agy·codex 둘 다 quota 일 때만 연다. `excluded`(#840 ② — 앞 재시도에서 진 계열)는 quota 로 세지 않으므로, 배치가 뺀 agy 때문에 claude 차례가 오지 않는다.

## 결정

- `llm_policy.eligible`·`next_lane` 에 `unavailable=()` — 호출부가 애초에 제공하지 않는 계열. 부르지 않고, 열림 조건(앞 클라우드 전부 quota)에서는 그 자리를 빼고 센다. 비우면 종전 그대로다.
- `health_check.judge` 는 예산이 있는 경로(배치)에서 호출기 밖 계열을 `unavailable` 로 넘긴다.
- `batch/health.execute_local` 은 codex 와 claude 두 호출기를 준다. claude 는 같은 격리 workdir 로 불러 도구가 Read·Grep·Glob 로 좁혀진다(`call_claude_why`, #825). agy 는 읽기 전용 강제가 없어 주지 않는다.
- claude 는 codex **quota** 뒤에만 연다 — 일반 오류·형식 실패는 종전처럼 그 파일 실패다(claude 한도는 마스터 작업 몫).
- 다른 호출부(lanes·context_synth·ontology.synth·revalidation)는 `unavailable` 을 넘기지 않아 불변.

## 검증

- test_llm_policy 9/9 — agy unavailable + codex quota → claude · error/format → None · excluded 는 종전(대조)
- test_health_check 39/39 — 배치 경로(agy 없음) codex quota → claude(family claude), error/format → claude 미호출
- test_batch 100/100 — execute_local 호출기 codex·claude(agy 없음) · claude 에 격리 workdir·호출 시간 상한
- test_lanes 49/49 · test_ontology_synth 64/64 회귀
- sweep 262파일 13723/13723 · unittest 741/741 · 실패 0 · 운영 쓰기·상용 LLM 0

## 남은 것

- 주말 배치는 여전히 꺼져 있다(`weekly_health`). claude 의 실제 quota 응답은 실측 없이 대역으로만 검사했다.

최종 결과는 Redmine #1135 마감 노트.
