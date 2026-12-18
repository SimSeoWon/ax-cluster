# 371 — #1293 웨이파인더 주입 rm·실경로 마감·모드 검사

일감: #1293 (주간 플랜 P32) · 원 리뷰 R941-2·3, R938-1·2, R862-1, R860-1

## 판단

세 지적 모두 지금 닿는 호출자는 0이다 — 운영(MCP·CLI)은 아무것도 주입하지 않고, 검사는 대역 branches 만 쓴다.
그래도 #1068 이 실측한 「대역을 빠뜨리면 운영에 닿는」 부류이고 독스트링 계약과 구현이 어긋나서 작게 고치기로 했다(사용자 2026-12-19).

## 바꾼 것 (66d7e94)

| 자리 | 전 | 후 |
|---|---|---|
| `prune_cycle` | rm 인자 없음 — 늘 운영 Redmine 으로 Root 프로젝트를 푼다 | `rm` 을 받아 `_root_project(root_id, rm)` · 마감 미리보기·후처리가 전달 · CLI 그대로 |
| `_close_trial` | branches·check 둘 다 주면 project=None 으로 남아 운영 체크아웃·AXCluster 대체 | 실경로 `GitBranches` 면 Root 프로젝트를 푼다 · 대역 branches+check(검사)만 예외 |
| `available_worker` | 모드 검사 없음(지원 밖 모드면 AttributeError) | `reserve_worker` 와 같은 문구로 `{ok: False}` |

이어받은 제약: `real` 판정은 `_cycle_close` 한 곳(#1277·#1278) 그대로 · 대역 경로 쓰기 0(#1068·#1070·#1071) 그대로.

## 검사 (b50fd34)

- `test_injected_ports_1293` 4건 — 고치기 전 512/515(3 실패) · 고친 뒤 515/515
- 전수 sweep 279파일 14982/14982 · unittest 903/903 · 실패 0 · 공식 통합 rc0

최종 결과는 Redmine 마감 노트.
