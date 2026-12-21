# 409 — #1341 pre_tool_guard 구조 정리 (책임별 4분할 · split_ops 축소)

일감: #1341 (건강도 리팩터 — 동작 보존) · 시작 리비전 `332cb4b`

## 왜

#1339 마감 구조 증감이 pre_tool_guard 신규 위반을 보고했고(split_ops 분기 43), 사용자가 2026-12-20 이 일감으로
정리하기로 했다. 그 뒤 #1343·#1360 을 거쳐 한 파일이 1408줄·함수 72개가 됐다 — 승인 장부 · 명령 해석 ·
git·push·curl 해석 · 규칙·판정·훅 입출력 넷이 섞였다.

## 결정 (사용자)

- 분류 건강도 리팩터 · 4분할 경계(아래) · 검사는 **바꿔 끼우는 대상 이름만** 새 모듈로, 기대값 불변.
- 동작 보존 기준: ① 검사 기대값 불변 ② 실제 훅 출력이 분할 전 기준선과 바이트 동일(14입력) ③ #1360 승인 E2E 그대로.
- 구조 목표: 파일 넷 각 600줄 이하 · split_ops 60줄·분기 20 이하.
- #1339 의 나머지 둘(interview_ledger.ask · stop_gate._stop_check)과 다른 큰 함수 쪼개기는 범위 밖.

## 바꾼 것

| 커밋 | 내용 |
|---|---|
| `e852275` | 분할 전 기준선 — `tests/e2e/1341` snapshot.sh · baseline.txt(14입력) · structure.py |
| `e80b574` | `guard_ledger.py` — 승인 장부·잠금·시간 예산(맨 아래 층) |
| `428adca` | `guard_shell.py` — 명령 해석 · split_ops 를 `_Splitter` 스캐너 메서드로 |
| `e3ad3e5` | `guard_git.py` — git·push·curl 해석 · 쓰지 않는 stdlib import 정리 |
| (T5) | interview_ledger 주석의 가드 참조 이름 · pre_tool_guard 모듈 안내 |

의존 방향: guard_ledger ← guard_shell ← guard_git ← pre_tool_guard (거꾸로 import 하지 않는다).
pre_tool_guard 는 판정 코드와 검사가 `G.<이름>` 으로 읽는 이름을 다시 가져온다(noqa 표시).

## 측정

| | 분할 전 | 분할 뒤 |
|---|---|---|
| pre_tool_guard.py | 1408줄 | 479줄 |
| guard_ledger / guard_shell / guard_git | — | 294 / 360 / 370줄 |
| split_ops | 104줄 · 분기 44 | 9줄 · 분기 0 (`_Splitter` 메서드 9개로) |
| test_pre_tool_guard · test_interview_ledger · test_client_master_local | 317 · 158 · 172 | 317 · 158 · 172 |
| 훅 출력 기준선(14입력) | — | 바이트 동일 14/14 |
| 옛/새 split_ops 차분 | — | 56,438입력(검사 문자열 + 무작위) 다름 0 |

전수 sweep 292파일 15977/15977 · unittest 1068/1068 · 실패 0 · 공식 통합 Ran 291 OK.

## 검사에서 고친 것 (기대값은 그대로)

- 시간 예산 상태 `_DEADLINE` 은 guard_ledger 에 있다 — `G._DEADLINE = None` 5곳을 `GL._DEADLINE` 으로.
- 기본 장부 경로 검사(R1091-6)는 가드 사본을 임시 저장소에 만든다 — 형제 모듈도 함께 복사.

## 중간에 걸린 것

- 처음 옮길 때 `REPO` 의 worktree 보정 `if` 문이 따라가지 않아 장부 경로가 worktree 기준이 됐다 — 검사가 바로 잡았고
  보정문을 REPO 와 함께 옮겼다.
- guard_shell 이 `HOME` 을 가져오지 않아 `~` 경로 판정이 NameError → 판정 불가로 떨어졌다. **훅 출력 기준선 14입력은
  이 경로를 안 지나 통과했고, 단위 검사 317 이 잡았다** — 기준선 하나로는 부족하고 셋을 함께 둔 이유다.

## 파급

훅 등록은 pre_tool_guard.py 하나 그대로(마스터 로컬 — 저장소에서 직접 실행, 형제 모듈 import) · 워커엔 hooks 폴더째
배달되나 미등록(지금과 같다) · 상주 재기동 없음 · 훅 시간 예산 그대로.

최종 결과는 Redmine 마감 노트.
