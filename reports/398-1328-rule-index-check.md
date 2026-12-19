# 398 — #1328 규칙 ↔ 강제 검사 색인과 색인 검사

> 웨이파인더 Root #953 의 작업 노드(P1 → #1328). 계약은 리포트 396 §4, 내용은 리포트 397(74행 판정표).
> 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 무엇을 만들었나

| 파일 | 역할 |
|---|---|
| `docs/rule-index.yaml` | 세 문서(`docs/orchestrator-rules.md`·`CLAUDE.md`·`AGENTS.md`) 규칙 74행 — 리포트 397 id 그대로 |
| `master/rule_index.py` | K1~K4 판정, 고칠 방향 출력, `python -m master.rule_index [--all]` → OK/FAIL 줄 + rc |
| `master/test_rule_index.py` | 위반 표본(K1~K4·entry: both)과 저장소 실물 — `tests/integration/checks.json` 등록 |

행 칸: `id`·`title`·`layer`(structural·static·behavioral·waived·judgment·unknown)·layer 별 필수 칸
(`check` / `decision` / `reason`)·`docs`(문서: 찾을 문구, 여럿이면 목록)·선택 `entry: both`·`health_rule`·`verdict`·`note`.

## 2. 판정 계약 (리포트 396 §4 그대로)

- **K1** 문서의 규칙 줄(코드 펜스 밖, 굵게 시작하는 표 행·목록 줄) 중 어느 색인 문구와도 안 맞는 줄이 문서별 `baseline` 보다 많다.
- **K2** `check` 의 파일이 없거나 `경로:이름` 의 이름이 그 파일에 없다 — 강제가 사라졌다.
- **K3** 색인 문구가 문서에서 사라졌다 · `entry: both` 인데 두 진입 파일 중 한쪽에 문구가 없다.
- **K4** layer 별 필수 칸 누락 · id 중복 · 모르는 layer · docs 없음.
- baseline 보다 줄면 `[주의]` 로 낮추라고 알린다(차단 아님). 올리지 않는다.

**문서는 고치지 않았다** — 스펙대로 「찾을 문구」로 규칙 줄을 가리킨다. `git diff` 로 세 문서와 `AXCluster/health_rules.yaml` 무변경을 확인했다(C4).

## 3. 기준선

| 문서 | baseline | 안 맞는 줄 |
|---|---|---|
| docs/orchestrator-rules.md | 0 | — |
| CLAUDE.md | 6 | 「Where things are」 표 안내 행 5(242–245·249) · 작업 흐름 표 아이디어 버전 행 1(220) — 규칙이 아닌 굵은 줄 |
| AGENTS.md | 2 | 「작업장은 .33」(30) · 「Windows Codex 원격 실행」(126) — 리포트 397 표본 밖 규칙 |

[주의] AGENTS.md 의 두 줄은 규칙이다. 색인에 행을 더하면 baseline 을 0 으로 낮출 수 있다 — 이번 범위(397 의 74행)는 넘지 않았다.

## 4. 리포트 397 과의 대응

- layer 는 397 의 층 판정을 옮겼다. 「판단+구조」 4행(O1.1-c · O1.1-e · O1.8-a · C-destructive)은 관문이 있는 쪽으로 `structural` + `note`.
- 틀림 5행·모름 1행은 `verdict` 칸에 남겼다 — 드리프트는 이 노드가 고치지 않는다(문서 무수정 스펙).
- **A-selfcontained** 는 이 검사가 `entry: both` 행의 양쪽 문구 **존재**까지 강제하게 됐다(`master/rule_index.py:ENTRY_DOCS`). 의미 일치는 보지 않는다 — 지금 `entry: both` 는 O1.1-a · O1.10-a 두 행.
- **O1.5-e**(작성 레인)는 `master/work/lanes.py:DEFAULT_LANES` 가 정본이고 문서 문구는 그 값과 다르다 — 이 검사는 값 비교를 하지 않는다. 처방은 문구를 정본 위치 참조로 줄이는 것(F2).

## 5. 검사

- `python -m master.rule_index` → `OK rule_index: 규칙 74행 · 위반 0건` rc 0
- `master/test_rule_index.py` → `OK test_rule_index: 22/22 통과`
- `master.sweep`(AX_PROJECTS_ROOT 지정) → 283파일 · 15158/15158 · unittest 1069/1069 · 실패 0 · rc 0
- 공식 통합 → Ran 282 tests OK rc 0 (test_rule_index 22건 포함)

## 6. 남은 것 (#953 지도에 올릴 후보 — 등록은 제안·동의 뒤)

- 드리프트 정리: O1.5-e · O1.2-d · O1.2-a · A-commitsummary — 자동 로드 문서 수정이라 계획·동의가 먼저다.
- F2: 강제 검사가 있는 규칙의 문서 문구를 검사 이름을 가리키는 한 줄로 줄이기.
- C-protect(모름) — 스냅샷 보호 계약을 강제하는 검사가 있는가.
- AGENTS.md 표본 밖 두 줄의 색인 편입(baseline 2 → 0).
