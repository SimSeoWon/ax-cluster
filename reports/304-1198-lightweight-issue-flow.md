# 304 — #1198 사람 승인형 경량 일감 절차 (2026-12-11~12)

## 목적

#1175 개선안 중 「소규모 일감 경량 절차」만 실행 일감으로 떼어 냈다(#1175 노트의 사용자 결정).
인터뷰가 끝날 때 사람이 스펙과 경량 절차·실행 범위(파일·검사 명령)를 함께 승인하면, 그 범위를 경량 플랜에
그대로 싣고 구현·검증 단계를 헤드리스 서브 에이전트가 **추가 권한 요청 없이** 실행한다. 단계마다 결과를
사람이 보고 보완·재실행·다음을 정하며, 마감 승인 전에는 운영 반영이 없다.

## 한 것

| 태스크 | 커밋 | 내용 |
|---|---|---|
| T1 | b2faaa7 | 스펙 질문에 경량 범위 등록 · 1번(경량) 확정 시 스펙 + 경량 플랜(T1 구현·T2 검증·T3 마감, 표지 lightweight=질문 ID) 동시 기록 · 경량 플랜 표 편집 거절 |
| T2 | 1953369 | master/lightweight_run.py — 헤드리스 실행·판정·검토 CLI · 대화 장부 runs/review/stage_gate · 경량 T1·T2 완료 관문 |
| T3 | (이 커밋) | issue_flow.finish 경량 관문·근거 구획·[ax:lightweight-close] 노트 · 전 흐름 계약 검사(test_lightweight_flow) |

T1 은 Codex 세션이 시작해 토큰 소진으로 끊긴 것을 Claude 세션이 인수해 마쳤다(12-11 23:58 담당 기록).

## 결정 (Redmine 결정 기록이 정본)

- 05a0397b636c (12-12, 1번): 단계 실행 = 파이썬이 `claude -p --permission-mode dontAsk` 를 승인 범위 허용 목록으로 띄우고,
  git 변경 경로 대조 · 거부 기록이 있으면 「범위 밖 중단」 · 사람의 「다음」 기록이 있어야 단계 완료.
  사용자 소감: 헤드리스에서는 코드모드가 동작하지 않는다 — 실측에서도 켜지지 않았다(도구가 Bash/Edit 그대로).
- 026e3324af1e (12-12, 1번): 대표 소규모 사례의 실제 시범은 #1198 마감 직후(C5 실측 대기). T3 에서는 마감 연결과
  가상 저장소·가짜 Redmine 전 흐름 계약 검사.

## 실측

Claude Code 2.1.346 헤드리스(임시 저장소, 모델 haiku — 기계 동작 확인용, 합계 약 0.005달러):

1. 첫 탐침: `--permission-mode dontAsk` + `Edit(a.txt)` 허용이면 a.txt 만 바뀌고 b.txt 쓰기·목록 밖 Bash 는 묻지 않고
   거부된다. 결과 JSON 의 `permission_denials` 에 남는다.
2. 실행기 1회차: T1 에서 에이전트가 무해한 `git status` 를 시도해 거부 → 「범위 밖 중단」. 단계별 `--tools`
   (T1 Read,Glob,Grep,Edit,Write / T2 Read,Glob,Grep,Bash)로 도구 자체를 줄여 해소.
3. 2회차: 구현은 맞았으나 보고 끝의 「범위 밖: 없음」을 중단 표지로 오판 → 지시문·판정 보완(「없음」류 무시).
4. 3회차: 범위 안 구현 통과(a.txt 만 변경) · b.txt 요구는 에이전트가 「범위 밖:」으로 멈춤(b.txt 무변경) ·
   T2 승인 명령 실행 통과 · 「다음」 검토 뒤 완료 관문 열림.

[주의] 첫 1회차의 「지시가 비었다」는 실측 스크립트가 스펙 영역에 지시를 못 넣은 탓이었다(코드 결함 아님).

## 검사

관련 계약 검사 rc 0: test_issue_flow 232 · test_lightweight_run 76 · test_lightweight_flow 13 · test_interview_ledger 95 ·
test_plan_tools 138 · test_interview 79 · test_plan_start 48 · test_skill_conventions 55 · test_issue_lock 119 ·
test_integration_coverage OK. 전수 SWEEP 272파일 실패 0 · 공식 통합(test_axcluster) rc 0.
[주의] 전수 검사를 `AX_PROJECTS_ROOT` = worktree 로 돌리면 test_sandbox 가 유닛 경로 불일치로 실패한다 — 운영 루트로 돌린다.

## 남은 것

- C5 실측 대기 — #1198 마감 직후 사용자가 고른 작은 실제 일감을 경량으로 끝까지 돌려 확인한다(실측 점유).
- 경량 플랜의 검사 argv 는 worktree 에서 돈다 — worktree 에는 .venv 가 없으니 승인 범위에 절대 경로 파이썬을 적는다.

최종 결과는 Redmine 마감 노트.
