# 401 — #1336 pre_tool_guard 리뷰 대응: 셸 해석 · 객관식 Y/N 승인 · 키 검사

자동 리뷰 R1078·R1080·R1081·R1083 의 미결 43건을 한 일감으로 묶었다. 이미 고쳐진 8건은 f986df5·d760fa3 근거로 applied.

## 무엇을 했나
- T1 `8dee64b` — 명령을 ; && || | & 줄바꿈으로 나누고(따옴표·$( )·백틱·heredoc 본문은 그대로) shlex 토큰으로 읽는다.
  cd 연쇄·상대 경로·git 전역 옵션·push 원격(-u github·--repo=·원격 URL)·+refspec·:삭제·--mirror·쓰기 명령(touch·tee·sed -i…)·
  조각별 sudo -n·curl --request 를 판정한다. 해석 실패는 옛 정규식으로 물러난다.
  D1(사용자): 작은따옴표 안 백틱 python -c 만 허용.
- T2 `48a035c` — 사용자 지시: 「사람의 답변을 LLM이 Y/N 중 어느 쪽인지, 상관없다면 다시 요청」·「객관식 Y/N 만」.
  질문 장부에 승인 대상 칸(approves)을 더했다 — 그 질문은 추천 Y·대안 N 만, 답은 Y=1번 confirm · N=2번 stop ·
  상관없음=followup(다시 묻기). 가드는 질문 문장 낱말을 보지 않고 그 칸과 최신 답만 본다. 잠금·장부 형식 오류는
  그 데이터만 없는 것으로 본다(가드 전체 fail-open 방지).
- T3 `7f7c52a` — 키 검사는 commit -a·경로 커밋의 스테이징 밖 변경까지, 추가 줄만, git 실패는 차단.
- T4 `0903068` — D2(사용자): Write·Edit 경로를 ~·상대·. ·.. 정리 후 비교.
- T5 `4e5cb1f` — master-local 이 섞인 훅 항목에서 관리 훅만 바꾸고 사람 훅·matcher 를 남긴다.
- T6 `0742d22` — E2E 입력 8건. 첫 실측에서 test_redmine_single_module 이 키 헤더 리터럴을 직접 사용으로 잡아
  K10·K11 이 실패 → 패턴으로 바꿔 통과.

## 재현(착수 전, 지금 main 훅 CLI)
통과하던 것: git --no-pager commit · AgentTest 안 rm · touch AgentTest · tee CLAUDE.md · systemctl --no-block ·
curl --request DELETE. 「worktree 밖」으로만 막히던 것: push -u github · +main:main · --mirror.

## 검사
- 실측 케이스 11/11 — K1~K8 E2E(실제 훅 CLI) · test_pre_tool_guard 123/123 · test_client_master_local 167/167 ·
  test_interview_ledger 119/119 · sweep 287파일 15247/15247 · 공식 통합 OK

## 남은 것
- 승인 질문을 approves 칸 없이 등록하면 이제 커밋·push 가 풀리지 않는다 — 마스터 세션이 따라야 할 새 방식(문서 3곳에 적음).
- 원격 URL 대조는 git config 의 url 만 본다(pushurl 별도 설정은 보지 않음).

최종 결과는 Redmine 마감 노트.
