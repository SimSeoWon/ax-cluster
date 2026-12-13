# 336 — #1190 착수 전 인터뷰 조사 단계에 「이어받은 제약」 목록을 강제한다

일감: [#1190](http://192.168.0.57:8080/issues/1190) (마일스톤 9 - 버그/개선, 분류 버그) · 2026-12-14

## 무엇이 비어 있었나

착수 전 인터뷰(#960)의 조사 단계는 「왜 지금처럼 만들어졌나」를 찾게 했지만, 찾은 제약이 **정확히 무엇을 막는지**는
묻지 않았다. 기록(`master/interview.py` `record()`)도 결과·사용자 답 빈칸만 봤다. #1178 이 그 틈으로
「agy 는 쓰기를 못 막는다 → 안 쓴다」를 금지 대상 없이 전제로 옮겨, 문서 최신화 자체를 막는 명세를 썼다(리포트 296).
#960 설계 때부터의 누락이다 — 회귀가 아니다.

재현(고치기 전 `94669b8`): 가짜 일감에 분류 → 조사를 제약 언급 없이 기록하면 `ok: True next: specify`.

## 정한 것 (인터뷰 결정)

- 형태: 구조화 목록 `inherited_constraints` — 항목마다 `source`(근거 출처)·`forbids`(금지 대상) 필수,
  `allows`(일 자체와 겹칠 때 허용 범위) 선택. 이어받은 제약이 없으면 문자열 「없음」 — 빠뜨린 것과 없는 것을 가른다.
- `.33` 경로(`ax-client` → 8101)도 같은 날 강제. 재기동~배달 사이 옛 `ax-client` 의 조사 기록 거절은 감수.
- 조사 외 단계에 주면 거절(조용히 버리지 않는다).
- 전략: 기존 구조 유지 — 건강도 의심 H3(`client_mcp.py`)·H4(`mcp_server.py`)는 범위 밖, 전달 줄만 더했다.

## 바꾼 것

- `master/interview.py` — `constraints_text()`(검사·노트 글) · `record(inherited_constraints=)` · 노트에
  「## 이어받은 제약」 구획(결과와 사용자 답 사이). 검사는 질문 장부 판정 **전에** 해서 거절이 답을 소비하지 않는다.
- 표면 3곳 — MCP `interview_step_tool` · 8101 `InterviewStepReq` · `ax-client` `tool_interview_step`(전달 + 스키마).
  판정은 서버 한 벌이다.
- 안내 — 분류 문서 4개 조사 절 · `ax-plan`·`ax-issue` 스킬 · `docs/issue-spec.md` §4.
- 검사 — `test_interview` 에 단위 17건 + 실제 8101 앱(TestClient) 경로 3건, `test_client_mcp` 전달 단언 2행,
  조사 단계를 기록하던 기존 검사(`test_spec_block`·`test_lightweight_flow`)는 「없음」을 싣도록 갱신.

## 검사

- 재현 스크립트 → 「조사: 이어받은 제약 목록이 없다」로 거절.
- `master.sweep` 275파일 · 14480/14481 · unittest 839/839. 남은 1은 `test_sandbox` 가 `AX_PROJECTS_ROOT` 미설정으로
  실행을 거부한 것(변경 밖) — 변수를 주고 38/38.
- 공식 통합 `test_axcluster` Ran 274 OK.
- 처음 `test_skill_conventions` 55/56 — 분류 문서에 서버 없는 도구 이름을 썼다. 문구를 고쳐 56/56.

## 남은 것

- 실물(C5): 재기동 뒤 실제 마스터 세션의 다음 인터뷰 조사 단계가 목록 없이 거절되고, 목록을 실은 노트가 Redmine 에
  남는지.

최종 결과는 Redmine 마감 노트.
