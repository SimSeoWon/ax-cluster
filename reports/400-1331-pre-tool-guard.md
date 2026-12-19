# 400 — #1331 실행 전 가드 훅과 자동 로드 문서 감소

## 무엇을 했나
- `master/client/workshop/hooks/pre_tool_guard.py` (PreToolUse) — 글로만 있던 금지 규칙을 실행 전에 집행한다.
  - 차단: `~/AgentTest` 쓰기·push · `~/CLAUDE.md` 덮기 · 백틱 든 `python -c` · github push · sudo -n 없는 AX systemctl ·
    Redmine 직접 쓰기·키 조회 · API 키가 든 커밋
  - 승인 창: git commit·push(활성 일감 worktree 안이면 통과) · 파괴적 git(늘)
  - Codex 는 승인 창이 없어 deny 만 막는다(ask 통과 — AGENTS.md 의 커밋 규칙 줄은 남김)
- `MASTER_HOOKS` 에 PreToolUse(matcher 포함) 추가 — `master-local --apply` 가 마스터 Claude·Codex 에 배선한다.
- 자동 로드 문서에서 훅·코드가 강제하는 규칙의 서술을 지웠다(다른 문서로 옮기지 않음).

## 측정
| 파일 | 전 | 후 |
|---|---|---|
| CLAUDE.md | 37,212 | 28,825 |
| machines/sim-desktop.md (~/CLAUDE.md) | 50,755 | 42,989 |
| AGENTS.md | 12,377 | 12,340 |
| 합계 | 100,344 | 84,154 (−16,190) |

## 검사
- test_pre_tool_guard 36/36 · test_client_master_local 164/164
- master.sweep 283파일 15173/15173 · unittest 1069/1069 rc0 · 공식 통합 Ran 282 OK

## 실측 실패와 고침 (T6)
- 마스터 Claude 는 bypassPermissions 라 PreToolUse 의 ask 가 승인 창 없이 통과했다(차단은 동작).
- 사용자 결정: 훅으로 막고 승인은 채팅으로 받는다. ask 를 없애고, 같은 세션에서 커밋·push(또는 파괴적 git)를
  묻는 질문에 confirm 답이 10분 안에 질문 장부(`AXCluster/interview_ledger.json`)에 있으면 통과시킨다.
  Codex 도 같은 판정(exit 2)이라 AGENTS.md 의 커밋 규칙도 훅을 가리키는 한 줄로 바꿨다.
- test_pre_tool_guard 49/49.

## 남은 것
- 실물: 마감 뒤 master-local --apply 로 배선된 뒤, 마스터 세션(bypassPermissions)에서 ask 가 승인 창으로 뜨는지 확인.
  안 뜨면 deny+사유로 바꾼다. Codex 는 `/hooks` 에서 새 훅을 한 번 승인해야 돈다.
- B 갈래(문서 린터) · `.33` 배달은 별도 일감.

최종 결과는 Redmine 마감 노트.
