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
| skeleton | requester | human | 분산 판단·골조 | 나눌 범위를 정하고 골조를 올린다 | 관련 문서와 구현 계획 | 틀과 DOC·PSEUDO 지시가 담긴 골조 커밋 |
| register | master | system | 분산 작업 등록 | 큐와 Redmine에 작업을 기록한다 | 골조 커밋과 등록 요청 | 큐에 등재된 작업과 Redmine 일감 |
| dispatch | master | system | 조각 분해·파견 | 조각별 브랜치를 만들고 병렬 배정한다 | 큐 작업과 골조 | 조각 지시와 작업 브랜치 |
| implement | worker | system | 구현·커밋 | 배정된 조각을 구현하고 결과를 제출한다 | 조각 지시와 작업 브랜치 | 구현 커밋과 조각 검증 결과 |
| notify | master | system | 완료 공지 | 조각이 모두 끝나면 요청자에게 알린다 | 조각별 제출 결과 | 요청자에게 전달할 라운드 완료 공지 |
| integrate | requester | human | 통합·전진 | 머지하고 통합 검사한 뒤 전진을 판단한다 | 조각 커밋과 검증 결과 | 전진한 작업 브랜치 또는 다음 라운드 결정 |
| finalize | requester | human | 마감 | 결과를 main에 적용하고 일감을 닫는다 | 전진한 작업 브랜치와 사용자 승인 | main 반영과 Redmine 마감 |

## 연결

| 출발 | 도착 | 설명 |
| --- | --- | --- |
| request | context | MCP 컨텍스트 검색 |
| context | skeleton | 검색 응답 |
| skeleton | register | Git push와 작업 등록 |
| register | dispatch | 마스터 큐 |
| dispatch | implement | SSH 파견 |
| implement | notify | Git push와 결과 제출 |
| notify | integrate | 세션 훅이 완료 공지 수신 |
| integrate | finalize | 검수와 마감 승인 |
| integrate | register | 개선요청 · 라운드 +1 |
