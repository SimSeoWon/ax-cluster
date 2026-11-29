# 241 — #1078 플로우차트 단계 상세 팝업

## 승인과 범위

사용자가 「클릭하면 별도 팝업에 띄우는건 어때? 우측 끝부분이 낭비되는 것으로 보이는데」라고 제안했다. #962의 팝업 노드 P1을 선점해 #1078을 만들었고, 단독 구현 플랜에 「응」이라고 동의했다. 대상은 `/distributed-work`와 `/commit-flow`의 공통 렌더러, 테마, 관련 검사다.

- `issue_start_tool(1078)` 응답 `ok=true`, `repo="/home/sim/ax-cluster/.ax-issues/1078"`, `checkout="/home/sim/ax-cluster"`, `branch="issue/1078"`, `start_rev="e9252ab9462062ab5ae4ae05db18b8031287855b"`, `lock="acquired"`, 작성 계열 `codex`.
- 세션 `~/.codex/sessions/2026/11/29/rollout-2026-11-29T18-29-15-01a226a3-245a-76c0-a953-a3bb2a53ebbc.jsonl`.

## 변경

- T1 `7085707` — 오른쪽 열을 제거해 차트가 본문 폭을 사용한다. 단계 링크와 상세 문서 ID를 유지하고, 브라우저 기본 dialog에서 선택 단계의 역할·입력·출력을 보여준다. 닫기와 Esc 뒤 링크로 초점을 되돌린다. 낮은 화면에서 모달 내용을 스크롤해도 닫기 버튼에 접근할 수 있다. 기존 단계 조각 주소로 들어오면 같은 상세가 열린다.
- T2 — 외부 스크립트 없이 단일 인라인 스크립트, dialog 마크업, 기존 단계 링크, 공개 페이지 자원·민감정보와 별칭 회귀를 검사한다. 이 리포트를 함께 커밋한다.

## 검증

검사 위치는 #1078 작업 트리다. Python 명령 접두는 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B`.

- `-m unittest -v master.test_webui_flow_guide master.test_webui_side_nav` rc 0, 15/15. `master/test_commit_flow_page.py` rc 0, 45/45.
- `master.work.pystatic.run_static(".", "e9252ab9462062ab5ae4ae05db18b8031287855b", files)` rc 0. pyflakes·mypy 각 5파일, 임포트 2모듈, 차단·기존·확인 불가 0.
- `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` rc 0, `Ran 226 tests in 33.799s`, 실패 0. Gitea 그룹 전환을 포함하므로 샌드박스 해제 실행.
- 작업 트리의 실제 WebUI ASGI를 Chrome으로 확인했다. 양쪽 URL에서 전체 폭, 아홉 단계, 클릭·Tab/Enter, 모달 초점과 이름, 닫기·Esc, 선택 링크 초점 복귀, 직접 단계 주소를 확인했고 390×235px에서도 본문 스크롤과 닫기 버튼이 동작했다(rc 0).
- 운영 URL 브라우저 확인과 배달은 마감 단계에서 진행한다.

최종 결과는 Redmine 마감 노트.
