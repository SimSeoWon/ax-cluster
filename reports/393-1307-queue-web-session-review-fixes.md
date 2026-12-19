# 393 — #1307 리뷰 대응: 큐·웹·세션 16항목

일감 `#1307` (2026-12-19, 버그). 리뷰 16항목을 9묶음으로 묶어 파일 단위 태스크 넷으로 고쳤다.

## 재현 (고치기 전, bf11c91 · 임시 루트)

- A·B 비 UTF-8 장부 → `load_ledger`·`usage_log_section` UnicodeDecodeError
- E `GET /fixes?issue=abc` → 422 · F `serial=" , "` → filter 회신 + 전체 반환 · H not_mounted 응답에 summary 없음
- C·D·G·I 는 코드 경로 확인 → 구현 때 고치기 전 실패 검사로 남겼다

## 커밋

| 태스크 | 커밋 | 항목 | 고치기 전 |
|---|---|---|---|
| T1 A·B 장부 errors="replace" | 1커밋 + 검사 이름 정리 6e9fa18 | R477-4 · R483-4 · R557-1 | UnicodeDecodeError 2건 |
| T2 C 로드/정책 검증 사유 분리(#830 미호출 유지) | 별도 커밋 | R618-1 · R621-1 | test_runner 1건 |
| T3 D 건강도 화면 asyncio.to_thread | 별도 커밋 | R648-3 | test_health_page 1건 |
| T4 E~I /fixes 계약 수렴 | b418479 | R701-3·4 · R704-10·11 · R875-1·2 · R877-5·6 · R924-1 · R925-2 | 11건 + 렌더 예외 크래시 |

## 결정·함정

- **검사 데이터에 지운 프로젝트 이름을 쓰지 않는다** (사용자 지적 2026-12-19) — T1 새 검사가 기존 검사를 따라 `NS` 를 썼다.
  새로 쓴 두 검사만 `Demo` 로 바꿨다. 기존 검사의 NS 사용은 범위 밖(사용자 선택 1).
- E: FastAPI 는 `open_only=yes` 를 참으로 받는다 — 같은 값 집합(1/true/yes/on · 0/false/no/off/빈 값)을 유지하고 그 밖만 bad_filter.
  빈 `issue` 는 필터 없음. `since`·`until`·`author` 는 앞뒤 공백을 걷는다(공백만이면 없는 것).
- I: H 분기 앞에서 `note_issue` 를 일괄 거절 — 건강도 기록은 0건(대역으로 확인).

## 검사

- 전수 sweep RC=0: 281파일, 15108/15108, unittest 1069/1069, 실패 파일 0
- 공식 통합(단독) RC=0: 280 tests OK

## 남은 것

- C4 — 배포 뒤 8101 `GET /fixes?issue=abc` → 200 bad_filter 실측(ax-task-queue 재기동 뒤).

최종 결과는 Redmine 마감 노트.
