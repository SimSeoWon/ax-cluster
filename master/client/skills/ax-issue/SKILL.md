---
name: ax-issue
description: Redmine 일감(`#N`) 하나를 이 기계에서 진행할 때 쓴다 — 인터뷰와 플랜을 마치고, 작업할 클래스가 둘 이상이면 분산 작업을 제안하고, 아니면 이 저장소의 로컬 브랜치 `issue/N`(N = 일감 번호)에서 작업하고, 승인 뒤 `origin main` 에 fast-forward 로 올린 다음 마스터에 마감을 등록한다. 시작·보류·재개·취소도 이 스킬이다. "#N 진행해", "#N 시작하자", "일감 이어서", "다음 태스크", "#N 마치자", "#N 보류", "#N 취소", "플랜 짜자", "/ax-issue" 같은 발화에 발동. Claude·Codex 공용. 이미 워커에 맡긴 분산 작업은 이게 아니다 → `ax-advance` · `ax-review`.
---

# ax-issue — Redmine 일감 하나를 진행하고 마감을 등록한다 (요청자 측)

## 목차

- 개요
- 사용 예
- 0. [중요] 먼저 — 이 스킬인지 가른다
- 1. 도구 — `ax-client` MCP (마스터 8101 대행)
- 2. [중요] 이 기계의 자리 — 사람의 변경은 건드리지 않는다
- 3. 시작 — 플랜이 먼저고, 그다음 분산할지 묻는다
- 4. 진행 — 태스크마다 마킹한다
- 5. 종료 — 승인 뒤 `main` 에 fast-forward, 그 다음 등록
- 6. 보류·재개
- 7. 취소 — 미리보기, 승인, 그리고 브랜치 삭제는 따로 승인
- 8. 거절·실패 — 보고하고 묻는다
- 9. 일감을 「완료」로 닫을 때
- 10. 이 스킬이 바꾸지 않는 것

## 개요

> 마스터가 생성해 배달한다. **손으로 고치지 말 것** — 다음 배달에 덮인다.
> 일감 `#884` T6 · 마스터 쪽 같은 규칙: `master/issue_infra.py` · 플랜 본체 `master/plan_tools.py`

## 사용 예

이런 발화로 이 스킬이 쓰인다(description 의 발동 예):

    「#N 진행해」
    「#N 시작하자」
    「일감 이어서」
    「다음 태스크」
    「#N 마치자」
    「#N 보류」

구획은 위 목차의 제목으로 찾아 읽는다 — 절차는 「0. [중요] 먼저 — 이 스킬인지 가른다」부터다.

## 0. [중요] 먼저 — 이 스킬인지 가른다

| 발화 | 뜻 | 갈 곳 |
|---|---|---|
| `#N 진행해` · `#N 시작하자` · `#N 이어서` · `다음 태스크` · `#N 마치자` · `#N 보류` · `#N 취소` | Redmine 일감 하나를 진행한다. 인터뷰 · 스펙 · 플랜까지는 늘 여기서 한다. 그다음 작업할 클래스가 **둘 이상**이면 분산 작업을 제안한다. 분산하면 `ax-request` 로 넘어가고, 아니면 이 기계에서 구현한다 | [중요] **이 스킬** |
| `일감 등록` · `작업 요청해줘` · `워커한테 시켜` · `골조 확인` | 일감 번호 없이 분산 작업(work)을 마스터에 등재 | `ax-request` |
| `라운드 종결` · `전진시켜` · `티켓 결과 보자` | 분산 작업의 결과 확인과 머지 | `ax-advance` |
| `[리뷰 요청]` 이슈 · `머지 검토` · `검수 요청 받았어` | 분산 작업을 `main` 에 반영할지 | `ax-review` |
| `R12 검토` · `P3 수정` | 자동 리뷰·플랜 수정 항목 | `ax-fix` |

[주의] **`#N` 이 분산 작업의 `[리뷰 요청]` 이슈인지, 사람이 구현할 일감인지 먼저 확인한다.** 분산 작업
이슈는 본문에 `work_id` 나 사이클 표가 있다(`ax-client:redmine_get_issue` 로 본다). 이미 분산 작업으로 진행 중이면
시작하지 않고 `ax-advance` 로 간다. 애매하면 묻는다.

