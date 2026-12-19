# 397 — #1327 바닥 판정: 현행 공용 지침 규칙별 강제 검사 유무 판정표

- 일감: #1327 (웨이파인더 Root #953 의 바닥 쪽 노드 P2) · 분류: 검증(코드 무변경) · 기준: 리포트 396
- 대상: `docs/orchestrator-rules.md`(O) · 저장소 `CLAUDE.md`(C) · `AGENTS.md`(A). `machines/` 는 맵 범위 밖이라 제외
- 결론: 같은 규칙을 합쳐 **74행** — 맞음 68 · **틀림 5** · **모름 1**. 계층별로는 판단 36(판단+구조 4 포함 시 40) · 구조 20 · 정적 6(+부분 1) · 동작 4 · 비강제 결정 2 · 모름 1. 틀림 5건 중 4건은 **문서 간·문서-코드 드리프트**이고 1건은 그 드리프트를 막을 **강제 가능 후보**(두 진입 파일 규칙 일치)다.

## 1. 대상 규칙을 고른 방법과 대응표 (C1)

| 문서 | 규칙으로 센 것 | 행으로 간 곳 |
|---|---|---|
| orchestrator-rules.md §1.1~1.6 | 규칙 표 34행(굵은 문장 32 + 굵지 않은 행 2: AX 일감 위치 · 1인 클러스터) | O1.1-a~g · O1.2-a~e · O1.3-a~c · O1.4-a~e · O1.5-a~g · O1.6-a~g — 34행 1:1 |
| orchestrator-rules.md §1.7 | 두 문단(RAG·단독/분산 묻기 · kind 분기) | O1.7-a·b |
| orchestrator-rules.md §1.8 | 6개 항목(같은 규칙 — 우회 금지·묻기·대체 경로 금지) | O1.8-a 한 행으로 합침 |
| orchestrator-rules.md §1.9 | 9개 항목 — 적용 범위·「그래도 멈추는 자리」·#1040 줄은 다른 규칙을 묶는 범위 서술이라 행을 따로 두지 않음 | O1.9-a~f |
| orchestrator-rules.md §1.10 | 5개 항목 — 「일감 시작」은 O1.8-a(#920)·O1.10-c 와 같은 규칙 | O1.10-a~d |
| orchestrator-rules.md §2~5 | 교대 절차 요약 · 도구별 실측 사실 · 미실증 목록 · 기록을 믿지 않는 근거 — **규칙이 아님** | 행 없음 |
| CLAUDE.md | Hard rules 전 항목 + 본문의 굵은 규칙 문장. 공용 규칙과 같은 것은 O 행에 합침(O1.1-a·f·g, O1.2-a, O1.4-a·d, O1.5-b~e·g, O1.6-e, O1.7-a·b, O1.10-a) | C-* 21행 |
| AGENTS.md | 「절대 놓치면 안 되는 것」 + 규칙 절. 공용 규칙 요약은 O 행에 합침(O1.1-a~d, O1.2-a, O1.6-b, O1.8-a, O1.10-a · PEP 8 은 C-pep8) | A-* 5행 |

누락: 0 — 위 표의 모든 규칙 줄이 한 행에 닿는다.

## 2. RAG 근거 (C2)

규칙 묶음 12개마다 `ax-projects:search_context_tool`(issue 1327)을 불렀다. 판정표의 근거 칸은 그 묶음의 `request_id` 이고, 판정은 아래 3절의 근거 경로(현재 소스·검사 파일)로 뒷받침한다.

| 묶음 | request_id | 상위 히트 |
|---|---|---|
| G1 | `9edc4f571d924461913e40c0c994999e` | master/doc_sync/apply.md · master/doc_sync/publish.md · master/test_doc_sync_apply.md |
| G2 | `88ad721901ca4b9b90d69a150ddc8830` | master/infra/bc250_shutdown.md · master/work/porting.md · master/infra/__init__.md |
| G3 | `d11caa58bd5443dba648ad61f7b19f5a` | master/task_queue/logic_cleanup.md · master/test_issue_review.md · master/test_issue_wrapup.md |
| G4 | `d857c653b12e45ff8dd512b9824868e6` | master/issue_record.md · master/redmine.md · master/test_issue_review.md |
| G5 | `d786a9fe569f49db9f66ccce9cc388ae` | master/work/attempt.md · master/test_revalidation_tasks.md · master/test_attempt.md |
| G6 | `9050e64d9bf34438b8897398acd3548d` | master/service_restart.md · master/broker/__main__.md · master/test_client_master_local.md |
| G7 | `050e84c6d2204d26bf890a3d8e9468cf` | master/test_ontology_python.md · master/projects/profile.md · master/layer2_verify.md |
| G8 | `56c6b25753004321b2921b1a8210f1f1` | master/test_mcp_servers.md · master/projects/mcp_tools/__init__.md · master/projects/mcp_tools/plan.md |
| G9 | `527e72528db243b2b025f347ec9cb962` | master/issue_wrapup.md · client/runtime/fix_flow.md · master/test_issue_wrapup.md |
| G10 | `f42a76f46a2340faa5afc5fb16a7917d` | master/test_agy_models.md · master/agy_models.md · master/work/session_usage.md |
| G11 | `6824cc586db34fa2a54f03263794d364` | master/work/runner.md · master/test_workshop_check.md · master/test_fixes_surface.md |
| G12 | `af8ef5670b4c489b9689d6fced44d57f` | master/context_search/rag_labels.md · master/test_rag_routes.md · master/context_search/context_audit.md |

## 3. 판정표 (전체)

판정 규칙(리포트 396): 판단 영역·비강제 결정·강제 검사 있음 = **맞음** · 문서만인데 강제 가능 후보 또는 문서-코드/문서 간 드리프트 = **틀림** · 강제 지점을 특정 못 함 = **모름**.

| 행 | 문서 | 규칙 | 계층 | 판정 | 근거 경로 | 메모 | RAG |
|---|---|---|---|---|---|---|---|
| O1.1-a | O·C·A | 커밋·푸시 자율 실행 금지(일감 「진행해」 예외 §1.9) | 판단 | **맞음** | — | 승인 여부는 대화에 있다 | G1 `9edc4f57` |
| O1.1-b | O·A | 사람 게이트 둘 — ⑺ 전진·finalize, confirm=False 기본 | 구조 | **맞음** | master/work/review.py:1655 advance_work · :1234 finalize_work |  | G1 `9edc4f57` |
| O1.1-c | O·A | 실패는 보고 자리(읽기 경로 부재 예외 · #1040 resume 예외) | 판단+구조 | **맞음** | master/client/workshop/hooks/stop_gate.py · check_result_tool | 판정은 사람·도구, 관문은 Stop 훅 | G1 `9edc4f57` |
| O1.1-d | O·A | 지시 대상 밖 파일 금지 | 판단 | **맞음** | — | 대상 목록은 대화에 있다(경량 플랜만 허용 목록 강제) | G1 `9edc4f57` |
| O1.1-e | O | 재석 중 추측 적립 금지 | 판단+구조 | **맞음** | master/client/workshop/hooks/prompt_ledger.py | 질문 장부·Stop 훅이 일부 집행 | G1 `9edc4f57` |
| O1.1-f | O·C | 애매하면 묻는다 · 짧은 수긍 주의 | 판단 | **맞음** | — |  | G1 `9edc4f57` |
| O1.1-g | O·C | 자동 로드 문서·게임 소스는 계획·동의 뒤 수정 | 판단 | **맞음** | — | 동의는 대화에 있다 | G1 `9edc4f57` |
| O1.2-a | O·C·A | 원전 ~/AgentTest 참조 전용 · 기존 자산 먼저 | 판단 | **틀림** | docs/orchestrator-rules.md:40 vs CLAUDE.md 「원전은 그 기능이 원전에서 왔을 때 참고」 | 문서 간 드리프트 — 공용 규칙은 여전히 「원전을 먼저 읽는다」 | G2 `88ad7219` |
| O1.2-b | O | 만들기 전 3문 | 판단 | **맞음** | — |  | G2 `88ad7219` |
| O1.2-c | O | 읽지 말고 돌려서 확인 | 판단 | **맞음** | — |  | G2 `88ad7219` |
| O1.2-d | O | ax-cluster 는 포팅이다 — 재설계 아님 | 판단 | **틀림** | docs/orchestrator-rules.md:43 vs CLAUDE.md 「The port is finished (user 2026-10-18)」 | 문서 간 드리프트 — 폐기된 서술이 공용 규칙에 남음 | G2 `88ad7219` |
| O1.2-e | O | 게이트를 더 만들지 않는다 | 판단 | **맞음** | — | 「게이트인가」가 설계 판단 | G2 `88ad7219` |
| O1.3-a | O | 실증은 깨끗한 상태에서만 | 판단 | **맞음** | — |  | G3 `d11caa58` |
| O1.3-b | O | 긴 작업 침묵 금지 | 판단 | **맞음** | — |  | G3 `d11caa58` |
| O1.3-c | O·C | done 은 영역 전체에만 · 다음 작업 스스로 고르지 않음 | 판단 | **맞음** | — |  | G3 `d11caa58` |
| O1.4-a | O·C | 레드마인이 항목의 정본 | 판단 | **맞음** | — |  | G4 `d857c653` |
| O1.4-b | O·C | 리포트는 reports/ 번호 이어 붙임 · 한국어 | 판단 | **맞음** | reports/ (번호 중복 0 — 106·203·265·305·306 은 같은 리포트의 첨부 파일) | 관측 가능하나 반복 위반 없음 — 강제 가능 후보 조건 3 불충족 | G4 `d857c653` |
| O1.4-c | O | 마일스톤 문서 항목별 산문 반복 금지 | 판단 | **맞음** | — |  | G4 `d857c653` |
| O1.4-d | O·C·A | AX 일감은 ax-cluster(id 3) · [AX] 접두 | 판단 | **맞음** | master/redmine.py:182 (주석 — 생성 시 접두 강제 없음) | 반복 위반 근거 없음 | G4 `d857c653` |
| O1.4-e | O | 상태 전이 — [AX] 일감은 마스터가 닫는다 | 구조 | **맞음** | master/issue_flow.py finish → 「완료」·100 (#889) |  | G4 `d857c653` |
| O1.5-a | O·C | 정본 7단계 — 어긋나는 코드는 결함 | 판단 | **맞음** | — | 설계 기준 문장 | G5 `d786a9fe` |
| O1.5-b | O·C | 통합자 없음 | 정적 | **맞음** | master/test_no_integrator.py |  | G5 `d786a9fe` |
| O1.5-c | O·C | 등재 서비스는 골조를 만들지 않는다(#339) | 정적 | **맞음** | master/test_work.py · master/test_client_bundle.py (#339 경로 부재 검사) |  | G5 `d786a9fe` |
| O1.5-d | O·C | 워커는 브랜치를 지우지 않음 — main 도달 가능할 때만 | 구조 | **맞음** | master/client/spec.py pre-push 훅 배달 · master/test_branch_prune.py |  | G5 `d786a9fe` |
| O1.5-e | O·C | 작성 레인 codex → agy → 로컬, claude 체인 밖 | 구조 | **틀림** | master/work/lanes.py:54 DEFAULT_LANES=(agy, codex, claude, qwen2.5-coder:14b) · 3123389(#840) | 문서-코드 드리프트(리포트 396 S11) | G5 `d786a9fe` |
| O1.5-f | O | 「클러스터 작업 하자」로 파견 자발 금지 | 판단 | **맞음** | — |  | G5 `d786a9fe` |
| O1.5-g | O·C | 병렬이 기본 | 구조 | **맞음** | master/work/autodispatch.py:455 parallel=True |  | G5 `d786a9fe` |
| O1.6-a | O | ~/CLAUDE.md 는 심볼릭 링크 | 정적 | **맞음** | master/client/home_guides.py:16·78 · master/test_home_guides.py:195 | 리포트 396 S12 의 「모름」을 해소 | G6 `9050e64d` |
| O1.6-b | O·A | 사용자 대화는 한국어 · 지휘자 지침은 영문 | 판단 | **맞음** | — |  | G6 `9050e64d` |
| O1.6-c | O | 권한 일은 지휘자가 직접 처리 | 판단 | **맞음** | — |  | G6 `9050e64d` |
| O1.6-d | O | 서비스 재시작은 scripts/ax-service-restart · 판정은 ExecMainStartTimestamp | 동작 | **맞음** | master/service_restart.py:23 · master/test_service_restart.py |  | G6 `9050e64d` |
| O1.6-e | O·C | 8103 /api/v1 무인증 — 민감 본문 금지 | 동작 | **맞음** | master/test_history_harvest.py · test_history_gen.py (user_quote 제외 검사) |  | G6 `9050e64d` |
| O1.6-f | O | 저확률 리스크는 한 번만 | 판단 | **맞음** | — |  | G6 `9050e64d` |
| O1.7-a | O·C | 인프라 변경은 RAG 먼저 · 단독/분산 묻기 | 판단 | **맞음** | — | plan_tools·issue_flow 에 RAG 선행 강제 없음 — 묻기는 대화 | G7 `050e84c6` |
| O1.7-b | O·C | 골조·경계·검사는 등록 kind 로 분기 | 구조 | **맞음** | master/projects/profile.py · master/test_client_bundle.py |  | G7 `050e84c6` |
| O1.8-a | O·A | 등록된 스킬 우회 금지 · 불명확하면 묻기 | 판단+구조 | **맞음** | master/issue_flow.py:244-254 (#920 MCP 출처 없으면 시작 거절) | 시작 경로만 구조, 나머지는 판단 | G8 `56c6b257` |
| O1.9-a | O | 일감 완결 흐름 — 한 명령이 집행 | 구조 | **맞음** | master/issue_wrapup.py |  | G9 `527e7252` |
| O1.9-b | O | 작업 중 국소·커밋 전 전수 검사 | 판단 | **맞음** | master/sweep.py --changed | 선택은 지휘자 몫 | G9 `527e7252` |
| O1.9-c | O | 커밋 제목 종류(#N T#): 제목 | 비강제 결정 | **맞음** | master/commit_scope.py:12 「게이트가 아니다」(사용자 2026-11-14) |  | G9 `527e7252` |
| O1.9-d | O | 인수인계서는 묻는다 — 묻지 않으면 rc 2 | 구조 | **맞음** | master/issue_wrapup.py HANDOFF · --no-handoff |  | G9 `527e7252` |
| O1.9-e | O | 인수인계 커밋은 배달보다 먼저 | 구조 | **맞음** | master/issue_wrapup.py 단계 순서(#916·#921) |  | G9 `527e7252` |
| O1.9-f | O | 판정된 상주만 재기동 · oneshot 대기 | 구조 | **맞음** | master/service_freshness.py:501 check · issue_wrapup |  | G9 `527e7252` |
| O1.10-a | O·C·A | 지휘는 Claude·Codex만 — Antigravity 지휘 금지 | 구조 | **맞음** | master/work/conductor.py:155 |  | G10 `f42a76f4` |
| O1.10-b | O | Neon 모델 정책 — 기본 gemini-4-neon-medium | 구조 | **맞음** | master/agy_models.py:18 · master/test_agy_models.py |  | G10 `f42a76f4` |
| O1.10-c | O | requester: master 에 ax-client:issue_* 거절 | 구조 | **맞음** | master/issue_infra.py:39 step: requester |  | G10 `f42a76f4` |
| O1.10-d | O | 리뷰 큐 — 작성 계열 agy 면 Codex 단독, 그 밖 agy | 구조 | **맞음** | master/issue_record.py · issue_infra.py (작성 계열 기록) |  | G10 `f42a76f4` |
| C-token | C | 서비스 bearer 토큰 · fail-closed | 정적 | **맞음** | master/auth.py · master/test_auth.py |  | G11 `6824cc58` |
| C-github | C | GitHub 원격 비공개 유지 · 직접 push 금지 | 판단 | **맞음** | — | 저장소 밖 설정 | G11 `6824cc58` |
| C-destructive | C | 파괴적 git 은 묻고·승인·실행 | 판단+구조 | **맞음** | master/client/spec.py pre-push 훅(미병합 삭제 거부) | 대화형 세션 몫은 판단 | G11 `6824cc58` |
| C-delegated | C | 위임 백엔드의 done 을 믿지 않는다 | 동작 | **맞음** | master/test_wcommit.py (디스크 재읽기 후 층1) |  | G11 `6824cc58` |
| C-codexcanon | C·A | Codex 프로젝트 정본(.agents/skills·.codex/config.toml)도 배달·검사 | 구조 | **맞음** | master/client/__main__.py:613 check (#699) |  | G11 `6824cc58` |
| C-notify | C | 워커 실패 판정과 통보·work 종결은 별개 — 큐에서 대조 | 판단 | **맞음** | — |  | G11 `6824cc58` |
| C-approval | C | 승인 요청에 무엇·어디·왜·측정을 함께 | 판단 | **맞음** | — |  | G11 `6824cc58` |
| C-sessionstart | C·A | 세션 시작에 열린 마일스톤·12번 문서·ax-handoff | 판단 | **맞음** | — | 마스터 세션 시작 훅 없음(의도) | G11 `6824cc58` |
| C-pep8 | C·A | PEP 8·PEP 257 — 새로 쓰는 줄만 | 비강제 결정 | **맞음** | CLAUDE.md 「No linter enforces this — it is a writing rule」(#1185) |  | G11 `6824cc58` |
| C-nolint | C | 린터·CI 명령을 지어내지 않는다 | 판단 | **맞음** | — |  | G11 `6824cc58` |
| C-tests | C | 통합 검사 정본은 checks.json · 신규 검사 등록 확인 | 정적 | **맞음** | master/test_integration_coverage.py |  | G11 `6824cc58` |
| A-selfcontained | A | 두 진입 파일은 각각 자족 — 한쪽에만 규칙 추가 금지 | 정적(부분) | **틀림** | master/test_client_bundle.py:1325 (배달 블록만 검사 — 규칙 일치는 검사 없음) | 강제 가능 후보: 반복 근거 — O1.1-a 요약에서 §1.9 예외 누락(AGENTS.md 「매번 승인」), O1.2-a·O1.2-d 문서 간 불일치 | G12 `af8ef567` |
| A-commitsummary | A | AGENTS 요약 「커밋·푸시 자율 실행 금지 — 매번 승인」 | 판단 | **틀림** | AGENTS.md:19 vs docs/orchestrator-rules.md:24 (§1.9 예외) | 요약 드리프트 — Codex 는 이 요약만 싣는다 | G12 `af8ef567` |
| A-codexrag | A | Codex RAG·경로 확인 두 단계 · 근거 명시 | 판단 | **맞음** | — | Codex 실행 지침(사용자 2026-10-04) | G12 `af8ef567` |
| A-cwd | A | AX 도구는 /home/sim/ax-cluster 에서 .venv/bin/python 으로 | 판단 | **맞음** | — |  | G12 `af8ef567` |
| A-deliverclean | A | 배달은 커밋된 깨끗한 트리에서 | 구조 | **맞음** | master/client update (delivered_by.dirty 기록) |  | G12 `af8ef567` |
| O1.6-g | O | 이 클러스터는 1인이 집의 컴퓨터를 묶는 것 | 판단 | **맞음** | — | 방향 서술 | G6 `9050e64d` |
| C-protect | C | 이식이 우리 자산을 덮지 않는지 — verified_by_user·protected 함께 본다 | 모름 | **모름** | 후보 master/test_descriptions.py · test_doc_sync_*.py (protected 언급) — 스냅샷 보호 계약을 강제하는 검사를 특정하지 못함 | 안개 후보 | G11 `6824cc58` |
| C-mastermain | C | 마스터는 main 을 직접 건드리지 않고 로컬 빌드하지 않는다 | 구조 | **맞음** | master/client/spec.py:93 pre-push 훅(task/* 밖 push·main 이동 거부) · run_build_on_workshop |  | G11 `6824cc58` |
| C-round | C | round 값은 확인 — 어긋나면 거절 · register_work 에 work_id 거절 | 구조 | **맞음** | master/task_queue/logic.py:187·248 round_mismatch |  | G11 `6824cc58` |
| C-integtree | C | 통합 worktree 는 파이프라인 소유 · 사람 트리 미접촉 | 구조 | **맞음** | master/work/review.py:901 ax-review-<work_id> |  | G11 `6824cc58` |
| C-noforce | C | 통합 단계에서 push --force 금지 | 판단 | **맞음** | master/work/review.py (push --force 호출 없음 — worktree --force 만) | 부재를 지키는 검사는 없으나 반복 위반 근거 없음 | G11 `6824cc58` |
| C-files | C | 내용은 파일로 왕복 — 명령줄·stdout 금지 | 동작 | **맞음** | master/test_wcommit.py · master/test_infer.py (response.txt 경로) |  | G11 `6824cc58` |
| C-l2ground | C | 층2 는 선언 grounding 없이 부르지 않는다(l2_grounded) | 구조 | **맞음** | master/work/declarations.py l2_grounded |  | G11 `6824cc58` |
| C-nodaemon | C | 워커·요청자 상주 데몬 없음 | 정적 | **맞음** | master/test_no_worker_daemon.py |  | G11 `6824cc58` |
| C-apikey | C | Redmine API 키 값을 문서·커밋에 쓰지 않는다 | 판단 | **맞음** | — | 관측 가능하나 반복 위반 근거 없음 | G11 `6824cc58` |
| C-worker | C | worker 는 세 뜻 — 용어 구분 | 판단 | **맞음** | — | 용어 설명 | G11 `6824cc58` |
| C-clones | C | 클론·원격 동기 — 보드는 pull, GitHub 직접 push 금지 | 판단 | **맞음** | — |  | G11 `6824cc58` |

## 4. 틀림 · 모름 — 후속 후보 (C4)

| 행 | 무엇이 틀렸나 | 「현재 문제점 수정」 노드 후보 / 안개 후보 |
|---|---|---|
| O1.5-e | 작성 레인 문구(`codex → agy → 로컬`, claude 밖)가 `lanes.py:54`(#840 이후 agy→codex→claude→로컬)와 다르다 | 수정 노드 후보 — #840 이 사용자 결정인지 확인 → 문구를 정본 위치를 가리키는 한 줄로(O·C 둘 다, 자동 로드 문서 동의 필요) |
| O1.2-d | 공용 규칙이 「ax-cluster 는 포팅이다 — 재설계 아님」을 아직 규칙으로 든다. CLAUDE.md 는 「포팅 끝(2026-10-18)」 | 수정 노드 후보 — 공용 규칙 행을 현행(포팅 종료·자체 설계)으로 |
| O1.2-a | 공용 규칙은 「원전을 먼저 읽는다」, CLAUDE.md 는 「기존 자산 먼저, 원전은 그 기능이 원전에서 왔을 때」 | 수정 노드 후보 — 공용 규칙 행을 CLAUDE.md 현행 서술로 |
| A-commitsummary | AGENTS.md 요약 「매번 승인」에 §1.9 「진행해」 예외가 없다 — Codex 는 이 요약만 싣는다 | 수정 노드 후보 — 요약에 예외 한 구절, 또는 요약을 규칙 앵커 참조로 |
| A-selfcontained | 「두 진입 파일은 자족 — 한쪽에만 규칙 추가 금지」를 검사하는 것이 없다(`test_client_bundle.py:1325` 는 배달 블록만). 위 세 드리프트가 반복 근거 | **강제 가능 후보** — 리포트 396 §4 색인 검사(K1~K3)가 같은 규칙의 앵커를 양쪽 문서에서 대조하면 막힌다. 작업 노드(색인 + 색인 검사)의 범위로 흡수 가능 |
| C-protect | 「verified_by_user·protected 함께 본다」를 강제하는 검사를 특정하지 못했다 | 안개 후보 — 스냅샷 보호 계약을 지키는 검사가 있는가 |

## 5. 관측된 경향

- 규칙의 **과반(40/74)이 판단 영역**이다 — 대화 맥락·사람 판단에 달려 코드로 옮길 대상이 아니다. 목적지의 「강제 가능하다고 판정된 규칙은 검사로 옮긴다」에 해당하는 **새 강제 가능 후보는 1건**(A-selfcontained)뿐이다.
- 반대로 **틀림의 대부분(4/5)은 강제 부재가 아니라 드리프트**다 — 규칙이 여러 문서에 사본으로 있고, 코드나 결정이 바뀐 뒤 사본 일부만 고쳐졌다. 리포트 396 S11 에서 본 「문서가 코드 소유 값을 다시 적으면 낡는다」가 세 문서 전체에서 재현됐다.
- 그래서 색인의 첫 효용은 「검사 없는 규칙 잡기」보다 **「같은 규칙의 사본이 어긋남을 잡기」**(K3 앵커 대조)일 가능성이 높다 — 다음 작업 노드 설계의 입력이다.
- 리포트 396 S12(`~/CLAUDE.md` 심볼릭 링크 검사 모름)는 `master/test_home_guides.py:195` 로 해소됐다(O1.6-a 맞음).

## 6. 검사 — 간헐 실패 1건

- 전수 `master.sweep` rc 0 · 15136/15136 · unittest 1069/1069.
- 공식 통합 1회차 rc 1 — `test_29_test_runner`: `master/test_runner.py:886` `test_session1_cancellation` 의 #796 검사가 자식 프로세스 `stat` 파일을 존재 확인 뒤 읽는 사이 프로세스가 사라져 `ProcessLookupError`(타이밍 경합 추정). 단독 재실행 rc 0, 2회차 공식 통합 Ran 281 OK. 이 일감 변경(리포트 하나) 밖이라 고치지 않았다 — **후속 일감 후보**(사용자 결정 2026-12-19: 재실행 통과면 마감, 간헐 실패는 기록).

## 7. 체크리스트 대조

| 항목 | 결과 |
|---|---|
| C1 규칙 누락 0 | 충족 — 1절 대응표, 74행 |
| C2 근거 rag:<id> + 경로 | 충족 — 2절 12개 request_id, 3절 행마다 근거 경로(판단 영역은 「—」 + 판단 사유) |
| C3 기준 일관 | 충족 — 3절 머리말 규칙 하나로 74행 판정 |
| C4 틀림·모름 후속 후보 | 충족 — 4절 6건 |

최종 결과는 Redmine 마감 노트에 있다.
