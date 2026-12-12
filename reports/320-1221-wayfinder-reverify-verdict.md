# 320 — 웨이파인더 재검증 중 판정표 갱신 허용 (#1221)

## 관측과 승인

- 운영 `main` `a3b25754f172`에서 [#1217](http://192.168.0.57:8080/issues/1217) P1 등록으로 [#1219](http://192.168.0.57:8080/issues/1219)가 지도에서 재검증에 들어갔다. Redmine 일감은 완료 상태였고 `wayfinder_verdict_tool`은 `refused: true`, 「#1219 는 이미 완료다 — 마감된 판정표는 바꾸지 않는다」를 반환했다. 판정표 쓰기 0건, Frontier 0개, 지도·Redmine 대조 차이 0건이었다.
- 사용자는 버그 우선 수정을 지시하고 재검증 중 기존 판정표 갱신, 기존 구조 유지, 상세 검사 생략, 단독 진행을 각각 선택했다.
- `issue_start_tool`은 `ok: true`, `repo: /home/sim/ax-cluster/.ax-issues/1221`, `branch: issue/1221`, `start_rev: a3b25754f17245f3f813899410896a36467e335b`, `lock: acquired`를 반환했다.
- 세션은 `~/.codex/sessions/2026/12/12/rollout-2026-12-12T23-48-22-01a26ab9-f99f-7423-85b9-c78d28db45c1.jsonl`이다.

## 구현

- `master/wayfinder.py`의 `write_verdict`에서 지도 상태가 재검증인 바닥 쪽 프리필에 대해 완료 가드 예외를 허용한다. Redmine 완료 상태와 지도 재검증 상태는 갱신 중 보존한다.
- 기존 `mark_verified`로 재검증을 끝낸 뒤 판정표 갱신은 다시 거절된다. 기존 바닥 쪽·노드 종류·입력 형식 가드도 적용된다. MCP 안내에 재검증 예외를 반영했다.

## 검사

- 수정 전 `test_write_verdict_1174` 단독 실행 32/34, rc 1. 갱신과 형식 검사 모두 「#1002 는 이미 완료다 — 마감된 판정표는 바꾸지 않는다」로 거절됐다. 최초 회귀 초안에서 앞 테스트의 지속 실패 플래그를 해제하지 않아 마감 동기화도 실패했으며, 이를 해제한 뒤 정확한 실패 2건을 관측했다.
- 수정 후 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m master.sweep --only test_wayfinder` · 433/433 · 실패 파일 0 · rc 0. 판정표 갱신, Redmine 완료 및 지도 본문 보존, 재검증 완료 뒤 후속 노드 Frontier 전환, 이후 갱신 거절을 확인했다. 실패 장부를 rc 0으로 닫았다.
- `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m master.sweep` · 272파일 · 14461/14461 · unittest 824/824 · 실패 파일 0 · 61.6초 · rc 0.
- `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v` · 271건 · 실패 0 · 병렬 실행 40.8초 · rc 0.

최종 결과는 Redmine 마감 노트.
