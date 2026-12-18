# 360 — #1282 일감 마감 때 연결된 H 재검사를 묻는다

일감: Redmine #1282 (마일스톤 9 — 개선·확장) · 2026-12-18 · 기존 기능 수정 · 전략 국소 개선(사용자) · 선행 #1281

## 왜

#1279 를 마감해도 H4 는 「확정」 그대로였고, 재검사(전부 0.6 미만) 뒤 사람이 손으로 applied 를 기록했다. 놓치면 고친 파일이
다음 착수 알림에 계속 「망가졌다」로 뜬다. #1281 이 H ↔ 일감 연결(`marks.issue`)을 남기게 됐으므로 마감이 그것을 읽을 수 있다.

## 무엇을 바꿨나

| 커밋 | 내용 |
|---|---|
| 3df9fbe T1 | `health_check.linked_for_issue`(연결 확정 H 수집) · `linked_status`(재검사 전 / 고침 기록 제안 / 확정 유지, 상태 쓰기 0) · CLI `linked <프로젝트> <일감>` |
| 6e0ece1 T2 | `issue_record.health_ask` + `issue_flow.finish(confirm=True)` 응답 `health_ask`(항목·질문·호출 수·재검사·조회 명령) · 마감 노트 한 줄 · 실패는 생략 한 줄 |
| b6c0a0f T3 | ax-plan SKILL 3-1 처리 순서 · README |

미리보기와 코드 무변경 마감은 묻지 않는다(스펙 비범위). 재검사와 상태 기록은 사람 동의 뒤 기존 도구(`health_check run`·`health_set_state`).

## 함정

- **기준 미만 지적은 verdict 가 비어 있다.** 처음 구현은 `verdict` 있는 지적만 읽어 0.3 재검사를 「지적 없음 0.0」으로 봤다 —
  판정은 같았지만 점수가 틀렸다. 검사가 잡았다. 그 단위의 지적이면 verdict 와 상관없이 점수를 읽는다.
- **재검사 시점은 마무리 명령 뒤다.** `health_check run` 은 트윈 소스 미러의 HEAD 를 읽으므로, 마감 직후(미러가 끝 커밋을 받기 전)
  돌리면 고치기 전 코드를 검사할 수 있다. 그래서 스킬은 「마무리 명령 뒤」에 묻게 적었다.
- 연결 뒤 새 검사인지는 `marks.run_id`(연결 당시 최신 검사)와 최신 검사의 run_id 가 다른지로 본다.

## 국소 개선 — 따라 쓰지 않은 것

H8(health_check.py) 의 오류 반환 혼재는 따르지 않았다 — 새 함수는 `{ok, reason}` 하나. H6 의심(issue_flow.finish 283줄)에는
조립 세 줄만 넣고 본문은 `issue_record.health_ask` 로 뺐다.

## 검증

sweep 278파일 · 14947/14947 · unittest 897/897 · 실패 0 · 공식 통합 rc0. 신규: LinkedStatusTests 3 · t_finish_health_ask_1282 5검사.
실물 읽기: `health_check linked AXCluster 1280` → H8 「재검사 전」(0.65).

최종 결과는 Redmine 마감 노트.
