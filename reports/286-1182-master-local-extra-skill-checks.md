# 286 — #1182 명시한 정본 스킬이 사라지면 master-local 이 알린다

- 일감: #1182 (마일스톤 9 - 버그/개선) · 분류 버그 · 리뷰 R703-1·R703-2(#1180 커밋 6e27bea 리뷰) · R703-3 기각
- 커밋: dfc06e9(`Fixes-Review: R703-1, R703-2`)

## 무엇이 틀렸나

#1180 이 `MASTER_CLIENT_SKILLS`(ax-fix)를 `master/skills` 밖 정본으로 링크 대상에 넣었다.

- R703-1: 그 정본이 없거나 `SKILL.md` 가 빠져도 `skill_link_problems` 가 기본 폴더 항목과 같이 `continue` — `--check` 가 통과했다.
  재현(임시 디렉터리): 없는 정본 `[]` · SKILL.md 없는 정본 `[]`.
- R703-2: `--apply`·`--check` 진입이 `skills_dir` 존재에 묶여 extra 만 있을 때 링크·대조가 생략된다(운영 기본값에선 실발생 없음).

## 무엇을 바꿨나 (`master/client/master_local.py`)

- 명시한 정본의 부재는 `missing_source` — 기본 폴더의 SKILL.md 없는 하위 디렉터리는 스킬이 아닐 수 있어 그대로 건너뛴다
- `--apply`: `missing_source` 는 링크를 만들지 않고 [실패] 로 센다(사람이 경로를 고친다) · 진입 = skills_dir 존재 또는 extra_skills
- `--check`: 같은 진입 조건 · claude skills 행이 `이름(missing_source)` 로 실패

## 검사

- test_client_master_local 157/157 — 신규: 없는/SKILL.md 없는 정본 → missing_source · 비스킬 하위 디렉터리 건너뜀 · apply rc1·링크 없음·[실패] · check 행 실패 · skills_dir None 에서 apply 링크 생성·check 「스킬 1종 일치」
- master.sweep: SWEEP 265파일 · 13921/13921 통과(형식 A·B) · unittest 756/756 · 실패 파일 0개 · 56.9초

## 남은 것

- 마감 뒤 실물 `master-local --check` (wrapup) — 운영에서는 ax-fix 정본이 있으므로 결과 변화 없음이 기대값

최종 결과는 Redmine 마감 노트에 있다.
