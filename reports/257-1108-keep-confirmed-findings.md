# #1108 재검사로 사라지는 「확인」 유지와 오판 처리

Root #1097 의 노드다. 사용자 결정은 다섯이다.

- 지적한 코드가 파일에 남아 있는 동안 「확인」을 유지한다.
- 오판으로 처리한 지적은 그 코드가 바뀔 때까지 다시 묻지 않는다.
- 이미 저장된 「확인」 5건도 되살린다.
- 대상 파일 6개의 사전 검사는 하지 않는다.
- 마스터 단독으로 마감까지 진행한다.

`issue_start_tool` 응답: `repo=/home/sim/ax-cluster/.ax-issues/1108`, `start_rev=0d1d7c5`, 작성 계열 claude.

## 구현

- `2f3c7d6` T1. `diagnostic_store.checked_history` 와 `health_check._live`. 같은 규칙 버전의 모든 검사에서 「확인」을 모으고, 파일 내용이 그대로이거나 인용된 코드가 지금 파일에 있으면 유지한다. 플랜 제안(`preflight`)과 의심 목록(`suspects`)이 함께 쓴다.
- `99baeaf` T2. `diagnostic_store.dismiss` 와 `health_check.dismiss`. 이유와 사용자 답이 없으면 거절한다. 기록은 `diagnostics.db` 의 새 테이블 `dismissals` 에 두고 검사 기록은 바꾸지 않는다.
- `72720d7` T3. MCP `health_dismiss_tool`, `ax-plan` 스킬, `master/README.md`.

## 검사

- 전수 `master.sweep`: 261파일, 13623/13623 · unittest 716/716, 실패 파일 0.
- 공식 통합 검사 235/235, rc 0. 정적 검사 차단 0(pyflakes 5파일 · import 3모듈 · mypy 5파일). `git diff --check` rc 0.
- 운영 진단 DB 사본: 「확인」 5건(`paths.py` 4, `diagnostic_store.py` 1)이 되살아났다. 하나를 오판으로 기록하니 4건이 됐고, 전략 질문과 전략 없는 등록 거절이 나왔다(Redmine 쓰기는 대역). 운영 DB 에는 쓰지 않았다.

도중에 고친 실패: 새 검사의 시험용 커밋에 변경이 없던 것 1건, `json` import 누락 1건.

## 한계

- 같은 코드인지는 모델이 인용한 글자로 판단한다. 재검사가 더 넓은 코드를 인용하면 오판으로 처리한 지적도 새 지적으로 나온다.
- 인용이 파일의 글자와 다르면 그 「확인」은 파일이 바뀌는 순간 사라진다. 저장된 모델 지적 10건의 인용은 모두 파일과 같았다.
- 오판 기록을 되돌리는 도구는 없다.
- `diagnostic_store.lookup` 의 「확인」(최신 검사가 실패한 파일을 이전 결과로 채운다)은 결함인지 의도인지 정하지 않았다.

최종 결과는 Redmine 마감 노트.
