---
name: ax-wayfinder-renew
description: AX 마스터에서 웨이파인더 노드의 내용이 원하던 것과 다를 때 그 노드의 일감과 Root 지도를 함께 고치고, 완료 노드를 모두 재검증으로 돌려 표 하나로 확인한다. "이 노드 내가 원하던 게 아니야", "노드 내용 바꾸자", "지도 갱신해", "이름 바꾼 게 지도에 안 됐어", "/ax-wayfinder-renew" 같은 발화에, 또는 웨이파인더 도구가 일감과 지도의 제목이 다르다고 막았을 때 발동. 목적지 자체가 틀렸으면 ax-wayfinder 의 골 재지정을 쓴다. Claude·Codex 공용.
---

# ax-wayfinder-renew — 바뀐 노드를 지도에 반영하고 다시 확인한다

## 목차

- 개요
- 사용 예
- 1. 도구
- 2. 무엇이 다른지 정한다
- 3. 전후를 보이고 적용한다
- 4. 표 하나로 다시 확인한다
- 5. 막히거나 끊겼을 때

## 개요

정본: `~/ax-cluster/master/skills/ax-wayfinder-renew/SKILL.md` · 일감 `#1400` · 본체 `master/wayfinder_renew.py`

Root 지도를 보고 다음 노드를 정한다. 노드의 일감만 고치고 지도를 그대로 두면 이미 버린 내용으로 판단하게 된다.
그래서 일감과 지도의 제목이 다르면 노드 등록·선점·분산 발주가 막힌다. 이 스킬이 그 차이를 맞춘다.

본문이나 요약만 바뀐 것은 도구가 알아채지 못한다. 일감 내용을 크게 바꿨으면 제목이 같아도 이 스킬을 쓴다.

## 사용 예

    「이 노드 내가 원하던 게 아니야」
    「노드 내용 바꾸자」
    「지도 갱신해」
    「이름 바꾼 게 지도에 안 됐어」
    「/ax-wayfinder-renew」

## 1. 도구

    ax-projects:wayfinder_status_tool(root_id)                                   지금 지도와 제목 차이 (읽기)
    ax-projects:wayfinder_renew_propose_tool(root_id, node_id, title, summary, description, reason)   전후 보기 (쓰기 0)
    ax-projects:wayfinder_renew_apply_tool(root_id, proposal, user_answer)       적용 (사람 게이트)
    ax-projects:wayfinder_renew_review_tool(root_id, rows, confirm, user_answer) 재검증 표 (사람 게이트)
    ax-projects:wayfinder_rework_tool(root_id, node_id, reason, owner, user_answer)   틀린 노드 다시 열기 (사람 게이트)

## 2. 무엇이 다른지 정한다

1. `ax-projects:wayfinder_status_tool` 로 지도와 `check.title_gaps` 를 보고, 그 노드 일감의 본문과 노트를 읽는다.
2. 원하던 것과 무엇이 다른지 사용자와 이야기해 새 제목, 지도에 적을 요약 한 줄, 필요하면 새 본문을 정한다.
   일감을 이미 고쳤으면 제목은 비워 두고(일감 제목을 쓴다) 요약이 새 내용과 맞는지 꼭 본다.
3. 바꿀 것이 노드 하나가 아니라 목적지면 여기서 멈추고 `ax-wayfinder` 10절(골 재지정)로 간다.

## 3. 전후를 보이고 적용한다

1. `ax-projects:wayfinder_renew_propose_tool` 을 부른다. `description` 은 일감 본문에서 사람이 쓴 앞부분만 바꾼다.
   노드 표지와 스펙·플랜은 그대로 남는다(`kept_sections`). 스펙까지 새로 써야 하면 적용한 뒤 그 일감에서 `ax-plan`
   인터뷰로 한다.
2. 응답의 `issue`·`map` 전후와 `reverify`(재검증으로 돌아갈 완료 노드)를 사용자에게 보이고 동의를 받는다.
3. `ax-projects:wayfinder_renew_apply_tool` 에 `proposal` 을 그대로, `user_answer` 에 동의 원문을 준다. 일감과 지도가 함께
   바뀌고 완료 노드가 모두 재검증이 된다. 닫힌 일감은 다시 열리지 않는다. 이유와 전후는 Root 노트에 남는다.

## 4. 표 하나로 다시 확인한다

1. `ax-projects:wayfinder_renew_review_tool(root_id)` 로 볼 노드를 받는다.
2. 노드마다 일감의 결론과 근거를 읽고, 바뀐 내용 아래에서도 맞는지 판정 초안을 만든다. 읽지 않은 노드를 맞다고 적지
   않는다. 근거에는 확인한 리포트·커밋·일감 노트를 적는다.
3. 노드 · 결론이 아직 맞나 · 근거를 표 하나로 보인다. 판정은 사용자가 정한다. 사용자가 고친 판정으로 바꾼다.
4. 동의를 받으면 같은 행으로 `confirm=True` 와 `user_answer` 를 준다. 맞는 노드는 한 번에 완료로 돌아간다.
5. 틀린 노드는 재검증에 남는다. 무엇을 고칠지 정하고 동의를 받아 `ax-projects:wayfinder_rework_tool` 로 그 일감을 다시
   연 뒤 `ax-plan` 으로 진행한다.
6. 응답의 `next` 로 다음 행동을 안내한다. 노드 등록은 `ax-wayfinder` 4절의 제안과 동의를 거친다.

## 5. 막히거나 끊겼을 때

- `step` 이 있는 실패 — 어디까지 썼는지(`issue_written`) 보고하고, 같은 `proposal` 로 다시 적용하면 남은 쓰기만 한다.
- 「제안 뒤 바뀌었다」 — 그 사이 일감이나 지도가 바뀐 것이다. 전후 보기부터 다시 한다.
- 분산으로 워커가 작업 중인 노드 — 검수가 끝난 뒤 갱신한다.
- 정지·재시작 중인 지도 — 골 재지정 절차가 모든 노드를 다시 보므로 그 절차를 먼저 끝낸다.
- 그 밖의 거절은 사유를 그대로 보이고 묻는다. 지도를 손으로 고치지 않는다.
