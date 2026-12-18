# 운영 문서 최신화 (#838)

Python이 명시적으로 등록된 문서와 근거를 수집하고, 기존 LLM 호출 경로로 수정안을 받아 검증·적용한다.
README·CLAUDE·AGENTS·온보딩·인수인계서는 각 문서의 역할과 기존 사용자 결정을 보존한다.

## 등록 목록

기본 목록은 [document-registry.json](document-registry.json)이다. 문서별 `id`, `path`, `role`,
`protected`, `instructions`, `evidence`를 명시한다. **파일 전문은 등록된 `evidence`만** LLM에 보낸다.
`evidence`는 저장소 안의 실제 파일 목록이다. 최신 검증·Redmine 결과를 반영하려면 해당 근거를
먼저 파일로 준비해 목록에 포함해야 한다. 등록되지 않은 운영 상태를 모델이 추측해서 채우지 않는다.

**운영 스냅샷**(#839) — Redmine·서비스 상태는 손으로 돌리는 결정적 명령이 파일로 떠 둔다(live 조회는 기각,
10-30 사용자 결정: 근거가 커밋에 묶이지 않고 doc_sync 가 네트워크를 다루게 된다).

    AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -m master.ops_snapshot [--project ax-cluster] [--only redmine|ops]

- `docs/snapshots/redmine-open.md`: `ax-cluster` 열린 일감 메타데이터(번호·제목·상태·진척·우선순위·갱신일,
  버전별) · 받은 수와 `total_count` · 아이디어 버킷은 건수만. 공개 읽기 API(키 없음), 마운트를 따르지 않는다.
- `docs/snapshots/ops-state.md`: 상주 서비스 `systemctl show` · 마스터 HEAD·dirty · 마운트 프로젝트 워커
  배달 리비전(`bundle.compare_version`).
- 머리말에 출처·생성 시각·HEAD. 파일마다 한 벌 덮어쓰기. 일감 본문·노트·메일·절대 경로·토큰은 싣지 않는다.
- 못 닿은 원천은 빈 표가 아니라 `닿지 않았다: 사유` 이고 rc 1(파일은 쓴다) — 커밋 전에 사람이 본다.
- 두 파일은 `handoff` 근거로만 등록돼 있다(보호 문서 무등록). 갱신은 **운영 체크아웃에서** 돌려 커밋한다 —
  워커 판정은 그 체크아웃의 HEAD 와 대조하므로 일감 worktree 에서 돌리면 `drifted` 로 나온다.
  커밋하면 `plan --since` 가 `handoff` 를 `registered-dependency-changed` 로 고른다.

