# 현재 AX 작업 인수인계

> 세션 체크포인트(Claude, 2026-12-05 22:44 KST) — 토큰 소진으로 사용자가 세션을 마감했다. 지난 일감의 결과와 근거는 Redmine 마감 노트와 reports/에 있다.

## 방금 끝난 것 — #1117 웨이파인더 아홉 노드

- #1129(P1 골 쪽): 리포트 268 `a51f92a` — 세 길의 성공 기준.
- #1130(P2 바닥 판정표): 리포트 269 `3be1983` — 틀림 7 · 맞음 2 · 모름 1(⑨a `AXCluster/health_rules.yaml` 미사용 잔존 — 실재함, 앞선 「없음」은 오판).
- #1131(작업, ① 수정): `0d9e36a`·`9061311`·리포트 270 `ba2e003` — `health_check.search_warnings` + 검색 두 입구(`mcp_server._search_context`·8103 `routes._api_search`) 응답에 `health_warnings`(확정만, 실패는 `health_warnings_error`). 전략 국소 개선(H4 `mcp_server.py` 의심 — 재검사 안 함). ax-projects·ax-task-queue 재기동 깨끗. 마스터 MCP 검색은 다음 세션부터 새 코드.
- #1132(작업, ② 수정): `13963a0`·`4b46215`·리포트 271 — 플랜 제안 진단 지적에 `note`(확정: 모방 금지 · 의심: 「모델의 예측 — 확정 아님」), `strategy_ask` 항목 「say — note」. 공유 say·전략 비교 키 불변.
- #1133(작업, ③ 수정·⑧ 정정): `749996c`·리포트 272 — 확정 H 사실 기록을 lane 프롬프트(한글 블록)·지휘자 지시문(ASCII, Windows 는 `job.json` `health_marks` → 런처 같은 글자)·노드 티켓 GET `health_warnings` 에 싣는다. 확정 없으면 글자 불변·실패는 `[dispatch]` 로그. ⑧ 은 노드 티켓이 본문 C0 로 이미 전달 · `register_work` 엔 전략 없음 → 판정 정정(#1130 노트). ax-task-queue·ax-projects 재기동 깨끗.
- #1134(작업, ⑦ 수정): `1ccfae4`·리포트 273 — 오판 쓰기를 `marks` 하나로. `health_check.dismiss` 는 `set_state(dismissed)` 경유(응답에 H 번호 `id`), `dismissals` 표·쓰기·읽기 제거(운영 기록 0건 실측). MCP 도구 이름·인자 유지. ax-task-queue·ax-projects 재기동 깨끗.
- #1135(작업, ⑥ 수정): `c4c1a42`·리포트 274 — `llm_policy` 에 `unavailable`(호출부가 제공하지 않는 계열, 열림 조건에서 빼고 셈) · `judge` 는 배치 경로에서 호출기 밖 계열을 unavailable 로 · 주말 배치 호출기 codex + claude(격리 workdir, Read·Grep·Glob). codex quota 뒤에만 claude. 배치는 여전히 꺼져 있다.
- #1136(작업, ⑤ 수정): `3f78b16`·리포트 275 — `siblings_of` 형제 = 부모 목록 완전 일치 ∪ 첫 부모 같음(`ENGINE_BASES` 4종 제외). 인터페이스만 공유는 형제 아님. `RULE_VERSION` 유지. ModularStage 실측 형제 0 클래스 168→111.
- #1137(작업, 주간 범위): `065a983`·리포트 276 — 주말 건강도 검사 대상 = 일감 마감 때 쌓는 트윈 `health_week.json`(범위 수집 → 배치가 파일로 풂). 토요일 첫 회차 기준선 전 파일만 검사·제거, 못 끝낸 것은 다음 토요일, `last_checked` 로 그 주 재실행 차단. 옛 창 `AXCluster/health_batch.json`(102 대상) 삭제. `weekly_health: false` 유지.
- #1137 배달·마스터 정렬 rc0(인수인계 `7a8fa2d` 뒤). #1137 자신의 마감은 재기동 전 코드로 처리돼 주간 목록에 들어가지 않았다 — 다음 마감부터 쌓인다(`AXCluster/health_week.json` 아직 없음이 정상). 옛 창 백업은 휘발 scratchpad 뿐.

