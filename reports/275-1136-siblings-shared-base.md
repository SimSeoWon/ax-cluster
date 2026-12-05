# 275 — #1136 건강도 형제 기준: 완전 일치 ∪ 공통 기반 클래스 (⑤)

웨이파인더 #1117 의 작업 노드. #1130 판정표 ⑤(`siblings_of` 부모 완전 일치)를 고친다.

## 실측 (ModularStage 클래스 지도 1806, 읽기만)

| 기준 | 형제 0 클래스 | 더해지는 쌍 | 중앙값 / 최대 |
|---|---|---|---|
| 현행 완전 일치 | 168 | — | 16 / 78 |
| **채택: 완전 일치 ∪ 같은 첫 부모(엔진 기반 제외)** | 111 | 2112 | 21 / 78 |
| 엔진 기반 밖 아무 부모(인터페이스 포함) | 106 | 2472 | 21 / 78 |
| 공통 부모만 | 252 | — | 7 / 78 |

인터페이스 공유는 「같은 책임을 겹쳐 진다」는 약한 신호라 뺐다. 공통 부모만 쓰면 `UObject` 단독 자식끼리 형제가 사라져 오히려 나빠진다.

## 결정

- `health_check.ENGINE_BASES = (UObject, AActor, UActorComponent, UUserWidget)`
- `siblings_of`: 형제 = `parents_json` 완전 일치 ∪ `parent`(첫 부모) 같고 그 부모가 ENGINE_BASES 아님.
- `RULE_VERSION` 유지 — 판정 문구 해시이고 문구는 그대로다. 바꾸면 기존 기록 전부 무효·주말 배치 재시작.

## 검증

- test_health_check 40/40 — 완전 일치·첫 부모 공유·엔진 기반만 공유·인터페이스만 공유 4경우
- 실물 읽기: `UMSWidgetEventHUDWidget` 형제에 `UMissionInfoHUDWidget` 실림(종전 0)
- sweep 262파일 13723/13723 · unittest 742/742 · 실패 0 · 운영 쓰기·상용 LLM 0

최종 결과는 Redmine #1136 마감 노트.
