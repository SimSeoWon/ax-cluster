# 분산 작업 검증 게이트

## 레인

| 키 | 제목 | 설명 |
| --- | --- | --- |
| requester | 요청자 | 골조를 올리고 라운드가 끝나면 통합 검사를 한 번 돌린다 |
| worker | 워커 | 배정된 조각의 본문을 쓰고 자기 조각 브랜치에 커밋한다 |
| master | 마스터 | 조각마다 되읽은 본문을 판정하고 실패 갈래를 나눈다 |
| person | 사람 | 통합 검사 근거를 보고 전진과 마감을 승인한다 |

## 단계

| 키 | 레인 | 유형 | 제목 | 요약 | 입력 | 출력 |
| --- | --- | --- | --- | --- | --- | --- |
| skeleton | requester | system | 골조 게이트 | 등재 뒤 골조를 커밋하고 push 전에 요청자가 컴파일 계약을 본다. code 골조는 마스터가 파견 전에 한 번 더 본다. 막히면 파견되지 않는다 | 골조 커밋 · unreal {{GATE_SKELETON_UNREAL}} · code {{GATE_SKELETON_CODE}} | push 된 골조와 조각 파견 |
| write | worker | commercial | 본문 작성 | 지휘자가 골조의 PSEUDO 지시를 코드로 바꾼다. 워커는 빌드를 돌리지 않는다 | 조각 브랜치와 골조 지시 | 디스크에 쓴 본문 |
| layer1 | master | system | 층1 결정적 검사 | 마스터가 디스크에서 되읽은 본문을 본다. 동결 인터페이스 변경·PSEUDO 잔재·피드백 블록·코드 펜스 잔재·정의 안 된 이름이 있으면 커밋하지 않는다 | 되읽은 본문과 골조 기준선 | 통과 또는 위반 목록 |
| layer2 | master | commercial | 층2 선언 대조 | 상용 모델이 선언부를 근거로 지어낸 멤버·호출을 찾는다. 판정을 못 받으면 승인이 아니다 | 본문과 선언부 · 체인 {{GATE_LAYER2_CHAIN}} | 승인 또는 지적 |
| commit | worker | system | 조각 커밋 | 두 층을 통과한 본문만 자기 조각 브랜치에 커밋하고 push 한다 | 통과한 본문 | 조각 커밋 |
| triage | master | system | 실패 갈래 | 코드 실패는 피드백을 실어 다시 보낸다(최대 {{GATE_MAX_ATTEMPTS}}회, 넘으면 거절). 환경·인증 실패는 첫 번에 멈추고, 한도 소진은 조각을 죽이지 않고 다른 워커로 넘긴다 | 층1·층2 사유와 지휘자 출력 | 재시도 · 거절 · 멈춤 · 넘김 |
| unreal | requester | system | unreal 통합 빌드 | 라운드 조각을 격리 트리에 모아 요청자 PC 에서 UE5 빌드를 한 번 돌린다. 판정 줄이 없으면 실패다 | 머지한 검사 트리 | 빌드 판정 |
| code | requester | system | code 통합 검사 | 공식 통합 검사 · 바뀐 파일의 회귀 검사 · 정적 검사(pyflakes {{GATE_FLAKES}} · import · mypy {{GATE_MYPY}})가 모두 통과해야 한다. 못 돌린 것도 실패다 | 머지한 검사 트리 | 세 판정과 실패 원문 |
| advance | person | human | ⑦ 전진 판단 | 통합 검사 근거를 보고 버그냐 구조 수정이냐 답한다. 승인해야 작업 브랜치가 한 칸 전진한다 | 통합 검사 근거 | 전진한 작업 브랜치 또는 개선요청 |
| finalize | person | human | 마감 | 작업 전체가 끝났을 때만 main 에 머지하고 일감을 닫는다 | 전진한 작업 브랜치와 마감 승인 | main 반영 |

## 연결

| 출발 | 도착 | 설명 |
| --- | --- | --- |
| skeleton | write | push · 파견 |
| write | layer1 | 되읽기 |
| layer1 | layer2 | 통과 |
| layer1 | triage | 위반 |
| layer2 | commit | 승인 |
| layer2 | triage | 차단 |
| triage | write | 재시도 · 피드백 |
| commit | unreal | 라운드 끝 · unreal |
| commit | code | 라운드 끝 · code |
| unreal | advance | 근거 |
| code | advance | 근거 |
| advance | finalize | 마감 승인 · 사람 게이트 |
| advance | skeleton | 개선요청 · 라운드 +1 |
