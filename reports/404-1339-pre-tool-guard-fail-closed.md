# 404 — #1339 pre_tool_guard 3차 리뷰 대응: 확정 못 하는 명령은 막는다

자동 리뷰 R1090~R1097(#1336 커밋의 3차 리뷰) 78줄(고유 약 44건)을 한 일감으로 묶었다. 원칙은 사용자 결정
「확정 못 하는 건 멈추고 사용자에게 다시 묻는다」 — 셸 흉내 범위를 넓히지 않고, 정확히 풀 수 있는 옵션 문법만 풀고,
나머지는 「판정 불가」로 막는다.

## 재현(착수 전, main 훅 CLI · 임시 활성 잠금 · 빈 장부)
통과하던 것: -c pushurl 로 GitHub push · push node(.43) · rm /home/sim/AgentT*/… · cp -t AgentTest · sed -ni ~/CLAUDE.md ·
cd /tmp > ~/CLAUDE.md · echo $(touch AgentTest/…) · rm //home/sim/AgentTest/… · systemctl --host … restart ax-broker ·
wget --method DELETE Redmine · 작은따옴표 백틱 python -c. false && cd <worktree>; git commit 은 위치를 오판(엉뚱한 사유로만 차단).
마스터 SSH 키가 GitHub 에 인증된다(실측) — 인증 실패가 GitHub push 를 막아 주지 않는다.

## 무엇을 했나
- T1 `a2b25e2` — 조각 앞 연산자(; && || | &)·서브셸 괄호를 기록하고, 조각마다 (위치, 직전 결과) 집합을 따라간다.
  위치를 모르거나(popd · cd - · cd $X) 위치마다 판정이 갈리면 판정 불가. 쓰기 대상의 변수·치환은 판정 불가, 글롭·중괄호는
  확정된 앞부분이 보호 대상 쪽일 때만. 명령 치환 안의 쓰기·git·서비스·HTTP 는 판정 불가. GIT_DIR 등 git 환경변수·export·
  --git-dir/--work-tree·-c core.worktree 가 걸린 commit/push/파괴적 git 은 판정 불가. heredoc << / <<- 종료 규칙 구분.
- T2 `0fb7b6a` — 사용자 결정: 허용 목록, Gitea(192.168.0.57)만 통과. git 이 실제로 쓸 push URL 전부를 푼다
  (원격 생략 시 branch.pushRemote → remote.pushDefault → branch.remote → origin · remote get-url --push --all · 명령의 -c ·
  URL 인수는 ls-remote --get-url, pushInsteadOf 가 있으면 판정 불가). 못 풀면 판정 불가. 일감 worktree 사본도 운영
  저장소의 잠금·장부를 보게 했다(E2E 를 worktree 에서 돌릴 때 K3 가 다른 사유로 막히던 문제).
- T3 `67d8139` — cp/install/ln/mv -t, sed 묶음 -i, // 접두, 링크 너머 실경로, systemctl 값 옵션, curl 짧은 옵션 묶음·
  -Ffield·-Tfile, wget --method 값 분리, X-Redmine-API-Key; 헤더, }>·)> 붙은 리다이렉트와 >& 파일.
- T4 `8e09428` — 사용자 결정(D1 철회): python -c 에 백틱이 있으면 따옴표와 무관하게 막는다. R1097-32(이스케이프 백틱 해석)는
  인용 해석 자체를 없애 해당 없음 — dismissed. (처음 트레일러에 R1097-32 를 넣었다가 플랜과 어긋나 push 전 amend 로 뺐다.)
- T5 `613e12e` — 사용자 결정: 승인은 저장소·브랜치 둘 다 대조. 장부 approves 에 scope 칸 — git 종류는 {repo, branch} 필수,
  판정 불가 명령은 approves=unresolved · scope={command: 원문} 으로 한 번만 통과(장부 guard_consumed). 같은 범위 최신 답의
  시각·approves 원소·pick 형식 오류는 거절.
- T6 `408efa3` — 사용자 결정: 규칙 안 실패만 차단, 최상위 예외는 통과 + 장부에도 남긴다. _load 의 깊은 중첩·디코딩 오류는
  데이터 없음, 조각 판정 중 예외는 판정 불가, 최상위 예외는 장부 guard_failures(failures 와 별도 칸 — 사용자 결정) 기록 후
  Stop 훅이 그 세션에 한 번 보인다. 훅 전체 예산 7초(훅 제한 10초), 조회마다 남은 예산.
- T7 `2df1320` — 키 검사를 실제 커밋 결과로: 모드별 임시 인덱스(기본·-a·-i·경로/-o·--pathspec-from-file) 대 HEAD 를
  --text --no-textconv --no-ext-diff 바이트로, hunk 경계로 추가 줄. -p·--interactive·경로 stdin 은 판정 불가. 진짜 인덱스는
  안 건드린다(임시 인덱스의 git add 는 저장소에 참조 없는 blob 을 남긴다 — gc 대상).
- T8 `0e47549` — 차단 검사 45건을 사유까지 확인, 승인 제거 시 차단 · 기본 장부 경로 격리 검사 · 링크/.. 실경로 수정.
  E2E 입력 tests/e2e/1339/k1~k13. K1·K2 cwd 는 운영 저장소, K3 cd 대상은 ~/AgentTest — 마감 때 worktree 가 지워져도
  재기동 뒤 E2E 가 같은 판정을 내도록(사용자 동의).
- T9 `46a7616` — CLAUDE.md·AGENTS.md·ax-plan SKILL §3-1 에 scope·unresolved·Gitea 전용 push (D1 문구 동의).

## 검사
- K1~K13 E2E(실제 훅 CLI, worktree) 전부 기대 · test_pre_tool_guard 260/260 · test_interview_ledger 136/136 ·
  test_client_master_local 168/168 · master.sweep 288파일 15479/15479 + unittest 1068/1068 · 공식 통합 OK
- 첫 전수에서 test_git_paths 가 T7 검사의 `git diff --cached --name-only`(-z 없음) 2건을 잡았다 — check_result 기록 →
  plan_start resume → -z 보강 → 재검사 rc0 기록.
- Review-Items 78줄 대조: 77줄 Fixes-Review 트레일러, R1097-32 는 dismissed(사유 위).

## 남은 것
- 마감 뒤 git 승인은 scope 가 필수다 — 범위 없는 옛 형식 질문으로는 커밋·push 가 풀리지 않는다(인수인계 push 부터).
- 선택지 창(AskUserQuestion) 답을 장부에 받는 일은 #1340.
- interview_ledger·mcp_tools/plan.py 변경 → ax-projects·ax-task-queue 재기동(마무리 명령의 신선도 판정), 세션 MCP 재연결 필요할 수 있다.

최종 결과는 Redmine 마감 노트.
