# 302 — #272 Public/Private 갈린 짝을 한 문서로 · 문서↔소스 대응 단일화

일감: [#272](http://192.168.0.57:8080/issues/272) · 작업 트리 `.ax-issues/272` (`issue/272`, 시작 `38bd5cb`) · 2026-12-11

## 무엇을 바꿨나

- 그룹 키: `md.group_key` — `부모/stem` 에서 `Public`·`Private` 단계만 뺀다(모듈 이름은 남김).
  `synth.group` 이 이것을 쓰고, `complete_group` 은 `Public`↔`Private` 맞은편 짝도 디스크에서 채운다.
- 문서 머리말 `sources`: 합성기가 그룹 파일 목록을 JSON 배열 한 줄로 적는다(`md.set_sources`·`stamp`·`finalize`).
  `content_hash` 에는 들어가지 않는다. 읽기는 `md.read_sources` — 칸이 없으면 `None`(대응 불명).
- 문서↔소스 대응 8곳을 한 규칙으로: `ontology/stale.py`(sources 불일치면 -1) · `context_audit.py`
  (`source_state` present/missing/unknown, unknown 은 `unmapped` 목록) · `health_check.related`(sources 로만) ·
  `issue_classifier.doc_text_for_source`(이름 rglob 제거) · `plan_generator`(방향 코멘트·도메인 매칭) ·
  `events/consumer.py`(본체 경유) · `context_synth/__main__.py one`.
- 처분 모듈 `master/context_synth/regroup.py`: 드라이런(기본, 쓰기 0·LLM 0) · `--apply`(sources 기입·이동·도메인 참조) ·
  `--regen`(두 반쪽 코멘트를 씨앗으로 모아 재합성, 성공 시 반쪽 삭제) · `--verify`. **모두 마운트된 프로젝트만**.

## 사람 결정 (인터뷰·decision 노트)

- 분류 기존 기능 수정 · 「합치되 실제 경로를 기입」 · sources 없는 문서는 짐작하지 않는다(오탐 대신 미발견).
- 처분(C5)·실합성(C6)은 마감 뒤 — 운영 색인기가 옛 규칙으로 반쪽을 되살리지 않도록 새 코드 배포 뒤.
- 검사 실패 `stop` 판정 2회: test_context_audit·test_health_check 픽스처를 새 규칙으로(1) · test_onboard 라이브는 처분 전 예상 상태로 C5 조건에 이관(1).
- regroup 드라이런도 마운트 필수(예외 없음) · `__main__.py` one 을 이번 범위에 넣음.

## 실측

- ModularStage(비마운트 참고 — 이후 마운트 필수로 바꿈): 그룹 909 → 859 · sources 기입 704 · 이동 105 · 합칠 짝 50(반쪽 100) · 충돌 0 · 도메인 6문서 15참조.
- AXCluster 드라이런: sources 기입 577 · 이동 0.
- 검사: test_context_synth 317·0 · test_context_audit 39/39 · test_health_check 44 OK · sweep 270파일 14075/14077 · unittest 812/812 —
  실패 1파일 test_onboard 라이브 2칸(새 키 기준 155그룹 처분 전, main 코드로는 80/80).

## 함정 · 남은 것

- [주의] `stop` 판정이 미커밋 변경 파일(context_audit.py·health_check.py)도 「변경 밖」으로 셌다 — 인계서 미등록 후보와 같은 결함.
- [주의] C5 순서: 마운트 전환 직후 색인기 fill 이 regroup 보다 먼저 155그룹을 새로 합성하면 이동분 105가 상용 재합성·충돌이 된다 —
  전환 직후 `--apply` 를 바로 돌릴지, 색인기 타이머를 멈출지 C5 착수 때 정한다.
- C5: context tar 백업 → 전환 → 드라이런 → `--apply` → `--regen`(상용 50회) → `--verify` 0 + test_onboard 라이브 80/80. C6: ModularStageEditor 짝 하나 실합성.
- 비범위로 둔 것: `search_usefulness.py`(.py 전용) · `plan_generator._read_source_snippet` 의 repo 이름 rglob(소스 찾기, 문서 대응 아님).

최종 결과는 Redmine 마감 노트.
