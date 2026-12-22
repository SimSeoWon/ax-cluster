# 416 — #1368 골 리서치: 공통 실행 계약의 책임·유지할 차이·성공 기준 (#1314 P1)

- 일감: [#1368](http://192.168.0.57:8080/issues/1368) (웨이파인더 Root [#1314](http://192.168.0.57:8080/issues/1314) 골 쪽 프리필) · 분류: 검증(코드 무변경)
- 날짜: 2026-12-23 · 작성 계열: claude
- 기준 리비전: main `f3675f2` (분석 위키는 `783a93f` 기준 — 233커밋 차, 주장은 소스로 다시 확인했다)
- 근거: 분석 위키 「AXCluster_작업_처리_공정_분석_1314」 §3·§6·§7 · 리포트 220·304·347·371 · rag:a80fb92f5fdb4e3eb788cb068195c32b · 소스 대조(아래 위치)

## 1. 세는 단위

**정책당 독립 판정 구현 수** — 같은 정책 결정을 스스로 내리는 함수 수. 남의 판정을 부르기만 하는 래퍼는 세지 않는다
(예: `issue_infra.verdict_gate` → `wayfinder.verdict_gate` 는 1). 줄 수·파일 수·함수 이름 유사도로 세지 않는다.
목적지의 「줄었다」는 정책표의 같은 행을 같은 규칙으로 다시 센 값의 전후 비교다.

## 2. 기준 사례 — #1263 다시 세기

- 리포트 347 당시: 실측 점유 정책을 세 관문(`issue_lock.acquire` · `issue_infra.lock_gate` · `plan_tools._lock_gate`)에서 고쳤다 — **3**.
- 그 정책(실측 점유·넘김)은 #1333 에서 없앴다(`issue_lock.py` 머리말 · `issue_record.py:241`).
- 같은 장부의 남은 정책 「단독 활성 하나 · 단독 잠금과 노드 배정 상호 배제」를 규칙(`node_assignments` 소속 검사 + 활성 일감 `issue_id` 비교를 함께 하는 함수)으로 f3675f2 에서 다시 세면 **6** —
  착수·전이 관문 셋 + `reserve_node`(노드 쪽에서 거절) + `_load`(장부 읽기 불변식) + `is_tracked`(「작업 중」 조회, Redmine 완료 관문 입력).
- 처음 세운 표는 4였고 K2 가 6 을 재서 불일치로 멈췄다 — 정책 하나를 바꾸면 고쳐야 할 자리는 347 이 센 셋보다 많다.

## 3. 정책표 (f3675f2)

| ID | 정책 | 구현 수 | 판정 | 위치 | 유지할 차이 |
|---|---|---|---|---|---|
| P1 | 일감 점유 — 단독 활성 하나 · 단독 잠금과 노드 배정의 상호 배제 | 6 | 공통 | `issue_lock.py:acquire` · `issue_infra.py:lock_gate` · `plan_tools.py:_lock_gate` · `issue_lock.py:reserve_node` · `issue_lock.py:_load` · `issue_lock.py:is_tracked` | — |
| P2 | 워커 사용 중 판정 — 같은 물리 워커 동시 실행 금지 | 4 | 공통 | `wayfinder_dispatch.py:_worker_pool` · `issue_lock.py:reserve_node` · `work/infer.py:_free_workers` · `issue_lock.py:_load` | — |
| P3 | 워커 자격 — 역할·dispatch·체크아웃·워킹트리·능력 | 1 | 공통 | `work/runner.py:pick_worker` | — |
| P4 | 바닥 프리필 판정표 마감 관문 | 1 | 공통 | `wayfinder.py:verdict_gate` | — |
| P5 | 사람 승인 확인 — 승인 기록 조회·동의 원문 요구 | 8 | 부분 | `client/workshop/hooks/guard_ledger.py:_approval` · `post_e2e.py:_approval` · `spec_rewrite.py:rewrite` · `lightweight_run.py:review` · `wayfinder_dispatch.py:dispatch_cycle` · `wayfinder_dispatch.py:_cycle_next` · `wayfinder_dispatch.py:_cycle_close` · `wayfinder_review.py:_review_locked` | 무엇을 승인하는지(커밋 범위·발주 대상·사이클·스펙 원문)는 게이트마다 다르다 — 사람 게이트 위치는 줄이지 않는다 |
| P6 | 통합 반영 — 시험 머지 뒤 대상 브랜치 전진 | 4 | 부분 | `wayfinder_branches.py:_merge` · `work/review.py:integrate_durables` · `work/review.py:finalize_work` · `issue_flow.py:finish` | 머지 형태(ff · --no-ff · Root 경유)와 대상(main · 작업 브랜치 · Root)은 공정 의미가 달라 유지 |
| P7 | 검증 증거 — 반영 전 검사 실행·판정 | 4 | 부분 | `issue_infra.py:cases_gate` · `wayfinder_checks.py:integration_check` · `work/followup.py:code_build_fn` · `lightweight_run.py:judge` | 검사 내용(스펙 케이스 · 공식 통합 · UE5 빌드·회귀 · 경량 허용 범위)은 프로젝트 kind·공정 계약이라 유지 — 네 게이트 보존 |
| P8 | 부분 실패 재개 — 외부 효과(git·Redmine·장부) 단계 기록 | 4 | 공통 | `issue_record.py:finish_record` · `wayfinder_review.py:_review_locked` · `wayfinder_dispatch.py:cycle_decide` · `work/autodispatch.py:hold_state` | — |
| P9 | 작성 계열 기록 — 교차 계열 리뷰의 입력 | 3 | 부분 | `issue_lock.py:note_author` · `issue_lock.py:reserve_node` · `work/autodispatch.py:work_meta` | 출처는 다르다(MCP clientInfo · 발주 지휘자 모드 · work 스탬프) — 워커 자기신고를 받지 않는 원칙 유지 |

- **공통**(P1·P2·P8): 같은 결정을 여러 곳이 각자 내린다 — 한 판정으로 모을 후보.
- **부분**(P5·P6·P7·P9): 기록 형식·조회는 공통 후보, 대상·내용은 공정 계약이라 유지.
- **이미 한 곳**(P3·P4): 바닥 판정의 「맞음」 기준 예시.
- P2 는 실측 아님 — 골조 분산 경로가 웨이파인더 배정 장부를 보지 않는다는 것은 코드 사실이고, 실제 이중 점유가 일어나는지는 안개 F3.

```json policy-table
{
 "revision": "f3675f2",
 "wiki_revision": "783a93f",
 "unit": "정책당 독립 판정 구현 수 — 같은 정책 결정을 스스로 내리는 함수 수(남의 판정을 부르기만 하는 래퍼 제외)",
 "baseline": {
  "policy": "P1",
  "case": "#1263",
  "report_347": 3,
  "rule": "node_assignments 소속 검사 + 활성 일감 issue_id 비교를 함께 하는 함수",
  "now": 6,
  "functions": [
   [
    "master/issue_lock.py",
    "acquire"
   ],
   [
    "master/issue_infra.py",
    "lock_gate"
   ],
   [
    "master/plan_tools.py",
    "_lock_gate"
   ],
   [
    "master/issue_lock.py",
    "reserve_node"
   ],
   [
    "master/issue_lock.py",
    "_load"
   ],
   [
    "master/issue_lock.py",
    "is_tracked"
   ]
  ],
  "note": "#1263 의 실측 점유 정책은 #1333 에서 없앴다. 지금 같은 장부의 「단독 활성 하나 · 단독 잠금과 노드 배정 상호 배제」를 스스로 해석하는 함수는 6곳 — 착수·전이 관문 셋(acquire·lock_gate·_lock_gate) · 노드 예약(reserve_node) · 장부 읽기 불변식(_load) · 「작업 중」 조회(is_tracked, Redmine 완료 관문 입력). 리포트 347 당시 세 관문만 셌다"
 },
 "policies": [
  {
   "id": "P1",
   "name": "일감 점유 — 단독 활성 하나 · 단독 잠금과 노드 배정의 상호 배제",
   "impls": [
    [
     "master/issue_lock.py",
     "acquire"
    ],
    [
     "master/issue_infra.py",
     "lock_gate"
    ],
    [
     "master/plan_tools.py",
     "_lock_gate"
    ],
    [
     "master/issue_lock.py",
     "reserve_node"
    ],
    [
     "master/issue_lock.py",
     "_load"
    ],
    [
     "master/issue_lock.py",
     "is_tracked"
    ]
   ],
   "count": 6,
   "verdict": "공통",
   "keeps": "",
   "basis": "리포트 347(#1263 세 관문 수정) · f3675f2 재계수(K2 규칙: node_assignments 소속 검사 + 활성 issue_id 비교) 6곳 — 같은 장부를 각자 읽어 각자 판정·문구",
   "alt": "한 판정 함수(issue_lock)를 부르는 래퍼만 남기는 쪽이 통과 — 정본 7단계·사람 게이트와 충돌 없음"
  },
  {
   "id": "P2",
   "name": "워커 사용 중 판정 — 같은 물리 워커 동시 실행 금지",
   "impls": [
    [
     "master/wayfinder_dispatch.py",
     "_worker_pool"
    ],
    [
     "master/issue_lock.py",
     "reserve_node"
    ],
    [
     "master/work/infer.py",
     "_free_workers"
    ],
    [
     "master/issue_lock.py",
     "_load"
    ]
   ],
   "count": 4,
   "verdict": "공통",
   "keeps": "",
   "basis": "웨이파인더는 node_assignments 의 실행 중 워커를 _worker_pool·reserve_node·_load(읽기 불변식) 세 곳에서 판정하고, 골조 분산(_free_workers → pick_worker)은 그 장부를 보지 않는다 — 교차 판정 없음(이중 점유 가능성은 안개 F3, 실측 아님)",
   "alt": "예약 소유자 하나(F2)로 두 매체 공용 — 워커 상주 데몬 없이 서버가 판정해야 #860 통과"
  },
  {
   "id": "P3",
   "name": "워커 자격 — 역할·dispatch·체크아웃·워킹트리·능력",
   "impls": [
    [
     "master/work/runner.py",
     "pick_worker"
    ]
   ],
   "count": 1,
   "verdict": "공통",
   "keeps": "",
   "basis": "골조 분산(_free_workers·run_once)·웨이파인더(available_worker·reserve_worker)·빌드(plan_build) 모두 pick_worker 를 부른다",
   "alt": "이미 한 곳 — 기준 예시(맞음)"
  },
  {
   "id": "P4",
   "name": "바닥 프리필 판정표 마감 관문",
   "impls": [
    [
     "master/wayfinder.py",
     "verdict_gate"
    ]
   ],
   "count": 1,
   "verdict": "공통",
   "keeps": "",
   "basis": "issue_infra.verdict_gate 는 wayfinder.verdict_gate 를 부르는 래퍼(두 마감 경로 공용)",
   "alt": "이미 한 곳 — 기준 예시(맞음)"
  },
  {
   "id": "P5",
   "name": "사람 승인 확인 — 승인 기록 조회·동의 원문 요구",
   "impls": [
    [
     "master/client/workshop/hooks/guard_ledger.py",
     "_approval"
    ],
    [
     "master/post_e2e.py",
     "_approval"
    ],
    [
     "master/spec_rewrite.py",
     "rewrite"
    ],
    [
     "master/lightweight_run.py",
     "review"
    ],
    [
     "master/wayfinder_dispatch.py",
     "dispatch_cycle"
    ],
    [
     "master/wayfinder_dispatch.py",
     "_cycle_next"
    ],
    [
     "master/wayfinder_dispatch.py",
     "_cycle_close"
    ],
    [
     "master/wayfinder_review.py",
     "_review_locked"
    ]
   ],
   "count": 8,
   "verdict": "부분",
   "keeps": "무엇을 승인하는지(커밋 범위·발주 대상·사이클·스펙 원문)는 게이트마다 다르다 — 사람 게이트 위치는 줄이지 않는다",
   "basis": "장부 기반(입력 ID·Y/N·유효 시간) 조회 4곳과 「user_answer 비어 있지 않음」만 보는 문자열 검사 4곳 — 승인 강도가 두 종류",
   "alt": "승인 기록 형식·조회는 한 구현, 승인 대상 범위는 게이트별 유지 — 사람 게이트 수를 줄이는 대안은 탈락"
  },
  {
   "id": "P6",
   "name": "통합 반영 — 시험 머지 뒤 대상 브랜치 전진",
   "impls": [
    [
     "master/wayfinder_branches.py",
     "_merge"
    ],
    [
     "master/work/review.py",
     "integrate_durables"
    ],
    [
     "master/work/review.py",
     "finalize_work"
    ],
    [
     "master/issue_flow.py",
     "finish"
    ]
   ],
   "count": 4,
   "verdict": "부분",
   "keeps": "머지 형태(ff · --no-ff · Root 경유)와 대상(main · 작업 브랜치 · Root)은 공정 의미가 달라 유지",
   "basis": "wayfinder_branches 는 시험·Root·main 을 한 _merge 로 처리, 골조 분산은 review.py 안에서 merge --no-ff 를 여러 번 직접 부른다, 단독 일감은 finish 가 push·fast-forward",
   "alt": "「합성 리비전을 검사한 뒤에만 전진」 계약 하나 + 형태는 매개변수 — Merge Queue 형"
  },
  {
   "id": "P7",
   "name": "검증 증거 — 반영 전 검사 실행·판정",
   "impls": [
    [
     "master/issue_infra.py",
     "cases_gate"
    ],
    [
     "master/wayfinder_checks.py",
     "integration_check"
    ],
    [
     "master/work/followup.py",
     "code_build_fn"
    ],
    [
     "master/lightweight_run.py",
     "judge"
    ]
   ],
   "count": 4,
   "verdict": "부분",
   "keeps": "검사 내용(스펙 케이스 · 공식 통합 · UE5 빌드·회귀 · 경량 허용 범위)은 프로젝트 kind·공정 계약이라 유지 — 네 게이트 보존",
   "basis": "검사 실행과 결과 기록 형식이 넷 다 다르다(케이스 rc·끝 줄 · 통합 dict · 빌드 결과 · 경량 판정 dict)",
   "alt": "증거 기록 형식 하나(무엇을·어느 리비전에서·rc·요약) + 검사 내용은 공정별 — 게이트를 줄이는 대안 탈락"
  },
  {
   "id": "P8",
   "name": "부분 실패 재개 — 외부 효과(git·Redmine·장부) 단계 기록",
   "impls": [
    [
     "master/issue_record.py",
     "finish_record"
    ],
    [
     "master/wayfinder_review.py",
     "_review_locked"
    ],
    [
     "master/wayfinder_dispatch.py",
     "cycle_decide"
    ],
    [
     "master/work/autodispatch.py",
     "hold_state"
    ]
   ],
   "count": 4,
   "verdict": "공통",
   "keeps": "",
   "basis": "마감은 registered/closed 단계와 already, 웨이파인더 검수는 끝난 단계 건너뜀, 사이클 판정·자동 파견 보류는 각자 상태 칸 — 효과 단계 기록이 네 형식",
   "alt": "효과 단계 기록 하나(Outbox 형 — 단계·대상·SHA·결과)로 재개 — 상태 저장 위치는 F2"
  },
  {
   "id": "P9",
   "name": "작성 계열 기록 — 교차 계열 리뷰의 입력",
   "impls": [
    [
     "master/issue_lock.py",
     "note_author"
    ],
    [
     "master/issue_lock.py",
     "reserve_node"
    ],
    [
     "master/work/autodispatch.py",
     "work_meta"
    ]
   ],
   "count": 3,
   "verdict": "부분",
   "keeps": "출처는 다르다(MCP clientInfo · 발주 지휘자 모드 · work 스탬프) — 워커 자기신고를 받지 않는 원칙 유지",
   "basis": "단독은 note_author, 웨이파인더 노드는 reserve_node family, 골조 분산은 work.worker_mode 스탬프 — 리뷰어 선택이 세 출처를 따로 읽는다",
   "alt": "계열 기록 형식 하나 + 출처별 기입 — 층2 교차 계열 조건 보존이 통과 조건"
  }
 ]
}
```

## 4. 공통 책임과 유지할 차이

- 공통으로 묶을 책임: 일감 점유 판정(P1) · 워커 사용 중 판정(P2) · 외부 효과 단계 기록과 재개(P8) · 승인 기록 형식·조회(P5 일부) · 증거 기록 형식(P7 일부) · 작성 계열 기록 형식(P9 일부) · 「합성 리비전을 검사한 뒤에만 전진」 계약(P6 일부).
- 유지할 차이: 승인 대상 범위와 사람 게이트 위치(P5) · 머지 형태와 대상(P6) · 검사 내용 — 스펙 케이스·공식 통합·UE5 빌드·경량 허용 범위(P7, 네 게이트) · 계열 출처(P9 — 워커 자기신고 안 받음).

## 5. 대안 판정 기준 (위키 §7 A~D)

이어받은 제약을 어기면 탈락: ① 정본 7단계·#860(워커 서브 브랜치 커밋·서버 배정·상주 데몬 없음) ② #1068 사이클·#1008(웨이파인더를 골조 경로에 태우지 않음) ③ 네 게이트·층2 교차 계열·사람 게이트 수 유지.
남은 대안은 정책표의 「공통」 행 구현 수를 얼마나 줄이는가(1로 가는 행 수)와 바꾸는 호출자 수로 비교한다.

| 대안 | 제약 | 판정 기준 |
|---|---|---|
| A 현행 경로 유지 + 공통 판정·증거만 재사용 | 통과 | P1·P5·P7·P9 를 줄일 수 있다. P2·P8 은 상태 저장소가 둘이라 교차 판정이 남는다 — F2 결정 없이 끝나면 목적지의 「교차 예약 실측」을 못 채운다 |
| B 공통 실행 생명주기 + 계획·정책·실행 어댑터 | 통과(서버 판정 유지 조건) | P1·P2·P8 을 1로 만들 수 있는 유일한 후보. 상태 이관·옛 기록 호환이 비용 — 큰 디스패처 파일 하나를 만들면 건강도 기준(#1321)에 걸린다 |
| C 웨이파인더 티켓 중심 이관 | 조건부 — ②와 겹침 | F1 결정 전엔 판정 보류. UE 골조·층별 검증 실증이 선행 |
| D 외부 실행 엔진 | 탈락 후보 | 운영 인프라 추가 — A·B 로 P8 재개를 못 채운다는 증거가 생길 때만 |

## 6. P2(바닥 판정)가 쓸 문장

정책표의 행마다 현재 main 에서 — **한 곳이면 맞음 · 둘 이상이면 틀림 · 위치를 못 찾으면 모름**. 근거는 `rag:<request_id>` 또는 소스 위치.
틀림 행은 「현재 문제점 수정」 노드 후보, 모름 행은 안개 후보가 된다(#1091 ⓑ).

## 7. 다음 노드·안개 후보 (등록은 사용자 동의 뒤)

- P2 바닥 판정 — 이 정책표 9행을 그대로 판정표로(이미 Frontier).
- F2·F3 를 걷는 프리필 — 워커 예약 소유자와 이중 점유 실측(P2·P8 이 공통인지 확정하는 조건).
- 승인 강도 차이(P5: 장부 조회 4 · 빈 문자열 검사 4)는 안개 후보 — 어느 게이트가 어느 강도여야 하는지 사용자 결정.

## 8. 검사

- K1 `k1_locate.py` — 정책표 위치 31곳 실재(AST) · K2 `k2_count.py` — 기준 사례 6곳 일치 · K3 `k3_form.py` — 형식 통과 (스크립트는 저장소 밖 `/home/sim/ax-scratch/1368`).
- 음성 확인: 없는 함수·정책표 밖 경로 → K1 rc1 · 빈 근거 → K3 rc1 · 첫 표(4곳) → K2 rc1.

최종 결과는 Redmine 마감 노트.
