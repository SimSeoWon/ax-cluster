# 현재 AX 작업 인수인계

> 세션 체크포인트(Codex, 2026-12-06 KST). 사용자가 「토큰이 없다 일단 인수인계서 작성만해둬」라고 지시했다.
> 이 문서는 #1177 작업 트리의 미커밋 변경이다. `get_orchestration_tool`의 `newer_handoff`는 커밋을 기준으로 하므로 다음 세션은 활성 작업 트리의 이 파일을 직접 읽는다.

## 현재 일감 — #1177 T6 재개 결정 대기

- [#1177](http://192.168.0.57:8080/issues/1177) 플랜 T1~T7 등록. 작업 트리 `/home/sim/ax-cluster/.ax-issues/1177`, 브랜치 `issue/1177`, 시작 `3e760dcead3d`, HEAD `8493375`. 잠금은 #1177에 있다. `issue_start_tool` 응답은 `ok: true`, `already: false`, `lock: acquired`, 작성 계열 `codex`. 운영 `main`은 `origin/main`과 같고 깨끗하다.
- 기존 Claude 체크포인트는 stash `8ae62095e1d8c62b345dc2323c9439d89844145f` (`AX #1177 — 2026-12-06 Claude 인수인계 체크포인트`). 사용자 선택으로 인수인계서만 보관했다.
- 사용자 선택 `1`로 플랜을 등록하고 로컬 서브 에이전트 방식으로 진행했다. T6 작업 도중 새 경로만 등록하는 조건으로 `master/auth.py`와 `master/task_queue/tagging.py` 추가에 사용자 `1` 답변이 있었다. 질문 장부 `b262604d939e`, Redmine T6 작업중 노트에 기록했다.
- **중단 지점**. T6 패치가 `client/runtime/client_mcp.py`의 문맥 줄 불일치로 `apply_patch` 검증 단계에서 거절됐다. 그 직후 작업 트리는 깨끗했고 T6 테스트는 실행되지 않았다. `plan_start_tool(1177)`은 `ok: true`, `verdict: resume`, `tasks: [T6]`. 문맥을 다시 읽어 같은 범위로 재적용할지 묻는 질문 `587a707e545d`는 미응답이다. 사용자가 재개하면 현 소스에 맞춘 패치를 단계별로 적용한다.
- T6 범위는 `master/task_queue/server.py`, `master/auth.py`, `master/task_queue/tagging.py`, `client/runtime/client_mcp.py`, `master/test_fixes_surface.py`. #967 기각 경로 옆에 `POST /fixes/review-tickets`와 ax-client `create_review_tickets`를 추가한다. 요청자 정확 일치 권한, 워커 403, 무토큰 401, 프로젝트 태그 필수, 마운트 대조, 기본 미리보기, JSON의 불리언 `true`에서만 쓰기를 검증한다. 코어는 `create_review_tickets(paths, items, *, confirm=False, by=...)`. 도구 목록은 배달기에서 동적으로 읽는다.
- T7의 운영 Redmine 생성은 별도 승인 대상이다. 공식 통합·전수, 리포트 282, 마감·재기동·배달·마스터 정렬도 남아 있다. T7과 C5는 운영 표면이 생긴 뒤 확인할 수 있고, C6의 배달 확인 역시 마감 뒤 가능하다. #967이 적용한 마감 전 체크리스트 처리에는 별도 사용자 동의가 있었다. #1177에서 아직 그 결정을 받지 않았다.
- 세션 로그 `~/.codex/sessions/2026/12/06/rollout-2026-12-06T16-44-25-01a24a4f-adf2-7ae0-bbc8-e98aacc599c5.jsonl`.

### 완료 근거

| 태스크 | 커밋 | 검사 및 관측 |
|---|---|---|
| T1 | `4260293` | `test_redmine.py` 242/242, `-m unittest master.test_issue_snapshot master.test_ops_snapshot master.test_webui_side_nav` 36/36, `test_plan_metrics.py` 77/77. 공개 읽기에서 키 조회 없이 동일 타임아웃 사용. C3 충족. |
| T2 | `5bbd314` | `test_redmine_live_guard.py` 17/17, `test_rounds.py` 실패 0, `test_notice_recovery.py` 40/40. 큐에서 해석한 URL·키를 명시적으로 위임하고 #973 라이브 루트 판정 보존. C2 충족. |
| T3 | `5f7ec1b` | `test_redmine_single_module.py` 3/3, `test_integration_coverage.py` 2/2. 현재 직접 REST 검사 위반 0, 심은 우회 탐지. C1 충족. |
| T4 | `ac8f9cb` | `test_fix_index.py` 63/63, `test_review_fixes.py` 28/28. 적용 및 다시 열기 이후 일감 링크 보존. `test_fixes_surface.py` 166/166은 샌드박스 밖에서 확인. |
| T5 | `8493375` | `test_review_tickets.py -v` 8/8, `test_fix_index.py` 63/63, `test_integration_coverage.py` 2/2. 미리보기, 묶음, 동시 확정, 확정 실패와 재시도, 색인 저장 실패 확인. |

- 표의 파이썬 검사는 #1177 작업 트리에서 `/home/sim/ax-cluster/.venv/bin/python -B`를 사용해 rc 0을 확인했다. T2~T5는 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`를 지정했다. 각 변경의 `git diff --check`도 rc 0.
- 화면 검사 격리 실행은 테스트 도중 응답이 멈췄고, `timeout 180s env AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B master/test_fixes_surface.py`를 샌드박스 밖에서 실행해 rc 0과 166/166을 확인했다. 기존 격리 실행 세션은 종료했다(rc 130). T6 변경을 적용하면 다시 실행한다.
- T5는 생성 결과가 불명확할 때 `fixes/index.json`의 `review_ticket_pending`을 남겨 같은 문서의 재생성을 막는다. Redmine 대조 후 복구할 운영 명령은 추가하지 않았다. 기존 일감에 포함되지 않은 같은 문서의 행은 `unlinked`로 표시한다.

## 방금 끝낸 일감 — #1176 (그 앞 #1174·#1173)

- [#1176](http://192.168.0.57:8080/issues/1176) 트레일러 누락 경고 — 일감 본문 줄 머리 `Review-Items: R12-3, R12-4` 중 마감 범위
  트레일러에 없는 항목을 마감 노트 한 줄로 알린다(경고만 · 마스터·`.33` 둘 다). 범위 `8f1e90d..abcff33` · 리포트 281.
  재기동 ax-task-queue·ax-projects(16:29), 인수인계서 커밋 `3e760dc`, 배달·마스터 정렬 rc 0을 Redmine 마감 노트에서 확인했다.
- #1174 `ax-projects:wayfinder_verdict_tool`(바닥 쪽 프리필 판정표 쓰기, 리포트 280) — #1173 에서 첫 운영 쓰기·마감 관문 통과 확인.

## 리뷰 대응 흐름 — 웨이파인더 Root #1170 (진행 중)

- 목적: 자동 리뷰는 잘 모이지만 피드백 처리가 번거롭다 — 입력(작성자·개발 일감·R 번호·기간·전체[관리자]) → 수집 → 유효성·고지 →
  Redmine 일감 → 트레일러 마감을 한 플로우로.
- 완료 노드: #1172(P1 골 분석 — 결과는 노트) · #1173(P2 현재 상태 판정표 — 맞음 4·틀림 1·모름 5) · #1176(트레일러 누락 경고).
- 진행 노드 P1 #1177 「R 항목 → Redmine 일감 생성 경로」. F3 해소 결정은 리뷰 문서당 일감 하나, 선택 행은 `accepted`와 `issue=#N` 기록이다.
- 남은 안개: F1 「내 이름」 기준 · F2 유효성 판정 주체·기각 후보 재사용 ·
  F4 관리자 판별 기준 · F5 새 스킬 vs ax-fix 확장·필터 위치. 결정은 사용자 몫(fog_resolve 또는 노드로 졸업).

## 착수 전 확인

- **#1128(검증, 2026-12-12 이후)** — 코드모드 토큰 사용량 비교: 켜기 전 2주(11-25~12-05 오후) 대 켠 뒤 1주. 일감 단위(플랜 시작~`issue_finish`) ·
  시작 문맥 구간·분류별 · 캐시 쓰기·출력·캐시 읽기·호출 수와 비용 환산. #1114 한 건(캐시 읽기 7.1M)은 새 세션의 짧은 문맥 영향이 컸고
  코드모드는 호출 수를 늘렸다(129 대 28~84). 사용자 체감은 「확실히 줄었다」(2026-12-06) — 측정으로 확인할 몫. 구간·가중치는 착수 때 정한다.

## 운영 상태 (말하기 전에 재조회)

- 작업 잠금 #1177. 마스터 마지막 담당 `claude`(2026-11-28 기록) · 워커 전역 지휘자 `claude`(state, 2026-12-01). `get_orchestration_tool`로 재조회했다.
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

- #1169·#1171 트레일러 · #1176 Review-Items 경고 첫 실제 적용(다음 리뷰 수정 일감 · `.33` 은 첫 게임 마감) · #1092 다음 웨이파인더 다중 사이클 최종 마감 때 사이클별 작성 계열 대조.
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

- #1177의 T6 패치 재적용 여부는 사용자 답변을 받는다. 그 밖 후보는 #1128(2026-12-12 이후)이다.
- 열린 일감(아이디어 버킷 제외):
  - 버그/개선: #977 · #1056 · #1057 · #1058 · #1060 · #1093 · #1094 · #1096 · #1166 · #1167
  - 개선·확장: #1170 · #1128 · #1138 · #1139 · #1095 · #941 · #272 · #326 · #738 · #858 · #935 · #968 · #978 · #1007
- 세션 시작: `ax-handoff` → `get_orchestration_tool` 의 `issue` 확인 → 이 문서와 실제 상태 대조.
