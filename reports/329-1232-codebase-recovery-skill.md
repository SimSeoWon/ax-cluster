# 329 — 코드베이스 복구 스킬과 변경분 정적 검사 (#1232)

## 범위와 사용자 결정

- #1217 리포트 317~328의 설계·판정표·노드별 회귀·회고를 바탕으로 H 번호 조회에서 Root 마감 검증까지 연결했다.
- 사용자 「#1232번 작업 진행하자」, 플랜 확인에 「응 진행해」, 작업 방식 질문에 「1」(단독, 로컬 서브 에이전트).
- 상세 검사 실행 `hc-20261213-164329-010198`은 첫 회차 rc 1. agy는 `socket: operation not permitted`, Codex는 `Read-only file system (os error 30)`. 승인 뒤 같은 ID로 재시도해 rc 0, 검사 1·실패 0, agy 1회, H8 의심 0.6. 사용자는 「1」(기존 구조 유지)을 선택했다.
- `issue_start_tool` 응답 `ok: true`, `repo: /home/sim/ax-cluster/.ax-issues/1232`, `branch: issue/1232`, `start_rev: 0f997458f54956a584d7bd979ccfb53d3ac5421a`, `lock: acquired`.
- 세션 파일은 `rollout-2026-12-13T16-30-54-01a26e4f-d1c9-7832-87ab-7011e26508f0.jsonl`.

## 구현

- `screen-files AXCluster --rev REV --paths PATH ...`는 마운트된 소스 저장소에서 커밋을 해석하고 기존 `static_scores`를 호출한다. JSON에 전체 커밋, 규칙 버전, 검사한 파일별 징후와 미검사 사유를 싣는다. rc 0은 전부 검사, 1은 미검사 포함, 2는 호출 실패. 진단 장부를 쓰지 않는다.
- `ax-codebase-recovery`는 H 번호와 작업 요청으로 시작한다. 의심은 정밀 검증과 사용자 판정, 확정은 기존 복구 Root 조회 또는 새 웨이파인더 Root 제안으로 이어진다.
- 기존 지도 등록 절차에 따라 최초 목적지에 마감 검증 완료를 명시하고 선행 노드를 정한 뒤 검증 노드를 등록한다. Root 변경분에서 최종 파일 검사, 삭제·이름 변경 전 참조 확인, 원래·새 징후와 미확인 기록을 요구한다.
- 첫 편집은 패치 문맥 불일치로 적용 0건이었다. 멈춤 판정에서 T1 `resume`을 확인한 뒤 소스 줄바꿈을 반영해 적용했다.

## 검사와 관측

아래 명령은 일감 worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`와 `/home/sim/ax-cluster/.venv/bin/python -B`로 실행했다.

- `-m master.sweep --only test_health_check` rc 0, unittest 56/56. 새 검사에서 지정 리비전의 정확한 파일, 미검사 사유, 해석 불가 리비전, 장부 무기록을 확인했다.
- `-m master.sweep --only test_skill_conventions` rc 0, 56/56. skill-creator `quick_validate.py` rc 0, `Skill is valid!`.
- `-m master.health_check screen-files AXCluster --rev 0f997458f54956a584d7bd979ccfb53d3ac5421a --paths master/health_check.py` rc 0. 마운트된 소스 미러에서 `hc-static:1`, 검사 1파일, 징후 S1·S4·S5, 미검사 0파일.
- `health_get_tool`로 실제 H5 `accepted`, H7·H8 `open`을 읽어 분기 입력을 대조했다. 새 복구 Root를 만들거나 H 상태를 전이하는 실측은 이번 일감의 검증 범위에 포함하지 않았다.
- `-m master.sweep` rc 0, 272파일, 14469/14469, unittest 826/826, 실패 파일 0, 86.6초.
- `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` rc 0, 271건, 실패 0, 76.678초.

최종 결과는 Redmine 마감 노트.
