# 292 — #1186 문서 최신화: 근거 대조 패스 · 쓰기 전 관문 · 적용분 자동 커밋·푸시

일감: [#1186](http://192.168.0.57:8080/issues/1186) (마일스톤 9 - 버그/개선, 분류 버그) · 2026-12-07

## 무엇이 문제였나

`master.doc_sync` 가 세 결함을 통과시켰다(재현 노트 기준선).

1. 등록부 `readme`·`modules` 근거에 공식 통합 검사 목록 `tests/integration/checks.json` 이 없었다.
2. `apply` 는 인용 경로·줄 범위만 봤다 — 「퇴고는 언제나 Antigravity 만」 + 실재하는 인용
   (`review_runner.py:341`) 수정안이 미리보기 `ok:true` 로 통과했다(실제 `reviewer_for` 는 작성에 agy 가 있으면 Codex).
3. 적용 뒤 커밋·푸시 경로가 없었다(`#838` 2026-10-21 「자동 커밋·푸시 안 함」 계약).

흐름도 본문도 틀려 있었다: `commit-flow` 퇴고 주체를 Antigravity 로 고정, `gate-flow` 골조 게이트를 「등재 전」으로.
실제 순서는 등재 → 골조 커밋 → push 전 요청자 검사(UHT·Python) → push, code 골조는 마스터가 파견 전
(`infer.py` `python_skeleton_gate`) 한 번 더 본다.

## 결정 (인터뷰, 사용자 답 전부 추천 1번)

- 소스 대조 = draft 뒤 **교차 계열 LLM 대조 패스**, fail-closed, 충돌·근거 없음 문서는 ID·이유와 함께 제외.
- 필수 근거 = 등록부에 `checks.json` 추가, 누락 감지는 대조 패스의 「근거 없음」(새 등록부 필드 없음).
- 자동 커밋·푸시 = `apply --confirm` 이 쓴 문서만 커밋·push, 실패 rc 1·미푸시 표시. `#838` 계약을 바꿨다.
- 활성 일감 잠금 · main 아님 · main≠origin/main 이면 **쓰기 전에 거절**(구현에서 「대상 문서 미커밋」도 같은 관문에 넣었다 —
  `git commit -- <경로>` 가 그 미커밋분까지 실어 가지 않게).

## 구현

| 커밋 | 태스크 | 내용 |
|---|---|---|
| `6083ba3` | T1 | `doc_sync/verify.py` — 리뷰어 = `agy → codex` 에서 작성 레인 제외 첫째, 인증 만료일 때만 남은 후보로 한 번(`#1072` 규칙). 판정 `verdict.parse_verdict`. 승인분에 `verification`(리뷰어·판정·after 해시), `apply` 는 그 기록이 없거나 해시가 다르면 거절 |
| `c9d4e05` | T2 | `doc_sync/publish.py` `preflight` + `apply_draft(before_write=…)` 훅 — 쓰기 직전에 부르므로 거절이면 쓰기 0 |
| `74b28ed` | T3 | `publish.publish` — 쓴 경로만 커밋·`origin main` push, 결과 `publish`(해시·브랜치·pushed·error) |
| `f52f724` | T4 | 흐름도 2곳 · 등록부 근거 · `document-sync.md`·`ax-docsync` 스킬·`__init__` 계약 문장 |

## 실측 (T5, 상용 3회 — 사용자 승인)

- `flow-commit` 실제 codex draft → 실제 agy 대조 **APPROVE**(102초), rc 0.
- 재현 주입 수정안 → 실제 agy 대조 **REQUEST_CHANGES**(47초):
  「충돌 … 작성 계열에 agy 가 있으면 `reviewer_for` 가 codex 반환(review_runner.py:340-345) … FALLBACK_ORDER(348-359)」 → 제외.
- 미리보기 `ok`·`written: []`. 같은 수정안 `--confirm` → 「일감 #1186 작업 중」 관문 거절, rc 1, 문서 변경 0.

[주의] 실제 codex 수정안은 퇴고 주체를 「작성 계열을 기준으로 상용 리뷰어를 고른다」로 뭉뚱그렸다 — 틀리지 않아 대조가
통과시켰다. 대조 패스는 **사실 충돌**을 막지 구체성 감소는 막지 않는다. 그 판단은 여전히 사람의 diff 검토다.

## 검사

- `master.sweep` 267파일 · 13955/13955(형식 A·B) · unittest 784/784 · 실패 파일 0.
- 공식 통합 검사 `tests/integration` Ran 241 · OK — doc_sync 6파일(registry 18 · draft 17 · apply 29 · cli 15 · publish 10 · verify 9).
- 흐름 화면: flow_labels 27/27 · gate_flow_page 42/42 · commit_flow_page 53/53 · flow_svg_size 43/43 · skill_conventions 55/55.

## 남은 것 (대상 밖이라 손대지 않음)

같은 낡은 서술이 남은 파일 — `master/webui/gate_flow_page.py`(「등재 전에 골조를 본다 … 막히면 등재되지 않는다」) ·
`master/webui/commit_flow.py` · `master/webui/fixes_page.py` · `docs/17-review-queue.md`(「Antigravity 2차 퇴고」 류).
처리는 사용자 결정 — 이 일감 범위에 넣을지, 별건일지.

최종 결과는 Redmine 마감 노트.
