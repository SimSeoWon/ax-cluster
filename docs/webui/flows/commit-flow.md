# 커밋과 자동 리뷰

## 레인

| 키 | 제목 | 설명 |
| --- | --- | --- |
| requester | 요청자 | 변경을 올리고 리뷰를 검토한다 |
| master | 마스터 | 색인·리뷰 큐·게시를 맡는다 |
| worker | 추론 워커 | 로컬 모델을 실행한다 |

## 단계

| 키 | 레인 | 유형 | 제목 | 요약 | 입력 | 출력 |
| --- | --- | --- | --- | --- | --- | --- |
| push | requester | human | 커밋·push | 수정한 코드를 저장소에 올린다 | 변경 파일 | Gitea에 올라간 커밋 |
| index | master | system | 변경 파일 식별 | 일반 커밋은 첫 부모, 루트 커밋은 빈 트리와 비교한다. 머지는 모든 부모와 다른 파일을 찾는다 | push 이벤트와 커밋 | 변경 파일 목록과 합성 대상 |
| synthesize | master | commercial | 컨텍스트 합성 | 기본 모델 표기는 {{SYNTH_MODEL}}이며, 합성은 정책상 사용 가능한 후보를 정해진 순서로 시도한다 | 대상 커밋 시점의 소스와 관련 선언부 | 형식·사실 검증을 통과한 컨텍스트 Markdown. 시도 순서 {{SYNTH_CHAIN}}, 로컬 모델 {{LOCAL_MODEL}}. 로컬 모델 결과에는 재검증 필요 표시를 붙인다 |
| enqueue | master | system | 리뷰 큐 등재 | 커밋별 리뷰 항목을 만든다 | 커밋과 리뷰 대상 소스 변경 범위. 합성을 시도하거나 이미 합성된 그룹을 건너뛴 뒤 등재하며, 문서 생성 성공 여부는 등재 후 확인한다 | 리뷰 큐 항목. 머지는 결합 diff에 남은 충돌 해소분이나 머지 중 수정분만 리뷰하며, 깨끗한 머지의 결합 diff가 비면 리뷰를 생략한다 |
| draft | worker | local | 로컬 1차 초고 | {{DRAFT_MODEL}}로 중간 초고를 만든다 | 커밋 diff와 관련 선언부 | 번호가 없는 형식 자유 초고 |
| refine | master | commercial | 상용 2차 퇴고 | 작성 계열과 다른 상용 모델이 초고를 원본 diff·선언부와 대조한다. 기본은 Antigravity, 작성에 Antigravity 가 있으면 Codex 이며 인증이 만료됐을 때만 작성 계열을 제외한 남은 후보로 넘긴다. 대체 후보가 없으면 큐에서 인증 회복을 기다린다 | 자르지 않은 커밋 diff와 관련 선언부. 로컬 초고는 있으면 참고한다 | 표가 있는 최종 리뷰 |
| publish | master | system | 최종 리뷰 게시 | 최종 리뷰에 R번호를 붙인다 | 검증된 최종 리뷰 | R번호와 게시판 항목 |
| inspect | requester | human | 리뷰 검토 | 지적이 현재 main에도 맞는지 판단한다 | R번호와 해당 변경 사항 | 지적별 판단 |
| resolve | requester | human | 판정·적용 | 수정을 적용하거나 판정을 기록한다 | 지적별 판단 | 수정 적용, 이미 반영 또는 오탐 기각 |

## 연결

| 출발 | 도착 | 설명 |
| --- | --- | --- |
| push | index | Git SSH push → Gitea |
| index | synthesize | 색인 대상 파일 |
| index | enqueue | 커밋을 별도로 리뷰 큐에 등재 |
| enqueue | draft | 추론 브로커 |
| draft | refine | 초고 전달 |
| refine | publish | 최종 리뷰 |
| publish | inspect | 리뷰 게시판과 R번호 |
| inspect | resolve | 사용자 판정 |
