# 웨이파인더 지도와 사이클

## 레인

| 키 | 제목 | 설명 |
| --- | --- | --- |
| person | 사람 | 목적지를 정하고 동의·검수·마감을 판단한다 |
| master | 마스터 | 지도를 다시 계산하고 노드를 일감으로 만든다 |
| redmine | Redmine | Root 일감 본문의 지도와 노드 일감을 기록한다 |
| git | Git 서버 | Root 브랜치와 사이클 자식 브랜치에 커밋이 쌓인다 |

## 단계

| 키 | 레인 | 유형 | 제목 | 요약 | 입력 | 출력 |
| --- | --- | --- | --- | --- | --- | --- |
| goal | person | human | 목적지 정하기 | 끝났을 때 무엇이 되어 있나만 정한다. 가는 길은 몰라도 된다 | 사용자의 골 | 인터뷰로 확정한 목적지 |
| map | redmine | system | Root 지도 등록 | 사용자 동의 뒤 Root 본문에 목적지·첫 노드·안개를 적는다 | 목적지와 지금 집을 수 있는 첫 노드. 노드 타입은 {{WAYFINDER_NODE_TYPES}} | 지도 영역과 예정 노드 |
| frontier | master | system | Frontier 계산 | 선행이 끝난 노드를 지금 집을 수 있는 노드로 고른다 | 지도의 노드 표. 노드 상태는 {{WAYFINDER_NODE_STATES}} | 집을 수 있는 노드 목록 |
| claim | master | system | 노드 선점 | 예정 노드를 Root의 하위 일감으로 만들고 담당과 선행 관계를 적는다 | 고른 Frontier 노드 | 노드 일감과 선행 관계 |
| branch | git | system | 사이클 브랜치 | 서버가 지금 Root 끝에서 이번 사이클 자식 브랜치를 만든다 | Root 브랜치 {{WAYFINDER_ROOT_BRANCH}} | 자식 브랜치 {{WAYFINDER_CHILD_BRANCH}} |
| implement | git | system | 워커 구현·제출 | 워커가 자식 브랜치에 커밋·push하고 노드 티켓에 결과를 제출한다 | 노드 티켓과 자식 브랜치 | 구현 커밋과 제출 기록 |
| review | person | human | 검수·Root 머지 | 시험 머지와 공식 통합 검사를 보고 통과면 Root에 머지한다 | 자식 브랜치와 검사 결과 | Root 머지 또는 재작업 지적 |
| learn | person | human | 다음 모름 발견 | 끝난 노드 결과로 드러난 모르는 것을 새 노드로 제안하고 동의받아 붙인다 | 끝난 노드의 결과 | 새 예정 노드, 걷힌 안개, 재검증 표시 |
| cycle | person | human | 사이클 판정 | 이번 사이클 배정이 끝나면 다음 사이클과 마감 중에서 고른다 | 사이클 현황 | 다음 사이클 또는 마감 |
| close | redmine | system | 마감 | Root를 main에 반영하고 막는 노드와 안개가 없을 때 Root 일감을 닫는다 | 사용자 마감 동의 | main 반영과 완료된 Root |

## 연결

| 출발 | 도착 | 설명 |
| --- | --- | --- |
| goal | map | 인터뷰로 목적지 확정 · 사람 게이트 |
| map | frontier | 지도 다시 계산 |
| frontier | claim | 집을 노드 선택 |
| claim | branch | 분산 발주 |
| claim | learn | 단독 처리 · 보통 일감 흐름으로 구현·마감하면 지도가 자동 갱신 |
| branch | implement | SSH 파견 |
| implement | review | Git push와 결과 제출 |
| review | learn | 드러난 모름 |
| learn | frontier | 새 노드 등록 · 사람 게이트 |
| review | cycle | 이번 사이클 배정이 모두 끝남 |
| cycle | branch | 다음 사이클 · 재작업은 새 자식으로 |
| cycle | close | 마감 · 사람 게이트 |
