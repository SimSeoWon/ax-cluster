# 300 — #1196 잔재는 고지만 · 정리 시점에 실물 재확인

> 일감 [#1196](http://192.168.0.57:8080/issues/1196) · 2026-12-10 · Claude · 분류 버그 · 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 무엇이 문제였나

12-09 23:52 세션 시작 스냅샷(셸 CLI)의 `leftovers` 가 `/tmp/ax-pinned-sljt489k/tree @ 4d50e6c0` 을 「지울 것 후보」로 냈다.
실물은 ax-indexer 합성의 고정 트리(`context_synth/pinned_tree.py`)였다 — 저널 23:51:29 생성 → 23:52:09 `finally` 제거.
`leftovers.collect()` 는 한 번 찍는 스냅샷이고 정리 시점 재확인이 없었다. ax-handoff 가 ② 잔재 정리를 ③ 다음 작업 앞에 두고
「지우는 것은 승인 뒤에만」이라 적어, 이미 사라진 폴더가 승인 대상으로 인계서에 남았다.
[주의] 이 세션에서 나는 그 폴더를 처음 「#1195 커밋 리뷰용」이라 했다가 틀렸다(합성용) — 저널을 보고 정정했다.

재현(`scratchpad/repro_1196.py`, 임시 저장소): 스냅샷 「지울 것 후보」 → worktree 제거 → 정리 시점 실물 없음 · 재확인 함수 없음.

## 2. 바꾼 것

| 태스크 | 커밋 | 내용 |
|---|---|---|
| T1 | `02a27b5` | `leftovers.recheck(targets)` — `collect()` 를 다시 불러 대조. worktree 는 경로, 나머지는 target. 「이미 없음」/「있음」+현재 판정 · 그 기계 열거 실패면 「확인 불가」 |
| T2 | `1693b74` | `ax-handoff/scripts/conductor.py recheck "<target>" …` |
| T3 | `bf1bded` | ax-handoff: ② 잔재 고지(③ 을 막지 않음) · 정리 전 recheck · 「남은 정리」는 recheck 결과로 · 사용 예 절 / 인계서 해당 줄 정정 |

설계 판단 하나(내가 넣음): 열거가 실패한 기계의 대상은 「이미 없음」이 아니라 「확인 불가」로 낸다 — 열거 실패를 부재로 읽지 않기 위해.

## 3. 검사

- test_leftovers 10/10(신규 ⑩) · test_skill_conventions 55/55(첫 실행 54/55 — 100줄 초과 사용 예 누락·목차 순서, resume 으로 수정) ·
  test_handoff_size 28/28 · master.sweep 269파일 14043/14043 · unittest 807/807 · 실패 0.
- 재현 뒤: `recheck: [('worktree <base>/ax-pinned-demo/tree @ …', '이미 없음')]`.
- 운영 셸: `conductor.py recheck "worktree /tmp/ax-pinned-sljt489k/tree @ 4d50e6c0"` → `{"now": "이미 없음"}` · errors [].
  그 시점 스냅샷 잔재는 0건이라 「있음」 경로는 단위 검사로만 확인했다.

## 4. 비범위·후속

- pinned 트리를 스냅샷 판정에서 빼거나 따로 표시하는 것 · 삭제 자동화 · MCP 새 도구(사용자 결정 12-10 비범위).
