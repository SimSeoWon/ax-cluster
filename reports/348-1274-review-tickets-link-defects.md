# 348 — #1274 리뷰 일감 발급·연결 코드 결함 여섯 가지 (R903·R905·R906)

- 일감: [#1274](http://192.168.0.57:8080/issues/1274) (마일스톤 9 - 버그/개선) · 분류: 버그
- 날짜: 2026-12-18 · 작성 계열: claude

## 무엇이 문제였나

#1268(0ae5ba1·4f3a351)이 만든 묶음 발급·기존 일감 연결·착수 관문이 #1169·#1268 규칙(결론 난 항목·사람 결정을 덮지 않는다, 잘못된 입력은 쓰기 0 거절)대로 돌지 않았다. 커밋 리뷰 R903·R905·R906 10항목이 여섯 결함을 나눠 잡았다.

- ① 묶음 발급(`_preview_bundle`)이 applied·dismissed 항목을 통과시켜 accepted+새 일감으로 덮었다 (R903-1·R906-2)
- ② `link_review_items` 가 섞인 입력에서 유효분을 저장한 뒤 ok:false (R903-2·R906-3)
- ③ 미확인 생성 기록이 묶음 키 'R1+R2' 면 단일·묶음 미리보기 모두 그 안 시리얼을 못 봤다 (R903-3·R906-4)
- ④ `review_link_gate` 의 본문 읽기 예외가 전파됐다 — 현 호출자 둘은 plan_gate 가 먼저 읽어 단독 호출 때만 (R905-1·R906-6)
- ⑤ 클라이언트가 issue=True 를 1(#1 연결)로 보냈다 (R906-1)
- ⑥ issue 연결 분기가 items 형식 검사보다 먼저 — None TypeError·문자열 글자 분해 (R906-5)

## 사용자 결정

- 분류 버그 · 여섯 가지 전부 범위 · ② 는 「전부 아니면 무」(거절 하나라도 있으면 저장 0 — ok:false = 쓰기 0, 받아들인 트레이드오프: 섞인 입력의 유효분도 저장 안 됨).
- 전략 기존 구조 유지 — H3(client_mcp 의심)·H7(issue_infra 확정) 구조는 건드리지 않고 따라 쓰지 않는다 · 상세 건강도 검사 생략.

## 재현 (main 85e1099 · 임시 색인)

여섯 가지 모두 재현(인터뷰 재현 노트). 같은 스크립트를 고친 트리에 돌려 ①②③⑤⑥ 고친 동작 확인 — ④ 는 재현 스크립트가 log 자리에 람다를 넘겨 refuse 의 `log.issue_id` 에서 AttributeError 가 났다(스크립트 쪽 대역 문제). 실제 Log 를 쓰는 단위 검사(t_review_link_gate_getter_1274)로 거절을 확인했다.

## 바꾼 것

- `review_tickets._pending_serials` — 미확인 기록 키를 '+' 로 쪼갠 시리얼 집합. `_preview`·`_preview_bundle` 이 함께 쓴다.
- `_preview_bundle` — applied·dismissed 를 「결론 난 항목(…) — 묶지 않는다」 로 거절.
- `link_review_items` — 확정에 거절이 있으면 저장 0 · 연결될 뻔한 항목은 `not_linked` · `linked` 는 빈 목록 · reason.
- `create_review_tickets` — items 목록 형식 검사를 issue 분기 앞으로.
- `issue_infra.review_link_gate` — getter 예외를 refuse(review, 본문을 읽지 못했다 — 예외명).
- `client_mcp.tool_create_review_tickets` — issue 불리언 ClientError(요청 0).

## 검사

- 새 검사 6건: test_review_tickets 4(수정 전 FAIL 3·ERROR 1) · test_issue_infra 1(수정 전 196/197) · test_client_mcp 1(수정 전 423/425) → 모두 통과.
- 전수 `master.sweep` 276파일 14820/14820 · unittest 875/875 · 실패 0 · 공식 통합 275 OK.

## 커밋

198a76c(T1) · f06b0ce(T2) · a064097(T3) — 트레일러 Fixes-Review 10항목.

## 남은 것

- C4 실측(재기동·배달 뒤 실제 MCP: 묶음 미리보기 dismissed rejected · issue=true 거절)은 마감 뒤.

최종 결과는 Redmine 마감 노트.
