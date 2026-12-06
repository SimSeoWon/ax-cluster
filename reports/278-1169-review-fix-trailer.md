# 278 — #1169 리뷰 지적 수정 트레일러로 원본 R 항목 자동 applied

- 일감: [#1169](http://192.168.0.57:8080/issues/1169) (상위 [#1170](http://192.168.0.57:8080/issues/1170) 리뷰 대응 흐름의 5단계 · 후속 [#1171](http://192.168.0.57:8080/issues/1171) `.33` 마감)
- 세션: Claude (2026-12-06) · 시작 리비전 `f54b115` · 작업 브랜치 `issue/1169`
- 분류: 신규 기능 · 단일 플로우 · 전략 국소 개선(C0)

## 1. 왜

#1168 은 자동 리뷰 지적 10건을 고쳐 main 에 넣었지만 원본 R 항목은 `open` 으로 남았고, 사람이 하나씩
`update_fix_status` 로 `applied` 처리했다. 마감 흐름(`issue_flow.finish` → `issue_infra.finish_record`)에
`fix_index.set_status` 배선이 원래 없었다 — 「깨진 것」이 아니라 「없던 것」이라 신규 기능으로 분류했다.

## 2. 사용자가 정한 것 (인터뷰 2026-12-06)

| 결정 | 내용 |
|---|---|
| 대응 명시 | 커밋 메시지 트레일러 `Fixes-Review: R660-1, R662-4` (행 번호까지) |
| 처리 시점 | 마감 안에서 즉시 — 별도 큐 없음 |
| 실패 | 항목별 사유를 마감 노트·응답 `problems` 에 · 마감은 되돌리지 않음 |
| 재시도 | 새 큐 없이 기존 주기 동기화(`sync_issue_tracks`, `ax-review-queue.timer` 10분) · 라운드가 열려 있는 동안 |
| 범위 | 마스터 로컬 마감만 — `.33` `infra_finish` 는 #1171 |
| 상위 흐름 | 입력 오버로딩(작성자·개발 일감·R 번호·기간·전체) → 수집 → 유효성 고지 → 일감 생성 → 트레일러 → 자동 처리 = #1170 |
| 상태 규칙(T1) | open·accepted·stale·failed → applied · 같은 커밋 applied → already · dismissed·다른 커밋 applied → 충돌(덮지 않음) · 없는 번호 → 거절 · 잠금·IO 예외 → 재시도 대기 |

## 3. 만든 것

| 태스크 | 커밋 | 내용 |
|---|---|---|
| T1 | `b9fedec` | `master/context_synth/review_fixes.py` 신규 — 파싱·범위 수집·상태 규칙 적용 · `test_review_fixes` 신규(checks.json 등록) |
| T2 | `a6fbc1f` | `issue_track` 라운드 `fixes`(항목·커밋·결과·사유·형식 아닌 토큰·범위 읽기 실패) · `set_fixes`·`pending_fixes`·`fixes_need_scan` |
| T3 | `3c73a68` | `finish_record` 에 `fixes_hook`(등록 성공 뒤) · 노트 끝 한 줄 · 반환 `fixes` · `issue_flow.finish` 만 기본 훅 |
| T4 | `fe8383d` | `sync_issue_tracks` → `_fixes_round` — 대기 재적용 · 범위 재읽기(추적 미러) · 진척 있을 때만 노트 |
| T5 | `635da1b` | `ax-plan`·`ax-fix` 스킬에 트레일러 규약 |
| T6 | `17ff02e` | 재현에서 찾은 `problems` 접두 중복 수정 |

국소 개선(C0): 기존 큰 파일(H6 `issue_flow.py` 0.7 · H7 `issue_infra.py` 0.6 의심)에는 훅 인자·호출 한 블록·노트 한 줄만
넣고 로직은 신규 모듈에 두었다. 대역은 훅 인자 주입으로만 받는다(새 `injected` 분기 없음).

## 4. 재현 (실제 git bare+clone · 실제 fix_index·issue_track·finish·sync)

명령: `cd .ax-issues/1169 && AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python <scratchpad>/repro_1169.py`
(스크립트는 휘발 — `test_issue_flow.t_finish_fixes_1169`·`test_issue_progress.test_리뷰_지적_재시도_1169` 가 같은 경로를 상시 검사한다)

    ① 미리보기 confirm=False → 상태 변화 없음
    ② 마감 → closed True · R1-1 applied(수정 커밋) · R1-2 재시도 대기(잠금 실패 주입) · R1-3 dismissed 유지(충돌)
       · R9-1 거절 · 본문 언급은 무시 · 노트 끝 줄에 건수·사유
    ③ 주기 동기화 → R1-2 applied(같은 커밋) · 노트 1회
    ④ 재실행 → 노트 추가 0 · 대기 0

## 5. 검사

- `test_review_fixes` 20/20 · `test_issue_track` 121/121 · `test_issue_infra` 140/140 · `test_issue_flow` 217/217 ·
  `test_issue_progress` 142/142 · `test_skill_conventions` 55/55(첫 실행 53/55 — 서버 접두 누락, 같은 변경 안에서 수정)
- 정적 검사(변경 10파일, 기준 `f54b115`): pyflakes 차단 0 · 임포트 차단 0 · mypy 차단 0
- 공식 통합 110건 중 1 실패 · sweep 263파일 13773/13774 · unittest 744/744 — 실패는 둘 다 `test_handoff_size`
  「현재 인수인계서 끝난 일감 누적 10건」. 이번 일감은 인수인계서를 바꾸지 않았고 운영 main `f54b115` 에서도 같은 실패다.
  판정 `stop`(변경 밖) → 사용자 결정 1번: 마감 뒤 인수인계서 재작성에서 해소하고 그때 다시 검사한다.

## 6. 남은 것

- #1171 `.33` 게임 프로젝트 마감에도 같은 훅 · #1170 리뷰 대응 흐름(입력 오버로딩·유효성 고지·일감 생성·트레일러 누락 경고)
- 재시도는 라운드 종합 리뷰가 닫히면 끝난다 — 그 뒤 남은 실패는 노트·라운드 `fixes` 에만 남는다(사용자 확정 범위)

최종 결과는 Redmine 마감 노트(#1169)가 정본이다.
