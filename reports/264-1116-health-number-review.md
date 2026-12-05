# #1116 코드 건강도 H 번호와 진위 검토

일감 [#1116](http://192.168.0.57:8080/issues/1116) · 2026-12-05 · Claude, Codex

## 사용자 지시와 작업 범위

- Claude 세션의 사용량 한도 중단을 확인한 뒤 사용자가 「재개하자」고 지시했다. T1의 두 미커밋 파일을 이어받았다.
- MCP 도구 수 검사를 갱신할 때 사용자는 결정 `3082f54f946f`의 「1」로 `master/test_mcp_servers.py` 편집을 승인했다.
- 사용자 원문은 「의심 - 확정 - 수정 등의 상태도 추가하고, 의심에서 사용자가 진짜인지 체크해보라고 했을때 사이드 이펙트등을 고려해 심각도를 판단해 추가로 기입하자」다.
  T4에 검토 결론, 심각도, 현재 영향, 수정 부작용, 파일·줄 근거, 검토 리비전을 추가했다. 플랜 질문 `27ad27b829e1`의 「1」로 이 범위를 승인하고 `models.py` 별도 건강도 검사를 생략했다.

## 작업 위치

`issue_start_tool(1116)`은 `ok: true`, `already: true`, `lock: "already"`,
`repo: "/home/sim/ax-cluster/.ax-issues/1116"`, `checkout: "/home/sim/ax-cluster"`,
`branch: "issue/1116"`, `start_rev: "cb559caa19ccacff72cdf55ee3bb89034f8d479d"`를 반환했다.
작성 계열은 `["claude", "codex"]`다. 운영 체크아웃 조회에서 `main...origin/main`과 깨끗한 작업 트리를 확인했다.
구현·운영 문서 커밋은 `8568369f28abbd6f0ef0b8b61a1c0804301f4458`이다.

## 구현과 판단

- 기존 진단 이력에서 클래스별 최초 의심 순서로 H 번호를 부여한다. 같은 파일의 다른 클래스와 파일 전체 의심은 번호를 각각 받는다.
- 사용자 상태는 의심·확정·오판·수정 완료다. 확정은 착수 전 알림에 나오고, 오판은 대상 코드가 바뀔 때까지 목록에서 빠진다.
- 웹에서는 번호와 복사 버튼, 상태, 저장된 진위 검토를 확인한다. 진위 검토를 요청받은 스킬은 현재 커밋의 코드와 호출처를 읽고 영향과 부작용을 기록한다.
  근거가 있는 의심은 높음·중간·낮음으로 평가하고, 근거 없음 또는 판단 보류에는 심각도를 비운다.
  검토 리비전이 현재 HEAD와 달라지면 웹과 번호 조회에 표시한다. 확정·오판은 사용자가 별도로 정한다.
- 마스터는 `health_get_tool`, `health_set_state_tool`, `health_record_review_tool`을 쓴다.
  `.33`은 요청자 토큰과 프로젝트 태그로 기존 `/fixes` 표면을 쓰고, `prepare H12`가 현재 확정 여부를 조회한다.
  진단과 검토는 트윈 `diagnostics.db`에 기록한다.

## 검사와 관측

검사 cwd는 `/home/sim/ax-cluster/.ax-issues/1116`이며 공통으로
`AX_PROJECTS_ROOT=/home/sim/ax-cluster`, 해석기 `/home/sim/ax-cluster/.venv/bin/python -B`를 사용했다.

| 명령의 모듈 인자 | 종료 코드와 관측 |
|---|---|
| `-m master.test_health_check` | rc0 · 29건 |
| `-m master.test_health_page` | rc0 · 5건 |
| `-m master.test_mcp_servers` | 샌드박스 밖 rc0 · 101건 · 마스터 MCP 도구 73개 |
| `-m master.test_fixes_surface` | 샌드박스 밖 rc0 · 166/166 · 요청자 검토·조회·확정, 워커 403·무토큰 401, 미확정 수정 준비 거절과 브랜치 미생성 |
| `-m master.sweep` | 샌드박스 밖 rc0 · 262파일 · 13671/13671 · unittest 727/727 · 실패 파일 0 · 37.7초 |
| `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` | 샌드박스 밖 rc0 · 236건 OK · 35.298초 |
| `-m master.test_reports_page` | 리포트 작성 뒤 rc0 · 16건 |
| `git diff --check` | rc0 |

정적 검사 `master.work.pystatic.run_static(".", "cb559caa19ccacff72cdf55ee3bb89034f8d479d", <변경 파일 목록>)`는
rc0이다. pyflakes 12파일 차단 0·노트 3, import 8모듈 차단·환경 오류 0, mypy 12파일 차단 0·노트 62였다.

Claude의 직전 검사는 `Ran 28 tests`, `FAILED (failures=1, errors=1)`이었다. 기존 착수 전 문구와 기존 지적 ID/오판 경로의 호환을 복구한 뒤 28건을 통과해 실패 장부를 닫았다.
MCP 기존 70개 기대값과 실제 72개의 불일치를 수정했으며, 추가 검토 도구 반영 후 73개를 검사했다.
기본 샌드박스의 MCP 검사는 Starlette `TestClient`와 AnyIO 스레드 대기에서 rc124였고, 같은 검사가 샌드박스 밖에서 통과했다.

첫 전수 검사는 rc1이었다. `master/test_tagging.py`의 「태그 없는 모델은 명시된 OPEN 표면에 한한다」가
중첩 값 `HealthReviewReq`를 독립 요청으로 분류했다. `HealthReviewPayload`로 바로잡고, 같은 전수와 공식 통합을
`sh /tmp/ax-1116-checks.sh`로 재실행해 통과했다. `master/test_nowork.py`와 `master/test_rounds.py`는 수치 형식을
집계하지 못했으나 종료 코드는 0이었다.

실제 ModularStage `.33`의 H 번호 읽기·대조는 배포 뒤 확인한다. 그 검증에서는 상태를 바꾸지 않는다.

세션 파일 `~/.codex/sessions/2026/12/05/rollout-2026-12-05T12-15-18-01a24432-ef5b-7261-8b4c-bd5d05704b2b.jsonl`.

최종 결과는 Redmine 마감 노트
