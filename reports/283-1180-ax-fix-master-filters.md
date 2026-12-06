# 283 — #1180 ax-fix 마스터 확장 · GET /fixes 서버 필터

일감: [#1180](http://192.168.0.57:8080/issues/1180) · 웨이파인더 Root #1170 노드(F5 졸업) · 2026-12-06 · Claude

## 왜

#1170(리뷰 대응 흐름) 안개 F5 「R 항목을 누가 어디서 보고 고르나」. #1177 로 R 항목 → Redmine 일감 경로는 생겼지만
⑴ 마스터(AXCluster 요청자)는 ax-fix 스킬이 없고(#695 P6 가 「자동 리뷰가 UE 전제」로 kind:code 에서 뺐다)
⑵ 목록이 700건이 넘어 일감·기간으로 좁힐 수 없었다.

## 결정 (사용자 2026-12-06, 인터뷰)

- F5 = ax-fix 확장 + 서버 필터(1). 분류 신규 기능.
- #695 P6 결정을 갱신 — 자동 리뷰가 비UE 에도 돌고 R 번호가 있어 그 전제가 사라졌다.
- 마스터는 ①~④ + 「일감으로」만. 「지금 고치기」도 일감 → ax-plan(운영 저장소는 늘 main).
- fix_flow 에 `--config-root` — 설정·토큰은 `~/.local/share/ax-client`, git 은 cwd. 갈리면 적용 단계 거절.
- 전략 「기존 구조 유지」 · 플랜 T1~T5 그대로 · 재검사 생략.

## 한 것

| 태스크 | 커밋 | 검사 |
|---|---|---|
| T1 서버 필터 `fix_index.filter_docs` · `GET /fixes?issue&serial&since&until&open_only` | `bbc0a65` | test_fix_index 74/74 · test_fixes_surface 193/193 |
| T2 `list_fixes` 필터 인자 · `fix_flow --config-root` · 갈린 루트 prepare/commit/release 거절 | `e1f742e` | test_fixes_surface 203/203 · client_mcp 401 · bundle 673 · tagging 310 · mcp_servers 102 · spec 227 |
| T3 ax-fix SKILL — ① 필터 · ④ 「일감으로」 · 「마스터에서 쓸 때」 | `83d2ecf` | test_skill_conventions 55/55 |
| T4 CODE_SKILLS 요청자 ax-fix · master_local `MASTER_CLIENT_SKILLS` 링크·대조 | `6e27bea` | master_local 150/150 · spec 227/227 · bundle 673/673 |
| T5 전수 · 실조회 · 이 리포트 | (이 커밋) | master.sweep 265파일 13901/13901 · unittest 755/755 · 실패 0 |

필터 규칙: `serial` 은 목록(행 번호는 문서로 접는다) · `issue` 는 마감 추적(issue_track) 라운드 해시·종합 리뷰의 R 번호 + 범위
리뷰 `issue_id` · `since/until` 은 리뷰 `created` 날짜(양 끝 포함, 날짜 없는 문서 제외) · `open_only` 는 미결 항목 있는 문서.
인자가 없으면 응답은 종전과 같다(`filter` 키 없음). 형식 오류는 200 + `ok:false`(`bad_filter`).

## 실측 — 마스터 실조회 (쓰기 없음)

작업 트리 `fix_flow.py --config-root ~/.local/share/ax-client` 를 스크래치 디렉터리에서:
`list` rc0(728줄, 리뷰 700건 · H 3건) · `fetch R443` rc0(doc.md·doc.json·flow.log) · `prepare R443` →
「prepare 거절 — 설정 루트가 체크아웃과 다르다 … ax-plan 흐름」 rc1. 운영 저장소 `main` · 변경 0.
[주의] 운영 8101 은 아직 옛 코드라 필터 쿼리를 무시한다 — 필터의 실물 확인은 마감 재기동 뒤 Redmine 마감 노트에 덧붙인다.

## 남은 것

- `~/.claude/skills/ax-fix` 링크는 마감 wrapup 의 `master-local --apply` 가 만든다(대조는 `--check`).
- 작성자 기준 필터(「내 리뷰」)는 범위 밖 — 스킬에 「아직 없다」로 적었다.
- #1170 남은 안개 F1·F2·F4.

최종 결과는 Redmine 마감 노트.
