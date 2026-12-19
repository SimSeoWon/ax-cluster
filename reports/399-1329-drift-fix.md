# 399 — #1329 드리프트 정리: 리포트 397 틀림 4행을 현행에 맞춤

> 웨이파인더 Root #953 의 작업 노드(P1 → #1329, 선행 #1327·#1328). 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 무엇을 고쳤나

| 행 | 자리 | 바뀐 뒤 |
|---|---|---|
| O1.5-e 작성 레인 | docs/orchestrator-rules.md:73 · CLAUDE.md:271-274 · machines/sim-desktop.md:130-132 · master/skills/ax-handoff/SKILL.md:84 | 순서를 옮겨 적지 않고 `master/work/lanes.py` `DEFAULT_LANES` 를 가리킨다. 정본은 #788 사용자 결정(2026-10-10)·#840(`3123389`) — 09-06 의 「codex 1차 · claude 체인 밖」을 뒤집었다는 이력 한 구절만 남김. 보는 일(층2·리뷰) `agy → claude` 는 그대로 |
| O1.2-a 원전 먼저 | docs/orchestrator-rules.md:40 | 기존 자산(코드·테스트·리포트) 먼저 · 원전은 그 기능이 원전에서 왔을 때 참고 · 참조 전용 유지 |
| O1.2-d 포팅이다 | docs/orchestrator-rules.md:43 | 포팅은 끝났다(사용자 2026-10-18) — 이후 우리 설계, 원전은 참고 자료 |
| A-commitsummary | AGENTS.md:19 | 「매번 승인」 뒤에 §1.9 「진행해」 예외 한 구절 |

`docs/rule-index.yaml` 4행: 찾을 문구를 새 원문으로, `verdict: 틀림` 제거, reason/note 갱신.

## 2. 조사에서 드러난 것

- 레인 순서 드리프트는 리포트 397 표본(공용 규칙·CLAUDE.md·AGENTS.md)보다 넓었다 — `machines/sim-desktop.md`(=~/CLAUDE.md)·`ax-handoff` 스킬에도 같은 옛 순서가 있었다. 사용자 결정으로 다섯 자리 모두 고쳤다.
- 코드 속 「codex → agy」 세 곳(test_verdict.py:191 · test_lanes.py:84 · layer2_verify.py:784)은 이력 주석이라 두었다.
- [주의] T2 직후 `master.rule_index` rc 1(K3 2 · K1 1)을 `check_result_tool` 에 적었더니 판정이 `stop`(변경 밖)이었다. 실패 경로는 이 일감의 T2·T3 대상이었고 미커밋 상태였다 — 사용자에게 묻고(「1」) T3 로 갱신해 rc 0 을 다시 적었다. 판정이 미커밋 변경을 일감 변경으로 세지 않는지는 확인하지 않았다(후속 확인 후보).
- A-selfcontained 는 `verdict: 틀림` 그대로 둔다(사용자 결정) — #1328 은 `entry: both` 행의 양쪽 문구 존재까지만 강제하고 의미 일치는 검사가 없다.

## 3. 검사

- `python -m master.rule_index` → OK 74행 · 위반 0건 · `test_rule_index` 22/22 · `test_skill_conventions` 56/56
- `master.sweep` 283파일 · 15158/15158 · unittest 1069/1069 · rc 0
- 공식 통합 Ran 282 OK rc 0

## 4. 남은 것 (#953)

- F2: 강제 검사가 있는 규칙의 문서 문구를 검사 이름 한 줄로 줄이기
- C-protect(모름) · AGENTS.md 표본 밖 2줄 색인 편입(baseline 2 → 0) · A-selfcontained 의미 일치
- 마스터 세션 기억 `agent_lane_priority` 의 옛 레인 서술 정정(일감 밖)
