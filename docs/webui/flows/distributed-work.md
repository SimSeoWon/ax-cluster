# 분산 작업 파이프라인

## 레인

| 키 | 제목 | 설명 |
| --- | --- | --- |
| requester | 요청자 | 작업을 요청하고 결과를 검수한다 |
| master | 마스터 | 검색·큐·파견을 맡는다 |
| worker | 워커 | 배정된 조각을 구현한다 |

## 단계

| 키 | 레인 | 유형 | 제목 | 요약 | 입력 | 출력 |
| --- | --- | --- | --- | --- | --- | --- |
| request | requester | human | 요청 | 원하는 동작과 범위를 설명한다 | 사용자 요구 | 작업 요청 |
| context | master | system | 컨텍스트 검색 | 색인된 문서와 온톨로지를 찾는다 | 작업 요청과 검색어 | 관련 문서·온톨로지·선언부 |
| skeleton | requester | human | 분산 판단·골조 | 나눌 범위를 정하고 골조를 작성한다 | 관련 문서와 구현 계획 | 틀과 DOC·PSEUDO 지시가 담긴 골조 커밋 |
| register | master | system | 분산 작업 등록 | 큐와 Redmine에 작업을 기록한다 | 분산 작업 등록 요청 | 큐에 등재된 작업과 Redmine 일감 |
| dispatch | master | system | 조각 분해·파견 | 원격 골조를 확인해 조각별 브랜치를 만들고 병렬 배정한다 | 큐에 등록된 작업과 원격 골조 브랜치 | 조각 지시와 작업 브랜치 |
| implement | worker | system | 구현·커밋 | 배정된 조각을 구현하고 결과를 제출한다 | 조각 지시와 작업 브랜치 | 구현 커밋과 조각 검증 결과 |
| notify | master | system | 완료 공지 | 마스터 타이머가 종결된 라운드를 확인하고, 준비 대상이면 격리된 작업 트리에서 조각을 머지해 프로젝트 유형에 맞는 통합 검사를 한다. 요청자 세션의 읽기 전용 대기가 준비 결과나 조각의 막힘을 알린다 | 이번 라운드의 큐 상태와 조각 결과 | 통합 검사 결과와 사용자 판단 대기 상태 또는 중단·오류·막힘·시간 초과 결과 |
| integrate | requester | human | 통합·전진 | 이번 라운드의 통합본과 검사 결과를 검수한다. 검사 통과와 사용자 승인이 있어야 원격 작업 브랜치를 전진시킨다. 골조 재작업이 필요하면 통합본을 바탕으로 수정과 다음 골조 준비 여부를 판단한다 | 격리된 작업 트리의 통합본과 통합 검사 결과 | 전진한 작업 브랜치 또는 다음 라운드 결정 |
| finalize | requester | human | 마감 | 사용자 승인 후 원격 main에 반영하고 큐를 갱신한다. 정리 조건을 충족한 브랜치를 정리하고 Redmine 일감을 닫는다 | 전진한 작업 브랜치와 사용자 승인 | main 반영, 큐 갱신, 브랜치 정리 결과와 Redmine 마감 |

## 연결

| 출발 | 도착 | 설명 |
| --- | --- | --- |
| request | context | MCP 컨텍스트 검색 |
| context | skeleton | 검색 응답 |
| skeleton | register | 분산 작업 등록 요청 |
| register | dispatch | 큐 등재 후 골조 push 신호 |
| dispatch | implement | SSH 파견 |
| implement | notify | Git push와 결과 제출 |
| notify | integrate | 요청자 세션의 읽기 전용 대기가 통합 준비 결과를 전달 |
| integrate | finalize | 검수와 마감 승인 |
| integrate | register | 개선요청 · 라운드 +1 |
