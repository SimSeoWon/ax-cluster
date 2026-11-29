# 238 — #1071 웨이파인더 노드 커밋의 리뷰 작성 계열이 활성 잠금 대체값으로 기록되던 것

## 왜

#1062 C6 판정 중(2026-11-29) 노드 커밋 591ee48·6059343 이 「작성 계열 ['claude', 'codex']」로 리뷰됐다. 실제 작성자는
워커 codex(.43·.2)다. 그 값은 당시 활성 잠금 #1062 의 누적 계열이었다. 리뷰어(agy)가 우연히 다른 계열이었을 뿐,
잠금이 agy 계열 일감이었다면 codex 가 codex 를 리뷰했다(교차 계열 #920 위반). #1072 대체 리뷰어도 같은 값에 기댄다.

원인: 서버가 정한 작성 계열은 배정 장부(`node_assignments.family`, #1050)에 있지만 검수 통과(`finished`) 때 배정이 지워지고
(실측 배정 0건 · 이력엔 배정 ID만), 노드 커밋은 issue_finish 를 거치지 않아 마감 추적(issue_track)에도 없다 →
`review_runner.commit_authors` 가 추적 라운드·닫힌 회차에서 못 찾고 활성 잠금으로 떨어진다.

## 결정 (착수 전 인터뷰, 사용자 답 전부 「1번으로」)

- 분류: 버그.
- 자리(A): 마감 추적에 태운다 — 일반 일감과 같은 경로로 작성 계열·노드 일감 컨텍스트·해시별 진행 노트·종합 리뷰가 돈다
  (노드당 범위 리뷰 agy 1회 증가를 받아들였다). 활성 잠금 대체값은 그대로 둔다. #1008 지난 노드 둘은 되채우지 않는다.

## 변경

| 파일 | 내용 |
|---|---|
| `master/issue_lock.py` | `note_cycle_node`(Root·사이클·노드·family·base·end·해시, 멱등) · `cycle_nodes` · `set_wayfinder_cycle` 이 노드 목록을 지우지 않음 |
| `master/wayfinder_dispatch.py` | 검수 pass confirm 이 Root 머지 뒤 `note_node`(배정이 지워지기 전, 실패면 그 단계에서 멈춤) · `track_cycle_nodes` — close confirm 의 push·closed 뒤 노드마다 `issue_track.register(authors=[family], project=AXCluster)` → `issue_link.link_round` · 실패는 모아서 응답·Root 노트([#1071]) · 대역 branches 면 주입 register 가 있을 때만 |

리뷰 쪽(review_runner·issue_progress)은 바꾸지 않았다 — 추적 라운드가 생기면 기존 경로가 그대로 한다.

## 검증

- test_issue_lock 100/100 · test_wayfinder 314/314 · test_wayfinder_branches 35/35 · test_issue_track 111/111 · test_issue_link 40/40 ·
  test_review_runner 200/200 · test_issue_flow 200/200 · test_integration_coverage OK · pyflakes 0 · 공식 통합 Ran 225 OK 실패 0.
- 끝까지 드라이런(`test_node_author_end_to_end_1071`): 임시 git bare+클론·임시 트윈에서 발주(family=codex) → 워커 커밋·제출 →
  검수 기록·Root 머지 → main 반영 → 추적 등록 → 리뷰어 선택. #1062 잠금(claude·codex)이 활성인 채로 등록 전 ('claude','codex')
  (재현) → 등록 뒤 ('codex',) · 리뷰어 agy · 컨텍스트 일감 #1063. 운영 Redmine·Gitea·트윈 쓰기 0.
- [주의] cycle_decide 접착부(close 안에서 track 호출 순서)는 대역 검사가 덮는다 — 실제 GitBranches 는 운영 체크아웃 ff·워커 SSH
  정리를 하므로 드라이런에 쓰지 않았다. 실물 첫 확인은 다음 사이클 close 다.
- [주의] pyflakes 경고 2건(`test_wayfinder.py:313`·`:360` 미사용 변수)은 시작 리비전에도 있다.

## 남은 것

- 다음 실제 사이클 close 에서 노드 티켓에 진행·종합 리뷰 노트가 붙는지, 리뷰 로그의 작성 계열이 family 인지 본다.

최종 결과는 Redmine #1071 마감 노트.
