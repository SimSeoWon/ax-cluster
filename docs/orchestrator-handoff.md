# 현재 AX 작업 인수인계

> 세션 체크포인트(Claude, 2026-12-06 15:06 KST). #1171 마감 직후. 운영 `main=origin/main=4b425e5` 위에 이 문서 커밋 하나를 얹고
> 그 직후 `master.issue_wrapup 1171` 재실행으로 배달·마스터 정렬한다(배달 결과는 #1171 Redmine 노트). 활성 일감 잠금 없음.
> 지난 일감의 경과는 reports/·Redmine 노트가 정본이다 — 이 문서에는 다음 작업에 필요한 것만 둔다.

## 방금 끝낸 일감 — #1171

- [#1171](http://192.168.0.57:8080/issues/1171) `.33` 게임 프로젝트 마감(`infra_finish`)도 `Fixes-Review` 트레일러로 R 항목 처리 — 트레일러는 범위를 확인한
  그 Gitea 저장소(`track.bare_path`)에서 읽는다(`infra_fixes_hook`). 규칙·노트·재시도는 #1169(리포트 278)와 같다. 범위 `ff9a2de..4b425e5` · 리포트 279.
- 선행 구조 개선(사용자 제안): `finish_record` 를 단계 함수로 분리, 잠금 해제·맵 갱신을 `finish_no_code_record` 와 공유(H7 일부). 파일 분할은 안 했다.
- 재기동: ax-task-queue·ax-projects(15:04 KST, 판정 깨끗). 이 MCP 세션의 `ax-projects` 연결은 재기동으로 끊겼을 수 있다 — 다시 연결해 쓴다.
- #1169 훅은 #1171 마감에서 운영으로 처음 돌았다(트레일러 0 → 결과 0, 오류 없음). 첫 실제 적용은 다음 리뷰 수정 일감 마감 · `.33` 은 첫 게임 마감.
- 건강도: H6 `issue_flow.py` 재검사(`80039ad`) 의심 0.7 · H7 `issue_infra.py` 는 옛 진단(재검사 중단) — 확정·오판 미기록(사람 몫).

## 리뷰 대응 흐름 (#1170 — 남은 축)

- [#1170](http://192.168.0.57:8080/issues/1170) 상위 일감 — 입력 오버로딩(작성자 · 개발 일감 · R 번호 · 기간 · 전체[관리자/TD])으로
  R 번호 수집 → 유효성 검사·무효 고지(닫을지 결정) → 유효 지적은 Redmine 일감 생성(R 번호 싣기, 트레일러 누락 경고) → 트레일러 → 자동 처리(#1169·#1171 로 마스터·`.33` 둘 다 됨).
  재사용 출발점: `fix_index`(작성자 필드) · `ax-fix`/`fix_flow check` · `dismissal_candidates`. 웨이파인더 여부는 착수 인터뷰에서.

## 착수 전 확인

- **#1128(검증, 2026-12-12 이후)** — 코드모드 토큰 사용량 비교: 켜기 전 2주(11-25~12-05 오후) 대 켠 뒤 1주. 일감 단위(플랜 시작~`issue_finish`) ·
  시작 문맥 구간·분류별 · 캐시 쓰기·출력·캐시 읽기·호출 수와 비용 환산. #1114 한 건(캐시 읽기 7.1M)은 새 세션의 짧은 문맥 영향이 컸고
  코드모드는 호출 수를 늘렸다(129 대 28~84). 사용자 체감은 「확실히 줄었다」(2026-12-06) — 측정으로 확인할 몫. 구간·가중치는 착수 때 정한다.

## 운영 상태 (말하기 전에 재조회)

- 작업 잠금 없음. 마스터 마지막 담당 `claude`(2026-11-28 기록) · 워커 전역 지휘자 `claude`(state, 2026-12-01). `get_orchestration_tool` 로 재조회.
- 코드모드(`CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1`)가 네 대(.57·.2·.33·.43) `~/.claude/settings.json` env 에 상시(사용자 2026-12-05) ·
  백업 `settings.json.bak-20261205-codemode` · 근거 리포트 265 · Root #1121.
- 주말 건강도 검사는 꺼져 있다(`batch.weekly_health: true` 인 프로젝트만). 사용자가 켜라고 할 때만 · 검증 전 전체(약 300개) 검사 금지 ·
  켜기와 회차 상한(파일 3·호출 6·10분)은 사용자 결정 몫.
- 건강도 의심(2026-12-06 hc-20261206-143123-f46f7a): H6 `master/issue_flow.py` 0.7 · H7 `master/issue_infra.py` 0.6 — 확정·오판 미기록(사람 몫).
- ModularStage 로 마운트를 바꿀 때 매시 36분쯤 정시 배치를 피한다.
- 웹 「코드 건강도」 `http://192.168.0.57:8103/health-check` · H 번호 확정·오판은 `health_set_state_tool`(사람만).

## 남은 정리 (지우지 않았다 — 사용자 결정)

- `/tmp/ax-pinned-0h4pbdu2`(`AXCluster/repo` worktree 로도 등록) — 09:32 회차 강제 종료 잔재.
- 임시 작업 트리 `/home/sim/ax-handoff-1097.047Svq0i`(detached `d8a149e`) — 내용은 main 에 들어갔다.
- stash `b60442d4…`(#938 리서치 파일 4개, 사용자 승인 보관) · `/home/sim/ax-1097-report.DozwTcVu/`(#1097 pstack 리포트 보관).

## 미등록 후보 (등록·처리 여부 사용자 결정)

- ⑨a `AXCluster/health_rules.yaml` 미사용 잔존(#1130 「모름」).
- `master/health_check.py` `_complexity` 가 `ast.walk` 로 중첩 함수·클래스·람다 본문까지 바깥 함수 복잡도에 합산(agy 지적, 코드상 맞음).
- 저장된 「확인」 진단 5건(`master/context_search/paths.py` 4 · `master/diagnostic_store.py` 1) 사람 대조 전.
- `.2`·`.33` Claude Code 자동 업데이트가 뒤처진 원인 미조사(#1125 에서 `.33` 만 수동 갱신).
- 완료 노드 아래 새 노드 → 조상 재검증이 양방향 성장에서 매 단계 따라붙는다(#1096 과 겹치는지 확인).
- 백그라운드 작업 알림이 입력 장부에 사용자 입력으로 기록된다 · 인터뷰 멈춤 관문과 「스펙 쓴 턴은 멈춘다」 규칙의 충돌.
- 자동 로드 문서 후속 둘(층3 서술 · 레인 순서) — 동의 대상.

## 이어지는 관측 (재조회 필요)

- #1169·#1171 첫 실제 적용(위) · #1092 다음 웨이파인더 다중 사이클 최종 마감 때 사이클별 작성 계열 대조.
- #1109 주말 건강도 첫 정규 실행 · #1059 상주별 재기동 대기.
- #1050 P4 원격 착수·제출·검수: 워커 Gitea `wayfinder/*` push 권한 · 원격 지휘자 지시문 미실측 — Root #1008 P5 대기.
- `ax-indexer` 30분 timeout 회차·#971 개명 합성 · #964·#966 `ax-batch` · agy 처리량 · #942 relay 한도 · #943·#950 로그 줄.
- Root #741: claude 비대화형 session_id 실측 미발생 · ax-gemini 경로 · 원인 모름 세션 1,269.
- 리뷰: 해시별·종합 리뷰는 도착하는 대로 그 일감 노트로 붙는다. 미처리 R 번호 #929·#930·#931·#934·#829·#942 노트.

## 운영 계약 (놓치기 쉬운 것)

- 일감 흐름: `plan_start_tool` → 인터뷰(분류→조사→명세→재현→파급→스펙) → 플랜 제안·동의·등록 → `issue_start_tool`(`.ax-issues/<N>` worktree)
  → 태스크 마킹 → `issue_finish_tool` → `master.issue_wrapup <N>`(재기동 → 인계서 대기 rc 2 → 인계서 커밋·push → 재실행으로 배달·정렬).
- 리뷰 지적을 고친 커밋은 `Fixes-Review: R12-3` 트레일러(#1169 · `ax-plan` 스킬 3-1절).
- `plan_set_tool`·`interview_*` 는 `answer_context`(prompt_id·action·option)와 `divergence`·`divergence_reason` 이 없으면 거절된다.
- 검사 실패는 `check_result_tool` 로 적고 `plan_start_tool` 판정을 본다 — `stop`(변경 밖)이면 고치지 않고 보고.
- worktree 에는 `.venv` 가 없다 — `/home/sim/ax-cluster/.venv/bin/python`, `AX_PROJECTS_ROOT=/home/sim/ax-cluster`. 마감이 worktree 를
  지우므로 wrapup 은 운영 저장소(`/home/sim/ax-cluster`)에서 부른다.
- 운영 저장소에 다른 세션의 미커밋 파일이 있으면 `issue_start`·`issue_finish` 가 거절된다 — 보고하고 묻는다.
- 웨이파인더: Root 는 작업 영역이 아니다(할 일은 노드 추가) · 노드는 Root 직속 · 노드 마감 응답 `map.next.say` 를 보고에 싣는다 · `wayfinder_claim_tool` 로 선점.
- #979·#980 검색 로그 일감 스냅샷 · `master.search_usefulness` 자동 「후보」 — 확정은 사람만(`rag_label_tool`).
- #211 검색 가중치는 정답 집합(`reports/203-211-ground-truth.tsv`) 위에서만 · 리포트 203 개선안 5건은 사용자 결정.
- `.2` 시계가 마스터보다 약 20초 늦다 — 병렬·로그 상관은 마스터 시각으로.
- ⑦ 전진·finalize·파괴적 Git·자동 로드 문서 변경은 기존 사람 게이트를 따른다.

## 바로 다음 작업

- 사용자가 고른다. 후보: **#1170**(리뷰 대응 흐름, 착수 인터뷰부터) · **#1128**(2026-12-12 이후).
- 열린 일감(아이디어 버킷 제외):
  - 버그/개선: #977 · #1056 · #1057 · #1058 · #1060 · #1093 · #1094 · #1096 · #1166 · #1167
  - 개선·확장: #1170 · #1128 · #1138 · #1139 · #1095 · #941 · #272 · #326 · #738 · #858 · #935 · #968 · #978 · #1007
- 세션 시작: `ax-handoff` → `get_orchestration_tool` 의 `issue` 확인 → 이 문서와 실제 상태 대조.
