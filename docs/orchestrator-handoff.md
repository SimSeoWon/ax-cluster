# 현재 AX 작업 인수인계

> 세션 체크포인트(Codex, 2026-12-03 23:07 KST — #1105 배달 완료, #1097의 P1 등록 뒤 인계).
> 다음 지휘자는 아래 「지금 할 일」부터. 결과·근거의 정본은 Redmine 노트와 reports/다.

## 지금 할 일 — #1099 재검증 · 이후 #1097의 P1

- **운영 상태** — `main=origin/main=21057aa5b156`, 작업 트리 깨끗함. `get_orchestration_tool`의 `issue.active=null`.
  마스터 마지막 담당 기록 `claude`, 워커 전역 모드 `claude`(`state`). `ax-task-queue`·`ax-projects`·`ax-broker`는 `active`.
- **#1097 지도** — 사용자 「응 진행해」로 다음 노드를 제안했고, 「응」을 받아 `wayfinder_register_tool`로 예정 노드 P1
  **「착수 전 기존 진단 조회와 검사 제안 연결」**을 등록했다. 선행 #1102(진단 저장·조회), #1103(검사 실행기).
  착수 대상의 리비전·규칙·범위로 진단을 조회해 적용 가능한 요약과 근거를 보이고, 해당 진단이 없거나 적용할 수 없으면 검사 여부를 사용자에게 묻는다.
  P1은 Frontier이며 선점 시 Redmine 번호가 생긴다. 노드의 작업 방식과 구현 플랜은 이후 정한다.
- **바로 다음 행동** — `wayfinder_status_tool(1097)` 재조회 뒤 #1099의 기존 착수 흐름 판정과 근거를 현재 운영 코드에 대조한다.
  판정이 유지되면 대조한 경로·리비전·결과를 근거로 `wayfinder_verified_tool`에 기록하고 지도를 다시 조회한다.
  판정에 차이가 있으면 차이와 근거를 보고한다. 직전 조회는 노드 7개, 완료 5, Frontier 1(P1), 재검증 1(#1099), 진행 0, 안개 0, Redmine 대조 차이 0건이었다.
- 세션 로그 `~/.codex/sessions/2026/12/03/rollout-2026-12-03T22-15-49-01a23c0c-016f-7093-a0ab-62e7b1a01fbf.jsonl`.

- 🔴 **#1104 완료·100(버그)** — agy 카탈로그에서 `gemini-3.8-*` 가 빠져 12-01 23:06 부터 기본 모델 agy 자동 호출이 전부 실패하던 것. 정책(#830) 유지, 값만 **neon 통일**(사용자: 「아르곤 이제 안써 네온으로 통일」) — `DEFAULT_MODEL=gemini-4-neon-medium` · `ARGON_FALLBACK=gemini-4-neon-high`. 커밋 `305388b`·`cd2f729`·`2ff54e6`, 리포트 253. 실호출 `OK`(usage_log agy rc 0) · health_check `--base f4ef159` 재실행 agy success 5 · 공식 통합 235/235. `ax-task-queue`·`ax-projects` 02:18 재기동(의존 변경 판정). 배달은 이 인계서 커밋 직후 — 워커 `backends.agy_model` 이 neon 으로 바뀐다(결과는 #1104 마감 노트).
- **#1105 완료·100(M9 개선·확장)** — 공용 agy 호출, `ax-gemini`, Windows 작업장 런처의 모델 검증을 Neon으로 통일했다.
  기본은 `gemini-4-neon-medium`이며 `--allow-argon`과 Argon 전용 한도 폴백을 제거했다. Neon으로 작은 구현의 패치 제안을 계속 받는다.
  커밋 `45866f0`·`2c79a51`·`7ade0c0`·`beaa6f6`·`b65c2f5`, 리포트 254, 공식 통합 235/235, 정적 차단 0, 체크리스트 4/4.
  마감 추적 회차 1, 잠금 해제. `ax-task-queue` 22:59:41·`ax-projects` 22:59:46 재기동 뒤 신선도 재판정 통과.
  `21057aa`에서 `master.issue_wrapup 1105 --project AXCluster` rc 0. AXCluster 배달·대조 성공, 작업장 `agy_model=gemini-4-neon-medium`, 마스터 정렬 15/15. #1105 마감 노트 되읽기 확인.
  이번 #1105에서는 실제 agy 생성이나 Windows 실환경 패치 제안 실행을 확인하지 않았다.
- #1097 미추적 pstack 리포트(Markdown·HTML)는 운영 체크아웃에서 `/home/sim/ax-1097-report.DozwTcVu/`로 보관했고 이전과 이후 SHA-256이 각각 일치했다(사용자 동의).
- 발견(가설, 미등록): agy 가 `master/health_check.py:187` `_complexity` 지적 — `ast.walk` 가 중첩 함수·클래스·람다 본문까지 바깥 함수 복잡도에 합산(코드상 지적이 맞다). #1103 지표 결함 후보 — 처리 여부 사용자 결정.
- **#1103 완료·100**(Root #1097 노드, 신규 기능) — `master/health_check.py`: `python -m master.health_check run <마운트 프로젝트> --base <rev>|--paths …` (`--no-llm`·`--dry-run`·`--run-id`). 구조 지표(LLM 0)는 「의심」만, 드리프트는 agy → codex → claude(`llm_policy.next_lane(allow_local=False)`)가 트윈 `AXCluster/health_rules.yaml`(R1~R8, 사용자 승인) 규칙 id 를 인용한 것만 「확인」. 결과는 `diagnostics.db` 에만. 커밋 `975e82a`·`b7ca478`, 리포트 252, 단위 16 · 공식 통합 235/235. 실물 1회(3파일 55.8s) success · lookup applicable · 색인 해시 불변 — 단 agy 3/3 실패로 판정은 codex(#1104). 재기동 대상 없음. 배달은 이 인계서 커밋 직후, 결과는 #1103 마감 노트.
- **#1097 마일스톤 9 — 개선·확장**. P1 이후 후보는 주말·수동 트리거(주중 변경 영역 절차), 세 전략 선택 게이트, 검색과 분리된 표시 연동, UE5 C++ 지표·임계치 확정이다.
- 판정 가설(사람 대조 전): codex 가 `paths.py` 의 설정 오류를 기본값으로 접는 자리 R8 「확인」 4건 · `diagnostic_store.lookup:203`(같은 리비전·규칙에서 최신 시도가 실패로 남긴 대상을 이전 시도 결과가 채움 — #1102 「마지막 성공 기준 보존」 의도인지 결함인지 미정).

- **#1098 완료·100**(Root #1097 P1 프리필) — 코드베이스 건강도·아키텍처 드리프트 진단 연구 11개 분야·14개 출처의 목록과 상세 검토를 Markdown 및 HTML 한 벌로 남겼다. 커밋 `5f417df`·`f217321`, 완료 체크리스트 3/3. 마감 추적 회차 1, 잠금 해제, Root 지도 P1 완료 확인. UE C++·Blueprint·런타임 검사 한계와 후속 표본은 #1098 노트. 실측·임계치·저장 위치(F1)는 후속이다. 마감 후속 판정에서 세 상주 최신, 재기동 대상 없음. 배달은 이 인계서 커밋 직후이며 결과는 #1098 마감 노트에 남긴다.
- **#1099 재검증**(Root #1097 프리필) — 기존 마감 때 기준 `b3eb663`의 AX 진입점과 소비자를 읽어 Redmine 판정표 6행을 대조했고 체크리스트 2/2였다. 틀림 5(작업 전 저장 조회·기록 부재 질문·주말/수동 변경 범위 검사·세 전략 선택), 모름 1(기록 생성·갱신과 관리 위치). 당시 운영 배치 실행은 하지 않았다. 리포트 248 `9cad8fa`. P1 등록으로 지도에서 완료 → 재검증으로 전환됐다.
- **#1100 완료·100**(Root #1097 저장 방식 프리필) — 트윈 전용 SQLite를 진단 이력 정본으로 두고 클래스 컨텍스트에서 리비전·범위가 맞는 최신 요약과 상세 링크를 제공하도록 권고했다. 현행 합성 MD는 디렉터리·stem 단위이며 재합성 때 전체를 교체한다. 리포트 249 `d362a7c`, 체크리스트 3/3, Redmine 노트 되읽기 일치, 마감 추적 회차 1·잠금 해제. 실제 저장 기능과 UE 실측은 후속이다. 재기동 대상 없음. 배달은 이 인계서 커밋 직후이며 결과는 #1100 마감 노트에 남긴다.
- **#1101 완료·100**(Root #1097 색인 영향 프리필) — 합성 MD 직접 수정은 BM25 입력과 컨텍스트 지문을 바꾸며 벡터·BM25 재구축을 일으킬 수 있다. 벡터 입력은 요약 우선, 없으면 본문·스텁 텍스트다. 진단 요약은 검색 순위·로그 확정 후 별도 표시 필드에서 결합한다. 리포트 250 `4d74337`, 체크리스트 3/3. 재색인·임베딩 호출은 하지 않았다. #1098·#1100 재검증 완료, 전용 SQLite 권고를 유지하고 표시 경계를 명시했다. 재기동 대상 없음. 배달 결과는 #1101 마감 노트.
- **#1102 완료·100**(Root #1097 첫 구현) — 프로젝트 트윈 전용 `diagnostics.db`와 `master/diagnostic_store.py` 저장·조회. 실행·시도 이력과 성공/부분/실패를 보존하고 리비전·규칙·대상별 적용 상태를 반환한다. 동일 시도 재전송과 늦은 재시도의 성공 기준 역행을 검사했다. 커밋 `d804806`, 리포트 251, 집중 5/5, 공식 통합 234/234, 완료 체크리스트 4/4. 첫 통합의 테스트 직접 실행 경로 오류는 수정해 실패 장부를 닫았다. `ax-task-queue` 01:30:17 및 `ax-projects` 01:30:22 재기동 뒤 판정 정상. 배달은 이 인계서 커밋 직후이며 결과는 #1102 마감 노트.
- **#1102 배달 확인** — `main=origin/main=f650c8b`에서 `master.issue_wrapup 1102 --project AXCluster` rc 0. 워커 배달·대조 rc 0, 마스터 `--check` 15/15, 상주 세 유닛 최신, 결과는 #1102 마감 노트.
- **후속 검증 계약** — 진단 값만 바뀌어도 벡터·BM25 입력, 컨텍스트 지문과 히트 순위가 같아야 한다. 표시 연동은 검색 순위·로그 확정 뒤 별도 필드에서 한다(#1101). #1102는 최초 등록된 실행의 순서로 성공 기준을 비교하므로, 아직 등록되지 않은 실행의 첫 결과가 뒤늦게 도착하는 경우의 순서는 후속 생산자가 정한다(리포트 251). UE 실측과 임계치도 남아 있다.
- 세션 로그 `~/.codex/sessions/2026/12/03/rollout-2026-12-03T00-04-58-01a23749-9465-75c3-a68a-799606c7bf29.jsonl`.

- 🔴 **#1091 완료·100**(기존 기능 수정) — **웨이파인더 양방향**(사용자 2026-12-02: 「골과 지금 상태 양 방향에서 미지의
  중간 경유지를 찾아간다」 · 「#1028 은 모두 열어버리는 게 문제였다」 · 「기존 코드 베이스가 잘못 작성된 것일 수 있다」).
  맵은 양 끝 첫 노드 — 골 쪽(부모 예약어 「목적지」, 골 리서치) · 바닥 쪽(Root, 골 기준 상태 판정) — 에서 한 칸씩 자란다.
  안개 줄 키 `F<n>` · 골 쪽 노드는 F<n> 선행으로 차단 · 그 안개를 `graduates` 로 졸업시키는 노드가 등록되면 이어진다.
  **바닥 쪽 프리필은 판정표(`master/verdict_block.py` — 대상 · 맞음/틀림/모름 · 근거 rag:/온톨로지:) 없이 마감 거절**
  (마스터·`.33` 공용 관문) · 마감 뒤 next.candidates(틀림 → 수정 노드 후보, 모름 → 안개 후보) · basis 는 판정 맞음만 ·
  next.recommend(골 리서치 → 바닥 판정). 커밋 `1cadb04`·`c1beade`·`e81ffd8`·`cc56e02`·`f9995d7`, 리포트 246 `f44a124` ·
  test_wayfinder 384 · test_verdict_block 13(checks.json 등록) · 공식 통합 233/233. 재기동 00:30 뒤 운영 #741·#962·#1008
  status 정상(C4). 배달은 이 인계서 커밋 직후. 관찰(미등록): 완료 노드 아래 새 노드 → 조상 재검증(#982 규칙)이
  양방향 성장에서 매 단계 따라붙는다 — 후속 여부 사용자 결정.
- **#1075 완료·100**(버그, 사용자 「1075번 수정하자」) — 노드 마감 응답(`issue_finish` 의 `map`)과
  `wayfinder_status_tool`·`sync` 에 **`next`**(다음 행동): `wayfinder.next_action` 이 재검증 → Frontier → 작업중만 →
  대기·차단(`waiting_for`) → 열린 노드 0(`decide` — 안개와 함께 「다음 노드 제안 또는 Root 마감 미리보기」를 사람에게)
  순으로 `{kind, say, nodes, fog, options}`. 기존 키 그대로. `ax-plan` 마감 · `ax-wayfinder` §3.1·§3.5 · `.33` `ax-issue`
  가 `say` 를 완료 보고에 싣는다. 커밋 `23dbe68`·`a0f6400`, 리포트 245 `ff4dc5d` · test_wayfinder 352 · 공식 통합 232/232.
  재기동 23:30(ax-task-queue·ax-projects) 뒤 운영 status(962) `next.kind=decide` 확인(C4). 배달은 이 인계서 커밋 직후.
  `.33` 실물 노드 마감은 미측정(코드 경로만 확인).
- **#1079 완료·100**(버그, 웨이파인더 가드레일 — 사용자 「코드로 강제해 가드레일인거지」) — ① `search_context_tool` 은
  `issue_id` 가 Root(본문 지도 영역)면 열림·닫힘 무관 검색·로그 없이 거절하고 「노드 추가 → 선점 → 그 번호로」를 안내
  (`wayfinder.root_guard` · 깨진 지도·읽기 실패도 거절 fail-closed · 인터뷰 재료 `_search_links` 는 비범위)
  ② 부모 사슬·선행에 프리필 없는 **작업** 노드는 `basis{material, question}` 필수(create_map·propose·register — 근거는
  Root 노트) ③ `ax-wayfinder` 개요·§2·§3·§4. 커밋 `c421aed`·`3def3df`·`c9e9f3c`, 리포트 244 `acee4b2` · test_wayfinder 342 ·
  공식 통합 232/232. 재기동 23:06(ax-task-queue·ax-projects) 뒤 운영 MCP 에서 #962 거절·#1079 정상 검색 확인(C4).
  배달은 이 인계서 커밋 직후. 🔴 사용자 정정: **Root 는 작업하는 영역이 아니다 — 할 일이 있으면 노드를 추가한다.**
- **워커 전역 지휘자 `codex` → `claude` 전환 완료**(23:13, 사용자 「모두 클로드 모드로 변경하고」) — 첫 시도는 `.43`
  `claude auth status` `loggedIn: false` 로 거절됐다. 사용자 재로그인(「재로그인 했어」) 뒤 runbook §4 강제 재검사
  (`check_claude_auth(force=True)`) `.43`·`.2`·`.33` 3/3 통과 → `set_worker_mode_tool("claude")` ok · 재조회 `claude`(state).
  새 work 등재의 기본값이다(기존 스탬프 무소급). 준비 검사 통과 ≠ 실제 원격 실행 성공 — 다음 파견에서 확인.
- **#1009**(아이디어 버킷 — 웨이파인더 4대 서브프로토콜) 검토: #1079 를 먼저 했고 그 위에 「리서치」 서브타입부터
  좁혀 하자는 제안까지만 했다. M9 이관·착수는 사용자 결정.
- **#976 완료·100** — 합성 본문·선언을 대상 Git 커밋에서 함께 읽는다. 등록 서브모듈은 상위 커밋의 gitlink를 따르고, 커밋 미지정 호출은 현재 소스를 읽는다.
  구현 `fb96c95`, 리포트 243 `def105c` · AXCluster·NS 실제 대상 커밋에 본문 일치, NS 후대 선언 제외 · 합성 285/285 · 정적 차단 0 · 전수 258파일 실패 0 · 공식 통합 232/232.
  운영 `main`에 반영하고 일감 잠금을 해제했다. 마감 신선도 판정으로 `ax-task-queue` 00:10:21 · `ax-projects` 00:10:26 재기동. 배달은 이 커밋 직후. 배달 검사와 정상 색인 회차 관측의 정본은 #976 마감 노트.
- **다음 일감은 사용자 선택** — 진행 중 일감·잠금 없음. 열린 일감: 버그/개선 #977·#1056·#1057·#1058·#1060,
  개선·확장 #272·#326·#738·#858·#935·#941·#968·#978·#1007. 미등록 후속 후보 둘(층3 서술·레인 순서 — 자동 로드 문서, 동의 대상)은 아래.

- **#1055 완료·100**(기존 기능 수정, 사용자 「B」) — `get_orchestration_tool`(=`conductor.snapshot`)에 `issue` 키:
  잠금 없음 `{"active": null}` · 활성이면 일감·브랜치·start_rev·worktree·`handoff_commits`(start_rev..branch 중
  인계서 변경)·`newer_handoff`. `ax-handoff` 「작업 복원」은 `newer_handoff` 참이면 worktree 인계서를 먼저 읽는다.
  🔴 **일감 도중 인계는 작업 브랜치에 커밋해도 된다 — 받는 세션이 이 키로 찾는다.** 커밋 `499a7f3`·`94e2459`·`48c9be7` ·
  검사 6 · 공식 통합 232/232. 재기동 23:42(ax-task-queue·ax-projects) 뒤 운영 조회 `issue.active` null 확인. 배달은 이 인계서 커밋 직후.

- **#1042 완료·100**(버그) — doc_sync draft 가 문서 하나의 실패로 배치 전체를 끝내던 것을 고쳤다. 성공 문서만 `documents`,
  실패는 `failures=[{id, reason, raw_response}]` + `<out>.<id>.raw.txt`, 결과 파일은 저장하고 rc 1. `apply --approve <실패>` 는
  기존 「승인 ID가 수정안에 없음」으로 거절. 인자 검증·계측 기록 실패는 그대로 raise. 커밋 `7eb2dfa`·`0a7ef18`·`eec284c` ·
  draft 17 · cli 12 · 공식 통합 231/231 · 재현(a·b·c 중 b 실패) 해소. 재기동 불필요(wrapup 판정). 배달은 이 인계서 커밋 직후.

- 🔴 **Root #962 「완료」 마감**(23:06, 사용자 「1번 마감해」) — 노드 10 전부 완료 · 안개 0 · 대조 차이 0 · 목적지 항목별 운영 8103 대조
  (허브·흐름 다섯 200 · 허브 링크 다섯 · 팝업 · 자리표시자 · docsync 6건 · 옛 /onboarding.html 200). 리포트 242 의 4~7위 후보
  (색인→검색·에이전트 역할·프로젝트 붙이기·백그라운드 유닛)는 등록하지 않았다 — 하려면 새 일감·Root 로 사용자가 정한다.
- **#1088 완료·100** (P4, 분류 기존 기능 수정) — `docs/document-registry.json` 에 flow-onboarding·flow-distributed-work·flow-commit·
  flow-wayfinder·flow-issue·flow-gate(14건, 기존 8건 줄 그대로). `doc_sync/apply._check_public_guide` — `docs/webui/flows/*.md`·
  `onboarding-guide.md`(경로 판정) 수정안은 화면 파서·공개 제약 통과 + 레인·단계·연결·자리표시자(안내는 주소 순서) 동일일 때만 적용.
  커밋 `8d66329`·`fa7f952`·`926d05e` · test_doc_sync_apply 25 · 공식 통합 231/231 · `--since c151650..37d6f59` 드라이런에 flow-gate.
  재기동 불필요(wrapup 판정). 배달은 이 인계서 커밋 직후. 실제 LLM 수정안 생성·적용은 하지 않았다(비범위).
- **#1087 완료·100** (P2) — 공개 화면 `/gate-flow`(코드대로: 골조 게이트 → 층1 → 층2 → 커밋 · 실패 갈래 · kind 별 통합 검사 · 사람 게이트 둘),
  값은 `flow_guide.gate_constants`. 커밋 `c151650`·`37d6f59`·`611dfbb`. 운영 8103 200(재기동 22:51:43).
- **후속 후보(미등록)** — ① 자동 로드 문서(저장소 CLAUDE.md·machines/sim-desktop.md)의 「층3 = 조각별 UE5 빌드 + RunTests」가 코드와 다르다
  (호출부 없음 — 사용자 「코드대로 그려」) ② 레인 순서 서술 불일치(`master/work/lanes.py:54` `agy → codex → claude → 로컬` vs 자동 로드 문서
  `codex → agy → 로컬`) — 둘 다 자동 로드 문서라 수정은 동의 대상.
- 흐름도 측정 요령: Chrome 확장 브라우저는 마스터에 없다 — 작업 트리 임시 서버(127.0.0.1:18103, WebUI 를 uvicorn 으로, paths 는
  `SimpleNamespace(root=...)`) + 마스터 `google-chrome --headless=new` + CDP(`websocket`)로 getBBox·팝업·Esc 초점을 잰다. 새 흐름은
  `docs/webui/flows/<name>.md` + 페이지 모듈 + app 라우트·PREFIXES + nav + `_FLOW_PATHS`·onboarding-guide 표 + 메뉴 기대값 +
  test_flow_labels·test_flow_svg_size 목록 + **등록부 항목(#1088)**.
- **인계 상태** — 마스터 마지막 담당 기록 Claude(11-28, 12-01 세션도 기록 변경 안 함) · 워커 전역 Claude(`state`, 12-01 23:13 전환 — 위). 진행 중 일감·잠금 없음.
- **#1079 절차 오류 ① 프리필 생략** — 기존 #962 보고서는 UI 디자인·공통 렌더러·`ax-docsync` 연동 설계와 구현 순서까지였다. 실제 지원 기능을 두루 찾아 시각화 가치와 우선순위를 비교한 근거는 확인되지 않았다. 기존 자료가 충분하다고 해석해 후보 조사보다 #1074 구현을 먼저 놓았고, 이후에도 여섯 항목을 고정한 채 문서 연동을 앞세웠다. 사용자 지적 「일단 무슨 기능이 좋을지 선행으로 검색했어야 되겠는데? 그냥 저 6개만 쓰지말고 쫌」.
- **#1079 절차 오류 ② Root 직접 조사** — 프리필 등록·선점 전에 Root #962로 `search_context_tool`을 실행했다(`request_id=a6d4bd4a98d94fe1ac1ef8a32d392167`, 검색 12건). 사용자 정정 「노드를 만들라고」, 「웨이 파인더에서 왜 작업을 하는데」. Root에서 하는 일은 지도·목적지·노드 관리다. 실제 조사와 구현은 선점된 하위 일감에서 한다. 이번 직접 실행은 검색까지였고 소스 변경은 없었다. #1075는 마감 뒤 다음 단계 안내 누락을 다루는 별개 일감이다.

- **#962 P2 / #1076 완료·100** — `/onboarding`은 공개 온보딩 허브, `/distributed-work`와 옛 `/onboarding.html`은 분산 작업, `/commit-flow`는 커밋 흐름. 공용 메뉴·README·공개 Markdown을 맞췄다.
  커밋 `1873773`·`c4c6aa9`·`7bcaff3`, 리포트 240. 공식 통합 226/226 · 정적 차단 0. `ax-projects` 재기동 19:30:22. 운영 Chrome에서 허브에서 두 흐름으로 이동, 각 9단계, 클릭·Tab/Enter 상세 열기, 옛 별칭, 390px 폭의 허브를 확인했다. `master.issue_wrapup 1076` rc 0, 워커 배달·검사 및 마스터 정렬 15/15. 운영 결과 정본은 #1076 마감 노트.
- **#1078 팝업 완료·100** — 우측 고정 상세 열을 걷고 두 플로우차트를 본문 전체 폭으로 표시한다. 단계 팝업에서 역할·입력·출력을 보고, 닫기 버튼이나 Esc 뒤 선택 단계로 초점을 돌린다. 기존 단계 조각 주소를 유지한다. 커밋 `7085707`·`878dee6`, 리포트 241. 공식 통합 226/226 · 정적 차단 0. `ax-projects` 재기동 22:23:15. 운영 Chrome 클릭·키보드·초점 복귀·직접 링크·390×235 팝업 확인, main `28fef1e`에서 배달·검사 rc 0 및 마스터 정렬 15/15. 정본은 #1078 마감 노트.
- **인계 상태** — 이전 인수인계는 사용자 승인으로 `e9252ab` 커밋·푸시한 뒤 팝업 P1을 #1078로 선점했다. 마스터 마지막 담당 기록 Claude · 워커 전역 Codex(`state`). 현재 세션 `~/.codex/sessions/2026/11/29/rollout-2026-11-29T18-29-15-01a226a3-245a-76c0-a953-a3bb2a53ebbc.jsonl`.

- 🔴 **마일스톤 8 닫음 · 마일스톤 9 열림**(2026-11-29, 사용자 결정) — M8 열린 일감 17건을 M9 로 이관(개선·확장 9 → *마일스톤 9 — 개선·확장*(25),
  버그/개선 8 → *마일스톤 9 - 버그/개선*(26)) · 아이디어 버킷의 완료 일감 7건(#269·#271·#322·#212·#215·#268·#218)을 M8 개선·확장으로 옮긴 뒤 M8 두 버전 closed.
  M9 전용 문서는 없다 — `docs/milestones/7-improvements.md` 를 이어 쓴다. 자동 로드 문서 3곳(machines/sim-desktop.md·CLAUDE.md·AGENTS.md) 갱신.
- **#1071 완료·100** — `bd03dda`(issue_lock `note_cycle_node`·`cycle_nodes` — 검수 통과 노드의 family·범위·해시를 사이클 기록에,
  사이클 판정이 지우지 않음) · `5db2a99`(검수 pass 때 기록 · close push 뒤 노드마다 `issue_track.register(authors=[family])`→`link_round`
  · 실패는 Root 노트 [#1071] · 대역 branches 면 생략) · `400cd26`(끝까지 드라이런 — 등록 전 ('claude','codex') → 뒤 ('codex',) · 리뷰어 agy)
  · 리포트 238 `b0b8772`. 실물 첫 확인은 다음 사이클 close(노드 티켓 진행·종합 리뷰 노트 · 리뷰 로그 작성 계열). 재기동 18:22. 배달은 이 인계서 커밋 직후.
- **#1072 완료·100** — `4286a1d`(리뷰 큐 auth 갈래 — agy 「Please sign in」·codex 「401 Unauthorized」+「Missing bearer」 ·
  시도 미소비·pending · 인증 대기 상태 파일 `~/.cache/ax-review-queue/auth_hold.json` · `revive-auth` CLI) · `614fec3`(인증 만료면
  작성 계열 뺀 agy→codex 대체 1회 · claude 제외 · 리뷰 머리 「대체 리뷰어」) · `f627d58`(입력 훅 `prompt_ledger` 가 상태 파일이
  있으면 「AX 리뷰 큐 상태: … 인증 만료 — 대기 N건」 한 줄 · 새 훅 설치 없음) · 리포트 237 `e678df9`.
  발견: agy 로그아웃으로 11-17~29 다섯 날 61건 실패 · 14건 포기(a911fa9 포함) → 사용자 승인으로 14건 재큐, 18:06 부터 처리 중.
  재기동 18:07(ax-task-queue·ax-projects). 배달은 이 인계서 커밋 직후.
- **#1070 완료·100** — `6b5ed08`(`wayfinder_branches.prune_remote` — main 도달 가능한 `wayfinder/<R>/*` 만 `--force-with-lease` 원격 삭제) ·
  `134697b`(`wayfinder_dispatch.prune_cycle` — Gitea → 등록 워커 전부 SSH `fetch --prune` + 도달 가능·비체크아웃 로컬 삭제 ·
  `cycle_decide(close)` 미리보기 `cleanup` 목록 · confirm 뒤 정리+Root 노트 · 실패는 마감 유지) · 리포트 236 `fc411cf`.
  수동: `python -m master.wayfinder_dispatch prune <R> [--confirm] [--note]`. #1008 잔재는 사용자 승인으로 정리(Gitea·.43·.2·.33 wayfinder 0).
  실측에서 잡음: 워커 미리보기가 낡은 `origin/main` 으로 오판 → 마스터 기준 판정. 재기동 17:40(ax-task-queue·ax-projects). 배달은 이 인계서 커밋 직후.
  관찰(범위 밖): `.43`·`.2` 에 `remotes/origin/issue/900` — Gitea 에 `issue/900`(e41b53e)이 실제로 있다.
- **#1062(#1008 P5 실증) 완료·100** — 리포트 235 `f7ed987`. 여섯 기준 충족: 두 워커 병렬 겹침 110초 · 노드 커밋
  591ee48(R542)·6059343(R544) 리뷰어 Antigravity(작성 codex 와 다른 계열). 옛 체크포인트 dff762d 는 사용자 결정으로 버렸다.
  배달은 이 인계서 커밋 직후(결과는 Redmine #1062 노트).
- 🔴 **Root #1008 「완료」**(17:26, 사용자 「1번으로」) — 노드 9 전부 완료 · 재검증 0 · 안개 0 · 대조 차이 0.
  재검증 3건(#1032·#1063·#1064)은 main 3977577 실물·드라이런 근거로 완료 복귀 · 안개 「병렬 노드 브랜치와 main 적용」은 #1068 사이클 설계로 해소.
  사이클 1: Root 3259c4e → main dbeb023(공식 통합 225 실패 0). 사이클 close 는 재기동·배달 단계가 없다 — 이번엔 사용자 승인으로 손으로 했다.
- **#1069 완료·100** — `e4e4c37`(ax-projects 유닛 `RestrictSUIDSGID` 제거) · `78b55c4`(검수 검사 실패 이름·블록) · 리포트 234.
  같은 부류 위험(범위 밖): ax-task-queue·ax-broker 유닛도 같은 지시어. pkexec 는 polkit 인증 유지가 끝나면 데스크톱 창 승인을 기다린다.
- [주의] 마스터 agy 가 로그아웃돼 리뷰 큐가 「Please sign in」으로 실패했다(16:49) — 사용자 재로그인 뒤 17:00 회차부터 정상.
  #1069 리뷰 R540·R541 은 마지막(3/3) 시도에서 살았다. agy 로그인 만료는 리뷰 큐를 조용히 멈춘다.
- 🔴 **웨이파인더 분산 git 사이클 정본**(사용자 2026-11-29, 기억 `wayfinder-distributed-git-cycle`): Root 원격 브랜치 `wayfinder/<R>/root`
  → 이번 사이클 자식 `wayfinder/<R>/r<k>/n<N>`(서버가 Root tip 에서) → 워커는 자식에 커밋·push·제출(검수 검사 안 함)
  → 요청자 검수(시험 머지+공식 통합) → 통과면 Root 머지 · 문제면 티켓 지적 → 전부 끝나면 사이클 판정(next · close=Root→main).
- **#1068 완료·100** · 코드 `a911fa9` · 리포트 233 · 배달·check rc0 · master-local 15/15. 새 모듈 `master/wayfinder_branches.py`
  (work·Redmine 비의존 — 나중에 분산작업이 import 해 공용화) · `master/wayfinder_checks.py` · MCP `wayfinder_cycle_tool`(도구 68종).
  CLI: `python -m master.wayfinder_branches status|root|merge|promote <R> [브랜치] [--confirm]`.
  사고: 검사가 대역 없이 운영 Gitea 에 `wayfinder/500/*` 3개 push → 사용자 승인으로 삭제 · `dispatch_cycle` 은 대역 워커+branches 대역 없음이면 거절.
- **#1067 완료·100**(`b14ded5`, 리포트 232) · **#1066 완료·100**(`101437f`, 리포트 231) — #1062 2차 불통과 원인 해소.
- 관측 메모(미등록 결함 후보): ① 멈춤 판정 훅이 decision 질문을 등록해도 「답 대기 질문 없음」으로 막았다(11-28 23:40).
  ② 인터뷰 질문을 여러 단계 미리 등록하면 한 입력에 묶여 거절된다. ③ 일감 하나에 확인 다수 — 사용자 반발. 관문 설계 재검토 필요.
  ④ 답변보다 늦게 등록한 질문은 같은 턴 답으로 기록 불가 — 플랜 동의를 매번 한 번 더 받는다(#1067·#1068).
  ⑤ 마감 전 잴 수 없는 체크리스트 항목(배달 check·실물)이 마감을 막아 매번 「제외」를 묻는다(#1060 부류).
  ⑥ 워커 환경에서 공식 통합을 못 돈다(.43 venv·httpx2 없음 · .2 Windows fcntl) — 이제 요청자 몫이라 결함은 아님.

## 참고 — 오늘 main 에 반영된 것

- `5aee761`(#1061) master-local 이 Codex `/hooks` 승인(hooks.state)을 보존 · wrapup ⑥-2 마스터 정렬. 운영 `--check` 15/15.
- `71bbb99`(#1059) wrapup 상주별 재기동 대기(운영 실측은 재기동 있는 다음 마감).
- 인터뷰 진행 중 멈춤 관문(Stop 훅)이 「스펙 쓴 턴은 멈춘다」 규칙과 부딪힌다 — #1062 잠금 중이면 재료 티켓 스펙 기록 턴에도 계속을 요구했다(관찰, 미등록).

## 이어지는 관측 — #1050·#1059

- #1050 P4(원격 착수·제출·검수)는 운영에 올라갔다. 미실측: 워커의 Gitea `wayfinder/*` push 권한 · 원격 지휘자가 새 지시문대로 도는지 — Root #1008 의 다음 Frontier P5(두 워커 병렬 실증) · 재검증 1.
- #1059 상주별 재기동 대기는 대역만 근거다 — 재기동이 있는 다음 마감에서 처음 실측된다.
- 비범위 부원인: 색인기가 테스트 파일까지 · 범위 안 커밋마다 따로 합성(#1050: .py 16개 · 합성 약 27회 추정).
- 분석 일감(마일스톤 8 - 버그/개선, 열림): #1055 중간 인계서 브랜치 고립 · #1056 열린 결정 남은 채 플랜 등록 · #1057 decision 답 기록 도구 없음 ·
  #1058 잠금 중 main 직접 커밋 → 마감 base 거절 · #1060 체크리스트 「실측 대기」 없음(#1059·#1061 C 항목을 「제외」로 처리한 사례).
- 미등록 관찰: 백그라운드 작업 알림이 입력 장부에 사용자 입력으로 기록된다(18:24:38 실측) — 등록 여부 사용자 결정 대기.

## 현재 상태

- **웨이파인더 실증 — Root #741(세션 프로젝트·일감 출처 보강, 분류 신규 기능)**: 맵 등록(노드 6 · blocks 9 · 안개 3 · 범위 밖 3, 사용자 「등록해」).
  노드 #1018 프리필 완료·100 — `python -m master.work.session_provenance [--json]`(읽기 전용) · 커밋 `5a4cd6c`·`206c6bc` · 리포트 210.
  기준선: 색인 2,662 · 미귀속 2,608(empty_cwd 1,499 agy · tmp_ax 983 · master_home 112 · other 14) · work/task 0 ·
  usage_log 결합 가능 codex 974행(967 tmp_ax).
  노드 #1020 완료·100 — `session_usage.issue_of` 로 색인·스냅샷에 `issue_id`(등록 체크아웃 안 `.ax-issues/<N>` 만) · `_norm` 연속 구분자 접기 ·
  `session_provenance` 「issue_id 채워짐」 줄. 운영 reparse 로 14/14 채움(이동 0 · 미귀속 2,608 유지). 커밋 `804df8b`·`093a18b`·`a3efbcf` · 리포트 211.
  지도 편집(사용자 승인): 안개 「agy 세션 ID」→ #1021 첫 확인 항목으로 합침 · 안개 「issue 필드」→ 새 필드로 해소. 남은 안개 1(마스터 홈 세션 정책).
  노드 #1019 완료·100 — 확정 장부 우선 귀속: `session_usage.load_ledger`(usage_log session_id) → 장부 프로젝트가 cwd 보다 앞서고
  work·task 는 dispatch 행에서만(결정 A — 다른 출처 task_id 칸은 버림) · 색인 `attributed_by`·`ledger_source` · /usage 경고 문구 갱신.
  운영 reparse: 장부 974 · 이동 967 · 미귀속 2,618→1,651 · tmp_ax 983→16. 커밋 `506346b`·`cc12321`·`09e2fd2` · 리포트 212.
  노드 #1022 완료·100 — 수집이 미분류 원인(`unassigned_cause`, classify 한 벌)을 스냅샷에 싣고 `build_report` 추가 키 `unassigned` ·
  /usage 「미분류 세션 — 원인별」 표 · 세션 안내문 #1019 반영(#1019 파급 측정 누락분). reparse 뒤 9/1~11/26: empty_cwd 1,514 ·
  master_home 110(36억) · tmp_ax 12 · other 4 · unknown 1,269(65억, 원본 없음). 커밋 `e047a80`·`ca3fc84`·`c8894b3`·`a96eb46` · 리포트 213.
  노드 #1021 완료·100 — claude `parse_claude_json` 이 봉투 session_id 를, agy `run_agy` 가 끝난 뒤 `agy_trace.find_conversation`(BRIEF 표지)
  으로 대화 id(= brain/<id>)를 `usage_log` session_id 에 싣는다(폴백은 최종 시도만 · 못 찾으면 빈 값). 커밋 `5f7eac9`·`c97cc8a`·`b26f6db` · 리포트 214.
  마감 뒤 확인 완료(#1021 노트): 배달·check rc0 · 재기동 뒤 첫 운영 agy 호출 session_id 2b27ed16… = conversations/brain id. claude 운영 호출은 미발생(단위 검사만).
  범위 밖: ax-gemini(`gemini_report`) · local · 과거 행.
  노드 #1023(검증) 완료·100 — 코드 변경 없음 · `session_usage all` 재수집(4호스트 오류 0 · 정리 0) 전후: 장부 결합 982→989 · agy 결합 0→7
  (재기동 뒤 agy 운영 호출 7/7 → ledger 귀속) · work/task 7 · issue 16 유지 · 기존 귀속 변화 0 · 결함 없음. 리포트 215 `e10a2c5`.
  🔴 **Root #741 「완료」 마감**(사용자 「응, Root 마감해」) — 노드 6 완료 · 차이 0 · 안개 0. 마지막 안개는 결정으로 해소(사용자 「2번」):
  마스터 홈 세션은 추정 귀속하지 않고 미분류로 둔다 — /usage 원인별 표 master_home 행으로만 보인다(#1022). log_history 기록.
  기준선 대비: 미분류 2,608→1,658 · 장부 귀속 0→989 · work/task 0→7 · issue 0→16.
  남은 구멍: claude 비대화형 운영 호출 session_id 실측 미발생 · ax-gemini 경로 · 원인 모름 1,269(원본 없음).
  웨이파인더 후속 관찰(미등록): 인터뷰 분류에 「검증」 칸 없음 · 노드 일감에 wayfinder_ask 가 붙음 — 노드 표지로 분류를 읽는 쪽.
  관찰: 노드 일감에도 `wayfinder_ask` 가 붙는다(노드 표지 있으면 묻지 않는 쪽이 맞다 — 후속 후보, 아직 일감 미등록).
  Root #741 은 「신규」로 열려 있다(지도일 뿐 잠금 없음). 노드 #1019~#1023 은 마일스톤 8 — 개선·확장.
- #839 doc_sync 운영 스냅샷(분류 신규 기능): 완료·100, T1~T4·C1~C4 충족. 커밋 4건 `5486733..c3ac616` · 리포트 209.
  `python -m master.ops_snapshot` → `docs/snapshots/redmine-open.md`(ax-cluster 열린 일감 메타, 아이디어는 건수만) ·
  `docs/snapshots/ops-state.md`(상주 서비스 · HEAD · 워커 배달 리비전). 손으로 돌려 커밋 · 못 닿으면 rc 1 · handoff 근거에만 등록(2→4).
  워커 판정은 돌린 체크아웃의 HEAD 와 대조한다 — 운영 체크아웃에서 돌린다. 재기동 불필요(wrapup 판정 셋 다 최신).
  ③ 보호 문서 4개 실증 · ④ 교차 계열 검토는 #1017(아이디어 버킷, 사용자 지시)로 뗐다.
- 마일스톤 표기: 자동 로드 문서 3곳(`machines/sim-desktop.md`·`CLAUDE.md`·`AGENTS.md`)을 M8 로 고쳤다(`1fec594`, 사용자 지시). M8 전용 문서는 없고 `7-improvements.md` 를 이어 쓴다.
- #1016 doc_sync 인벤토리 근거(분류 버그): 완료·100, T1~T4·C1~C4 충족. 커밋 4건 `9b139a4..a7d2d10` · 리포트 208.
  등록부 `inventory: true`(readme·modules) 문서는 가상 근거 `inventory:master`(운영 모듈 경로+docstring 첫 줄 · 스킬 · `@mcp.tool` 이름)를 자동으로 받는다.
  `--since` 새 사유 `inventory-source-changed` · plan `undocumented_count`·`undocumented` · draft 프롬프트 미언급 구획(정보만, unchanged 를 막지 않음). 전문은 여전히 등록 evidence 만.
  재기동 불필요(상주 서비스 무관, wrapup 신선도 판정 셋 다 최신). 미언급 모듈 62개(두 README 공통)를 실제로 반영하는 일은 범위 밖.
- #982 웨이파인더 맵: 완료·100(배달·스킬 링크 13/13 끝). 커밋 10건 `eabb4af..6140388` · 리포트 206.
  Root 일감 본문 `ax:map`(노드 표·다이어그램·안개) + 노드 일감 `ax:node` 표지 · 도구 `ax-projects:wayfinder_*_tool` 8종 · 스킬 `ax-wayfinder`.
- 🔴 Redmine 에서 노드는 **모두 Root 직속**이다 — 파생 트리는 지도 「부모」 칸에만(실측: 조상-후손 blocks 422 · 열린 자식 있는 부모는 안 닫힘).
- 발동 A: 인터뷰 분류가 신규 기능이면 응답에 `wayfinder_ask` 가 실린다(ax-plan 스킬이 조사 전에 묻는다).
- #1000 맵 안개 편집: 완료·100, T1~T5·C1~C6 충족. 커밋 4건 `cb69f60..65241fd` · 리포트 207.
  `wayfinder_edit_propose_tool`/`wayfinder_edit_apply_tool`(fog_add·fog_resolve·fog_to_out·destination·out_edit·out_to_fog·node_out)
  + `wayfinder_propose_tool(graduates)`. 해소 근거는 Root 노트에만(사용자 A). 파생 자식 있는 노드 범위 밖은 거절(A).
- **완료 노드는 범위 밖으로 돌리지 않는다** — 사용자 확인 2026-11-19: node_out 은 마감 정리·중요하지 않아 유보할 때 쓴다(#1000 노트).
- 진행 중 일감 없음(잠금 없음, #1040 마감). 웨이파인더 #741 은 다음 노드 선택을, 다른 일감은 사용자 선택을 기다린다. 운영 분산 배정 기록 0건(실제 발주 0).

## #979·#980 으로 바뀐 것 (운영 계약)

- #979: 검색 로그·`log_history` 에 일감 번호(직접·잠금 관측)와 **그 시점** 스냅샷(제목·「문제·맥락」·작업중 태스크·status)이 남는다.
  `find_history` `issue_id` 필터 · `/rag-logs` 는 당시 스냅샷을 먼저. 현재 Codex 도구에는 `log_history`·`find_history`의 `issue_id`가 노출된다.
- #980: `python -m master.search_usefulness [--issue N] [--json] [--apply]` — 요청별로 반환 문서와 그 일감 커밋 파일·리포트 언급을
  대조해 근거(있음·일부·없음·확인불가)를 추정한다. `--apply` 는 `rag_labels` 에 검증자 auto·「후보」(사람 판정 보존·재실행 멱등).
  운영 실행 완료: labels 2→81(추가 79), 요청 125 = 있음47·일부8·없음20·확인불가50, 연결 80 중 원문 번호 후보 76.
  **확정은 사람만** — `rag_label_tool(status="확정", reviewer, basis)`. 한계: 부모·자식 일감 미추적(#860→#861).

## #211 에서 이어지는 것 — 사용자 결정 대기 (착수 승인 아님)

- 측정(세대 b, 30건 · hangul_only 1/mixed 29): baseline hit@5 .733/MRR .624 · kr_on 더 낮음(.595) · 게이팅 판정 불가.
  실패 8건 중 6건은 BM25 1~2위 정답을 벡터 오답이 밀어냄 · 상위5의 41% 가 `test_*.md` · 진단 「BM25 단독−테스트」 .967/.872.
- 리포트 203 의 개선안 5건(KR 끔 유지 · 혼합 질의 융합 가중 재측정 · 테스트 문서 감점 · 벡터 모델 점검 · 순수 한글 수집)은
  **운영 변경 전 사용자 결정**이다. 검색 가중치는 정답 집합(이제 `reports/203-211-ground-truth.tsv` 30건) 위에서만 손댄다(M2 규칙).
- 벤치: `master/bench_kr.py --gt reports/203-211-ground-truth.tsv [--json]` — 색인 임시 사본·로그 억제로 운영 로그에 쓰지 않는다(실측 1353→1353).
- 커밋 변경 파일 대조는 #980 의 `search_usefulness` 로 도구화됐다(검색 유용성 후보 판정 — 정답 집합 후보 제안은 비범위).

## 남은 관측 (이전 인계에서 이어짐 — 이번에 판정하지 않음)

- `ax-indexer` 30분 timeout 회차 반복 기록과 #971 개명 합성 — 11-17 00:21 이후 회차는 거부 0 으로 끝났다(이벤트 0). 개명 문서 저장은 미확인.
- #964·#966 `ax-batch` 관측 · agy 처리량 감소 보고 · #383 실합성 · #942 relay 한도 연계 · #943·#950 로그 줄 — 재조회 필요.
- `.33`·워커 `client_mcp.tool_search_context` 는 `issue_id`·`purpose` 미전송(#978).

## 지휘·승인·미확인

- 마스터 마지막 담당 기록 claude(2026-11-28, #1050 인수) · 워커 전역 claude(state, 2026-12-01).
  #1039 는 Codex(T1~T3)가 토큰 소진으로 T4 에서 인계했고 Claude 가 이어받아 마감했다(작성 계열 누적 codex·claude).
- worktree 에는 `.venv` 가 없다 — 검사는 `/home/sim/ax-cluster/.venv/bin/python` 으로 돌린다. 마감 뒤 worktree 가 지워지므로 이어지는 명령은 운영 체크아웃에서 실행한다.
- 인계서는 한 벌로 덮어쓰며 끝난 일감 표·목록을 쌓지 않는다(#842·#975, 이번 변경의 상한 500줄).
- 미처리 리뷰: #929 · #930 · #931 · #934 · #829 · #942 의 R 번호 — 각 Redmine 노트. #211·#979·#980 커밋 리뷰·종합 리뷰는 도착하는 대로 각 일감 노트로 붙는다.
- 결정·구현 대기: #326 · #935 · #738 · #941 · #968 · #978. 조건 대기: #272 · #858.
- ⑦ 전진·finalize·파괴적 Git·자동 로드 문서 변경은 기존 사람 게이트를 따른다. 다른 일감은 사용자 선택을 기다린다.

## 바로 다음 작업

- **#1039 완료·100** — 커밋 `56bc955`·`c02c091`·`e065e8e`·`f5d263f`, 리포트 224. 웨이파인더 진행 시 단독·분산을 고르고, 분산은 사이클마다 준비된 티켓만 `ax-projects:wayfinder_dispatch_tool`(기본 드라이런 · `confirm=True`+발주 요청 원문)로 등록 워커에 예약·실행한다. 티켓 한정 권한(#1037)을 Linux stdin/Windows 런처 환경으로 넘긴다. 종료가 확인된 배정만 검수 대기 + 티켓 노트, 미확인은 점유 유지. 공식 통합 221/221, 스킬 규약 54/54.
  T4 중단(00:35 KST, `SKILL.md:100` 접두사 누락) 뒤 재개했다. 인계 당시 `/tmp/ax-1039-checks.sh` 는 재부팅(11-28 11:17)으로 사라져 정본 통합 명령을 직접 썼다.
- 🔴 **#1040 완료·100** — 커밋 `d11d0a0`..`cabf01e`(8건), 리포트 225. `master/interview_ledger.py` 질문 장부(`interview_ask` — 추천 1번 필수·대안 0~3·확신도 0~100) · 입력 장부(`UserPromptSubmit` 훅 `prompt_ledger.py`) · 실패 장부(`check_result_tool`).
  #1040은 관문(`<트윈>/config.yaml` `interview_gate: enforce`)의 질문 등록·실제 입력 원문 대조와 확신도 기록을 도입했다. 답변 판정 계약은 아래 #1051로 바뀌었다.
  `plan_start` 는 열린 실패가 이번 일감 변경(시작 리비전 이후 커밋+미커밋) 안이면 resume, 밖이면 stop. `Stop` 훅 `stop_gate.py` 는 잠금+resume/next+사유 없음이면 막는다(그 일감을 다룬 세션만 · 관문 꺼지면 통과).
  마스터 훅은 `master-local --apply` 로 설치됨(Codex 세션이 실행, `--check` 15/15). **Codex 훅은 사람이 `/hooks` 승인 필요.**
  🔴 **AXCluster 관문 켜짐**(`AXCluster/config.yaml` `interview_gate: enforce`, 2026-11-28 15:30).
  운영 실측(#1049): 설치 훅 명령(Claude·Codex) 입력 장부 기록 · 실 세션 Stop 3회 차단 후 상한 통과(`~/ax-state/.claude/logs/task_queue_2026-11-28.log` `[ledger]`).
  Codex 승인 뒤 15:38:03 입력과 15:38:18 Stop을 같은 세션에서 확인했다. `.33` 요청자 훅은 게임 프로젝트 배달·check 뒤 그 프로젝트 관문을 켠다.
- **#1049 완료·100** — #1040 결함: `prompt_ledger.REPO_CLIENT` 가 `parents[3]`(master/)이라 마스터 훅 둘 다 무동작이었다 → `parents[4]` · 저장소 클라 실호출 검사(A/B). 커밋 `20182f5`.
- **#1051 완료·100** — `7b1f740`·`b065e2e`·`d88f7f1`, 리포트 226. 입력 훅의 `prompt_id`로 질문과 실제 답을 세션에 묶는다. 에이전트는 질문·보기·원문을 함께 읽어 `confirm`·`followup`·`stop`을 제시하고 도구는 원문과 판단 근거를 검증·기록한다. `followup_required`이면 답의 내용을 반영해 같은 단계에 새 질문을 등록한다. Stop 훅은 착수 전 같은 세션의 미처리 답도 감지한다. 세션이 연결되기 전의 미확정 질문은 새 입력 ID로 다시 등록한다.
- **#1042 신규(버그/개선)** — doc_sync draft 가 문서 하나 실패로 배치 전체를 끝내 성공한 수정안까지 잃는다. 우회: `--id` 하나씩 실행.
- 문서 최신화 완료: `readme`·`onboarding`·`modules` codex 수정안 적용·커밋 `be4b920`(사용자 승인). 남은 지적(정보): onboarding Stop 조건에 `next` 누락 · modules `create_map` 규칙(처음 노드 전부 선행 없음) 덜 정확 · README 도구 표에 #1040 `interview_ask`·`check_result_tool` 없음 — 다음 doc_sync 때.
- **#1038 완료·100** — 커밋 `7c4fe88`·`44480a0`·`591150e`, 리포트 223. 서버가 분산 노드 한 건과 실제 워커 한 대를 원자적으로 예약한다. 실행 종료를 확인하면 워커를 풀고 노드는 검수 대기로 유지한다. 승인된 재작업은 같은 티켓을 사용한다. 지도에 워커와 검수 상태가 표시되며 단독 중복 착수와 Redmine 직접 마감을 차단한다. 공식 통합 221/221, 잠금 검사 68/68.
- **#1037 완료·100** — 커밋 `895f7e2`·`e7798e2`·`ffdef2e`, 리포트 222. 워커는 마스터가 서명한 티켓 한 건의 권한으로 스펙·플랜·노트를 읽고, 같은 티켓에 작업·검증 노트를 추가한다. 공식 통합 221/221, 실제 AX 앱과 Redmine 대역 왕복 270/270. 실제 발주에서 권한 발급·주입은 P3 범위다.
- **#1008 P4 → #1050 완료·100** — 위 「#1050 P4 마감」. P5 실증은 사용자 선택 대기.
- #1008에서 합의한 분산 흐름: 명확한 일감만 먼저 만들고 사용자 인터뷰로 스펙·플랜을 확정한다. 사용자 요청 뒤 준비된 일감만 발주하고 결과를 같은 티켓에 기록한다. 이번 묶음의 결과가 모이면 검증하고, 걷힌 안개로 다음 묶음의 인터뷰를 준비한다. 실제 선언은 Git 기준 커밋, 구현·검증·재작업 지시는 Redmine이 정본이다.
- 🔴 #1036 완료·100 — 커밋 `b3fd099`·`bcf684c`·`254d334`·`d13ac7d` · 리포트 221.
  등록은 예정 키 P<n>으로 지도만 쓰고, claim이 일감·선행 blocks·키→번호(부모·선행 참조 포함)를 만든다.
  MCP claim node_id=int|str·propose deps=list[int|str], 스킬 개요·§2·§3·§4 갱신. 번호 지도 하위 호환 유지.
  공식 통합 221/221 · 전수 247파일 A/B 12837/12837·unittest663/663·실패0. test_wayfinder226/226.
  issue_finish: ok=true·registered=true·closed=true·lock_released=true·why="", end=d13ac7d8710bb9b4a74deba903477b1e1050f722.
  wrapup 1차 rc2(인계 대기): ax-task-queue 21:43:27·ax-projects21:43:33 KST 재기동, active·재판정 깨끗.
  운영 #1008에서 후속 5개를 예정 키로 등록(티켓 0) → P1 선점(#1037 생성) → 지도 대조 차이 0을 확인했다.
  예정 키를 받지 못한다는 이전 추정은 실제 MCP 호출 성공으로 정정했다. 별도 시험 Root 정리 시나리오는 미실행. 실증과 배달의 정본은 #1036 노트.
- 세션 시작: `ax-handoff` → `ax-projects:wayfinder_status_tool(741)` 로 Frontier·대조(마지막 확인 차이 0) 재확인.
- 웨이파인더 후속: #1024 완료·100(노드 일감엔 wayfinder_ask 생략 — `interview.record` 가 `map_block.parse_node` 로 판독, 깨진 표지도 생략+[주의] · 커밋 `c12981a`·`34e99a7` · 리포트 216).
  #1027 완료·100(#1024 마감 중 발견의 후속) — `map_block._marker_span` 이 인용(코드 스팬·``` / ~~~ 펜스)을 같은 길이 공백으로 가린
  사본에서 표지를 찾는다 · 인용 밖 깨진 표지는 그대로 거절 · 다섯 호출부(interview·on_node_closed·대조·노드 생성·put_node) 같이 바뀜.
  커밋 `eac2743`·`e2db97e`·`9947183` · 리포트 217. 마감 뒤 C4: 운영 코드 재현 정상 · `wayfinder_status(741)` 차이 0(#1027 노트).
  비범위: 들여쓰기 코드 블록 안 표지는 여전히 표지로 읽힌다(사례 없음).
  #1025 완료·100 — 착수 전 인터뷰 분류에 「검증」(`verify` · 코드 무변경 실물 판정 · 재현 건너뜀 · 웨이파인더 질문 없음) 추가.
  문서 하나(`master/skills/ax-plan/reference/category-verify.md`) · 코드 무변경 · 커밋 `5917ff1`·`a419b0d`·`8456ca1` · 리포트 218.
  `.33` 게임 요청자 인터뷰에도 보인다(공용 규약). 노드 타입 자동 분류(B)·「프리필」 칸은 비범위. 마감 뒤 C4: 운영 `plan_start_tool` 분류 4종 확인.
  🔴 #1028 완료·100 — **웨이파인더 맵은 목적지 + 지금 집을 수 있는 첫 노드로 시작해 자란다**(사용자 지적: 인터뷰가 확정하는 것은
  목적지 하나 · 중간 경유지 설명은 참조 자료 · 처음부터 다 까는 것은 오동작). `create_map` 이 노드 0개·선행 걸린 노드를 거절 ·
  스킬 §2(목적지 → 첫 노드 → 미리보기·동의 → 등록)·§3(노드 마감 뒤 다음 노드 제안). 원인 #982 스펙 「명확·모호 분류 후 맵 작성」→ 스킬 §2.
  커밋 `d0a981b`·`2ee42d6`·`f569e73` · 리포트 219. 마감 뒤 C4 실물: 시험 Root #1029 → 첫 노드 #1030 → 마감 → 제안·등록 #1031 · 차이 0 · 시험 3건 완료로 닫음.
  #1026 은 #1027 과 같은 결함으로 11-25 에 먼저 등록돼 있었다 — 중복으로 「완료」(사용자 결정). 등록 전 열린 일감 조회를 빠뜨린 탓.
- 🔴 **웨이파인더 Root #1008 — 목적지(사용자 정정 2026-11-27): Redmine 노드 일감(스펙·플랜·노트)이 작업 지시서가 되어, 의존 그래프에서
  기다릴 필요 없는 노드(서로 선행 없는 Frontier)를 등록된 워커들에 발주해 병렬로 진행한다.** 순서: 웨이파인더 1차 → 그 결과로 분산작업(work) 개선.
  기억 `redmine-ticket-dispatch-direction` — **골조 경로(work)에 태우는 쪽으로 설계하지 말 것**(내가 처음 그렇게 잡았다 정정받음).
  안개 1: 병렬 노드의 브랜치와 main 적용 — 사용자 의도는 #1008 전용 Root 원격 브랜치 → 코드 작업 노드만 의존 그래프 따라 자식 원격 브랜치 →
  최종 개발 main 머지 · 코드 없는 노드는 브랜치 없음(리포트 처리 A 노트만 / B Root 브랜치 커밋은 미정).
  첫 노드 #1032(프리필, 분류 검증) 완료 — 리포트 220 `8b9dd6f`. 판정: Q2·Q6 **가능**(더미 병렬 실측 `.43`·`.2` 약 8.0초 겹침) ·
  Q1 **조건부-정책**(워커 토큰 `WORKER_SCOPE` 에 Redmine 없음 — κ.0, 실측 403) · Q3·Q5 조건부 · Q4 **막힘**(issue_lock 활성 한 칸, #883) ·
  Q7 막힘-좁음(issue_finish main ff 고정 · 이름은 Root 잎 `wayfinder/<R>/root` + 형제 자식 `wayfinder/<R>/n<N>` 통과).
  리포트 220 §5 제안 노드 5건(P-a 워커 일감 읽기 · P-b 노드 단위 선점 · P-c 일감 발주 · P-d 원격 노드 일감 흐름 · P-e 실증) —
  사용자: 「다섯 개 전부 등록하되 시작할 때 레드마인을 할당하는건 안되는거야? 한 순간에 티켓을 막 발생시킬 필요가 있는건가」.
  종전 register_node는 등록 즉시 일감을 만들었다. 사용자 「이 문제 먼저 수정해」로 #1036에서 선점 시 생성으로 변경·main 반영.
  후속 노드 5건 등록 완료. P1 #1037, P2 #1038, P3 #1039, P4 #1050 마감.
  [주의] `.2` 시계가 마스터보다 약 20초 늦다 — 병렬·로그 상관은 마스터 시각으로.
  노드 착수는 `wayfinder_claim_tool` → `ax-plan` 흐름. 측정 기준선 재실행: `AX_PROJECTS_ROOT=$PWD .venv/bin/python -m master.work.session_provenance`.
  `master.sweep`·`workshop_paths()` 측정은 `AX_PROJECTS_ROOT` 없이 돌리면 실패한다(test_sandbox 포함 — 회귀 아님, 리포트 211 §4).
  🔴 worktree 에서 돌릴 때도 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`(운영 루트)다 — `$PWD`(worktree)를 주면 test_sandbox 4/14 로 실패한다(#910 · 리포트 217 §3).
- #1032·#1028·#1025·#1027·#1024·#1023·#1021·#1022·#1019·#1020·#1018·#839·#1016 해시별·종합 리뷰는 도착하는 대로 각 일감 노트로 붙는다.
- 웨이파인더 후속 일감(착수는 사용자 결정): #1007 `.33` 언리얼 표면(`ax-client` 도구·`infra_finish` map_hook) · #1008 Root 원격 브랜치·노드 서브 브랜치(의존 없는 노드 분산).
- 다른 일감은 착수하지 않는다. 아래 항목은 사용자 선택 대기다.

- #978: `.33`·워커 검색(`client_mcp.tool_search_context`)도 `issue_id`·`purpose` 를 보내게(#979 스냅샷이 거기서도 남도록).
- #980 자동 「후보」 79건 중 사람 확정 여부 — 확정은 `rag_label_tool(status="확정", reviewer, basis)`.
- #211 리포트 203 개선안(혼합 질의 융합 가중 재측정 · 테스트 문서 감점 등)은 운영 변경 전 사용자 결정.
- 기록·이력 조회는 현재 노출된 `log_history`·`find_history`의 `issue_id` 인자를 쓴다.
