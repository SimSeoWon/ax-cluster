# 319 — task_queue 서버 라우트 분리 기반 (#1220)

## 범위와 승인

- 웨이파인더 Root [#1217](http://192.168.0.57:8080/issues/1217)의 첫 작업 노드. 리포트 317의 D3·D4·D6·F1·F2와 리포트 318의 현재 상태 판정에 따른다.
- H5 대응은 이번 노드에 한해 국소 개선으로 확정했다. 사용자는 플랜에 「응」, 단독 진행 선택에 「1」로 답했다.
- `issue_start_tool` 응답은 `ok: true`, `repo: /home/sim/ax-cluster/.ax-issues/1220`, `branch: issue/1220`, `start_rev: c3432503b78c79d7d861608bdb6f9606c89b6f08`, `lock: acquired`였다.
- 세션 기록은 `~/.codex/sessions/2026/12/12/rollout-2026-12-12T23-48-22-01a26ab9-f99f-7423-85b9-c78d28db45c1.jsonl`이다.

## 구현과 근거

| 태스크 | 결과 |
|---|---|
| T1 계약 기준선 | `test_tagging.py`의 실물 FastAPI 앱에서 라우트 90개의 경로·메서드 스냅샷을 고정했다. SHA-256 `71905720fbea89c2173d5830a53571e130e98fa99b632bbc61044409b7befd2a`. 대표 GET 9개와 리포트 317의 미검사 10개에 해당하는 요청을 확인했다. 두 목록에는 일부 중복이 있다. 서버 변경 전 새 검사 18/18, 파일 전체 333/333, rc 0. |
| T2 서버 기반 | `gates.py`의 `ServerContext(root, idx)`로 헬퍼 13개를 이동했다. `_mount_gate`가 요청별 `(거절 응답, 유효 프로젝트)`를 반환하고, 태그 생략·필수 태그 누락·다른 마운트 거절을 검사한다. 라우트 선언, 인증 미들웨어, 서버 진입점은 기존 계약을 따른다. |
| T3 동작 검사 | 워커 모드 PATCH의 성공·거절, Redmine 노트의 실패·후속 경고·성공, PATCH 반려의 기록 호출과 디스크에 남는 `history_round`를 실제 앱 요청으로 확인한다. |

기존 `_mount_gate.last` 경합은 재현하지 않았다. 요청별 결과가 후속 호출에서 바뀌지 않는 동작을 확인했다. 도메인별 라우트 이동과 CLI 공통화는 #1217의 후속 작업이다.

## 검사

- T1의 첫 관측은 잘못 지정한 `master.projects.paths` import 때문에 rc 1이었다. 실제 소비자는 `master.context_search.paths`다. 기본 샌드박스에서 HTTP 검사가 응답 대기 중 시간 초과(rc 124)했고, 샌드박스 밖에서 같은 계약 검사가 18/18 rc 0으로 끝났다.
- T2의 첫 `test_tagging.py` 실행은 335/336, rc 1였다. 실패 원문은 「일감 대행은 _tq_log 한 줄을 남긴다」였다. 로그 관찰 위치를 `gates.py`로 바꾼 뒤 336/336 rc 0으로 실패 장부를 닫았다. `test_mount_gate.py` 51/51 rc 0.
- T3의 `test_work_mode_patch.py` 20/20, `test_redmine_completion_gate.py` 50/50, `test_history_terminal.py` 29/29, 모두 rc 0.
- `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m master.sweep` · rc 0 · 272파일 · 14452/14452 · unittest 824/824 · 실패 파일 0 · 61.8초.
- `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v` · rc 0 · 271건 · 실패 0 · 병렬 실행 41.3초.

최종 결과는 Redmine 마감 노트.
