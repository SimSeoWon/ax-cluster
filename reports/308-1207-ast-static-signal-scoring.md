# 308 — #1207 골 리서치: 깨짐 의심을 잡는 AST 정적 신호와 판정 기준

- 일감: #1207 (웨이파인더 Root #1192 의 골 쪽 프리필 노드 P1) · 분류: 검증(코드 변경 없음)
- 기준 리비전: main `4b9c28f` · 작성 2026-12-12
- 측정 스크립트는 저장소 밖 스크래치에서 돌렸다(진단 DB·Redmine·큐 쓰기 0). 결과 수치는 아래 표에 옮겼다.

## 1. 판정 요약

| 조건 | 기준(재기 전 확정) | 실측 | 판정 |
|---|---|---|---|
| C1 변별력 | 정적 점수 상위 10개 동점 비율 < 30% | 이진 0.9 · 등급 0.4 | **불통과** |
| C2 일치 | 기존 LLM 의심 6파일 중 ≥4 가 상위 20%(62위) 안 | 이진 5/6 · 등급 5/6 | **통과** |
| C3 레거시 신호 | 표본 10 직접 대조 오탐 ≤ 20% | 오탐 2/10 = 20% | **경계 통과** |
| C4 LLM 보조 | AST 요약을 넣으면 의심−정상 점수 차 증가 **그리고** 이유 절반 이상이 저장소 사실 인용 | 차 0.050 → 0.083(증가) · 인용 1/8 | **불통과** |
| C5 산출물 | 징후→신호→점수→오탐→범위 표 5종 | 2절 표 | **충족** |

한 줄 결론: **LLM 없는 AST 정적 점수는 「어느 파일을 먼저 볼지」를 기존 LLM 의심과 거의 같게 골라낸다(C2)**. 그러나 사용자 제안 그대로의 가중 합산은 동점이 많아 순위를 가르지 못하고(C1), **AST 사실을 LLM 프롬프트에 덧붙이는 것만으로는 판정이 바뀌지 않았다(C4)**.

## 2. 징후 5종 신호 설계 (C5 산출물)

점수 두 방식: **이진** = 징후가 켜지면 가중치 그대로(사용자 제안 원형) · **등급** = 가중치 × 강도(0~2 상한).

| 징후 | 가중 | Python 신호 (ast) | C++ 신호 (tree-sitter·graph, 설계만) | 강도 | 오탐 조건(제외) |
|---|---|---|---|---|---|
| S1 코드 양 | +5 | 기존 LIMITS 크기 4종(file_lines>800·class_lines>400·class_methods>30·function_lines>120) | cpp_metrics 같은 4종 | max(값/한도) | 데이터 표·프로토콜 정의·생성 코드 — 단독으로는 조사 트리거 |
| S2 불필요 주석 | +5 | docstring 제외 · 연속 # 2줄 이상을 이어 ast.parse 되고 코드 토큰이 있는 덩어리(주석 처리 코드) · TODO/FIXME/XXX/HACK | comment 노드 본문을 tree-sitter 로 다시 파싱해 ERROR 없고 ; 나 { 가 있는 덩어리 + TODO 류 | 주석 코드 줄/10 + TODO/5 | 명령줄 예시·한글 설명문·ASCII 도표(파싱 안 됨) |
| S3 레거시(호출부 끊김) | +15 | 최상위 def/class·메서드(던더 제외) 이름이 저장소 다른 곳의 식별자(Name·Attribute·import 별칭·문자열 상수·키워드 인자)와 설정 파일(.json .yaml .toml .service .sh 등)에 0회 · 테스트에서만 쓰이면 「테스트 전용」으로 따로 센다 | class_graph 메서드 이름이 다른 파일 식별자에 0회 | 끊긴 심볼 수/3 | 데코레이터 등록·main·__all__·test_*·외부 기반 클래스의 메서드 · **(실측 추가)** 외부 라이브러리 규약 메서드 · 접두어+변수 getattr 디스패치 · C++: UFUNCTION/UPROPERTY·override·엔진 가상함수·이름 문자열 바인딩 |
| S4 의존성 강함 | +10 | pyparse.resolve_imports 로 만든 import 그래프: 팬아웃 ≥ p90 · 모듈 최상위 import 만으로 만든 순환(SCC≥2) | dependency.py includes 팬아웃 ≥ p90 · include 순환 | 팬아웃/p90 (+1 순환) | 함수 안 지연 import 는 순환에서 뺀다 |
| S5 코어 가중 | +10 | 팬인(이 모듈을 import 하는 운영 파일 수) ≥ p90 | include 팬인 ≥ p90 | 팬인/p90 | 상수·타입 공용 모듈(표시만) |

