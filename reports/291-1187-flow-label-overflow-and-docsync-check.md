# 291 — #1187 흐름도 라벨 넘침 수정과 doc_sync 라벨 배치 검사

- 일감: #1187 (마일스톤 9 - 버그/개선) · 분류 버그 · 착수 전 인터뷰 거침
- 커밋: a5a37ff(T1) · 88be673(T2) · 0aa0c67(T3) · 이 리포트(T4)
- 수행: 이 세션 직접(사용자 2026-12-07 「#1187 진행해」) · 건강도 검사 생략(사용자 「1」)
- 계기: #1185 T4 전수 검사에서 변경 밖 실패로 발견(리포트 290)

## 무엇이 깨졌나

- `master/test_flow_labels.py` ③ issue-flow 20/21 — 연결 라벨 2개가 흐름도(폭 1264) 밖: finish→wrapup x1097 폭368 · finish→review x1043 폭225.
- 원인 커밋 `4513956`(docs: refresh AXCluster operating guides)이 라벨을 늘렸다.
- 빈틈: `doc_sync.apply._check_public_guide`(#1088)는 파서·레인·단계 키·연결 쌍·자리표시자만 보고 라벨 배치는 안 봤다 — 재현: 4513956 전후 문서가 거절 없이 통과.

## 무엇을

| 태스크 | 변경 |
|---|---|
| T1 | `flow_svg.label_layout`·`label_problems`(상자 겹침·라벨 겹침·흐름도 밖) — test_flow_labels 의 판정을 옮겨 공용화, `layout`/`overlaps` API 유지 · SVG 출력 무변경 |
| T2 | `apply._check_flow_labels` — 흐름 문서 수정안 전후를 비교해 **새로 생긴** 위반만 사유와 함께 거절(쓰기 0), 기존 위반은 막지 않음 |
| T3 | issue-flow 라벨 축약 — 「운영 main 반영 시」 · 「커밋 반영 시 리뷰 큐」(상세는 finish 단계 설명에 이미 있다) |

## 검사

- test_flow_labels 27/27 · test_issue_flow_page 30/30 · test_gate_flow_page 42/42 · test_flow_svg_size 43/43 · test_webui_flow_guide OK.
- test_doc_sync_apply 27/27(신규 2: 새 위반 거절·쓰기 0 / 기존 위반 허용).
- 실측: 4513956 전후 issue-flow.md 를 apply 검사에 넣으면 「흐름도 밖」 2건으로 거절(수정 전 통과).
- master.sweep(`AX_PROJECTS_ROOT` 지정): 13955/13955 · unittest 760/760 · 실패 파일 0. `test_nowork`·`test_rounds` 는 수치 못 읽음(종전과 같음, 실패 아님).

## 남은 것

- 손 편집 경로는 막지 않는다(비범위) — sweep 의 test_flow_labels 가 잡는다.

최종 결과는 Redmine 마감 노트에 있다.
