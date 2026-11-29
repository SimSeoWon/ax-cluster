# 일감 생명주기

## 레인

| 키 | 제목 | 설명 |
| --- | --- | --- |
| person | 사람 | 일감을 고르고 답·동의·승인을 준다 |
| conductor | 지휘 세션 | Claude 또는 Codex가 묻고 구현한다 |
| redmine | Redmine | 일감 본문에 스펙·플랜·노트가 쌓인다 |
| git | Git·서버 | 작업 트리·main 반영·재기동·배달 |

## 단계

| 키 | 레인 | 유형 | 제목 | 요약 | 입력 | 출력 |
| --- | --- | --- | --- | --- | --- | --- |
| request | person | human | 일감 지시 | 사람이 진행할 일감 번호를 고른다 | Redmine 일감 번호 | 착수 지시 |
| interview | conductor | human | 착수 전 인터뷰 | 분류를 정하고 단계마다 결과를 보여 사람의 답을 받는다. 질문은 답보다 먼저 장부에 등록한다 | 분류 {{ISSUE_CATEGORIES}} | 단계 노트 {{INTERVIEW_STEPS}} |
| spec | redmine | system | 확정 스펙 기록 | 문제·분류·관측·범위·완료 조건·열린 결정 여섯 항목을 일감 본문에 쓴다 | 인터뷰 결과와 사람의 승인 | 본문 스펙 영역 |
| plan | person | human | 플랜 동의 | 태스크·개발 완료 체크리스트·자율성을 보고 동의한다 | 플랜 제안 노트 | 본문 플랜 영역 |
| start | git | system | 일감 시작 | 깨끗한 main에서 일감 브랜치 작업 트리를 만들고 잠금과 시작 리비전을 남긴다 | 플랜이 등록된 일감 | 작업 트리와 활성 잠금 |
| work | conductor | commercial | 태스크 구현 | 작업중 태스크를 7단계 표 중 해당하는 단계로 진행한다 | 7단계 {{PLAN_STEPS}} | 커밋과 검사 결과 |
| mark | redmine | system | 진행 마킹 | 태스크 상태를 옮긴다. 완료는 근거, 차단은 사유가 있어야 하고 실패는 장부에 남는다 | 태스크 상태 {{TASK_STATES}} | 갱신된 플랜 영역과 노트 |
| checklist | conductor | system | 체크리스트 충족 | 개발 완료 항목마다 근거를 적거나 사람 동의로 제외한다 | 개발 완료 체크리스트 | 미확인 0 |
| finish | git | system | 마감 | main에 fast-forward로 반영하고 리뷰 큐에 올린 뒤 일감을 완료로 닫는다 | 사람의 마감 승인 | main 반영과 완료된 일감 |
| wrapup | git | system | 마무리 | 도는 서비스 코드가 낡았으면 재기동하고 인수인계서 커밋 뒤 워커에 배달한다 | 마감 추적 기록 | 재기동·배달 결과 노트 |
| review | redmine | commercial | 커밋 리뷰 노트 | 커밋마다 리뷰가 끝나면 같은 일감에 노트로 남는다 | 마감한 커밋 범위 | 해시별·종합 리뷰 노트 |

## 연결

| 출발 | 도착 | 설명 |
| --- | --- | --- |
| request | interview | 시작 판정 · 인터뷰 필요 |
| interview | spec | 사람 답 · 신규 기능이면 웨이파인더 질문 |
| spec | plan | 플랜 제안 |
| plan | start | 동의 원문 · 사람 게이트 |
| start | work | 작업 트리에서 |
| work | mark | 근거와 함께 |
| mark | work | 다음 태스크 |
| mark | checklist | 태스크 모두 완료 |
| checklist | finish | 마감 승인 · 사람 게이트 |
| finish | wrapup | 운영 main 반영 |
| finish | review | 리뷰 큐 |
