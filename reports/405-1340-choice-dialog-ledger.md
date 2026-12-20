# 405 — #1340 선택지 창(AskUserQuestion) 답을 질문 장부에 받는다

일감: #1340 · 분류 신규 기능 · 단일 플로우 · 2026-12-20

## 무엇을 했나

- T1 실측 — 임시 덤프 훅으로 PostToolUse 입력을 받았다. `tool_response.answers` = {질문 글: 고른 보기 글},
  복수 선택은 「A, B」 한 글, `tool_input` 에도 같은 answers. 세션 중에 더한 훅도 바로 돌았다. 자유 입력(Other)은 재지 않았다.
- T2 장부·API (74367b8) — `record_prompt(kind=input|choice)` · 8101 `/api/v1/interview/prompt` 가 `kind` 를 받는다.
  승인 질문(approves)은 선택 기록 답을 거절한다(채팅 Y/N 유지).
- T3 훅 (ba1f7f4) — `prompt_ledger.py` 가 PostToolUse(AskUserQuestion)면 고른 글을 `kind: choice` 로 보내고
  `AX interview prompt_id for this choice: <ID>` 를 컨텍스트로 넘긴다. 다른 도구·빈 답은 무시, 실패는 fail-open.
- T4 등록 (ed07ef6) — 마스터 `MASTER_HOOKS`(Claude 만 — Codex 는 `master_hooks(source)` 가 뺀다) · 요청자 `spec.MANAGED_HOOKS`.
- T5 — ax-plan SKILL 선택지 문단 3줄(사용자 문구 동의) · K4 E2E 스크립트 · 채팅 입력 호환.

## 실측에서 나온 것

1. **옛 8101 은 `kind` 를 422 로 거절한다**(실측). 마감은 운영 `main` 을 먼저 앞당기고 재기동은 그 뒤라, 그 사이 채팅 입력에
   `kind` 가 실리면 입력 기록이 끊겨 인터뷰 답 기록이 막힌다 → 채팅 입력은 `kind` 를 싣지 않는다(선택만 싣는다).
2. **K4 가 운영 훅·운영 8101 을 부르면 마감 관문(재기동 전)에서 반드시 실패한다.** 사용자 결정(1번): 이 저장소 코드로 임시 8101 을
   127.0.0.1 빈 포트에 띄우고 같은 저장소 훅을 붙이는 `tests/e2e/1340/k4_choice.sh` 로 바꿨다(spec-rewrite 승인). 큐 상태는 임시,
   장부는 운영 트윈 — 실측으로 `AXCluster/interview_ledger.json` 에 `kind: choice` 한 건(세션 e2e1340)이 남는 것을 확인했다.
3. K1~K3 명령의 `.venv/bin/python` 상대 경로는 일감 worktree 에 `.venv` 가 없어 관문에서 실패한다 — 절대 경로로 다시 쓴다(#1339 스펙과 같은 형태).

## 검사

- 전수 `master.sweep` 288파일 · 15504/15504 · unittest 1068/1068 · 실패 0
- 통합 `test_axcluster` 287 tests OK
- K4 스크립트 3회 rc 0 · 장부 기록 확인

## 남은 것

- C5 — 마감·재기동 뒤 실제 세션에서 선택지 창 답으로 decision 기록이 통과하는지 확인.
- Codex(request_user_input)는 범위 밖(사용자 결정).

최종 결과는 Redmine 마감 노트.