## 이어서 할 것 — #1117 Root (열린 노드 0, 맵 next = decide)

- 사용자 결정(2026-12-05): F1·F2 를 **둘 다 범위 밖**(`wayfinder_edit_propose_tool` op `fog_to_out`)으로 옮기고 Root 마감 미리보기를 본다. **편집은 아직 적용하지 않았다** — 마지막 질문 「두 편집을 적용하고 마감 미리보기를 볼까?」에 답이 오기 전에 세션이 끝났다. 재개 때 편집안을 다시 만들어(제안은 지도 상태 기준이라 다시 만든다) 보이고 적용 동의를 받는다. 마감(`wayfinder_close_tool` confirm)은 미리보기 뒤 별도 동의.
  - F1: 작업 마감 시 LLM 0 Diff-Delta 구조 회귀 점검 · F2: 사람 판정 기반 모델 보정 통계·3축 루브릭 — 사유 「새 기능이라 별도 일감 몫」.
- ⑨a(`AXCluster/health_rules.yaml` 미사용 잔존, #1130 「모름」)는 지도에 없는 후보 — 사용자가 고르면 노드 제안.
- 주말 건강도 검사 켜기(`AXCluster/config.yaml` `batch.weekly_health`)와 회차 상한(파일 3·호출 6·10분)은 사용자 결정 몫(#1137 비범위).

## 착수 전 확인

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
- 저장된 「확인」 진단 5건(`master/context_search/paths.py` 4 · `master/diagnostic_store.py` 1)이 실제 결함인지 사람 대조 전.
- `.2`·`.33` Claude Code 자동 업데이트가 뒤처진 원인 미조사(#1125 에서 `.33` 만 수동 갱신).
- 완료 노드 아래 새 노드 → 조상 재검증이 양방향 성장에서 매 단계 따라붙는다(#1096 과 겹치는지 확인).
- 백그라운드 작업 알림이 입력 장부에 사용자 입력으로 기록된다 · 인터뷰 멈춤 관문(Stop 훅)과 「스펙 쓴 턴은 멈춘다」 규칙의 충돌.
- 자동 로드 문서 후속 둘(층3 서술 · 레인 순서) — 자동 로드 문서라 동의 대상.

## 이어지는 관측 (재조회 필요 — 이번에 판정하지 않음)

- #1092는 다음 실제 웨이파인더 다중 사이클 최종 마감 때 확인한다. 이전 사이클의 Root 마감 노트와 노드 리뷰 연결, 같은 노드가 재통과한 경우 사이클별 작성 계열을 대조한다.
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

- **#1117 웨이파인더 — 열린 노드 0, 결정 대기**(map.next decide). 남은 수정 후보(#1130 판정표 틀림): ③⑧ 워커 지시문·전략 전달 · ⑤ siblings_of · ⑥ 주말 배치 claude 폴백 · ⑦ 오판 두 경로 · 안개 후보 ⑨a · 남은 안개 F1·F2. 노드 등록·Root 마감은 제안·동의 뒤.
- **#1128 은 2026-12-12 이후** 사용자가 「진행해」 하면 시작한다(그 전엔 코드모드 구간 표본이 모자란다).
- 열린 일감(아이디어 버킷 제외):
  - 버그/개선: #977 · #1056 · #1057 · #1058 · #1060 · #1093 · #1094 · #1096
  - 개선·확장: #1128(12-12 측정) · #1117(웨이파인더 Root) · #1095 · #941 · #272 · #326 · #738 · #858 · #935 · #968 · #978 · #1007
- 세션 시작: `ax-handoff` → `get_orchestration_tool` 의 `issue` 확인 → 이 문서와 실제 상태 대조.
