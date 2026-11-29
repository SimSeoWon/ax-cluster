# 237 — #1072 리뷰 큐가 리뷰어 인증 만료를 일시 오류로 재시도하다 조용히 포기하던 것

## 왜

2026-11-29 16:49 리뷰 회차에서 마스터 agy 가 로그아웃 상태였다(「Please sign in to view available models」).
리뷰 큐는 그 실패를 일시 오류(transient)로 분류해 재시도 3회를 태우고 abandoned 로 넘겼고, 어디에도 알림이 없었다.
사용자: 「agy 로그아웃 상태였으면 코덱스나 클로드가 대신 할 수 있을텐데, 훅으로 알릴 수도 있었을테고」.

큐 이력을 다시 읽으니 오늘만이 아니었다 — agy 「Please sign in」 실패 61건(11-17·25·26·27·29), 전부 transient,
그 때문에 포기된 항목 14건(커밋 7 · 범위 7, #1068 코드 커밋 a911fa9 포함). 리뷰가 없는 채로 아무도 몰랐다.

원인: `review_queue.classify` 는 `work/revise.py` 의 QUOTA·ENV 마커만 재사용했고 인증 갈래가 없었다.
공용 `revise.AUTH_MARKERS` 는 Claude OAuth 문구뿐이고 `runner.py`(Claude 인증 캐시 무효화)·`workmodel.py`(조각 실패
종류)가 그 뜻으로 쓰므로, 거기에 agy·codex 문구를 넣으면 Claude 로 오판한다.

## 결정 (착수 전 인터뷰, 사용자 답 전부 「1번으로」)

- 분류: 버그 — #721 원칙(인증 실패는 재시도 없이 즉시 보고, 재로그인은 사람 몫)대로 동작하지 않는다.
- 알림: 새 훅을 설치하지 않고 기존 입력 훅(`prompt_ledger`, #1040)이 상태 파일을 읽어 사실 한 줄.
  (2026-10-11 「마스터 홈·세션에 훅을 다시 설치하지 않는다」 결정과 부딪히지 않게 했다.)
- 대체 리뷰어: 인증 만료일 때만, 작성 계열을 뺀 agy → codex 순으로 한 번. claude 는 넣지 않는다(2026-09-19 비용 결정 유지).
  인증 외 실패는 지금처럼 폴백 없음(2026-11-08 결정 유지).
- 포기 14건: 고친 뒤 실물 검증에서 되살린다.

## 변경

| 파일 | 내용 |
|---|---|
| `master/context_synth/review_queue.py` | `AUTH` 갈래 · `REVIEWER_AUTH_MARKERS`(agy 「Please sign in」 · codex 「401 Unauthorized」+「Missing bearer」 — 묶음은 전부 들어 있어야 판정) · `keeps_attempts`(QUOTA 처럼 시도 미소비·pending) · 인증 대기 상태 파일 `~/.cache/ax-review-queue/auth_hold.json`(리뷰어별 첫·마지막 관측·대기 건수) · `note_auth`·`clear_auth` · `revive_auth`(인증 만료로만 포기된 항목, 기본 미리보기) · CLI `revive-auth`·`auth-hold` |
| `master/context_synth/review_runner.py` | `FALLBACK_ORDER`(agy·codex) · `fallback_for` · `auth_fallback` — 커밋·범위 리뷰 호출을 감싸 인증 만료면 대체 1회(형식 재시도도 대체로) · 리뷰 머리 「대체 리뷰어 — 사유: … 인증 만료」 · 넘기기 전에 원 리뷰어 인증 대기를 기록(대체가 성공해도 알림이 남는다) · 그 리뷰어로 성공하면 대기 삭제 |
| `master/client/workshop/hooks/prompt_ledger.py` | 상태 파일이 있으면 같은 additionalContext 에 「AX 리뷰 큐 상태: <리뷰어> 인증 만료 — 대기 N건 · 첫 관측 · 마지막」. 사실만 · 없거나 깨지면 종전 그대로 · 상태 파일은 마스터에만 생겨 워커·.33 은 출력 0 |

## 검증

- 재현(고치기 전, 운영 코드): 기록된 agy 문구 → transient · 상한 3. 빈 `CODEX_HOME` 으로 `codex exec` 를 돌려 얻은
  로그아웃 문구(「401 Unauthorized: Missing bearer or basic authentication」) → transient · 상한 3.
  (그때 인증 없는 요청 1회가 OpenAI 로 나가 401 로 거절됐다 — 사용자 정보는 실리지 않았다.)
- test_review_queue 80/80 · test_review_runner 200/200 · test_prompt_ledger_hook 27/27 · test_revise · test_client_bundle 673/673 ·
  test_issue_progress 133/133 · test_integration_coverage OK · pyflakes 0(변경 모듈) · 공식 통합 Ran 225 OK 실패 0.
  검사는 상태 파일 자리를 임시로 바꿔 실제 홈 파일을 만들지 않았다(확인).
- 실물(C5): 드라이런 12건 + 규칙상 빠진 2건(범위 1fec594 #839 · 4e5575b #1020 — 인증 만료 2회 + 「주인 없는 running 회수」 1회)
  → 사용자 승인으로 14건 pending·시도 0. 처리 결과는 Redmine #1072 마감 노트.
- [주의] pyflakes 경고 2건(`test_review_runner.py:348` f-string · `test_prompt_ledger_hook.py:9` io 미사용)은 시작 리비전에도 있다.

## 남은 것

- 인증 만료로 대기가 걸리면 그 항목은 회차마다 다시 꺼내져 빠르게 실패한다(시도는 쓰지 않음). agy 로그아웃이 길면 회차가
  그 항목들에 조금씩 쓰인다 — 대체 리뷰어가 있는 항목은 대체로 끝나므로 남는 것은 작성 codex 커밋뿐이다.
- codex 로그아웃 문구는 빈 CODEX_HOME 실측이다. 실제 운영에서 토큰 만료 문구가 다르면 표지를 더해야 한다.
- #1071(노드 커밋 작성 계열 귀속)은 별건 — 대체 리뷰어 선택도 그 작성 계열에 기대므로 같이 영향을 받는다.

최종 결과는 Redmine #1072 마감 노트.
