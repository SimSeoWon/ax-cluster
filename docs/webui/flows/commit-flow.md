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
| index | master | system | 변경 파일 식별 | 첫 부모 기준으로 변경을 읽는다 | push 이벤트와 커밋 | 변경 파일 목록과 합성 대상 |
| synthesize | master | commercial | 컨텍스트 합성 | {{SYNTH_MODEL}}로 클래스 설명을 합성한다 | 변경 파일과 관련 선언부 | 검증된 컨텍스트 Markdown. 대체 순서 {{SYNTH_CHAIN}}, 로컬 모델 {{LOCAL_MODEL}} |
| enqueue | master | system | 리뷰 큐 등재 | 커밋별 리뷰 항목을 만든다 | 커밋과 변경 범위. 컨텍스트 합성 완료를 기다리지 않는다 | 리뷰 큐 항목. 머지는 충돌 해소분이 있을 때만 리뷰 |
| draft | worker | local | 로컬 1차 초고 | {{DRAFT_MODEL}}로 중간 초고를 만든다 | 변경 범위와 리뷰 요청 | 번호가 없는 형식 자유 초고 |
| refine | master | commercial | 상용 2차 퇴고 | 작성 계열과 다른 상용 모델이 초고를 원본 diff·선언부와 대조한다. 기본은 Antigravity, 작성에 Antigravity 가 있으면 Codex 이며 인증이 만료됐을 때만 남은 후보로 넘긴다 | 원본 변경과 로컬 초고 | 표가 있는 최종 리뷰 |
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
