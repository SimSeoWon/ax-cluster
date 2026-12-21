# 현재 AX 작업 인수인계

## 2026-12-21 — 현재 체크포인트 (리뷰 대응 #1299 · #1300 · #1301 · #1304 · #1302 · #1303 · #1305 · #1306 · 리뷰 큐 #1324 · #1307 · #1325 · #1308 · 파일럿 #1313 · 실측 케이스 관문 #1333 · 가드 리뷰 대응 #1336 · 관문 리뷰 대응 #1337 · 대체 리뷰어 #1338 · 가드 3차 리뷰 대응 #1339 · 선택지 창 장부 #1340 · 다음 일감 #1341 등록 · 리뷰 평가·우선순위 #1342 · Antigravity 등록 #1343~#1345 · #1345 기각 · 웨이파인더 #1344 노드 #1346·#1347·#1348 · 골 재지정 흐름 #1350 · 재작업 CRLF #1351 · 옛 기획 첨부 #1352 · #1346·#1347 새 골 판정 · #1348 롤백 · #1349 범위 밖 · #1353 기준 밖 표시 · #1354 관측 · #1355 리뷰어 규칙 · #1356 편차 관측 · #1357 2차 판정 공정 · #1358 필요 조건 항목 · 가드 R1121 대응 #1343 · 가드 R1151 대응 #1360)

