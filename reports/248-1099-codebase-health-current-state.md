# #1099 현행 코드베이스 진단 경로 검증

기준 리비전 `b3eb663aa83a122bf8427a7807f8a33238251bac`. Root #1097의 P2 프리필이다. `issue_start_tool`은 `repo=/home/sim/ax-cluster/.ax-issues/1099`, `lock=acquired`를 반환했다. 사용자 승인 범위는 현행 소스·설정·기록의 읽기 대조와 판정 기록이며, 커밋 부재로 마감이 거절된 뒤 사용자가 짧은 리포트 커밋과 마감에 「응」으로 동의했다.

| 요구 | 판정 | 직접 근거 |
|---|---|---|
| 작업 전 저장 진단 경량 조회 | 틀림 | `master/projects/mcp_server.py:1188,1626`에서 착수 경로를 따라가면 `master/plan_start.py:143` 및 `master/issue_flow.py:287`에서 스펙·플랜·잠금을 판정한다. 건강도 저장 결과를 조회하는 연결이 없다. |
| 기록이 없을 때 검사 여부 질문 | 틀림 | 동일한 착수 분기에 건강도 기록 부재 확인과 검사 동의 질문이 연결돼 있지 않다. |
| 주말 변경 영역 검사 | 틀림 | `master/systemd/ax-batch.service:21`에서 `master.batch.run run`을 실행한다. `master/batch/run.py`의 `BATCHES`에는 건강도 검사가 없고, 기존 주간 플랜의 입력은 리뷰 파일이다. |
| 수동 변경 영역 검사 | 틀림 | `master/batch/run.py:337`의 수동 `run`과 `--force`는 같은 배치 목록을 소비한다. |
| 진단 기록 생성·갱신과 보관 | 모름 | 확인한 표준 경로에서 해당 생산자와 조회 연결을 찾지 못했다. 별도 기록의 존재와 정본 위치는 미확인이다. |
| 문제 확인 뒤 세 전략 선택 | 틀림 | `master/issue_flow.py:287`의 착수 관문에서 진단 결과, 전략 선택, 플랜으로의 인계가 연결되지 않는다. |

판정표 6개 행에 RAG 요청 `24f772983a054b0ab5d562c6dff412a4`와 위 소스 근거를 기록했다. Redmine 되읽기에서 판정표 원문 일치, 행 6개를 확인했다. `systemctl show ax-batch.timer -p ActiveState -p Unit -p LastTriggerUSec` rc 0, `active`, 직전 활성 2026-12-02 23:41:29 KST. `systemctl show ax-batch.service -p ExecMainStatus -p Result -p ExecStart` rc 0, 직전 실행 `Result=success`, `ExecMainStatus=0`. 이 검증에서는 운영 배치를 새로 실행하지 않았다.

첫 마감 미리보기는 체크리스트 2/2 및 판정표(맞음 0·틀림 5·모름 1)를 통과했고 `step=span`, `why=issue/1099 에 main 이후 커밋이 없다 — 마칠 것이 없다`에서 멈췄다. 판정의 적용 범위는 확인한 현행 AX 표준 진입점과 소비자다.

최종 결과는 Redmine 마감 노트.