범위 지정 방식
- **주중 변경**: `resolve_scope(base=<지난 주말 검사 리비전>)` — 기준은 diagnostics.db runs 의 마지막 주말 run.
- **전체**: `_tree(rev)` 의 in_scope 대상 전부(테스트·source: 밖 제외 — 현행과 같다).
- **특정 클래스**: Python = ast ClassDef 이름 → 파일, C++ = class_graph 이름 → 파일 → target_of 로 묶음.
- S3·S4·S5 는 범위가 좁아도 **색인(식별자·import 그래프)은 리비전 전체**로 만들고 점수만 범위 안 대상에 매긴다.

## 3. ① 정적 점수 실측 (T2)

대상 310 파일(운영 Python) · p90 팬아웃 10 · p90 팬인 9 · 징후 발동 파일 수 S1 42 · S2 0 · S3 15 · S4 37 · S5 33.
import 순환은 1개(`master/context_search/` 의 __init__·bm25·index·search 4파일).

이진 점수 상위 10 (동점 비율 0.9)

| 순위 | 파일 | 점수 |
|---|---|---|
| 1 | `master/client/bundle.py` | 40 |
| 2 | `master/context_search/paths.py` | 25 |
| 3 | `master/context_synth/synth.py` | 25 |
| 4 | `master/ontology/contexts.py` | 25 |
| 5 | `master/task_queue/persistence.py` | 25 |
| 6 | `master/work/runner.py` | 25 |
| 7 | `master/context_search/__init__.py` | 20 |
| 8 | `master/work/cleanup.py` | 20 |
| 9 | `client/init/residency.py` | 15 |
| 10 | `master/bench.py` | 15 |

등급 점수 상위 10 (동점 비율 0.4)

| 순위 | 파일 | 점수 |
|---|---|---|
| 1 | `master/client/bundle.py` | 46 |
| 2 | `master/context_synth/synth.py` | 39.04 |
| 3 | `master/work/runner.py` | 36.81 |
| 4 | `master/context_search/__init__.py` | 35 |
| 5 | `master/events/consumer.py` | 30 |
| 6 | `master/task_queue/server.py` | 30 |
| 7 | `master/webui/app.py` | 30 |
| 8 | `master/work/infer.py` | 30 |
| 9 | `master/projects/mcp_server.py` | 29.65 |
| 10 | `master/context_synth/review_runner.py` | 27.38 |

기존 LLM 의심 6파일 순위 — 이진: `master/task_queue/server.py` 32위 · `client/runtime/client_mcp.py` 78위 · `master/issue_flow.py` 21위 · `master/projects/mcp_server.py` 25위 · `master/webui/app.py` 33위 · `master/issue_infra.py` 22위 · 등급: `master/task_queue/server.py` 6위 · `client/runtime/client_mcp.py` 64위 · `master/issue_flow.py` 18위 · `master/projects/mcp_server.py` 9위 · `master/webui/app.py` 7위 · `master/issue_infra.py` 32위

관찰
- **이진은 합계값이 몇 가지뿐이라 동점이 구조적으로 생긴다**(최대 6가지 값). 등급도 강도 상한(2)에 걸린 파일들이 30.0 으로 몰렸다.
- **S2 0건은 측정 오류가 아니다** — 운영 Python 에 TODO·주석 처리 코드가 실제로 없다(grep 대조). 사용자가 말한 「불필요한 주석」이 이 저장소에서는 다른 모양(긴 이력 주석)일 수 있다 — 이번 신호로는 잡히지 않는다.
- 의심 6 중 `client/runtime/client_mcp.py` 만 상위 20% 밖이었다(크기 외 징후가 약함).

## 4. 레거시 신호 표본 대조 (T3)

