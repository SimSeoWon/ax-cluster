# 240 — #1076 공개 온보딩 허브

## 범위와 승인

#962 웨이파인더 P2. 사용자는 허브 주소와 현재 분산 작업 화면의 의미를 이번 작업에서 맞추도록 수정했고, 플랜 질문에 「응 단독으로 진행해」라고 답했다. 편집 도구의 문맥 검증이 실패한 뒤 다시 「응 진행해」라고 답했다. 적용 범위는 공개용 Markdown 허브와 라우팅, 공용 메뉴, 링크, README 및 검사다. 상세 팝업, 새 플로우차트, ax-docsync 문서 등록은 #962의 후속 범위다.

- `issue_start_tool(1076)` 응답 `ok=true`, `repo="/home/sim/ax-cluster/.ax-issues/1076"`, `checkout="/home/sim/ax-cluster"`, `branch="issue/1076"`, `start_rev="4cc6c5f41e91400588d79b3bd5416893c6e59a01"`, `lock="acquired"`, 작성 계열 `codex`.
- 세션 `~/.codex/sessions/2026/11/29/rollout-2026-11-29T18-29-15-01a226a3-245a-76c0-a953-a3bb2a53ebbc.jsonl`.

## 변경

- T1 `1873773` — `docs/webui/onboarding-guide.md`에 지원 기능, 요청자·마스터·워커 역할, 시작 방법, 두 플로우 링크를 작성. 공용 공개 콘텐츠 검사와 Markdown 표 파서를 재사용하고 화면 문자열을 이스케이프한다. 허브가 허용하는 흐름 링크는 두 내부 경로다. 문서를 열 수 없거나 규약이 깨지면 고정된 503 화면을 표시한다.
- T2 `c4c6aa9` — `/onboarding`과 끝 슬래시는 공개 허브, `/distributed-work`와 `/onboarding.html`은 기존 분산 작업. `/commit-flow`에서 분산 작업으로 직접 연결한다. 사이드바 가이드와 운영·조회 그룹, README, 기존 검사 경로를 함께 갱신했다.
- T3 — 허브 라우트, 콘텐츠 갱신, 원시 마크업 이스케이프, 민감값과 비허용 링크 거절을 기존 공식 통합 등록 검사에 추가했다.

## 검증과 실패 기록

검사 위치는 #1076 작업 트리다. Python 명령 접두는 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B`.

- 첫 `apply_patch` 검증이 `Failed to find expected lines`로 거절됐다. 사용자 재개 뒤 실제 문맥을 포함한 `git apply --check --recount --unidiff-zero` rc 0. 편집 실패를 잘못 기록한 건을 닫았고 착수 판정 `resume`을 확인했다.
- `-m unittest -v master.test_webui_side_nav master.test_usage_nav master.test_usage_routes master.test_webui_flow_guide` 첫 실행 rc 1, `ValueError: substring not found`. 공용 도우미가 속성 있는 `main`을 인식하도록 수정한 뒤 같은 명령 rc 0, 22/22. 동일 실패 장부 항목을 닫았다.
- `master/test_commit_flow_page.py` rc 0, 45/45. `master.work.pystatic.run_static` rc 0, pyflakes·mypy 각각 11파일, 임포트 7모듈, 차단·기존·확인 불가 0.
- `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` rc 0, `Ran 226 tests in 33.704s`, 실패 0. Gitea 그룹이 필요한 경로를 포함해 샌드박스 해제 실행했다.
- 작업 트리의 WebUI를 로컬 ASGI로 열어 Chrome에서 허브에서 두 흐름으로 실제 이동, 각 9단계 표시, 마우스와 Tab·Enter로 상세 열림, `/onboarding.html`의 분산 작업 별칭, 390px에서 허브 가로 넘침 없음 확인(rc 0).
- 운영 URL 브라우저 검증과 서비스 재기동·배달은 마감 단계에서 확인한다.

최종 결과는 Redmine 마감 노트.
