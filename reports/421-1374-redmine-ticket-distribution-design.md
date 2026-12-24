# 421 — #1374 분산 작업의 지시를 Redmine 티켓으로 옮기는 설계

- 일감: #1374 (Root #1314) · 첫 설계 d4b0b9e(2026-12-23) · 고친 기준 e3b4ab4(2026-12-24) · 코드 변경 없음
- 앞선 자료: 리포트 420(#1373). 그 결론의 「등록 못 옮김」은 골조를 그대로 유지한다는 전제였고, 이 리포트가 대신한다.
- 상태: **사용자 확정 2026-12-23** — 작업 타입과 비교 5가지를 추천대로 정했다. **2026-12-24 에 다섯 번 고쳤다** — 그 뒤 일감에서 바뀐 결정을 넣었다. 무엇이 바뀌었는지는 바로 아래에 있다.

## 2026-12-24 에 고친 것

| 부분 | 처음 설계 | 지금 | 정한 곳 |
|---|---|---|---|
| 첫 사이클 | 바로 본문을 채운다 | 클래스가 둘 이상이면 선언만 만드는 0단계를 먼저 할지 정한다 | #1396 |
| 골조 | 요청자가 코드로 올린다 | AXCluster 는 올리지 않는다. 등록이 시작 리비전에서 분산작업 브랜치를 만든다 | #1387 |
| 나누는 단위 | 조각마다 하위 티켓 | 서로 관계 있는 조각은 한 티켓으로 묶는다 | #1387 |
| 코드에 남기는 것 | 항목 번호 표식 | 남기지 않는다. 지시는 티켓에만 있다 | #1386 |
| 태스크 브랜치 | 워커가 만든다 | 파견할 때 마스터가 만든다 | #1386 |
| 사이클 취소 | 골조를 되돌리는 커밋을 더한다 | 올린 골조가 없으므로 머지하지 않으면 된다 | #1387 |
| 분산작업 브랜치 | 사이클마다 다룬다고만 적었다 | 첫 사이클에 한 번 만들고, 사이클마다 머지해 전진시킨다. 다음 사이클은 그 끝에서 시작한다 | #1405 · #1412 |
| 확인하는 때 | 워커가 커밋하기 전에 마스터가 검사한다 | 모든 티켓이 끝난 뒤 분산작업 브랜치에 머지하면서 한 번 확인한다. 커밋 전에는 검사하지 않는다 | #1412 |
| 문제 있는 조각 | 머지를 멈추고 다음 머지에 다시 쓴다 | 그 태스크 브랜치만 버리고 나머지를 머지한다 | #1412 |
| 머지한 사이클 | 올리기 전에만 취소한다 | 고른 사이클이 끝난 때의 내용으로 되돌리는 커밋을 더할 수 있다 | #1422 |
| 브랜치 정리 | 머지하거나 버릴 때마다 지운다 | 메인 브랜치에 적용한 뒤 한 번에 지운다 | #1422 |
| 브랜치 이름 | 여러 이름을 섞어 썼다 | 메인 브랜치 · 분산작업 브랜치 · 태스크 브랜치 셋이다 | #1422 |
| 남은 일 | 검사와 사이클 전체 | 다음 사이클, 머지할 때의 확인, 되돌리기까지 됐다. AXCluster 실제 작업으로 확인했다. 언리얼은 방식을 정했고 구현이 남았다 | #1405 · #1412 · #1422 · #1430 · #1452 |

브랜치 이름은 이렇게 쓴다(사용자 2026-12-24). **메인 브랜치**는 프로덕션(`main`), **분산작업 브랜치**는 Root 티켓이 관리하는 원격
브랜치, **태스크 브랜치**는 워커의 원격 브랜치다. 4절 예시만 옮길 때의 옛 칸 이름을 그대로 둔다. 지금 코드는 옛 이름도 읽는다.

**언리얼도 같은 흐름으로 한다**(#1452). `.33` 은 골조를 만들지 않고 UHT 검사도 하지 않는다. 확인과 머지, 빌드는 `.33` 이 한다. 아직 구현하지 않아
지금은 옛 골조 방식으로 돈다. 구현 순서는 리포트 437 에 있다. 아래에서 골조를 말하는 곳은 과거 예시다.

## 결론

기존 분산작업 사이클은 유지하고, **지시와 결정을 적는 자리를 Redmine 으로 옮긴다.** 부모 일감은 작업 전체와 사이클 기록을, 하위 일감은 워커 한 명이 할 일을 담는다. 지시문은 코드에 적지 않는다. 클래스가 둘 이상이면 선언만 만드는 0단계를 먼저 돌고, 다음 사이클에서 안쪽을 채운다. 분산작업 브랜치 하나가 사이클마다 전진한다. 워커는 태스크 브랜치에 바로 커밋하고, 확인은 머지할 때 한 번 하며, 문제 있는 태스크 브랜치는 버린다. 티켓 발행과 git 처리는 한 벌로 만들어 웨이파인더와 함께 쓴다.

## 1. 4단계 흐름

| 단계 | 종류 | 누가 | 어디서 | 일감에 적는 것 | 실패하면 |
|---|---|---|---|---|---|
| 요청 | AXCluster | 요청자 세션 | .57 | 부모 일감: 원 요청·시작 리비전·분산작업 브랜치·전체 계획·사이클 1 | 등록 전 검사에서 막히면 아무것도 만들지 않고 사유를 보인다 |
| 요청 | 언리얼 | 요청자 세션 | .33 | 부모 일감: 원 요청·시작 리비전·분산작업 브랜치·전체 계획·사이클 1 | 등록 전 검사에서 막히면 아무것도 만들지 않고 사유를 보인다 |
| 나누기 | AXCluster | 마스터 서비스 | .57 | 하위 일감: 작업 항목·인터페이스·처리 순서·기준 브랜치와 리비전·태스크 브랜치 이름 | 하나라도 발행에 실패하면 파견하지 않고 이어서 발행한다 |
| 나누기 | 언리얼 | 마스터 서비스 | .57 | 하위 일감: 작업 항목·인터페이스·처리 순서·기준 브랜치와 리비전·태스크 브랜치 이름 | 하나라도 발행에 실패하면 파견하지 않고 이어서 발행한다 |
| 작업 | AXCluster | 워커 | .2 · .43 · .33(AXCluster 폴더) | 하위 일감 노트: 착수·결과 요약·커밋 범위 | 워커가 일을 끝내지 못하면 티켓 노트에 사유를 적고 다시 맡긴다. 한도를 넘으면 실패로 끝내고 머지할 때 보인다 |
| 작업 | 언리얼 | 워커 | .2 · .43 | 하위 일감 노트: 착수·결과 요약·커밋 범위 | 워커가 일을 끝내지 못하면 티켓 노트에 사유를 적고 다시 맡긴다. 한도를 넘으면 실패로 끝내고 머지할 때 보인다 |
| 머지 | AXCluster | 요청자 세션과 사용자 | .57 | 부모 일감: 머지·확인 결과, 사용자 의견, 결정, 다음 기준 리비전. 하위 일감: 버린 브랜치의 이유와 커밋 번호 | 문제 있는 태스크 브랜치는 버리고 나머지를 머지한다. 이어서 고칠지 이전 사이클을 취소할지는 사용자와 정한다 |
| 머지 | 언리얼 | 요청자 세션과 사용자 | .33 | 부모 일감: 머지·빌드 결과, 사용자 의견, 결정, 다음 기준 리비전. 하위 일감: 버린 브랜치의 이유와 커밋 번호 | 문제 있는 태스크 브랜치는 버리고 나머지를 머지한다. 이어서 고칠지 이전 사이클을 취소할지는 사용자와 정한다 |

순서는 이렇다.

1. **요청.** 부모 일감을 만들고, 시작 리비전에서 분산작업 브랜치를 만든다. 분산작업 브랜치는 첫 사이클에 한 번만 만든다. 골조는 올리지 않는다.
2. **나누기.** 요청자가 넘긴 작업 항목으로 하위 일감을 발행한다. 발행하기 전에 고치거나 지울 대상이 있는지, 새 이름이 이미 있지 않은지, 적은 선언을 읽을 수 있는지 확인한다(#1412). 서로 관계 있는 조각은 한 티켓이 되고 처리 순서를 적는다. 모두 발행된 뒤에만 파견한다.
3. **작업.** 마스터가 분산작업 브랜치의 지금 끝에서 태스크 브랜치를 만들어 파견한다. 워커의 AI 는 티켓을 읽고 작업하고, 정해진 코드가 태스크 브랜치에 바로 커밋·push 한다. 마스터는 커밋 전에 파일을 가져오거나 검사하지 않는다. 결과는 티켓에 남는다.
4. **머지.** 모든 티켓이 끝나면 요청한 곳에서 태스크 브랜치를 임시 폴더에 머지하고 한 번 확인한다. 티켓마다 된 것, 안 된 것, 티켓에 없는데 바뀐 것과 합친 검사 결과를 사용자에게 보인다. 문제 있는 태스크 브랜치는 버리고 나머지를 머지해 분산작업 브랜치를 전진시킨다.

태스크마다 브랜치를 나누는 이유는 샌드박스로 쓰기 위해서다. 문제가 있어도 그 브랜치만 버리면 되므로, 커밋 전에 막을 필요가 없다(사용자 2026-12-24).

**2026-12-24 상태.** 1~4번이 모두 된다. 커밋은 `master/work/ticket_run.py:28`, 티켓별 확인은 `master/work/ticket_check.py:242`, 브랜치 버리기는 `master/work/prefill_close.py:316` 가 한다(#1412). 실패로 끝난 티켓이 있으면 그것을 버려야 나머지를 머지할 수 있다.

언리얼도 이 흐름을 따른다(#1452). 다른 것은 셋이다. 확인과 머지를 `.33` 이 하고, 모두 합친 뒤 언리얼로 한 번 빌드하고, 마스터는 Redmine 기록만 한다.

설계할 때 코드와의 차이는 셋이었다. 항목이 없는 작업은 지금도 이 방식이다. 등록 일감(`master/task_queue/logic_cleanup.py:211`)은 브랜치 이름과 진행 방식만 적고, 조각별 일감이 없다. 워커 지시문은 코드 주석을 읽으라고 한다(`master/work/runner.py:105`). 앞의 둘은 항목이 있는 작업에서 해결됐다(#1381 · #1386). 태스크 브랜치는 마스터가 미리 만들어 push 하며 티켓 작업도 그대로다(`master/work/subbranch.py:82`).

### 0단계와 다음 사이클 (AXCluster)

| 사이클 | 하는 일 | 티켓을 나누는 기준 | 머지하기 전 | 상태 |
|---|---|---|---|---|
| 0단계 | 클래스와 서로 부르는 함수의 선언만 만든다. 함수 안쪽은 비운다 | 관계 있는 클래스는 한 티켓 | 사용자가 선언 목록을 보고 승인한다 | 된다(#1396) |
| 다음 사이클 | 0단계가 머지된 지점에서 함수 안쪽을 채운다 | 클래스마다 한 티켓 | 사용자가 머지·검사 결과를 보고 정한다 | 된다(#1405) |

- **언제 쓰나:** 새로 만들거나 고칠 클래스가 둘 이상이면 제안하고, 쓸지는 사용자가 정한다. 클래스가 하나면 바로 작업한다.
- **무엇을 미리 정하나:** 클래스가 서로 무엇을 요청하고 돌려받는지, 티켓을 어떻게 나눌지를 인터뷰에서 정한다. 워커는 사용자에게
  묻지 못하므로 등록 전에 티켓 초안을 보고 확정한다.
- **왜 두 번으로 나누나:** 선언이 먼저 머지돼 있으면 클래스끼리 서로 기다리지 않고 따로 채울 수 있다.
- 0단계와 다음 사이클은 지금 파이썬 파일만 받는다. 언리얼의 `.h` · `.cpp` 는 리포트 437 의 U1 에서 받게 한다.
- **그다음 사이클:** 분산작업 브랜치의 끝에서 시작해 기능을 더하거나 고친다. 함수 안쪽을 채우는 일만 하는 것이 아니다.

## 2. 사이클이 끝났을 때

머지 결과(성공·충돌·빌드 실패)를 보인 뒤 사용자와 이야기해 정한다. 자동으로 정하지 않는다.

| 상황 | 사용자가 고르는 것 | 분산작업 브랜치 | 다음 사이클 기준 |
|---|---|---|---|
| 만족 | 마감 또는 다음 작업 | 머지 결과를 올린다 | 올린 리비전 |
| 일부 조각에 문제가 있음(충돌·검사 실패·티켓과 다름) | 어느 태스크 브랜치를 버릴지 | 버린 것을 빼고 다시 합쳐 확인한 뒤 올린다 | 올린 리비전. 버린 일은 새 티켓으로 다시 낸다 |
| 모든 조각을 버림 | 왜, 어떻게 다시 할지 | 올리지 않는다. 사이클은 「취소」다 | 분산작업 브랜치의 지금 끝(그 사이클의 시작 리비전과 같다) |
| 불만족 — 이어서 고치기 | 무엇을 어떻게 고칠지 | 머지 결과를 올린다 | 올린 리비전 |
| 불만족 — 이번 결과를 올리지 않기 | 왜, 어떻게 다시 할지 | 올리지 않는다 | 그 사이클의 시작 리비전 |
| 불만족 — 이미 머지한 사이클 되돌리기 | 어느 사이클로 돌아갈지, 왜 | 되돌리는 커밋을 더한다 | 되돌린 커밋 |

지금 전진 함수도 승인 전에는 올리지 않고(`master/work/review.py:1833`) 빌드가 통과하지 않으면 거절한다(`master/work/review.py:1837`). 묻는 시점을 그 사이에 두면 머지 결과는 되돌릴 일이 없다. 분산작업 브랜치에 미리 올린 골조가 없으므로 취소할 때 되돌릴 커밋도 없다.

**버리기:** 고른 태스크 브랜치를 머지에서 빼고, 하위 티켓에 커밋 번호와 이유를 적어 닫는다. 브랜치는 그대로 남는다(#1422). 실패로 끝난 티켓도 같은 방법으로 버린다(#1412).

**되돌리기:** 이미 머지한 사이클은 `master/work/cycle_revert.py:143` 가 되돌린다(#1422). 고른 사이클 뒤에 머지한 것을 모두 되돌리는
커밋을 분산작업 브랜치에 push 하고, Root 티켓의 사이클을 「되돌림」으로 적는다. 하위 티켓은 닫힌 채 노트를 붙인다.

**정리:** 태스크 브랜치는 머지하거나 버리거나 되돌려도 남고, 이름은 Root 티켓에 적힌다. 사용자가 메인 브랜치에 적용한 뒤 정리를
시키면 `master/work/branch_clean.py:125` 가 분산작업 브랜치까지 한 번에 지운다. 메인 브랜치에 없는 커밋은 마스터 저장소의
`refs/ax/pruned/` 에 남긴다(#1422).

부모 일감에는 사용자 의견 원문과 결정을 적는다. 다음 하위 티켓은 그 의견에서 나오고, 티켓마다 어느 의견 때문인지 적는다. 하위 티켓은 이때 닫는다. 머지했으면 완료로, 버렸으면 사유를 적고 닫는다. 취소해도 부모 일감은 그대로 쓴다. 다음 사이클은 앞 사이클이 「완료」이거나(#1405) 모두 버려 「취소」됐거나(#1412) 되돌렸을 때(#1422) 열린다. 예전에는 취소하면 새 일감으로 다시 등록해야 했다(#801 → #802).

## 3. 작업 항목 — 타입과 대상

티켓에는 파일의 모든 함수가 아니라 **이번에 작업할 대상만** 항목으로 적는다.

| 타입 | 적는 것 | 머지할 때 확인 |
|---|---|---|
| 신규 | 선언, 할 일, 최소 본문 | 그 이름이 있고 선언이 티켓과 같다. 0단계면 함수 안쪽이 비어 있고, 채우는 사이클이면 빈 함수가 남지 않는다 |
| 수정 | 바꿀 점, 유지할 점 | 대상 범위가 바뀌었다. 선언은 항목이 바꾸라고 한 것만 다르다 |
| 제거 | 지울 이름, 함께 고칠 호출부 | 그 이름이 없고 저장소에 남은 호출이 없다 |

- 확인은 커밋된 내용을 Git 에서 읽어서 한다. 어긋난 것은 사용자에게 보이고, 그 브랜치를 버릴지는 사용자가 정한다.
- 티켓에 없는데 바뀐 함수·클래스·상수도 함께 보인다.
- 파이썬 파일은 모두 된다(#1396 · #1405 · #1412). 파이썬이 아닌 파일은 항목과 대조하지 않는다.
- **이름이나 인자를 바꾸는 일도 「수정」 항목으로 적는다.** 처음에는 요청자가 골조에서 바꾸기로 했으나 이제 골조를 올리지
  않는다. 커밋 전 검사(층1)가 이런 변경을 막았으나(리포트 426) #1412 에서 티켓 작업의 커밋 전 검사를 없애 풀렸다. 호출부는 같은 티켓에 넣는다.
- **대상 종류를 함께 적는다**: 함수 · 클래스 · 구간(import, 상수, 문서 문자열, 검사 절). 4절 예시의 항목 13개 중 10개가 함수도 클래스도 아닌 구간이었다.
- **제거는 티켓에 적힌 이름만 한다.** 적히지 않은 삭제는 머지할 때 보인다. 지금 검사는 선언 삭제를 모두 막는다(`master/work/pyskel.py:72` · `master/work/skeleton.py:176`). 그래서 #734 첫 작업의 두 조각이 모두 막혔고, 당시에는 「삭제는 요청자가 골조에서 한다」로 피했다.
- 제거 항목의 호출부는 같은 티켓에 넣는다. 다른 티켓과 나뉘면 합치기 전까지 코드가 깨져 있고, 하나만 버릴 때도 문제가 된다.

## 4. 티켓 양식과 예시

과거 작업 #734 를 새 양식으로 옮겼다. 첫 작업이 취소되고 다시 등록된 이력이 있어 사이클 기록까지 보인다. 실제 티켓은 발행하지 않았다.

### 부모 일감

- 요청: 쓰지 않는 MCP `get_code` 도구와 `generate.dispatch` 를 지운다(#734, 사용자 결정 2026-10-05).
- 프로젝트: AXCluster · 요청한 곳: .57
- 시작 리비전: `730e89cc2143ed2da69719b7cc2a9431491be591`
- 분산작업 메인 브랜치: `task/20261011_1224_734_mcp_get_code_generatedispatch_e2c2b8e6/base` (두 번째는 새 등록이라 `task/20261011_1233_734_get_code_generatedispatch_796525b3/base`)

### 사이클 결정 기록

| 사이클 | 골조 리비전 | 결과 | 사용자 의견 | 결정 | 다음 기준 |
|---|---|---|---|---|---|
| 1 | `8be9c00` | 두 조각 모두 선언 삭제 검사에 막힘 | 「1번으로 취소하고 재등재해」 | 이전 사이클 취소 — 삭제는 요청자가 골조에서 하고 워커는 뒷정리만 한다 | `730e89c` |
| 2 | `f258ae3` | 머지 2건, 통합 검사 통과 | 「734 전진하고 finalize 해」 | 만족 — 마감 | `254f654` |

### 사이클 1

#### 하위 티켓 1-1 — remove_get_code_surface

- 기준 원격 브랜치: `task/20261011_1224_734_mcp_get_code_generatedispatch_e2c2b8e6/base`
- 기준 리비전: `8be9c00e4b93e3c8c20e631802a91904c6631284`
- 작업 브랜치: `task/20261011_1224_734_mcp_get_code_generatedispatch_e2c2b8e6/r1/d389e08f`

| 항목 | 타입 | 대상 종류 | 파일 | 대상 |
|---|---|---|---|---|
| A1 | 제거 | 구간 | master/projects/mcp_server.py | `` from ..work.generate import GenerateError, dispatch `` |
| A2 | 제거 | 함수 | master/projects/mcp_server.py | `` def get_code `` |
| A3 | 수정 | 구간 | master/test_mcp_servers.py | `` len(_pj) == 39 `` |

- **A1 할 일:** 이 import 줄을 지운다. `get_code` 말고 쓰는 곳이 없는지 먼저 검색해 확인한다.
- **A2 할 일:** `get_code` 도구를 데코레이터까지 지운다. 모듈 머리말의 `get_code` 목록 줄도 지운다.
- **A3 할 일:** 기대값을 38 로 바꾸고 메시지에 「get_code 철거 2026-10-11 #734」를 덧붙인다. 필수 도구 목록에서 `get_code` 를 빼고, `"get_code" not in _pj` 를 확인하는 check 하나를 더한다.
- **지킬 것:** 다른 도구와 응답 모양은 바꾸지 않는다.
- **배경:** 층2 의 실전 입구는 `wcommit`(#696) 하나다. 그래서 `get_code` 와 그 유일한 호출 대상 `generate.dispatch` 를 지운다.

#### 하위 티켓 1-2 — remove_generate_dispatch

- 기준 원격 브랜치: `task/20261011_1224_734_mcp_get_code_generatedispatch_e2c2b8e6/base`
- 기준 리비전: `8be9c00e4b93e3c8c20e631802a91904c6631284`
- 작업 브랜치: `task/20261011_1224_734_mcp_get_code_generatedispatch_e2c2b8e6/r1/ca8e428c`

| 항목 | 타입 | 대상 종류 | 파일 | 대상 |
|---|---|---|---|---|
| B1 | 제거 | 함수 | master/work/generate.py | `` def dispatch `` |
| B2 | 제거 | 클래스 | master/work/generate.py | `` class Dispatch `` |
| B3 | 수정 | 구간 | master/work/generate.py | `` 마스터 ④ 층2 상용 모델 문법·API 검사 `` |
| B4 | 수정 | 구간 | master/work/__init__.py | `` "CODER", "Dispatch" `` |
| B5 | 수정 | 구간 | master/test_work.py | `` [20] 생성 → 층2 → 인계 `` |
| B6 | 수정 | 구간 | master/test_usage_cli_paths.py | `` ④ 층2 — `generate.dispatch` `` |

- **B1 할 일:** `dispatch` 함수를 통째로 지운다.
- **B2 할 일:** `Dispatch` 데이터클래스를 지운다. 그 뒤 쓰이지 않게 된 import(`verify_files`·`Verdict` 등)만 정리하고, 다른 이름이 쓰면 남긴다.
- **B3 할 일:** 모듈 설명의 ④ 서술을 「생성까지만 — 층2 는 wcommit(#696)」로 고친다.
- **B4 할 일:** import 와 `__all__` 에서 `Dispatch`·`dispatch` 를 뺀다. 나머지 이름은 그대로 둔다.
- **B5 할 일:** import 에서 `dispatch` 를 빼고 `dispatch(...)` 를 부르는 검사 절([20]~[22])을 지운다. `generate`·`build_prompt`·`strip_fence` 검사는 남긴다. 빈 컨텍스트 거절은 `generate(...)` 가 GenerateError 를 내는지로 확인한다.
- **B6 할 일:** `generate.dispatch` 대신 `usage.sink(gp.usage_log, source="layer2", task_id=…)` 안에서 `layer2_verify.verify_files` 를 직접 부른다. 확인하는 사실은 그대로다(layer2 한 줄·lane agy·task_id, agy 실패 때 두 줄). 브로커 caller 는 지우고 머리말 3번 줄도 고친다.
- **지킬 것:** `generate`·`build_prompt`·`call_broker`·`unload_model`·`strip_fence`·`DEFAULT_BROKER`·`CODER`·`GenerateError`·`Generated` 는 다른 경로가 쓰므로 이름과 형식을 바꾸지 않는다.
- **배경:** #734 사용자 결정 2026-10-05: `dispatch` 와 `Dispatch` 를 지운다.

### 사이클 2 — 사이클 1 결정에 따라 다시 나눔

#### 하위 티켓 2-1 — mcp_tool_count_after_get_code

- 기준 원격 브랜치: `task/20261011_1233_734_get_code_generatedispatch_796525b3/base`
- 기준 리비전: `f258ae397369c621067cb0c0c85da11c2a6ff47f`
- 작업 브랜치: `task/20261011_1233_734_get_code_generatedispatch_796525b3/r1/5ae107ed`

| 항목 | 타입 | 대상 종류 | 파일 | 대상 |
|---|---|---|---|---|
| A1 | 수정 | 구간 | master/test_mcp_servers.py | `` len(_pj) == 39 `` |

- **A1 할 일:** 기대값을 38 로 바꾸고 메시지에 「get_code 철거 2026-10-11 #734」를 덧붙인다. 필수 도구 목록에서 `get_code` 를 빼고, `"get_code" not in _pj` 를 확인하는 check 하나를 더한다.
- **지킬 것:** 다른 검사와 출력 형식은 바꾸지 않는다.
- **배경:** `get_code` 도구와 `generate.dispatch` import 는 요청자가 골조에서 이미 지웠다. 도구는 38종이다.

#### 하위 티켓 2-2 — generate_dispatch_leftovers

- 기준 원격 브랜치: `task/20261011_1233_734_get_code_generatedispatch_796525b3/base`
- 기준 리비전: `f258ae397369c621067cb0c0c85da11c2a6ff47f`
- 작업 브랜치: `task/20261011_1233_734_get_code_generatedispatch_796525b3/r1/7ce16ffa`

| 항목 | 타입 | 대상 종류 | 파일 | 대상 |
|---|---|---|---|---|
| B1 | 수정 | 구간 | master/work/generate.py | `` 마스터 ④ 층2 상용 모델 문법·API 검사 `` |
| B2 | 수정 | 구간 | master/test_work.py | `` [20] 생성 → 층2 → 인계 `` |
| B3 | 수정 | 구간 | master/test_usage_cli_paths.py | `` ④ 층2 — `generate.dispatch` `` |

- **B1 할 일:** 모듈 설명의 ④ 서술을 「생성까지 — 층2 는 wcommit(#696)」로 고친다. `dispatch` 삭제로 쓰이지 않게 된 import(`verify_files`·`Verdict`·`field` 등)를 지우고, 다른 이름이 쓰면 남긴다.
- **B2 할 일:** import 에서 `dispatch` 를 빼고 `dispatch(...)` 를 부르는 검사 절([20]~[22])을 지운다. `generate`·`build_prompt`·`strip_fence` 검사는 남긴다. 빈 컨텍스트 거절은 `generate(...)` 가 GenerateError 를 내는지로 확인한다.
- **B3 할 일:** `generate.dispatch` 대신 `usage.sink(gp.usage_log, source="layer2", task_id=…)` 안에서 `layer2_verify.verify_files` 를 직접 부른다. 확인하는 사실은 그대로다(layer2 한 줄·lane agy·task_id, agy 실패 때 두 줄). 브로커 caller 는 지우고 머리말 3번 줄도 고친다.
- **지킬 것:** 남은 선언은 이름과 형식을 바꾸지 않는다.
- **배경:** `Dispatch`·`dispatch` 는 요청자가 골조에서 지웠다. 층2 의 실전 입구는 `wcommit`(#696) 하나이고 이 모듈은 생성까지만 한다.

예시는 당시에 나눈 그대로 옮겼다. 3절 규칙대로라면 사이클 1 은 티켓 하나였어야 한다. 1-1 이 지우는 import 가 1-2 가 지우는 `dispatch` 의 호출부이기 때문이다. 한 티켓으로 묶고 제거 타입을 썼다면 선언 삭제 검사에는 막히지 않는다.

## 5. 공용 함수의 경계

| 공용으로 만들 것 | 지금 있는 곳 | 옮길 호출자 | 남겨 둘 차이 |
|---|---|---|---|
| 하위 일감 발행(부모 연결·표지·중복 방지) | `master/wayfinder.py:974` · 바닥은 `master/redmine.py:235` | 웨이파인더 선점, 분산 작업 등록 | 본문 양식 |
| 일감 노트·상태 | `master/task_queue/logic_cleanup.py:195` | 분산 작업, 웨이파인더 검수 | 문구와 닫는 조건 |
| 브랜치 만들기(있으면 두고, 없으면 기준에서) | `master/work/subbranch.py:82` · `master/wayfinder_branches.py:103` | 둘 다 | 이름 규칙, 쓰기 가드 확인 |
| 임시 폴더에서 머지·검사·승인 뒤 push | `master/wayfinder_branches.py:174` · `master/work/review.py:407` | 웨이파인더 검수, 분산 작업 전진 | 여러 조각을 한 번에 모으기, 후보 채택, 재작업 통합 |
| 원격 브랜치 정리(닿는 것만 삭제) | `master/wayfinder_branches.py:279` · `master/work/review.py:1616` | 둘 다 | 어떤 이름이 자기 것인지 |
| 커밋 범위 확인 | `master/issue_span.py:53` | 이미 공용 | — |

- 전진 함수(`master/work/review.py:1668`) 전체를 합치지 않는다. 여러 조각을 모으는 규칙은 분산 작업의 것이고, 그 안의 git 동작만 공용으로 뺀다.
- `review.py` 는 `.33` 에도 배달된다(`master/client/bundle.py:145`). 새 공용 git 모듈도 같이 배달해야 한다.
- 워커가 티켓을 읽는 권한 검사(`master/task_queue/gates.py:67`)는 지금 웨이파인더 일감만 통과시킨다(`master/task_queue/gates.py:89`). 분산 작업의 하위 티켓도 배정을 확인한 뒤 통과시키도록 넓힌다. 읽기 도구(`client/runtime/client_mcp.py:1640`)와 결과 제출(`master/task_queue/routes_wayfinder.py:82`)은 다시 쓴다.

## 6. 주석을 읽던 코드의 처리

코드 안에 `[DOC]`·`[PSEUDO]` 또는 재시도 피드백 태그를 문자열로 쓰는 파일은 25개다(시험 파일 제외).

| 파일 | 지금 하는 일 | 처리 | 방법 |
|---|---|---|---|
| client/runtime/client_mcp.py | 등록·개선요청 도구의 명세 설명 | 바꿈 | 작업 항목 목록(`items`) 칸을 더한다 |
| client/runtime/session1_conductor.py | `.2` 세션 1 의 지시문 사본 | 바꿈 | 티켓을 읽는 지시문으로 runner 와 같이 바꾼다 |
| master/bench_lane_codex.py | 레인 비교 측정 | 그대로 | 과거 측정 도구 — 다시 잴 때 맞춘다 |
| master/bench_layer2.py | 층2 비교 측정 | 그대로 | 과거 측정 도구 |
| master/bench_skeleton.py | 골조 비교 측정 | 그대로 | 과거 측정 도구 |
| master/bench_skeleton_codex.py | 골조 비교 측정 | 그대로 | 과거 측정 도구 |
| master/client/bundle.py | 워커 CLAUDE.md 의 「동의는 이미 났다」 문구 | 문구 | 근거를 주석에서 티켓으로 바꾼다 |
| master/context_synth/review_gen.py | 지워진 주석을 세어 지시 이행을 리뷰 | 바꿈 | 티켓 항목으로 지시 이행을 본다 |
| master/context_synth/review_runner.py | 리뷰 지시문 | 바꿈 | 지워진 주석 대신 티켓 항목을 싣는다 |
| master/layer2_verify.py | 남은 표식을 결함으로 보는 지시문 | 그대로 | 표식이 남아 있어 그대로 맞다 |
| master/task_queue/logic_cleanup.py | 「할 일 없음」 안내문 | 문구 | 티켓 항목이 없다는 말로 바꾼다 |
| master/webui/fixes_page.py | 리뷰 표의 칸 이름 | 문구 | review_gen 의 표 머리와 같이 바꾼다 |
| master/webui/onboarding.py | 절차 안내 화면 | 문구 | 2~4단계 설명을 바꾼다 |
| master/work/generate.py | 본문 생성 지시문 | 바꿈 | 티켓 항목을 재료로 받는다 |
| master/work/infer.py | 추론 지시문·「할 일 없음」 판정·재시도 | 바꿈 | 판정 근거를 티켓 항목 수로 바꾼다 |
| master/work/lanes.py | 레인 지시문 | 바꿈 | 마스터가 티켓 본문을 프롬프트에 넣는다 |
| master/work/layer1.py | 남은 표식·선언 변경 검사 | 그대로 | 티켓 작업은 거치지 않는다(#1412). 티켓 없는 작업은 전과 같다 |
| master/work/pyskel.py | 채워지지 않은 함수 검사(Python) | 바꿈 | 대상 함수를 티켓 항목에서 받는다 |
| master/work/revise.py | 재시도 피드백을 코드 주석으로 커밋 | 바꿈 | 티켓 노트로 남기고 코드 커밋을 없앤다 |
| master/work/runner.py | 워커 지시문 | 바꿈 | 주석 대신 티켓을 읽게 한다 |
| master/work/scope_check.py | 지시 범위 밖 변경 집계 | 바꿈 | 범위를 티켓 항목의 대상에서 구한다 |
| master/work/skeleton.py | 태그 정의·골조 생성 지시문 | 바꿈 | 표식에는 항목 번호만 적게 한다 |
| master/work/skeleton_gate.py | 골조 검사 | 바꿈 | 표식과 티켓 항목이 1:1 인지 본다 |
| master/work/wcommit.py | 변경 없음 판정 | 바꿈 | 티켓 항목이 남았는지로 판정한다 |
| master/work/workmodel.py | 상태 설명 문구 | 문구 | 「할 일 없음」 설명을 바꾼다 |

**2026-12-24 상태.** 표의 「표식」 처리는 하지 않는다. 언리얼도 표식을 쓰지 않기로 했다(#1452). 항목이 있는 AXCluster 작업은 이렇다.

- 바꿨다(#1381 · #1386): 등록 도구, 워커와 `.2` 런처의 지시문, 파견과 재시도, 레인 지시문. 재시도 사유는 코드 주석이 아니라
  티켓에 적는다.
- 거치지 않는다: 골조 만들기와 골조 검사, 「할 일 없음」 판정.
- 티켓 작업에서 뺐다(#1412): 커밋 전의 층1·층2 검사. 대신 머지할 때 티켓 항목과 대조한다(`master/work/ticket_check.py`).
- 아직 티켓을 모른다: `scope_check.py` · `review_gen.py` · `review_runner.py`. 자동 리뷰는 main 에 올라온 커밋만 보므로
  태스크 브랜치와 상관없고, 티켓과 이을지는 안개 F4 에서 정한다.

- 할 일 유무(`master/work/decompose.py:358` · `master/work/infer.py:561`), 남은 표식(`master/work/layer1.py:79`), 빈 함수(`master/work/pyskel.py:118`), 범위(`master/work/scope_check.py:50`)는 모두 티켓 항목에서 대상을 받게 한다.
- 한 파일을 여러 단계로 나누는 `[PSEUDO:N]`(`master/work/decompose.py:153`)은 티켓의 선행 관계로 바꾼다.
- 재시도 피드백은 지금 코드에 주석으로 커밋한다(`master/work/revise.py:325`). 티켓 작업은 티켓으로 옮겨 그 커밋이 없다(#1386).
- 웨이파인더 지시문(`master/work/runner.py:66`)은 이미 티켓을 읽는다. 분산 작업 지시문도 이 방식이다(#1386). 다만 커밋은 AI 가 하지 않는다.
- 레인 모드(`master/work/lanes.py:168`)는 AI 가 도구를 쓰지 못하므로 마스터가 티켓 본문을 넣어 준다.
- 언리얼은 `.h`·`.cpp` 짝을 채우는 단계(`master/work/decompose.py:328`)를 유지하고, 티켓의 파일 칸에도 둘 다 적는다.
- 스킬과 안내 문서도 바꾼다: ax-request(`master/client/skills/ax-request/SKILL.md:285`) · ax-work · ax-infer · ax-advance · ax-review · 프로젝트별 CLAUDE.md 원본.

## 7. 비교와 추천

| 항목 | 추천 | 다른 안 | 이유 |
|---|---|---|---|
| 티켓에 싣는 골조 | **작업 대상의 선언과 최소 본문만 싣고 나머지는 기준 리비전으로 가리킨다** | 파일 골조 전문을 싣는다 / 리비전 링크만 싣는다 | 티켓만 봐도 무엇을 만들지 알 수 있고, 큰 파일을 옮겨 적어 옛 내용이 되는 일을 피한다 |
| 커밋을 하는 쪽 | **워커 컴퓨터에서 정해진 코드가 커밋하고 push 한다** | 워커의 AI 가 커밋하고 push 한다 | 브랜치 이름과 커밋 글을 정해진 코드가 맞춘다. 커밋 전에는 검사하지 않고, 머지할 때 한 번 보고 문제 있는 브랜치를 버린다(#1412) |
| 코드에 남기는 것 | **아무것도 남기지 않는다. 지시는 티켓에만 있다** | 항목 번호만 적은 표식과 오래 남을 이유(`[DOC]`) / 지금처럼 지시까지 남긴다 | 파이썬은 빈 함수를 코드 구조로 가려낼 수 있어 표식이 필요 없다(#1386 · #1396). C++ 은 임시 return 을 `return {};` 로만 써서 가려낸다(#1452) |
| 이전 사이클 취소 | **머지 결과를 올리기 전에 묻고, 취소면 올리지 않는다** | 항상 올린 뒤 되돌리는 커밋을 더한다 / 강제 push 로 시작 리비전으로 되감는다 | 승인 전에는 머지 결과를 올리지 않고 미리 올린 골조도 없어 되돌릴 것이 없다. 강제 push 는 기록을 잃는다 |
| 상태의 기준 | **실행 상태는 큐, 작업 지시와 사람의 결정은 Redmine** | 모두 Redmine / 모두 큐, Redmine 은 사본 | 워커 배정·재시도는 짧은 시간에 여러 번 바뀌어 잠금이 필요하다. 지시와 결정은 사람이 읽고 고치는 곳이 기준이어야 한다 |

- **표식:** AXCluster 와 언리얼 모두 쓰지 않는다(#1452).
- **커밋:** 티켓 작업은 검사 없이 바로 커밋한다(`master/work/ticket_run.py:28`, #1412). 항목 없는 작업은 전처럼 워커에서 브랜치를 만들고(`master/work/wcommit.py:162`) 검사(`master/work/wcommit.py:416` · `master/work/layer1.py:182`)를 통과한 뒤 커밋한다(`master/work/wcommit.py:252`). 태스크 브랜치는 마스터가 먼저 만들어 두고 워커는 그것을 받아 쓴다.
- **상태:** 티켓 본문의 해시를 파견할 때 큐에 남기고, 작업 중에 티켓이 바뀌면 옛 지시로 한 결과임을 머지 때 알린다(아직 만들지 않았고 맡을 노드도 정하지 않았다). Redmine 을 읽지 못하면 그 조각은 파견하지 않는다.

## 8. 정본 7단계에서 바뀔 문구

| 단계 | 지금 | 바꿀 말 |
|---|---|---|
| ② | 골조의 내용물은 주석 작업지시서 | 지시는 작업 항목으로 적는다. 클래스가 둘 이상이면 선언을 만드는 0단계를 쓸지 정한다 |
| ③ | 골조를 분산작업 브랜치에 커밋하고 요청 | 작업 항목으로 등록하면 부모 일감에 시작 리비전과 분산작업 브랜치가 적히고 분산작업 브랜치가 만들어진다 |
| ④ | 태스크 브랜치를 만들어 브랜치와 클래스를 전달 | 관계 있는 조각을 묶어 하위 티켓을 발행하고, 태스크 브랜치와 티켓을 전달 |
| ⑤ | 골조 주석을 읽고 본문을 채운다 | 티켓을 읽고 항목을 처리한 뒤 태스크 브랜치에 바로 커밋하고 결과를 티켓에 남긴다 |
| ⑦ | 버그인지 구조 수정인지 묻고 전진 | 머지하면서 티켓과 대조해 보이고, 문제 있는 태스크 브랜치는 버리고 전진한다. 만족했는지 묻고, 이어서 고칠지 취소할지 정해 부모 일감에 적는다 |

①과 ⑥은 그대로다. 위 표는 AXCluster 와 언리얼에 같다(#1452). 언리얼은 아직 옛 방식으로 돌고, 정본 문서는 구현과 함께 바꾼다. 2026-08-27·09-02 의 「지시서는 골조 주석」 결정은 이 설계가 대신한다.

## 9. 구현 노드와 순서

| 노드 | 할 일 | 종류 | 먼저 끝나야 할 것 | 상태 |
|---|---|---|---|---|
| N1 | 공용 git 함수 — 브랜치 만들기·임시 폴더 머지·정리를 한 모듈로 모은다 | AXCluster | 없음 | 완료 #1375 |
| N2 | 공용 티켓 함수 — 부모·하위 양식과 발행, 중복 발행 방지 | AXCluster | 없음 | 완료 #1376 |
| N3 | 등록 — 작업 항목을 받아 부모 본문을 채우고 하위 티켓을 발행한다 | AXCluster | N2 | 완료 #1381 |
| N3-2 | 묶어서 등록 — 관계 있는 조각을 한 티켓으로 묶고 골조 없이 시작한다 | AXCluster | N3 | 완료 #1387 |
| N4 | 워커 — 하위 티켓을 읽고 일한다. 권한과 지시문, 티켓 상태 | AXCluster | N1, N3-2 | 완료 #1386 |
| N6-1 | 0단계 — 클래스와 서로 부르는 선언만 먼저 만들고, 사용자가 보고 머지한다 | AXCluster | N4 | 완료 #1396 |
| N6 | 다음 사이클 — 0단계가 끝난 뒤 클래스마다 하위 티켓을 나눠 함수 안쪽을 따로 채운다 | AXCluster | N6-1 | 완료 #1405 |
| N5 | 머지할 때 확인 — 커밋 전 검사를 없애고, 모든 티켓이 끝나면 머지하면서 티켓과 한 번 대조한다. 문제 있는 태스크 브랜치는 버린다. 등록할 때 대상과 선언을 확인한다 | AXCluster | N4 | 완료 #1412 |
| N6-2 | 취소와 다시 고치기 — 사용자 결정을 적고, 같은 부모에서 이어서 고치거나 이미 머지한 사이클을 되돌린다 | AXCluster | N6 | 완료 #1422 |
| N7 | 실증 — AXCluster 실제 작업 하나를 요청부터 머지까지 돌리고, 불만족 뒤 다음 사이클까지 확인한다 | AXCluster | N5, N6-2 | 완료 #1430 |
| N8 | 언리얼 적용 방식을 정한다 — 골조 · C++ 확인 · 빌드 순서. 구현은 리포트 437 의 U1~U4 로 나눴다 | 언리얼 | N7 | 완료 #1452 |
| N9 | 언리얼 실증 — `.33` 에서 요청하고 머지·빌드·만족 확인까지 돌린다(리포트 437 의 U5) | 언리얼 | U1~U4 | 남음 |

- 언리얼 구현 노드는 아직 등록하지 않았다. 다음에 무엇을 할지는 사용자가 정한다.
- 자동 리뷰가 티켓을 보게 하는 일은 N5 에서 뺐다. Root 지도의 안개 F4 에서 정한다.
- 다음 사이클은 개선 요청(`master/work/register.py:628`)이 작업 항목을 받아 연다. 앞 사이클이 「완료」·「취소」·「되돌림」이고 분산작업 브랜치가 그 끝과
  같을 때만 열린다(`master/work/work_tickets.py`).
- 등록 입력에는 조각별 계약 글(`master/work/register.py:162`)이 있었고, N3 이 작업 항목 목록을 더했다(`master/work/register.py:175`).
- 골조 검사(`master/work/skeleton_gate.py:175`)는 언리얼과 항목 없는 작업에만 쓴다. 리뷰의 지시 이행 확인(`master/context_synth/review_gen.py:223`)은
  안개 F4 에서 정한다. 태그 정의(`master/work/skeleton.py:84`)는 바꾸지 않는다.
- 취소 신호와 통합 검사 공유는 이 순서에 넣지 않았다.

## 10. 확인하지 못한 것

- `.33` 과 언리얼 쪽은 마스터 저장소의 코드와 스킬만 읽었다. #1452 에서 `.33` 의 폴더와 설치된 도구를 확인했고, 빌드는 `.2` 에서만 했다.
- 워커가 하위 티켓을 읽고 일하는 것은 `.43` 의 Claude 로 확인했다(#1386 · #1396 · #1405 · #1412). Codex 모드와 Windows 워커로는 보내 보지 않았다.

최종 결과는 #1374 의 Redmine 마감 노트에 있다.

## 부록 — 검사용 데이터

```json evidence
[{"path":"master/redmine.py","line":235,"text":"def create_issue("},{"path":"master/wayfinder.py","line":974,"text":"def _create_node_issue("},{"path":"master/task_queue/logic_cleanup.py","line":211,"text":"def create_work_issue_async("},{"path":"master/task_queue/logic_cleanup.py","line":195,"text":"def _redmine_add_note("},{"path":"master/work/subbranch.py","line":82,"text":"def create("},{"path":"master/wayfinder_branches.py","line":103,"text":"def _create("},{"path":"master/wayfinder_branches.py","line":174,"text":"def _merge("},{"path":"master/wayfinder_branches.py","line":279,"text":"def prune_remote("},{"path":"master/work/review.py","line":407,"text":"def integrate_durables("},{"path":"master/work/review.py","line":1653,"text":"def advance_work("},{"path":"master/work/review.py","line":1820,"text":"confirm=False — 전진하지 않았다"},{"path":"master/work/review.py","line":1822,"text":"if a.build_passed is not True:"},{"path":"master/work/review.py","line":1601,"text":"def prune_merged_subbranches("},{"path":"master/work/wcommit.py","line":162,"text":"def checkout_command("},{"path":"master/work/wcommit.py","line":252,"text":"def commit_command("},{"path":"master/work/wcommit.py","line":416,"text":"l1 = layer1.check("},{"path":"master/work/runner.py","line":66,"text":"NODE_TICKET_INSTRUCTION = ("},{"path":"master/work/runner.py","line":105,"text":"Read the [DOC] and [PSEUDO] comments"},{"path":"master/task_queue/gates.py","line":67,"text":"def node_ticket("},{"path":"master/task_queue/gates.py","line":89,"text":"assigned issue is not a Wayfinder node ticket"},{"path":"master/task_queue/routes_wayfinder.py","line":82,"text":"def node_ticket_submit_ep("},{"path":"master/issue_span.py","line":53,"text":"def verify_span("},{"path":"master/work/register.py","line":157,"text":"class TaskSpec:"},{"path":"master/work/register.py","line":162,"text":"contracts: str = \"\""},{"path":"master/work/register.py","line":627,"text":"def improve_work("},{"path":"master/work/layer1.py","line":182,"text":"def check("},{"path":"master/work/layer1.py","line":79,"text":"_VOLATILE = re.compile("},{"path":"master/work/pyskel.py","line":72,"text":"def violation("},{"path":"master/work/pyskel.py","line":118,"text":"def unfilled("},{"path":"master/work/skeleton.py","line":176,"text":"def violation("},{"path":"master/work/skeleton.py","line":84,"text":"PERMANENT_TAGS = ("},{"path":"master/work/decompose.py","line":358,"text":"def pseudo_in_skeleton("},{"path":"master/work/decompose.py","line":153,"text":"def split_by_depth("},{"path":"master/work/decompose.py","line":328,"text":"def complete_pairs("},{"path":"master/work/infer.py","line":561,"text":"def prescreen_nowork("},{"path":"master/work/scope_check.py","line":50,"text":"def find_pseudo_spans("},{"path":"master/work/revise.py","line":325,"text":"def embed("},{"path":"master/work/skeleton_gate.py","line":175,"text":"def run_python("},{"path":"master/work/lanes.py","line":168,"text":"def build_prompt("},{"path":"master/context_synth/review_gen.py","line":223,"text":"def removed_pseudo_lines("},{"path":"master/client/skills/ax-request/SKILL.md","line":285,"text":"골조가 워커의 유일한 지시서다"},{"path":"client/runtime/client_mcp.py","line":1640,"text":"\"name\": \"wayfinder_get_node_ticket\""},{"path":"master/client/bundle.py","line":145,"text":"_pair(\"work/review.py\")"}]
```

```json stages
[["요청","AXCluster","요청자 세션",".57","부모 일감: 원 요청·시작 리비전·분산작업 브랜치·전체 계획·사이클 1","등록 전 검사에서 막히면 아무것도 만들지 않고 사유를 보인다"],["요청","언리얼","요청자 세션",".33","부모 일감: 원 요청·시작 리비전·분산작업 브랜치·전체 계획·사이클 1","등록 전 검사에서 막히면 아무것도 만들지 않고 사유를 보인다"],["나누기","AXCluster","마스터 서비스",".57","하위 일감: 작업 항목·인터페이스·처리 순서·기준 브랜치와 리비전·태스크 브랜치 이름","하나라도 발행에 실패하면 파견하지 않고 이어서 발행한다"],["나누기","언리얼","마스터 서비스",".57","하위 일감: 작업 항목·인터페이스·처리 순서·기준 브랜치와 리비전·태스크 브랜치 이름","하나라도 발행에 실패하면 파견하지 않고 이어서 발행한다"],["작업","AXCluster","워커",".2 · .43 · .33(AXCluster 폴더)","하위 일감 노트: 착수·결과 요약·커밋 범위","워커가 일을 끝내지 못하면 티켓 노트에 사유를 적고 다시 맡긴다. 한도를 넘으면 실패로 끝내고 머지할 때 보인다"],["작업","언리얼","워커",".2 · .43","하위 일감 노트: 착수·결과 요약·커밋 범위","워커가 일을 끝내지 못하면 티켓 노트에 사유를 적고 다시 맡긴다. 한도를 넘으면 실패로 끝내고 머지할 때 보인다"],["머지","AXCluster","요청자 세션과 사용자",".57","부모 일감: 머지·확인 결과, 사용자 의견, 결정, 다음 기준 리비전. 하위 일감: 버린 브랜치의 이유와 커밋 번호","문제 있는 태스크 브랜치는 버리고 나머지를 머지한다. 이어서 고칠지 이전 사이클을 취소할지는 사용자와 정한다"],["머지","언리얼","요청자 세션과 사용자",".33","부모 일감: 머지·빌드 결과, 사용자 의견, 결정, 다음 기준 리비전. 하위 일감: 버린 브랜치의 이유와 커밋 번호","문제 있는 태스크 브랜치는 버리고 나머지를 머지한다. 이어서 고칠지 이전 사이클을 취소할지는 사용자와 정한다"]]
```

```json readers
[{"path":"client/runtime/client_mcp.py","action":"바꿈"},{"path":"client/runtime/session1_conductor.py","action":"바꿈"},{"path":"master/bench_lane_codex.py","action":"그대로"},{"path":"master/bench_layer2.py","action":"그대로"},{"path":"master/bench_skeleton.py","action":"그대로"},{"path":"master/bench_skeleton_codex.py","action":"그대로"},{"path":"master/client/bundle.py","action":"문구"},{"path":"master/context_synth/review_gen.py","action":"바꿈"},{"path":"master/context_synth/review_runner.py","action":"바꿈"},{"path":"master/layer2_verify.py","action":"그대로"},{"path":"master/task_queue/logic_cleanup.py","action":"문구"},{"path":"master/webui/fixes_page.py","action":"문구"},{"path":"master/webui/onboarding.py","action":"문구"},{"path":"master/work/generate.py","action":"바꿈"},{"path":"master/work/infer.py","action":"바꿈"},{"path":"master/work/lanes.py","action":"바꿈"},{"path":"master/work/layer1.py","action":"그대로"},{"path":"master/work/pyskel.py","action":"바꿈"},{"path":"master/work/revise.py","action":"바꿈"},{"path":"master/work/runner.py","action":"바꿈"},{"path":"master/work/scope_check.py","action":"바꿈"},{"path":"master/work/skeleton.py","action":"바꿈"},{"path":"master/work/skeleton_gate.py","action":"바꿈"},{"path":"master/work/wcommit.py","action":"바꿈"},{"path":"master/work/workmodel.py","action":"문구"}]
```

```json decisions
{"decisions":[{"topic":"티켓에 싣는 골조","options":["작업 대상의 선언과 최소 본문만 싣고 나머지는 기준 리비전으로 가리킨다","파일 골조 전문을 싣는다","리비전 링크만 싣는다"],"recommend":0,"why":"티켓만 봐도 무엇을 만들지 알 수 있고, 큰 파일을 옮겨 적어 옛 내용이 되는 일을 피한다"},{"topic":"커밋을 하는 쪽","options":["워커 컴퓨터에서 정해진 코드가 커밋하고 push 한다","워커의 AI 가 커밋하고 push 한다"],"recommend":0,"why":"브랜치 이름과 커밋 글을 정해진 코드가 맞춘다. 커밋 전에는 검사하지 않고, 머지할 때 한 번 보고 문제 있는 브랜치를 버린다(#1412)"},{"topic":"코드에 남기는 것","options":["아무것도 남기지 않는다. 지시는 티켓에만 있다","항목 번호만 적은 표식과 오래 남을 이유(`[DOC]`)","지금처럼 지시까지 남긴다"],"recommend":0,"why":"파이썬은 빈 함수를 코드 구조로 가려낼 수 있어 표식이 필요 없다(#1386 · #1396). C++ 은 임시 return 을 `return {};` 로만 써서 가려낸다(#1452)"},{"topic":"이전 사이클 취소","options":["머지 결과를 올리기 전에 묻고, 취소면 올리지 않는다","항상 올린 뒤 되돌리는 커밋을 더한다","강제 push 로 시작 리비전으로 되감는다"],"recommend":0,"why":"승인 전에는 머지 결과를 올리지 않고 미리 올린 골조도 없어 되돌릴 것이 없다. 강제 push 는 기록을 잃는다"},{"topic":"상태의 기준","options":["실행 상태는 큐, 작업 지시와 사람의 결정은 Redmine","모두 Redmine","모두 큐, Redmine 은 사본"],"recommend":0,"why":"워커 배정·재시도는 짧은 시간에 여러 번 바뀌어 잠금이 필요하다. 지시와 결정은 사람이 읽고 고치는 곳이 기준이어야 한다"}],"nodes":[{"id":"N1","kind":"AXCluster","deps":[],"live":false},{"id":"N2","kind":"AXCluster","deps":[],"live":false},{"id":"N3","kind":"AXCluster","deps":["N2"],"live":false},{"id":"N3-2","kind":"AXCluster","deps":["N3"],"live":false},{"id":"N4","kind":"AXCluster","deps":["N1","N3-2"],"live":false},{"id":"N6-1","kind":"AXCluster","deps":["N4"],"live":false},{"id":"N5","kind":"AXCluster","deps":["N4"],"live":false},{"id":"N6","kind":"AXCluster","deps":["N6-1"],"live":false},{"id":"N6-2","kind":"AXCluster","deps":["N6"],"live":false},{"id":"N7","kind":"AXCluster","deps":["N5","N6-2"],"live":true},{"id":"N8","kind":"언리얼","deps":["N7"],"live":false},{"id":"N9","kind":"언리얼","deps":["N8"],"live":true}]}
```

```json sources
[{"ticket":"1-1","rev":"8be9c00e4b93e3c8c20e631802a91904c6631284","src":["master/projects/mcp_server.py:45","master/projects/mcp_server.py:47","master/projects/mcp_server.py:356","master/test_mcp_servers.py:88","master/test_mcp_servers.py:89"]},{"ticket":"1-2","rev":"8be9c00e4b93e3c8c20e631802a91904c6631284","src":["master/test_usage_cli_paths.py:241","master/test_usage_cli_paths.py:243","master/test_work.py:29","master/work/__init__.py:11","master/work/generate.py:284","master/work/generate.py:287"]},{"ticket":"2-1","rev":"f258ae397369c621067cb0c0c85da11c2a6ff47f","src":["master/projects/mcp_server.py:44","master/test_mcp_servers.py:88","master/test_mcp_servers.py:89"]},{"ticket":"2-2","rev":"f258ae397369c621067cb0c0c85da11c2a6ff47f","src":["master/test_usage_cli_paths.py:241","master/test_usage_cli_paths.py:243","master/test_work.py:29","master/test_work.py:30","master/work/generate.py:65","master/work/generate.py:67"]}]
```
