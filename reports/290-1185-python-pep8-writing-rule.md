# 290 — #1185 Python 작성 단계 규범 스타일(PEP 8·PEP 257)

- 일감: #1185 (마일스톤 9 — 개선·확장) · 분류 기존 기능 수정 · 착수 전 인터뷰 거침
- 커밋: a6b83c3(T1) · 5837e28(T2) · 88e0447(T3) · 이 리포트(T4)
- 수행: 이 세션 직접(사용자 2026-12-07 「#1185 진행해」) · 건강도 검사 생략(사용자 「1」)

## 왜

#1184 가 근거 없는 Python 컨벤션 지적을 리뷰에서 뺐다(리포트 289). 스타일을 리뷰가 아니라 작성 단계 규약으로 옮긴다.

## 무엇을 (표면 4곳)

| 표면 | 읽는 쪽 | 변경 |
|---|---|---|
| `master/work/lanes.py` `INSTRUCTION_PY` | lane 모드 본문 작성 LLM | RULES 한 항목 — PEP 8 · PEP 257 · 쓰는 줄만 · 재정렬 금지 · 줄 길이 관례 |
| `master/client/skills/ax-work/SKILL.md` §3 | claude/codex 지휘자 워커 | 「Python 작성 규약」 문단 |
| `AGENTS.md` · `CLAUDE.md` | 마스터 세션(Codex·Claude) | 같은 규약 한 줄씩(두 진입 파일 자족 규칙) — 문구 사용자 동의 |

결정(사용자, 인터뷰):
- 새로 쓰거나 고치는 줄에만 적용 · 기존 코드 일괄 정렬 없음 · ruff 등 결정적 린터 도입 비범위.
- `runner.py` `INSTRUCTION` 은 바꾸지 않았다 — 이미 「Follow the ax-work skill」이고, 바꾸면 #832 리눅스 명령 바이트 고정 해시(`test_linux_commands_pinned`)를 갱신해야 한다. ax-work 가 대신 전달한다.
- 받아들인 트레이드오프: 강제 검사가 없어 준수는 보장되지 않는다.

## 검사

- 기준선: 네 표면 「PEP 8|PEP 257」 0건(시작 리비전 4513956).
- test_lanes 55/55(Python 지시문에 규칙 · UE 지시문엔 없음) · test_skill_conventions 55/55 · test_runner 493/493(고정 해시 무변경).
- master.sweep(`AX_PROJECTS_ROOT` 지정): 13948/13949 · unittest 758/758 · 실패 1 — `test_flow_labels` ③ issue-flow 라벨이 SVG 밖. 운영 main 에서도 같은 실패, 라벨은 4513956 이 넣었다 → 이번 변경 밖, 사용자 결정으로 별 일감 #1187.
- 첫 실행의 `test_sandbox` 실패는 `AX_PROJECTS_ROOT` 미지정 탓(지정 뒤 통과). `test_nowork`·`test_rounds` 는 sweep 이 수치를 못 읽었다(실패 아님).

## 남은 것

- #1187 흐름도 라벨 수정.
- 마감 배달 뒤 워커 배달본 ax-work 에 규약 절 확인(C4).

최종 결과는 Redmine 마감 노트에 있다.
