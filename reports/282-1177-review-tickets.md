# 282 — #1177 R 항목 → Redmine 일감 생성 경로 · Redmine 단일 모듈

일감: [#1177](http://192.168.0.57:8080/issues/1177) · 웨이파인더 Root #1170 노드 P1 · 2026-12-06 · Codex(T1~T5) → Claude(T6·T7)

## 왜

#1173 판정 8행 「R 항목 → Redmine 일감 생성 경로 — 틀림(부재)」. 리뷰 지적을 고칠 일감으로 옮기는 경로가 없었고,
Redmine 호출은 `master/redmine.py` 단일 모듈이 원칙인데 우회가 다섯 곳 있었다(쓰기 `logic_cleanup` · 키 없는 읽기 4곳).
사용자 결정 2026-12-06: 「이참에 모두 하나의 모듈을 쓰는게 좋아보여」.

## 결정 (사용자 2026-12-06)

- F3 해소: 리뷰 문서(R<n>) 하나 = 일감 하나 · 본문 끝 `Review-Items:` 줄(#1176 이 마감 때 대조) · 생성 시 항목 accepted + `issue=#N`.
- 기본은 미리보기, 쓰기는 사람 승인 뒤 — #967 `dismiss_fix_candidates` 와 같은 모양(전략 「기존 구조 유지」).
- T6 범위에 `master/auth.py`·`master/task_queue/tagging.py` 추가(장부 `b262604d939e` 답 「1」).
- T7 운영 확인은 작업 트리 코어로 R443-1 하나(장부 `60653f369b6d` 답 「1」).

## 한 것

| 태스크 | 커밋 | 검사 |
|---|---|---|
| T1 `redmine.py` 키 없는 공개 읽기 + 읽기 4곳 교체 | `4260293` | test_redmine 242/242 · snapshot/side_nav 36/36 · plan_metrics 77/77 |
| T2 `logic_cleanup` 쓰기 → `redmine.create_issue`·`update_issue` 위임(#973 가드 불변) | `5bbd314` | live_guard 17/17 · notice_recovery 40/40 · test_rounds 실패 0 |
| T3 우회 금지 검사 `test_redmine_single_module` | `5f7ec1b` | 3/3 · 심은 우회 4개 탐지 |
| T4 `fix_index` 상태에 `issue` | `ac8f9cb` | test_fix_index 63/63 · review_fixes 28/28 |
| T5 코어 `review_tickets.create_review_tickets` | `8493375` | 8/8 — 미리보기·묶음·재시도·원자 저장·동시 확정 |
| T6 `POST /fixes/review-tickets` + ax-client `create_review_tickets` | `ba20423` | test_fixes_surface 188/188 · 관련 22파일 rc0 · master.sweep 265파일 13872/13872 · unittest 755/755 |
| T7 운영 1회 확인 · 이 리포트 | (이 커밋) | 아래 |

- T6 엔드포인트: 요청자 정확 일치(하위 경로·워커 403, 무토큰 401) · 태그 필수·마운트 대조 · 모르는 키 422 ·
  `confirm` 은 형 변환 없이 받아 JSON 불리언 `true` 만 생성(`"true"`·`1` 은 미리보기). 클라 도구는 비불리언 `confirm` 을 거절.
- Codex 의 T6 패치는 `client_mcp.py` 문맥 불일치로 적용 거절된 채 멈춰 있었다 — 현재 소스를 다시 읽어 같은 범위로 새로 썼다.

## 운영 확인 (T7)

- 미리보기(쓰기 없음) → 승인 → 생성: [#1179](http://192.168.0.57:8080/issues/1179)
  「[리뷰 대응] R443 — test(#973 T2): isolate test_rounds from real Redmine and late threads」 · AX Cluster · 코드리뷰 · 신규.
  본문은 항목 한 줄 + 트레일러 안내 + `Review-Items: R443-1`.
- AXCluster 트윈 `fixes/index.json`: R443-1 → `accepted` · `issue: 1179` · `review_ticket_pending` 없음.
- 같은 요청 재미리보기 → `existing #1179` (중복 생성 없음).
- 관측: 생성 일감에 마일스톤(fixed_version)이 비어 있다 — 스펙 범위 밖이라 두었다. 필요하면 별건.
- 8101 실서비스 경로(ax-client 도구)는 마감·재기동 뒤에야 새 코드를 쓴다 — 이번 확인은 같은 코어를 작업 트리에서 직접 불렀다.

## 남은 것

- 안개 F1(「내 이름」) · F2(유효성 판정 주체) · F4(관리자 판별) · F5(새 스킬 vs ax-fix 확장) — 스킬 표면은 아직 없다.
- #1179 자체(R443-1 수정)는 별건 일감이다.

최종 결과는 Redmine #1177 마감 노트.
