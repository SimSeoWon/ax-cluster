# 298 — #1193 C4 실측 실패 뒤: 서비스 격리 /tmp 오판 · 보류 브랜치 승격 · 보고 순서

> 일감 [#1193](http://192.168.0.57:8080/issues/1193) 재개 · 2026-12-09 · Claude. 최종 결과는 Redmine 마감 노트.

## 왜

마감(ca85b83, 리포트 297) 뒤 새 세션 「인수인계서 확인해」에서 C4 를 실측했다. 잔재 목록은 첫 절에 떴지만
① ax-indexer 가 층2 agy 를 돌리던 `/tmp/ax-pinned-z0g7vuzm/tree` 를 「지울 것 후보 — 죽은 등록」으로 냈다
② 로컬 `issue/N` 승격이 보류 여부를 보지 않았다(이번 issue/1122·1124 는 「완료」 일감이라 결과는 맞았다)
③ 보고가 판정별 표 나열이었다 — 사용자: 우선순위 순으로 제안해야 사람이 본다.

## 원인

- 이 일감의 표면 `get_orchestration_tool` 은 `ax-projects.service`(`PrivateTmp=true`)에서 돈다. 마감 전 실물은
  worktree 의 CLI 로만 쟀고, 검사는 scans 를 주입하는 대역이라 격리 /tmp 를 거치지 않았다.
- 서비스 안 `git worktree list --porcelain` 은 진짜 /tmp 경로를 못 봐 `prunable gitdir file points to non-existent
  location` 을 붙이고, `cleanup.py` 1004행(#333)이 「죽은 등록 → 지울 것 후보」로 옮긴다. 그 판정은 호출자와 worktree
  생성자가 같은 파일시스템을 본다는 전제였다.
- #1193 T1 이 main 도달만으로 issue/N 을 「지워도 잃는 것 없음」으로 올렸다 — #333 이 「보류 중일 수 있다」로 둔 보호를 덮었다.
- 요구 「가장 먼저 고지」를 스킬에 「첫 절에 판정별 target·reason」으로 옮겨 나열이 됐다.
- 실측 대기가 다음 세션에서 집행되지 않는 절차 구멍은 #1195.

## 무엇을

- `leftovers.from_scans` — 마스터 /tmp·/var/tmp 아래 「non-existent」 죽은 등록은 「사람이 볼 것 · 이 프로세스에서 경로 확인 불가」.
  /tmp 밖과 워커(SSH, 실제 파일시스템)는 종전대로. #333 `cleanup.py` 는 무변경. (cba6b21)
- `promote_merged_issue_branches(paused=)` — 잠금 장부 보류 일감은 승격하지 않는다. 보류 목록을 못 읽으면 승격 0 + errors. (cba6b21)
- `proposal()` — 지워도 잃는 것 없음 → 지울 것 후보 → 사람이 볼 것 순서 제안(step·do·why·targets). `collect` 응답에 실린다. (cba6b21)
- ax-handoff 스킬 — 보고 첫 절 = 제안 순서(① 이전 일감 미완료 · 실측 실패면 새 일감 없이 「실패 → 원인 → 추가 태스크」를 묻는다
  ② leftovers.proposal ③ 다음 작업 후보), 근거 표는 뒤. (f64aff0)

## 측정

- 격리 /tmp 재현(서비스와 같은 조건, `unshare -Urm` + /tmp tmpfs): 스크래치 저장소에 진짜 /tmp worktree 를 만들고 같은 열거를 돌렸다.
  - 셸: `/tmp/ax-pinned-WcksDYKb/tree 59b634f (detached HEAD)` — prunable 아님
  - 종전 코드(운영 main 8aa976e): `지울 것 후보` · 죽은 등록(gitdir file points to non-existent location)
  - 새 코드(issue/1193): `사람이 볼 것` · 이 프로세스에서 경로 확인 불가
  - 측정물(스크래치 저장소·/tmp worktree)은 측정 직후 지웠다(남은 ax-pinned 0).
- 검사: test_leftovers 9/9(진짜 /tmp worktree 를 가려 git prunable 재현 · 보류 비승격 · 보류 조회 실패 · 순서 제안) ·
  test_skill_conventions 55/55 · `master.sweep` 269파일 14009/14009 · unittest 805/805 · 실패 0.
- 함정: 스킬 100줄 규약 — 문단 추가로 104줄이 돼 실패 1(check_result 기록 · 판정 resume) → 압축 95줄로 통과.
- `systemd-run --user -p PrivateTmp=yes` 는 사용자 유닛에서 /tmp 를 격리하지 않았다(목록 동일) — 대역으로 쓰지 않았다.

## 남은 것

- C5: 재기동 뒤 8103 `get_orchestration_tool` 실경로 — 진짜 /tmp worktree 가 있을 때 「지울 것 후보」가 아닌지.
- C4: 새 세션 「인수인계서 확인해」 — 첫 절이 제안 순서이고 잔재가 그 안에 뜨는지. 확인 뒤 사람 승인으로 정리.

최종 결과는 Redmine 마감 노트.
