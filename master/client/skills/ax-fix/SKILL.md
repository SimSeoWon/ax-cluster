---
name: ax-fix
description: 자동 리뷰·주간 플랜·코드 건강도를 번호(R12 · P3 · H12)로 받아 지금 main과 대조한다. 사용자가 고른 항목만 RAG를 쓰는 서브 에이전트가 fix/번호 브랜치에서 고치거나 리뷰 대응 Redmine 일감으로 넘긴다. "R12 검토해볼까", "R12 일감으로 만들어", "#1177 리뷰만 보여줘", "P3 수정해볼까", "H12 검토해볼까", "H12 수정해", "리뷰 목록 보여줘", "플랜 목록", "/ax-fix" 같은 발화에 발동. 분산 작업 검수(#N 리뷰·머지 검토)는 ax-review를 쓴다.
---

# ax-fix — 리뷰·플랜·건강도 항목을 검토하고 적용한다

## 목차

- 개요
- 사용 예
- 0. [중요] 먼저 — 이 스킬인지 가른다
- 1. 흐름
- 2. 단계
- stale 대조
- H 번호 검토와 수정
- 마스터에서 쓸 때
- 3. 멈추는 자리

## 개요

> 마스터가 생성해 배달한다. **손으로 고치지 말 것** — 다음 배달에 덮인다.

## 사용 예

이런 발화로 이 스킬이 쓰인다(description 의 발동 예):

    「R12 검토해볼까」
    「P3 수정해볼까」
    「H12 검토해볼까」
    「리뷰 목록 보여줘」
    「플랜 목록」
    「고칠 리뷰 있어?」
    「#1177 리뷰만 보여줘」 · 「이번 주 미결 리뷰」
    「R12 일감으로 만들어」
    「/ax-fix」

구획은 위 목차의 제목으로 찾아 읽는다 — 절차는 「0. [중요] 먼저 — 이 스킬인지 가른다」부터다.

## 0. [중요] 먼저 — 이 스킬인지 가른다

| 발화 | 뜻 | 갈 곳 |
|---|---|---|
| `R12 검토해볼까` · `P3 수정해볼까` · `리뷰 목록` · `플랜 목록` | 자동 리뷰·주간 플랜의 **수정 항목** | [중요] **이 스킬** |
| `H12 검토해볼까` · `H12 수정해` | 클래스의 건강도 의심과 사람의 결정 | **이 스킬**의 「H 번호 검토와 수정」 |
| `#N 리뷰` · `머지 검토` · `검수 요청 받았어` | 분산 작업을 `main` 에 반영할지 | `ax-review` |
| `라운드 종결` · `전진시켜` | 작업 브랜치 전진 | `ax-advance` |

[주의] **`R`·`P`·`H` 가 붙은 번호를 받는다.** `#209` 같은 번호는 레드마인 이슈 번호다.
원전은 *"리뷰 #4"* 로 레드마인 번호를 불렀으니 섞이지 않게 번호를 한 번 확인한다.

**원전 원칙 그대로다: 리뷰·플랜은 제안이지 지시가 아니다 — 수용 여부는 사람이 정한다.**
자동으로 도는 것은 모으기(마스터)와 사실 대조(파이썬)뿐이고, 「합당한가」와 「고칠까」는 사람이 답한다.

## 1. 흐름

    ① 번호 고르기   ax-client:list_fixes → 표로 보여주고 사용자가 고른다 (스스로 고르지 않는다)
    ② 내려받기      fix_flow.py fetch R12   → .ax/fixes/R12/doc.md · doc.json
    ③ 대조          fix_flow.py check R12   → .ax/fixes/R12/check.md  (지금 origin/main 기준 사실)
    ④ 판정·질의     항목마다 「합당 / 해당 없음 / 의도된 동작 의심」 + 근거 → 사용자에게 묻는다   ← 사람
                    「일감으로」를 고른 항목은 ax-client:create_review_tickets 미리보기 → 승인 → 생성 (#1180)
                    🔴 리뷰 대응 일감은 이 도구로만 만든다 — ax-client:redmine_create_issue 는 본문 Review-Items 를 거절한다 (#1268)
    ⑤ 적용          fix_flow.py prepare R12  → **고칠 자리를 사람에게 먼저 말하고** 수락분만 고친다
                    → fix_flow.py diff R12 로 확인 → 커밋 여부 묻는다 ← 사람 → fix_flow.py commit
                    → worktree 모드였으면 fix_flow.py release R12 로 브랜치 점유를 푼다
    ⑥ 기록          ax-client:update_fix_status (항목마다) · 플랜이면 레드마인 노트

도구:

    MCP      mcp__ax-client__list_fixes · ax-client:get_fix · ax-client:update_fix_status · ax-client:create_review_tickets
    스크립트  <프로젝트 Python> .ax/lib/axmaster/clientside/fix_flow.py list|fetch|check|prepare|diff|commit|release|status

[중요] **맨 `py`나 `python`을 쓰지 않는다.** 먼저 `.ax/config.json`의
`backends.python`을 읽고 그 **절대경로**를 실행한다. 같은 값이 `.mcp.json`의
`mcpServers.ax-client.command`에도 있다. 둘이 다르거나 값이 없으면 초기화가 어긋난 것이므로
실패를 보고하고 멈춘다. Windows Codex 샌드박스에서는 사용자 세션의 `py`가 Python을
열거해도 에이전트 셸에서는 `No installed Python found!`가 날 수 있다(2026-09-20 실측).
[중요] 스크립트는 **체크아웃 루트(cwd)** 에서 부른다 — `.ax/config.json`·`.ax/token` 을 거기서 읽는다.

## 2. 단계

### ① 번호 고르기

번호 없이 *"고칠 리뷰 있어?"* 로 오면 `ax-client:list_fixes` 를 부르고 **미결 항목이 있는 것**을 표로 보여 준다
(번호 · 날짜 · 작성자 · 항목 수 · high/mid/low · 결정 상태). 무엇부터 할지는 사용자가 고른다.
심각도는 `severity_by_state` 의 open·stale 합(미결)으로 센다 — `severity` 는 결론 난 항목까지 든 전체 수다(`#1271`).
「높음 N건」을 보고할 때도 미결 합으로 말한다.

범위를 말하면 필터로 좁힌다(`#1180` — 서버가 거른다, 모두 선택):

    issue      개발 일감 번호 — 그 일감 커밋의 리뷰와 범위 리뷰     「#1177 리뷰만」
    serial     문서 번호 목록 — R12, R13
    since/until  YYYY-MM-DD (리뷰 생성일, 양 끝 포함)             「이번 주」는 날짜로 바꿔 보여 준다
    open_only  미결 항목이 있는 문서만 — 리뷰는 open·stale         「고칠 것」·「미결」
    stale_only 대조 대기(stale) 항목이 있는 리뷰만(#1270)          「stale 대조」·「대조 대기」
    author     작성자 쉼표 목록(대소문자 무시 완전 일치, #1181)   「내 리뷰」 = SimSeoWon,Simkung

스크립트로는 `fix_flow.py list --issue 1177 --open-only`(`--serial`·`--since`·`--until`·`--author`·`--stale-only`).
작성자 필터가 걸리면 작성자가 없는 건강도(H) 문서는 빠진다.
웹에서도 같은 목록이 보인다: `http://192.168.0.57:8103/reviews`.

### ② 내려받기

    "<backends.python>" .ax/lib/axmaster/clientside/fix_flow.py fetch R12

`[fix] [실패]` 가 찍히면 사유를 그대로 보고하고 멈춘다(`not_mounted` 면 마스터의 마운트가 이 체크아웃의
프로젝트와 다른 것이다 — 우회하지 않는다).

### ③ 대조 — 사실만

    "<backends.python>" .ax/lib/axmaster/clientside/fix_flow.py check R12

`check.md` 를 **Read 로** 읽는다(콘솔은 요지만 찍힌다). 단서의 뜻:

| 단서 | 뜻 | 다음 |
|---|---|---|
| 리뷰 뒤 안 바뀌었다 | 지적이 그대로일 가능성이 크다 | 코드를 읽어 확인 |
| 줄이 남아 있다 | 파일은 바뀌었지만 그 줄은 있다 | 지금 줄 번호로 읽기 |
| 줄이 사라졌다 | 이미 고쳐졌을 수 있다 | 읽고 「해당 없음」 후보 |
| 파일이 없다 | 옮겨졌거나 지워졌다 | 「해당 없음」 후보 |

[주의] **단서는 판정이 아니다.** 반드시 지금 코드를 읽는다 — `git show origin/main:<파일>` 또는 ⑤의
worktree. 이 체크아웃의 작업 트리는 사람이 고치던 중일 수 있으니 기준으로 삼지 않는다.

### ④ 판정과 질의 — [중요] 여기서 멈춘다

항목마다 한 줄 근거로 판정해 **표로** 보여 준다:

    | 항목 | 판정 | 근거 (지금 코드 기준) | 권장 |
    | R12-1 | 합당 | 47행 Get() 결과를 IsValid 없이 역참조 — 그대로 남아 있다 | 적용 |
    | R12-2 | 해당 없음 | 3f2a1c 에서 가드가 이미 들어갔다 | stale |
    | R12-3 | 의도 의심 | 호출부가 늘 유효한 값을 넘긴다 — 사람이 판단 | 보류 |

그리고 묻는다: **"적용할 항목 · 일감으로 만들 항목 · 기각할 항목 · 보류할 항목을 골라 주세요."**

**「일감으로」** (`#1180`) — 지금 고치지 않고 Redmine 일감으로 넘길 항목이다. 고른 항목으로
`ax-client:create_review_tickets(items=[…])` 를 **미리보기**로 부르고(기본, 쓰기 없음) 문서별 제목·본문
(끝 줄 `Review-Items: …`)·대상 Redmine 프로젝트를 보여 준다.
🔴 **마일스톤을 함께 묻는다** (`#1183`) — 미리보기 응답의 `milestones`(그 Redmine 프로젝트의 열린 버전)를 보이고
`milestone_recommended`(이름에 「버그」가 든 열린 버전)를 추천 1번으로 둬 **어느 마일스톤에 넣을지 묻는다.**
추천이 비었거나 목록이 비면 그 사실을 말하고 사람이 고르게 한다(버전을 만들지 않는다).
사용자가 생성과 마일스톤을 승인하면 같은 항목으로 `confirm: true` + `milestone: <고른 이름>` 을 실어 다시 부른다 —
마일스톤이 없거나 열린 버전이 아니면 도구·서버가 쓰지 않고 거절한다. 리뷰 문서 하나에 일감 하나가 생기고
항목은 `accepted` + 일감 번호로 기록된다.
🔴 **여러 문서를 일감 하나로 묶기·기존 일감에 붙이기** (`#1268`) — 같은 결함을 여러 리뷰가 짚었거나 한 일감에서
함께 고칠 항목이면 미리보기에서 문서별 일감 수를 보이고 **묶을지 묻는다.** 묶으면 사람이 정한 제목을
`subject` 로 실어 같은 도구를 부른다(일감 하나 · 항목 전부 연결). 이미 있는 일감에 붙이려면 `issue: <번호>` 로
부른다(새 일감 없음 · 미리보기 → 승인 → `confirm: true` · 마일스톤 불필요). 결론 난 항목·다른 일감에 연결된 항목은
거절된다. [주의] 도구 제약을 피하려고 `ax-client:redmine_create_issue` 로 직접 만들지 않는다 — 서버가 거절하고,
일감 착수(`ax-client:issue_start` · 마스터 착수도 같은 관문)도 본문 `Review-Items` 의 열린 항목이 그 일감에 연결 안 됐으면 거절한다.
응답의 `existing`(이미 연결된 일감)·`pending`(결과 확인 필요)·`rejected` 를 그대로 보고한다. 그 일감을 고칠 때는
커밋 끝에 `Fixes-Review:` 트레일러를 적는다(⑥). 확정 H 를 일감으로 만드는 법은 「H 번호 검토와 수정」 6번이다.
[중요] 답을 받기 전에는 **아무것도 고치지 않고 아무것도 기록하지 않는다.**
[주의] 짧은 수긍(`응`)은 방금 한 질문이 무엇이었는지 확인한 뒤에만 승인으로 읽는다.

「의도된 기능」이라는 답이면 그 이유를 받아 `dismissed` 로 기록한다. 원전의 `review-consultant`
처럼 **컨텍스트 MD 에 `[리뷰]` 코멘트를 남길지는 따로 묻는다** — 남기면 다음 주간 플랜이 그 지적을 뺀다.

### ⑤ 적용 — 수락한 항목만

    "<backends.python>" .ax/lib/axmaster/clientside/fix_flow.py prepare R12

🔴 [중요] **기본은 이 체크아웃 그 자리다** — 여기에 `fix/R12` 브랜치를 만들어 붙인다. 그래야 사람이
소스트리에서 바로 보고, `Intermediate`/`Binaries` 가 그대로라 **증분 빌드**로 확인할 수 있다.

[중요] **커밋 안 한 변경이 있으면 거절한다** — 그때만 갈래를 사람에게 묻는다:

    ⓐ 커밋하거나 stash 한 뒤 다시 부른다                     ← 기본 권장
    ⓑ `prepare R12 --mode worktree` 로 옆 디렉토리에서 고친다

[주의] **ⓑ 를 고르면 수정이 이 폴더에서 안 보인다** — 고르기 전에 그 대가를 말한다. worktree 는
사람이 고치던 중일 때의 **피난처**지 기본이 아니다.

🔴 [중요] **서브 에이전트를 보내기 전에 출력의 `path`·`branch`·`mode` 를 사람에게 말한다.**
안 말하면 사람은 자기 화면에서 아무것도 못 보면서 이유도 모른다 — 그것이 `#660` 사고다
(2026-09-22: 사람이 소스트리를 보며 *"수정한거 맞니?"* 를 물어야 했다).

서브 에이전트(`code-writer`)에게 넘기는 것:

- worktree 경로 — **그 안의 파일만** 고친다
- 수락한 항목의 파일·라인·지적·권장 수정과 ④의 근거
- 먼저 RAG: `ax-client:search_context`(대상 클래스·도메인) · `ax-client:find_recipes` · `ax-client:get_anti_patterns` · `ax-client:find_history`
- 금지(원전): 클래스·함수·UPROPERTY 이름 바꾸기 · 상속 구조 변경 · 모듈 간 이동 · 수락하지 않은 항목 손대기

서브 에이전트가 끝나면 **결과를 믿지 말고 확인한다**:

    "<backends.python>" .ax/lib/axmaster/clientside/fix_flow.py diff R12

`.ax/fixes/R12/diff.patch` 를 Read 로 읽어 각 항목이 실제로 해소됐는지 본다(파일 수·증감은 `flow.log`
에 남는다). `.ax/fixes/R12/structure.md` 에는 갈래점부터의 구조 증감(신규 위반·기존 위반 수·건드린 확정 H, LLM 0)이
사실로 남는다 — 「구조 증감 생략」 한 줄이면 계산하지 못한 것이다. 그 요지를 사용자에게 보여 주고 **커밋할지 묻는다.** UE5 빌드로 확인할지도 묻는다
(이 PC 에서 돌릴 수 있지만 사람에게 묻지 않고 돌리지 않는다).

승인되면 **스크립트로** 커밋한다 — `git commit` 을 직접 치지 않는다(해시·항목이 로그에 남아야 한다):

    "<backends.python>" .ax/lib/axmaster/clientside/fix_flow.py commit R12 --items R12-1,R12-4 --message "<한 줄 요지>"

`fix/R12` 가 아니면 거절하고, 메시지는 `fix(R12-1,R12-4): …` 가 된다. 출력의 `commit` 을 ⑥에 쓴다.
[중요] **push 하지 않고 `main` 에 머지하지 않는다** — 그건 사람이 한다.

커밋 뒤 자리를 반납한다:

    "<backends.python>" .ax/lib/axmaster/clientside/fix_flow.py release R12

[중요] **worktree 모드였으면 이것을 반드시 부른다.** git 은 같은 브랜치를 두 작업 폴더에 동시에
붙이지 못하므로, 점유를 풀기 전에는 사람이 자기 폴더에서 `fix/R12` 를 **열 수 없다**(소스트리가
`fatal: 'fix/R12' is already used by worktree at …` 로 거절한다 — 실측 2026-09-22).
그 자리에서 고쳤다면(`inplace`) 반납할 것이 없다. 원래 브랜치로 돌아가려면 `release R12 --to main`
을 쓰고, 그래도 **수정은 `fix/R12` 에 남는다**고 사람에게 말한다.

### ⑥ 기록

항목마다 결정을 되돌린다(MCP `ax-client:update_fix_status` 또는 스크립트 `status`):

    applied   --branch fix/R12 --commit <sha>   커밋까지 한 항목
    dismissed --note "<이유>"                    사용자가 기각
    stale     --note "<근거>"                    지금 main 에 해당 없음 (사용자 동의 뒤)
    failed    --note "<무엇이 막혔나>"            고치다 막힘

플랜(`P3`)은 `applied`/`dismissed` 가 플랜 MD 의 status 를 `acted`/`dismissed` 로 맞춘다.

`#1269` — 리뷰 항목(`R12-3`)을 `applied`·`dismissed`·`stale` 로 닫으면 마스터가 **원 일감 Redmine 에 코멘트를
먼저 남기고**, 성공해야 상태를 쓴다(실패면 거절 · 쓰기 0). `applied` 는 `commit` 이나 연결된 대응 일감이 필요하다.
원 일감을 못 찾았다는 거절(마감 추적 밖 리뷰)이면 코멘트 받을 일감 번호를 **사용자에게 물어** `note_issue`
(스크립트 `--note-issue`)로 다시 보낸다 — 번호를 짐작하지 않는다.

`#1169`·`#1171` — 커밋 메시지 끝에 `Fixes-Review: R12-1, R12-3` 트레일러를 적고 일감을 마감하면(AXCluster 마스터
마감 · 게임 프로젝트 `ax-client:issue_finish` 둘 다) 그 항목이 `applied` + 그 커밋으로 자동 기록된다. 본문·제목의 번호
언급은 읽지 않는다. 기각·다른 커밋 적용 항목은 덮지 않고 충돌로, 없는 번호는 거절로 마감 노트에 남는다 —
트레일러 없이 고친 항목은 위 `applied` 기록으로 남긴다. 일감 본문에 `Review-Items: R12-1, R12-3` 줄이 있으면(`#1176`)
그 중 범위 트레일러에 없는 항목을 마감 노트 한 줄로 알린다(경고만 — 마감은 그대로).

**기각 후보 일괄 기각** (`#967`) — 「기각 후보 보여줘」·「오탐 정리」로 오면 `ax-client:list_fixes` 응답의
`dismissal_candidates.candidates` 중 `verdict=candidate`·`stale=false` 를 표(번호·판정 사유·근거 파일:줄·원문)로
보인다. 사용자가 고르고(전부 · 일부 제외) **승인한 뒤에만** `ax-client:dismiss_fix_candidates(items=[…])` 를
한 번 부른다. 사유는 서버가 판정 사유로 채운다. 응답의 항목별 거절(목록에 없음 · resolved · stale)을 그대로 보고한다.
플랜에 레드마인 번호가 있으면 `ax-client:redmine_note` 로 결과(브랜치·커밋·항목)를 노트로 남긴다 —
**상태 변경은 사용자에게 물은 뒤에만**, 원전처럼 「해결」까지다.

## stale 대조

`#1270` — `stale`(지금 main 에 해당 없음)은 **결론이 아니다**. 게시판·목록은 「대조 대기」로 세고, 「미결만」에도
남는다. 사용자가 「stale 대조」·「대조 대기 정리」를 말하면:

1. `ax-client:list_fixes(stale_only=true)`(스크립트 `list --stale-only`)로 대상을 표로 보인다 — 무엇부터 할지는 사용자가 고른다.
2. 고른 번호를 ②·③ 그대로 내려받아 지금 main 과 대조한다 — 사실만(기록된 stale 사유의 근거 파일:줄도 다시 본다).
3. 항목마다 결론을 묻는다: 이미 고친 커밋이 있으면 `applied` + `commit`, 지적이 더는 성립하지 않으면 `dismissed` + 사유.
   여전히 애매하면 stale 로 둔다 — 짐작으로 결론 내지 않는다.
4. 답을 ⑥ 으로 기록한다 — #1269 관문이 원 일감 코멘트를 먼저 남긴다(원 일감이 없으면 `note_issue` 를 묻는다).

## H 번호 검토와 수정

1. `ax-client:list_fixes`의 `kind: health` 또는 코드 건강도 웹 화면에서 번호를 찾는다.
2. `fix_flow.py fetch H12`와 `fix_flow.py check H12`를 차례로 실행한다. `.ax/fixes/H12/doc.md`와
   `check.md`를 읽고 `origin/main`의 대상 클래스와 검사 이유를 대조한다. C++는 헤더와 구현을 함께 읽는다.
3. 진위 확인 요청을 받으면 현재 코드의 호출처·공유 상태·테스트를 살펴, `ax-client:record_health_review`로
   결론(`verdict`), 현재 영향 범위(`impact`), 수정 부작용(`side_effects`), 파일·줄과 관측 근거(`evidence`)를 기록한다.
   `revision`은 `check.json`의 `base_commit`이다. 핵심 동작이나 여러 호출 흐름에 영향이 있으면 `high`,
   일부 공유 흐름에 영향이 있으면 `mid`, 영향이 국소적인 유지보수 문제라면 `low`로 정해 `supported`와 함께 기록한다.
   소스가 의심을 뒷받침하지 않으면 `unsupported`, 근거 부족이면 `uncertain`으로 기록하고 심각도는 비운다.
4. 근거를 보여 주고 확정 또는 오판인지 묻는다. 사용자가 결정하면 `ax-client:update_fix_status`에
   `item: H12`와 `accepted`(확정) 또는 `dismissed`(오판), 이유(`note`), 결정자(`by`)를 보낸다.
5. 사용자가 확정한 H 번호의 작은 정리(죽은 코드·중복·과한 로그)는 ⑤의 절차로 `fix/H12`에서 고친다.
   `prepare H12`는 마스터의 현재 확정 상태를 다시 확인한다. 클래스를 나누는 규모의 수정은 사용자와 범위를 정해
   일감으로 등록한다(6번).
6. 확정 H 의 대응 일감(`#1281`)은 ④의 「일감으로」와 같은 도구·순서다: `ax-client:create_review_tickets(items=["H12"])`
   미리보기 → 마일스톤 질문 → 승인 뒤 `confirm: true`. 이미 있는 일감에 붙이려면 `issue`, R 항목과 묶으려면 `subject`.
   확정이 아니거나 다른 일감에 연결된 H 는 거절된다. 연결은 건강도 기록에 남아 H 조회에 일감 번호가 보이고,
   본문 `Review-Items: H12` 를 일감 착수 관문이 대조한다. H 는 `Fixes-Review:` 트레일러 대상이 아니다 — 고친 뒤
   재검사하고 7번으로 「고침」을 기록한다.
7. 커밋은 `fix_flow.py commit H12 --items H12 --message "<한 줄 요지>"`로 한다. 승인된 결과를 기록할 때
   `ax-client:update_fix_status`에 `item: H12`, `state: applied`, `branch: fix/H12`, `commit`, `by`를 보낸다.

## 마스터에서 쓸 때

AXCluster 는 마스터가 요청자다(`#1180`). 마스터 운영 저장소(`/home/sim/ax-cluster`)는 서비스가 실행하는 코드라
늘 `main` 이고, `ax-client` 설정·토큰은 `~/.local/share/ax-client` 에 있다. 그래서:

- ①~④ 와 「일감으로」만 쓴다. 스크립트는 운영 저장소에서 소스 그대로 부르고 설정 루트를 준다:

      /home/sim/ax-cluster/.venv/bin/python client/runtime/fix_flow.py --config-root ~/.local/share/ax-client fetch R12

- ⑤ 적용(`prepare`·`commit`·`release`)은 설정 루트가 체크아웃과 다르면 스크립트가 거절한다. 「적용」을 골라도
  「일감으로」 만들어 `ax-plan` 흐름(`.ax-issues/<N>` worktree)에서 고친다 — 커밋에 `Fixes-Review:` 트레일러.

## 3. 멈추는 자리

- 명령·스크립트가 실패하면(rc≠0 · `[fix] [실패]` · 거절) **사유와 갈래를 보고하고 멈춘다.** 코드·설정을 고쳐 우회하지 않는다.
- 사람의 체크아웃이 **더러우면** 거기에 브랜치를 붙이지 않는다 — 갈래(ⓐⓑ)를 묻고 멈춘다.
- 🔴 **손으로 파일을 복사해 우회하지 않는다.** 스크립트가 거절하면 그것이 보고할 자리다. 손으로
  옮긴 수정은 `commit` 이 기록할 수 없는 자리에 남아 항목 추적이 통째로 깨진다 (2026-09-22 실제 발생).
- 한 번에 한 번호만 다룬다. 다른 번호의 항목을 섞지 않는다.
- 진행 기록은 `.ax/fixes/<번호>/flow.log` 에 쌓인다 — 보고할 때는 요지만 말한다.
