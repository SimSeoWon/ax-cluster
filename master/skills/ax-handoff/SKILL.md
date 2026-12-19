---
name: ax-handoff
description: AX 마스터 Claude/Codex 세션을 교대하거나 토큰 소진 뒤 작업을 이어받을 때 인수인계와 실제 상태를 대조하고, 마스터 담당 기록 및 사용자가 선택한 워커 지휘자 모드를 기존 도구로 연결한다.
---

# ax-handoff — 인수인계와 지휘 상태

## 목차

- 사용 예
- 개요
- 작업 복원
- 마스터 담당과 워커 지휘자
- 다음 인계

## 사용 예

이런 발화로 이 스킬이 쓰인다:

    「인수인계서 확인해」 → 작업 복원 · 제안 순서 보고
    「잔재 정리하자」     → conductor.py recheck 로 재확인한 뒤 항목별로 묻는다 (#1196)
    「지휘자 교대해」     → 마스터 담당과 워커 지휘자

## 개요

정본: `~/ax-cluster/master/skills/ax-handoff/SKILL.md`.
근거: [`docs/15-orchestrator-handoff.md`](../../../docs/15-orchestrator-handoff.md) §15.4,
[`docs/orchestrator-rules.md`](../../../docs/orchestrator-rules.md) §2,
[`docs/16-worker-orchestrator-mode.md`](../../../docs/16-worker-orchestrator-mode.md) §16.6·16.9·16.10.

## 작업 복원

작업 위치는 `/home/sim/ax-cluster`로 맞춘다. 읽기 전에 `rg --files`로 실제 경로를 확인한다.
인수인계서 `docs/orchestrator-handoff.md` 한 벌과 공용 규칙을 읽고 사용자 보충 내용까지 합쳐
목표·승인 대상·남은 작업·실패·실행 중 작업을 복원한다. 진입 지침이 요구하는 마일스톤·
다중 프로젝트 문서와 `reports/` 전문 읽기도 따른다. 개인 기억을 정본으로 삼지 않는다.

**활성 일감의 인계서를 먼저 본다** (`#1055`). 읽기 전에 `ax-projects:get_orchestration_tool()` 의 `issue`
를 확인한다. `issue.active` 가 일감 번호이고 `issue.newer_handoff` 가 참이면, 그 일감 도중의 인계서가
작업 브랜치에만 커밋돼 있다는 뜻이다 — `issue.worktree` 의 `docs/orchestrator-handoff.md`(없으면
`git show <issue.branch>:docs/orchestrator-handoff.md`)를 main 인계서보다 **먼저** 읽고 둘을 대조한다.
`issue.handoff_commits` 가 그 커밋들이다. `issue.error` 면 조회 실패만 보고하고 잠금 장부를 직접 본다.

**마운트와 마스터 로컬 태그를 대조한다** (`#1197`). 같은 응답의 `client_tag`(`mount`·`local`·`match`·`fix`)를 본다.
`match` 가 참이면 아무것도 쓰지 않고 넘어간다. 거짓이면 두 값을 아래 「제안 순서」 맨 앞(실측 점유 다음)에 올리고
복구할지 묻는다 — 로컬 태그가 마운트와 다르면 입력 훅이 마운트 관문에서 거절되어 prompt_id 가 안 나온다.
동의하면 운영 저장소에서 `fix` 의 기존 절차(`master.client master-local --apply` → `--check`)를 돌리고 다시 조회해
`match` 참을 확인한 뒤 인수인계 확인을 이어 간다. `error` 이거나 적용·재검증이 실패하면 오류 원문과 지금 값을 보고하고
멈춘다 — 일치·불일치로 단정하지 않는다.

**보고 첫 절은 「제안 순서」다** (`#1193`, 사용자 2026-12-09 — 잔재·지난 작업 나열은 사람이 안 본다).
실물과 인계서를 대조한 뒤 맨 앞에 할 일을 1·2·3 으로 제안하고 항목마다 그 순서인 이유를 한 줄 붙인다:
① 이전 일감의 미완료 — 🔴 `issue.verify`(`#1195` 실측 점유: 일감·남은 C 항목)가 맨 앞이다. 그 일감이 자리를
쥐고 있어 실측이 끝나기 전에는 다른 일감 시작·작업중 전이가 거절된다. 실측을 해 보고 통과면 `ax-projects:plan_transition_tool`
`C<n> 충족`(실물 근거 — 남은 항목이 없으면 점유가 풀린다), 실패면 새 일감을 만들지 않고 「검증 실패 → 원인 → 추가할
태스크」를 사람에게 물은 뒤 `C<n> 실측 실패`(원인:·태스크: + 사용자 답)로 같은 일감을 다시 연다(`ax-plan` §4).
그다음 인계서·Redmine 노트의 미완료·실행 중 작업 ② 잔재 고지 — `leftovers.proposal` 의 step
순서와 why. **고지일 뿐 ③ 을 막지 않는다**(`#1196` — 스냅샷은 한 순간이라 그 사이 스스로 지워지는 작업 폴더도 잡힌다) ③ 다음 작업 후보(인계서 「바로 다음 작업」, 고르는 것은 사용자). 근거 표는 제안 뒤에 둔다 —
`leftovers.items`(마스터·워커 worktree·브랜치, 마스터 stash, 홈 밑 `이름.XXXXXXXX`, origin `issue/*`)의 판정별
`target`·`reason` 과 인계서 「남은 정리」 대조(인계서에만 있으면 「이미 없음」, 실물에만 있으면 「인계서에 없음」).
「경로 확인 불가」는 서비스(PrivateTmp)가 /tmp 를 못 본 것이니 셸 `git worktree list -v` 로 다시 본다. 「사용자 결정」
꼬리표는 발화 근거가 없으면 그렇게 말한다. `leftovers.error`·`errors` 는 그대로 보고하고, 지우는 것은 승인 뒤에만 한다.

**정리하려는 시점에 다시 본다** (`#1196`). 사용자가 정리를 고르면 지울지 묻기 전에 그 대상들을
`.venv/bin/python master/skills/ax-handoff/scripts/conductor.py recheck "<target>" …` 로 재확인한다(읽기):
`이미 없음` → 「스냅샷 때는 있었는데 지금은 없습니다 — 목록에서 제거할까요?」(지울 실물 없음) · `있음` → 지금의
`verdict`·`reason` 을 보이고 지울지 묻는다 · `확인 불가` → 그 기계 열거 실패(`errors`)를 보고하고 없다고 단정하지 않는다.

- HEAD·브랜치·작업 트리와 dirty diff, 관련 Redmine 일감, 프로세스·서비스·로그를 실제 상태와
  대조한다. 오래된 완료 주장만으로 작업을 중복 실행하지 않는다.
- 확인한 상태와 인계 기록의 주장·미조회·미검증을 구분해 보고한다. 조회 실패를 서비스 장애나
  키 부재로 단정하지 않는다. 비밀값을 출력하지 않고 진입 지침의 기존 조회·권한 절차를 따른다.
- 이전 세션이나 에이전트가 여전히 같은 파일을 쓰는지 불명확하면 읽기 조사만 하고 충돌을
  해소한다. 서브 에이전트 실행 ID 이전을 전제하지 않고 담당 파일·산출물·로그로 인수한다.
- 기존 승인과 분산 방식을 범위·근거와 함께 이어받는다. 교대만으로 승인 범위를 넓히거나
  이미 받은 승인을 다시 요구하지 않는다. 미승인 커밋·푸시·⑺ 전진·finalize와
  `awaiting_resume` 재개 조건은 그대로 유지한다. 실패하면 보고하고 중단한다.

## 마스터 담당과 워커 지휘자

**마스터 담당**은 `claude`/`codex`의 마지막 인수 기록이다. `antigravity`/`agy` 마스터 타입은
#829로 제거했다. 과거 기록은 현재 담당으로 자동 승계하지 않는다. 프로세스 생존 판정·잠금·세션
실행이나 종료 기능이 아니다. **워커 모드**는 `lane`/`claude`/`codex` 전역 선택이며, 대량 생성
레인(`master/work/lanes.py` `DEFAULT_LANES`) 및 보는 일의 모델 체인과 별개다.

실행 전 사용할 스킬 경로와 호출을 알린다. 현재 노출된 `ax-projects` MCP를 우선한다:

    조회       ax-projects:get_orchestration_tool()
    담당 기록  ax-projects:record_master_conductor_tool(agent, why, by)

MCP가 현재 세션에 없으면 기존 정본 함수를 같은 작업 위치에서 호출한다:

```bash
.venv/bin/python master/skills/ax-handoff/scripts/conductor.py snapshot
```

사용자가 마스터 교대를 지시했고 실제 인수를 마친 경우에만 담당 기록을 남긴다. 아래 모드·
사유·기록자는 실제 지시에 맞춘다. 단순 조회나 인수인계 읽기 요청은 기록 변경 승인이 아니다.

```bash
.venv/bin/python master/skills/ax-handoff/scripts/conductor.py record-master codex --why "사용자 지시로 실제 작업 인수 완료" --by codex
```

워커 조회·변경은 [`ax-mode`](../ax-mode/SKILL.md)를 읽고 그 기존 호출을 따른다. 사용자가
명시한 선택이 있으면 준비 검사 후 전환·재조회하며, 선택이 없으면 현재 상태만 확인한다.
토큰 소진이나 마스터 담당 기록만 보고 워커 모드를 자동 선택하지 않는다. 호출 경로가 문서와
다르거나 절차가 불명확하면 사용자에게 먼저 묻고 임시 스크립트·대체 호출을 만들지 않는다.

전역 변경은 새 work 등재의 기본값이다. 기존 `work.worker_mode` 스탬프·진행 조각·라운드에
소급해 덮어쓰지 않는다. 스탬프 없는 옛 work의 전역 참조는 별도로 확인한다. 준비 검사 통과와
실제 원격 실행 성공을 구분해 보고한다.

## 다음 인계

승인된 범위에서 체크포인트를 `docs/orchestrator-handoff.md` 한 벌에 갱신한다. 목표·승인·
HEAD/dirty·검증·미확인·실행 중 작업·다음 작업과 관련 문서/Redmine 링크를 남긴다.
교대를 위해 강제 종료·커밋·푸시·브랜치 삭제를 자동 수행하지 않는다. 비밀값은 기록하지 않는다.
인계서 작성용으로 임시 작업 트리·폴더를 만들었으면 내용이 main 에 들어간 뒤 지울지 사용자에게 묻고,
남긴다면 「남은 정리」에 사유와 그 결정 발화를 함께 적는다(`#1193`). 「남은 정리」에 스냅샷 잔재를 옮길 때는
`conductor.py recheck` 결과로 적는다 — 이미 없는 것을 승인 대상으로 넘기지 않는다(`#1196`).
