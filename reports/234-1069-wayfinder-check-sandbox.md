# 234 — #1069 웨이파인더 요청자 검수 검사가 ax-projects 샌드박스에서 test_events 로 실패하던 것

## 왜

#1008 사이클 1 마감(Root → main) 미리보기의 공식 통합이 늘 실패 1건을 냈다. 검수 검사
(`master/wayfinder_checks.integration_check`)는 ax-projects 서비스 안에서 돌고, 그 유닛의
`RestrictSUIDSGID=true` 를 물려받는다. `master/test_events.py` 의 setgid chmod(`:192`·`:223`)가 EPERM 으로
막혀 셸과 다른 판정이 났다. 실패 요약에는 검사 이름이 없어 원인을 찾는 데 시간이 들었다.

## 재현 (A/B, `pkexec systemd-run` 으로 유닛 동등 속성)

| 조건 | test_events |
|---|---|
| A: RestrictSUIDSGID=true 포함 | rc 1 · PermissionError |
| B: 그 지시어만 제거 | 통과 86 · 실패 0 |

## 변경

| 파일 | 내용 |
|---|---|
| `master/systemd/ax-projects.service` | `RestrictSUIDSGID=true` 한 줄 제거 + 경위 주석. 권한 상승은 `NoNewPrivileges` 가 그대로 막는다 |
| `master/gitea_group.py` | docstring 의 유닛 서술을 「당시 — #1069 에서 걷었다」로 |
| `master/wayfinder_checks.py` | 실패 시 `got.failed`(FAIL/ERROR 검사 이름, 중복 제거)·`got.detail`(첫 실패부터 30줄) · 로그 한 줄 |
| `master/test_wayfinder_checks.py` (신규) · `tests/integration/checks.json` | 가짜 runner 로 15건 · 공식 목록 등재(225건) |

## 검증

- 회귀: test_sandbox 38/38 · test_gitea_group 10/10 · test_wayfinder_checks 15/15 · test_wayfinder_branches 24/24 ·
  test_wayfinder 283/283 · test_integration_coverage OK · pyflakes 0
- T3 샌드박스 공식 통합(지시어 제거 상태, 106건): test_events 통과. 실패 1건 `test_handoff_size` — 시작 리비전
  `ea407ae` 인수인계서 6행 제목(「… #1008 사이클 1 마감 …」에 일감 3개)을 「마감 절 누적」으로 센 것. 셸에서도
  같은 실패이고 이번 변경 밖이다. 사용자 결정: 마감 직후 인수인계서를 새로 쓸 때 제목을 고치고 다시 잰다.
- T4: 유닛 설치(저장소 사본과 diff 0) → daemon-reload → 재기동. `ExecMainStartTimestamp` 11:09:43 → 16:33:08,
  `RestrictSUIDSGID=no` · `NoNewPrivs 1`. `wayfinder_cycle_tool(1008, close)` 미리보기(push 0)에서 test_events 실패 사라짐.
- [주의] T3 첫 시도는 pkexec 가 polkit 인증 대기로 10분 넘게 멈췄다 — 데스크톱 인증 창 승인으로 재시도했다.

## 남은 것

- 인수인계서 제목 수정 후 `test_handoff_size` 재측정 → #1008 사이클 1 마감 재시도 (사용자 선택)
- 같은 부류 위험: ax-task-queue·ax-broker 유닛도 같은 지시어를 가진다. 서비스 안에서 검사를 돌리는 경로가
  생기면 같은 일이 난다 — 이번 범위 밖(사용자 결정).

최종 결과는 Redmine #1069 마감 노트.
