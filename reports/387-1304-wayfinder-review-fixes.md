# 387 — #1304 리뷰 대응: 웨이파인더 정리 노트·머지 fetch·판정 행·부모 언급·영향 판정 중복·후보 조회

날짜: 2026-12-19 · 일감 #1304 (마일스톤 10 - 버그/개선) · 분류 버그
Review-Items: R546-1, R560-3, R561-1, R688-2, R690-1, R839-1, R839-2, R840-1, R840-2, R854-3, R858-1, R861-6, R861-8

## 무엇이 틀렸나 (재현 — 대역, 쓰기 0)

| 묶음 | 고치기 전 | 고친 뒤 |
|---|---|---|
| ① `prune_note` (R546-1·R561-1) | 워커 줄은 건수·남긴 것만 — 지운 브랜치 없음 | Gitea 쪽과 같은 「지움 `b` tip」 줄 |
| ② `_merge` fetch (R560-3) | try 밖이라 BranchError 전파 | Trial(error) |
| ③ `write_verdict` (R688-2·R690-1) | target=None 이 「None」 으로 판정표에 기록 | 행이 객체이고 세 필드가 문자열일 때만 — 아니면 쓰기 0 거절 |
| ④ `register_node` project (R839-1·R840-1) | project 를 받고도 안 써 기본 프로젝트 입력 장부를 읽음 | `_parent_consent` → `IL.default_root(project)` |
| ⑤ `_mentions` (R839-2·R840-2) | 「P1235」 를 1235번 부모 언급으로 오인 | 앞 경계 영문자·숫자 아님 — #N·N·N번 그대로 |
| ⑥ `judge_impact` (R854-3·R861-8) | 중복 대상 → reverify·재검증 노트·Root 노트 중복 | 순서 유지 한 번 |
| ⑦ `_goal_candidates` (R858-1·R861-6) | 「맞음」 0 이어도 완료 작업 노드마다 rm.get_issue | agreed 가 비면 조회 0 |

## 커밋

- T1 `05c4130` — ①② · 검사 `test_fetch_failure_is_trial_1304` · prune 노트 검사 줄(고치기 전 실패)
- T2 `8b86ad2` — ③④⑤ · 검사 `test_verdict_rows_parent_mentions_1304`(고치기 전 5건 실패)
- T3 `7370d61` — ⑥⑦ · 검사 `test_judge_dup_goal_lookup_1304`(고치기 전 3건 실패)

## 범위 밖으로 둔 것

- `_merge` 의 `remote_tip`(ls-remote) 도 try 밖 — 리뷰 항목에 없어 사용자 결정으로 범위 밖(조사 단계).

## 경위 — 잘못 기각했다가 되돌린 두 항목

R854-3·R861-8 은 #1301 마감의 짝 후보로 떠서 같은 결함으로 보고 기각했는데, #1301 이 고친 R854-4(노트 실패 보고)와
다른 결함(targets 중복)이었다. 이 일감 본문을 읽으며 발견했고 사용자 결정으로 accepted·#1304 연결로 되돌렸다.
짝 후보는 같은 파일·줄 근접일 뿐이라 기각 전에 지적 본문을 대조해야 한다.

## 검사

- 전수 `master.sweep`: 281파일 · 15036/15036 · unittest 1047/1047 · 실패 0
- 공식 통합: RC 0 (280 통과)
- `wayfinder_dispatch.py` 775줄(800 이하)

## 남은 것

- C5 배포 뒤 쓰기 0 웨이파인더 상태 조회 — 마감 뒤.

최종 결과는 Redmine 마감 노트.
