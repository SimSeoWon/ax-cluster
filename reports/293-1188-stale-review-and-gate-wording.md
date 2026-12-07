# 293 — #1188 화면·설계 문서의 낡은 서술 정정 (퇴고 주체 · 골조 게이트 시점)

일감: [#1188](http://192.168.0.57:8080/issues/1188) (마일스톤 9 - 버그/개선, 분류 버그) · 2026-12-07 · #1186 의 대상 밖 후속

## 무엇이 틀렸나

- 퇴고 주체: 화면·문서가 「Antigravity 2차 퇴고」로 고정. #638(09-19) 당시엔 맞았으나 #920(11-08)부터 `review_runner.reviewer_for`
  가 작성 계열에 agy 가 있으면 Codex 를 고르고, #1072(11-29)부터 인증 만료 때만 남은 후보로 한 번 넘긴다.
- 골조 게이트: `/gate-flow` 화면(#1087)이 「등재 전에 골조를 본다 … 막히면 등재되지 않는다」. 실제는 등재 → 골조 커밋 →
  push 전 요청자 검사 → push, code 골조는 마스터가 파견 전 한 번 더(`infer.py` `python_skeleton_gate`), 막히면 파견되지 않는다.

재현: 운영 8103 `/gate-flow`·`/commit-flow`·`/reviews` 에 낡은 문구. 실화면 대조로 조사 때 `rg` 가 못 잡은 두 곳
(`nav.py:21` 메뉴 설명 · `onboarding.py:154` 안내 허브)을 찾아 사용자 동의로 범위에 넣었다(4 → 6파일).

## 바꾼 것

| 커밋 | 내용 |
|---|---|
| `2318b87` | 화면 5파일(commit_flow · fixes_page · nav · onboarding · gate_flow_page) + 검사 기대값 2개 |
| `50433a9` | docs/17-review-queue.md — ⑥ 결정 문장은 두고 [갱신] 주석, §3.3·code 경로 서술 갱신 |

그대로 둔 것: docs/17 의 실측 로그(263·347행)·#638 이력 표(276행) · 닫힌 마일스톤 문서 · `skeleton_gate.py` 원전 기록 docstring.
「Claude 자동 폴백 없음」은 사실이라 유지.

## 검사

- test_commit_flow_page 55/55(④ 에 「Antigravity 2차」 부재·Codex·#920 확인 추가) · test_usage_nav OK · test_gate_flow_page 42/42 · test_flow_labels 27/27.
- `master.sweep` 267파일 · 13957/13957 · unittest 784/784 · 실패 0.
- rg 범위 6파일: 낡은 문구는 docs/17 ⑥ 의 보존한 결정 문장 1건뿐(의도).

## 남은 확인

C3 — 마감 뒤 ax-projects 재기동(신선도 판정)이 돌아야 8103 화면이 바뀐다. 실화면 확인은 마감 노트에 남긴다.

최종 결과는 Redmine 마감 노트.
