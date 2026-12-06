# 279 — #1171 .33 게임 프로젝트 마감도 리뷰 트레일러로 R 항목 처리 · finish_record 단계 분리

- 일감: [#1171](http://192.168.0.57:8080/issues/1171) (상위 [#1170](http://192.168.0.57:8080/issues/1170) · 선행 [#1169](http://192.168.0.57:8080/issues/1169) 리포트 278)
- 세션: Claude (2026-12-06) · 시작 리비전 `ff9a2de` · 작업 브랜치 `issue/1171`
- 분류: 기존 기능 수정 · 전략 선행 구조 개선(C0 — `finish_record` 분리, 사용자 2026-12-06)

## 1. 왜

#1169 는 마스터 로컬 마감(`issue_flow.finish`)에만 `Fixes-Review` 훅을 걸었다(그때 사용자 범위 결정). `.33` 게임 프로젝트
마감(`issue_infra.infra_finish` — 8101 `/api/v1/issue/finish`, `ax-task-queue`)은 훅을 넘기지 않아 R 항목을 사람이 `applied` 로 바꿔야 했다.

## 2. 사용자가 정한 것 (인터뷰 2026-12-06)

| 결정 | 내용 |
|---|---|
| 분류 | 기존 기능 수정 |
| 트레일러 저장소 | 범위 확인에 이미 쓰는 프로젝트 Gitea 저장소(`track.bare_path`, #933) — 추적 미러는 push 직후 fetch 전일 수 있다 |
| 검증 | 실제 git·기록 모듈 재현 + 서비스 경로 `check_only` · `.33` 실물 마감 실증은 비범위 |
| 구조 | 계획 중 사용자 제안 「finish_record 는 이참에 분리」 → 같은 파일 단계 함수, `finish_no_code_record` 와 잠금 해제·맵 갱신 공유 |

## 3. 만든 것

| 태스크 | 커밋 | 내용 |
|---|---|---|
| T0 | `4f0d5fa` | `finish_record` → `_track_register` · `_after_register`(health·link) · `_finish_lock_text` · `_finish_note` · `_close_or_note` · `_run_map`, 공용 `_release_lock`·`_run_map` 을 `finish_no_code_record` 도 쓴다. 시그니처·반환·로그·노트 문구 불변 |
| T1 | `267afad` | `infra_fixes_hook(repo)` · `infra_finish(fixes_hook=None)` — 운영 경로(대역 주입 아님 + `span_source` 저장소)면 기본 훅 |
| T2 | `1bd4470` | `ax-plan` 3-1절 · `ax-fix`(클라이언트 배달) · `issue_flow._default_fixes_hook` docstring |

H7(`issue_infra.py`) 지적 중 `finish_record` 집중과 `finish_no_code_record` 중복을 다뤘다. 파일 분할·`infra_finish` 분기 정리는 범위 밖.
H6(`issue_flow.py`, 2026-12-06 재검사 `80039ad` 기준 의심 0.7)은 docstring 한 줄만 바꿨다 — 확정·오판은 사람 몫.
건강도 재검사는 사용자 중단으로 `issue_flow.py` 만 저장됐다(`hc-20261206-145509-c53243`), `issue_infra.py` 는 옛 진단 그대로.

## 4. 재현 (실제 bare 저장소 · 실제 fix_index·issue_track·infra_finish·sync_issue_tracks)

명령: `cd .ax-issues/1171 && AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python <scratchpad>/repro_1171.py`
(스크립트는 휘발 — `test_issue_infra.t_infra_fixes_1171` 이 같은 경로를 상시 검사한다)

    ① check_only → R1-1 open (쓰기 0)
    ② 마감 → closed True · 잠금 해제 · R1-1 applied(수정 커밋·issue/7) · R1-2 재시도 대기(잠금 실패 주입)
       · R1-3 dismissed 유지(충돌) · R9-1 거절 · 노트 끝 줄에 건수·사유
    ③ 주기 동기화 → R1-2 applied(같은 커밋) · 노트 1회
    ④ 재실행 → 노트 추가 0 · 대기 0 · fix_index 루트 = 잠금 루트(프로젝트 트윈)

## 5. 검사

- T0 동작 보존: `test_issue_infra` 140/140 · `test_issue_flow` 217/217 를 **고치지 않고** 통과 · `test_wayfinder` 392/392 · `test_tagging` 308/308
- T1 뒤 `test_issue_infra` 147/147 — #1169 의 「infra_finish 는 훅을 넘기지 않는다」 검사는 새 동작 검사로 바꿨다(의도된 기대값 변경)
- `test_skill_conventions` 55/55 · 정적 검사(`issue_infra.py`·`test_issue_infra.py`, 기준 `ff9a2de`) 차단 0
- 공식 통합 검사 rc0 · sweep 263파일 13781/13781 · unittest 744/744 · 실패 0
- 서비스 경로 `check_only` 는 마감·재기동 뒤 Redmine 마감 노트에 덧붙인다

최종 결과는 Redmine 마감 노트(#1171)가 정본이다.
