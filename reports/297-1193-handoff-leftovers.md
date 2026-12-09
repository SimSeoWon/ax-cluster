# 297 — #1193 세션 시작 인수인계 확인에서 잔재를 맨 앞에 고지

> 일감 [#1193](http://192.168.0.57:8080/issues/1193) · 2026-12-09 · Claude. 최종 결과는 Redmine 마감 노트.

## 왜

12-03 23:06 Codex 가 인계서 초안용으로 `mktemp -d /home/sim/ax-handoff-1097.XXXXXXXX` + `git worktree add --detach` 를
만들었다(롤아웃 `~/.codex/sessions/2026/12/03/rollout-2026-12-03T22-15-49-01a23c0c-*.jsonl`). 내용은 `d8a149e` 로 main 에
들어갔지만 트리는 남았고, 23:24 `5bf6f76` 이 「지우지 않았다(사용자 결정)」로 적은 뒤 6일간 인계서마다 옮겨졌다.
그 결정 발화는 찾지 못했다. 잔재는 인계서 끝 문장으로만 전달됐고 세션 시작 보고도 그 순서대로 끝에 붙였다.
사용자(12-09): 「세션 시작할때 인수인계서 확인하라고 한뒤 가장 먼저 고지 받았으면 좋았을 것」.

## 무엇을

- `master/work/leftovers.py`(신규) — `collect()` 가 실물을 연다(읽기 전용):
  기존 `cleanup.survey_machines`(#333 ⓐ, 마스터+워커 worktree·브랜치) + 마스터 stash + 홈 밑 mktemp형 폴더 +
  origin `issue/*`. 판정 셋: 지워도 잃는 것 없음 · 지울 것 후보 · 사람이 볼 것. 활성 일감 행은 뺀다.
  main 에 닿은 로컬 `issue/*` 는 「지워도 잃는 것 없음」으로 올린다(종전 열거는 전부 「볼 것」).
  부분 실패는 `errors`, 전체 실패는 고정 문구 `error` — 스냅샷은 성공. 로그 `[leftovers] 항목 N (…) · 오류 e · t초`.
- `conductor.snapshot(leftovers=False)` — `get_orchestration_tool` 과 ax-handoff CLI `snapshot` 만 켠다.
  웹 `/cluster`·`/control`·ax-mode·`set_worker` 는 기본값(워커 SSH 수 초를 화면에 얹지 않는다).
- ax-handoff 스킬 — 작업 복원 절: leftovers 를 보고 첫 절에, 인계서 「남은 정리」 대조, 「사용자 결정」 근거 확인.
  다음 인계 절: 임시 트리를 만들었으면 지울지 묻고, 남기면 사유와 결정 발화를 적는다.
- 전략 C0 「기존 구조 유지」(H4 `mcp_server.py` 의심 0.7 — 이번 변경은 1줄).

## 측정

- 기준선(변경 전 f8f38a2): `conductor.py snapshot` 키 = ok·master·worker·issue·note.
- 실물(worktree): leftovers 7건 · 3.6초 — SAFE 3(`issue/1122`·`issue/1124`·`origin/issue/900`) ·
  REVIEW 4(`AXCluster/ax-review-20261010_1742_788_1_46881e71` 반려 work · stash 2 · `/home/sim/ax-1097-report.DozwTcVu`).
- 검사: test_leftovers 6/6 · test_conductor_issue_handoff 6/6 · test_orchestration_control 30/30 ·
  test_mcp_servers 102/0 · test_skill_conventions 55/55 · `master.sweep` 269파일 14009/14009 · unittest 802/802 · 실패 0.

## 함정

- 검사 실패 판정 `stop` — 새 미커밋 검사 파일과 아직 안 고친 대상 파일을 「변경 밖」으로 셌다(인계서 미등록 후보의
  #1184 T1 관측과 같은 결함). 사용자 결정으로 고치고 계속했다(decision 노트).
- `master-local --check` 를 worktree 에서 부르면 worktree 에 `.venv`·`projects.yaml` 이 없어 FAIL 8/15 — 이 검사는
  `issue_wrapup` 이 운영 저장소에서 돈다.

## 남은 것

- C4 실측: 마감 뒤 새 세션 「인수인계서 확인해」 — 보고 첫 절에 위 잔재가 뜨는지. 확인 뒤 사람 승인으로 정리(사용자 12-09).

최종 결과는 Redmine 마감 노트.
