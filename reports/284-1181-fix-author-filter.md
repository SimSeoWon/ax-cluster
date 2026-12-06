# 284 — #1181 리뷰 목록 작성자 필터 (author)

일감: [#1181](http://192.168.0.57:8080/issues/1181) · 웨이파인더 Root #1170 노드(F1 졸업, 부모 #1180) · 2026-12-06 · Claude

## 왜

#1170 목적지의 입력 「작성자(내 리뷰)」가 #1180 필터 묶음에 빠져 있었다(F1). 리뷰 요약에는 `author`(git 작성자명)가 이미 있다 —
색인 실측: 리뷰 SimSeoWon 689 · Simkung 11 · 플랜 SimSeoWon 20 · 건강도 문서는 작성자 없음.

## 결정 (사용자 2026-12-06, 인터뷰)

- 분류 기존 기능 수정 · 쉼표 목록 · 대소문자 무시 완전 일치 · 별칭·기본값 없음(「내 리뷰」는 세션이 `SimSeoWon,Simkung`)
  · 작성자 필터 시 H 문서 제외 · 다른 필터와 AND. 비범위: 별칭 · Redmine 사용자 매핑 · 작성자 집계 화면.
- 같은 날 #1170 F2 는 「기존 것으로 충분」(사실 단서 + 사람 판단)으로 걷고, F4(관리자 판별)는 범위 밖으로 옮겼다.
- 전략 「기존 구조 유지」 · 재검사 생략(H3·H5 그대로).

## 한 것

| 태스크 | 커밋 | 검사 |
|---|---|---|
| T1 `filter_docs` author · 8101 `GET /fixes?author=` | `0793c16` | test_fix_index 80/80 · test_fixes_surface 206/206 |
| T2 `list_fixes` author · `fix_flow list --author` | `195c7ae` | test_fixes_surface 208/208 · test_client_mcp 401/401 · test_client_bundle 673/673 |
| T3 ax-fix ① author 안내 · 「아직 없다」 문구 제거 · 전수 · 이 리포트 | (이 커밋) | test_skill_conventions 55/55 · master.sweep 265파일 13912/13912 · unittest 755/755 · 실패 0 |

## 남은 것

- 실물 확인(`list --author Simkung` → Simkung 만)은 마감 재기동 뒤 Redmine 마감 노트에 덧붙인다.
- 이 노드가 끝나면 #1170 은 안개 0 · 열린 노드 0 — Root 마감 미리보기를 사용자와 본다.

최종 결과는 Redmine 마감 노트.
