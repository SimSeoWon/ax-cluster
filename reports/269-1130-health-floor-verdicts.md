# 269 — #1130 #1117 대조 항목의 현행 코드 판정표

웨이파인더 Root #1117 의 바닥 쪽 프리필 P2(#1130). 분류는 검증이라 코드를 바꾸지 않았다. 기준 리비전 `a32f3ad`. 판정 기준은 리포트 268 의 성공 기준과 #1130 스펙(측정 전 확정)이다. 판정표 정본은 #1130 본문의 `ax:verdict` 영역이고 `verdict_block.parse` 로 10행이 읽힌다.

## 판정 요약

| # | 대상 | 판정 | 핵심 근거 |
|---|---|---|---|
| ① | 검색 응답 경고(두 입구) | 틀림 | 진단 저장소를 읽는 코드 0 — 리포트 268 A1·A2 |
| ② | 플랜 제안 경고 | 틀림 | 모방 금지 문구 없음·의심 노출 — 리포트 268 B |
| ③ | 워커 지시문(lane·지휘자 티켓) | 틀림 | 건강도 언급 0 — 리포트 268 C1·C2 |
| ④ | `signals()` 전체 파싱 | 맞음 | 실측 ModularStage 3.67초 · AXCluster 7.48초 — 기준 10초 미만 |
| ⑤ | `siblings_of` 완전 일치 | 틀림 | ModularStage 빠지는 형제 쌍 1236 |
| ⑥ | 주말 배치 codex 단일 | 틀림 | claude 는 workdir 시 `--tools Read,Grep,Glob` 로 좁힌다(`layer2_verify.py:647`) → 폴백 가능 · agy 는 읽기 전용 강제 없음(`:210`) |
| ⑦ | 오판 기록 두 경로 | 틀림 | `dismiss`→`dismissals` · `set_state(dismissed)`→`marks` 같은 뜻 둘 |
| ⑧ | C0 전략 워커 전달 | 틀림 | strategy 는 제안·등록 게이트에만, `register_work`·지시문 0건 |
| ⑨a | `AXCluster/health_rules.yaml` 미사용 잔존 | 모름 | 파일 실재(12-03 #1103)·코드 참조 0 — 정리 여부는 목적지 밖이라 사람 결정 |
| ⑨b | H 번호 밀림 위험 | 맞음 | `attempts` 삭제 경로 0 · 규칙 버전으로 거르지 않음 |

## 실측 (LLM 0 · 읽기만)

### ④ `signals()` 구성 시간

| 트윈 | 대상 | 파일 | 목록 | 읽기 | 중복 | 수치 전체 | 합계 | 가장 무거운 대상 수치 | 대상 밖 수치 몫 |
|---|---|---|---|---|---|---|---|---|---|
| AXCluster | 300 | 300 | 0.01 | 0.14 | 0.61 | 6.72 | 7.48초 | 0.162초 (`master/task_queue/server.py`) | 87.6% |
| ModularStage | 859 | 1654 | 0.05 | 0.25 | 0.47 | 2.91 | 3.67초 | 0.071초 | 77.3% |

대상 밖 몫은 크지만 절대 시간이 스펙 기준(10초)을 넘지 않는다 — 맞음. 경계값이 아니라 판정을 그대로 둔다. AXCluster 가 ModularStage 보다 느린 것은 Python AST 경로(`metrics`)가 tree-sitter 경로보다 파일당 비싸기 때문으로 보인다(원인 미측정).

### ⑤ 놓치는 형제 쌍

ModularStage `class_graph.db`: 클래스 1806 · 다중 부모 95 · 엔진 기반 4종(UObject·AActor·UActorComponent·UUserWidget) 밖 공통 부모를 가졌는데 `parents_json` 이 달라 빠지는 쌍 1236. 예: `UMSWidgetEventHUDWidget`(UMSHUDWidget + IGlobalEventForWidget) 과 `UMissionInfoHUDWidget`(UMSHUDWidget + IEventMissionStateChanged) 은 인터페이스 하나 때문에 형제로 비교되지 않는다.

[주의] 1236 에는 `ACharacter`·`UPrimitiveComponent` 같은 제외 목록 밖 엔진 클래스를 공유하는 쌍이 섞여 있다 — 기준(1쌍 이상)은 넘지만 구현 노드에서 제외 목록을 넓힐 근거가 된다.

## 정정

- 앞선 #1117 대조와 인수인계서 `a32f3ad` 의 「`health_rules.yaml` 없음(지어냄)」은 틀렸다. 저장소 파일 목록만 봤고 트윈 디렉터리(`AXCluster/`)를 보지 않았다. Gemini 의 「미사용 `health_rules.yaml` 이 남아 있다」가 사실이다.
- 판정표를 본문에 쓰며 본문 전체를 교체했는데, 본문을 읽은 뒤에 바뀐 플랜 태스크 상태(T2~T5 완료)가 이전 값으로 덮였다. 같은 근거로 다시 마킹했다(저널에 남음). 본문 교체는 읽기 직후 바로 써야 한다.

## 후속 노드 후보 (#1117 — 등록은 제안·동의 뒤)

- 틀림 7 → 「현재 문제점 수정」 후보: ① 검색 두 입구 경고 · ② 플랜 제안 문구 · ③⑧ 워커 지시문(전략 전달과 합칠지) · ⑤ 형제 비교 · ⑥ 주말 배치 claude 폴백 · ⑦ 오판 경로 일원화.
- 모름 1 → 안개 후보: ⑨a `health_rules.yaml` 정리.

## 측정 전후 대조

| 값 | 전 | 후 |
|---|---|---|
| 운영 `AXCluster/diagnostics.db` sha256 | `79cc9d3e…0a87` | 같음 |
| 행 수 runs/attempts/targets | 7/22/30 | 같음 |
| Redmine 최신 이슈 | #1130 | #1130 |
| 큐 work 수 | 32 | 32 |

최종 결과는 Redmine 마감 노트.
