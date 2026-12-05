# 현재 AX 작업 인수인계

> 세션 체크포인트(Claude, 2026-12-05 16:52 KST). 한 벌로 덮어쓴다 — 지난 일감의 결과·근거 정본은 Redmine 노트와 reports/다.
> 이번 갱신에서 그동안 쌓인 마감 절을 걷어 냈다(`test_handoff_size` 「마감 절 2건」 실패 해소). 걷어 낸 내용은 각 일감 노트·리포트 243~265 에 있다.

## 방금 끝난 것 — #1114

- **#1114**(버그) — 리뷰 큐 `classify` 가 `QUOTA_MARKERS` 를 단순 비교해 실패 사유 속 커밋 해시(`…ab429cd1`)를 사용량 한도로 읽던 것.
  한도 판정을 `revise.quota_exhausted` 에 맡기고(429 는 limit·quota·too many·retry 문맥과 함께일 때만), `llm_cooldown.LIMIT_RE` 에서도
  맨 429 를 뺐다(해시 때문에 걸리던 1시간 쿨다운 → 600초). 커밋 `4eea46e`. test_review_queue 82/82 · test_llm_cooldown 18/18 ·
  test_review_range 20회 반복 실패 0. 체크리스트 C4(공식 통합·전수 실패 0)는 사용자 결정으로 제외 — 실패 2건이 `main` `79ca01a` 에도 있던 것.
  wrapup 1차: `ax-task-queue` 16:42:00 · `ax-projects` 16:42:05 재기동, 판정 깨끗. 배달은 이 인계서 커밋 직후, 결과는 #1114 마감 노트.
- **#1127 등록(버그, 착수 전)** — `test_diagnostic_store` 동시 첫 기록에서 `PRAGMA journal_mode = WAL` 이 `database is locked`.
  전수(`master.sweep`)에서만 걸렸고 공식 통합에서는 이번에 통과 — 간헐인지 미확인.
- **#1128 등록(검증, 착수 전 — 2026-12-12 측정 예정)** — 코드모드 토큰 사용량 비교: 켜기 전 2주(11-25~12-05 오후) 대 켠 뒤 1주.
  일감 단위(플랜 시작~`issue_finish` 확정) · 시작 문맥 크기 구간·분류별 · 캐시 쓰기·출력·캐시 읽기·호출 수와 비용 환산.
  #1114 한 건 실측(캐시 읽기 7.1M · 호출당 문맥 약 55k)은 비교 8건(9.5~28.7M)보다 작았지만 원인은 주로 새 세션의 짧은 문맥 —
  코드모드는 REPL 결과 수신 호출로 호출 수를 늘렸다(129 대 28~84). 구간 경계·비용 가중치는 착수 때 사용자와 정한다. 측정 스크립트는 휘발 — 다시 만든다.

## 운영 상태 (말하기 전에 재조회)

- 작업 잠금 없음. 마스터 마지막 담당 `claude`(2026-11-28 기록) · 워커 전역 지휘자 `claude`(state, 2026-12-01). `get_orchestration_tool` 로 재조회.
- 코드모드(`CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1`)가 네 대(.57·.2·.33·.43) `~/.claude/settings.json` env 에 상시 켜져 있다(사용자 2026-12-05).
  백업 `settings.json.bak-20261205-codemode`. 무인 `-p` 경로·워커·AX 코드 무변경. 근거 리포트 265 · Root #1121.
- 주말 건강도 검사는 꺼져 있다 — `batch.weekly_health: true` 인 프로젝트만 돈다. 사용자가 켜라고 할 때만 켠다. 검증 전 전체(약 300개) 검사 금지.
- ModularStage 로 마운트를 바꿀 때 매시 36분쯤 정시 배치를 피한다.
- 웹 「코드 건강도」 `http://192.168.0.57:8103/health-check` · H 번호 확정·오판은 `health_set_state_tool`(사람만 확정).

## 남은 정리 (지우지 않았다 — 사용자 결정)

