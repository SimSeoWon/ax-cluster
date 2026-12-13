# 현재 AX 작업 인수인계

> **2026-12-13 계단식 건강도 선별 체크포인트 (#1247 마감 뒤).** 운영 `main`과 `origin/main`에 `c23bf9bdbc95` 반영. 마운트 AXCluster. 활성 일감 잠금·실측 점유 없음. 마지막 마스터 담당 기록 `claude`, 워커 전역 모드 `claude`(저장 상태).

## 바로 이어서 할 일 — 계단식 건강도 선별 Root #1224

1. [#1224](http://192.168.0.57:8080/issues/1224)는 열린 Root다. #1244 검증 설계, #1245 현행 기준선, #1246 그래프 재사용 검증, #1247 격리 비교 실험 네 노드 완료. 지도와 Redmine 차이 0, Frontier 0, 안개 0, 다음 판정 `decide`. **고지율 10% 기준은 미달**이므로 판정 표본을 추가하고 고지 기준을 조정할 후속 노드를 열지 사용자에게 묻는다. 지도는 회고도 추천한다. Root 마감과 운영 채택은 사용자 결정이다.
2. [#1247](http://192.168.0.57:8080/issues/1247), [리포트 335](../reports/335-1247-incremental-health-experiment.md). 실제 Git 리비전 `f7d41d2` → `789b0a89c316`에서 최초 수집 AST 593회·12.951초, 증분 AST 11회·2.905초. 증분 운영 Python 316/323개(97.83%) 파싱 생략, 현행 S3·S4 차이 0건, 미검사 0건. 정적 의심 고지 55/323(17.03%)으로 현행 100/323보다 감소했으나 10% 목표 미달. 평탄한 대형 모듈과 장함수 대조 확인, 운영 다중 책임 클래스 변별률 미판정. 재사용은 실험 프로세스 메모리 안으로 제한했고 운영 주말 배치·`preflight`·진단 DB·기존 그래프에는 연결하지 않았다.
3. [#1245](http://192.168.0.57:8080/issues/1245): 현행은 전체 채점 323개에서 AST 5,926회, 네 파일 채점에서도 운영 Python 323개 전부 파싱. [#1246](http://192.168.0.57:8080/issues/1246): 전체 import 간선 323/323 동등, 저장 그래프 전체 순환 표지 49개와 최상위 기준 4개가 달랐다. S3 참조 및 import 위치가 기존 그래프에 없어, #1247에서 파일별 사실을 보존하고 현재 경로 집합으로 import를 다시 해석했다.
4. #1247 공식 통합 272/272, 전수 273파일·14,485/14,485·unittest 830/830·실패 파일 0, pystatic 차단 0. `issue_finish` 결과 `done=[push, ff, worktree_remove, delete_branch, register, link, release, close, redmine, map]`. 라운드 1 마감 추적 등록, 주간 건강도 목록에 범위 추가. 서비스 신선도 판정·배달은 마감 뒤 명령에서 확인한다. 사용자 원문 「응 마감하고 인수인계서 작성해줘」. 세션 `rollout-2026-12-13T22-41-31-01a26fa3-1f41-7e92-8a18-2e53e0030209.jsonl`.
5. 잔재 조회에서 마스터 트윈 미러의 임시 고정 트리 `.ax-worktrees/ax-pinned-544k7dlw/tree`가 관측됐다. `conductor.py recheck`에서 존재, 수정·미추적 0, HEAD 도달 판정. 자동 제거 대상이므로 실제 정리 시점에 재조회한다. 같은 재조회에서 원격 워커 열거 오류 27건(기준 ref·worktree·원격 목록)이 반환돼 원격 상태는 미확인이다.

## 이전 H7 복구 체크포인트 — Root #1233 마감

[#1233](http://192.168.0.57:8080/issues/1233)은 Redmine에서 완료를 확인했다. 회고 [#1242](http://192.168.0.57:8080/issues/1242)는 Tidy Later로 마감했고 후속 [#1243](http://192.168.0.57:8080/issues/1243)은 아이디어에 남았다. #1235 판정표 10행은 #1241의 직접 회귀 근거로 「맞음」으로 갱신됐다. 아래 내용은 #1241 마감 시점 기록이다.

1. [#1233](http://192.168.0.57:8080/issues/1233) 열린 Root. 완료 노드 #1234(골 설계)·#1235(바닥 판정표)·[#1237](http://192.168.0.57:8080/issues/1237)(판정 01 수정)·[#1238](http://192.168.0.57:8080/issues/1238)(판정 02 수정)·[#1239](http://192.168.0.57:8080/issues/1239)(판정 03 수정)·[#1240](http://192.168.0.57:8080/issues/1240)(판정 04 수정)·[#1241](http://192.168.0.57:8080/issues/1241)(판정 10 직접 회귀). 지금 Frontier 0 · 안개 0 · 다음 판정 `decide`(회고 추천 표시 있음 — 강제 아님). 목적지 도달 여부를 사용자에게 묻는다.
2. **남은 후보(등록 전 제안·동의)**: 판정 01-04 는 모두 수정됐고 판정 10 은 #1241 직접 회귀로 근거가 생겼다(현재 코드가 계약을 지킴 — 세 경우 첫 실행 통과). 다음은 회고 노드(추천 표시) 또는 Root 마감 미리보기를 사용자에게 묻는다.3. #1237 결과: 범위 검증(GIT_TIMEOUT·SPAN_MAX·SpanError·_run_git·span_source·verify_span·_SHA·_sha)을 `master/issue_span.py` 로 본문 그대로 이동, `issue_infra` 는 import 로 기존 이름 유지, `routes_wayfinder.py` 만 issue_span 직접 사용. **`gates.py` 는 `issue_infra.span_source` 유지** — `test_tagging.py:891` 이 `patch.object(issue_infra, "span_source")` 로 노드 티켓 경로를 바꿔치기하기 때문(사용자 결정). 리포트 330.
   #1238 결과: 마감 기록 함수 17개·노트 상수 9개를 `master/issue_record.py`, 공용 헬퍼 `NO_LOCK`·`Log`·`call_redmine`·`lock_logf` 를 `master/issue_common.py` 로 본문 그대로 이동(issue_record→issue_common 단방향, issue_infra 미import). `issue_infra` 는 기존 이름을 같은 객체로 재노출 — issue_flow·테스트 무변경(`INF.<함수>(` 문자열 검사·`is` 동일성 검사 유지). `issue_infra.py` 1,188 → 730줄. 스펙 대비 상수 7→9(`CLOSE_STATUS`·`CLOSE_RATIO` 튜플 대입이 AST 의존 조사에서 빠져 첫 회귀가 NameError 로 잡음 — 옮긴 뒤 pyflakes undefined 0 을 먼저 볼 것). 리포트 331.
   [주의] 전수 sweep 은 `AX_PROJECTS_ROOT=/home/sim/ax-cluster` 를 주고 돌린다 — 없으면 test_sandbox 가 「운영 루트를 모른다」로 실패한다. [주의] 인터뷰 관문은 단계·스펙 기록을 그 턴의 입력 prompt_id 로만 받고, 질문은 답보다 앞 턴에 등록돼 있어야 한다(이번에 세 단계를 처음부터 다시 물었다).
   #1239 결과: 원격 진입점 넷(infra_start·finish·pause·cancel)·infra_fixes_hook·REMOTE_DELETED·원격 공통 구획(requester_is_master·requester_gate·_remote_setup 등)을 `master/issue_remote.py` 로 본문 그대로 이동(issue_remote→issue_infra 단방향). `issue_infra` 는 모듈 `__getattr__`(PEP 562)로 옮긴 12개 이름을 같은 객체로 지연 노출 — 안의 import 는 정적 문장이라 service_freshness 의존에 issue_remote 가 잡힌다(문자열 import 로 바꾸지 말 것). `issue_infra.py` 730 → 383줄. 🔴 `test_tagging.py:621` 은 INF 와 issue_remote 의 default_getter·default_noter 를 **둘 다** 바꿔치기한다 — 진입점 기본값은 issue_remote 이름공간, body_reader 는 issue_infra 를 본다. 종전 통과는 지연 import 순서의 우연이었다(사용자 결정 「패치 더하는 쪽」). 리포트 332.
   [주의] 태스크 전이 보조 함수를 다른 일감 번호에 묶인 채 쓰면 전이가 그 일감으로 가서 거절된다(#1239 에서 T1·C1·T2 표시가 #1238 로 갔다 — 응답 ok 를 매번 볼 것).
   #1240 결과: `issue_record._release_lock_text(lroot, n, *, why, plain, …) -> (released, text)` 가 두 마감 경로(`_finish_lock_text`·`finish_no_code_record`)의 해제 뒤 처리(해제 실패 문구 / 실측 점유 문구 / 일반 해제 문구 → 인계 줄)를 맡는다. 해제 이유·일반 해제 문구는 경로별 인자(사용자 결정 — 노트 문구 불변), 대역·잠금 기록 없음·등록 실패 분기는 각 경로에 남았다. 옛 코드 eba9f5f 와 두 경로 출력 동일 확인 · 직접 회귀 `t_release_lock_text_1240` 7건. 리포트 333.
   [주의] `plan_set_tool` 은 사용자 답을 직접 받는다 — 같은 답을 `interview_answer_tool` 로 먼저 기록하면 「같은 턴의 사용자 답변이 이미 처리됐다」로 거절된다(#1240). #1241 결과: `test_issue_flow.py` `t_finish_no_code_live_1241`(검사 9) — 무변경(verify·커밋 0) 마감 본 실행의 ① 마감 뒤 실측 점유 ② 실측 넘김·넘겨받은 실측 점유 ③ `issue_lock.release` 바꿔치기 해제 실패 → 열어 둠·넘겨받기 미소비. 제품 코드 diff 0. 리포트 334.
   스펙 영역은 `docs/issue-spec.md` §2 의 여섯 제목(문제·맥락·초반 분류·관측 결과·범위·비범위·완료 조건·열린 결정)으로 쓴다.
4. Root 마감 전에 검증 노드를 등록해 전체 변경분 정적 검사·제거/이름 변경 전 잔존 참조·원래 H7 와 새 징후를 기록한다(착수 기준 `fbe963529bca`). 잠금·실측 점유·인계·Redmine·맵 훅·원격 미리보기 계약 보존.
5. 🔴 노드 부모는 Root 로 제안한다 — 다른 노드 아래 붙이는 것을 지휘 세션이 고르지 않는다(사용자 지적 12-13). 코드 강제는 버그 [#1236](http://192.168.0.57:8080/issues/1236)(신규, 마일스톤 9 - 버그/개선).

### 진행과 검증 근거

- H7은 현재 리비전 정밀 검토 후 사용자 「응 복구 진행하자」로 확정했다. 이미 헬퍼로 분리된 부분은 제외하고, 남아 있는 책임 혼재와 잠금 후처리 중복을 다룬다.
- #1234의 Redmine T1~T3 노트에 세 마감 경로 비교, 목표 책임 경계, 회귀 대응표가 있다. #1235에서 판정표 10행을 되읽어 등록값 10/10 일치를 확인했다. 두 노드는 소스와 기존 검사 코드를 대조했으며 새 회귀 실행·운영 재현은 하지 않았다.
- 사용자 「응 그리고 인수인계서 작성해줘 토큰이 없어!」로 #1235 마감을 승인했다. 마감 응답의 `done`은 `worktree_remove, delete_branch, release, close, redmine, map`. 배달·재기동 대상 없음.
- 세션 파일 `rollout-2026-12-13T16-30-54-01a26e4f-d1c9-7832-87ab-7011e26508f0.jsonl`.

> 지난 일감의 경과는 reports/·Redmine 노트가 정본이다 — 이 문서에는 다음 작업에 필요한 것만 둔다.

## 🔴 세션 시작 — 제안 순서 (이 순서로 사용자에게 제안한다)

- [완료] [#1232](http://192.168.0.57:8080/issues/1232) 코드베이스 복구 스킬 `ax-codebase-recovery`와 읽기 전용 `health_check screen-files` 추가. 커밋 `dc8a39f`, 리포트 329. H 번호와 작업 요청으로 시작하며 의심은 정밀 검증·사용자 판정, 확정은 웨이파인더 복구로 이어진다. Root 마감 검증에서 변경 파일의 정적 검사, 제거·이름 변경 전 참조와 원래·새 징후를 확인한다. 실제 리비전 검사 1건, 전수 272파일, 공식 통합 271건 통과. 새 복구 Root를 여는 실측은 첫 실제 요청에서 확인한다. H8은 의심 상태다. 배달 결과는 Redmine 마감 노트.

00. [완료] **웨이파인더 [#1217](http://192.168.0.57:8080/issues/1217) Root 마감**(사용자 「1」 12-13 16:28) — H5 `master/task_queue/server.py` 라우트 분리. 회고 노드 #1230 결론은 사용자 선택 **Tidy Later**(근거만 아이디어 #1231 — 지금 착수 대상 아님).
   - 결과: `server.py` 1,803줄(#1222 직전 `0d23a29`) → 323줄, 직접 라우트 0. 라우트 90개가 `routes_*` 7개 모듈의 `register(app, ctx)` 로 갔다 — wayfinder 4(#1222) · fixes 8(#1223) · redmine 11(#1225) · issue_plan 15(#1226) · works 12(#1227) · ontology 22(#1228) · core 18(#1229). 라우트 스냅샷 해시 불변(test_tagging).
   - #1219 판정표 최종: 맞음 5 · 틀림 2 · 모름 1 — ① 라우트 묶음 경계는 맞음으로 갱신(사용자 12-13). ② 본문이 `root`·`idx` 지역 이름을 그대로 쓰고 ⑤ CLI 공통화는 범위 밖이라 틀림, ⑦ 처리 로직 경계는 모름(미결, 회고에서 대안 A 로 비교 — 60줄 초과 본문 0).
   - 각 모듈은 본문을 글자 그대로 옮겼고 첫머리에 `root = ctx.root`·`idx = ctx.idx` 바인딩을 둔다. 소스를 읽는 검사는 `server.py` + `routes_*.py` 를 함께 읽는다(8곳/5파일 — #1231 후보 B).
   - 교훈: 영향 측정은 함수 이름·경로·고유 문구·`patch.object` 대상 넷을 함께 대조한다(#1227 에서 test_signals·test_project_affinity 를 놓쳐 범위를 넓혔다).

0. [완료] **웨이파인더 [#1192](http://192.168.0.57:8080/issues/1192) Root 마감**(사용자 「Root 마감해」 12-12 23:27) — 건강도 검사 ① LLM 없는 AST 1차 선별 ② 사용자 지시 상세 검사 ③ 작업 때 고지 + 주말 자동 실행. 노드 #1207~#1216(리포트 308~316). 안개: F3 걷음(#1216 사용자 판정 통과) · F1(오탐 보정 축적)은 범위 밖 — 확정·오판 기록이 H5 1건뿐이라 쌓이면 별도 일감.
   - 🔴 **weekly_health 는 true 로 둔다**(사용자 「켜 둔 채로 진행해」 12-12). 12-12 23:22 타이머 회차: rc0 · 같은 내용 제외 71 · 범위 완료 · 상용 0 · last_checked 2026-12-12. 장부에 다음 주 몫 3개(master/batch/health.py·master/health_check.py·master/batch/run.py — 기준선 뒤 재진입) — 다음 토요일(12-19) 02시 뒤 회차에서 채점 예정. 실회차 채점 경로는 아직 0건이라 그 회차 journal(`journalctl -u ax-batch`)을 한 번 볼 것.
   - [주의] H5 확정으로 server.py 대상 플랜은 전략 질문이 걸린다(의도). agy 는 12-12 21:51 기준 model cooldown 약 16.6시간.
   - 후속 후보(등록 전 물을 것): 징후 라벨 표 중복(health_page.py·health_check.py). H5 라우트 분리는 #1217 로 진행 중.
   - 실측(12-12, HEAD b83e78f): `--all` 311 검사 · 의심 92 · LLM 0 — 상위 master/context_search/paths.py 116.67 · master/task_queue/server.py 109.21. 정적 점수는 1차 선별이지 확정이 아니다.
   - 사용자 결정(2026-12-12): 주말 검사는 **1차 선별**, 1차 범위는 **주중 수정 목록만**, 기준은 **재현율**. `batch.weekly_health: false` 는 의도적 비활성 — 켜는 것은 사용자 결정.
   - agy 개인 한도 429 소진(12-13 05:27 무렵 리셋 예상) — 그때까지 리뷰 큐 agy 쿨다운.
1. 마일스톤 9 열린 일감 — 재조회 뒤 사용자가 고른다. [#1197](http://192.168.0.57:8080/issues/1197)(인수인계 때 마운트·마스터 로컬 `ax-client` 태그 대조) 포함.
   작은 일감은 #1198 경량 절차를 고를 수 있다(ax-plan 스킬 4-1 — 스펙 질문에 lightweight 인자).
2. [#1200](http://192.168.0.57:8080/issues/1200)·[#1201](http://192.168.0.57:8080/issues/1201) — #1199 경량 시범 관측 둘(12-12 등록). #1201 은 재현 근거 방식 결정이 남았다.
3. [#1205](http://192.168.0.57:8080/issues/1205) 변경 기준 국소 테스트와 검사 출력 토큰 중복 줄이기(#1175 ②·④, 12-12 등록) — 사용자 지적에서 나옴, 인터뷰부터.
   토큰이 어디서 중복되는지(출력 양인가 실행 횟수인가)는 아직 안 쟀다.

## 앞서 끝낸 일감 — #1241 · #1240 · #1239 · #1238 · #1237 · #1235 · #1234 · #1232 · #1230 · #1229 · #1228 · #1227 · #1226 · #1225 · #1223 · #1222 · #1221 · #1220 · #1219 · #1218 · #1216 · #1215 · #1214 · #1213 · #1212 · #1211 · #1210 · #1209 · #1204 · #1203 · #1202 · #1128 · #1199 · #1198 · #1194 · #1196 · #1195 · #1193 (그 앞 #1178·#1060·#1057·#1188·#1186·#1187·#1185·#1184·#1167·#1179·#1182·#1183·#1181·#1180·#1177)

- #1217 노드(라우트 분리, 각각 본문 그대로 이동·리포트 한 편): [#1220](http://192.168.0.57:8080/issues/1220) 기반 `35bb107`·319 · [#1222](http://192.168.0.57:8080/issues/1222) wayfinder `d50c173`·321 · [#1223](http://192.168.0.57:8080/issues/1223) fixes `38a84c9`·322 · [#1225](http://192.168.0.57:8080/issues/1225) redmine `674c7aa`·323 · [#1226](http://192.168.0.57:8080/issues/1226) issue_plan `554a2ac`·324 · [#1227](http://192.168.0.57:8080/issues/1227) works `6edbb89`·325 · [#1228](http://192.168.0.57:8080/issues/1228) ontology `8754ef4`·326 · [#1229](http://192.168.0.57:8080/issues/1229) core `f7d41d2`·327. 노드마다 sweep 실패 0 · 통합 271/0 · 재기동 판정 · 운영 대표 경로 실측(C4).
- [#1230](http://192.168.0.57:8080/issues/1230) #1217 회고(verify, 코드 무변경) — 크기 기준 후보 0 · 후보는 검사 소스 읽기 8곳/5파일 · 검사 결합(#1222~#1228 에 검사 8파일 15회 수정) · ctx 밑줄 메서드 9종 74회. 결론 Tidy Later → 아이디어 [#1231](http://192.168.0.57:8080/issues/1231). 리포트 328 `092db17`.
- [#1221](http://192.168.0.57:8080/issues/1221) 재검증 중 닫힌 프리필 판정표 갱신 차단 수정 `62c2133`·320.
- [#1218](http://192.168.0.57:8080/issues/1218) #1217 P1 골 쪽 분석(검증) — AST 의존표 90 · 진입 계약 · 스냅샷·대표 응답 실측 · 결정표 사용자 확정. 리포트 317 `bb4a0b5` · 코드 무변경.
- [#1216](http://192.168.0.57:8080/issues/1216) #1192 검증 노드 — weekly_health 를 켜고 12-12 23:22 타이머 회차 실측: F4 통과(rc0·결과 줄·범위 완료·상용 0) · F3 사용자 판정 통과(73 = 같은 내용 제외 71 + 기준선 뒤 재진입 2). 리포트 316 `578eddf` · 코드 무변경.
- [#1215](http://192.168.0.57:8080/issues/1215) #1192 작업 노드(수정) — `master/health_check.py` checked_unchanged 에 rule_version 인자 · `master/batch/health.py` 정적 분기가 hc-static 같은 내용을 빼고 회당 상한 없이 채점(LLM 분기 무변경). 커밋 `b009e56` · 리포트 315 · sweep 실패 0 · 통합 271/271.
- [#1214](http://192.168.0.57:8080/issues/1214) #1192 작업 노드(버그) — `master/batch/run.py` Outcome.line 이 weekly_health 결과의 없는 `base` 를 읽던 것을 `baseline`·`revision` 으로(#1109 부터 어긋남) · test_batch 두 반환 모양 검사. 커밋 `30d28dd` · 리포트 314 · sweep 실패 0 · 통합 271/271.
- [#1213](http://192.168.0.57:8080/issues/1213) #1192 검증 노드 — weekly_health 를 켜 22:18 회차 관측: 검사 됨(76→73·LLM 0) · 출력 KeyError 로 ax-batch 실패 → 다시 끔. F2 불통과 · F3① 통과(누락 0) · F3② 불통과(용량·재검사). 커밋 `e2a751b` · 리포트 313 · 코드 무변경.
- [#1212](http://192.168.0.57:8080/issues/1212) #1192 검증 노드 — server.py 상세 검사 1회(agy 쿨다운 → codex 0.8) · H5 사용자 확정(marks 0→1) · preflight 에 확정 표지 — 완료 조건 ①②③ 통과, 코드 무변경. 커밋 `6448689` · 리포트 312. H5 수정(라우트 분리)은 별도 일감 후보.
- [#1211](http://192.168.0.57:8080/issues/1211) #1192 노드 — 플랜 제안 진단(`health_check.preflight`)에 `static` 구획(저장된 hc-static:1 중 징후 있는 대상·점수·근거·stale, 채점 안 함) · ask 에 「(정적 의심)」 · 전략 관문 무변경(정적 의심 30%라 걸면 플랜 대부분이 막힘). 커밋 `8315a32` · 리포트 311. 후보: 징후 라벨 표가 health_page.py·health_check.py 두 곳.
- [#1210](http://192.168.0.57:8080/issues/1210) #1192 P2 — `health_check screen AXCluster --all`(운영 Python 전체)·`--class 이름…`(정확한 이름 ClassDef 정의 파일, 못 찾으면 rc 2·기록 0), 상호 배타 · 범위 옵션은 주간 장부 무변경 · DB 라벨 칸이 없어 범위는 run id 머리(`static-all-`·`static-class-`)로 남김. 커밋 `627e91f` · 리포트 310 · sweep 실패 0 · 통합 271/271.
- [#1209](http://192.168.0.57:8080/issues/1209) #1192 P1 — LLM 없는 주간 Python 정적 선별(징후 5종·강도, `health_static.py`, hc-static:1). Codex · 커밋 `b83e78f` · 리포트 309 · 인계 생략(사용자 거절)이라 이 문서에는 #1210 때 반영.
- [#1204](http://192.168.0.57:8080/issues/1204) 공식 통합 검사 제외 26 → 1(커밋 `25a5e0f`): 25개를 `checks.json` 에 편입(246 → 271) · `EXCLUDED_FROM_INTEGRATION` 은
  「파일 → 사유」 dict(`test_sandbox` 하나 — 실 서비스 유닛을 봐서 격리에서 안 돈다) · `test_nowork`·`test_rounds` 끝줄에 통과/전체 출력. 편입 전 격리 3회 25/25.
  [주의] 변경 기준 국소 테스트·토큰 중복은 다루지 않았다 — 판정표 B 를 좁혀 적은 탓(사용자 지적) → #1205.
- [#1203](http://192.168.0.57:8080/issues/1203) 🔴 **마감 뒤 인수인계서는 묻고 허락할 때만 쓴다**(사용자 12-12, 커밋 `90aea4b`). 마감 응답 `handoff_ask`{question,yes,no}
  의 질문을 decision 으로 묻는다 — 허락: 인계 커밋·push 뒤 wrapup 한 번 · 거절: `master.issue_wrapup <N> --no-handoff`(인계 커밋 없이 배달,
  노트 「인계 생략 — 사용자 거절」). 플래그 없이 부르면 종전대로 rc 2 에서 같은 질문을 안내. 규칙 §1.9 · ax-plan 3-1 갱신.
  부모 [#1175](http://192.168.0.57:8080/issues/1175)(CS 개선안 종합 검토)는 판정표 노트를 남기고 아이디어로 유지 — 하위 A=#1203 · B=#1204(완료) · #1205(열림).
- [#1202](http://192.168.0.57:8080/issues/1202) 코드모드 토큰 비교 재측정 — 비슷한 규모끼리(리포트 306 md·html). 85건 전체 변경 줄 수 층화·짝짓기:
  출력·응답 수·줄당 출력 모두 「불확실」 — 작은 일감(<109줄)만 0.56~0.71배, 중간·큰·짝짓기 0.82~1.04배 차이 없음. 캐시 지표는 12-03 압축 고정(2.1.334)과 분리 불가.
  #1128 의 ② 판정과 그 정정 노트의 「늘었다」는 꺼짐 10건 표본의 산물(사용자 지적 둘: 규모 미통제 · 압축 체제로 모수 축소).
- [#1128](http://192.168.0.57:8080/issues/1128) 코드모드 토큰 사용량 비교(검증, 리포트 305 md·html). 전체 0.59배로 줄었으나 절감은 12-03(2.1.334)부터의 366k 문맥 압축에서 왔다 —
  같은 압축 체제 안 코드모드 켬/끔은 0.89배 「차이 없음」(꺼짐 표본 10건). 코드모드 설정은 그대로.
- [#1199](http://192.168.0.57:8080/issues/1199) 사용량 화면 tmp_ax 라벨에 `.ax-worktrees/ax-*` 추가(`f2cd7db`) — **#1198 경량 절차 첫 실제 시범**.
  인터뷰(버그 분류·조사·명세·재현·파급) → 스펙 질문 경량 1번 → 스펙+경량 플랜 동시 등록 → T1 헤드리스 fa3df278578b 통과(21초·0.42달러)
  → 「다음」 → T2 d95c9846488a 통과(검사 2개·14초·0.38달러) → 「다음」 → 마감 미리보기 경량 근거 → 승인 → `[ax:lightweight-close]` 노트.
  추가 권한 요청 0. #1198 C5 충족(실측 점유 해제). 경량 일감이라 리포트 없음 — 근거는 #1199 노트.
- [#1198](http://192.168.0.57:8080/issues/1198) 사람 승인형 경량 일감 절차 — 스펙 질문에서 경량 선택 시 승인 범위(파일·검사 argv)로 경량 플랜(T1 구현·T2 검증·T3 마감)
  · `master/lightweight_run.py` 가 `claude -p --permission-mode dontAsk --permission-prompts none --strict-mcp-config` + 단계별 `--tools`
  + 허용 목록으로 실행 → git 대조·stream-json 판정(통과·실패·범위 밖 중단) → 사람의 보완·재실행·다음(prompt_id 대조) → 「다음」 없으면 완료 거절
  · finish 경량 관문·`[ax:lightweight-close]` 노트(경량 일감은 별도 리포트 없음). 커밋 `b2faaa7`·`1953369`·`426238f` · 리포트 304.
  T1 은 Codex 시작·토큰 소진 → Claude 인수. 헤드리스에서는 코드모드가 켜지지 않는다(실측·사용자 관측).
  C5 는 #1199 마감에서 실물로 충족(12-12). 결과는 Redmine 마감 노트.
- [#272](http://192.168.0.57:8080/issues/272) 처분 완료(12-11): ModularStage 그룹 859 = 문서 859 · `--verify` 어긋남 0 · 백업 `/home/sim/ax-state/backup-272-ModularStage-context-2026-12-10T1602.tar.gz` 보관 중.
- [#977](http://192.168.0.57:8080/issues/977) MCP 테스트가 `AX_TASK_QUEUE_ROOT`에 임시 큐 경로를 전역 등록하던 설정을 제거하고 stdio 큐 초기화에 임시 경로만 주입했다. 비라이브 판정과 Redmine 설정 해석자 호출 0회 확인. 구현 `c99fb52`, 리포트 303 `f5f1235`, 공식 통합 244/244, 전수 270파일 실패 0. 서비스 재기동 대상 없음. 이 인계 커밋 직후 배달 예정, 결과는 Redmine 마감 노트.

- [#272](http://192.168.0.57:8080/issues/272) Public/Private 로 갈린 .h/.cpp 를 한 문서로 — `md.group_key`(키에서 Public/Private 만 제외) · 합성 문서 머리말
  `sources`(코드 기입, 없으면 대응 불명 — 짐작 안 함) · 문서↔소스 대응 8곳 단일화(stale·context_audit `unmapped`·health_check·issue_classifier·plan_generator·__main__ one)
  · 처분 모듈 `master/context_synth/regroup.py`(드라이런·--apply·--regen·--verify, **마운트 필수** — 사용자 12-11) · 이름 짐작 금지 검사. 커밋 `96127bf` · 리포트 302.
  [주의] 처분 전에는 ModularStage 새 키 155그룹이 문서 없음으로 보이고 `test_onboard` 라이브 2칸이 실패한다(사용자 결정: 예상 상태, C5 조건).
  [주의] `sources`가 없는 문서는 health_check 주제 검색 대상에서 빠진다. AXCluster 12-11 재조회는 일치 578건으로 보강 대상 0건이다.
- #1194 C4 · #1195 C4 충족(12-11 새 세션 — 저널 고정 트리 4건 `.ax-worktrees` · `issue.verify` 제안 ①) → 점유 해제.

- [#1194](http://192.168.0.57:8080/issues/1194) 임시 worktree 를 `/home/sim/ax-cluster/.ax-worktrees/` 에(공용 헬퍼 `master/temp_worktree.py`).
  범위 축소(사용자 12-10): 본문 ①②(잔재 오판정·보류 승격)는 #1193 `cba6b21` 로 이미 해소 — 남은 원인 = 격리 /tmp 유닛(ax-projects·ax-task-queue)과
  비격리 유닛이 같은 저장소에서 prune 하면 사용 중 등록이 지워진다(11-15 관측 1건/590 · unshare 재현). 공유 경로는 `~/.cache` 가 아니다 —
  두 유닛 ProtectSystem=strict · ReadWritePaths 밖. 고정 트리·웨이파인더 시험 머지·doc_sync agy 사본 전환 · agy_trace·session_provenance·leftovers 정렬.
  커밋 `28bb20f`..`73d7e86` · 리포트 301. C4 실측 대기(위 제안 ①).
- [#1196](http://192.168.0.57:8080/issues/1196) 잔재는 고지만 — 세션 시작 `leftovers` 는 한 순간의 스냅샷이고 ③ 을 막지 않는다.
  정리를 고르면 `master/skills/ax-handoff/scripts/conductor.py recheck "<target>" …` 로 재확인(이미 없음 → 목록 제거 여부만 묻는다 ·
  있음 → 현재 판정 · 열거 실패 기계는 「확인 불가」). 계기: 23:52 스냅샷의 ax-indexer 합성 고정 트리(`/tmp/ax-pinned-*`, 수십 초~수 분 뒤
  자동 제거). 리포트 300. 비범위: pinned 트리 판정 변경(스냅샷에는 계속 뜰 수 있다 — recheck 로 거른다).
- [#1195](http://192.168.0.57:8080/issues/1195) 인계 = 점유. 「실측: 마감 뒤」가 남은 채 마감하면 잠금이 풀리지 않고 **실측 점유**
  (`issue_lock` verify 칸) — 다른 일감 시작·작업중 전이 거절, `get_orchestration_tool` `issue.verify` · ax-handoff 제안 ① 맨 앞.
  「실측: #N」은 점유 없이 #N 마감 때 넘어온다. 실측 통과 → `C<n> 충족`(0 이면 해제) · 실패 → 새 일감 0, 사람에게 묻고
  `C<n> 실측 실패`(원인:·태스크: + 답) → Redmine 「진행」 재개 → plan_propose/plan_set/issue_start. 리포트 299 · 커밋 `4d50e6c`..`14608f5`.
  C3 충족(재기동 뒤 스냅샷 `issue.verify: []`) · C4 실측 대기(위 제안 ①). [주의] #1195 자신은 옛 MCP 로 마감해 점유가 없다.
  후속 후보: `docs/issue-spec.md` 실측 대기 설명에 실측 실패·점유 미기재(대상 밖이라 안 고침).
- [#1193](http://192.168.0.57:8080/issues/1193) 완료(12-09 23:05, C4 새 세션 실측 통과 — 리포트 298 · #1193 노트).
- [#1193](http://192.168.0.57:8080/issues/1193) 세션 시작 인수인계 확인에 잔재 목록 — `get_orchestration_tool`·ax-handoff CLI `snapshot` 응답에
  `leftovers`(마스터·워커 worktree·브랜치 #333 재사용 + stash + 홈 mktemp형 폴더 + origin `issue/*`, 판정 셋). 웹·ax-mode·`set_worker` 는 그대로.
  ax-handoff 스킬이 그 목록을 **보고 첫 절**에 싣는다. 커밋 `ca85b83` · 리포트 297. 계기: 12-03 Codex 임시 worktree 가 「사용자 결정」 꼬리표로
  6일 옮겨졌다(발화 근거 없음). 🔴 **C4 실측 대기 — 다음 세션 「인수인계서 확인해」 보고 첫 절에 아래 「남은 정리」가 뜨는지 확인한 뒤
  사람 승인으로 정리**(사용자 12-09). [주의] 판정 `stop` 이 새 미커밋 검사 파일을 「변경 밖」으로 셌다(아래 미등록 후보와 같은 결함 — 사용자 결정으로 계속).

- [#1178](http://192.168.0.57:8080/issues/1178) doc_sync 생성 레인에 `agy` 추가(`master/doc_sync/agy_lane.py`). 리포트 296.
  전제 정정(사용자 12-09): 「agy 는 쓰기를 못 막으니 안 쓴다」가 아니라 **수정 허용 파일을 등록 정본 1개로 고정**하고
  운영 HEAD 의 임시 사본에서 agy 가 직접 고친 뒤 사본 변경 경로·사본 HEAD·운영 HEAD/ref/status·원격 ref 를 대조 —
  범위 밖 변경·커밋·push 면 그 문서 실패. 기본 레인 codex 유지 · 대조 리뷰어 codex 하나. 실물 `modules` 1건 통과
  (agy 109초 · 입력 18.6만 · codex APPROVE). 그 수정안은 **적용하지 않았다** — 스크래치패드 파일은 12-09 22:02 재부팅으로 사라졌다.
  후보: 공용 `agy_cmd`/`call_agy_why` 에 지시 인자를 열어 `agy_lane` 사용량 루프 중복(약 10줄) 제거.

- [#1060](http://192.168.0.57:8080/issues/1060) 체크리스트 「실측 대기」 상태 — 미확인→실측 대기(대역 근거 +
  「실측: 마감 뒤」/「실측: #N」 + 사용자 답) · 마감을 막지 않고 「리뷰 요청」 노트 끝에 목록 · 실측 뒤 충족(닫힌 일감도).
  리포트 295. [주의] 마감 노트 목록의 첫 실물 확인은 **다음 일감 마감**에서 — 마감 뒤에만 확인되는 항목은 이제 「제외」가
  아니라 「실측 대기」로 둔다.

- [#1057](http://192.168.0.57:8080/issues/1057) decision 질문 답 기록 도구 — `ax-projects:interview_answer_tool` ·
  8101 `/api/v1/interview/answer` · `ax-client interview_answer`. 장부를 닫고 일감에 `[ax:decision v=1]` 노트.
  멈춤 관문 GATED 에 decision 추가(답 미기록 턴 종료를 Stop 이 막는다). 리포트 294. [주의] 마스터 MCP 는 세션 stdio 라
  새 도구는 `/mcp` 재연결 뒤 보인다. 실물 확인(C2)은 마감 노트.

- [#1188](http://192.168.0.57:8080/issues/1188) #1186 후속 — 화면 5파일(commit_flow·fixes_page·nav·onboarding·gate_flow_page)과 docs/17 의
  낡은 서술 정정: 퇴고는 「상용 2차(작성 계열과 다른 Antigravity·Codex, #920·#1072)」, 골조 게이트는 「등재 뒤 커밋·push 전 검사·막히면 파견 안 됨」.
  docs/17 ⑥ 결정 문장은 보존 + [갱신] 주석. 리포트 293. 재기동 뒤 8103 실화면 확인은 마감 노트.

- [#1186](http://192.168.0.57:8080/issues/1186) 문서 최신화(`master.doc_sync`) 세 결함. 리포트 292.
  ① draft 뒤 **근거 대조 패스**(`doc_sync/verify.py` — 작성 레인과 다른 계열, codex 작성이면 agy · fail-closed · 충돌·근거 없음 문서 제외,
  `apply` 는 대조 승인 기록 없는 update 거절) ② `apply --confirm` **쓰기 전 관문**(활성 잠금·main 아님·main≠origin/main·대상 미커밋 → 쓰기 0)
  ③ **적용분 자동 커밋·push**(`#838` 「자동 커밋 안 함」 계약을 사용자 12-06 요청으로 바꿈, 실패 rc 1·미푸시 표시).
  등록부 readme·modules 근거에 `checks.json`, 흐름도 2곳(commit-flow 퇴고 주체 · gate-flow 골조 게이트 시점) 정정.
  [주의] draft 마다 상용 호출 +1(대조). 일감 작업 중에는 `apply --confirm` 이 거절된다 — 그 일감 worktree 커밋으로.
  실측: 실제 codex 수정안 agy APPROVE · 주입한 틀린 주장 agy 차단. 후속 [#1188](http://192.168.0.57:8080/issues/1188) — 화면 코드·설계 문서 4곳의 같은 낡은 서술(사용자 결정: 별건).

- [#1187](http://192.168.0.57:8080/issues/1187) issue-flow 연결 라벨 2개가 흐름도 밖(4513956) → 축약(「운영 main 반영 시」·「커밋 반영 시 리뷰 큐」).
  재발 방지: `flow_svg.label_layout`·`label_problems` 공용화 · `doc_sync.apply` 가 흐름 문서 수정안의 **새** 라벨 배치 위반을 거절(기존 위반은 허용).
  손 편집은 막지 않는다 — sweep 의 test_flow_labels 몫. 리포트 291. sweep 실패 0.

- [#1185](http://192.168.0.57:8080/issues/1185) Python 작성 단계 규범 스타일 — PEP 8(코드)·PEP 257(docstring)을 새로 쓰거나 고치는 줄에만.
  표면 4곳: `lanes.py` `INSTRUCTION_PY`(lane) · `ax-work` 스킬 §3(claude/codex 지휘자) · `AGENTS.md`·`CLAUDE.md`(마스터 세션).
  `runner.py` 는 무변경(#832 고정 해시 — ax-work 가 대신). 린터·기존 코드 정렬은 비범위. 리포트 290. C4(배달본 확인)는 마감 노트 몫.
  전수 검사에서 변경 밖 실패 1 — `test_flow_labels` ③ issue-flow 라벨이 SVG 밖(4513956 이 넣음) → [#1187](http://192.168.0.57:8080/issues/1187).

- [#1184](http://192.168.0.57:8080/issues/1184) Python 리뷰의 「코딩 컨벤션」 지적을 저장 직전에 뺀다(`review_gen.drop_python_conventions`,
  누적 276건 중 applied 13 실측). C++ 컨벤션·안전성 절은 그대로. 리포트 289. 열린 Python 컨벤션 지적 82건 마감 뒤 dismissed 완료
  (처음 센 85 − 이번 4건 applied = 81, 1건 증분의 출처는 미확인).
  후속 #1185 는 2026-12-07 완료.

- [#1167](http://192.168.0.57:8080/issues/1167) 건강도 진단 오입력은 멈추고 원인 고지(리뷰 9항목 applied). 리포트 288.
  플랜 진단 오입력 → 플랜 제안 거절 · 검색 경고 「입력 불일치」 · 세션1 런처 확정 H 형식 불일치 → BLOCKED(rc 4) ·
  형제 비교 그래프 불일치 → 그 클래스만 중단(`Result.graph_mismatch`).

- [#1179](http://192.168.0.57:8080/issues/1179) R443-1 — `master/test_rounds.py` 함수 안 임포트 20줄을 최상단으로(동작 무변경, 통과 줄 94 유지). 리포트 287.

- [#1182](http://192.168.0.57:8080/issues/1182) R703-1·2 — `master-local` 이 명시한 정본 스킬(`MASTER_CLIENT_SKILLS`)의 부재를
  `missing_source` 로 실패 처리하고, `skills_dir` 가 없어도 그 링크를 만들고 대조한다. 리포트 286 · 트레일러로 R703-1·2 applied.

- [#1183](http://192.168.0.57:8080/issues/1183) 리뷰 대응 일감은 고른 마일스톤 없이 생기지 않는다. 리포트 285.
  `create_review_tickets` 미리보기가 `milestones`(열린 버전)·`milestone_recommended`(이름에 「버그」)를 싣고, 생성은 `milestone` 이
  없거나 열린 버전이 아니면 쓰기 0 거절 · ax-fix ④ 가 미리보기와 함께 묻는다. 계기: #1179·#1182 가 마일스톤 없이 생겼다(사후 이동함 —
  둘 다 마일스톤 9 - 버그/개선). 사용자 지적: 세션 메모리가 아니라 배달되는 스킬·코드를 고친다.

- [#1181](http://192.168.0.57:8080/issues/1181) 리뷰 목록 작성자 필터(#1170 F1 졸업). 리포트 284.
  `GET /fixes?author=` · `list_fixes` author · `fix_flow list --author` — 쉼표 목록 · 대소문자 무시 완전 일치 · H 문서 제외 · 별칭 없음
  (「내 리뷰」 = `SimSeoWon,Simkung`). 재기동(22:34) 뒤 실측: `--author Simkung` 11건 · 이름 없는 값 거절.
- [#1180](http://192.168.0.57:8080/issues/1180) ax-fix 마스터 확장 + 일감·번호·기간·미결 필터(리포트 283). 마스터 사용은
  `fix_flow.py --config-root ~/.local/share/ax-client fetch|check R…` · 적용 단계는 거절 → 「일감으로」 → ax-plan.
- #1177 R 항목 → Redmine 일감(리포트 282).

## 리뷰 대응 흐름 — 웨이파인더 Root #1170 (완료 2026-12-06)

- 목적: 자동 리뷰는 잘 모이지만 피드백 처리가 번거롭다 — 입력(작성자·개발 일감·R 번호·기간·전체[관리자]) → 수집 → 유효성·고지 →
  Redmine 일감 → 트레일러 마감을 한 플로우로.
- 완료 노드: #1172(P1 골 분석 — 결과는 노트) · #1173(P2 현재 상태 판정표 — 맞음 4·틀림 1·모름 5) · #1176(트레일러 누락 경고).
- 완료 노드 #1177(P1 R→일감 생성). F3 해소: 리뷰 문서당 일감 하나 · 선택 행 `accepted`+`issue=#N`.
- 완료 노드 #1180(F5 졸업 — ax-fix 확장 + 서버 필터) · #1181(F1 졸업 — 작성자 필터).
- F2 는 「기존 것으로 충분」(fix_flow 사실 단서 + 사람 판단)으로 걷었고 F4(관리자 판별)는 범위 밖(사용자 2026-12-06).
- Root #1170 은 사용자 동의로 마감(「완료」). 그 뒤 R703 판정 → R703-1·2 를 [#1182](http://192.168.0.57:8080/issues/1182)(master_local 추가 스킬 링크 — 정본 누락 조용히 건너뜀·진입 조건)로, R703-3 기각.

## 착수 전 확인


## 운영 상태 (말하기 전에 재조회)

- 2026-12-12 16:08 KST: 마스터 main=`25a5e0f`(+ 이 인계 커밋) → origin push. 이 커밋 직후 #1204 wrapup(재기동 판정·배달) — 결과는 Redmine 마감 노트.
  #1199 마감 뒤 `ax-task-queue`·`ax-projects` 10:25 재기동(의존 변경·옛 코드 판정) — 마스터 MCP `/mcp` 재연결 필요.
- **마스터 재부팅 2026-12-09 22:02**(그 앞 01:38) — 상주 셋 22:02 기동, #1193 마감 뒤 `ax-task-queue`·`ax-projects` 22:25 재기동.
  `.2` 세션 1(janus 로그인)·`.33`·`.43` 상태는 조회하지 않았다(잔재 열거 SSH 는 세 대 모두 응답).
- agy 인증: 12-09 02:04 `agy models` 정상 · 실제 생성 성공(12-07 만료 관측은 해소된 것으로 보임).
- 작업 잠금: 없음(#1204 마감 12-12). 마스터 마지막 담당 `claude`(2026-12-11 23:58 기록 — Codex 토큰 소진 뒤 #1198 인수) · 워커 전역 지휘자 `claude`(state, 2026-12-01). `get_orchestration_tool` 로 재조회.
- 코드모드(`CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1`)가 네 대(.57·.2·.33·.43) `~/.claude/settings.json` env 에 상시(사용자 2026-12-05) ·
  백업 `settings.json.bak-20261205-codemode` · 근거 리포트 265 · Root #1121.
- 주말 건강도 검사는 꺼져 있다(`batch.weekly_health: true` 인 프로젝트만). 사용자가 켜라고 할 때만 · 검증 전 전체(약 300개) 검사 금지 ·
  켜기와 회차 상한(파일 3·호출 6·10분)은 사용자 결정 몫.
- 건강도 의심(2026-12-06 hc-20261206-143123-f46f7a): H6 `master/issue_flow.py` 0.7 · H7 `master/issue_infra.py` 0.6 — 확정·오판 미기록(사람 몫).
- ModularStage 로 마운트를 바꿀 때 매시 36분쯤 정시 배치를 피한다.
- 웹 「코드 건강도」 `http://192.168.0.57:8103/health-check` · H 번호 확정·오판은 `health_set_state_tool`(사람만).

## 남은 정리 — 없음 (2026-12-09 사용자 승인으로 전부 처리)

- [정정 #1196] 23:52 스냅샷의 `/tmp/ax-pinned-sljt489k/tree` 는 ax-indexer 합성 고정 트리였다(23:51:29 생성 → 23:52:09 자동 제거) —
  `conductor.py recheck` 결과 「이미 없음」. 승인 대상 아님.

- 삭제: 로컬 `issue/1122`·`issue/1124` · `origin/issue/900` · `AXCluster/ax-review-20261010_1742_788_1_46881e71`(#788 r1 검수 트리, 내용은 main 반영) ·
  stash 「#1177 12-06 인계 체크포인트」(낡음).
- 회수 뒤 삭제: stash 「#938 research」·`/home/sim/ax-1097-report.DozwTcVu/` → `reports/research/` 에 커밋(`5a66c02`).
- 다음 세션의 실물 목록 정본은 `get_orchestration_tool` 의 `leftovers`.
## 미등록 후보 (등록·처리 여부 사용자 결정)

- 일감 worktree 안에서 마감하면 그 셸의 작업 폴더가 사라져 다음 명령이 시작되지 않는다(하네스 동작) — wrapup 은 `cd /home/sim/ax-cluster &&` 로 부른다.

- ⑨a `AXCluster/health_rules.yaml` 미사용 잔존(#1130 「모름」).
- `master/health_check.py` `_complexity` 가 `ast.walk` 로 중첩 함수·클래스·람다 본문까지 바깥 함수 복잡도에 합산(agy 지적, 코드상 맞음).
- 저장된 「확인」 진단 5건(`master/context_search/paths.py` 4 · `master/diagnostic_store.py` 1) 사람 대조 전.
- `.2`·`.33` Claude Code 자동 업데이트가 뒤처진 원인 미조사(#1125 에서 `.33` 만 수동 갱신).
- 완료 노드 아래 새 노드 → 조상 재검증이 양방향 성장에서 매 단계 따라붙는다(#1096 과 겹치는지 확인).
- 백그라운드 작업 알림이 입력 장부에 사용자 입력으로 기록된다 · 인터뷰 멈춤 관문과 「스펙 쓴 턴은 멈춘다」 규칙의 충돌.
- 자동 로드 문서 후속 둘(층3 서술 · 레인 순서) — 동의 대상.
- `plan_start_tool` 실패 판정이 미커밋 변경과 플랜 대상 테스트 파일을 「변경 밖」으로 보아 `stop` 을 낸다(#1184 T1 — 커밋 뒤에도 테스트 파일은 밖).
- 이 세션의 `ax-client:create_review_tickets` 스키마에 `milestone` 인자가 없었다(#1183 이전 로드) — 새 세션에서 인자 노출 확인.

## 이어지는 관측 (재조회 필요)

- #1187 doc_sync 흐름 문서 라벨 검사 첫 실제 적용: 다음 `ax-docsync` apply 에서 흐름 문서 수정안이 통과·거절되는 사례.
- #1185 작성 규약 첫 실제 적용: 다음 kind code 파견·마스터 Python 커밋에서 규약이 지켜지는지(강제 검사 없음).
- #1184 첫 실제 적용: 다음 AXCluster 커밋·범위 리뷰 저장본의 1절에 `.py` 행이 없고 로그 「Python 컨벤션 행 N건 제외」가 찍히는지.
- #1169·#1171 트레일러 · #1176 Review-Items 경고 첫 실제 적용(다음 리뷰 수정 일감 · `.33` 은 첫 게임 마감) · #1092 다음 웨이파인더 다중 사이클 최종 마감 때 사이클별 작성 계열 대조.
- #1109 주말 건강도 첫 정규 실행 · #1059 상주별 재기동 대기.
- #1050 P4 원격 착수·제출·검수: 워커 Gitea `wayfinder/*` push 권한 · 원격 지휘자 지시문 미실측 — Root #1008 P5 대기.
- `ax-indexer` 30분 timeout 회차·#971 개명 합성 · #964·#966 `ax-batch` · agy 처리량 · #942 relay 한도 · #943·#950 로그 줄.
- Root #741: claude 비대화형 session_id 실측 미발생 · ax-gemini 경로 · 원인 모름 세션 1,269.
- 리뷰: 해시별·종합 리뷰는 도착하는 대로 그 일감 노트로 붙는다. 미처리 R 번호 #929·#930·#931·#934·#829·#942 노트.

## 운영 계약 (놓치기 쉬운 것)

- 일감 흐름: `plan_start_tool` → 인터뷰(분류→조사→명세→재현→파급→스펙) → 플랜 제안·동의·등록 → `issue_start_tool`(`.ax-issues/<N>` worktree)
  → 태스크 마킹 → `issue_finish_tool` → `master.issue_wrapup <N>`(재기동 → 인계서 대기 rc 2 → 인계서 커밋·push → 재실행으로 배달·정렬).
- 리뷰 지적을 고친 커밋은 `Fixes-Review: R12-3` 트레일러(#1169 · `ax-plan` 스킬 3-1절).
- `plan_set_tool`·`interview_*` 는 `answer_context`(prompt_id·action·option)와 `divergence`·`divergence_reason` 이 없으면 거절된다.
- 검사 실패는 `check_result_tool` 로 적고 `plan_start_tool` 판정을 본다 — `stop`(변경 밖)이면 고치지 않고 보고.
- worktree 에는 `.venv` 가 없다 — `/home/sim/ax-cluster/.venv/bin/python`, `AX_PROJECTS_ROOT=/home/sim/ax-cluster`. 마감이 worktree 를
  지우므로 wrapup 은 운영 저장소(`/home/sim/ax-cluster`)에서 부른다.
- 운영 저장소에 다른 세션의 미커밋 파일이 있으면 `issue_start`·`issue_finish` 가 거절된다 — 보고하고 묻는다.
- 웨이파인더: Root 는 작업 영역이 아니다(할 일은 노드 추가) · 노드는 Root 직속 · 노드 마감 응답 `map.next.say` 를 보고에 싣는다 · `wayfinder_claim_tool` 로 선점.
- #979·#980 검색 로그 일감 스냅샷 · `master.search_usefulness` 자동 「후보」 — 확정은 사람만(`rag_label_tool`).
- #211 검색 가중치는 정답 집합(`reports/203-211-ground-truth.tsv`) 위에서만 · 리포트 203 개선안 5건은 사용자 결정.
- `.2` 시계가 마스터보다 약 20초 늦다 — 병렬·로그 상관은 마스터 시각으로.
- ⑦ 전진·finalize·파괴적 Git·자동 로드 문서 변경은 기존 사람 게이트를 따른다.

## 바로 다음 작업

- 맨 위 「바로 이어서 할 일 — 계단식 건강도 선별 Root #1224」를 따른다. 그 밖의 후보는 마일스톤 9의 열린 일감을 재조회한다.
- 세션 시작: `ax-handoff` → `get_orchestration_tool` → 이 문서와 실제 상태 대조 → 제안 순서로 보고.
