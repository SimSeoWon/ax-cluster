# #1113 건강도 검사 — 주제로 말하면 바로 검사

「미션 시스템 코드베이스 상태 확인해」처럼 말하면 관련 클래스를 모아 검사한다. 주제가 없으면 수치가 기준을 넘은 것 전체다.

## 바꾼 것

- `c80d705` T1 — `python -m master.health_check find <프로젝트> "<주제>"` 가 검사할 대상과 예상 호출 수를 보인다(모델 호출 없음).
  검색으로 찾은 클래스에, 검색이 3분의 1 이상 찾은 온톨로지 영역의 나머지 클래스를 더한다. 검사 뒤 바뀌지 않은 것은 뺀다.
  말로 부르는 마스터 스킬 `ax-health` 를 더했다.
- 결과를 대상마다 바로 기록한다. 중단돼도 끝난 것은 남고, 다시 찾으면 남은 것만 나온다. 결과는 심한 순서로 나온다.

`.33` 에서 부르기와 사람의 확정은 P3, 웹 화면은 P2 다.

## ModularStage 「미션 시스템」

대상 40개 가운데 2개는 이미 검사했다. 사용자가 5개를 빼고 33개를 검사하기로 했다(agy 33회와 중단된 1회).

| 예측 | 클래스 |
|---|---|
| 0.75 | `MissionTask_SetCamera` |
| 0.7 | `EditorView_InGameTaskEditor` · `EditorView_SpawnMonsterTaskEditor` |
| 0.65 | `EditorView_SpawnObjectTask` |
| 0.6 | `AlphaManager_Mission` · `AlphaUIHUD_Mission` · `MissionTask_PlayDialog` · `EUW_InGameTaskEditor` |
| 0.5 이하 | 나머지 25개 |

11:37 정시 배치가 게임 프로젝트에서 돌지 않게 11:36 에 멈추고 마운트를 되돌렸다. 배치가 끝난 뒤 남은 2개를 이어서 했다.
같은 주제로 다시 찾으면 검사한 35개는 나오지 않고, 뺀 5개만 나온다.

## 발견한 기존 버그

전수 검사에서 `test_review_range` 가 한 번 실패했다. 커밋 해시에 429 가 들어가면 리뷰 큐가 실패를 사용량 한도로 분류한다.
이번 변경과 무관해 사용자 결정으로 #1114 에 등록했다. 다시 돌린 전수 검사는 통과했다.

## 검사

| 검사 | 결과 |
|---|---|
| `test_health_check` · `test_batch` · `test_skill_conventions` | 28건 OK · 98/98 · 55/55 |
| 전수(`master.sweep`) | 13653/13653 · unittest 721/721 · 실패 0 |
| AXCluster 공식 통합 | 235건 OK |
