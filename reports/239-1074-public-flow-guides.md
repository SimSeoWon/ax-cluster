# 239 — #1074 공개 가이드 공통 렌더링

## 범위와 승인

#962 웨이파인더의 첫 노드 P1. 사용자는 「단독으로 진행해줘」로 마스터 수행을 정했고, 플랜 등록과 구현 시작 질문에 「응 진행해!」라고 답했다. 「작업이 완료된 후 결과를 보고 불편하거나 미흡한 내용이 있으면 추가 개선을 진행하면 될듯해」에 따라 기존 두 페이지에서 결과를 확인할 수 있게 한다. 온보딩 허브, 다른 기능 플로우, 실제 ax-docsync 문서 레지스트리 연동은 #962 후속 범위다.

- `issue_start_tool(1074)` 응답 `ok=true`, `repo="/home/sim/ax-cluster/.ax-issues/1074"`, `checkout="/home/sim/ax-cluster"`, `branch="issue/1074"`, `start_rev="ae806e542724d77d070a28d0ef4da7a2be34e828"`, `lock="acquired"`, 작성 계열 `codex`.
- 세션 `~/.codex/sessions/2026/11/29/rollout-2026-11-29T18-29-15-01a226a3-245a-76c0-a953-a3bb2a53ebbc.jsonl`.

## 변경

- T1 `132dc3f` — 공개용 Markdown 레인·단계·연결을 공통 SVG와 HTML 상세에 렌더링. 섹션·참조 검증, 실제 코드 상수 허용 목록, 공개 콘텐츠 검사, HTML 이스케이프 적용. 단계 링크와 상세는 브라우저의 기본 링크 동작으로 열린다.
- T2 `38a3336` — 기존 두 URL의 플로우차트 데이터를 `docs/webui/flows`로 이전. 분산 작업의 개선요청 고리와 커밋의 색인·리뷰 큐 갈래를 표현한다. 기존 경로 별칭과 페이지의 상호 링크를 유지했다.
- T3 — 두 공개 경로와 기존 별칭의 실제 ASGI 응답을 검사하고, 가이드 파싱·참조·상수·이스케이프 검사를 공식 통합에 등록했다. 이 리포트를 함께 커밋한다.

## 검증

아래 Python 명령은 일감 worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B`로 실행했다.

- `-m unittest -v master.test_webui_flow_guide master.test_webui_side_nav master.test_usage_nav` rc 0, 15/15.
- `master/test_commit_flow_page.py` rc 0, 43/43. `master/test_integration_coverage.py` rc 0, 2/2.
- `master.work.pystatic.run_static(".", "ae806e542724d77d070a28d0ef4da7a2be34e828", files)` rc 0. pyflakes와 mypy 각각 7파일, 임포트 5모듈, 차단 0, 기존 0, 노트·환경 오류 0.
- `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` rc 0, `Ran 226 tests in 38.037s`, `OK`, 실패 0. Gitea 그룹 경로를 포함하므로 샌드박스 해제 실행.
- 작업 트리의 두 렌더 결과를 Chrome에서 열었다. 두 화면 모두 SVG 노드 9개, 마우스 클릭 상세 열림, Tab 초점 이동·Enter 상세 열림을 확인했다. 첫 실행은 샌드박스의 Chrome Crashpad `setsockopt: Operation not permitted (1)`로 rc 1, 샌드박스 해제 재실행은 rc 0.
- `git diff --check` rc 0. 운영 URL 브라우저 확인과 배달은 마감 단계에서 확인한다.

최종 결과는 Redmine 마감 노트.