선택 필드 `inventory: true`(현재 `readme`·`modules`) 문서는 등록 근거 뒤에 **결정적 인벤토리**를
자동 근거로 받는다(#1016). 가상 경로 `inventory:master`이며 파일 본문은 싣지 않는다.

- 운영 모듈: `master/**/*.py` 경로 + docstring 첫 줄. `test_*`·`tests/`·`__pycache__`·비밀 경로 제외
- 스킬: `master/skills/*/SKILL.md` 이름 + `description`
- MCP 도구: `master/projects/mcp_server.py`·`master/projects/mcp_tools/*.py`(#1279)·`master/task_queue/mcp_server.py`의 `@mcp.tool()` 함수 이름(AST, import 안 함). 도구 없는 ax-projects 파일은 절을 만들지 않는다

정렬된 현재 작업 트리 기준이라 같은 트리면 같은 해시이며, 적용 때 다른 근거처럼 재수집·대조된다.
인용은 `inventory:master:줄번호`다. 문서·근거 크기 한도에 함께 센다.

인벤토리 문서마다 본문이 언급하지 않는 운영 모듈을 `undocumented`로 모은다 — 루트 기준 경로·`master/`
기준 경로·점 표기가 있거나 모듈 이름이 단어 경계로 나오면 언급이다(`__init__`·`__main__`은 패키지 이름).
`plan` 출력에 `undocumented_count`·`undocumented`로, `draft` 프롬프트에 정보 구획으로 실린다.
**목록 전용**이며 `unchanged`를 막지 않는다.

CLAUDE.md·AGENTS.md 및 홈 진입 문서 정본은 `protected=true`가 필요하다. 홈 심볼릭링크를
등록할 때는 저장소 안 정본을 가리키는 명시적 링크만 허용하며, 쓰기는 정본에 수행해 링크를 유지한다.
비밀 파일·배달 부산물·저장소 밖 정본은 대상이나 근거로 등록할 수 없다. 문서와 근거를 합쳐
500,000자를 넘으면 잘라서 진행하지 않고 오류로 보고한다. 필요한 문서를 `--id`로 선택한다.

## 실행

작업 위치 `/home/sim/ax-cluster`, Python `.venv/bin/python`.
대화형 세션에서는 [`ax-docsync`](../master/skills/ax-docsync/SKILL.md) 스킬(「문서 최신화 해」)이
아래 순서와 사람 승인 지점을 안내한다. 스킬은 같은 CLI를 부를 뿐 별도 경로가 아니다.

```bash
# 등록 문서·정본·역할 확인. LLM 호출과 파일 쓰기 없음
.venv/bin/python -B -m master.doc_sync plan

# 선택한 문서의 수정안 작성. 원본은 바꾸지 않는다
AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -B -m master.doc_sync draft \
  --id readme --project AXCluster --lane codex --out /tmp/ax-doc-proposal.json
# Codex 한도가 없을 때: --lane claude · Gemini(agy) 에게 맡길 때: --lane agy

# 현재 등록·원문·근거와 대조하는 읽기 전용 적용 미리보기
AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -B -m master.doc_sync apply --artifact /tmp/ax-doc-proposal.json

# diff와 근거를 확인하고 승인한 ID만 적용
AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -B -m master.doc_sync apply --artifact /tmp/ax-doc-proposal.json \
  --confirm --approve readme
```

`--root`와 `--registry`로 다른 작업 사본과 등록 파일을 명시할 수 있다. 보호 문서를 실제로 수정할 때는
기존 계획·사람 승인 절차를 먼저 마친 뒤 `--allow-protected`도 명시한다. 이 옵션이 사람의 승인을
대신하지 않는다. 생성 레인은 `codex`(기본)와 `claude`다. 각각 공용 `layer2_verify.call_codex_why`·
`call_claude_why`(도구 `Read,Grep,Glob`)의 임시 작업 디렉토리·읽기 전용 실행과 기존 사용량 파서를 재사용한다.
레인은 사람이 고르며 암묵적 폴백이나 재시도는 하지 않는다. claude 레인이면 쓰는 쪽과 검토하는 세션이
같은 계열일 수 있으므로 사람의 diff 검토가 실제 게이트다.
`agy` 레인(`#1178`, `master/doc_sync/agy_lane.py`)은 agy 에 읽기 전용 강제가 없으므로 방식이 다르다 — 운영 저장소
HEAD 의 임시 detached worktree 사본에서 **수정 허용 파일을 그 문서의 등록 정본 1개로 고정**해 agy 가 직접 고치게 하고,
호출 전후로 사본 변경 경로·사본 HEAD·운영 저장소 HEAD/ref/status·원격 `origin` ref 를 대조한다. 허용 파일 밖 변경,
커밋, push, 운영 저장소 변경 중 하나라도 있으면 그 문서는 실패다(fail-closed). 허용 파일의 바뀐 본문이 수정안이고
agy 응답 JSON 은 `decision`·`reason`·`citations` 만 싣는다(인용 검증은 다른 레인과 같다). 정본이 저장소 밖이면 거절한다.
명령 모양은 공용 `agy_cmd`, 모델은 `agy_models` 정본 Neon 정책 그대로이고 `-p` 지시만 이 레인용이다.
근거 대조 리뷰어는 Codex 하나다. 운영 반영은 다른 레인과 같이 `apply` 의 사람 승인 뒤다.
마운트된 프로젝트의 사용량 로그에 `source=doc-sync`로 성공·실패를 기록한다.
`plan`·`apply`는 프로젝트 마운트를 바꾸지 않는다.

## 커밋 변경으로 영향 문서 찾기 (#839)

`plan`과 `draft`에 `--since <시작 커밋> [--until <종료 커밋>]`을 지정하면 두 커밋 사이의
변경 경로를 등록 문서 정본·`evidence`의 정확한 경로와 대조한다. 종료 기본값은 `HEAD`다.
rename은 이전·이후 경로를 모두 포함하며 삭제 경로도 보존한다. 등록 목록 자체가 변경되면
현재 등록 문서 모두를 후보로 삼는다. `--id`를 함께 주면 그 ID와 영향 후보의 교집합만 수집한다.
범위를 생략하면 기존의 전체 등록 또는 `--id` 선택 동작을 유지한다.

```bash
.venv/bin/python -B -m master.doc_sync plan --since HEAD~1
```

계획·수정안 JSON과 CLI 결과의 `selection`은 확정 커밋 해시·`changed_paths`·`included`·
`excluded`를 담는다. 포함 사유는 `registered-dependency-changed`·`registry-changed`·
`inventory-source-changed`, 제외 사유는 `explicit-id-filter` 또는 `no-registered-dependency-change`다.
`inventory-source-changed`(#1016)는 인벤토리 문서에 등록 의존 변경이 없을 때, 변경 경로에 인벤토리
원천(운영 모듈 경로 모양 · `master/skills/*/SKILL.md` · 두 `mcp_server.py` · `master/projects/mcp_tools/*.py`)이 있으면 붙는다. 경로 모양으로
판정하므로 삭제된 모듈도 포함되며, 그 경로가 `matched_paths`에 실린다. 테스트 파일만 바뀌면 붙지 않는다.
`matched_paths`로 대조 근거를 확인한다. 영향 없음으로 제외된 문서는 LLM에 보내지 않으며,
LLM이 읽고 판단한 `decision=unchanged`와 구분한다. Git 범위 조회 실패는 오류로 보고한다.

커밋 범위는 **후보 선택에만** 사용한다. 문서와 근거 본문은 항상 현재 작업 트리에서 읽고 해시를
보존한다. `selection.content_source=current-working-tree`, `content_head`, `working_tree_dirty`로
이를 표시한다. 과거 `--until`을 지정해도 과거 본문을 복원하지 않는다. 미커밋 변경은 변경 경로
탐지에 포함되지 않지만 선택된 문서의 현재 본문에는 포함될 수 있다. 삭제·이동으로 현재 등록된
파일이 없어졌다면 기존 등록 검증에서 오류가 나므로 먼저 등록 관계를 검토해야 한다.
이 탐지는 명시 등록 의존 관계와 인벤토리 원천 경로의 후보 추천이며 의미적 영향 전체를 보장하지 않는다.
Redmine·운영 상태는 위 운영 스냅샷 파일로만 들어온다. 보호 문서 적용은 기존의 별도 사람 결정·승인 절차를 따른다.

## 수정안과 적용

LLM은 사유와 제공 근거의 `경로:줄번호`, `update`/`unchanged`, 변경 본문 또는 정확한 부분 교체
`edits`를 JSON으로 반환한다. 도구·코드 실행이나 파일 쓰기는 시키지 않는다. Python이 전체 본문과
unified diff를 조립해 수정안 JSON에 보관한다. 기존 출력 파일을 덮지 않는다.
문서 하나가 실패해도(응답 해석·인용·edits·레인 실패) 나머지 문서는 계속 만든다(`#1042`). 성공 문서만 `documents`에,
실패는 `failures`(id·사유·응답 원문)에 담아 같은 수정안 파일에 저장하고, 원문은 `<out>.<id>.raw.txt`로도 남긴다.
실패가 하나라도 있으면 rc 1이다. 실패 문서는 `documents`에 없으므로 `apply --approve <실패 id>`는 거절된다.
인자 오류와 사용량 기록 실패는 지금처럼 실행 전체를 멈춘다.

수정안(`update`)은 저장 전에 **근거 대조 패스**(`master/doc_sync/verify.py`, `#1186`)를 거친다. 작성 레인과 다른 계열
(후보 `agy → codex`에서 작성 레인을 뺀 첫째 — `codex` 작성이면 Antigravity)이 바뀐 diff와 번호 붙은 근거 원문을 받아
근거와 **충돌**하거나 근거로 **확인되지 않는** 서술을 찾는다. 판정은 층2와 같은 `VERDICT` 계약이며 응답 없음·형식 오류도
승인이 아니다. 승인되지 않은 문서는 `failures`에 리뷰어·지적과 함께 옮겨지고 rc 1이다. 리뷰어가 인증 만료일 때만 남은 후보로
한 번 넘긴다(`#1072` 규칙 — 작성이 `codex`면 대체가 없어 차단). 문서마다 상용 호출이 한 번 더 든다(`--verify-timeout`, 기본 300초).
승인 문서에는 `verification`(리뷰어·판정·`after` 해시)이 붙고, `apply`는 이 기록이 없거나 본문 해시가 다르면 거절한다.

수정안에는 등록 목록·문서·근거의 해시가 포함된다. 적용 직전에 다시 읽어 바뀐 입력과 잘못된 경로를
거절한다. 미등록 문서나 다른 정본으로 수정안을 바꿔 적용할 수 없다. 빈 본문·잘못된 인용·새로 생긴
깨진 로컬 파일 링크와 `AX-ENTRY-MARK` 삭제를 거절한다. 이미 존재했던 깨진 링크는 새 오류와 구분한다.
앵커만 있는 링크와 외부 URL은 파일 존재 검사에서 제외하므로 링크 검사는 문서 내용의 의미 검증을 대신하지 않는다.
공개 흐름 문서(`docs/webui/flows/*.md`·`docs/webui/onboarding-guide.md`, 경로로 판정 — `#1088`)는 수정안이 8103 화면
파서와 공개 제약(IP·절대경로·토큰)을 통과하고 레인·단계 키·연결 쌍·`{{자리표시자}}` 집합(안내는 플로우차트 주소 순서)이
그대로일 때만 적용한다. 바뀌었으면 사유와 함께 거절하고 아무것도 쓰지 않는다 — 설명 문장만 고칠 수 있다.

문서 전체를 사전 검증한 뒤 승인 문서만 원자적으로 교체하며 파일 모드를 보존한다. 동일 수정안을 다시
적용해 내용이 이미 같으면 재작성하지 않는다. 의미가 맞는지, 지침이 적절한지는 사람이 diff와 근거를
검토해야 한다.

`apply --confirm`은 쓰기 **전에** 관문(`master/doc_sync/publish.py`, `#1186`)을 통과해야 한다 — 활성 일감 잠금이 있거나,
현재 브랜치가 `main`이 아니거나, `main`이 `origin/main`과 다르거나(조회 후 대조), 적용 대상 문서에 미커밋 변경이 있으면
사유와 함께 아무것도 쓰지 않는다. 일감 작업 중의 문서 갱신은 그 일감 worktree 커밋으로 한다. 쓴 뒤에는 **실제로 쓴 문서
경로만** 커밋하고 `origin main`에 push 한다(사용자 2026-12-06 — `#838`의 「자동 커밋·푸시 안 함」 계약을 바꿨다).
결과의 `publish`에 커밋 해시·브랜치·push 결과가 실리고, 커밋·push 실패는 로컬 해시·미푸시 표시와 함께 rc 1(완료 아님)이다.
쓴 문서가 없으면 커밋하지 않는다. 배포·서비스 재기동은 수행하지 않는다.