## 1. 도구 — `ax-client` MCP (마스터 8101 대행)

    ax-client:plan_start(issue_id)                                 시작 판정 + 7단계 표 (읽기)
    ax-client:interview_ask(issue_id, stage, question, recommended, confidence, alternatives, gaps, content)   묻기 전 질문 장부 (#1040·#1273)
    ax-client:interview_answer(issue_id, user_answer, answer_context, divergence, divergence_reason)   decision 답 기록 (#1057)
    ax-client:interview_step(issue_id, step, result, user_answer, category, divergence, divergence_reason, inherited_constraints)   착수 전 인터뷰 단계 노트 (#960·#1190)
    ax-client:interview_spec(issue_id, content, user_answer)       인터뷰 끝 — 스펙 영역(ax:spec) 기록 (#960)
    ax-client:plan_propose(issue_id, tasks, checklist, why, autonomy)   플랜 제안 노트 — 태스크·완료 체크리스트·자율성 (#963)
    ax-client:plan_set(issue_id, tasks, why, user_answer)          등록 — 최신 제안과 같은 목록 + 사용자 동의 (#963)
    ax-client:plan_transition(issue_id, task_id, to, note)         상태 전이 — 상태를 바꾸는 유일한 쓰기
    ax-client:issue_start(issue_id, check_only=true)               판정·잠금 점검만 (쓰기 0)
    ax-client:issue_start(issue_id, branch, start_rev, prompt_id)   시작 기록 — 잠금 · Redmine 시작 리비전 노트
    ax-client:issue_finish(issue_id)                               마감 기록 — push **뒤에**, 번호만 넘긴다
    ax-client:issue_finish(issue_id, check_only=true)              push 뒤 범위 확인만 (쓰기 0)
    ax-client:issue_pause(issue_id, end)                           보류 기록 — 잠금 보류 · 노트
    ax-client:issue_cancel(issue_id, confirm, delete_branch, …)    취소 — 기본은 미리보기

[중요] **도구는 기록만 한다 — git 은 이 기계에서 아래 명령으로 한다.** 인프라는 이 기계의 저장소를
만지지 않는다. 프로젝트 태그는 `ax-client` 가 `.ax/config.json` 에서 붙인다.
[중요] **커밋 해시를 도구 인자로 적어 넣지 않는다**(`#933`) — 마감의 끝 해시는 `ax-client:issue_finish` 가 git 에서
읽고, 마스터가 Gitea 저장소에서 범위를 다시 확인한다. 본 적 없는 40자리를 채워 넣으면 등록이 거절된다.
[중요] **잠금·추적 파일을 손으로 고치지 않는다** — 그 파일은 마스터 트윈에 있고, 거절은 고칠 자리가
아니라 보고할 자리다(§8).

## 2. [중요] 이 기계의 자리 — 사람의 변경은 건드리지 않는다

여기는 사람이 쓰는 기계다. 체크아웃에는 커밋되지 않은 `.uasset`·소스가 있을 수 있다.

- 작업은 이 저장소 안에서 로컬 브랜치 `issue/<번호>` 를 따서 한다(사용자 2026-12-25). 저장소를 다른 폴더에 복사하지 않는다.
  도중에 끊기면 그 브랜치에서 이어서 한다.
- 브랜치를 옮기기 전에 `git status --short` 를 본다. 이 일감의 것이 아닌 변경이 있으면 사용자에게 보이고 어떻게 할지 묻는다.
  `reset` · `stash` · `clean` · `restore` · `switch --force` 로 치우지 않는다.
- 커밋에는 이 일감에서 고친 파일만 이름으로 넣는다. `git add -A` 와 `git commit -a` 는 쓰지 않는다.
- 게임 소스(`Source/**` · `*.uproject` · `Config/*.ini` · `Content/**`)를 고치기 전에 **계획을 말하고
  동의를 받는다**(`ax-request` §0.05 와 같은 규칙). 빌드·에디터 실행도 같다.
- 커밋은 사용자에게 묻고 한다. push·브랜치 삭제는 아래 승인 지점에서만 한다. **강제 push 는 없다.**

PowerShell 기준 변수(체크아웃 루트에서):

    $N  = <일감 번호>
    $br = "issue/$N"

## 3. 시작 — 플랜이 먼저고, 그다음 분산할지 묻는다

1. `ax-client:plan_start($N)`. `ok: false` 면 **구현하지 않는다.** 응답의 `next_action` 이 할 일이다.

        interview_needed ↓ 1-0 — 착수 전 인터뷰(플랜·스펙 영역이 둘 다 없다, #960)
        spec_invalid     스펙 영역 태그 오류를 보여 주고 본문을 함께 고친다
        plan_needed      ↓ 1-1 — 스펙 영역은 있고 플랜이 없다. 플랜을 짠다
        no_spec          플랜만 있고 본문에 글이 없는 옛 일감 — 스펙을 사용자와 먼저 쓴다
        plan_invalid     형식 오류를 보여 주고 본문을 함께 고친다
        plan_violations  규칙 위반을 보여 주고 함께 고친다
        blocked          차단 사유·대기 선행을 보고하고 멈춘다
        plan_done        태스크는 끝났다 — 일감 완료는 스펙·승인 규칙으로 따로 판단한다
        resume · next    3 으로 간다

   1-0. 착수 전 인터뷰(`#960`): **순서는 도구가 강제한다** — 앞 단계 노트가 없으면 다음 단계가, 스펙 영역이
   없으면 플랜 등록이 거절된다. 판정 응답의 `interview`(다음 단계·분류 목록)와 `materials`(마스터가 모은 일감
   본문·코멘트·마일스톤·RAG·온톨로지·보고서·최근 완료 일감)가 재료다 — 같은 조회를 다시 하지 않는다.

        분류       첫 질문. 마일스톤·제목·사용자 발화로 예측하고 되묻는다(`interview.categories` 의 label)
        조사       기록 응답의 `guide`(분류 문서 본문)가 무엇을 찾고 물을지 말한다
        명세       사용자 언어로 목표를 되말하고 고친다 — 완료 조건·비범위를 정한다
        재현       분류 문서 steps 에 있을 때만(버그). 없으면 마스터가 건너뜀 노트를 남긴다
        파급 측정   고칠 자리의 호출자·인접 모듈·배달 대상
        스펙 영역   여섯 항목 요약을 보이고 명시 승인을 받은 뒤 `ax-client:interview_spec`

   단계마다 결과를 보이고 사용자 확인을 받은 뒤 `ax-client:interview_step` 으로 기록한다(`result`·`user_answer`
   필수, `category` 는 분류 단계에서만, 조사 단계는 `inherited_constraints` 필수 — 이어받은 제약 목록
   `[{source, forbids, allows(선택)}]` 또는 「없음」, `#1190`). 「다르다」면 그 단계를 다시 기록한다 — 최신 노트가 기준이다. 응답의
   `next` 가 다음 단계다. 질문은 한 턴에 하나, 가설·추정 답을 먼저 보인다. 스펙 영역을 쓴 턴은 거기서 멈춘다.
   🔴 `#1040` — 묻기 **전에** `ax-client:interview_ask` 로 질문을 등록한다(stage · 추천 1번 필수 · 대안 0~3 ·
   확신도 0~100, 70 미만이면 gaps). 관문이 켜져 있으면 현재 입력 훅의 `prompt_id` 로 질문을 등록한다.
   「1. 추천 … 2. … 3. …」로 묻고 보기 밖 의견도 받는다. 질문과 답변을 함께 읽어 의미를 판단한다.
   `user_answer`는 사용자 원문, `answer_context`에는 현재 `prompt_id`, `action`(동의·선택은 confirm,
   보강·수정·모호한 답은 followup, 중단은 stop), 보기 선택 시 `option`(1부터)을 적는다.
   `divergence`(none·add·revise·flip)와 `divergence_reason`으로 해석 근거를 남긴다.
   `followup_required`면 의견을 반영한 질문을 같은 단계에 등록해 보여 준다.
   스펙 영역(`ax-client:interview_spec`)과 플랜 등록(`ax-client:plan_set`)도 같은 계약을 따른다.
   🔴 `#1273` — 기록 응답의 `ok` 를 확인한 뒤에만 「기록했다」고 말한다. `ok: false` 면 사유를 보이고 같은 턴에 다시
   부른다. 앞 단계가 기록되지 않았으면 다음 단계 질문 등록이 거절된다. 스펙 질문은 보일 본문을 `content` 로 실어
   등록한다 — 여섯 항목 제목이 빠지면 승인을 묻기 전에 거절된다.
   decision 질문의 답은 받은 턴에 `ax-client:interview_answer` 로 기록한다(`#1057`) — 장부를 닫고 일감에 결정
   기록 노트를 남긴다. 기록하지 않고 턴을 끝내면 `Stop` 훅이 막는다.
   판정이 `resume`·`next` 면 그 턴에 이어 간다 — 멈추는 것은 물을 것이 있을 때(stage `decision` 으로 등록) ·
   사용자가 멈추라고 했을 때 · 검사가 실패했을 때(§8 대로 보고)뿐이다. 관문이 켜지면 `Stop` 훅이 그 밖의 종료를 막는다.

   1-1. 플랜 짜기: `ax-client:search_context`(task_type=`user_command`, user_request=사용자 원문)로 기존 설계를
   찾고 **현재 소스와 대조한 뒤** 작은 태스크(목표·대상·선행·검증)를 **사용자와 대화로** 정한다.
   태스크와 함께 **개발 완료 체크리스트**(스펙 영역의 완료 조건에서)를 사용자와 정한다 — 모호하면 묻는다.
   **제안**: `ax-client:plan_propose(issue_id, tasks, checklist, why, autonomy)` 로 제안 노트를 남기고 표를 보인다
   (자율성은 비우면 지금 값·없으면 0.5 · 바꾸는 것은 `ax-autonomy` 스킬). 고치면 다시 제안한다 — 최신 제안이 기준이다.
   응답에 `open_decisions_ask`(`#1056`)가 있으면 스펙 열린 결정에서 플랜·구현으로 미룬 줄(`D1`..)이다 — 줄마다 이 플랜에서
   정할지(답) 어느 태스크에서 묻고 정할지 묻고 `open_decisions=[{id, how: plan|task, answer|task}]` 로 실어 다시 제안한다
   (빠지면 새 플랜 등록 거절).
   **등록**: 동의를 받으면 그 목록 그대로 `ax-client:plan_set(…, user_answer=동의 원문)`. `state`·`evidence` 는
   넣지 않는다. 제안과 다른 목록·빈 동의는 거절된다. 새 플랜은 스펙 영역이 없으면 거절된다 — 그때는 1-0 부터다.

2. `ax-client:issue_start($N, check_only=true)`. `lock_state` 가 `paused` 면 §6-2(재개)로 간다.
   `step: distribute` 면 3 으로 간다. 그 밖의 `ok: false` 는 §8 대로 보고하고 멈춘다.

3. 🔴 `#1474` — **분산 작업으로 할지 묻는다.** 작업할 클래스가 둘 이상이면 플랜 등록 응답의 `distribute_ask` 나 위의
   `step: distribute` 가 클래스 목록과 물을 말(`question`)을 준다. 플랜을 등록한 다음에 묻는다. 새로 만들든 고치든
   같고, 대신 정하지 않는다. 묻지 않고 시작하면 4 가 거절된다.

        질문 예: 「작업할 클래스가 인벤토리 · 상점 둘입니다. 분산 작업으로 할까요?
                  1. 분산 작업으로 한다 (추천)   2. 이 기계에서 직접 한다」

   - 분산한다 → 이 일감을 시작하지 않는다(브랜치도 잠금도 없다). `ax-request` 스킬의 `reference/ticket-request.md` 대로
     티켓 초안을 만들고 `parent_issue=$N` 을 싣는다. 이 일감이 그대로 Root 티켓이 된다. 새 일감을 만들지 않는다.
   - 직접 한다 → 사용자가 답한 턴의 입력 번호를 `prompt_id` 에 실어 5 까지 이어 간다(`#1479`). 물은 뒤 같은 창에서 한 말만
     받고, 서버가 번호로 원문을 읽어 일감에 남긴다. 물은 때는 `ax-client:plan_set` 이 `answer_context` 의 `prompt_id` 로
     적는다(`#1484`). 그래서 플랜에 동의한 말은 분산하지 않는다는 답이 되지 않는다. 함께 말했어도 등록한 다음 다시 묻는다.
   - 이 창에서 등록한 플랜이 아니면 물은 기록이 없다. 묻기 전에 `ax-client:issue_start($N, prompt_id="<지금 입력 번호>")` 를
     `check_only` 없이 한 번 부른다. `step: distribute` 로 거절되면서 물었다고 적힌다. `check_only` 는 아무것도 적지 않는다.
   - 목록이 없으면(클래스 하나) 묻지 않고 이어 간다.

4. 로컬 브랜치를 딴다:

        git status --short                                    # 남의 변경이 있으면 보이고 묻는다(§2)
        git rev-parse --verify --quiet "refs/heads/$br"       # 출력이 있으면 브랜치가 이미 있다 → 멈추고 묻는다
        git fetch origin main
        git switch -c $br origin/main                         # 거절되면 출력 원문을 보이고 묻는다
        $rev = git rev-parse HEAD

   `ax-client:issue_start($N, branch="issue/$N", start_rev=$rev, prompt_id="<입력 번호>")` 을 부른다.
   `prompt_id` 는 3 에서 물었을 때만 싣는다.
   - `ok: true` → 잠금이 잡히고 Redmine 에 시작 리비전이 남았다.
   - `ok: false` → 사유를 보고한다. 방금 딴 브랜치에는 커밋이 없다. 되돌릴지 묻고, 승인되면
     `git switch main` · `git branch -d $br`.

5. 첫 태스크를 `ax-client:plan_transition($N, "T1", "작업중")` 으로 옮기고 작업한다.

## 4. 진행 — 태스크마다 마킹한다

- 손대기 **전에** `작업중`, 끝나면 `완료` + `note` 에 근거(커밋 해시·검사 결과). 근거 없는 완료는 거절된다.
- 막히면 `차단` + 사유, 범위 밖이면 `해당없음` + 사유. 응답의 `next` 가 다음 판정이다.
- 개발 완료 체크리스트(`C<n>`)도 `ax-client:plan_transition` 으로 작업 중에 표시한다 — `충족` + 근거 ·
  `제외` + 사유 + `user_answer`(사용자 답 필수). 「실측 대기」는 없다(`#1333`). `ax-client:issue_finish` 는 「미확인」이 남으면 `step: checklist` 로
  멈춘다 — 사용자에게 항목별로 묻고 답을 기록한 뒤 다시 부른다.
- 커밋은 `$br` 에 쌓는다(`git add <고친 파일>` · `git commit` — 사용자에게 묻고). 커밋 전에 `git branch --show-current` 가
  `$br` 인지 본다.

## 5. 종료 — 승인 뒤 `main` 에 fast-forward, 그 다음 등록

1. 점검 (어느 하나라도 어긋나면 멈추고 보고한다 — 고치지 않는다):

        git status --short                                    # 이 일감에서 고친 파일이 남아 있으면 안 된다
        git fetch origin main
        git merge-base --is-ancestor origin/main $br          # $LASTEXITCODE 0 이어야 한다
        $base   = git merge-base origin/main $br
        $end    = git rev-parse $br
        git log --reverse --format="%H %s" "$base..$end"      # 사용자에게 보일 목록

   `--is-ancestor` 가 실패하면 `origin/main` 이 앞서 나간 것이다 — **rebase·머지는 사람이 정한다.**
   목록이 비면 마칠 것이 없다.
   🔴 `#933` — **이 값들은 사용자에게 보여 주는 용도다. 해시를 도구 인자로 옮겨 적지 않는다.** 4 의 도구가
   끝 해시를 git 에서 직접 읽고, 범위의 해시 목록은 마스터가 저장소에서 구한다.

2. [중요] **승인을 받는다.** 한 번에 보여 줄 것: 범위 `$base..$end` · 커밋 목록 · 바뀐 파일 수
   (`git diff --stat $base $end`) · 이어서 할 일(아래 3~5: push · 마감 등록 · `main` 으로 돌아가기 ·
   로컬 브랜치 삭제). 승인 없이 push 하지 않는다.

3. push — fast-forward 만:

        git push origin "${br}:main"

   거절되면 멈추고 출력 원문을 보고한다. `--force` 는 쓰지 않는다. 로컬은 그대로라 잃을 것이 없다.

4. `ax-client:issue_finish($N)` — **일감 번호만 넘긴다**(`#933`). 웨이파인더 노드 일감이면 응답의 `map.next`(`#1075`)가
   그 Root 의 다음 행동이다 — 완료 보고에 `say` 를 그대로 보이고 그 행동을 사용자에게 묻는다(노드 등록은 동의 뒤).
   도구가 이 체크아웃의 `issue/$N` 끝을 git 에서
   읽고, 마스터가 잠금의 시작 리비전부터 그 끝까지의 해시·제목을 저장소에서 구해 실제 커밋이고 `main` 에
   있는지 확인한 뒤에만 등록한다. 응답의 `base`·`commits` 가 2 에서 승인받은 범위·목록과 같은지 본다.
   - `step: "verify"` 로 거절 → 범위가 git 과 다르거나(`verify: "mismatch"`) 마스터가 저장소를 못 읽었다
     (`verify: "lookup"`). 아무것도 바뀌지 않았다. `why` 를 그대로 보고하고 멈춘다 — 해시를 손으로 고쳐 다시
     부르지 않는다.
   - `[git]` 으로 시작하는 오류 → 도구가 `issue/$N` 을 못 읽었다(브랜치를 이미 지웠거나 체크아웃 루트가
     아니다). 서버로 가지 않았다. 원문을 보고한다.
   - rebase·머지로 시작점이 잠금의 시작 리비전과 달라졌을 때만 `base=` 를 싣는다. 그 값은 1 의 `$base`
     출력에서 그대로 가져오고, 등록 전에 `check_only=true` 로 불러 응답의 `commits` 를 사용자와 확인한다.
   - `ok: true` · `registered: true` · `lock_released: true` · `closed: true` → 마감 등록 완료이고 일감이
     「완료」·100 으로 닫혔다(`#889` — main 적용 = 마감). 5 로 간다.
   - `registered: false` → 잠금이 남아 있고 일감도 열린 채다. `why` 를 보고한다. 같은 인자로 다시 부르면
     같은 범위는 `already` 로 처리된다. 로컬 브랜치는 등록이 될 때까지 남겨 둔다.
   - `registered: true` · `closed: false` → 닫기만 실패했다(`why` 에 `Redmine 닫기`). 노트는 남았다 — 보고하고 묻는다.
   - 그 밖의 `ok: false`(링크·노트 실패 등) → `done`·`why` 를 그대로 보고한다.

5. 정리 — 브랜치가 `origin/main` 에서 도달 가능할 때만 지운다:

        git fetch origin main
        git merge-base --is-ancestor $br origin/main          # $LASTEXITCODE 0 이어야 한다
        git switch main
        git merge --ff-only origin/main
        git branch -d $br

   어느 줄이든 거절되면 멈추고 묻는다. `-D` 는 사용자가 정한다.

해시별 커밋 리뷰와 종합 리뷰 결과는 리뷰 큐가 같은 일감에 노트로 남긴다. 기다리지 않고 다음
일감으로 가도 된다(잠금은 이미 풀렸다).

## 6. 보류·재개

### 6-1. 보류 — 잠금을 풀고 브랜치는 남긴다

    git status --short                   # 이 일감의 변경이 커밋 전이면 커밋할지 사용자에게 묻는다
    $end = git rev-parse $br

`ax-client:issue_pause($N, end=$end)` 뒤에 `git switch main`. 보류 중에는 다른 일감을 시작할 수 있다.

### 6-2. 재개

`ax-client:issue_start($N, check_only=true)` 의 `lock_state` 가 `paused` 이고 `$br` 가 있으면:

    git status --short                   # 남의 변경이 있으면 보이고 묻는다(§2)
    git switch $br
    $rev = git merge-base origin/main $br

`ax-client:issue_start($N, branch="issue/$N", start_rev=$rev)` → `resumed: true`. 잠금 기록의 시작 리비전이
유지된다. `$br` 가 없으면 멈추고 묻는다. 창이 꺼져 끊긴 일감(`lock_state: active`)도 `git switch $br` 로 이어서 한다.

## 7. 취소 — 미리보기, 승인, 그리고 브랜치 삭제는 따로 승인

1. 목록을 만든다:

        $commits = @(git log --reverse --format="%H %s" "origin/main..$br")
        $local   = @(git log --format=%H "origin/main..$br" --not --remotes)

2. `ax-client:issue_cancel($N, commits=$commits, local_only=$local)` — 미리보기(쓰기 0). `warning` 이 있으면
   **원격에 없는 커밋은 브랜치를 지우면 되살릴 수 없다** 는 사실과 그 목록을 사용자에게 보인다.
3. 취소 승인을 받으면 `ax-client:issue_cancel($N, confirm=true, commits=…, local_only=…)` — 잠금 해제·「취소」 노트.
   브랜치 삭제까지 **별도로** 승인받았으면 `delete_branch=true` 를 함께 싣는다.
4. 응답의 `branch_delete_allowed` 가 `true` 일 때만 지운다:

        git status --short                   # 이 일감의 커밋 안 한 변경이 있으면 멈추고 묻는다
        git switch main
        git branch -D $br

   노트가 실패했으면(`ok: false` · `step: redmine`) 지우지 않는다 — 커밋 목록이 어디에도 안 남는다.

## 8. 거절·실패 — 보고하고 묻는다

| 응답 | 뜻 | 할 일 |
|---|---|---|
| `status: no_project_tag` | 이 체크아웃의 `.ax/config.json` 에 프로젝트가 없다 | 보고 — 배달 문제다. 우회하지 않는다 |
| `status: not_mounted` | 마스터의 마운트가 이 프로젝트가 아니다 | 보고하고 묻는다. 마운트 전환은 사람이 정한다 |
| `step: requester` | 이 프로젝트는 마스터가 요청자다(`requester: master`, `#931`) — 일감 시작·마감·보류·취소를 이 경로로 받지 않는다. 설정을 못 읽었을 때도 같은 단계로 거절된다 | `why` 를 그대로 보고하고 멈춘다. 다른 호출로 돌아가지 않는다 |
| `step: plan` | 플랜 판정이 ok 가 아니다 | §3-1 로 |
| `step: distribute` | 작업할 클래스가 둘 이상인데 분산할지 묻지 않았다(`#1474`) | `question` 을 사용자에게 묻는다(§3-3). 답이나 입력 번호를 지어내지 않는다 |
| `[ax-source] … 수정이 막혔다` | 시작한 일감이 없거나 브랜치가 `issue/<번호>` 가 아니다(`#1479`, `Source` · `Config` 만) | 까닭을 보인다. 일감을 시작하지 않았으면 §3 으로, 브랜치가 다르면 그 브랜치로 옮길지 묻는다. 한 명령에서 브랜치를 바꾼 뒤 고쳐서 막혔으면(`#1484`) 둘로 나눠 실행한다. 다른 명령으로 돌아가지 않는다 |
| `[ax-source] … 확인하지 못했다` | 마스터에 닿지 못해 막지 않고 통과시켰다 | 사용자에게 한 줄로 알리고 이어 간다 |
| `step: lock` · `#M 작업이 진행 중이다` | 다른 일감이 활성이다 | 그 문장을 보이고 #M 를 완료·보류·취소 중 무엇으로 할지 묻는다 |
| `step: lock` · `잠금 상태를 못 읽었다` | 마스터의 잠금 파일을 못 읽는다 | 보고 — **파일을 손으로 고치지 않는다** |
| `step: span` | 보낸 해시·범위 형식이 어긋났다 | §5-1 명령 출력을 다시 확인하고 보고 |
| `step: redmine` | Redmine 기록 실패 | `why` 를 보고. 시작이면 잠금이 안 잡혔다 |
| `status: plan_refused` | 플랜 규칙 거절(근거 없는 완료·선행 미완 등) | 사유를 보이고 함께 고친다 |
| git 명령 실패 | — | 출력 원문을 보고하고 멈춘다. 고쳐서 이어 가지 않는다 |

## 9. 일감을 「완료」로 닫을 때

일감은 **`ax-client:issue_finish` 가 닫는다**(§5 4 — main 적용 = 「완료」·100, `#889`). 따로 닫지 않는다.
손으로 `ax-client:redmine_note(status_name="완료")` 를 보내면 마스터 관문이 **일감 잠금만** 본다 — 아직 작업 중(잠금
활성·보류)이면 `[주의] … 완료 거절` 로 아무것도 쓰이지 않는다. finish·보류·취소가 먼저다.
리뷰(해시별·종합)는 닫힌 뒤에도 같은 일감에 노트로 붙는다 — 관문이 아니다. HIGH 지적은 실제 코드와
대조해 버그면 고친 뒤 `applied`, 오탐·의도면 `ax-client:update_fix_status(dismissed, note=사유)` — 어느 쪽인지는
사용자와 정하고 별건으로 처리한다.

## 10. 이 스킬이 바꾸지 않는 것

분산 작업의 등재·전진·마감(`ax-request` · `ax-advance` · `ax-review` → `finalize`)과 그 사람 게이트,
게임 소스 동의 규칙, 커밋 승인 규칙은 그대로다. 이 스킬의 `main` 반영은 **일감 브랜치 하나의
fast-forward** 뿐이고, 분산 작업의 `main` 머지와 다른 경로다.