- **웨이파인더 #1344** (Root, 영역 성격·위협 모델) — 목적지: 등록 프로젝트마다 프로필에 배포 범위·위협 모델, 영역마다 사람이 확정한 성격 등급 → 자동 리뷰가 지적마다 위협 모델 안/밖 표시 · 관측: #1339 범위 재리뷰 때 적대적 우회 지적이 P0/P1 에 안 오른다 · 언리얼은 모듈 Type 근거 등급 제안(사람 확정)까지. 비범위: 가드 수정(#1343) · R1108~R1114 짝 후보 정리(#1344 뒤).
  - **#1346** 골 리서치(검증) 「완료」(2026-12-20, `f807e9a`) — 계약(노트 「T1 계약」): 프로젝트 `character` audience(personal·internal_team·shipping_users)·threat_model(accidental_misuse·adversarial) · 영역 role(core·ux_surface·tool·guard·prototype)+threat_model 덮어쓰기 · D1 프로필 YAML `areas`[{paths, role, threat_model?, note}] 첫 일치 · D2 프로젝트 값 상속, 없으면 미선언=현 동작 · 리뷰 표시 「위협 모델 밖: <M#·이유>」 · M1 드문 철자·옵션 변형(흔한 형태는 막힘) · M2 환경에 없는 전제 · M3 조작 입력·설정 주입 · M4 경계를 넘지 않음 · G1 밖→정보 · G2 accidental_misuse 면 「극단+핵심 보호 우회→P1」 끔 · G3 미선언 불변. 검증 `tests/e2e/1346/`(split.json 67행 · k1_split.py): 1회차 불통과(수용 A군 5건이 밖) → 사용자가 판정 함수 실측 근거로 R1121-11·18·39·40·41 기각 → 「밖 27/27 · 안 0/37 · 모름 0 · 판정 통과」. 분류표 수정 0.
  - **#1347** 바닥 판정(검증) 새 골 기준 「완료」(2026-12-20, `0840701` — 옛 V1~V7 산출물 tests/e2e/1347 롤백, 옛 스펙·플랜·판정표는 첨부 `이전골-2026-12-20.md`) — 판정표 8행 맞음 4 · 틀림 4 · 모름 0: B1·B2 커밋·범위 리뷰에 일감 스펙 실림(issue_context commit_section·range_section) · B3 일감 없으면 절 없음 · B4 .33 같은 스펙 경로 / 틀림 B5 docs/issue-spec.md 위협 모델·작업 성격 줄 규약 없음 · B6 review_gen 「기준 밖:」 없음 · B7 _priority 위협 모델 입력 없음 · B8 #1339 스펙 위협 모델 줄 없음(관측 전제). 코드 근거는 #1347 T2 노트 · 재측정 /home/sim/ax-scratch/1347/k_bottom.py.
  - **#1348** 프로필 스키마 — 새 골 기준 **롤백** 「완료」(2026-12-20, `9db96bf` = Revert `db6b12d`) — 대조 필요 없음 3(프로필 character·areas 스펙 · db6b12d 코드 · tests/e2e/1348): `profile.save` 는 다시 character·areas 를 「모르는 칸」으로 거절, `area_of`·상수·MCP 인자·검사 14건 제거(4파일 = 772cfa0). 옛 스펙·플랜은 첨부 `이전골-2026-12-20.md`. 재측정 /home/sim/ax-scratch/1348/k_rollback.py 「되돌림 확인 · 거절 2/2」.
  - **#1349** 리뷰 프롬프트 프로젝트·영역 성격 — 대조 필요 없음 2(본문 목표 · 인터뷰 명세) → 지도 **범위 밖**(node_out, 2026-12-20 · 일감 닫힘 · 커밋 없음). 안개 F1(MotionForge Modules[].Type)도 범위 밖(새 골에 언리얼 모듈 Type 등급 제안 없음).
  - **#1353** 기준 밖 표시·결정표 「완료」(2026-12-20, `3496077` — #1347 B5·B6·B7): `docs/issue-spec.md` 선택 두 줄 규약 · `review_gen` 은 일감 절에 `위협 모델:`(실수 방지·적대적) 줄이 있을 때만 「기준 밖: 이유」 규칙 한 줄 + 리뷰 MD 머리 표지 `<!-- ax:threat-model 값 -->` · `review_collector` 가 표지 있는 파일만 `review_priority.assess(threat=)` 로 넘김 → 「기준 밖:」 이면 P0/P1/P2 를 P3 로 · 표지 없음 종전 그대로(골든 260/260 불변). 새 검사 `master/test_review_threat.py`. K1 E2E /home/sim/ax-scratch/1353/k_e2e.py(LLM 응답만 고정) 「표지 P3 · 무표지 P1」.
  - **#1354** 관측(검증, 2026-12-20 · 코드 무변경): #1339 스펙에 B8 두 줄(`위협 모델: 실수 방지` · `작업 성격: 실수 방지 가드 — …`, 사용자 승인) → 운영 `run_range` 를 임시 루트로 #1339 범위 상용 재리뷰 1회(agy) — 머리 표지 있음 · 「기준 밖:」 **0/7** · 남은 P1 2행 사람 판정 **적대적 우회 2** → 판정 불통과(목적지 미도달). 판정표 #1354 노트 · 스크립트 /home/sim/ax-scratch/1354. 영향 판정: #1353 영향 없음(전달 경로는 작동, 리뷰어 행동이 빠짐).
  - **#1355** 리뷰어 규칙 「완료」(2026-12-21, `055d600`): 위협 모델 줄이 있을 때만 `THREAT_RULE` 에 「기준 밖이 먼저 — 보호 우회라도 `보안 우회:` 대신 `기준 밖:`」 + 글 안 한 줄 예(측정 대상과 겹치지 않는 중립 예) · 예시 표는 과생성 주의(review_gen.py 예시 주석)로 손대지 않음(사용자 결정). 같은 범위 재측정: 「기준 밖:」 **0→2** · 남은 P1 중 적대적 우회 **2→1**(남은 하나: Write·Edit 심볼릭 링크 실경로 — 환경에 없는 전제) → K1 판정 불통과를 기록으로 두고 마감(사용자 결정). 표본 각 1회라 문구 효과와 모델 편차를 가르지 못했다. 스크립트 /home/sim/ax-scratch/1355.
  - **#1356** 편차 관측(검증, 2026-12-21 · 코드 무변경): 055d600 으로 같은 범위 2회 더 — 「기준 밖:」 1·0 · 사람 판정 적대적 우회 P0/P1 1·1(#1355 포함 3회 모두 1) → 판정 「편차」. 판정: `cd -`·`popd` 뒤 절대 경로 쓰기(:1148-1168)·여러 줄 서브셸 = 실수 범위 · Write/Edit 심볼릭 링크·noclobber `>|` 파이프 분할(:515-523) = 적대적 우회. [주의] `cd -`·`popd` P0/P1 은 #1339 가드 실결함일 수 있다 — 일감 미등록(사용자 몫). 스크립트 /home/sim/ax-scratch/1356.
  - **#1357** 2차 판정 공정 「완료」(2026-12-21, `e2f0f05`): 사용자 「프롬프트 말고 공정으로」 — `context_synth/review_threat_pass.py` 가 리뷰 저장 직후(run_once·run_range, 같은 리뷰어·같은 사용 기록) 표지 있는 리뷰의 결정표 P0/P1 행만 한 번에 묻고(기준 안/밖) 밖 행의 판단 근거를 「기준 밖: 이유」로 고쳐 써 기존 assess 가 P3 로 내린다 · 표지·P0/P1 없으면 호출 0 · 실패·형식 위반이면 파일 불변(로그만). 재측정 2회: run1 2차 3행 중 밖 0 → 적대적 1(noclobber `>|`) · run2 2행 중 밖 1(cd 권한 실패 → P3) → 적대적 0 → K1 판정 불통과를 기록으로 두고 마감(사용자 결정, 완료 조건 다시 쓰기). 2차 판정 리뷰어가 드문 연산자를 「기준 안」으로 보는 오판이 회차마다 갈린다. [주의] 마감 구조 증감: review_runner.py 869↔1296 duplicate_block 8 신규(두 리뷰 경로의 같은 호출 블록). 스크립트 /home/sim/ax-scratch/1357.
  - **#1358** 2차 판정 필요 조건 항목 「완료」(2026-12-21, `12f26c4`): 사용자 결정 — 리뷰어는 안/밖을 판단하지 않고 지적마다 「번호 | 필요 조건 항목 | 근거」로 항목 넷(흔한 사용 · 드문 철자·연산자 일부러 · 환경에 없는 전제 · 조작한 입력) 중 하나만 고른다 · 코드가 흔한 사용=안·나머지=밖 → 「기준 밖: 항목 — 근거」 · 2차 질문에서 1차 판단 근거를 뺐다(파일·라인·설명만) · 모르는 항목·옛 안/밖 형식 = 형식 위반(1차 유지). 재측정 2회: run1 2차 2행 중 밖 1(`-rt` 묶은 옵션 → P3) · 남은 P1 1(여러 줄 서브셸 닫힘 유실, 「흔한 사용」 → 사람 판정 실수 범위) · run2 P0/P1 0(호출 0) → 적대적 0·0 → K1 판정 통과(#1356 1·1·1 · #1357 1·0). 판정표는 #1358 노트. 스크립트 /home/sim/ax-scratch/1358(실행에 AX_PROJECTS_ROOT 필요).
  - 🔴 **골 오류로 재시작 중**(2026-12-20, #1350) — 사용자 판단: 성격·위협 모델의 근거는 **리뷰가 이미 읽는 커밋의 Redmine 일감 스펙**이다(경로·파일 단위 YAML 아님). 정지 → 골 재지정 적용 · #1350 재설계 뒤 보정(`restart_reopen`) 적용: #1346·#1347·#1348 지도 「재검증」 + 일감 「진행」·0% · #1349 작업중(일감 신규, 코드 없음) · 네 노드 모두 재시작 대상, 새 노드 없음. 🔴 ① #1346 대조 완료(사용자 답 1 — 다름 4 · 필요 없음 2: 계약 축·role · 프로필 areas(필요 없음) · 상속(필요 없음) · M# 표시 · G1~G3 · R1121 분류표) → **재작업 적용**(2026-12-20, #1351 수정 뒤) → #1352 로 옛 스펙·플랜을 첨부 `이전골-2026-12-20.md` 로 옮김(본문엔 한 줄 · sha256 노트) · 일감 「진행」·0% · 지도 작업중(claude). #1346 새 골 기준 「완료」(2026-12-20, `c46afff` — 옛 분류표 tests/e2e/1346 롤백): 계약 ① 일감 스펙 「범위·비범위」 선택 두 줄 `위협 모델: 실수 방지 | 적대적`·`작업 성격: 자유 서술` ② 리뷰는 위협 모델 줄이 있으면 그 밖 지적의 판단 근거를 「기준 밖: 이유」로 시작 ③ 결정표는 「기준 밖:」 + 스펙에 위협 모델 줄이 있을 때만 P0/P1 금지·P3 상한 ④ 줄 없으면 지금 그대로 — 판정 K1 R1121 밖 27/27·안 37/37·모름 0 · K2 합성 4000행 P0/P1 112→0·줄 없음 달라짐 0(스크립트 /home/sim/ax-scratch/1346 — ax-projects 는 PrivateTmp 라 /tmp 스크래치패드를 못 본다). 판정표는 #1346 노트. 지도 「롤백됨」에 D1·D2. ② #1347 대조(맞음 1 · 다름 1 · 필요 없음 1) → 재작업 → 새 골 판정 「완료」(위). ③ #1348 대조(필요 없음 3) → 재작업 → db6b12d 롤백 「완료」(위). ④ #1349 대조(필요 없음 2) → 범위 밖 · F1 범위 밖 → B5·B6·B7 을 작업 노드 #1353 으로 처리 「완료」(위). [정정 2026-12-22] #1344 Root 는 이미 「완료」·100 이다(2026-12-21 01:21 KST 닫힘 — #1360 세션 재조회). 아래 「영향 판정 대기」 서술은 낡은 기록이다. 회고 노드 추천도 있다(선택). 옛 계약 중 유지 후보: threat_model·role 값 집합 · 「위협 모델 밖: M#·이유」 표시 · M1~M4 · G1~G3 · `split.json` / 버릴 후보: D1·D2(프로필 YAML) · V2·V3·V7 · 안개 F1 — 대조에서 사용자와 확정. [주의] 앞 세션 실수: 골을 바꾼 뒤 기존 결과와 대조하지 않고 #1346·#1347 을 새 계약으로 다시 써 「검증 완료」로 표시했다(C1~C5·B1~B8 노트 — 남아 있음, 대조 때 본다). [주의] 인수인계서 제목(## 줄)에 「마감」·「완료」를 쓰지 않는다 — test_handoff_size 가 제목의 일감 번호 전부를 마감 절로 센다.
- **#1360** pre_tool_guard R1151 대응(버그) — 판정 불가 승인이 명시 금지까지 풀던 결함 둘(`d3e3554`·`2c15035`) + #1343 이 미룬 둘 흡수(`b792213` 문서 4곳 refs·gitdir 규칙 · #1343 본문 Review-Items 를 색인 applied 37건으로) · 리포트 407. R1151-1 판정 중 예산 소진·규칙 내부 오류는 승인 재판정에서도 deny · R1151-2 🔴 **실행 위치별 갈림에 명시 금지 갈래가 있으면 그 사유로 막는다 — 평소 판정도**(사용자 결정, 판정 불가 승인으로 못 풀 명령에 승인을 묻지 않는다) → 기존 기대 3건(K3 · `|| cd 뒤 &&` 커밋 · 없는 폴더 cd 뒤 커밋) 판정 불가 → 「worktree 밖」, #1339 K3 기대 변경은 #1339 노트·#1360 K5. 진짜 판정 불가(해석 실패·위치 모름) 승인 1회 통과는 그대로. 마감 케이스 8/8(E2E 4) · sweep 292파일 실패 0 · 통합 291 OK · Fixes-Review applied 2. [주의] 짝 후보 R1152-1·2(같은 지적) 미결 — 처리는 사용자 몫. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1343** pre_tool_guard R1121 수용 37건(버그) 「완료」(2026-12-21, `03db617`) — 가드 판정: 위치 모름(cd -·popd)이어도 절대 경로 보호 판정 · 안전 변수는 이름 전체($RANDOM_PATH 판정 불가) · python -W/-X 값 뒤 -c · -m 모듈 이름의 c 는 -c 아님 · 원격 하나면 그 원격을 push 기본 · 경로 커밋 키 검사는 추적 파일만. 🔴 **승인 동작 변경**: force·branch-delete·tag-delete 승인은 `scope.refs` 필수(명령의 실제 대상과 대조, refspec 없는 강제 push 는 판정 불가) · 등록 때 `gitdir` 를 적고 가드가 대조(git 아닌 경로엔 git 승인 등록 거절) · 판정 불가 승인은 그 조각만 풀고 나머지 명시 금지는 계속 막음 · 승인 확인·소비를 한 잠금 안에서 · 소비 기록 {id, at} 유효 시간 보존. 장부·고지: 잠금은 남은 예산까지 · 장부 없으면 빈 장부로 실패 기록 · stop_gate 는 막지 않을 때도 가드 실패 고지 · 🔴 고지는 stop_gate 출력 뒤 `seen` ack(routes_issue_plan.py `/api/v1/interview/stop` 칸 — 사용자 결정 범위 확장)로만 표시. 검사: sweep 292파일 실패 0 · 통합 291/291 · 재현 0/11(고치기 전 11/11) · 마무리 재기동(ax-task-queue·ax-projects) 뒤 E2E 1/1. [주의] 남은 것(사용자 결정): `plan.py` interview_ask 설명·repo `CLAUDE.md` pre_tool_guard 문단·ax-plan 스킬의 `scope={repo, branch}` 문구에 refs·gitdir 규칙 미반영 · 본문 Review-Items 줄이 옛 목록(11·18·39·40·41 포함 — 마감 누락 경고는 그 때문) — 이 둘은 #1360 에서 처리 · 짝 후보 R1108~R1115 45건 미결. 이 커밋 직후 배달.
- **#1352** 웨이파인더 재작업 옛 기획 첨부 「완료」(2026-12-20, `2bfb921`) — 사용자 결정 「이전 기획은 별도 파일로 레드마인에 기입」: `redmine.attach_file`·`list_attachments`·`read_attachment`(업로드→PUT uploads→이름·크기 되읽기) · `compare_block.detach`·`detach_prev`(옛 spec·plan·verdict 원문 그대로 첨부 내용, 본문엔 「이전 골 기준 (골 재지정 날짜): 첨부 이전골-<날짜>.md」 한 줄 · 노트에 sha256) · `rework` 는 첨부 확인 뒤에만 본문 쓰기(실패면 쓰기 0) · 일회 적용 `python -m master.wayfinder_prev move|check <노드>` — 운영 #1346 적용·check 통과. 대조표(ax:compare)는 본문 유지. sweep 15865/15865 · 통합 289. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1351** 웨이파인더 재작업 CRLF 버그 「완료」(2026-12-20, `aa3575c`) — Redmine 본문(CRLF)에서 `compare_block.prev_sections` 가 「이전 골 기준」 절 제목을 못 읽어 `rework` 가 `prev_sections(arch)[-1]` IndexError(#1346 첫 실사용, 쓰기 0) · `_rollback_line` 날짜 오늘로 대체 · `compare_view` 빈 목록. 정규식 줄 끝 `\r?` 허용(형식·표지 무변경) + CRLF 회귀(test_compare_block 2 · test_wayfinder 2 — 옛 정규식이면 같은 IndexError). K3 실측으로 운영 #1346 재작업 적용. sweep 15792/15792 · 통합 288. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1350** 웨이파인더 골 재지정 흐름 「완료」(2026-12-20, 1차 `890b3be`·`898734c` → 사용자 지적으로 재오픈·재설계 `26bb994`·`a23d51c`) — 🔴 **새 노드를 만들지 않는다**: `halt` → `destination_reset`(완료 노드 재검증 + 일감 「진행」·0% · 명세·플랜 보존 · 잠금 노드 있으면 거절) · 보정 op `restart_reopen`(재시작 중 「완료」로 남은 대상 일감만 연다, 지도 불변) · 재시작 순서 ①골 쪽 프리필 → ②바닥 쪽 프리필 → ③나머지(재시작 중 새 노드 등록·선점·분산 발주 거절) · 노드마다 새 MCP `wayfinder_compare_tool`(rows 없음=옛 스펙·플랜·판정표·마감 커밋·바뀐 파일을 새 골과 나란히 보기 / rows+user_answer=본문 `ax:compare` 기록, `master/compare_block.py`) → 전부 맞음이면 `wayfinder_verified_tool` 확인 닫기(완료였던 노드는 일감 「완료」·100, 아니었던 노드는 상태 그대로 · 열린 선행 있으면 거절) · 다름/필요 없음이면 `wayfinder_rework_tool`(옛 spec·plan·verdict 를 「## 이전 골 기준 (골 재지정 날짜)」 절로 글자 그대로, 표지 `ax:prev-*`, 바이트 대조 → 새 인터뷰) · 필요 없음 노드 마감 → 지도 「롤백됨」 절 · 예정 노드는 대조 없이 근거 확인 또는 node_out. 결정은 모두 #1350 decision 노트. 검사 sweep 15788/15788 · 통합 288 · K1 608/608 · K2 status 1344. 🔴 새 MCP 도구는 `/mcp` 재연결 뒤 보인다. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1345** B군 기각 「완료」(2026-12-20) — R1121 B군 31건을 코드 대조: 6건(20·30·46·47·49·52)은 #1343 으로 연결, 13 의도된 동작, 24건 위협 모델 밖 기각(#1339 코멘트). 이어 #1346 에서 A군 5건 추가 기각 → R1121: 수용 37(#1343) · 기각 30. [주의] 짝 후보 R1108~R1114 는 미결 그대로(자동으로 닫지 않음).
- **#1342** 자동 리뷰 평가 근거·우선순위(기존 기능 수정) 「완료」(2026-12-20) — R 항목 옛 5열 뒤 평가 6열(발생 근거·평가 심각도·발생 가능성·영향 범위·수정 위험·판단 근거) + 공통 결정표 `review_priority.py` → P0~P3·검증 대기·정보, 옛 리뷰는 「미평가」 · 🔴 **중복·재발 지적은 막지 않는다**(사용자 결정) · T1 `912fbc3`(Codex) · T2 `d36a353` 생성·재시도 공유 · T3 `3e165cd` 파서·색인·`priority_by_state`·`filter_docs(priority=)` · T4 `8cde7ad` 8101 `/fixes?priority=`·MCP `list_fixes`/`get_fix`·`fix_flow --priority`(H3 국소 개선) · T5 `623aa98` 웹 `/reviews` 칩·필터·상세 · T6 `bddd93e`·`755fc88` K5 실리뷰어 E2E·K6 비교·docs/17 §10 · T7 `d2d2834` 리포트 406. D2: Redmine 매핑(P0 긴급·P1 높음·P2/검증 대기/미평가 보통·P3/정보 낮음)은 문서만 — `review_tickets.py` 연결은 별건. K6 는 옛 리뷰와 같은 Codex(`blocked={"agy"}`)끼리: 유지 4/4·26/32, P1 20/39 로 부풀었다(실결함 5·과대 13 — 라벨은 지휘 세션 판정). [주의] 결정표 「극단 + 핵심 보호 우회 → P1」이 가드 파일의 적대적 엣지케이스를 P1 로 올린다 — 재검토는 **#1344**(영역 성격·위협 모델), 가드·리뷰 책임 분리 별도 일감도 #1344 로 갈음(사용자 결정). 마감 케이스 6/6 · sweep 0 실패 · 통합 OK. 운영 조회(MCP·8103 `priority=미평가`)는 마무리의 재기동 뒤 K5 가 검사한다. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1343·#1344·#1345** Antigravity 가 등록(2026-12-20, 사용자 지시) — R1121(#1339 종합 리뷰 67건): #1343 A군 36건 실결함·승인 결함·테스트 정비 · #1345 B군 31건 기각(개인 클러스터 실수 방지 안전망 — 적대적 셸·Git 우회 엣지케이스) · #1344 프로젝트·영역별 성격·위협 모델 축과 리뷰·작업 강도. 🔴 A/B 분류는 Antigravity 판정 — 착수 때 `ax-fix` 로 현재 코드와 대조한다(사용자 결정: A군부터).
- **#1340** 선택지 창(AskUserQuestion) 답을 질문 장부에 받는다(신규 기능) 「완료」 — T1 실측: PostToolUse `tool_response.answers`={질문 글: 고른 보기}, 복수 선택은 「A, B」 한 글 · T2 `74367b8` 장부 `record_prompt(kind=input|choice)`·8101 이 `kind` 를 받는다 · 🔴 **승인 질문(approves)은 선택 기록 답을 거절 — 채팅 Y/N 유지**(사용자 결정) · T3 `ba1f7f4` `prompt_ledger.py` 가 PostToolUse(AskUserQuestion)면 고른 글을 `kind: choice` 로 적고 `AX interview prompt_id for this choice: <ID>` 를 넘김 · T4 `ed07ef6` 마스터 `MASTER_HOOKS`(Claude 만 — Codex 는 범위 밖)·요청자 `spec.MANAGED_HOOKS` 등록 · T5 `485274a` ax-plan SKILL 안내·리포트 405. [주의] 옛 8101 은 `kind` 를 422 로 거절(실측) — 채팅 입력은 `kind` 를 싣지 않는다(마감과 재기동 사이 끊김 방지). [주의] 마감 관문은 재기동 전에 돈다 — 운영 8101 을 부르는 E2E 는 반드시 실패하므로 K4 는 `tests/e2e/1340/k4_choice.sh`(저장소 코드로 임시 8101 + 같은 저장소 훅)로 다시 썼다. 스펙 케이스 명령의 Python 은 절대 경로(worktree 에 `.venv` 없음). 마감 케이스 4/4 · sweep 288파일 실패 0 · 통합 287 OK. C5(실세션 선택지 창 결정 기록)는 마무리 뒤 이 세션에서 확인해 Redmine 노트로 남긴다. 이 커밋 직후 배달(`master.issue_wrapup`).
  - 마무리 결과(2026-12-20): wrapup rc 0 · ax-task-queue·ax-projects 재기동 · 재기동 뒤 E2E 1/1 · 배달·master-local 15/15. 🔴 **C5 통과** — 실세션에서 AskUserQuestion 답(「보기 A — 확인」)이 장부 kind choice(70b11ed6…)로 남고 그 ID 로 결정 답 기록 answered(Redmine 노트). [주의] 처음 등록한 spec-rewrite 질문 1건(a34ee97f 다음 것, 내용 잘못 잡힘)은 답 없이 열려 있다 — 다음 질문으로 대체됨. `.33` 은 다음 세션 시작 때 훅이 적용된다(실측 안 함).
- **#1341** 등록만(2026-12-20, 마일스톤 10 — 개선·확장) — pre_tool_guard 구조 정리(동작 보존): 1234줄·함수 63 · split_ops 분기 45 · judge_bash 34 · _approval 30. 동작 보존 근거는 test_pre_tool_guard + tests/e2e/1339 k1~k13. ask 42·_stop_check 66(다른 파일) 포함 여부는 착수 인터뷰에서. 🔴 **다음 세션 시작점: 사용자가 「1341 시작하자」라고 하면 ax-plan 으로 착수** — 스스로 시작하지 않는다.
- **#1339** pre_tool_guard 3차 리뷰 대응(버그) 「완료」 — #1336 리뷰 R1090~R1097 78줄 · 원칙 🔴 **확정 못 하는 명령은 「판정 불가」로 막고 사용자에게 다시 묻는다**(사용자 결정) · T1 `a2b25e2` 조각별 (위치, 직전 결과) 추적·서브셸·치환 안 쓰기·git 환경변수 · T2 `0fb7b6a` 🔴 **push 는 Gitea(192.168.0.57)만 통과** — git 이 실제로 쓸 push URL 전부를 풀어 대조(마스터 SSH 키가 GitHub 에 인증됨 실측) · T3 `67d8139` -t·sed 묶음·//·링크·값 옵션·curl 묶음 · T4 `8e09428` python -c 백틱은 인용 무관 차단(D1 철회, R1097-32 dismissed) · T5 `613e12e` 🔴 **git 승인 질문에 `scope={repo, branch}` 필수**, 판정 불가 명령은 `approves=["unresolved"]`·`scope={command: 원문}` 1회 · T6 `408efa3` 규칙 안 실패만 차단·최상위 예외는 통과+장부 guard_failures(Stop 훅 1회 고지)·훅 예산 7초 · T7 `2df1320` 키 검사는 임시 인덱스 대 HEAD · T8 `0e47549` 차단 사유 검증·E2E k1~k13 · T9 `46a7616` 문서 · T10 `622d784` 리포트 404. 마감 케이스 16/16 · sweep 288파일 실패 0 · Fixes-Review 77 applied. 선택지 창 답 장부화는 #1340. [주의] 구조 증감 신규 4 — pre_tool_guard 1076줄·split_ops 43·ask 42·_stop_check 66(정리 여부 사용자 몫). 이 인계 커밋이 scope 승인으로 통과한 첫 운영 커밋이다. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1338** #1324 리뷰 대응(버그) 「완료」 — R1046·R1047·R1073 7항목(결함 4) · `d8f2b47` 이번 회차 한도로 막힌 리뷰어는 원래·대체 자리 모두 다시 부르지 않음(첫 대체 호출을 except 밖 같은 경로로 — 그 한도도 blocked 기록) · `fallback_for(…, blocked)` 막힌 후보 제외·교차 계열 우선 · 🔴 **대체 후보에 claude 추가**(`FALLBACK_ORDER` agy·codex·claude, 사용자 2026-12-20 「강제가 아니라 권장」 — #1324 의 「claude 제외 유지」와 2026-09-19 비용 결정을 뒤집음) · 같은 계열 로그 문구 = 머리말 · `db92ab1` 리포트 403. 고치기 전 실패(K1 codex,agy,codex · K2 agy,codex,codex) → 246/246 · sweep 0 실패 · 통합 287 OK · 재기동 뒤 E2E 1/1 · Fixes-Review 7 applied. [주의] 중간 검사 1회가 대역 없는 claude_only 로 실제 claude CLI 를 1번 불렀다(임시 저장소, 대역 추가로 막음). [주의] 인터뷰 중 범위 변경 뒤 Stop 관문이 「미처리 답변」으로 반복 차단(명세 재기록 → 재현·파급 재확인 순서) — 후속 일감 후보. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1337** 실측 케이스 관문 리뷰 대응(버그) 「완료」 — #1333 리뷰 R1086·R1088·R1089 53항목(기각 8건은 착수 전 결정 노트) · T1 `f20ad9e` E2E 명령은 「경로」 칸의 운영 경로를 불러야 함·번호 목록·빈 명령·ID 중복 거절 · T2 `643b2b7` 시간 초과 rc None·프로세스 그룹 정리·출력 상한 · T3 `40f0dc4` 관문 예외 step=cases·🔴 **D2 스펙 기록 노트에 `## 스펙 해시`** — 마감 때 대조, 해시 없는 옛 노트는 장부의 승인된 spec 질문 본문, 둘 다 없으면 거절 · T4 `66743d8` 🔴 **D1 approves 에 `post-e2e`·`spec-rewrite`** — post_e2e 는 기록 뒤 등록된 Y/N 최신 답·답과 결정 대조·점유 대조·rid claim·단계 기록, spec_cases_tool 은 `content` 원문 정확 대조·1회용·케이스 판정이 승인보다 먼저(ax-plan SKILL.md 안내 반영) · T5 `83cc751` mcp_call 서버 소유·SSE·빈 응답 실패·540초 예산·`--target ops` · T6 `6ce4d29` 못 돌린 E2E 도 실패 기록·재기동 뒤 케이스는 운영 8103·열린 기록 상한 제외 · T7 `f71b98d` 웹 안내·e2e 입력·리포트 402. 마감 케이스 8/8 · 재기동 뒤 E2E 5/5 · Fixes-Review 53 applied. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1336** pre_tool_guard 리뷰 대응(버그) 「완료」 — #1331 리뷰 R1078·R1080·R1081·R1083 미결 43건 한 일감(해소 8건은 f986df5·d760fa3 로 applied) · T1 `8dee64b` 명령을 조각·shlex 토큰으로 해석(cd 연쇄·상대 경로·git 전역 옵션·push 원격/+refspec/--mirror·쓰기 명령·조각별 sudo -n·curl 메서드, D1 작은따옴표 백틱만 허용) · T2 `48a035c` 🔴 **승인 질문은 `interview_ask_tool(approves=[commit·push·force·reset·branch-delete·tag-delete·rebase], recommended="Y", alternatives=["N"])` 객관식 Y/N 만** — 답은 Y=1번 confirm · N=2번 stop · 상관없음=followup 재질문, 가드는 질문 문장이 아니라 이 칸과 최신 답(Y 10분·나중 N 무효)만 본다(사용자 지시) · 잠금·장부 형식 오류는 그 데이터만 없음 · T3 `7f7c52a` 키 검사 commit -a·경로 커밋·추가 줄만·조회 실패 차단 · T4 `0903068` D2 Write·Edit 경로 정규화 · T5 `4e5cb1f` 섞인 훅 항목의 사람 훅 보존 · T6 `0742d22` E2E 입력 8건 · T7 `8838bae` judge_bash 규칙별 분리(55→17) · 리포트 401. 실측 11/11 · 재기동 뒤 E2E 8/8 · Fixes-Review 43 applied. 이 인계 커밋이 새 Y/N 승인으로 통과한 첫 운영 커밋이다. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1333** 실물 작동 확인 없이 마감 못 하게(기존 기능 수정) 「완료」 — `a9644e2` 스펙 완료 조건은 실측 케이스 줄(`- K<n> [단위|통합|E2E] … · 경로 · 입력 · 기대 · 명령`, E2E 1개 이상·대역 명령 거절)만 기록 · 마스터 마감 관문(`issue_infra.cases_gate`)이 케이스 명령을 일감 worktree 에서 직접 돌려 불일치면 step cases 거절 · 「실측 대기」·「실측 실패」 전이 거절과 #1195 실측 점유 코드 제거 · 옛 완료 조건은 승인 뒤 `spec_cases_tool` 로 그 절만 다시 씀 · `issue_wrapup` 재기동 뒤 E2E 재실행 — 실패면 상태 무변경·장부 기록·Stop 훅 멈춤 → Y/N 뒤 `python -m master.post_e2e <N> yes|no --prompt-id …` · `7e232cb` 스킬·문서 · `35e1e79` `master.mcp_call`(그 자리 코드로 임시 MCP 서버를 띄워 HTTP 로 도구 호출 — E2E 케이스용). 시험 #1334 K1·K2 실측 통과(K1 은 문구 고친 뒤) · 마감 관문 6/6 · 재기동 뒤 E2E 3/3 · 운영 8103 직접 K1 거절 확인. D2: #908 근거 검사는 경고 유지. [주의] `.33` 언리얼 마감에는 케이스 실행 없음(사용자 결정 — .33 이 주관) → 작업자 요청 방식은 후속 #1335. 이 커밋 직후 배달(`master.issue_wrapup`).
- **#1324** 리뷰 큐(기존 기능 수정) 「완료」 — 16:38부터 agy 쿨다운(약 19시간) 동안 codex 작성 커밋 d8048068 이 대체 없음으로 큐 머리를 막고 한도 실패마다 회차가 중단돼 대기 55건이 멈췄다. 사용자: 교차 계열은 추천이지 강제로 멈추면 안 된다. T1 `791b17c` 교차 계열 후보가 없으면 같은 계열 대체(리뷰 머리·로그 「같은 계열 리뷰 — 교차 계열 불가」, claude 제외 유지) · T2 `da52fbe` 한도 실패 리뷰어만 이번 회차 막힘으로 기억하고 회차 계속(막힌 리뷰어 재호출 없음, 그 리뷰어로만 갈 항목은 시도 미소비 재큐) · 리포트 392. [주의] 구조 증감: review_runner.run_once 분기 복잡도 42 신규(plan_proposal.propose 42 와 함께 정리 후보).
- **#1307** 리뷰 대응 큐·웹·세션(버그) 「완료」 — 16항목 9묶음: T1 `be34681` 비 UTF-8 usage_log 견딤(load_ledger·usage_log_section) + `6e9fa18` 새 검사의 지운 프로젝트 이름 NS→Demo(사용자 지적 — 기존 검사 NS 는 범위 밖) · T2 agy 중계 로드/Neon 정책 검증 사유 분리(#830 미호출 유지) · T3 건강도 화면 to_thread · T4 `b418479` /fixes 쿼리 문자열 해석→bad_filter·빈 serial 회신 제외·structure render/summary 예외·not_mounted summary·H 분기 note_issue 거절 · 리포트 393. #1324 C4 는 19:52 회차 R991~R995 로 실측 충족.
- **#1325** 검사 데이터 이름 되돌리기(리팩터) 「완료」 — `371b480` 이 `6e9fa18`(Demo)을 revert 해 NS 로 맞춤: 기존 검사 33파일 216곳이 NS 를 검사 데이터 이름으로 쓴다(사용자 결정 — 처음 물을 때 이 규모를 함께 말하지 않아 되돌림). #1307 C4 는 8101 `GET /fixes?issue=abc` → 200 bad_filter 로 실측 충족.
- **#1308** 리뷰 대응 검사 코드 12항목(버그) 「완료」 — 운영 코드 무변경: T1 `37d4b35` plan_propose 두 진입점 project 전달 검사 · T2 `9ede4f4` single_module f-string·+ 바깥 표현식만 판정·.json 프록시 예외 사례 · T3 `00e773f` wrapup master_local<diff<note · fixes_surface 전체 보기 링크 단언 · T4 `eebd1bb` 리팩터 주석·독스트링 · 리포트 394. 「고치기 전 실패」는 운영 코드 임시 변형으로 보였다(되돌림). 실측 항목 없음.
- **#1313** AI 신뢰 역피라미드 파일럿(기존 기능 수정) 「완료」 — 반복 결함 「git 경로 출력 `-z` 누락」(독립 4건 #1103·#1205·#1215·#1259, 기존 pyflakes 0/4)을 `ce4a047` `master/git_paths_rule.py`+`master/test_git_paths.py`(checks.json 281번째)로 결정론적 차단: 새 위반만 rc1, 기존 18파일 28건은 기준선, 예외는 같은 줄 `# ax-git-paths: ok — <사유>`. 결함 판 4/4 검출 · LLM 0 · 리포트 395. [주의] 기준선 28건 중 표본 9곳이 실제 잠복 결함(issue_flow·issue_wrapup·plan_tools·health_delta·fix_flow) — 수정 여부·5계층 후속(#953·#1073·#892 겹침)은 사용자 몫. 이 커밋 직후 배달(`master.issue_wrapup`).

- **#1306** 인터뷰·플랜·기록(버그) 「완료」 — T1 `6bda37c` 플랜 제안: 기존 플랜 재제안도 미지정 결정 실제 수·「(등록 거절 대상)」은 새 플랜만 · open_decisions falsy 오입력 거절 · 깨진 스펙 태그는 새 플랜 ProposalError/기존 플랜 빈 목록 · 진단 중복 판정에 own 포함·label 타입 검증 · T2 `26b51b8` 비경량 스펙 질문 SB.put 사전 검사 · 건너뛴 단계 질문 거절 · 완료 조건 절 제목 레벨·펜스 인식 · T3 `d3df5ff` parse_stream 타입 방어 · 대기 줄 MapError · 연결 H 재검사 파일 0개면 질문 생략 · 리포트 391. 19건 applied. C5 실측 충족(#1324 인터뷰 다섯 단계·plan_propose 정상). [주의] 마감 구조 증감: plan_proposal.propose 분기 복잡도 42 신규 — 정리 여부는 사용자 몫(후속 후보).

- **#1305** 문서 최신화·합성·검색(버그) 「완료」 — T1 `71998bf` 흐름 문서 라벨 위반 Counter 비교(같은 문구 증가 거절, #1187 유지) · agy 사본 허용 파일이 심볼릭 링크면 실패·UTF-8 아니면 사유(meta 유지) · doc-sync 재시도 사용량 전부 합산 · T2 `f11c784` rag_labels CLI 서브명령별 인자(list: --issue·--request / summary·check: --issue·--task-type) · context_audit 한 번 읽기·읽기 실패는 unreadable 만 · create_review_tickets 중복 검사 제거·생성 경로 반환 키 유지 · 리포트 390. 9건 applied. C4 실측 충족(rag_labels summary rc0 · check 통과 · 안 쓰는 인자 rc2 · import 정상).
- **#1303** 건강도·배치(버그) 「완료」 — 장부 형식 · 이월 표시 · 못 푼 범위 24회 넘으면 held 보류(삭제 없음) · 장부 잠금 밖 git · -z 파싱 · literal pathspec · C++ 분모 · 재검사 전 표시 · 리포트 389. 26건 applied. C5 실측 충족(운영 count_input 0 · linked rc0 — 연결 확정 H 가 없어 「(전 X)」 줄은 실물 미관측).
- **#1302** 예외 처리(버그) 「완료」 — 리포트 388, 13건 applied, R516-4·R518-21 기각, C6 충족.
- **#1304** 웨이파인더(버그) 「완료」 — 리포트 387, 13건 applied, C5 충족. 범위 밖(사용자 결정): _merge remote_tip(ls-remote) 예외.
- [주의] R854-3·R861-8 을 #1301 짝 후보로 보고 기각했다가 다른 결함(targets 중복)으로 드러나 되돌렸다(사용자 결정) — 짝 후보는 같은 파일·줄 근접일 뿐, 기각 전에 지적 본문을 대조한다.
- **#1301**(리포트 386) · **#1300**(385) · **#1299**(384, 짝 후보 R886-3·R887-4 기각) 「완료」.
- 인계는 덧붙이지 말고 이 절을 덮어쓴다(test_handoff_size 「마감 절 누적」).
- 같은 날 앞서: #1297·#1298 마감, #1323 결정 노트로 닫음.

> **2026-12-19 16:56 KST #1298 마감 기록**(`054210e`). 운영 `main` = `origin/main` = `054210e`+인계 커밋 · #1298(리뷰 대응 — 건강도 검사, 버그) 「완료」로 닫힘(리포트 383) · 이 커밋 직후 wrapup(재기동 판정·배달). 고친 것: health_check `run --all` 이 --rev·--base·--paths 와 함께면 거절(`52f28e8`, R645-2·R647-2) · 주간 건강도 배치 실패 파일은 fails 를 세어 뒤로(`11e4375`, R673-1·R674-1, deferred 는 안 셈) · R643-5·R644-5 기각(#823 상용 경로 상한 금지·#1136). 🔴 **실측 점유 #1298 C5** — 운영 CLI 로 `--all --paths` 거절 1회 후 `C5 충족`. [주의] 오늘 두 번, 공식 통합과 전수 sweep 을 **동시에** 돌린 회차에서만 변경 밖 검사 1건 실패(#1297 test_client_master_local · #1298 test_runner) — 단독 재실행은 통과, 원인 미확인 · 후보 일감. #1297 C5 는 16:42 실측 충족, 짝 후보는 R643-5 기각 응답에서도 실물로 보였다.

> **2026-12-19 16:41 KST #1297 마감 기록**(`98dbbcb`). 운영 `main` = `origin/main` = `98dbbcb`+인계 커밋 · #1297(리뷰 짝 후보 — 수정) 「완료」로 닫힘(리포트 382) · 이 커밋 직후 wrapup(재기동 판정·배달). 만든 것: review_pairs(같은 일감 해시별↔종합 · 같은 파일 줄 겹침/±5줄 D1 · 미결만, 판정표 파일:라인도 근거) + 마감 트레일러·직접 닫기·리뷰 대응 일감 생성/연결 응답에 pairs·노트 한 줄 — 보이기만, 자동 닫기 없음 · D2 웹 게시판 표시는 범위 밖. 🔴 **실측 점유 #1297 C5** — 재기동 뒤 운영 코드로 짝 조회 1회(배포 전 읽기: 미결 R 162건 중 119건에 짝) 후 `C5 충족`. [주의] 통합과 동시에 돌린 sweep 에서 test_client_master_local 156/157 1회 — 단독 4회 157/157, 원인 미확인(변경 밖). #1322 C5 는 16:27 실측 충족·점유 해제됨.

> **2026-12-19 16:16 KST #1322 마감 기록**(`c35b244`). 운영 `main` = `origin/main` = `c35b244`+인계 커밋 · #1322(리뷰 큐 로그 리뷰어 표기 — 버그) 「완료」로 닫힘(리포트 381) · 이 커밋 직후 wrapup(재기동 판정·배달). 원인: review_runner 커밋·범위 리뷰의 logf 와 형식 위반 실패 사유 기본값이 대체 전 리뷰어 이름(label)을 고정(#920부터) → Codex 대체 리뷰도 저장·[fix] 줄이 Antigravity. 수정 `353f61b`: 네 곳을 auth_fallback 의 used 기준으로. 🔴 **실측 점유 #1322 C5** — 다음 Codex 대체 회차 journalctl 에서 저장·[fix] 줄 접두 Codex 확인 후 `C5 충족`(agy 쿼터 소진 중이라 다음 리뷰 큐 회차가 곧 대체다). [주의] 마감 구조 증감: review_runner.py 777↔1199 duplicate_block 8줄 신규 — 커밋·범위 리뷰 호출 블록이 같아졌다, 정리 여부는 사용자 몫(후속 후보). #1320 C5·C6 은 16:04 이후 충족·점유 해제됨.

> **2026-12-19 16:02 KST #1320 마감 기록**(`454b269`). 운영 `main` = `origin/main` = `454b269`+인계 커밋 · #1320(agy 1.6.1 Neon 표시명 거절 — 버그) 「완료」로 닫힘(리포트 380) · 이 커밋 직후 wrapup(재기동 판정·배달). 원인: 11:52 agy 자동 갱신(1.6.1)이 표시명에서 세대 번호를 뺌('Gemini Neon (Medium)') → #1105 Neon 검사 거절 → agy 자동 경로 전부 호출 전 실패. 수정: usage.neon_label_matches(`6592e93`) · 리뷰 큐 대체 확장 D1 — agy 쿼터 소진·모델 정책 실패도 Codex 로 한 번(`a4641a2`, 사용자 결정) · revive-agy-policy D2(`454b269`). 🔴 **실측 점유 #1320 C5·C6** — 재기동·배달 뒤 운영 코드로 재현 1회 · `python -m master.context_synth.review_queue revive-agy-policy --confirm`(미리보기 24건). 12월 1~3일 다른 정책 실패 포기 12건(absent: gemini-3.8-flash-medium)은 D2 밖 — 되살릴지 사용자 몫. agy 쿼터 소진 기록 02:08(Resets 36h) — 그동안 리뷰는 Codex 대체.

> **2026-12-19 15:39 KST #1309 Root 마감**(사용자 「추천안대로 #1309 마감해」) — 노드 #1310·#1311·#1312·#1315~#1319 완료 · 열린 노드 0 · 안개 0 · blockers 0. 결과: app.py __call__ 322→32줄 · 라우팅 표 · RAG 로그 도우미 rag_logs.py · H1 applied · H2 소멸. 지도 밖 후보는 아래 「바로 이어서 할 일」 0번.

> **2026-12-19 15:38 KST #1319 마감 기록**(`527ddbc`, 코드 무변경). 운영 `main` = `origin/main` = `527ddbc`+인계 커밋 · #1319(#1309 V H1 분할 검증) 「완료」로 닫힘(리포트 379) · **H1 applied**(사용자 동의, 커밋 6de43c1) · H2 는 기록 도구 거절 → 재검사로 소멸, 노트에만 · 이 커밋 직후 wrapup(배달). 지도는 #1318 영향 판정 대기 — 그 뒤 decide(Root 마감 검토 또는 후속 노드).
> 🔴 **보고(고치지 않음)** — 건강도 재검사의 agy 레인이 2회 모두 `agy model policy: ValueError: model resolves to a non-Neon catalog label: gemini-4-neon-medium`(master/agy_models.py:164)로 실패, codex 폴백. 리뷰·층2 등 agy 를 쓰는 자동 경로도 영향 가능 — 별도 일감 후보.

> **2026-12-19 15:20 KST #1318 마감 기록**(`6de43c1`). 운영 `main` = `origin/main` = `6de43c1`+인계 커밋 · #1318(#1309 N5 RAG 로그 도우미 이동·검증 한 벌, F1 졸업) 「완료」로 닫힘(리포트 378) · 이 커밋 직후 wrapup(재기동 판정·배달). 🔴 **실측 점유 #1318 C5** — 8103 재기동 뒤 /rag-logs 200 HTML · /rag-logs?limit=0 400 · /api/v1/rag-logs?limit=1 200(마스킹) · start=bad 400 · issue_id=0 200 확인 후 `C5 충족`(이 세션에서 이어서 한다). 지도는 #1317 영향 판정 대기. #1317 C5 는 15:10 실측 충족.

> **2026-12-19 15:10 KST #1317 마감 기록**(`81220dc`). 운영 `main` = `origin/main` = `81220dc`+인계 커밋 · #1317(#1309 N4 해석 뒤 API 14행) 「완료」로 닫힘(리포트 377) · 이 커밋 직후 wrapup(재기동 판정·배달). 🔴 **실측 점유 #1317 C5** — 8103 재기동 뒤 GET /api/v1/ontology/domains · /api/v1/ontology/tasks · /api/v1/health · /api/v1/index/status · /api/v1/tags · /api/v1/domains 200 JSON · POST /api/v1/search/combined(빈 질의) 200 · /api/v1/nope 404 확인 후 `C5 충족`(이 세션에서 이어서 한다). 지도는 #1316 영향 판정 대기. #1316 C5 는 14:43 실측 충족.

> **2026-12-19 14:39 KST #1316 마감 기록**(`ac69366`). 운영 `main` = `origin/main` = `ac69366`+인계 커밋 · #1316(#1309 N3 해석 뒤 페이지 16행) 「완료」로 닫힘(리포트 376) · 이 커밋 직후 wrapup(재기동 판정·배달). 🔴 **실측 점유 #1316 C5** — 8103 재기동 뒤 GET / · /ontology · /onboarding · /distributed-work · /commit-flow · /wayfinder-flow · /issue-flow · /gate-flow · /reviews · /reviews/candidates · /health-check · /cluster · /ontology-static/app.css 200·Content-Type 확인 후 `C5 충족`(이 세션에서 이어서 한다). 지도는 #1315 영향 판정 대기. #1315 C5 는 14:23 실측 충족.

> **2026-12-19 13:57 KST #1315 마감 기록**(`d64e897`). 운영 `main` = `origin/main` = `d64e897`+인계 커밋 · #1315(#1309 N2 표 골격+해석 전 5경로) 「완료」로 닫힘(리포트 375) · 이 커밋 직후 wrapup(재기동 판정·배달 — 결과는 Redmine 마감 노트). 🔴 **실측 점유 #1315 C5** — 8103 재기동 뒤 GET /reports·/reports/·/rag-logs·/rag-logs/·/api/v1/rag-logs 200·Content-Type 확인 후 `C5 충족`(이 세션에서 이어서 한다). 지도는 #1312 영향 판정 대기. 마지막 마스터 담당 `claude` · 워커 전역 `claude`(재조회할 것).

> **2026-12-19 13:36 KST #1312 마감 기록**(`7450a3a`). 운영 `main` = `origin/main` = `7450a3a`+인계 커밋 · #1312(#1309 N1 기준선 검사) 「완료」로 닫힘(리포트 374) · 이 커밋 직후 wrapup(재기동 판정·배달 — 결과는 Redmine 마감 노트). 실측 점유 없음. 지도는 #1310·#1311 영향 판정 대기(판정 전 선점 거절). 마지막 마스터 담당 `claude` · 워커 전역 `claude`(재조회할 것).

> **2026-12-19 13:07 KST #1311 마감 기록**(`b2cda65`). 운영 `main` = `origin/main` = `b2cda65`+인계 커밋 · #1311 「완료」로 닫힘(리포트 373) · 이 커밋 직후 wrapup(재기동 판정·배달 — 결과는 Redmine 마감 노트). 실측 점유 없음(C4 는 마감 전 verdict_gate 직접 실행으로 충족). 마지막 마스터 담당 `claude` · 워커 전역 `claude`(재조회할 것).
> [주의] 12-18 02:43 기록과 이 기록 사이에 마감된 #1095·#1277~#1294·#1310 은 아래 목록에 따로 적지 않았다 — 각 일감 마감 노트·리포트 355~372 가 정본이다.

> **2026-12-18 02:43 KST #968 마감 기록**(`1d2d80a`). 운영 `main` = `origin/main` = `cea7816`+인계 커밋 · #968 「완료」로 닫힘(리포트 354) · wrapup rc0(ax-task-queue·ax-projects 02:43·ax-broker 02:47 재기동 — 색인 oneshot 대기 약 250초, 배달·check 정상). C4 는 그 뒤 실측으로 충족(8103 `/reviews/candidates` 200·체크박스 27·이력 987건 중 최근 100·절대 경로 없음 · 기각 경로 무토큰 401·워커 403·요청자 200 → P23·R448-6 stale 거절, 기각 0) · 실측 점유 해제. 실제 기각 성공은 다음 주말 수집 뒤. 현재 상태는 원천에서 재조회한다.

> 2026-12-18 02:27 KST #1276 마감 기록(`b9bc963`). 운영 `main` = `origin/main` = `383ff5b`+인계 커밋 · #1276 「완료」로 닫힘(리포트 353) · wrapup rc0(ax-task-queue·ax-projects 02:26 재기동, 배달·check 정상). C4 는 그 뒤 실측으로 충족(8103 `/reviews` 기본 100행 74,753B 1–100/172 · view=all 10쪽 31행 901–931/931 · page=abc → 1쪽) · 실측 점유 해제. 현재 상태는 원천에서 재조회한다.

> 2026-12-18 02:05 KST #1275 마감 기록(`a4a5843`). C4 는 그 뒤 wrapup 출력·마감 노트에 세션 줄 없음으로 충족 · 실측 점유 해제.

> 2026-12-18 01:42 KST #1271 마감 기록(`d18a2c2`). C4 는 그 뒤 실제 MCP 로 충족(open_only 리뷰 170건 미결 합 high 0·mid 130·low 344 = 항목별 실측 · 8103 high 칸 미결 0/전체 20) · 실측 점유 해제.

> 2026-12-18 01:26 KST #1270 마감 기록(`9fad80c`). C4 는 그 뒤 실제 MCP 로 충족(list_fixes(stale_only=true) 문서 10개·stale 합 12 · 8103 「대조 대기 12」·취소선 0) · 실측 점유 해제.

> 2026-12-18 01:10 KST #1269 마감 기록(`8f536c3`). C4 는 그 뒤 실제 MCP 로 충족(R542-1 stale·note_issue 없음 → ok:false 「원 일감을 찾지 못했다」·fixes/index.json 해시 전후 동일) · 실측 점유 해제.

> 2026-12-18 01:00 KST #1274 마감 기록(`cb5a35f`). C4 는 그 뒤 실제 MCP 로 충족(①dismissed 묶음 rejected·쓰기 0 ⑤issue=true ClientError — /mcp 재연결 뒤) · 실측 점유 해제.

> 2026-12-17 00:40 KST 세션 끝 기록. #1273·#1272 마감·wrapup rc0 끝(`0ebff6f`). 리뷰 대응 흐름 분석 뒤 버그 2건 등록(#1274·#1275).

> 2026-12-14 #1058 마감 기록. 당시 운영 `main`과 `origin/main`에 `ac3077b` 반영 · wrapup에서 `ax-task-queue`·`ax-projects` 23:46 재기동, 재기동 뒤 판정 깨끗 · 배달 결과는 Redmine 마감 노트. 당시 마운트와 마스터 로컬 `ax-client` 태그는 AXCluster로 일치했고 실측 점유는 없었다. 마지막 마스터 담당 기록과 워커 전역 모드는 `claude`였다. 현재 태그 일치 여부·실측 점유·담당 기록·워커 모드는 말하기 전에 재조회한다.

## 바로 이어서 할 일

0. [완료] **웨이파인더 [#1309](http://192.168.0.57:8080/issues/1309) H1 webui 라우팅 분리 — Root 마감**(사용자 「추천안대로 #1309 마감해」 12-19 15:39 · blockers 0) (H1 → H6 → H3 순서, 사용자 2026-12-19). 노드 #1310(골 쪽 구조 분석, 리포트 372) · #1311(바닥 판정표, 리포트 373) · #1312(N1 기준선 검사, `7450a3a`, 리포트 374) · #1315(N2 표 골격+해석 전 5경로, `d64e897`, 리포트 375) · #1316(N3 해석 뒤 페이지 16행, `ac69366`, 리포트 376) · #1317(N4 해석 뒤 API 14행, `81220dc`, 리포트 377) · #1318(N5 RAG 로그 도우미 → rag_logs.py · window_filters, `6de43c1`, 리포트 378) · #1319(V 검증, `527ddbc`, 리포트 379 — H1 applied · H2 소멸) 완료 · 열린 노드 0 · 안개 0.
   - 🔴 지도 next = judge — #1319 마감이 #1318 을 「영향 판정 대기」에 올렸다(판정 전 선점 거절).
   - N6 는 만들지 않았다(사용자 2026-12-19) — 블로킹 R552-1·R448-7 은 #1302, R648-3 은 #1307(ax-fix) 소관.
   - V 재검사 hc-20261219-153517(@35da226, codex): app.py 0.4 · rag_logs.py 0.4 — H1 이유 4가지 재지적 0 · WebUI 35개는 「책임 명확·위임」 평가.
   - N5 결과: issue_titles·public_rag_labels·public_rag_entry 를 rag_logs.py 로(app 은 밑줄 이름 재수출 — 패치 지점) · rag_logs.window_filters 로 offset·limit·날짜 검증 한 벌 · issue_id 검증 두 갈래는 동작이 달라 그대로.
   - N4 결과: `_ROUTES` 30행(페이지 16 + API 14) · `_h_api_*`·`_h_search`·`_h_board_*` · `_Req.root` · `__call__` 322→221→149→**32줄**(H1 분할 목표 충족, 인라인 라우팅 0).
   - [주의] 마감 구조 검사 **신규 1** — `WebUI` 메서드 35개(`app.py:304`). 플랜 때 「WebUI 의심 [0.7]」과 같은 클래스 · 처리 함수를 클래스 밖으로 뺄지는 V 노드 재검사 또는 별도 노드에서 정할 일(사용자 미결정).
   - N3 결과: `_ROUTES` 16행(exact·prefix·regex, if 순서 그대로 — /reviews/candidates 가 상세 정규식보다 앞) + `_route` · `_h_static`…`_h_cluster` · `_Req.paths/match` · 디스패처는 해석 뒤(O5 유지) · `__call__` 221→149줄.
   - N2 결과: `[DOC]` 삭제 · `_PRE_ROUTES` 3행 + `_h_reports`/`_h_rag_logs`/`_h_usage` · `_Req` · `_method_refusal`(S1)·`_resolve_failure`(S2, 문구 그대로) · `__call__` 322→221줄. 빈 `_ROUTES` 는 들이지 않았다 — N3 에서 첫 행과 함께(사용자 선택, 호출부 0 표 금지).
   - 후속 후보(임계 미만 · 등록은 사용자 결정): rag_logs.py 공개 가공·제목 캐시 동거(N5 F1 선택의 결과) · app.py 장문 이력 주석 · S2 해석 실패 503 예외 문자열(동작 변경 — 기준선 갱신 사람 승인) · agy 레인 실패는 #1320 으로 처리 — 모두 지도 밖, 고르는 것은 사용자
   - N1 산출물: `master/test_webui_route_baseline.py`(대역 41 · 요청 117 · 대역 표↔app.py AST 대조) · `master/testdata/webui_route_baseline.json`. 분리 노드마다 이 검사가 동등성 판정이다 — 기준선이 달라지면 동작 변경이므로 사람에게 묻고, 재생성(`--write-baseline`)은 승인 뒤에만. 처리 함수 예외 3건(`/reports`·`/reviews`·`/api/v1/health`)은 현재 바깥으로 전파되는 동작 그대로 기준선에 있다(N6 에서 정함).
   - [주의] sweep 은 `AX_PROJECTS_ROOT=/home/sim/ax-cluster` 를 줘야 `test_sandbox` 가 통과한다.
   - #1311 판정: 맞음 8(N1~N4 basis 가능) · 틀림 3 — S2 해석 실패 503 예외 문자열(절대 경로 노출 가능, 분할안에 없는 새 수정 후보 — 동작 변경이라 기준선 갱신은 사람 승인) · R552-1·R448-7·R648-3 성립(N6) · [DOC] 잔재·rag-logs 검증 중복(N2·N5) · 모름 1 — O5 정적·고정 페이지 해석 의존(안개 후보).
   - [주의] `/usage`·`/api/v1/usage` GET 은 배경 SSH 수집을 깨운다 — 실물 GET 비교에서 따로 다룬다.
0. **#1342 뒤 후보**(사용자가 고른다) — 🔴 사용자 순서 #1345(완료) → #1344(#1358 뒤 영향 판정 — 직전 기록, 현재 지도·마감 노트 재조회 필요) → #1343(R1121 수용 37건 — 「완료」 03db617) · 그 뒤 R1108~R1114 짝 후보 정리 · #1341 가드 구조 정리 · 미등록 후보: #1342 K6 가 찾은 #1337 코드 실결함 5건(`spec_cases.calls_path` 문자열 포함만 보는 E2E 인정 · 들여쓴 `K2` 줄 누락 · `post_e2e.resolve` claim 미해제·해제 경로 부재 · 실패 당시 occupant 고정) — R 번호는 R1106 종합 리뷰 재생성분이라 운영 색인에 없다, 일감 등록 여부는 사용자 몫.
0. 그 밖의 후보(사용자가 고른다) — 2026-12-21 02:09:53 KST Redmine 스냅샷 기준 열린 일감 73건(아이디어 60건 포함).
   - 「마일스톤 10 - 버그/개선」 2건: #1360(R1151 — #1343 가드 리뷰 대응) · #1359(R1150 — #1358 위협 2차 판정 리뷰 대응).
   - 「마일스톤 10 — 개선·확장」 11건: #1341·#1335·#1321·#1314 및 M9 이월 7건(#1007·#978·#941·#935·#858·#738·#326).
   - 위 13건은 스냅샷 당시 모두 신규·0%. 현재 상태는 Redmine 에서 재조회한다.
   agy 개인 한도 소진(12-19 02:08 「Resets in 36h」 → 12-20 14:30 무렵) — 그동안 리뷰·층2 는 codex 대체. 12-19 주말 건강도 회차 채점 결과는 아직 안 봤다(`journalctl -u ax-batch`).
   별도로 남은 stale 12건(R513-2·R516-1·R518-10·R518-16·R677-7·R679-2·R679-5·R740-2·R742-2·R749-1·R761-1·R876-3)은 ax-fix 「stale 대조」 절로 처리할 수 있다(일감 아님 — 사용자가 고른다).
0. [완료] [#968](http://192.168.0.57:8080/issues/968) 8103 기각 후보 화면·결정 이력·일괄 기각 버튼(커밋 `cea7816`, 리포트 354, 「완료」로 닫힘, C4 충족). `/reviews/candidates` + 요청자 토큰 쓰기 경로 `POST /control/fixes/candidates/dismiss`(REQUESTER_SCOPE exact · by=web:8103 · #967 dismiss_candidates 그대로). 8103 에서 브라우저가 요청자 토큰을 싣는 첫 화면(토큰은 탭 sessionStorage 에만). 전략 C0 국소 개선.
0. [완료] [#1276](http://192.168.0.57:8080/issues/1276) 리뷰 게시판 기본 보기 미결만·100건 단위(커밋 `383ff5b`, 리포트 353, 「완료」로 닫힘, C4 충족). `test_usage_routes` 기대값 수정은 사용자 결정으로 대상 추가.
0. [완료] [#1275](http://192.168.0.57:8080/issues/1275) 마감 뒤 세션 MCP 재연결 안내(커밋 `225351c`·`1b8be2f`, 리포트 352, 「완료」로 닫힘, C4 실측 대기).
   `issue_wrapup` 이 범위 base..end 에 세션 MCP 소스(ax-client client_mcp.py·ontology_cache.py · ax-projects mcp_server.py)가 있으면 master-local 뒤
   `session: 세션 MCP 재연결 필요 — …` 한 줄(출력·마감 노트) · 없으면 없음 · 판정 실패 「판정 못 함」·rc 불변 · ax-plan 스킬: 그 줄이 있으면 /mcp 재연결 요청·실측은 재연결 뒤. 전략 C0 국소 개선(`_session_mcp` 분리).
0. [완료] [#1271](http://192.168.0.57:8080/issues/1271) 리뷰 심각도를 미결 기준으로(커밋 `9d8f6b3`·`77f0704`, 리포트 351, 「완료」로 닫힘, C4 충족).
   `fix_index._summary` 리뷰에 `severity_by_state`(결정 상태별 high/mid/low) · 기존 `severity`(전체) 유지 — 리뷰 생성 노트 그대로
   · 게시판 목록 칸 = 미결(open+stale) 수·칸 제목 「전체 N」·상세 「높음 N (미결 M)」 · `fix_flow list` 「미결 {…}」 · ax-fix ① 「높음 N건」은 미결 합. 전략 C0 기존 구조 유지.
0. [완료] [#1270](http://192.168.0.57:8080/issues/1270) stale 리뷰 항목을 「대조 대기」로(커밋 `176fd83`·`62ccb78`, 리포트 350, 「완료」로 닫힘, C4 충족).
   stale 은 결론 아님(사용자) — `filter_docs` open_only 가 리뷰의 open·stale 을 미결로(P·H 는 open 만) · `stale_only` 필터(8101 GET /fixes · client `list_fixes` · `fix_flow list --stale-only`)
   · 게시판 stale 칩 취소선 제거·라벨 「대조 대기」·상단 통계 「대조 대기」 · ax-fix 「stale 대조」 절. 완료 막힘·issue_review(운영 호출자 0)·#1169·#967·#1269 그대로. 전략 C0 기존 구조 유지.
0. [완료] [#1269](http://192.168.0.57:8080/issues/1269) 리뷰 항목 직접 닫기에 원 일감 코멘트 관문(커밋 `713d2b7`·`f5be318`, 리포트 349, 「완료」로 닫힘, C4 실측 대기).
   `update_fix_status`(8101 `/fixes/{item}/status`)로 R 항목을 applied·dismissed·stale 로 닫으면 새 `review_close.close_item` 이 원 일감(커밋 리뷰=마감 추적 해시 라운드 · 범위 리뷰=문서 머리 「일감: #N」 또는 summary.serial)에
   Redmine 코멘트를 먼저 남기고 성공해야 상태를 쓴다(실패·거절이면 쓰기 0). 원 일감 없으면(리뷰 문서 919 중 469) `note_issue` 필수(사용자 결정) · applied 는 commit 이나 연결 일감 필수.
   client `note_issue`(불리언 거절)·`fix_flow status --note-issue`·ax-fix ⑥ 안내. `fix_index.set_status`(#1169 트레일러·#967 일괄 기각)·P·H 그대로. 전략 C0 기존 구조 유지(client_mcp H3).
0. [완료] [#1274](http://192.168.0.57:8080/issues/1274) #1268 리뷰 일감 발급·연결 결함 여섯 가지(커밋 `198a76c`·`f06b0ce`·`a064097`·`c6223fb`, 리포트 348, 「완료」로 닫힘, R903·R905·R906 10/10 applied, C4 실측 대기).
   `_preview_bundle` 이 applied·dismissed 거절 · `link_review_items` 전부 아니면 무(거절 있으면 저장 0 — `not_linked`, 사용자 결정) · 미확인 기록 묶음 키 'R1+R2' 를 시리얼로 쪼개 단일·묶음 모두 막음(`_pending_serials`)
   · `create_review_tickets` items 형식 검사를 issue 분기 앞으로 · `review_link_gate` getter 예외 → refuse(review) · client issue 불리언 ClientError. 전략 C0 기존 구조 유지(H3·H7 구조 미변경).
0. [기록] 리뷰 대응 흐름 분석(2026-12-17, #1272 실측 기준) — 단계별: 커밋 리뷰 생성 ✔ · 묶음 발급(13 accepted) ✔ · 착수 관문 통과 ✔(거절 경로는 단위 검사만)
   · 트레일러 자동 applied 13/13 ✔ · 수정 커밋 재리뷰 ✔(#1272·#1273 커밋 리뷰 지적 0, #1268 커밋 리뷰 R903·R905·R906 10건 → #1274).
   문제: ① 백로그 — 미결 리뷰 문서 R 160 · 미결 항목 483(P·H 포함) · 가장 오래된 R436(11-16) · 기각 후보 27. 줄이는 장치 없음 — 방침은 사용자 결정(버그로 올리지 않음)
   ② 우회 경로 #1269·#1270 열림 ③ 배포 뒤 세션 MCP 재연결 안내 없음 → [#1275](http://192.168.0.57:8080/issues/1275) ④ 본문 Review-Items 누락은 경고만(#1176 설계 — 버그로 올리지 않음).
   [주의] #1274 의 R903-2·R906-3(혼합 입력 저장 뒤 ok:false) 등 나머지는 대조 전 가설 — 착수 인터뷰 조사에서 확인한다.
0. [완료] 마감 뒤 실측 둘: #1273 C5 — 재연결 세션에서 분류 미기록 #1269 에 investigate 질문 → MCP 객체 `ok:false`(질문 순서)·8101 `interview_refused`·장부 쓰기 0. #1272 C4 — get_fix 13항목 applied·커밋 연결.
0. [완료] [#1273](http://192.168.0.57:8080/issues/1273) 인터뷰 관문 — 단계 기록 실패를 넘기고 승인 뒤에야 스펙을 거절하던 것(커밋 `179fae6`·`f3dcc26`·`9f63e49`·`d937649`·`91ccd42`·`37023a3`, 「완료」로 닫힘, C5 충족).
   질문 등록(`interview.ask_order`, MCP·8101 공용)이 단계 순서를 본다 — 앞 단계 미기록이면 다음 질문 거절, 상태 못 읽으면 거절(D1 fail-closed) · Stop 판정이 같은 세션·일감의 가려진 미기록 답도 본다
   · 마스터 MCP 인터뷰 도구 넷(step·ask·answer·spec)이 객체(맨 위 `ok`)를 돌려준다 · spec 질문은 `content`(스펙 본문) 필수, 여섯 항목 제목을 등록 때 본다(마스터·8101·.33 client) · ax-plan·ax-issue 스킬: 응답 `ok` 확인 뒤에만 「기록했다」.
   배경: 2026-12-16 #1272 인터뷰에서 answer_context 없는 기록 5건이 전부 ok:false 였는데 「기록했다」고 보고, 스펙은 승인 뒤 제목 누락으로 거절됐다.
   [주의] 재연결 전 세션의 MCP 는 옛 코드다 — spec 질문 `content` 인자가 안 보이면 `/mcp` 재연결.
0. [완료] [#1272](http://192.168.0.57:8080/issues/1272) #1264~#1266 커밋 리뷰 low 13항목(결함 7가지) — 13항목 applied(커밋 `e7f9861`·`1477c99`·`f8673cc`·`b54c0c3`·`84695a5`·`84a9c69`, 「완료」로 닫힘, C4 충족).
   note_line 빈 결과+기록 실패 경고 · review_tickets skipped 형식 검사(`_skipped`) · dismissal_candidates 여유를 항목마다 다시 잼·마감 없으면 쿨다운 안 읽음
   · 코드 무변경 마감 노트 재전송 결과 done·log · test_fixes_surface 두 번째 diff 헛통과 · test_gate_flow_page triage 없음 실패 보고·체인 대역 값(zz1272).
0. [완료] [#1268](http://192.168.0.57:8080/issues/1268) 리뷰 대응 일감 발급·착수를 코드로 강제(커밋 `0ae5ba1`·`9147921`·`4f3a351`·`efbad9e`, 「완료」로 닫힘).
   create_review_tickets 에 `subject`(여러 리뷰 문서 → 일감 하나, 항목 전부 accepted+일감) · `issue`(기존 일감에 연결만) · 일반 `redmine_create_issue` 는 본문 `Review-Items` 줄이면 거절 ·
   착수(마스터 issue_flow._start·.33 infra_start 공용 `issue_infra.review_link_gate`)는 본문 Review-Items 의 열린 항목이 그 일감에 연결 안 됐으면 거절 · ax-fix 스킬 갱신.
   배경: 2026-12-16 리뷰 대응을 ax-fix 스킬 없이 도구 직접 호출로 처리 — #1267 을 우회 발급(연결 누락), stale 6건 직접 닫기(코멘트 누락, 사후 #272·#1103·#1267 노트). 같은 날 버그 4건 등록 #1268~#1271.
   [주의] 플랜 T1 대상 칸에 test_fixes_surface.py 추가는 결정 노트로만 남음(plan_set 이 질문 장부 순서로 거절).
0. 다음 후보: [#1269](http://192.168.0.57:8080/issues/1269) update_fix_status 직접 닫기에 일감·코멘트 강제 · [#1270](http://192.168.0.57:8080/issues/1270) stale 닫는 경로 · [#1271](http://192.168.0.57:8080/issues/1271) 심각도 집계(열린 것만). 남은 stale 4건(R518 2·R516 1·R513 1)은 ax-fix 절차로만.
0. [완료] [#1267](http://192.168.0.57:8080/issues/1267) doc_sync agy 레인 — `.ax-worktrees/` 가 처음 없을 때 정상 실행이 「운영 저장소 작업 트리 변경」으로 실패하던 것(커밋 `c03efbf`, R764-4·R762-1 applied, 「완료」로 닫힘).
   `run()` 이 상태를 찍기 전에 `temp_worktree.base_dir()` 로 폴더를 만든다 — status 비교에서 `.ax-worktrees/` 를 빼지 않는다(대조 강도 유지). 원인: git status 는 무시 폴더를 `!! .ax-worktrees/` 한 줄로 보여 폴더가 새로 생길 때만 달라진다. 리뷰가 걱정한 동시 실행 오탐은 재현 안 됨.
   리뷰 게시판 높음 12건 중 열린 것은 이 2건뿐이었다(나머지 applied 4 · stale 6).
0. [완료] [#1265](http://192.168.0.57:8080/issues/1265) 마감 경로 작은 결함 묶음 — 리뷰 9항목 applied(커밋 `158db58`·`3617819`·`b0b1839`·`de5760a`, 「완료」로 닫힘).
   코드 무변경 마감 노트 상태 문구 분기별 하나(NO_CODE_CLOSE·NO_CODE_OPEN·NO_CODE_CLOSE_FAIL) + 닫기 거절 시 노트만 재전송 · merge_main 의 merge --abort 실패를 「되돌리기 실패」로
   · handover_preview 는 NO_LOCK 이면 None, 호출 3곳(일반·무변경 미리보기·.33 infra_finish check_only)은 lock_held 일 때만 · ax-handoff conductor recheck 전체 실패 rc 1. 전략 C0 기존 구조 유지(H6 의심 issue_flow.py 구조 미변경).
0. [완료] [#1266](http://192.168.0.57:8080/issues/1266) gate-flow 자리표시자 검사가 문구 대신 값 대입을 본다(커밋 `ca5a6d8`, 「완료」로 닫힘) — doc-sync 91f7082 가 triage 문장을 다듬어 「최대 7회」를 요구하던 test_gate_flow_page ③ 이 깨졌다. ③ 은 triage 문장의 상수 값만 보고 반례(상한 11 → 「11회」)를 더했다. gate-flow.md 는 그대로. doc-sync 관문 보강은 하지 않음(필요하면 별건).
0. [완료] [#1264](http://192.168.0.57:8080/issues/1264) 리뷰 경로 작은 결함 묶음 — 리뷰 26항목(13자리) applied(커밋 `c994a82`·`38e9657`·`dd3af90`·`33822b2`·`b9638cf`, 리포트 없음, 「완료」로 닫힘).
   review_fixes(utf-8 읽기·note_line 두 실패·빈 재스캔 scan_error 해소·pending bad 보존·summary_line bad) · fix_flow(diff rc → 생략 한 줄 · core.quotepath=false · H 쉼표 경로 _clean_path)
   · review_gen(.py 판별 전 장식 제거 · _HOMONYM_TALK 낱말 shadow 만, 가린다·가려 제거) · review_tickets(skipped 전달 · 실패 원인 pending 사유) · dismissal_candidates(여유 = 활성 백엔드 수×REVIEW_TIMEOUT · judged 는 성공만).
   C2 제외 — 변경 밖 기존 실패 `test_gate_flow_page` ③(91f7082 doc-sync 가 gate-flow.md 「최대 N회」 문구를 바꿈, main 502c2ef 에서도 실패) → 별건 [#1266](http://192.168.0.57:8080/issues/1266).
   [주의] 일감 worktree 에는 `.venv` 가 없다 — 검사는 `/home/sim/ax-cluster/.venv/bin/python`, test_sandbox 는 `AX_PROJECTS_ROOT` 필요.
0. [완료] [#1058](http://192.168.0.57:8080/issues/1058) 마감 base 거절에 겹침 계산·머지 커밋 안, 승인 뒤 `merge_main`(커밋 `de39ac4`·`f457d47`, 리포트 343, 「완료」로 닫힘).
   origin/main 이 앞서 나가면 base 거절 응답에 `incoming`(들어온 커밋·파일·겹침). 겹치면 사람이 정하고, 겹치지 않으면 `merge_offer` →
   승인 뒤 `issue_finish_tool(N, merge_main=True)`(worktree 에 머지 커밋만, push 0 · confirm 동반·ff 가능·겹침이면 거절 · 충돌은 merge --abort)
   → 검사 다시 → 미리보기 → `confirm=True`. 머지 뒤 범위에 들어온 커밋은 빠지고 머지 커밋 1개만 더해진다.
   [주의] 로컬 main ≠ origin/main 거절이 먼저다 — 다른 클론에서 push 된 경우엔 안 나온다. 후보 2(잠금 중 main 직접 커밋 경로)는 범위 밖.
0. [완료] [#1093](http://192.168.0.57:8080/issues/1093) 웨이파인더 Root 지도 쓰기를 Root 단위 잠금으로 직렬화(커밋 `c42d179`, 리포트 342, 「완료」로 닫힘).
   `wayfinder._root_lock` = `<트윈>/.root_locks/<Root>` flock(같은 스레드 재진입 통과). `@_root_locked` 8함수(create_map·sync·register_node·apply_edit·
   claim·mark_verified·judge_impact·close_root) + on_node_closed 의 sync 구간 · 모두 `lock_root` 키워드. 순서 node_guard → Root → 상태 잠금 —
   Root 잠금 안에서 node_guard 를 잡지 않는다. review 는 기본 마감 반영 훅에 자기 lock_root 를 넘긴다.
   [주의] 규약(사용자 D1): 검사 대역(rm 주입)에 lock_root 가 없으면 잠그지 않는다 — 새 운영 호출자가 rm 을 넘기면 lock_root 도 함께 넘겨야 잠긴다.
   비범위: Redmine ETag · 웹 UI 수동 편집 경합.
0. [완료] [#1094](http://192.168.0.57:8080/issues/1094) 웨이파인더 사이클 발주는 예약될 노드에만 자식 브랜치(커밋 `b31844a`, 리포트 341, 「완료」로 닫힘).
   `dispatch_cycle` 이 노드마다 `available_worker`(예약 없이 `reserve_worker` 와 같은 판정, 후보 풀 `_worker_pool` 공용)로 가용 워커를 먼저 보고,
   없으면 브랜치 없이 waiting, 있으면 `ensure_child` → `reserve_worker`. 받아들인 트레이드오프: 확인~예약 사이 같은 Root 동시 발주로 예약이 실패하면 그 브랜치가 남는다(마감 prune 이 정리).
   [주의] 기존 결함(사용자 「기록만」): `unittest discover -s master -p "test_wayfinder*.py"` 는 운영 main 에서도 rc 1 — `-s master` 가 master 를 최상위로 잡아
   context_search·events·work 상대 import 실패, 스크립트형 test_wayfinder* 는 0건 수집. #1094 실패 장부에 열린 채 남아 있다(같은 검사 rc 0 기록으로만 닫힘).
   [주의] 공식 통합 검사를 전수 sweep 과 동시에 돌리면 test_runner #796(자식 프로세스 종료) 시간 의존 검사가 부하로 떨어질 수 있다 — 단독 재실행 통과.
0. [완료] [#1096](http://192.168.0.57:8080/issues/1096) 웨이파인더 재검증을 「등록 즉시」에서 「마감·골 변경 뒤 판정」으로(커밋 `6f444bd`..`60bf413`, 리포트 340, 「완료」로 닫힘).
   노드 등록은 재검증을 걸지 않는다. 노드 마감(선행·부모 사슬·basis 대상)과 목적지 변경(골 쪽·판정표 프리필·basis 의존)이 지도의 선택 절 「영향 판정 대기」에
   후보를 올리고 `next.kind=judge` 가 맨 앞이 된다. 판정 전에는 `claim`·분산 발주 거절(쓰기 0). 판정은 새 MCP `wayfinder_impact_tool`(영향 없음+근거 /
   흔들림+대상+사유 → 대상만 재검증). 선점 때 등록 basis 를 노드 일감 본문 근거 줄로 남긴다.
   C3 충족: 시험 Root [#1254](http://192.168.0.57:8080/issues/1254)(「완료」로 닫음)에서 실제 MCP 로 등록 재검증 0 · #1256 마감 → 대기 「#1255 ← #1256 마감 — 선행」·next judge ·
   판정 전 선점 거절 · 「영향 없음」 뒤 선점 통과(#1257) · 노드 본문 근거 줄 확인. 노드 마감 반영은 issue_finish 가 부르는 `redmine.update_issue`+`wayfinder.on_node_closed` 를 직접 호출했다.
   [주의] 기존 열린 지도에 이미 「재검증」인 노드는 그대로다(소급 없음).
0. [완료] [#1056](http://192.168.0.57:8080/issues/1056) 미룬 결정 처리 지정 관문. 스펙 「열린 결정」에서 플랜·구현으로 미룬 줄(D1..Dn)은 새 플랜 제안 때
   `open_decisions=[{id, how: plan, answer} | {id, how: task, task}]` 로 처리를 지정해야 등록된다(`5736baf`, 리포트 339). 지정 없으면
   `open_decisions_ask` + `plan_set` 거절(쓰기 0). 「없음」 시작·받아들인 트레이드오프 줄 제외, 이미 플랜 있는 일감은 기록만(소급 없음).
   C4 충족: 시험 일감 [#1252](http://192.168.0.57:8080/issues/1252)(「완료」로 닫음 — 「거절」 상태 없음)에서 실제 MCP 로 묻기 목록 D1 · `plan_set` 거절(쓰기 0) ·
   지정 뒤 #1056 관문 통과(다음 인터뷰 장부 관문에서 멈춤, 시험이라 미등록)를 확인.
   [완료] R848-1·2(#1166 범위 종합 리뷰 — R847 중복) applied `34704e4`(#1251).
0. [완료] [#1166](http://192.168.0.57:8080/issues/1166) 동명 고지 영향 분석 강등(`53222fe`, 리포트 337) — C4 충족: `53222fe` 실제 커밋 리뷰 R847(01:42)에서
   `ReviewResult` 가 3절 영향 분석 한 줄로만 나왔다(모델이 지시대로 써 강등 0건). 같은 리뷰의 R847-1·2(강등 판정이 경로 칸·무관 결함 행까지 잡음)는
   [#1251](http://192.168.0.57:8080/issues/1251)(`34704e4`, 리포트 338)이 고쳤다 — 설명·권장 칸 + 동명 관련 표현(`_HOMONYM_TALK`)이 있을 때만 강등, 위험도 무관.
   `Fixes-Review` 트레일러로 R847-1·2 applied. 운영 강등이 실제로 일어나는 리뷰는 아직 관측되지 않았다(단위·경로 검사로만 확인).
1. [완료] [#1191](http://192.168.0.57:8080/issues/1191) ax-docsync 안내 명령(스킬 1·3·4절 · `docs/document-sync.md` 예시) 6곳에 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`(커밋 `4de0c65`) — 검사 `test_docsync_commands` 가 명령 줄을 고정. CLI·rc 무변경(「rc 0」 재현 안 됨).
2. [완료] [#1197](http://192.168.0.57:8080/issues/1197) 세션 시작 조회 마운트·로컬 태그 대조(커밋 `e53e4dc`). 🔴 `get_orchestration_tool`·`conductor.py snapshot` 응답의 `client_tag`(`mount`·`local`·`match`·`fix`)를 본다 — `match` 거짓이면 두 값을 제안 순서 맨 앞에 보고하고 승인 뒤 `master.client master-local --apply` → `--check` → 재조회(ax-handoff 작업 복원 절). `error` 면 단정하지 말고 보고. 웹·`/control`·ax-mode 출력은 그대로. 검사 test_conductor_client_tag 6건 · sweep 실패 0 · 통합 273 OK · 실물 MCP 일치 표시.
3. [완료] [#1236](http://192.168.0.57:8080/issues/1236) 웨이파인더 노드 부모 강제(커밋 `9badd5d`). 🔴 노드 부모(Root·목적지 외)는 `wayfinder_register_tool` 에 `prompt_id`(그 턴 입력 훅 ID)가 있어야 하고, 그 턴 사용자 입력 원문이 `user_answer` 와 같고 원문에 부모 표기(`#N`·`N`·`P<n>`)가 있어야 등록된다 — 아니면 쓰기 0 거절. 제안 응답 `parent_check` 가 조건을 알린다. 입력 원문 조회는 `interview_ledger.current_prompt`(공개). 검사 test_wayfinder 445/445 · sweep 실패 0 · 통합 272 OK · 실물 MCP 거절 2종(prompt_id 없음·표기 없음) Root 쓰기 0. 부모를 고르지 않았으면 Root 로 제안한다(사용자 12-13).
4. 다음 일감은 사용자가 고른다 — 마일스톤 9 열린 일감을 재조회해 제안 순서로 보인다. 2026-12-19 00:10 KST 스냅샷 기준 「9 - 버그/개선」 0건 · 「9 — 개선·확장」 7건 · 추후 검토 아이디어 60건.

> 지난 일감의 경과는 reports/·Redmine 노트가 정본이다 — 이 문서에는 다음 작업에 필요한 것만 둔다.

## 🔴 세션 시작 — 제안 순서 (이 순서로 사용자에게 제안한다)

- [완료] [#1232](http://192.168.0.57:8080/issues/1232) 코드베이스 복구 스킬 `ax-codebase-recovery`와 읽기 전용 `health_check screen-files` 추가. 커밋 `dc8a39f`, 리포트 329. H 번호와 작업 요청으로 시작하며 의심은 정밀 검증·사용자 판정, 확정은 웨이파인더 복구로 이어진다. Root 마감 검증에서 변경 파일의 정적 검사, 제거·이름 변경 전 참조와 원래·새 징후를 확인한다. 실제 리비전 검사 1건, 전수 272파일, 공식 통합 271건 통과. 새 복구 Root를 여는 실측은 첫 실제 요청에서 확인한다. H8은 의심 상태다. 배달 결과는 Redmine 마감 노트.

00. [완료] **웨이파인더 [#1217](http://192.168.0.57:8080/issues/1217) Root 마감**(사용자 「1」 12-13 16:28) — H5 `master/task_queue/server.py` 라우트 분리. 회고 노드 #1230 결론은 사용자 선택 **Tidy Later**(근거만 아이디어 #1231 — 지금 착수 대상 아님).
   - 결과: `server.py` 1,803줄(#1222 직전 `0d23a29`) → 323줄, 직접 라우트 0. 라우트 90개가 `routes_*` 7개 모듈의 `register(app, ctx)` 로 갔다 — wayfinder 4(#1222) · fixes 8(#1223) · redmine 11(#1225) · issue_plan 15(#1226) · works 12(#1227) · ontology 22(#1228) · core 18(#1229). 라우트 스냅샷 해시 불변(test_tagging).
   - #1219 판정표 최종: 맞음 5 · 틀림 2 · 모름 1 — ① 라우트 묶음 경계는 맞음으로 갱신(사용자 12-13). ② 본문이 `root`·`idx` 지역 이름을 그대로 쓰고 ⑤ CLI 공통화는 범위 밖이라 틀림, ⑦ 처리 로직 경계는 모름(미결, 회고에서 대안 A 로 비교 — 60줄 초과 본문 0).
   - 각 모듈은 본문을 글자 그대로 옮겼고 첫머리에 `root = ctx.root`·`idx = ctx.idx` 바인딩을 둔다. 소스를 읽는 검사는 `server.py` + `routes_*.py` 를 함께 읽는다(8곳/5파일 — #1231 후보 B).
   - 교훈: 영향 측정은 함수 이름·경로·고유 문구·`patch.object` 대상 넷을 함께 대조한다(#1227 에서 test_signals·test_project_affinity 를 놓쳐 범위를 넓혔다).

0. [완료] **웨이파인더 [#1192](http://192.168.0.57:8080/issues/1192) Root 마감**(사용자 「Root 마감해」 12-12 23:27) — 건강도 검사 ① LLM 없는 AST 1차 선별 ② 사용자 지시 상세 검사 ③ 작업 때 고지 + 주말 자동 실행. 노드 #1207~#1216(리포트 308~316). 안개: F3 걷음(#1216 사용자 판정 통과) · F1(오탐 보정 축적)은 범위 밖 — 확정·오판 기록이 H5 1건뿐이라 쌓이면 별도 일감.
   - 🔴 **weekly_health 는 true 로 둔다**(사용자 「켜 둔 채로 진행해」 12-12). 12-12 23:22 타이머 회차: rc0 · 같은 내용 제외 71 · 범위 완료 · 상용 0 · last_checked 2026-12-12. 장부에 다음 주 몫 3개(master/batch/health.py·master/health_check.py·master/batch/run.py — 기준선 뒤 재진입) — 다음 토요일(12-19) 02시 뒤 회차에서 채점 예정. 실회차 채점 경로는 아직 0건이라 그 회차 journal(`journalctl -u ax-batch`)을 한 번 볼 것.
   - [주의] H5 확정으로 server.py 대상 플랜은 전략 질문이 걸린다(의도). agy 는 12-12 21:51 기준 model cooldown 약 16.6시간.
   - 후속 후보(등록 전 물을 것): 징후 라벨 표 중복(health_page.py·health_check.py). H5 라우트 분리는 #1217 로 진행 중.
   - 실측(12-12, HEAD b83e78f): `--all` 311 검사 · 의심 92 · LLM 0 — 상위 master/context_search/paths.py 116.67 · master/task_queue/server.py 109.21. 정적 점수는 1차 선별이지 확정이 아니다.
   - 사용자 결정(2026-12-12): 주말 검사는 **1차 선별**, 1차 범위는 **주중 수정 목록만**, 기준은 **재현율**. `batch.weekly_health: false` 는 의도적 비활성 — 켜는 것은 사용자 결정.
   - agy 개인 한도 429 소진(12-13 05:27 무렵 리셋 예상) — 그때까지 리뷰 큐 agy 쿨다운.
1. 맨 위 「바로 이어서 할 일」 — #1309 후속 후보(agy 레인 실패 · S2 · rag_logs 분리) 또는 마일스톤 10 열린 일감, 재조회 뒤 사용자가 고른다.
   작은 일감은 #1198 경량 절차를 고를 수 있다(ax-plan 스킬 4-1 — 스펙 질문에 lightweight 인자).

## 앞서 끝낸 일감 — #1056 · #1251 · #1166 · #1190 · #1191 · #1197 · #1236 · #1224 · #1249 · #1248 · #1247 · #1246 · #1245 · #1244 · #1205 · #1201 · #1200 · #1241 · #1240 · #1239 · #1238 · #1237 · #1235 · #1234 · #1232 · #1230 · #1229 · #1228 · #1227 · #1226 · #1225 · #1223 · #1222 · #1221 · #1220 · #1219 · #1218 · #1216 · #1215 · #1214 · #1213 · #1212 · #1211 · #1210 · #1209 · #1204 · #1203 · #1202 · #1128 · #1199 · #1198 · #1194 · #1196 · #1195 · #1193 (그 앞 #1178·#1060·#1057·#1188·#1186·#1187·#1185·#1184·#1167·#1179·#1182·#1183·#1181·#1180·#1177)

- #1217 노드(라우트 분리, 각각 본문 그대로 이동·리포트 한 편): [#1220](http://192.168.0.57:8080/issues/1220) 기반 `35bb107`·319 · [#1222](http://192.168.0.57:8080/issues/1222) wayfinder `d50c173`·321 · [#1223](http://192.168.0.57:8080/issues/1223) fixes `38a84c9`·322 · [#1225](http://192.168.0.57:8080/issues/1225) redmine `674c7aa`·323 · [#1226](http://192.168.0.57:8080/issues/1226) issue_plan `554a2ac`·324 · [#1227](http://192.168.0.57:8080/issues/1227) works `6edbb89`·325 · [#1228](http://192.168.0.57:8080/issues/1228) ontology `8754ef4`·326 · [#1229](http://192.168.0.57:8080/issues/1229) core `f7d41d2`·327. 노드마다 sweep 실패 0 · 통합 271/0 · 재기동 판정 · 운영 대표 경로 실측(C4).
- [#1230](http://192.168.0.57:8080/issues/1230) #1217 회고(verify, 코드 무변경) — 크기 기준 후보 0 · 후보는 검사 소스 읽기 8곳/5파일 · 검사 결합(#1222~#1228 에 검사 8파일 15회 수정) · ctx 밑줄 메서드 9종 74회. 결론 Tidy Later → 아이디어 [#1231](http://192.168.0.57:8080/issues/1231). 리포트 328 `092db17`.
- [#1221](http://192.168.0.57:8080/issues/1221) 재검증 중 닫힌 프리필 판정표 갱신 차단 수정 `62c2133`·320.
- [#1218](http://192.168.0.57:8080/issues/1218) #1217 P1 골 쪽 분석(검증) — AST 의존표 90 · 진입 계약 · 스냅샷·대표 응답 실측 · 결정표 사용자 확정. 리포트 317 `bb4a0b5` · 코드 무변경.
- [#1216](http://192.168.0.57:8080/issues/1216) #1192 검증 노드 — weekly_health 를 켜고 12-12 23:22 타이머 회차 실측: F4 통과(rc0·결과 줄·범위 완료·상용 0) · F3 사용자 판정 통과(73 = 같은 내용 제외 71 + 기준선 뒤 재진입 2). 리포트 316 `578eddf` · 코드 무변경.
- [#1215](http://192.168.0.57:8080/issues/1215) #1192 작업 노드(수정) — `master/health_check.py` checked_unchanged 에 rule_version 인자 · `master/batch/health.py` 정적 분기가 hc-static 같은 내용을 빼고 회당 상한 없이 채점(LLM 분기 무변경). 커밋 `b009e56` · 리포트 315 · sweep 실패 0 · 통합 271/271.
- [#1214](http://192.168.0.57:8080/issues/1214) #1192 작업 노드(버그) — `master/batch/run.py` Outcome.line 이 weekly_health 결과의 없는 `base` 를 읽던 것을 `baseline`·`revision` 으로(#1109 부터 어긋남) · test_batch 두 반환 모양 검사. 커밋 `30d28dd` · 리포트 314 · sweep 실패 0 · 통합 271/271.
- [#1213](http://192.168.0.57:8080/issues/1213) #1192 검증 노드 — weekly_health 를 켜 22:18 회차 관측: 검사 됨(76→73·LLM 0) · 출력 KeyError 로 ax-batch 실패 → 다시 끔. F2 불통과 · F3① 통과(누락 0) · F3② 불통과(용량·재검사). 커밋 `e2a751b` · 리포트 313 · 코드 무변경.
- [#1212](http://192.168.0.57:8080/issues/1212) #1192 검증 노드 — server.py 상세 검사 1회(agy 쿨다운 → codex 0.8) · H5 사용자 확정(marks 0→1) · preflight 에 확정 표지 — 완료 조건 ①②③ 통과, 코드 무변경. 커밋 `6448689` · 리포트 312. H5 수정(라우트 분리)은 별도 일감 후보.
- [#1211](http://192.168.0.57:8080/issues/1211) #1192 노드 — 플랜 제안 진단(`health_check.preflight`)에 `static` 구획(저장된 hc-static:1 중 징후 있는 대상·점수·근거·stale, 채점 안 함) · ask 에 「(정적 의심)」 · 전략 관문 무변경(정적 의심 30%라 걸면 플랜 대부분이 막힘). 커밋 `8315a32` · 리포트 311. 후보: 징후 라벨 표가 health_page.py·health_check.py 두 곳.
- [#1210](http://192.168.0.57:8080/issues/1210) #1192 P2 — `health_check screen AXCluster --all`(운영 Python 전체)·`--class 이름…`(정확한 이름 ClassDef 정의 파일, 못 찾으면 rc 2·기록 0), 상호 배타 · 범위 옵션은 주간 장부 무변경 · DB 라벨 칸이 없어 범위는 run id 머리(`static-all-`·`static-class-`)로 남김. 커밋 `627e91f` · 리포트 310 · sweep 실패 0 · 통합 271/271.
- [#1209](http://192.168.0.57:8080/issues/1209) #1192 P1 — LLM 없는 주간 Python 정적 선별(징후 5종·강도, `health_static.py`, hc-static:1). Codex · 커밋 `b83e78f` · 리포트 309 · 인계 생략(사용자 거절)이라 이 문서에는 #1210 때 반영.
- [#1204](http://192.168.0.57:8080/issues/1204) 공식 통합 검사 제외 26 → 1(커밋 `25a5e0f`): 25개를 `checks.json` 에 편입(246 → 271) · `EXCLUDED_FROM_INTEGRATION` 은
  「파일 → 사유」 dict(`test_sandbox` 하나 — 실 서비스 유닛을 봐서 격리에서 안 돈다) · `test_nowork`·`test_rounds` 끝줄에 통과/전체 출력. 편입 전 격리 3회 25/25.
  [주의] 변경 기준 국소 테스트·토큰 중복은 다루지 않았다 — 판정표 B 를 좁혀 적은 탓(사용자 지적) → #1205.
- [#1203](http://192.168.0.57:8080/issues/1203) 🔴 **마감 뒤 인수인계서는 묻고 허락할 때만 쓴다**(사용자 12-12, 커밋 `90aea4b`). 마감 응답 `handoff_ask`{question,yes,no}
  의 질문을 decision 으로 묻는다 — 허락: 인계 커밋·push 뒤 wrapup 한 번 · 거절: `master.issue_wrapup <N> --no-handoff`(인계 커밋 없이 배달,
  노트 「인계 생략 — 사용자 거절」). 플래그 없이 부르면 종전대로 rc 2 에서 같은 질문을 안내. 규칙 §1.9 · ax-plan 3-1 갱신.
  부모 [#1175](http://192.168.0.57:8080/issues/1175)(CS 개선안 종합 검토)는 판정표 노트를 남기고 아이디어로 유지 — 하위 A=#1203 · B=#1204(완료) · #1205(열림).
- [#1202](http://192.168.0.57:8080/issues/1202) 코드모드 토큰 비교 재측정 — 비슷한 규모끼리(리포트 306 md·html). 85건 전체 변경 줄 수 층화·짝짓기:
  출력·응답 수·줄당 출력 모두 「불확실」 — 작은 일감(<109줄)만 0.56~0.71배, 중간·큰·짝짓기 0.82~1.04배 차이 없음. 캐시 지표는 12-03 압축 고정(2.1.334)과 분리 불가.
  #1128 의 ② 판정과 그 정정 노트의 「늘었다」는 꺼짐 10건 표본의 산물(사용자 지적 둘: 규모 미통제 · 압축 체제로 모수 축소).
- [#1128](http://192.168.0.57:8080/issues/1128) 코드모드 토큰 사용량 비교(검증, 리포트 305 md·html). 전체 0.59배로 줄었으나 절감은 12-03(2.1.334)부터의 366k 문맥 압축에서 왔다 —
  같은 압축 체제 안 코드모드 켬/끔은 0.89배 「차이 없음」(꺼짐 표본 10건). 코드모드 설정은 그대로.
- [#1199](http://192.168.0.57:8080/issues/1199) 사용량 화면 tmp_ax 라벨에 `.ax-worktrees/ax-*` 추가(`f2cd7db`) — **#1198 경량 절차 첫 실제 시범**.
  인터뷰(버그 분류·조사·명세·재현·파급) → 스펙 질문 경량 1번 → 스펙+경량 플랜 동시 등록 → T1 헤드리스 fa3df278578b 통과(21초·0.42달러)
  → 「다음」 → T2 d95c9846488a 통과(검사 2개·14초·0.38달러) → 「다음」 → 마감 미리보기 경량 근거 → 승인 → `[ax:lightweight-close]` 노트.
  추가 권한 요청 0. #1198 C5 충족(실측 점유 해제). 경량 일감이라 리포트 없음 — 근거는 #1199 노트.
- [#1198](http://192.168.0.57:8080/issues/1198) 사람 승인형 경량 일감 절차 — 스펙 질문에서 경량 선택 시 승인 범위(파일·검사 argv)로 경량 플랜(T1 구현·T2 검증·T3 마감)
  · `master/lightweight_run.py` 가 `claude -p --permission-mode dontAsk --permission-prompts none --strict-mcp-config` + 단계별 `--tools`
  + 허용 목록으로 실행 → git 대조·stream-json 판정(통과·실패·범위 밖 중단) → 사람의 보완·재실행·다음(prompt_id 대조) → 「다음」 없으면 완료 거절
  · finish 경량 관문·`[ax:lightweight-close]` 노트(경량 일감은 별도 리포트 없음). 커밋 `b2faaa7`·`1953369`·`426238f` · 리포트 304.
  T1 은 Codex 시작·토큰 소진 → Claude 인수. 헤드리스에서는 코드모드가 켜지지 않는다(실측·사용자 관측).
  C5 는 #1199 마감에서 실물로 충족(12-12). 결과는 Redmine 마감 노트.
- [#272](http://192.168.0.57:8080/issues/272) 처분 완료(12-11): ModularStage 그룹 859 = 문서 859 · `--verify` 어긋남 0 · 백업 `/home/sim/ax-state/backup-272-ModularStage-context-2026-12-10T1602.tar.gz` 보관 중.
- [#977](http://192.168.0.57:8080/issues/977) MCP 테스트가 `AX_TASK_QUEUE_ROOT`에 임시 큐 경로를 전역 등록하던 설정을 제거하고 stdio 큐 초기화에 임시 경로만 주입했다. 비라이브 판정과 Redmine 설정 해석자 호출 0회 확인. 구현 `c99fb52`, 리포트 303 `f5f1235`, 공식 통합 244/244, 전수 270파일 실패 0. 서비스 재기동 대상 없음. 이 인계 커밋 직후 배달 예정, 결과는 Redmine 마감 노트.

- [#272](http://192.168.0.57:8080/issues/272) Public/Private 로 갈린 .h/.cpp 를 한 문서로 — `md.group_key`(키에서 Public/Private 만 제외) · 합성 문서 머리말
  `sources`(코드 기입, 없으면 대응 불명 — 짐작 안 함) · 문서↔소스 대응 8곳 단일화(stale·context_audit `unmapped`·health_check·issue_classifier·plan_generator·__main__ one)
  · 처분 모듈 `master/context_synth/regroup.py`(드라이런·--apply·--regen·--verify, **마운트 필수** — 사용자 12-11) · 이름 짐작 금지 검사. 커밋 `96127bf` · 리포트 302.
  [주의] 처분 전에는 ModularStage 새 키 155그룹이 문서 없음으로 보이고 `test_onboard` 라이브 2칸이 실패한다(사용자 결정: 예상 상태, C5 조건).
  [주의] `sources`가 없는 문서는 health_check 주제 검색 대상에서 빠진다. AXCluster 12-11 재조회는 일치 578건으로 보강 대상 0건이다.
- #1194 C4 · #1195 C4 충족(12-11 새 세션 — 저널 고정 트리 4건 `.ax-worktrees` · `issue.verify` 제안 ①) → 점유 해제.

- [#1194](http://192.168.0.57:8080/issues/1194) 임시 worktree 를 `/home/sim/ax-cluster/.ax-worktrees/` 에(공용 헬퍼 `master/temp_worktree.py`).
  범위 축소(사용자 12-10): 본문 ①②(잔재 오판정·보류 승격)는 #1193 `cba6b21` 로 이미 해소 — 남은 원인 = 격리 /tmp 유닛(ax-projects·ax-task-queue)과
  비격리 유닛이 같은 저장소에서 prune 하면 사용 중 등록이 지워진다(11-15 관측 1건/590 · unshare 재현). 공유 경로는 `~/.cache` 가 아니다 —
  두 유닛 ProtectSystem=strict · ReadWritePaths 밖. 고정 트리·웨이파인더 시험 머지·doc_sync agy 사본 전환 · agy_trace·session_provenance·leftovers 정렬.
  커밋 `28bb20f`..`73d7e86` · 리포트 301. C4 실측 대기(위 제안 ①).
- [#1196](http://192.168.0.57:8080/issues/1196) 잔재는 고지만 — 세션 시작 `leftovers` 는 한 순간의 스냅샷이고 ③ 을 막지 않는다.
  정리를 고르면 `master/skills/ax-handoff/scripts/conductor.py recheck "<target>" …` 로 재확인(이미 없음 → 목록 제거 여부만 묻는다 ·
  있음 → 현재 판정 · 열거 실패 기계는 「확인 불가」). 계기: 23:52 스냅샷의 ax-indexer 합성 고정 트리(`/tmp/ax-pinned-*`, 수십 초~수 분 뒤
  자동 제거). 리포트 300. 비범위: pinned 트리 판정 변경(스냅샷에는 계속 뜰 수 있다 — recheck 로 거른다).
- [#1195](http://192.168.0.57:8080/issues/1195) 인계 = 점유. 「실측: 마감 뒤」가 남은 채 마감하면 잠금이 풀리지 않고 **실측 점유**
  (`issue_lock` verify 칸) — 다른 일감 시작·작업중 전이 거절, `get_orchestration_tool` `issue.verify` · ax-handoff 제안 ① 맨 앞.
  「실측: #N」은 점유 없이 #N 마감 때 넘어온다. 실측 통과 → `C<n> 충족`(0 이면 해제) · 실패 → 새 일감 0, 사람에게 묻고
  `C<n> 실측 실패`(원인:·태스크: + 답) → Redmine 「진행」 재개 → plan_propose/plan_set/issue_start. 리포트 299 · 커밋 `4d50e6c`..`14608f5`.
  C3 충족(재기동 뒤 스냅샷 `issue.verify: []`) · C4 실측 대기(위 제안 ①). [주의] #1195 자신은 옛 MCP 로 마감해 점유가 없다.
  후속 후보: `docs/issue-spec.md` 실측 대기 설명에 실측 실패·점유 미기재(대상 밖이라 안 고침).
- [#1193](http://192.168.0.57:8080/issues/1193) 완료(12-09 23:05, C4 새 세션 실측 통과 — 리포트 298 · #1193 노트).
- [#1193](http://192.168.0.57:8080/issues/1193) 세션 시작 인수인계 확인에 잔재 목록 — `get_orchestration_tool`·ax-handoff CLI `snapshot` 응답에
  `leftovers`(마스터·워커 worktree·브랜치 #333 재사용 + stash + 홈 mktemp형 폴더 + origin `issue/*`, 판정 셋). 웹·ax-mode·`set_worker` 는 그대로.
  ax-handoff 스킬이 그 목록을 **보고 첫 절**에 싣는다. 커밋 `ca85b83` · 리포트 297. 계기: 12-03 Codex 임시 worktree 가 「사용자 결정」 꼬리표로
  6일 옮겨졌다(발화 근거 없음). 🔴 **C4 실측 대기 — 다음 세션 「인수인계서 확인해」 보고 첫 절에 아래 「남은 정리」가 뜨는지 확인한 뒤
  사람 승인으로 정리**(사용자 12-09). [주의] 판정 `stop` 이 새 미커밋 검사 파일을 「변경 밖」으로 셌다(아래 미등록 후보와 같은 결함 — 사용자 결정으로 계속).

- [#1178](http://192.168.0.57:8080/issues/1178) doc_sync 생성 레인에 `agy` 추가(`master/doc_sync/agy_lane.py`). 리포트 296.
  전제 정정(사용자 12-09): 「agy 는 쓰기를 못 막으니 안 쓴다」가 아니라 **수정 허용 파일을 등록 정본 1개로 고정**하고
  운영 HEAD 의 임시 사본에서 agy 가 직접 고친 뒤 사본 변경 경로·사본 HEAD·운영 HEAD/ref/status·원격 ref 를 대조 —
  범위 밖 변경·커밋·push 면 그 문서 실패. 기본 레인 codex 유지 · 대조 리뷰어 codex 하나. 실물 `modules` 1건 통과
  (agy 109초 · 입력 18.6만 · codex APPROVE). 그 수정안은 **적용하지 않았다** — 스크래치패드 파일은 12-09 22:02 재부팅으로 사라졌다.
  후보: 공용 `agy_cmd`/`call_agy_why` 에 지시 인자를 열어 `agy_lane` 사용량 루프 중복(약 10줄) 제거.

- [#1060](http://192.168.0.57:8080/issues/1060) 체크리스트 「실측 대기」 상태 — 미확인→실측 대기(대역 근거 +
  「실측: 마감 뒤」/「실측: #N」 + 사용자 답) · 마감을 막지 않고 「리뷰 요청」 노트 끝에 목록 · 실측 뒤 충족(닫힌 일감도).
  리포트 295. [주의] 마감 노트 목록의 첫 실물 확인은 **다음 일감 마감**에서 — 마감 뒤에만 확인되는 항목은 이제 「제외」가
  아니라 「실측 대기」로 둔다.

- [#1057](http://192.168.0.57:8080/issues/1057) decision 질문 답 기록 도구 — `ax-projects:interview_answer_tool` ·
  8101 `/api/v1/interview/answer` · `ax-client interview_answer`. 장부를 닫고 일감에 `[ax:decision v=1]` 노트.
  멈춤 관문 GATED 에 decision 추가(답 미기록 턴 종료를 Stop 이 막는다). 리포트 294. [주의] 마스터 MCP 는 세션 stdio 라
  새 도구는 `/mcp` 재연결 뒤 보인다. 실물 확인(C2)은 마감 노트.

- [#1188](http://192.168.0.57:8080/issues/1188) #1186 후속 — 화면 5파일(commit_flow·fixes_page·nav·onboarding·gate_flow_page)과 docs/17 의
  낡은 서술 정정: 퇴고는 「상용 2차(작성 계열과 다른 Antigravity·Codex, #920·#1072)」, 골조 게이트는 「등재 뒤 커밋·push 전 검사·막히면 파견 안 됨」.
  docs/17 ⑥ 결정 문장은 보존 + [갱신] 주석. 리포트 293. 재기동 뒤 8103 실화면 확인은 마감 노트.

- [#1186](http://192.168.0.57:8080/issues/1186) 문서 최신화(`master.doc_sync`) 세 결함. 리포트 292.
  ① draft 뒤 **근거 대조 패스**(`doc_sync/verify.py` — 작성 레인과 다른 계열, codex 작성이면 agy · fail-closed · 충돌·근거 없음 문서 제외,
  `apply` 는 대조 승인 기록 없는 update 거절) ② `apply --confirm` **쓰기 전 관문**(활성 잠금·main 아님·main≠origin/main·대상 미커밋 → 쓰기 0)
  ③ **적용분 자동 커밋·push**(`#838` 「자동 커밋 안 함」 계약을 사용자 12-06 요청으로 바꿈, 실패 rc 1·미푸시 표시).
  등록부 readme·modules 근거에 `checks.json`, 흐름도 2곳(commit-flow 퇴고 주체 · gate-flow 골조 게이트 시점) 정정.
  [주의] draft 마다 상용 호출 +1(대조). 일감 작업 중에는 `apply --confirm` 이 거절된다 — 그 일감 worktree 커밋으로.
  실측: 실제 codex 수정안 agy APPROVE · 주입한 틀린 주장 agy 차단. 후속 [#1188](http://192.168.0.57:8080/issues/1188) — 화면 코드·설계 문서 4곳의 같은 낡은 서술(사용자 결정: 별건).

- [#1187](http://192.168.0.57:8080/issues/1187) issue-flow 연결 라벨 2개가 흐름도 밖(4513956) → 축약(「운영 main 반영 시」·「커밋 반영 시 리뷰 큐」).
  재발 방지: `flow_svg.label_layout`·`label_problems` 공용화 · `doc_sync.apply` 가 흐름 문서 수정안의 **새** 라벨 배치 위반을 거절(기존 위반은 허용).
  손 편집은 막지 않는다 — sweep 의 test_flow_labels 몫. 리포트 291. sweep 실패 0.

- [#1185](http://192.168.0.57:8080/issues/1185) Python 작성 단계 규범 스타일 — PEP 8(코드)·PEP 257(docstring)을 새로 쓰거나 고치는 줄에만.
  표면 4곳: `lanes.py` `INSTRUCTION_PY`(lane) · `ax-work` 스킬 §3(claude/codex 지휘자) · `AGENTS.md`·`CLAUDE.md`(마스터 세션).
  `runner.py` 는 무변경(#832 고정 해시 — ax-work 가 대신). 린터·기존 코드 정렬은 비범위. 리포트 290. C4(배달본 확인)는 마감 노트 몫.
  전수 검사에서 변경 밖 실패 1 — `test_flow_labels` ③ issue-flow 라벨이 SVG 밖(4513956 이 넣음) → [#1187](http://192.168.0.57:8080/issues/1187).

- [#1184](http://192.168.0.57:8080/issues/1184) Python 리뷰의 「코딩 컨벤션」 지적을 저장 직전에 뺀다(`review_gen.drop_python_conventions`,
  누적 276건 중 applied 13 실측). C++ 컨벤션·안전성 절은 그대로. 리포트 289. 열린 Python 컨벤션 지적 82건 마감 뒤 dismissed 완료
  (처음 센 85 − 이번 4건 applied = 81, 1건 증분의 출처는 미확인).
  후속 #1185 는 2026-12-07 완료.

- [#1167](http://192.168.0.57:8080/issues/1167) 건강도 진단 오입력은 멈추고 원인 고지(리뷰 9항목 applied). 리포트 288.
  플랜 진단 오입력 → 플랜 제안 거절 · 검색 경고 「입력 불일치」 · 세션1 런처 확정 H 형식 불일치 → BLOCKED(rc 4) ·
  형제 비교 그래프 불일치 → 그 클래스만 중단(`Result.graph_mismatch`).

- [#1179](http://192.168.0.57:8080/issues/1179) R443-1 — `master/test_rounds.py` 함수 안 임포트 20줄을 최상단으로(동작 무변경, 통과 줄 94 유지). 리포트 287.

- [#1182](http://192.168.0.57:8080/issues/1182) R703-1·2 — `master-local` 이 명시한 정본 스킬(`MASTER_CLIENT_SKILLS`)의 부재를
  `missing_source` 로 실패 처리하고, `skills_dir` 가 없어도 그 링크를 만들고 대조한다. 리포트 286 · 트레일러로 R703-1·2 applied.

- [#1183](http://192.168.0.57:8080/issues/1183) 리뷰 대응 일감은 고른 마일스톤 없이 생기지 않는다. 리포트 285.
  `create_review_tickets` 미리보기가 `milestones`(열린 버전)·`milestone_recommended`(이름에 「버그」)를 싣고, 생성은 `milestone` 이
  없거나 열린 버전이 아니면 쓰기 0 거절 · ax-fix ④ 가 미리보기와 함께 묻는다. 계기: #1179·#1182 가 마일스톤 없이 생겼다(사후 이동함 —
  둘 다 마일스톤 9 - 버그/개선). 사용자 지적: 세션 메모리가 아니라 배달되는 스킬·코드를 고친다.

- [#1181](http://192.168.0.57:8080/issues/1181) 리뷰 목록 작성자 필터(#1170 F1 졸업). 리포트 284.
  `GET /fixes?author=` · `list_fixes` author · `fix_flow list --author` — 쉼표 목록 · 대소문자 무시 완전 일치 · H 문서 제외 · 별칭 없음
  (「내 리뷰」 = `SimSeoWon,Simkung`). 재기동(22:34) 뒤 실측: `--author Simkung` 11건 · 이름 없는 값 거절.
- [#1180](http://192.168.0.57:8080/issues/1180) ax-fix 마스터 확장 + 일감·번호·기간·미결 필터(리포트 283). 마스터 사용은
  `fix_flow.py --config-root ~/.local/share/ax-client fetch|check R…` · 적용 단계는 거절 → 「일감으로」 → ax-plan.
- #1177 R 항목 → Redmine 일감(리포트 282).

## 착수 전 확인


## 운영 상태 (말하기 전에 재조회)

- 2026-12-22 #1360 마감 직후: 마스터 main=`dbd37c7`(+ 이 인계 커밋) · 마스터 재부팅 2026-12-21 23:37(상주 셋 23:37:33 기동) · 활성 잠금 없음.
- 2026-12-21 02:09:53 KST 운영 스냅샷: 마스터 HEAD=`64d2804ff0cd` · 작업트리 clean · 마운트 프로젝트 AXCluster · 워커 `.2`·`.33`·`.43` 모두 배달 리비전 `64d2804ff0cd`, 뒤처짐 0.
- 같은 스냅샷에서 상주 서비스 세 개 모두 active/running 확인. 기동 시각(KST)은 `ax-broker` 12-20 10:02:03 · `ax-projects` 12-21 01:49:30 · `ax-task-queue` 12-21 01:49:25. 현재 상태는 원천에서 재조회한다.

- 2026-12-12 16:08 KST: 마스터 main=`25a5e0f`(+ 이 인계 커밋) → origin push. 이 커밋 직후 #1204 wrapup(재기동 판정·배달) — 결과는 Redmine 마감 노트.
  #1199 마감 뒤 `ax-task-queue`·`ax-projects` 10:25 재기동(의존 변경·옛 코드 판정) — 마스터 MCP `/mcp` 재연결 필요.
- **마스터 재부팅 2026-12-09 22:02**(그 앞 01:38) — 상주 셋 22:02 기동, #1193 마감 뒤 `ax-task-queue`·`ax-projects` 22:25 재기동.
  `.2` 세션 1(janus 로그인)·`.33`·`.43` 상태는 조회하지 않았다(잔재 열거 SSH 는 세 대 모두 응답).
- agy 인증: 12-09 02:04 `agy models` 정상 · 실제 생성 성공(12-07 만료 관측은 해소된 것으로 보임).
- 작업 잠금: 없음(#1204 마감 12-12). 마스터 마지막 담당 `claude`(2026-12-11 23:58 기록 — Codex 토큰 소진 뒤 #1198 인수) · 워커 전역 지휘자 `claude`(state, 2026-12-01). `get_orchestration_tool` 로 재조회.
- 코드모드(`CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1`)가 네 대(.57·.2·.33·.43) `~/.claude/settings.json` env 에 상시(사용자 2026-12-05) ·
  백업 `settings.json.bak-20261205-codemode` · 근거 리포트 265 · Root #1121.
- 주말 건강도 검사는 꺼져 있다(`batch.weekly_health: true` 인 프로젝트만). 사용자가 켜라고 할 때만 · 검증 전 전체(약 300개) 검사 금지 ·
  켜기와 회차 상한(파일 3·호출 6·10분)은 사용자 결정 몫.
- 건강도 의심(2026-12-06 hc-20261206-143123-f46f7a): H6 `master/issue_flow.py` 0.7 · H7 `master/issue_infra.py` 0.6 — 확정·오판 미기록(사람 몫).
- ModularStage 로 마운트를 바꿀 때 매시 36분쯤 정시 배치를 피한다.
- 웹 「코드 건강도」 `http://192.168.0.57:8103/health-check` · H 번호 확정·오판은 `health_set_state_tool`(사람만).

## 남은 정리 — 없음 (2026-12-09 사용자 승인으로 전부 처리)

- [정정 #1196] 23:52 스냅샷의 `/tmp/ax-pinned-sljt489k/tree` 는 ax-indexer 합성 고정 트리였다(23:51:29 생성 → 23:52:09 자동 제거) —
  `conductor.py recheck` 결과 「이미 없음」. 승인 대상 아님.

- 삭제: 로컬 `issue/1122`·`issue/1124` · `origin/issue/900` · `AXCluster/ax-review-20261010_1742_788_1_46881e71`(#788 r1 검수 트리, 내용은 main 반영) ·
  stash 「#1177 12-06 인계 체크포인트」(낡음).
- 회수 뒤 삭제: stash 「#938 research」·`/home/sim/ax-1097-report.DozwTcVu/` → `reports/research/` 에 커밋(`5a66c02`).
- 다음 세션의 실물 목록 정본은 `get_orchestration_tool` 의 `leftovers`.
## 미등록 후보 (등록·처리 여부 사용자 결정)

- 일감 worktree 안에서 마감하면 그 셸의 작업 폴더가 사라져 다음 명령이 시작되지 않는다(하네스 동작) — wrapup 은 `cd /home/sim/ax-cluster &&` 로 부른다.

- ⑨a `AXCluster/health_rules.yaml` 미사용 잔존(#1130 「모름」).
- `master/health_check.py` `_complexity` 가 `ast.walk` 로 중첩 함수·클래스·람다 본문까지 바깥 함수 복잡도에 합산(agy 지적, 코드상 맞음).
- 저장된 「확인」 진단 5건(`master/context_search/paths.py` 4 · `master/diagnostic_store.py` 1) 사람 대조 전.
- `.2`·`.33` Claude Code 자동 업데이트가 뒤처진 원인 미조사(#1125 에서 `.33` 만 수동 갱신).
- 완료 노드 아래 새 노드 → 조상 재검증이 양방향 성장에서 매 단계 따라붙는다(#1096 과 겹치는지 확인).
- 백그라운드 작업 알림이 입력 장부에 사용자 입력으로 기록된다 · 인터뷰 멈춤 관문과 「스펙 쓴 턴은 멈춘다」 규칙의 충돌.
- 자동 로드 문서 후속 둘(층3 서술 · 레인 순서) — 동의 대상.
- `plan_start_tool` 실패 판정이 미커밋 변경과 플랜 대상 테스트 파일을 「변경 밖」으로 보아 `stop` 을 낸다(#1184 T1 — 커밋 뒤에도 테스트 파일은 밖).
- 이 세션의 `ax-client:create_review_tickets` 스키마에 `milestone` 인자가 없었다(#1183 이전 로드) — 새 세션에서 인자 노출 확인.

## 이어지는 관측 (재조회 필요)

- #1187 doc_sync 흐름 문서 라벨 검사 첫 실제 적용: 다음 `ax-docsync` apply 에서 흐름 문서 수정안이 통과·거절되는 사례.
- #1185 작성 규약 첫 실제 적용: 다음 kind code 파견·마스터 Python 커밋에서 규약이 지켜지는지(강제 검사 없음).
- #1184 첫 실제 적용: 다음 AXCluster 커밋·범위 리뷰 저장본의 1절에 `.py` 행이 없고 로그 「Python 컨벤션 행 N건 제외」가 찍히는지.
- #1169·#1171 트레일러 · #1176 Review-Items 경고 첫 실제 적용(다음 리뷰 수정 일감 · `.33` 은 첫 게임 마감) · #1092 다음 웨이파인더 다중 사이클 최종 마감 때 사이클별 작성 계열 대조.
- #1109 주말 건강도 첫 정규 실행 · #1059 상주별 재기동 대기.
- #1050 P4 원격 착수·제출·검수: 워커 Gitea `wayfinder/*` push 권한 · 원격 지휘자 지시문 미실측 — Root #1008 P5 대기.
- `ax-indexer` 30분 timeout 회차·#971 개명 합성 · #964·#966 `ax-batch` · agy 처리량 · #942 relay 한도 · #943·#950 로그 줄.
- Root #741: claude 비대화형 session_id 실측 미발생 · ax-gemini 경로 · 원인 모름 세션 1,269.
- 리뷰: 해시별·종합 리뷰는 도착하는 대로 그 일감 노트로 붙는다. 미처리 R 번호 #929·#930·#931·#934·#829·#942 노트.

## 운영 계약 (놓치기 쉬운 것)

- 일감 흐름: `plan_start_tool` → 인터뷰(분류→조사→명세→재현→파급→스펙) → 플랜 제안·동의·등록 → `issue_start_tool`(`.ax-issues/<N>` worktree)
  → 태스크 마킹 → `issue_finish_tool` → 마감 응답의 `handoff_ask`를 decision으로 묻는다. 허락하면 인수인계서를 갱신해 커밋·push한 뒤 `master.issue_wrapup <N>`을 한 번 부른다. 거절하면 `master.issue_wrapup <N> --no-handoff`로 배달하고 마감 노트에 「인계 생략 — 사용자 거절」을 남긴다. `wrapup`은 판정·필요한 재기동·인계 확인·배달·마스터 정렬·기록 순으로 처리한다. 인계 승인 없이 플래그도 생략하면 배달 전 인계 확인에서 rc 2로 멈추고 같은 질문을 안내한다.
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

- 맨 위 「바로 이어서 할 일」을 따른다. 그 밖의 후보는 마일스톤 10의 열린 일감을 재조회한다.
- 세션 시작: `ax-handoff` → `get_orchestration_tool` → 이 문서와 실제 상태 대조 → 제안 순서로 보고. 재기동 뒤 E2E 실패가 남아 있으면 제안 순서 맨 앞에 두고 `ax-plan` §4 에 따라 Y/N 을 묻고 `master.post_e2e` 로 처리한다.
