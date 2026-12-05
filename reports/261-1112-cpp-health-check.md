# #1112 건강도 검사 — 언리얼 C++ 클래스

`#1111` 의 검사는 파이썬만 봤다. 이제 게임 프로젝트의 C++ 도 같은 기준(0~1 예측, 0.6 이상 「의심」, 확정은 사람만)으로 본다.

## 바꾼 것

- `7d80d2b` T1 — 헤더와 구현을 한 대상으로 묶는다(`Public/`·`Private/` 로 갈라 둔 것도). 한쪽만 바뀌어도 오래된 기록이다.
  CP949 파일도 읽는다. 크기·복잡도·중복·로그 수치와, 같은 부모를 둔 클래스의 함수 목록을 근거로 준다.
- 주말 검사는 `batch.weekly_health: true` 인 프로젝트만 돈다. 종전 기본값은 켜짐이라 ModularStage 를 마운트하면 저절로 돌 수 있었다.
- 판단 기준에 C++ 안내가 들어가 `RULE_VERSION` 이 바뀌었다. 파이썬 파일의 이전 기록도 다시 검사해야 쓰인다.

같은 부모의 클래스가 많은 것은 의심 근거가 아니다(사용자 설명). 맡은 일이 겹칠 때만 의심한다.

## 시범 검사 — ModularStage 10개 (agy 10회, 400초)

| 예측 | 클래스 | 고를 때 예상 |
|---|---|---|
| 0.95 | `WNDLocalCharacter` · `WNDEnvironmentConservation` | 심함 |
| 0.8 | `MapEditSettingsCustomization` | 심함 |
| 0.7 | `WNDUIViewManager` · `MapEditActor` | 심함 |
| 0.65 | `AlphaManager_Dialog` (`WNDDialogManager` 와 맡은 일이 겹침) | 정상 |
| 0.6 | `Beacon` | 정상 |
| 0.3 | `WNDAchieve` · `MissionPropsComponent_Spawner` | 정상 |
| 0.1 | `MissionTask_Annihilation` | 정상 |

예상과 다른 둘은 코드로 확인했다. 두 대화 매니저는 따로 있고 둘 다 대화 그룹을 재생한다. `Beacon` 은 프리팹을 지정하는 값이 둘이다.
사용자는 결과가 쓸 만하다고 판정했다.

절반 넘게 주석인 C++ 파일이 502개다. 사용자에 따르면 엔진을 바꾼 뒤 주석으로 남긴 코드일 것이다. 아직 고치지 않았다.

## 플랜 제안 알림

`AlphaManager_Dialog.cpp` 를 대상으로 한 제안에서 의심 알림과 세 방식 질문이 나왔다. Redmine 에는 쓰지 않고 조회만 실제로 했다.
마운트는 두 번 잠시 ModularStage 로 바꿨고 배달 없이 AXCluster 로 되돌렸다.

## 검사

| 검사 | 결과 |
|---|---|
| `test_health_check` · `test_batch` | 26건 OK · 98/98 |
| 전수(`master.sweep`) | 13652/13652 · unittest 719/719 · 실패 0 |
| AXCluster 공식 통합 | rc 0 |
