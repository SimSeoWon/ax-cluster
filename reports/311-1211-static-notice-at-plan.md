# 311 — 작업 때 고지에 정적 의심 싣기 (#1211)

## 범위와 승인

- 웨이파인더 Root #1192 의 노드(예정 P1 → 일감 #1211). #1210 마감 뒤 「다음 노드 제안」 → 등록 동의(「1」) → 단독 처리(「1」). 인터뷰(분류 기존 기능 수정·조사·명세·파급·스펙)와 플랜(T1~T4·C1~C4)은 모두 추천 1번으로 승인, health_check.py 진단 재검사는 생략.
- 노드 등록으로 #1208·#1209·#1210 이 재검증이 됐다 — #1209·#1210 은 main fddfd20 단위 검사 53/53 으로, #1208 은 사용자 선택(판정표는 착수 전 기록으로 유지)으로 완료로 되돌렸다.
- 시작 리비전 fddfd205ad3b · worktree .ax-issues/1211.

## 문제

③ 작업 때 고지는 plan_proposal.propose → health_check.preflight → _suspected 이고 _suspected 는 LLM 판정 기록(RULE_VERSION hc2)만 읽는다. #1209·#1210 의 정적 의심(hc-static:1)은 저장되지만 작업 때 보이지 않았다.

## 결정

- **알리기만 한다.** 정적 의심은 운영 Python 311 중 92(30%)라 전략 질문(등록 관문)에 걸면 플랜 대부분이 막힌다. 관문은 종전대로 LLM 판정·확정 의심(`files`)에만.
- **저장 기록을 읽는다.** 실시간 채점은 1회 13.7초(측정) — 플랜 제안마다 그만큼 느려진다. 대신 검사 뒤 파일이 바뀌면 stale 로 표시한다.

## 동작

- `preflight` 응답에 `static` 구획: AXCluster 만, 대상 중 저장된 hc-static:1 기록에 징후가 있는 파일만, 파일별 점수 합·징후(라벨·점수·근거)·검사 리비전·stale, note 「LLM 없는 1차 선별 — 확정 아님, 상세 검사 권함」. 채점은 하지 않는다(`_static_notice`).
- LLM 기록이 없거나 바뀐 파일 중 정적 의심인 것은 기존 `ask` 에 「(정적 의심)」 표시.
- `plan_proposal.py` 는 무변경 — `_diag_findings` 가 `files` 만 세므로 `static` 키는 전략 관문에 닿지 않는다(검사로 확인).
- ax-plan 스킬 3절 5 에 `diagnostics.static` 안내 2줄.

## 실측 (실제 AXCluster 트윈, HEAD fddfd205ad3b, worktree 코드)

`preflight(["master/health_check.py 와 master/plan_proposal.py"])`:

- `static.files` = master/health_check.py 하나 — 점수 37.39(S1 코드 양 6.39 「비어 있지 않은 줄 1022」 · S4 의존성 21.0 「팬아웃 21」 · S5 코어 가중 10.0 「팬인 9」) · 검사 리비전 b83e78f3e00d · **stale true**(#1210 에서 바뀜).
- master/plan_proposal.py 는 정적 기록이 있으나 징후 0 이라 싣지 않음.
- ask: 「… master/health_check.py (정적 의심), master/plan_proposal.py — 검사할까요?」 · `files`(전략용) 는 비어 있음.

## 검사

| 명령 | 결과 |
|---|---|
| `unittest -q master.test_health_check` | 54/54 (새 test_static_notice_1211) |
| `master/test_plan_proposal.py` | 86/86 (새 test_static_notice_does_not_ask_strategy_1211 — static 실림·strategy_ask 없음·등록 ok) |
| `master/test_skill_conventions.py` | 55/55 |
| `python -B -m master.sweep` | rc 0 · 272파일 · 형식 A·B 14424/14424 · unittest 824/824 · 실패 파일 0 |
| 공식 통합 `test_axcluster.py` | rc 0 · 271/271 |

## 남은 것

- 징후 라벨 표가 `master/webui/health_page.py` `_STATIC_LABELS` 와 `master/health_check.py` `STATIC_LABELS` 두 곳에 있다(health_page 는 이번 대상 밖이라 손대지 않음) — 한 곳으로 모을 후보.
- #1192 안개 F1~F4(확정·오판 축적 · 주말 자동 실행 · 주중 범위 · ② 상세 검사 실사용)는 그대로.

최종 결과는 Redmine 마감 노트.