- `/tmp/ax-pinned-0h4pbdu2`(`AXCluster/repo` 의 worktree 로도 등록) — 09:32 회차 강제 종료 잔재.
- 임시 작업 트리 `/home/sim/ax-handoff-1097.047Svq0i`(detached `d8a149e`) — 내용은 main 에 모두 들어갔다.
- stash `b60442d4…`(#938 리서치 파일 4개, 사용자 승인 보관) · `/home/sim/ax-1097-report.DozwTcVu/`(#1097 pstack 리포트 보관).

## 미등록 후보 (등록·처리 여부 사용자 결정)

- `master/health_check.py` `_complexity` 가 `ast.walk` 로 중첩 함수·클래스·람다 본문까지 바깥 함수 복잡도에 합산한다(agy 지적, 코드상 맞음).
- 저장된 「확인」 진단 5건(`master/context_search/paths.py` 4 · `master/diagnostic_store.py:203` 1)이 실제 결함인지 사람 대조 전.
- `.2`·`.33` Claude Code 자동 업데이트가 뒤처진 원인 미조사(#1125 에서 `.33` 만 수동 갱신).
- 완료 노드 아래 새 노드 → 조상 재검증이 양방향 성장에서 매 단계 따라붙는다(#1096 과 겹치는지 확인).
- 백그라운드 작업 알림이 입력 장부에 사용자 입력으로 기록된다 · 인터뷰 멈춤 관문(Stop 훅)과 「스펙 쓴 턴은 멈춘다」 규칙의 충돌.
- 자동 로드 문서 후속 둘(층3 서술 · 레인 순서) — 자동 로드 문서라 동의 대상.

## 이어지는 관측 (재조회 필요 — 이번에 판정하지 않음)

- #1109 주말 건강도 첫 정규 실행 결과 · #1059 상주별 재기동 대기는 오늘 #1114 wrapup 에서 처음 실측(ax-task-queue←ax-dispatch 대기, 깨끗).
- #1050 P4 원격 착수·제출·검수: 워커 Gitea `wayfinder/*` push 권한 · 원격 지휘자 지시문 동작 미실측 — Root #1008 P5(두 워커 병렬 실증) 대기.
- `ax-indexer` 30분 timeout 회차·#971 개명 합성 · #964·#966 `ax-batch` · agy 처리량 · #942 relay 한도 · #943·#950 로그 줄.
- Root #741 남은 구멍: claude 비대화형 운영 호출 session_id 실측 미발생 · ax-gemini 경로 · 원인 모름 세션 1,269(원본 없음).
- 리뷰: 각 일감의 해시별·종합 리뷰는 도착하는 대로 그 일감 노트로 붙는다. 미처리 R 번호 #929·#930·#931·#934·#829·#942 노트.

## 운영 계약 (놓치기 쉬운 것)

- 일감 흐름: `plan_start_tool` → 인터뷰(분류→조사→명세→재현→파급→스펙) → 플랜 제안·동의·등록 → `issue_start_tool`(`.ax-issues/<N>` worktree)
  → 태스크 마킹 → `issue_finish_tool` → `master.issue_wrapup <N>`(재기동 → 인계서 대기 rc 2 → 인계서 커밋·push → 재실행으로 배달·정렬).
- 검사 실패는 `check_result_tool` 로 적고 `plan_start_tool` 판정을 본다 — `stop`(변경 밖)이면 고치지 않고 보고한다.
- worktree 에는 `.venv` 가 없다 — `/home/sim/ax-cluster/.venv/bin/python`, `AX_PROJECTS_ROOT=/home/sim/ax-cluster`(worktree 경로를 주면 test_sandbox 실패).
- 운영 저장소에 다른 세션의 미커밋 파일이 있으면 `issue_start`·`issue_finish` 가 거절된다 — 내용을 보고하고 묻는다.
- 웨이파인더: Root 는 작업 영역이 아니다(할 일은 노드 추가) · 노드는 모두 Root 직속 · 맵은 목적지+첫 노드로 시작해 양방향으로 자란다.
  바닥 쪽 프리필은 판정표 없이 마감 거절 · 노드 마감 응답 `map.next.say` 를 보고에 싣는다. 노드는 `wayfinder_claim_tool` 로 선점.
- #979·#980: 검색 로그에 일감 스냅샷이 남는다 · `master.search_usefulness` 자동 「후보」 79건 — 확정은 사람만(`rag_label_tool`).
- #211: 검색 가중치는 정답 집합(`reports/203-211-ground-truth.tsv`) 위에서만 · 리포트 203 개선안 5건은 운영 변경 전 사용자 결정.
- `.2` 시계가 마스터보다 약 20초 늦다 — 병렬·로그 상관은 마스터 시각으로.
- ⑦ 전진·finalize·파괴적 Git·자동 로드 문서 변경은 기존 사람 게이트를 따른다.

## 바로 다음 작업

- **다음 일감은 사용자 선택** — 진행 중 일감·잠금 없음. 다른 일감은 착수하지 않는다.
- **#1128 은 2026-12-12 이후** 사용자가 「진행해」 하면 시작한다(그 전엔 코드모드 구간 표본이 모자란다).
- 열린 일감(아이디어 버킷 제외):
  - 버그/개선: #1127 · #977 · #1056 · #1057 · #1058 · #1060 · #1092 · #1093 · #1094 · #1096
  - 개선·확장: #1128(12-12 측정) · #1117 · #1095 · #941 · #272 · #326 · #738 · #858 · #935 · #968 · #978 · #1007
- 세션 시작: `ax-handoff` → `get_orchestration_tool` 의 `issue` 확인 → 이 문서와 실제 상태 대조.