후보 23개 중 균등 표본 10개를 `git grep -w` 로 저장소 전체 대조.

| 판정 | 심볼 |
|---|---|
| 진짜 끊김(8) | types_for·registration_present(client/init/residency.py) · is_code(master/client/bundle.py) · has_source(master/context_search/context_audit.py) · reset_stop_blocks(master/interview_ledger.py) · _list_worker_branches(master/task_queue/persistence.py) · load_domain_manifest_only(master/webui/loaders.py) · work_headers(master/work/declarations.py) |
| 오탐(2) | _FastEmbed.embed_query — chromadb 가 부르는 규약 메서드 · Parser._claude — getattr(self, "_" + agent) 문자열 조립 디스패치 |

진짜 끊김 8건은 이번 노드에서 고치지 않는다(검증 노드) — 다음 노드 후보다.

## 5. ② LLM 보조 실측 (T4)

같은 프롬프트(`build_prompt`)에 「REPO FACTS」 블록(팬인·팬아웃·순환·참조 0 심볼·테스트 전용 심볼·많이 쓰이는 심볼·주석 코드 수)을 넣고 뺀 쌍 비교. 쌍은 파일마다 같은 계열.

| 파일 | 구분 | 계열 | 요약 없음 | 요약 넣음 |
|---|---|---|---|---|
| `master/task_queue/server.py` | 의심 | agy | 0.8 | 0.8 |
| `client/runtime/client_mcp.py` | 의심 | agy | 0.7 | 0.7 |
| `master/issue_flow.py` | 의심 | codex | 0.7 | 0.7 |
| `master/projects/mcp_server.py` | 의심 | codex | 0.6 | 0.6 |
| `master/webui/app.py` | 의심 | codex | 0.7 | 0.7 |
| `master/issue_infra.py` | 의심 | codex | 0.7 | 0.6 |
| `master/work/autodispatch.py` | 정상 추정 | codex | 0.8 | 0.7 |
| `master/context_synth/history_harvest.py` | 정상 추정 | codex | 0.5 | 0.5 |

- 의심 평균 0.700 → 0.683 · 정상 추정 평균 0.650 → 0.600 · 차 0.050 → 0.083 (증가).
- 판정 이유에 REPO FACTS 를 근거로 든 것은 8건 중 1건(server.py 「43개 모듈 의존성」). 나머지는 파일 내부 근거만 들었다.
- 정적 점수 0 인 `master/work/autodispatch.py` 를 LLM 은 0.8(요약 없이)로 봤다 — 주석이 현행 동작과 어긋난다는 지적으로, **정적 신호가 못 보는 「낡은 주석(C2)」 유형**이다.
- **계열 혼합**: 계획은 agy 16회였으나 4회 뒤 agy 개인 한도 소진(429, 약 19시간 27분 뒤 리셋)으로 멈췄고, 사용자 결정으로 남은 6파일 쌍 12회를 codex 로 쟀다. 그 사이 agy 쿨다운이 공용으로 걸려 자동 리뷰 큐의 agy 호출도 리셋까지 영향을 받는다.

## 6. 함의 — 다음 노드 후보 (등록은 사용자 동의 뒤)

1. **정적 점수의 역할을 「순위」가 아니라 「표시 + 근거」로**: C2 가 통과했으므로 ① 단계(LLM 없이 의심 표시)의 후보 선별에는 쓸 수 있다. 순위 변별(C1)은 이진 합산으로는 안 되고, 상한 없는 강도나 신호 수 자체를 쓰는 방식을 다시 재야 한다.
2. **레거시 탐지는 실제 효용이 있다**: 8건의 진짜 끊긴 심볼을 LLM 0 으로 찾았다 — 제외 규칙 2종을 보강하면 「확정 제거 대상」 목록으로 쓸 수 있다.
3. **LLM 보조는 「덧붙이기」로는 효과가 약하다**: 사실 블록을 근거로 쓰게 하려면 판정 기준(CRITERIA)이 그 사실을 요구해야 할 것이다 — 별도 측정이 필요하다.
4. **안개 F1**: 확정·오판 기록 0건 — 정답 집합이 없어 이번 판정은 LLM 의심을 임시 기준으로 썼다.

최종 결과는 Redmine #1207 마감 노트를 본다.
