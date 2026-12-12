# 313 — 주말 자동 실행 실물 검증 (#1213)

## 범위와 승인

- 웨이파인더 Root #1192 의 검증 노드(F2·F3). #1212 마감 뒤 「다음 노드」 → 등록 → 「P1 단독으로 진행해」 → 분류 검증 · 「오늘 켜서 진행해」 · 판정 기준·파급·스펙·플랜 T1~T4/C1~C3 모두 추천 1번 승인.
- 코드 무변경. 트윈 설정 AXCluster/config.yaml(git 비추적) 한 줄만 켰다가 다시 껐다. 이 리포트만 커밋한다.

## 기준선 (T1, 22:01)

- health_week.json: files 76(Python 76) · week·baseline·last_checked 빈값 · 미전개 범위 0.
- diagnostics.db runs: hc-static:1 2 · hc2 7 · hc1 3. batch plan: weekly_health 「config 에서 꺼져 있다」.
- 산술 예측(재기 전): 회당 FILES_PER_RUN=3 · 토요일만 → 오늘 남은 2회=6개, 토요일 전일도 22×3=66<76 → 이월.

## 측정

| 항목 | 결과 |
|---|---|
| 켜기(T2) | config.yaml 61행 false→true · batch plan 「▶ 돌 것 weekly_health (입력 76건)」 |
| 목록 범위(F3①) | main first-parent 12-05 23:00 이후 커밋 174개 → 바뀐 파일 220(운영 Python 76 · 테스트 Python 59 · 비 Python 85) · 운영 Python 76 = 목록 76 · 누락 0 · 초과 0 · 목록 중복 0 |
| 22:18 회차(F2) | 기준선 22:18:22 · 목록 76→73 · hc-static 실행 +1 · hc2 새 실행 0(LLM 0) · 같은 회차 weekly_plan 정상(작성자 2명 모두 해당 없음) |
| 실패 | 결과 줄 출력 `master/batch/run.py:89` `Outcome.line` 이 `r["base"]` 를 읽는데 정적 `execute` 반환에 `base` 키가 없다 → KeyError → ax-batch.service exit 1(22:18:36) |
| 재검사 | 목록 76 중 75 가 이미 같은 내용으로 hc-static 검사됨(#1210 실측 --all). 정적 분기는 `fresh = ()` 라 이를 빼지 않는다(LLM 분기는 `checked_unchanged` 로 뺀다) |
| 끄기 | 사용자 「지금 끄고 후속 일감 후보로 남겨」 → 22:27 false 복원 · batch plan 「꺼져 있다」(입력 73건) |

## 판정

- **F2 불통과** — 회차는 실제로 돌고 검사도 했지만 결과 출력에서 죽어 배치 서비스가 매 회차 실패로 끝난다.
- **F3① 통과** — 그 주 운영 Python 변경은 목록에 누락 없이 들어간다(테스트·문서·리포트는 범위 밖으로 빠진다).
- **F3② 불통과(용량)** — 회당 3개 상한으로 토요일 하루에 다 못 본다. 다만 75개가 이미 같은 내용으로 검사돼 있어, 재검사를 빼면 이번 주 실제 대상은 1개였다.

## 후속 일감 후보 (사용자 결정: 후보로만 남김)

1. `master/batch/run.py:89` — 정적 주간 결과에 `base` 가 없어 KeyError(#1209 `b83e78f` 이후로 추정 — 설정이 꺼져 있어 드러나지 않았다).
2. 정적 주간 경로가 같은 내용으로 이미 검사된 파일을 빼지 않는다(76 중 75).
3. 정적 프로젝트에도 회당 3개 상한(LLM 시절 값)이 걸린다.

## 관측 실수

- 회차 대기 루프가 「Finished/Deactivated」만 찾아 22:18:36 의 「Failed」를 7분 넘게 못 알아챘다.
- 스냅샷 첫 sqlite .backup 명령은 인자 따옴표 실수로 rc1(쓰기 0) — 같은 백업을 바르게 다시 했다.

## 남은 것

- 주간 기록(health_week.json)은 week 2026-12-12 · baseline 22:18:22 · 목록 73 · last_checked 빈값 상태로 남았다 — 다음에 켜면 그 상태에서 이어 간다.
- F1 은 그대로. F2·F3 은 위 결함이 고쳐진 뒤 다시 재야 한다.

최종 결과는 Redmine 마감 노트.
