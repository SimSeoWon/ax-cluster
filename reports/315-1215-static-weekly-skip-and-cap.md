# 315 — 정적 주간 검사: 같은 내용 재검사 빼기·회당 상한 풀기 (#1215)

## 범위와 승인

- 웨이파인더 Root #1192 작업 노드(#1213 후속 ②③ 묶음, F4 실측의 선행). 노드 제안·등록 「새 노드로 등록해」 → 「P1 단독으로 진행해」 → 분류 수정 · 조사·명세·파급·스펙·플랜 T1~T3/C1~C4 모두 추천 승인. 플랜 진단의 상세 검사(health.py·health_check.py)는 생략(사용자 1번).

## 원인

- #1209 `b83e78f` 가 `master/batch/health.py` `execute` 에 정적 분기를 붙이며 LLM 경로 틀을 물려받았다 — `fresh = ()`(같은 내용 검사 안 뺌) · `pending[:file_limit]`(FILES_PER_RUN=3). 리포트 309·커밋에 의도 기록 없음.
- `master/health_check.py` `checked_unchanged` 는 RULE_VERSION(LLM) 기록만 봤다.
- 실측(읽기): 남은 73개 전부 hc-static 기록 · 73개 채점 16.8초 · 전체 311개 23.7초(LLM 0) · ax-batch 유닛 상한 900초.

## 수정

- `checked_unchanged(..., rule_version=None)` — 기본 RULE_VERSION, 정적 분기는 STATIC_RULE_VERSION 을 준다.
- 정적 분기: 같은 내용 hc-static 기록 파일을 목록에서 빼고(로그 「이미 같은 내용으로 검사됨 N」), 남은 것을 회당 상한 없이 한 회차에 채점. LLM 분기(빼기 기준·상한 3·6·600초)·장부 형식·게이트·결과 줄 무변경.
- `master/test_batch.py` `test_health_batch_static_skips_same_content_without_file_cap_1215` — 1주차 5개 한 회차 완료 · 2주차 같은 내용 4개 제외·바뀐 1개만 채점.

## 검사

| 항목 | 결과 |
|---|---|
| test_batch 고치기 전 | 96/98 — 1주차 checked 3·remaining 2 · 2주차 entries 5 |
| test_batch 고친 뒤 | 98/98 (LLM 경로 기존 검사 포함) |
| test_health_check | OK |
| 실물(설정 false 유지) | 운영 health_week.json·config 복사 + diagnostics.db 백업 + repo 심링크 임시 루트에서 execute → 「이미 같은 내용으로 검사됨 72」 · entries 1 · checked 1 · complete · LLM 0. 운영 health_week.json·diagnostics.db sha256 전후 동일 |
| sweep | rc 0 · 272파일 · 14430/14430 · unittest 824/824 · 실패 0 |
| 공식 통합 | 271/271 |

## 남은 것

- F4: 설정을 켜고 실제 주말 회차(ax-batch 타이머)가 끝까지 도는지 — 별도 노드. 운영 장부는 이번 주 73개가 그대로 남아 있다(실물 확인은 복사본에서만).

최종 결과는 Redmine 마감 노트.
