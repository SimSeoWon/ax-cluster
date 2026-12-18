---
name: ax-health
description: AX 마스터에서 마운트된 프로젝트의 코드베이스 건강도를 검사하고 H 번호의 기존 진단을 검토한다. "미션 시스템 코드베이스 상태 확인해", "건강도 검사해", "H12 검토해볼까", "/ax-health" 같은 발화에 발동. Claude·Codex 공용.
---

# ax-health — 코드베이스 건강도 즉시 검사

## 목차

- 개요
- 1. 대상 찾기 (모델 호출 없음)
- 2. 사용자에게 묻기
- 3. 검사와 보고
- 4. H 번호 검토
- 하지 않는 것

## 개요

정본: `~/ax-cluster/master/skills/ax-health/SKILL.md` · 명령 정본 `master/health_check.py` · `#1113`

엉망이 된 코드가 다른 에이전트의 컨텍스트를 오염시키는 것을 막는 검사다. 결함을 찾는 리뷰가 아니다.
작업 위치는 `/home/sim/ax-cluster` 다. 마운트된 프로젝트만 검사한다. 사용자가 말한 주제가 다른 프로젝트의 것이면
마운트를 바꿀지 먼저 묻는다.

## 1. 대상 찾기 (모델 호출 없음)

    AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -m master.health_check find <프로젝트> "<주제>"

주제가 없으면 인자를 비운다. 출력에 검사할 대상과 찾은 경로, 예상 호출 수, 이미 검사한 의심, 검사 명령이 나온다.

## 2. 사용자에게 묻기

- 대상 수, 예상 호출 수, 걸리는 시간(하나에 40초쯤)을 보이고 검사할지 묻는다.
- 주제와 상관없어 보이는 대상은 이유와 함께 「뺄 후보」로 보인다. 사용자가 정하기 전에는 빼지 않는다.
- 검사할 것이 0개면 이미 검사한 결과를 보이고 끝낸다.

## 3. 검사와 보고

주간 변경 파일의 **1차 정적 선별**을 요청받으면, 마운트가 AXCluster인지 확인하고 다음 명령을 실행한다.

    AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -m master.health_check screen AXCluster

범위를 고르라고 하면 같은 명령에 옵션 하나를 붙인다(`#1210`, 둘은 함께 쓰지 않는다).

    ... screen AXCluster --all                 운영 Python 전체 — 의심 상위 20개와 나머지 개수를 보인다
    ... screen AXCluster --class 이름 [이름 …]  그 클래스를 정의한 운영 Python 파일 — 정확한 이름 일치

못 찾은 클래스 이름이 있으면 rc 2 로 거절하고 기록하지 않는다 — 그 이름을 보이고 철자를 묻는다.
C++ 은 정적 선별 대상이 아니다.
LLM 호출 없이 결과를 저장한다. 코드 건강도 화면 `/health-check`에서 파일별 점수와 근거를 본다.
수동 선별 뒤에도 주말 배치의 대기 목록은 유지된다.

**상세 검사**

1. 동의를 받은 뒤 출력된 검사 명령을 실행한다. 뺀 대상은 `--paths` 에서 지운다. 10분이 넘을 것 같으면 백그라운드로 돌린다.
2. 중단되면 1절부터 다시 한다. 끝난 것은 기록에 남아 있어 남은 것만 나온다.
3. 결과를 심한 순서로 보인다. 0.6 이상은 「망가진 것으로 의심」이다. 확정은 사람만 한다.
4. 저장된 목록은 `ax-projects:health_suspects_tool(project)` 로 읽는다. 클래스별 H 번호는 `files[].findings[].label` 에 있다.

## 4. H 번호 검토

1. `ax-projects:health_get_tool(serial, project)`로 대상 파일·클래스·검사 이유와 `current_revision`을 읽는다.
   `project`를 비우면 마운트된 프로젝트다.
2. 그 리비전의 소스에서 지적을 확인하고, 호출처·공유 상태·테스트를 살펴 현재 영향 범위와 수정이 영향을 줄 동작을 적는다.
   실제로 문제가 생기는 조건과 소스에서 확인한 파일·줄을 남긴다. C++는 헤더와 구현을 함께 확인한다.
3. `ax-projects:health_record_review_tool(serial, revision, verdict, impact, side_effects, evidence, severity, project)`로
   검토 결과를 기록한다. `revision`은 읽은 커밋의 전체 해시다. `evidence`에 파일·줄과 관측 사실을 담는다.
   - 근거가 있으면 `supported`와 심각도를 기록한다. 핵심 동작이나 여러 호출 흐름에 실질적인 영향이 있으면 `high`,
     일부 공유 흐름에 영향이 있으면 `mid`, 영향이 국소적인 유지보수 문제라면 `low`를 쓴다.
   - 소스가 의심을 뒷받침하지 않으면 `unsupported`, 호출처나 동작을 확인하지 못했으면 `uncertain`으로 기록하고 심각도는 비운다.
   - 사용자에게 결론과 근거를 보여 주고 확정 또는 오판인지 이유와 함께 묻는다.
4. 사용자가 정한 뒤 `ax-projects:health_set_state_tool(serial, state, reason, user_answer, project)`로 기록한다.
   확정은 `accepted`, 오판은 `dismissed`, H 상태를 되돌릴 때는 `open` 이다. `user_answer` 에 사용자 답 원문을 넣는다.
   고친 뒤 재검사가 기준 미만이면(`health_check linked` 의 「고침 기록 제안」) 사용자에게 묻고 `applied` 에 고친
   `commit`·`branch` 를 함께 준다 — 확정한 H 만 된다(`#1284`).
   확정은 고칠 때까지 착수 전 알림에 나오고, 오판은 그 코드가 바뀔 때까지 목록에서 빠진다.

## 하지 않는 것

- 검사 결과를 보고 코드를 고치지 않는다. 고치는 일은 일감으로 한다.
- 사용자가 묻지 않은 전체 검사나 주말 검사 켜기를 하지 않는다.
