# 352 — #1275 마감 뒤 세션 MCP 재연결 안내

- 일감: #1275 (기존 기능 수정) · 시작 리비전 `d18a2c2` · 작업 위치 `.ax-issues/1275`
- 최종 결과는 Redmine 마감 노트가 정본이다.

## 1. 문제

마감 뒤 `master.issue_wrapup` 이 재기동·배달·마스터 정렬을 끝내도 열린 대화 세션의 MCP 는 옛 코드·도구 목록을 쓴다.
`ax-client` 는 운영 체크아웃의 `client/runtime/client_mcp.py` 를 세션 시작 때 한 번 읽는 stdio 서버다.
안내가 없어 #1268 마감 뒤 확인 누락, #1273·#1270·#1271 실측 때마다 손으로 재연결을 요청했다.

## 2. 결정 (인터뷰)

- 대상: ax-client(`client_mcp.py`·`ontology_cache.py`) · ax-projects(`master/projects/mcp_server.py` 도구 목록 — 재연결 필요 여부는 미실측이나 안내 대상에 포함, 사용자 확정).
- 해당 없으면 아무것도 안 남긴다 · 판정 실패는 「판정 못 함」 한 줄 · rc 불변.
- ax-plan 스킬 마감 절에 한 줄(사용자 추가). 전략 C0 국소 개선 — run() 을 키우지 않는다(정적 의심 run 191줄).

## 3. 구현

| 자리 | 변경 |
|---|---|
| `master/issue_wrapup.py` | `SESSION_MCP` · `_session_mcp(git, repo, base, end)`(base..end `git diff --name-only`) · run() master-local 뒤 `session` 줄·최종 노트 결합 · docstring ⑥-3 |
| `master/test_issue_wrapup.py` | World 에 base·diff 대역 · `test_session_mcp_notice_1275` |
| `master/skills/ax-plan/SKILL.md` | 마감 절 — session 줄이 있으면 /mcp 재연결 요청, 실측은 재연결 뒤 |

## 4. 검사

- test_issue_wrapup 70/70(고치기 전 64/70) · test_skill_conventions 56/56
- 전수 `master.sweep` 277파일 14868/14868 · unittest 883/883 · 실패 0 / 공식 통합 단독 Ran 276 OK
- 드라이런(실제 git): #1270 `8f536c3..62ccb78` → 「세션 MCP 재연결 필요 — ax-client (client/runtime/client_mcp.py)」 · #1271 `9fad80c..77f0704` → 없음.

## 5. 남은 것

- C4 실측(마감 뒤): 이 일감 wrapup 출력·마감 노트에 세션 MCP 재연결 줄이 없다(범위에 세션 MCP 소스 없음).
