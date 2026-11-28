# 232 — #1067 웨이파인더 노드 지시문에 「검색 0건은 실패가 아니다」 누락

## 무엇이 깨졌나

#1062(P5) 2차 실발주(2026-11-28 23:11)에서 `.2` 노드 워커(#1064)의 codex 가 착수 전 지침 확인 중
`rg -n 'wayfinder|handoff|1064' …/MEMORY.md` 일치 없음(rc 1)을 AGENTS.md 「rc≠0 이면 중단·보고」로 읽고
`wayfinder_node_start` 전에 멈췄다(서버 장부 `state=rework` · `started_at=null`).

## 원인

#783(2026-10-10)이 같은 증상(`.43` 검색 0건 BLOCKED)을 막으려고 일반 파견 지시문에 사실 문장
`SELF_REPO_NOTE`(「… A search that finds no matches is not a failure.」)를 AXCluster 마운트일 때 붙였다
(`runner.worker_command` · 세션1 `instruction`). #1039 가 새로 만든 노드 지시문 경로 두 곳은 그 문장을 붙이지 않았다.

- Linux `master/work/runner.py` `run_node_ticket` — `NODE_TICKET_INSTRUCTION` 만
- Windows `client/runtime/session1_conductor.py` `build_argv` 노드 분기 — job.json `self_repo` 가 실려 와도 무시

## 재현 (LLM 0, `AX_PROJECTS_ROOT=/home/sim/ax-cluster`)

    self_repo_mounted: True
    linux node instr has note: False
    windows node argv has note: False
    windows general argv has note: True

## 변경

- `runner.run_node_ticket` — `self_repo_mounted()` 면 지시문 끝에 `" " + SELF_REPO_NOTE`
- `session1_conductor.build_argv` — 노드 분기도 `self_repo` 면 같은 문장
- 문장은 명령형이 아닌 사실 그대로(리포트 60 — 자동 경로 명령형은 주입으로 거부된다)

## 검사

- `master/test_runner.py` `test_node_ticket_self_repo_note`(6검사): Linux 실제 SSH 명령·Windows argv 에
  마운트일 때만 문장, 일반 파견 불변. A/B — 수정 전 470/472(노드 두 경로 실패) → 수정 후 472/472
- `test_wayfinder` 268/268 · 공식 통합 Ran 223 OK(실패 0)

## 비범위

워커가 보고한 지침 출력 잘림·한글 깨짐 — 원인 미판정, 재발 시 별건.

## 남은 것

배달(`.2` 세션1 런처 사본) 뒤 #1062 3차 재발주에서 실물 확인.

최종 결과는 Redmine #1067 마감 노트.
