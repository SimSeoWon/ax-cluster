"""초기화 사양 — 「**초기화된 프로젝트란 무엇인가**」의 선언 (`#266`, §12.5-g).

## 왜 선언이 먼저인가

`#259`(서버 몫 초기화)를 명령 하나로 구현하면 스크립트가 나오고, 클라 쪽에 동작을 하나 더
넣거나 스킬·MCP 를 등재하려 할 때 **확장 자리가 다시 없다.** 사용자 요구(2026-08-22):
*"초기화 과정에서 사용할 규격화된 내용이 있어야 추후 클라측 작업할 때 추가 동작기능을
넣는다거나 클라이언트의 클로드 .md 파일에 스킬이나 MCP 를 등록한다거나 할 수 있잖아."*

그래서 여기는 **표**만 둔다. 실행기(`bundle.py` 의 `plan`/`deliver`/`check`, `#259` 의 서버
초기화)는 이 표를 도는 쪽이다. 새 동작을 넣는 것이 **표에 행 추가**가 되지 않으면 실패다.

## 원전이 이미 그 모양이다 (census 2026-08-22, `~/AgentTest`)

    watcher/agent_defs.py        AGENT_DEFINITIONS · SKILL_INDEX
    watcher/skill_templates.py   SKILL_DEFINITIONS + DEPRECATED_SKILL_NAMES
    watcher/agent_templates.py   MCP_SERVERS + DEPRECATED_MCP_NAMES + unreal-mcp 조건부
    watcher/project_claude_md.py <!-- AgentWatch:Start --> ~ End — 그 사이만 덮는다
    watcher/setup.py             _merge_* 일곱 → init_project_dirs() 하나가 멱등 병합

[중요] **`DEPRECATED_*` 목록이 규격의 일부다.** 표에서 지우는 것만으로는 **이미 배달된 기계가
정리되지 않는다** — `#232`(제거된 MCP 서버를 부르는 스킬이 `.33` 에 배달돼 있었다)가 그 부류였고,
그때 실패는 조용했다.

## 세 축을 섞지 않는다

    역할(role)      무엇을 하는 기계인가       worker · requester
    프로젝트        무엇을 만드는 저장소인가   config.yaml 의 `init:` (ProjectInit)
    절(section)     초기화의 어느 단계인가     server · client

[주의] 지금까지 표가 **역할 축뿐**이었다(`*_BY_ROLE`). 그래서 프로젝트마다 다른 값(도메인 목록·
컨벤션 절 이름·추가 스킬)이 들어갈 자리가 없었다. 여기서 **프로젝트 축**을 더한다.

## [중요] 표에 본문을 박지 않는다 — 실파일을 가리킨다

스킬 본문·CLAUDE.md 관리 구역은 수백 줄이다. `workshop_files()` 가 이미 그 관례고, 원전도
`SKILL_DEFINITIONS` 에 본문을 담았다가 2,200줄이 되어 모듈을 쪼갰다. 우리는 실파일이 이미
있으므로 경로만 든다.

[주의] **대상 집합을 이 표로 잡지 않는다.** 파일을 옮길 때 「배달 목록」을 대상 집합으로 쓰면
목록 밖 파일이 조용히 깨진다 — `#263` 에서 `vector_fallback.py` 가 그렇게 깨졌고
`except Exception` 이 삼켜 **테스트 검사 9개가 사라진 채 「통과」로 보고**됐다. 이동·감사는
**디렉토리 전수**로 잰다.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass, field, replace

# ─────────────────────────────────────────────────────────────────────
# 서버 절 — `#259` 가 구현하는 단계들
# ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Step:
    """서버 초기화의 한 단계.

    `probe` 는 「이미 됐는가」를 재는 이름이다 — 멱등의 근거이고, `check` 가 이 이름으로 답한다.
    """

    key: str
    what: str
    probe: str
    required: bool = True


# [중요] **`consumer.process_event` 를 재사용하지 않는다.** 그쪽은 `if changed:` 안에서만
#    합성하므로 새 프로젝트(클론 직후 `from_commit == to_commit`)는 **합성이 아예 돌지 않는데**
#    워터마크는 찍힌다(`#244` 가 그 자리다). 최초 색인은 증분과 다른 진입이어야 한다.
# [주의] 부품은 전부 있다 — 없는 것은 이어 주는 하나였다(실측 2026-08-22):
#    graph/class_graph.py:139 build_full · graph/dependency.py:154 build_full
#    context_synth/synth.py:323 run(changed=None, skip_existing=True)   ← 원전 initial_context_build
#    context_search/rebuild.py:61 rebuild_all
SERVER_STEPS = (
    Step("bare", "Gitea bare 저장소가 있는지 확인한다",
         "resolve_bare_path 가 예외 없이 통과"),
    Step("register", "트윈 디렉토리·config.yaml·gitignore·원본 git 잠금",
         "<트윈>/config.yaml 이 있다"),
    # [중요] **훅은 클론과 무관하다** — 저장소(bare)에 붙는 것이고, 이것이 없으면 push 해도
    #    이벤트가 안 생겨 **즉시성이 사라진다**(폴링 5분이 결국 따라잡지만 그건 다른 것이다).
    #    `#227` 절차 ③에 있는데 이 표에 빠져 있어서 NS 온보딩을 「4/6」으로 **분모까지 틀리게**
    #    보고했다(#273).
    # [중요] **무인으로 돈다** — `/usr/local/bin/ax-install-hook` + sudoers NOPASSWD 를 등록했다
    #    (사용자 2026-08-22: *"자동화를 전제로 프로젝트 구성중"*). root 가 필요하다고 사람의
    #    인증창을 기다리면 그 단계는 자동이 아니다.
    Step("hook", "Gitea post-receive 훅 설치 (저장소별 ax-index · ax-project-id)",
         "<bare>/hooks/post-receive.d/ax-index 가 있다"),
    Step("clone", "소스 클론 — <트윈>/<local_clone>/ 에 워킹트리",
         "paths.repo 가 git 저장소다"),
    # [중요] **이 단계가 없어서 NS 가 무방비로 돌았다** (`#330`, 실측 2026-08-28).
    #    `#125` 의 pre-push 가드는 2026-08-14 에 코드로 들어왔지만 **온보딩 단계가 아니었고**,
    #    그때 있던 ModularStage 클론에만 손으로 깔렸다. 2026-08-22 에 온보딩한 NS 는 그 단계를
    #    지나지 않아 **가드 없이 시작했다** — 마스터의 `task/*` 밖 push · `main` 이동 ·
    #    미병합 삭제가 그동안 무방비였다.
    # [중요] **이름을 `guard` 로 둔다 — 위 `hook` 과 겹치지 않게.** 그 겹침이 사고의 원인이다:
    #    `hook` 은 **Gitea 서버**의 post-receive(받은 push → 재색인)이고 이것은 **마스터 자기
    #    클론**의 pre-push(나가는 push 를 막는다)다. 하는 일이 정반대인데 둘 다 "hook" 이라
    #    **있는 줄 알았다.**
    # [주의] **순서가 `clone` 뒤여야 한다** — LFS 저장소를 클론하면 git-lfs 가 자기 pre-push 를
    #    그 자리에 넣는다(NS 가 그랬다). 먼저 깔면 클론이 덮는다. 설치본은 LFS 위임을 포함한다
    #    (`#327` 에서 그렇게 고쳤다 — 그냥 덮으면 `.uasset` push 가 깨진다).
    Step("guard", "마스터 클론에 **pre-push 쓰기 가드** 설치 (`#125` — 오발 push 를 막는다)",
         "<트윈>/repo/.git/hooks/pre-push 가 우리 가드다 (`hook_status.state == ok`)"),
    # 🔴 [중요] **사람만 아는 것을 받는 자리** (사용자 결정 2026-09-20, `#650`).
    #    `conventions` **앞**이다 — 그 단계가 놓는 본문의 첫 문단을 이 값이 채우기 때문이다.
    #    [중요] 이 단계는 **자동으로 끝나지 않는다.** 엔진 확정 여부·용도·언어 정책·장르·
    #    「왜 존재하는가」는 소스 트리에 없고 측정으로도 안 나온다. 사람이 답해야 채워진다.
    #    [주의] 측정 가능한 것(EngineAssociation·모듈·확장자 분포)은 **질문할 때 근거로만**
    #    보여 주고 저장하지 않는다 — `#294` 가 「측정을 규약으로 굳힌」 값을 이미 치렀다.
    Step("profile", "프로젝트 프로필 — 엔진·용도·언어·장르·왜 존재하는가 (**사람이 답한다**)",
         "payload/profile/<P>.yaml 의 필수 칸이 다 찼다 (`projects.profile.missing` 이 빈 목록)"),
    # [중요] **컨벤션의 원천은 마스터 미러의 `CLAUDE.md` 다** (`#294`, 실측 2026-08-24).
    #    `work/conventions.project_doc` 이 `<트윈>/repo/CLAUDE.md` 의 `## Code conventions` 절을
    #    읽어 **워커 매니페스트**에 싣는다. 그런데 배달은 각 기계의 *체크아웃*에만 갔고 미러는
    #    대상이 아니었다 — NS 미러에 파일이 없어 매니페스트의 컨벤션이 **영구히 비었다.**
    #    ModularStage 는 사람이 그 파일을 놓아 둬서 우연히 돌고 있었다(N=1 에서는 우연과 설계가
    #    구별되지 않는다 — 이 세션 네 번째).
    #    [주의] 프로젝트에서 `/CLAUDE.md` 는 gitignore 대상이라(실측: `.gitignore:41`) 미러에
    #    놓아도 `merge --ff-only` 를 깨지 않는다.
    Step("conventions", "마스터 미러에 CLAUDE.md — **컨벤션의 원천** (워커 매니페스트가 읽는다)",
         "<트윈>/repo/CLAUDE.md 에 `## Code conventions` 절이 있다"),
    Step("graph", "클래스·의존 그래프 전체 구축",
         "class_graph.db · dependency_graph.db 에 행이 있다"),
    # [중요] **컨텍스트 문서 생성은 `Source/` 한정이다** (§5.2-E, 사용자 재확인 2026-08-22).
    #    `Content/` 는 워킹트리의 93%(uasset 바이너리)이고 합성 대상이 아니다. 경계는 세 겹으로
    #    지킨다: `list_source_files` 의 pathspec + 접두 검사, 그리고 `synth.run` 이 **넘겨받은
    #    목록도 거부**한다(호출자가 한 번 잘못 넘기면 조용히 들어오던 자리였다).
    Step("synth", "컨텍스트 MD 최초 합성 — **경계 한정**(기본 `Source/` · 비UE 는 `config.yaml` 의 "
                  "`source:`, `#693`) (누락분만, 중단 후 재실행 가능)",
         "<트윈>/context/ 에 MD 가 있다"),
    Step("index", "벡터·BM25 색인 전체 구축 + 워터마크 기입",
         "config.yaml 의 index.last_indexed_commit 이 비어 있지 않다"),
)

# [중요] **마운트는 이 표에 없다** (§12.5-d [주의]). 첫 프로젝트는 `register_project` 가 자동
#    마운트하지만 둘째부터는 전환이 §12.5-b 의 **되묻기 계약**을 타야 한다. 초기화가 조용히
#    마운트를 바꾸면 그 계약이 깨진다.


# ─────────────────────────────────────────────────────────────────────
# 클라 절 — 역할별 설치물
# ─────────────────────────────────────────────────────────────────────

# [중요] 역할별 스킬 — 요청자에게 워커 절차를 주지 않는다 (사용자 확정 2026-08-09).
#   사람이 편집 중인 트리에서 에이전트가 브랜치를 만들고 파일을 고치는 것이, 더티 체크가
#   막으려던 바로 그 사고다.
SKILLS_BY_ROLE = {
    # 🔴 [중요] **`ax-work` 가 정본이다** (사용자 확정 2026-09-02 · 7단계 ⑸): *"워커들은 …
    #    각각 지정된 서브 브랜치에 커밋하고 작업을 마치고 다음 작업을 요청해"*(원문 · 기록).
    #    🔴 2026-10-31(`#860`)부터 「다음 작업 요청」(pull)은 폐기 — 서버가 끝난 것을 확인하고
    #    다음 조각을 배정한다. 워커는 커밋만 한다. 파견
    #    지시문(`runner.WORK_TICKET_INSTRUCTION`)이 *"Follow the ax-work skill"* 이다. **없으면 워커가 계약을 못 읽는다.**
    # [주의] **`ax-work` 를 폐지로 표시했던 것은 내 판단이었고 되돌렸다** (같은 날 오전).
    #    근거로 `#320`(상주 철거)을 들었는데, 정본이 워커 커밋이므로 **되돌릴 목록**에 있던 것이다.
    # [중요] **죽은 절차서를 배달하면 워커가 그것을 집는다** — 실측 2026-09-02 00:02: 매니페스트를
    #    없앤 뒤 `ax-infer` 가 아직 매니페스트를 요구해 4/4 가 `BLOCKED` 됐고, 워커는 스킬 문구를
    #    근거로 댔다("Per skill §2/§8"). 명령줄과 문서가 갈리면 **문서가 이긴다.**
    #    → 그래서 이 목록을 고칠 때는 **SKILL.md 본문이 지금 계약인지 함께 확인한다.**
    "worker": ("ax-work",),
    # [중요] `ax-review` 는 원전의 「리더(TD·팀장)」 자리다 — 우리에겐 그 그룹이 없어
    #   요청자가 그 판단을 한다(사용자 확정 2026-08-16). 가드가 이미 그렇게 적어 뒀다.
    # 🔴 [중요] **`ax-advance` 는 그것과 다른 단계다** (사용자 확정 2026-09-04, 이름도 사용자):
    #   ⑺ **라운드 종결** — 서브 브랜치를 작업 브랜치에 머지·빌드하고 「버그냐 구조냐」를 물어
    #   그 브랜치를 **한 칸 전진**시킨다. `main` 은 만지지 않는다.
    #   [주의] 그 둘을 섞어 **오지시를 냈다** — 라운드가 끝났는데 공지가 `main` 머지를 권했다.
    #   사용자: *"리뷰 요청은 왜한건데? 전혀 다른 스킬을 요청한거 같은데"*. 두 SKILL.md 에
    #   서로를 가리키는 경계 문장을 넣었다(`ax-infer`/`ax-work` 가 갈린 방식과 같다).
    # 🔴 `ax-fix` (`#630`, 사용자 요청 2026-09-16) — 자동 리뷰·주간 플랜을 번호(R12·P3)로 받아
    #   지금 main 기준으로 검토하고, 사람이 고른 항목만 `fix/<번호>` 브랜치에 고친다.
    #   [주의] `ax-review` 와 발화가 겹친다(「리뷰」) — SKILL.md §0 이 `R`/`P` 번호로 가른다.
    # [중요] `ax-gemini` (사용자 결정 2026-10-09) — 리서치·보고서·코드 분석 요청에서 **먼저 묻고**
    #   승인되면 agy 로 `reports/research/` 보고서를 만든다. 대화형 세션 전용이라 워커엔 안 간다.
    # 🔴 `ax-issue` (`#884` T6, 사용자 결정 2026-11-04) — Redmine 일감 하나를 **그 저장소의 로컬
    #   브랜치** `issue/<N>` 에서 하고(`#1474`, 클래스 둘 이상이면 분산 작업을 먼저 제안) `main` 에 ff 로 올린 뒤 마감 추적에 등록한다(플랜 강제·
    #   일감 잠금은 마스터와 같은 규칙, 8101 대행). [주의] 분산 작업(`ax-request`·`ax-advance`)과
    #   발화가 겹친다(「작업 시작」) — SKILL.md §0 이 「Redmine `#N` 일감 vs 분산 work」로 가른다.
    # `ax-autonomy` (`#963`, 사용자 결정 2026-11-15) — 플랜 자율성 값을 바꾸고 대기 태스크만 재제안한다.
    #   마스터와 대칭(플랜 도구가 세 표면에 있다). 등록은 동의 뒤 plan_set 이다.
    "requester": ("ax-request", "ax-ontology", "ax-advance", "ax-review", "ax-fix", "ax-gemini",
                  "ax-issue", "ax-autonomy"),
}

# 🔴 [중요] **색인 전용 프로젝트의 배달** (`#693`, 사용자 확정 2026-09-28). 분산 작업이 없으니
#    등재·전진·리뷰·수정 스킬은 **빈 참조**가 된다 — 받은 세션이 없는 경로를 부르려 한다.
#    남는 것은 검색·온톨로지 하나다. 워커는 파견이 없으므로 아무것도 받지 않는다.
INDEX_ONLY_SKILLS = {"worker": (), "requester": ("ax-ontology", "ax-gemini")}
# 작업장 자산 중 색인 전용이 받는 것 — 검색 힌트 훅과 그 경로 도우미뿐이다. 에이전트·룰은
#    UE 전제(`ue-editor-operator`·`unreal-architecture`)이고, 작업 알림 훅은 알릴 작업이 없다.
INDEX_ONLY_WORKSHOP = (".claude/hooks/domain_hint.py", ".claude/hooks/hook_paths.py")

# 🔴 **`kind: code` 의 배달** (`#695` P6 · 사용자 결정 2026-09-30). 분산 작업이 **있으므로**
#    등재·전진·검수 스킬과 워커의 `ax-work` 가 필요하다. 색인 전용과 같은 것은 MCP 로컬 스코프다
#    (`index_only` 플래그가 그 뜻). 맨 위 문서는 다르다 — 커밋돼 있지 않으면 쓴다(`#1535`, `entry_docs_for`).
#    `ax-fix` 는 P6 에서 「자동 리뷰가 UE 전제」라 뺐다가 `#1180`(사용자 결정 2026-12-06)에서 넣었다 —
#    자동 리뷰가 비UE(AXCluster)에도 돌고 R 번호·리뷰 대응 일감(`#1177`)이 생겨 그 전제가 사라졌다.
#    `ax-issue`(`#884` T6)는 받는다 — git·Redmine·트윈 잠금만 쓰고 UE 전제가 없다. 색인 전용은 안 받는다
#    (요청자 저장소에서 일감을 구현하는 흐름이 아니다).
CODE_SKILLS = {"worker": ("ax-work",),
               "requester": ("ax-request", "ax-ontology", "ax-advance", "ax-review", "ax-fix", "ax-gemini",
                             "ax-issue", "ax-autonomy")}
# 훅은 **스크립트 전부** — 완료 알림(`work_completion`)·대기 고지(`pending_works`)가 분산 작업의
#    배선이다. `editor_mcp` 는 `pending_works` 가 import 하고, 옵트인이 없으면 조용하다(`notice`
#    가 `endpoint()` None 에서 빠진다). 에이전트·룰은 UE 전제라 여전히 안 보낸다.
CODE_WORKSHOP = INDEX_ONLY_WORKSHOP + (".claude/hooks/pending_works.py",
                                       ".claude/hooks/editor_mcp.py",
                                       ".claude/hooks/work_completion.py",
                                       # `#1040` — 대화 장부(입력 원문)·멈춤 판정. 요청자의 일감 인터뷰·진행에 쓴다
                                       ".claude/hooks/prompt_ledger.py",
                                       ".claude/hooks/stop_gate.py",
                                       # `#1479` — 소스 수정 확인. guard_* 는 그 훅이 import 한다
                                       ".claude/hooks/source_guard.py",
                                       ".claude/hooks/guard_shell.py",
                                       ".claude/hooks/guard_ledger.py")
# `#1535` — `code` 의 요청자가 받는 작업장 스킬. UE 전제가 없는 것만 고른다(`generate-contract-test` 는
#    UE 테스트를 만들고, 에이전트·룰은 UE·C++ 기준이라 뺀다). 사용자 결정 2026-12-26.
CODE_WORKSHOP_SKILLS = ("audit-context", "cleanup-drift", "debate", "manage-domain", "manage-task",
                        "ontology-register", "refresh-ontology")


def in_code_workshop(rel: str) -> bool:
    """`.claude/…` 자산이 `kind: code` 의 배달 대상인가."""
    return rel in CODE_WORKSHOP or rel.startswith(
        tuple(f".claude/skills/{n}/" for n in CODE_WORKSHOP_SKILLS))

# 폐지된 스킬 — 배달 대상에서 지우는 것만으로는 **이미 놓인 기계가 정리되지 않는다**.
# `plan` 이 제거 항목으로 들고, `deliver` 가 지운다.
# [주의] 사용자가 손으로 만든 스킬은 이 목록에도 위 표에도 없으므로 **영향받지 않는다**
#    (원전 `DEPRECATED_SKILL_NAMES` 와 같은 계약).
DEPRECATED_SKILLS = (
    # 2026-08-20 제거 — 배달 스킬 3종이 제거된 MCP 서버를 부르고 있었다(`#232`).
    "distribute",
    "review-work",
    # 2026-10-18 제거 — 같은 부류(`#232`). 대응물(`selftest.run_live`·`tdd_dryrun.run`)이 부를 수
    #    없었고(`#234`) 본문이 없어진 구조(attempt·2-tier·매니페스트)를 전제한다. 사용자 결정
    #    「사용 안되는거면 제거하자」.
    "cluster-selftest",
    "tdd-dryrun",
    # 2026-12-26 제거 — 추론만 맡기던 옛 방식의 계약이다. 워커의 일은 `ax-work` 와 하위 티켓으로 온다(`#1519`).
    "ax-infer",
    # [주의] `ax-work` 가 여기 있었다 — 되돌렸다(2026-09-02). 정본 ⑸ 의 계약이므로 지우면
    #    파견이 죽는다. 근거는 `SKILLS_BY_ROLE` 주석.
)

# 역할별 MCP 엔트리 **이름**. 항목의 내용(command·args·header)은 기계마다 다르므로
# `bundle.mcp_entry_for(facts)` 가 실측으로 만든다 — 여기서 선언하는 것은 **누가 받는가**다.
# [주의] 워커가 `.mcp.json` 을 못 받는 것이 지금 상태이고, 그 판단을 조건문 한 줄이 아니라
#    이 표에서 보이게 한다 (`#261`).
MCP_BY_ROLE = {
    # [중요] **워커도 받는다** (사용자 결정 2026-08-23: *"전부 열어 준다"*). 종전엔 비어 있어
    #    워커에 `.mcp.json` 이 안 갔고, 그래서 **코드를 추론하는 자리에서 레시피·안티패턴을
    #    읽을 수 없었다**(`#267` 의 루프가 반 바퀴만 돌았다). 사용자 지적으로 드러났다:
    #    *"워커들이 작동하는 디렉토리는 어디야? … 거기 클로드 문서에 MCP를 추가 안했다는거야?"*
    # [주의] **도구를 여는 것과 권한은 다른 축이다.** 쓰기 대행(시소러스·기록·레드마인)은
    #    워커 토큰 스코프(`auth.WORKER_SCOPE`)가 **403 으로 막는다** — 판단은 마스터, 워커는
    #    실행+보고라는 κ.0 경계는 토큰이 강제한다(§8.4). 열린 것은 **읽기**다.
    "worker": ("ax-client",),
    "requester": ("ax-client",),
}

# 폐지된 MCP 엔트리 이름 — 자리는 여기고, **지금은 비어 있다.**
#
# [중요] **비워 둔 것이 판단이다.** `#232` 가 죽은 호출을 걷어낸 서버 셋
# (`master-orchestrator`·`context-search`·`task-queue`)은 `.33` 의 `.mcp.json` 11종 안에 있고,
# **그 11종의 귀속 분류가 아직 미결**이다(`#235` 신규 · `#238` 사람 결정 대기). 남의 것일 수도
# 있는 항목을 폐지로 선언하면 다음 배달이 **사람의 파일에서 그것을 지운다.**
# [주의] 그래서 이름을 넣는 것은 `#235` 가 귀속을 적은 **뒤**다. 기계장치(`removals_for`)는
#    지금 만들어 두고 목록만 비운다 — 없는 것을 지어내지 않는 쪽이 fail-closed 다.
DEPRECATED_MCP: tuple = ()

# 폐기된 파이썬 페이로드 — 배달 상대경로(`<checkout>/.ax/lib/axmaster/` 기준).
#
# 🔴 사용자 결정 2026-10-31 (`#860` · `#861`): 워커 상주 데몬은 폐기됐고 서버(.57)가 SSH 로
# 총괄한다. 저장소에서 `work/worker_daemon.py`·`work/ax_safety.py` 를 지웠지만 **이미 배달된
# 사본은 워커 체크아웃에 남는다** — 표에서 빼는 것만으로는 정리되지 않는다(`#232` 와 같은 부류).
# `deliver` 가 지우고 되읽어 확인하며(fail-open), `check` 는 남아 있거나 **조회 자체가 실패하면**
# 그 호스트를 실패로 판정한다(조회 실패 ≠ 부재 — `residency.registration_status` 와 같은 원칙).
# [주의] 지금 배달 대상인 경로는 지우지 않는다 — 배달이 이긴다(`removals_for` 와 같은 뺄셈).
DEPRECATED_PAYLOAD: tuple = ("work/worker_daemon.py", "work/ax_safety.py")


# ── 커밋 제외 대상 ───────────────────────────────────────────────────
#
# [중요] **마스터가 체크아웃 안에 쓰는 것은 전부 여기 들어야 한다.** 배달물이 워킹트리를
# 더럽히면 **더티 체크가 다음 파견을 막는다** — 그것이 이 목록의 존재 이유다.
#
# [중요] **`.gitignore` 가 아니라 `.git/info/exclude` 다.** `.gitignore` 는 커밋해야 효력이 있고
# **마스터는 소스 저장소에 push 할 수 없다**(§2.1). `info/exclude` 는 클론 로컬이라 커밋 없이
# 즉시 듣는다.
#
# [주의] **실측이 이 표를 넓혔다** (2026-08-22, 사용자 지적). 종전에는 `/.ax/`·`/.mcp.json` 두
# 줄뿐이었고 그래도 `.33` 이 안 더러웠는데, 이유는 **ModularStage 저장소 자신의 `.gitignore` 가
# 그 줄을 갖고 있어서**였다(실측: `.gitignore:36 .claude/` · `:40 /.mcp.json` · `:41 /CLAUDE.md`).
# **그건 그 프로젝트의 파일이다** — 새 프로젝트엔 없고, 우리는 그것을 고칠 수 없다. 즉 종전
# 목록은 「지금 안 터지는」 것이었을 뿐 **다음 프로젝트에서 반드시 터지는** 종류였다.
#
# 원전도 그 자리를 넓게 처리했다: `setup._update_project_gitignore` +
# `_untrack_ambient_managed_files`(*"ambient 파일(.mcp.json, CLAUDE.md)이 이미 tracked 였으면
# untrack — 새 .gitignore 가 효력 발휘하려면 index 에서 제거 필요. 디스크 보존"*).
GIT_EXCLUDES = (
    ("/.ax/", ()),                 # 부산물·config·토큰·페이로드 (역할 무관)
    ("/.agents/", ()),             # 프로젝트 로컬 Codex 스킬 정본 (`#699`)
    ("/.codex/", ()),              # 프로젝트 로컬 Codex MCP 설정 (`#699`)
    ("/.mcp.json", ()),            # 요청자만 받지만, 있어도 해가 없고 목록이 갈리는 것이 더 나쁘다
    ("/CLAUDE.md", ()),            # 마스터가 관리 블록을 넣는다 — 모든 역할이 받는다
    ("/AGENTS.md", ()),            # 같은 블록의 codex 판 (`#402`) — 빠뜨리면 워킹트리가 더러워진다
    ("/.claude/", ("requester",)),  # 작업장 자산 29개 (요청자 전용)
    # `#764` — 지휘자의 agy 위임 자료·응답(`in/`·`out/`). **`.ax` 밖인 이유**: 실측 2026-10-09 `.2`
    #    세션1 샌드박스가 `.ax` 아래 쓰기를 전부 거부했다(그 아래엔 루트의 샌드박스 SID ACE 가 없다).
    #    루트 바로 아래에 새로 세운 폴더는 그 ACE 를 상속해 써진다(`.axprobe` 실측) — 권한은 손대지 않는다
    ("/.agy-work/", ("worker",)),
)


def git_excludes_for(role: str) -> tuple:
    """이 역할의 체크아웃에서 커밋 제외할 경로들."""
    return tuple(line for line, roles in GIT_EXCLUDES if not roles or role in roles)


# ── 프로젝트 태그 — **명시하고 저장하고 관리한다** ────────────────────
#
# [중요] 사용자 2026-08-22: *"초반 프로젝트 설치하고 설정 과정에서 태그 명시해서 저장하고,
# 관리해."* 그리고 그 앞에: *"아무것도 설정 안하고 폴백에서 처리된다면 그게 폴백 처리냐?"*
#
# 이 태그(`.ax/config.json` 의 `project`)로 **요청·응답이 결정된다**(§12.5-c). 그래서 셋을
# 갈라 지킨다:
#
#     명시   배달 명령에 프로젝트 인자가 **필수**다 — 폴백 없음 (`#227` 소 1.2)
#     저장   `config_for` 가 `project` 로 기록한다 (기계 안에 남는다)
#     관리   `check` 가 **저장된 태그를 기대값과 대조**한다 — 다르면 실패
#
# [주의] 「저장」만 있고 「관리」가 없으면 태그가 조용히 어긋난다. 실측 전례가 그것이다 —
# `.2` 의 `.mcp.json` 이 `.33` 의 경로를 갖고 있었고(글자까지 같았다) 에러 없이 죽어 있었다.
TAG_FIELD = "project"


# ── `.gitignore` 관리 블록 — 산출물 오염을 막는 쪽 ─────────────────
#
# [중요] **문제는 인프라 파일이 게임 저장소의 산출물에 섞이는 것이다** (사용자 2026-08-22:
# *"클로드가 실제 작업 결과물에 포함되는게 문제인거지"* · *"기존에 claude.md 파일이 커밋된 것도
# 잘못 추적되는거야"*). `.git/info/exclude` 는 **클론 로컬**이라 그 기계에만 듣는다 — 팀원이 새로
# 클론하면 없다. 커밋되는 `.gitignore` 만이 저장소 전체에 듣는다.
#
# [중요] **원전의 답이 ModularStage 에 이미 커밋돼 있다** (실측 `.gitignore:30-42`):
# `# AgentWatch:Start ~ End` 마커 블록에 `/watch.exe`·`/config.json`·`/.watch_state`·`.claude/`·
# `/.mcp.json`·`/CLAUDE.md`. 원전 주석이 이유를 둘 다 적었다 — *"서버/클라/개인 PC 가 각자 값을
# 갖고 git 동기화 시 충돌"* · *"추적 시 매 cycle 마다 'M ...' 가 발생해 워커·마스터의 브랜치
# 전환·머지가 막힘"*.
#
# [주의] **그 블록을 우리가 가로채지 않는다.** `# AgentWatch:` 는 원전이 만든 것이고 그 안의
# `/watch.exe` 등은 원전 자산이다 — 지금 그 함대가 어떤 상태인지 우리가 단정할 수 없다.
# 우리 블록은 따로 둔다(사람이 쓴 것을 덮지 않는다는 관례와 같은 결).
#
# [주의] 마스터는 소스 저장소에 push 할 수 없다(§2.1). 그래서 이 블록을 **쓰기만** 하고
# **커밋은 사람이 한다** — 원전도 그랬다(watcher 가 쓰고 개발자가 커밋).
GITIGNORE_BEGIN = "# AX:Begin — 마스터가 생성한다. 이 블록만 덮인다 (직접 편집 금지)"
GITIGNORE_END = "# AX:End"

GITIGNORE_BODY = (
    "# AX 클러스터 산출물 — 기계마다 값이 다른 환경 설정·런타임 데이터다.",
    "# 추적하면 ① 인프라 파일이 게임 산출물에 섞이고 ② 매 배달마다 'M ...' 가 생겨",
    "#          워커·마스터의 브랜치 전환·머지를 방해한다 (원전 .gitignore 주석과 같은 사유).",
    "/.ax/",
    "/.mcp.json",
    "/CLAUDE.md",
    ".claude/",
)


def gitignore_block() -> str:
    """`.gitignore` 에 넣을 관리 블록 전문."""
    return "\n".join((GITIGNORE_BEGIN, *GITIGNORE_BODY, GITIGNORE_END))


# [중요] **추적 중인 파일은 exclude 로 못 막는다.** 프로젝트가 `CLAUDE.md` 를 커밋해 두고 있으면
# 우리 블록이 그것을 **modified** 로 만들고, `info/exclude` 는 그것에 아무 효력이 없다. 원전은
# 그때 index 에서 빼고 디스크를 보존했다(`git rm --cached`). [주의] 그것은 **사람의 저장소
# 인덱스를 고치는 일**이라, 우리는 지금 **찾아서 이름으로 보고**만 한다 — 자동 untrack 여부는
# 사람 결정 자리다(#259 onboard 의 확인 단계).
AMBIENT_MANAGED = ("CLAUDE.md", "AGENTS.md", ".mcp.json", ".claude/CLAUDE.md",
                   ".claude/settings.json")


# ── 관리 훅 — **배달만으로는 안 돈다** (`#337`, 원전 `setup._merge_managed_hooks` 이식) ──
#
# [중요] **훅 파일은 2026-08-20부터 배달됐고 한 번도 안 돌았다.** `bundle.workshop_files` 가
# `hooks/` 를 파일째 보내지만(`bundle.py` `WORKSHOP_ROLES` 절), 훅은 **파일이 있다고 도는 것이
# 아니라 `settings.json` 의 `hooks` 키에 등록돼야** 돈다. 실측 2026-08-30: 배달 코드 전체에
# `settings.json`·`PostToolUse`·`SessionStart` 문자열 **0건**, `.33` 의 `settings.local.json` 은
# `enabledMcpjsonServers` 뿐이고 `~/.claude/settings.json` 은 model/theme 뿐 — `hooks` 키 0건.
# 즉 `workshop/hooks/domain_hint.py` 는 **배달된 채 죽어 있었다.**
# [주의] `#317` 이 지목한 「돌기는 도는데 아무도 모른다」의 뒤집힌 짝이다 — **안 도는데 아무도
# 모른다.** 배달이 성공을 보고했고 파일 해시도 3자 일치였다.
#
# 원전에는 이 배선이 있었다 — `watcher/setup.py:315 _merge_managed_hooks` 가 `domain_hint.py`
# 를 marker 로 삼아 **관리 항목만 교체하고 사용자 훅은 보존**했고, `:414 _update_project_settings`
# 가 `.claude/settings.json` 을 읽어 머지했다. `census.py setup.py` → 인용 7회인데 이 부분만
# 안 따라왔다. **이식 누락이지 새 기능이 아니다.**
#
# [중요] 파일 분담도 원전을 따른다 (`history/2026-03-28_1550_기존Claude환경머지검증및수정.md`):
#
#     .claude/settings.local.json   **건드리지 않는다** — 사람 것 (MCP 토글·permissions)
#     .claude/settings.json         우리가 관리 — 관리 항목만 교체, 나머지 보존
#
# [주의] **선언은 여기 하나다.** 배선을 따로 하드코딩하면 `mcp_for` 가 치른 값을 또 치른다
# (실측 2026-08-23: 선언을 바꿨는데 배달이 안 따라와 워커에 `.mcp.json` 이 안 갔다).
MANAGED_HOOKS = (
    # (event, matcher, 체크아웃 기준 스크립트 경로, timeout초)
    # [중요] marker 는 스크립트 경로다 — 이 문자열이 든 기존 항목만 우리 것으로 보고 교체한다.
    ("PostToolUse", "Edit|Write", ".claude/hooks/domain_hint.py", 10),
    # [중요] **세션 시작 미머지 점검** (`#337` 본체, 사용자 결정 ⓑ 2026-08-30). 승인이 곧
    #    트리거인데 「승인 기다리는 게 있다」를 사람이 찾아야만 알 수 있었다.
    #    [주의] matcher 는 `source` 를 **정규식으로** 가른다 — 실측 2026-08-30(`claude -p`):
    #    "resume" → 미발동 · "startup" → 발동 · "startup|resume|clear" → 발동.
    #    `compact` 는 뺐다 — 압축은 「켠 것」이 아니라 한 세션 안의 일이다.
    ("SessionStart", "startup|resume|clear", ".claude/hooks/pending_works.py", 15),
    # 🔴 [중요] **매 턴에도 고지한다** (사용자 지시 2026-09-04).
    #
    # `SessionStart` 하나로는 **켜져 있는 세션에 아무것도 안 뜬다.** 실측 2026-09-04 01:30:
    # 라운드가 4/4 완주하고 Redmine `#354` 까지 났는데 `.33` 콘솔은 끝난 줄 몰랐다.
    # 사용자: *"작업 요청한 .33이 알 수 없는데 어떻게 알아..."*.
    #
    # [중요] 원전에는 **알림을 받는 주체**가 있었다 — `watcher/skill_defs_collab.py:406`
    # *"리더 그룹이 분산 작업 완료 알림(Redmine 이슈)을 받아"*. 그런데 우리 Redmine 은
    # **메일이 미설정**(`configuration.yml` 없음 · `settings` 에 `mail_from` 0건)이라 이슈가
    # 서버에 쌓이기만 한다. 즉 이식이 절반이었다. 그 절반을 훅으로 메운다.
    #
    # [주의] **소음이 안 되는 근거가 있다** — `pending_works.py:124` 가 열린 work 이 0이면
    # 침묵한다(*"세션마다 「없음」을 찍는 것은 소음이다"*). 있을 때만 말한다.
    #
    # [주의] `UserPromptSubmit` 은 stdout 이 **컨텍스트로 들어간다**(SessionStart 와 같은 계약).
    # timeout 을 짧게 둔다 — 사람의 매 턴을 붙잡지 않기 위해서다.
    ("UserPromptSubmit", "", ".claude/hooks/pending_works.py", 8),
    # #700: after a failure signal, the next tool call resumes the completion watch.
    # The hook itself ignores unrelated calls unless that session has a pending watch.
    ("PostToolUse", "",
     ".claude/hooks/work_completion.py", 7260),
    # 🔴 `#1040` (사용자 결정 2026-11-28) — 인터뷰·플랜 기록은 **사용자의 실제 입력**과 대조된다. 입력 원문을
    #    마스터 입력 장부에 적는다(stdout 없음 · fail-open). 판정이 resume 인데 사유 없이 턴을 끝내면 Stop 이
    #    막는다(그 일감을 다룬 세션만 · 관문 스위치가 켜진 프로젝트만 · 서버 판정 실패면 통과).
    ("UserPromptSubmit", "", ".claude/hooks/prompt_ledger.py", 8),
    ("Stop", "", ".claude/hooks/stop_gate.py", 20),
    # `#1340` — 선택지 창(AskUserQuestion) 선택도 같은 입력 장부에(kind=choice). 같은 스크립트를 PostToolUse 에 건다.
    ("PostToolUse", "AskUserQuestion", ".claude/hooks/prompt_ledger.py", 8),
    # `#1479` — 일감을 시작하지 않고 `Source`·`Config` 를 고치는 것을 막는다. 마스터에 닿지 못하면 알리고 통과한다
    ("PreToolUse", "Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit", ".claude/hooks/source_guard.py", 15),
)

# Claude's asyncRewake wakes an idle session on exit 2; ordinary async waits for another turn.
HOOK_OPTIONS = {".claude/hooks/work_completion.py": {"asyncRewake": True}}

# 관리 훅이 실리는 파일. [주의] `settings.local.json` 이 **아니다** — 위 분담 참조.
SETTINGS_REL = ".claude/settings.json"


# ── 스킬이 놓이는 자리 — **도구마다 자동 로드 경로가 다르다** (`#385`, 실측 2026-09-08) ──
#
# 🔴 [중요] **codex 는 `~/.claude/skills/` 를 안 본다.** 실증에서 지휘자 모드가 `codex` 일 때
# `ax-work` 가 스킬로 안 잡혔고, 지시문의 *"Follow the ax-work skill"* 이 아무것도 가리키지
# 못해 계약 없이 진행했다 — `[PSEUDO]` 가 남아 층1 이 막았다(2026-09-08 01:48:39).
#
# 실측(지휘자와 같은 조건 — `-C <체크아웃>` · `workspace-write`):
#
#     head -c 40 ~/.claude/skills/ax-work/SKILL.md        rc=0  — **읽기는 된다**
#     "ax-work is not listed among my available skills"         — **스킬로는 안 보인다**
#     ~/.codex/skills/<이름>/SKILL.md 를 두면 새 세션이 지시 없이 집는다 (마스터에서 먼저 측정)
#
# [중요] **배달 누락이 아니었다** — 파일은 정상 배달돼 있었다. 도구마다 경로가 다를 뿐이라
# **각 도구의 자기 경로에 같은 한 벌**을 둔다. 내용은 `skill_text(n)` 하나여서 갈라지지 않는다.
#
# [주의] **선언은 여기 하나다.** `plan`·`deliver`·`check`·`probe` 가 각자 경로를 박고 있었고,
# 이 저장소는 그 병을 이미 한 번 치렀다(2026-08-23 — 선언을 바꿨는데 배달이 안 따라와
# 워커에 `.mcp.json` 이 안 갔다). 새 경로를 더하려면 **이 튜플만** 고친다.
SKILL_HOMES = (".claude", ".codex")
PROJECT_SKILL_HOME = ".agents"     # 체크아웃 로컬 Codex 정본 (`#699`)

# 🔴 **배달하지 않지만 codex 가 스킬 루트로 읽는 자리** (실측 2026-09-13 `.2`).
#
# codex 는 `~/.agents/skills` 가 **있으면** 그것도 스킬 루트로 올린다. `.2` 의 세션 스킬 표:
#     r0 = C:/Users/janus/.codex/skills     ← 우리가 배달한 정본
#     r1 = C:/Users/janus/.agents/skills    ← 그림자 사본
# 목록에 `ax-work` 가 **두 번** 올라왔고 지휘자는 **옛 사본을 골라 읽었다**(레인 순서·표기가 낡은 판).
# `.43` 은 그 폴더가 없어 루트에 안 올라왔다.
#
# 🔴 [중요] **이것은 「한 번 남은 잔재」가 아니라 재발한다** (`#661`, 실측 2026-09-22).
#    종전 주석은 *"09-05 에 남은 옛 사본"* 이라고 적었다 — 틀렸다. 2026-09-21 에 지웠는데
#    **2026-09-22 12:23 에 같은 두 디렉터리가 다시 생겼다**(내용은 지휘자가 `codex` 이던 시절의
#    렌더링). 그래서 「검사로 잡고 사람이 지운다」는 **하루 주기로 사람 손이 드는** 갈래다.
#    [주의] 무엇이 만드는지는 **미확정**이다 — 배달이 아니고(그 시각 `.codex`/`.claude` 무변경),
#    `codex --version` 만으로도 아니다(둘 다 실측). 남은 후보는 codex 세션이 실제로 도는 순간이다.
# [중요] 여기에 배달하지 않는다 — 한 벌을 더 두면 갈라질 자리가 하나 는다. 대신 `check` 가
#    **여기에 우리 이름의 스킬이 남아 있으면 실패로 말한다**(`bundle.shadow_skills`).
SKILL_SHADOW_HOMES = (".agents",)


# 🔴 `#890` T4 — 스킬은 **번들**일 수 있다: `SKILL.md` + 한 단계 아래 `reference/`·`scripts/` 의 파일.
#    배달·검사·계획은 같은 목록(`bundle.skill_files`)을 돈다. 그 밖의 하위 폴더·두 단계 이상은
#    `bundle.validate_spec` 이 거절한다(Agent Skills 모범 사례 — 참조는 SKILL.md 에서 한 단계).
SKILL_FILE = "SKILL.md"
SKILL_BUNDLE_DIRS = ("reference", "scripts")


def skill_rel(name: str, home: str = ".claude", file: str = SKILL_FILE) -> str:
    """홈 기준 스킬 상대경로 하나. `file` 은 스킬 디렉터리 안 상대경로(기본 `SKILL.md`)."""
    return f"{home}/skills/{name}/{file}"


def skill_rels(name: str, file: str = SKILL_FILE) -> tuple:
    """이 스킬(의 파일 하나)이 놓일 **모든** 자리 (도구별). 배달·검사·제거가 같은 목록을 쓴다."""
    return tuple(skill_rel(name, h, file) for h in SKILL_HOMES)


def skill_dirs(name: str) -> tuple:
    """이 스킬의 디렉토리 자리 (제거·존재 검사용)."""
    return tuple(f"{h}/skills/{name}" for h in SKILL_HOMES)


def project_skill_rel(name: str, file: str = SKILL_FILE) -> str:
    return f"{PROJECT_SKILL_HOME}/skills/{name}/{file}"


def project_skill_dir(name: str) -> str:
    return f"{PROJECT_SKILL_HOME}/skills/{name}"


# ── 진입 문서가 놓이는 자리 — **도구마다 파일 이름이 다르다** (`#402`) ──────────────
#
# 🔴 [중요] **codex 는 계층 로드를 하지 않는다** (실측 2026-09-08, `docs/orchestrator-rules.md`
# §3.1): Claude 는 저장소에서 시작해도 부모의 홈 지침까지 싣지만 codex 는 **그 저장소 것만**
# 싣는다. 그래서 **두 진입 파일은 각각 자족적이어야 한다** — 한쪽에만 규칙을 적지 않는다.
#
# [중요] **`SKILL_HOMES` 와 같은 모양이고, 같은 이유다.** 도구마다 자기 경로에 **같은 한 벌**을
# 둔다. 내용은 `bundle.managed_block()` 하나여서 갈라지지 않는다.
#
# [주의] **두 번째 `/init` 을 돌리지 않는다** — codex CLI 에는 `/init` 서브커맨드가 없고(실측
# 2026-09-12), 있더라도 Claude 의 `/init` 산출물($1.68짜리)을 이미 `CLAUDE.md` 로 갖고 있다.
# `AGENTS.md` 가 비어 있으면 **그 병합 결과를 시드로 쓴다** (사용자 결정 2026-09-12).
ENTRY_DOCS = (("claude", "CLAUDE.md"), ("codex", "AGENTS.md"))

CODEX_ENTRY_REL = ENTRY_DOCS[1][1]


# ── 진입 문서의 **정체성 교정** (`#402`, 실측 2026-09-12) ────────────────────────
#
# 🔴 [중요] **시드한 `AGENTS.md` 가 자기를 `CLAUDE.md` 라고 소개하고 있었다.** `.2` 배달본
# 실물: 1행 `# CLAUDE.md` · 3행 *"This file provides guidance to **Claude Code**
# (claude.ai/code) …"*. codex 가 읽으면 「이건 남의 문서」로 읽을 여지가 그대로 있고, 그것이
# 마일스톤 6 에 적힌 실패(진입 문서가 자족하지 못해 codex 가 전제에 걸려 멈춤)와 같은 종류다.
#
# [중요] **본문 산문은 건드리지 않는다** — 정체성 세 줄만 고친다. 정본 3종
# (`ModularStage.md`·`NS.md`·`_skeleton.md`)의 머리 2줄이 **글자까지 같아서**(실측) 치환이
# 결정적이다. 본문 안의 다른 `CLAUDE.md` 언급은 *"정본은 `payload/claude_md/<P>.md` 다"* 라는
# **맞는 설명**이라 그대로 둔다.
#
# [주의] **멱등이다** — 바꾼 글이 이미 있으면 「못 찾았다」로 치지 않는다. 나중에 정본 자체가
# 도구 중립으로 바뀌어도 이 치환이 시끄러워지지 않는다.
CODEX_ENTRY_SUBS = (
    ("# CLAUDE.md", "# AGENTS.md"),
    ("This file provides guidance to Claude Code (claude.ai/code) when working with code in"
     " this repository.",
     "This file provides guidance to coding agents (Codex, Claude Code) working with code in"
     " this repository. The same content is delivered as `CLAUDE.md`; Codex does not load"
     " parent directories, so this file is self-contained."),
    ("- `/CLAUDE.md` and `/.claude/` are **gitignored**",
     "- `/CLAUDE.md`, `/AGENTS.md` and `/.claude/` are **gitignored**"),
)


# ── codex MCP 등록 — **파일을 쓰지 않고 `codex mcp add` 를 부른다** (`#402`) ──────────
#
# [중요] **쓰는 쪽과 읽는 쪽이 codex 자신의 뷰**라 「파일은 맞는데 codex 는 못 본다」가
# 원천적으로 안 생긴다. 실측(2026-09-12, 임시 `CODEX_HOME`): `codex mcp add` 는 기존
# `config.toml` 의 주석·`[windows] sandbox`·`[projects]`·`[plugins]` 를 **보존**하고
# `[mcp_servers.<이름>]` 만 덧붙인다 — 그래서 **TOML 병합기를 우리가 쓰지 않는다**
# (`.2` 의 `sandbox = "unelevated"`(`#401` 완화)를 날릴 위험이 사라진다).
#
# [주의] **`ax-projects` 는 여기 없다.** `codex mcp add --url` 이 리터럴 `http_headers` 를
# 못 받아(`--bearer-token-env-var` 뿐) 토큰 배달과 엮인 별도 설계가 필요하다 — 지금의
# 손배선(`.57`·`.2`)을 유지한다 (사용자 결정 2026-09-12).
def codex_mcp_for(role: str, init: "ProjectInit | None" = None) -> tuple:
    """이 역할의 codex 에 등록할 MCP 이름. **stdio 인 것만** — 헤더가 필요 없는 것들이다."""
    return tuple(n for n in mcp_for(role, init) if n in STDIO_MCP)


# `codex mcp add -- <명령>` 으로 등록할 수 있는 것 = 토큰 헤더가 필요 없는 stdio 서버
STDIO_MCP = ("ax-client",)


def managed_hooks_for(role: str, init: "ProjectInit | None" = None) -> tuple:
    """이 역할이 등록받을 관리 훅. 훅 스크립트는 작업장 자산이라 요청자만 받는다.

    색인 전용(`#693`)은 **배달되는 훅 스크립트만** 등록한다 — 없는 스크립트를 등록하면
    `UserPromptSubmit` 에서 exit 2 가 사람의 프롬프트를 막는다(2026-09-20 실측과 같은 부류).
    """
    if role != "requester":
        return ()
    _i = init or EMPTY_INIT
    if getattr(_i, "code", False):
        return tuple(h for h in MANAGED_HOOKS if h[2] in CODE_WORKSHOP)       # `#695` P6
    if _i.index_only:
        return tuple(h for h in MANAGED_HOOKS if h[2] in INDEX_ONLY_WORKSHOP)
    return MANAGED_HOOKS


def entry_docs_for(init: "ProjectInit | None" = None, rel: str = "CLAUDE.md") -> bool:
    """맨 위 문서 `rel`(`CLAUDE.md`·`AGENTS.md`)을 배달이 쓰는가.

    색인 전용이면 아니다(`#693`). `code` 는 저장소에 커밋돼 있지 않을 때만 쓴다(`#1535`) — 커밋된 것은
    사람의 문서라 쓰면 작업 트리가 더러워진다.
    """
    _i = init or EMPTY_INIT
    if _i.code:
        return rel not in _i.committed_docs
    return not _i.index_only


def entry_docs_skip_why(init: "ProjectInit | None" = None) -> str:
    """맨 위 문서를 쓰지 않은 까닭 — 배달·계획·검사가 같은 말을 한다."""
    return "저장소에 커밋된 사람 문서" if (init or EMPTY_INIT).code else "색인 전용 — 사람 파일"


def committed_entry_docs(repo) -> tuple:
    """저장소에 커밋된 맨 위 문서 이름. **git 이 답하지 못하면 전부로 본다** — 모르는 채 쓰지 않는다."""
    names = tuple(rel for _tool, rel in ENTRY_DOCS)
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", *names],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return names
    return tuple(n for n in names if n in r.stdout.split("\0")) if r.returncode == 0 else names


def mcp_scope_for(init: "ProjectInit | None" = None) -> str:
    """ax-client MCP 의 자리 — `project`(`.mcp.json`) 또는 `local`(`claude mcp add -s local`).

    [중요] local 은 `~/.claude.json` 의 그 체크아웃 항목에 들어가 **추적 파일이 안 바뀐다**
    (실측 2026-09-28 `.33`: add → `git status` 빈 출력, 키는 `C:/Users/USER/Documents/<폴더>`).
    """
    return "local" if (init or EMPTY_INIT).index_only else "project"


@dataclass(frozen=True)
class MdBlock:
    """마커로 감싼 **관리 구역** 하나. 그 사이만 덮고 사람이 쓴 나머지는 건드리지 않는다."""

    key: str
    rel: str
    begin: str
    end: str
    roles: tuple = ()          # 빈 튜플 = 역할 무관

    def applies(self, role: str) -> bool:
        return not self.roles or role in self.roles


# [중요] 마커 문자열을 **바꾸지 않는다.** 이미 배달된 기계의 파일에 그 글자가 들어 있어,
#    바꾸면 다음 병합이 옛 블록을 못 찾고 **맨 뒤에 하나 더 붙인다**(`.2` 에서 실제로 두 번
#    붙은 파일이 나왔다, 2026-08-09).
MD_BLOCKS = (
    MdBlock("ax", "CLAUDE.md",
            "<!-- AX:Begin — 마스터가 생성한다. 이 블록만 덮인다 -->", "<!-- AX:End -->"),
    MdBlock("workshop", ".claude/CLAUDE.md",
            "<!-- AgentWatch:Start -->", "<!-- AgentWatch:End -->", roles=("requester",)),
    # [중요] **마커가 `ax` 와 같은 글자인 것은 의도다** (`#402`) — 파일이 다르므로 충돌하지
    #    않고, 병합 규칙을 한 벌로 쓸 수 있다. 내용도 같은 `managed_block()` 한 벌이다.
    MdBlock("ax-codex", "AGENTS.md",
            "<!-- AX:Begin — 마스터가 생성한다. 이 블록만 덮인다 -->", "<!-- AX:End -->"),
)


# ─────────────────────────────────────────────────────────────────────
# 프로젝트 절 — `config.yaml` 의 `init:` 오버레이
# ─────────────────────────────────────────────────────────────────────

# 컨텍스트 도메인 폴더 기본값. [주의] 원전은 이 목록을 **코드에 박아** 뒀다
# (`DEFAULT_CONTEXT_DOMAINS` — ModularStage 의 한국어 도메인 10개). 프로젝트마다 다른 값이
# 코드에 있으면 두 번째 프로젝트에서 곧 틀린다 — 그래서 여기서는 **빈 기본값**이고,
# 프로젝트가 자기 `config.yaml` 에 적는다.
DEFAULT_DOMAINS: tuple = ()

# 프로젝트 문서에서 실어 올 절 이름. `work/conventions.py:37 WANTED_SECTIONS` 의 기본값과
# 같아야 한다 — 그쪽이 **프로젝트의 `repo/CLAUDE.md` 를 읽어서** 매니페스트에 싣는 쪽이다.
# [중요] 규약의 SSOT 는 프로젝트 문서다. 여기서 정하는 것은 **어느 절을 읽을지**뿐이다.
DEFAULT_CONVENTION_SECTIONS = ("Code conventions",)


@dataclass(frozen=True)
class ProjectInit:
    """`config.yaml` 의 `init:` 절. 없으면 전부 기본값 — **선언하지 않은 프로젝트도 돈다.**"""

    domains: tuple = DEFAULT_DOMAINS
    convention_sections: tuple = DEFAULT_CONVENTION_SECTIONS
    extra_skills: dict = field(default_factory=dict)      # role → (name, ...)
    extra_mcp: dict = field(default_factory=dict)         # role → (name, ...)
    # [중요] **요청자 에디터 플러그인** (`#335`). 기본값이 **비어 있는 것이 계약이다** —
    #    선언하지 않은 프로젝트의 `.uproject` 를 우리가 건드릴 이유가 없고, `uproject` 는
    #    **게임 소스**라 §0.05(계획·동의)의 대상이다. 배달이 조용히 켜면 규약 위반이다.
    # [주의] `AllToolsets` 를 여기 넣지 말 것 — Experimental 25종을 프로젝트에 영구히 끌어온다
    #    (`#335` 주의). 최소는 `EditorToolset` 이고 늘리는 것은 프로젝트 결정이다.
    uproject_plugins: tuple = ()                          # ({"name":…, "targets":[…]}, …)
    # 🔴 **색인 전용** (`#693`) — `config.yaml` 이 아니라 **프로필 `kind`** 에서 온다(사람 결정은
    #    git 관리 파일에 산다, `profile.py` 머리말). `load_init` 이 채운다.
    #    [중요] 이 값이 True 면 **커밋된 진입 파일을 건드리지 않는다** — 루트 `CLAUDE.md`·
    #    `AGENTS.md` 블록을 쓰지 않고, MCP 는 `.mcp.json` 대신 **로컬 스코프**로 등록한다
    #    (kimodo 레포는 셋 다 커밋해 두고 쓴다 — 쓰면 사람의 작업 트리가 더러워진다).
    index_only: bool = False
    # 🔴 `kind: code` (`#695` P6) — `index_only` 와 **함께** 선다(「UE 가 아닌 배달」 규약은 같다).
    #    다른 것은 분산 작업이 있다는 것 하나 — 스킬·훅 표가 `CODE_*` 로 간다.
    code: bool = False
    # `#1535` — 저장소에 커밋돼 있어 배달이 쓰지 않는 맨 위 문서. `load_init` 이 미러에서 읽는다(`code` 만).
    committed_docs: tuple = ()

    @classmethod
    def from_config(cls, cfg) -> "ProjectInit":
        """`ProjectConfig` → 이 값. [주의] `cfg.raw` 를 읽는다 — `to_yaml()` 이
        `dict(self.raw)` 로 시작해 **모르는 키를 보존**하므로 `init:` 이 왕복으로 살아남는다.
        그래서 사양을 별도 파일로 두지 않았다(§12.5-g 근거 ③).
        """
        raw = (getattr(cfg, "raw", None) or {}).get("init") or {}
        if not isinstance(raw, dict):
            raise ValueError(f"config.yaml 의 `init:` 은 매핑이어야 한다: {type(raw).__name__}")
        return cls(
            domains=tuple(raw.get("domains") or DEFAULT_DOMAINS),
            convention_sections=tuple(raw.get("convention_sections")
                                      or DEFAULT_CONVENTION_SECTIONS),
            extra_skills=_by_role(raw.get("extra_skills"), "extra_skills"),
            extra_mcp=_by_role(raw.get("extra_mcp"), "extra_mcp"),
            uproject_plugins=_plugins(raw.get("uproject_plugins")),
        )


# [중요] `TargetAllowList: ["Editor"]` 가 **기본값이자 필수**다 (`#335`). `ModelContextProtocol`
#    은 Runtime 모듈도 갖고 있어서 안 묶으면 **인증 없는 MCP 서버가 패키징에 실려 나간다.**
DEFAULT_PLUGIN_TARGETS = ("Editor",)


def _plugins(val) -> tuple:
    """`uproject_plugins` 정규화 — 문자열 목록도 받고, 매핑이면 `targets` 를 존중한다.

    [주의] 조용히 무시하지 않는다 — `_by_role` 과 같은 결이다. 오타 난 항목을 넘기면 사용자는
    켜진 줄 안다.
    """
    if not val:
        return ()
    if not isinstance(val, (list, tuple)):
        raise ValueError(f"`init.uproject_plugins` 는 리스트여야 한다: {type(val).__name__}")
    out = []
    for i, item in enumerate(val):
        if isinstance(item, str):
            out.append({"name": item, "targets": DEFAULT_PLUGIN_TARGETS})
            continue
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            raise ValueError(f"`init.uproject_plugins[{i}]` 는 이름 문자열이거나 "
                             f"`name` 을 가진 매핑이어야 한다")
        tg = item.get("targets") or DEFAULT_PLUGIN_TARGETS
        if isinstance(tg, str):
            tg = (tg,)
        out.append({"name": str(item["name"]).strip(), "targets": tuple(tg)})
    return tuple(out)


def _by_role(val, label: str) -> dict:
    """`{role: [name, ...]}` 로 정규화. 리스트를 주면 **모든 역할**에 적용한다.

    [주의] 조용히 무시하지 않는다 — 오타 난 키를 무시하면 사용자는 등재된 줄 안다
    (`server.py:426` 의 *"거부도 200 + ok:false 로 말한다"* 와 같은 결).
    """
    if not val:
        return {}
    if isinstance(val, (list, tuple)):
        return {r: tuple(val) for r in SKILLS_BY_ROLE}
    if not isinstance(val, dict):
        raise ValueError(f"`init.{label}` 은 리스트 또는 (역할 → 리스트) 매핑이어야 한다: "
                         f"{type(val).__name__}")
    out = {}
    for role, names in val.items():
        if role not in SKILLS_BY_ROLE:
            raise ValueError(f"`init.{label}` 에 모르는 역할: {role!r} "
                             f"(아는 것: {', '.join(sorted(SKILLS_BY_ROLE))})")
        out[role] = tuple(names or ())
    return out


EMPTY_INIT = ProjectInit()


# ─────────────────────────────────────────────────────────────────────
# 조회 — 실행기가 부르는 자리
# ─────────────────────────────────────────────────────────────────────


def skills_for(role: str, init: ProjectInit | None = None) -> tuple:
    """이 역할이 받을 스킬. 기본 표 + 프로젝트 오버레이, **순서 보존 · 중복 제거**."""
    _i = init or EMPTY_INIT
    table = (CODE_SKILLS if getattr(_i, "code", False)
             else INDEX_ONLY_SKILLS if _i.index_only else SKILLS_BY_ROLE)
    base = table.get(role, ())
    extra = (init or EMPTY_INIT).extra_skills.get(role, ())
    return _dedup(base + tuple(extra))


def mcp_for(role: str, init: ProjectInit | None = None) -> tuple:
    """이 역할이 받을 MCP 엔트리 **이름**."""
    base = MCP_BY_ROLE.get(role, ())
    extra = (init or EMPTY_INIT).extra_mcp.get(role, ())
    return _dedup(base + tuple(extra))


def removals_for(role: str, init: ProjectInit | None = None) -> dict:
    """이 역할의 기계에서 **지울 것**. 폐지 목록에서, 지금 배달 대상인 것은 뺀다.

    [중요] 뺄셈을 하는 이유: 폐지 이름이 나중에 되살아나면(같은 이름의 새 스킬) 배달과 제거가
    같은 대상을 두고 싸운다. 배달이 이긴다 — 제거는 **배달하지 않는 것만** 지운다.
    """
    keep_skills = set(skills_for(role, init))
    keep_mcp = set(mcp_for(role, init))
    return {
        "skills": tuple(n for n in DEPRECATED_SKILLS if n not in keep_skills),
        "mcp": tuple(n for n in DEPRECATED_MCP if n not in keep_mcp),
    }


def retired_payload_for(keep=()) -> tuple:
    """지울 폐기 페이로드(배달 상대경로). `keep`(지금 배달하는 경로)에 든 것은 뺀다.

    역할을 묻지 않는다 — 역할이 바뀐 기계에도 옛 사본이 남을 수 있어서다. 호출자는
    `bundle.retired_payload_for(role)` 로 그 역할의 배달 목록을 넘긴다.
    """
    keep = set(keep or ())
    return tuple(p for p in DEPRECATED_PAYLOAD if p not in keep)


def md_blocks_for(role: str) -> tuple:
    return tuple(b for b in MD_BLOCKS if b.applies(role))


def md_block(key: str) -> MdBlock:
    """키로 관리 구역 하나. 없는 키는 **예외** — 마커를 못 찾으면 병합이 블록을 하나 더 붙인다."""
    for b in MD_BLOCKS:
        if b.key == key:
            return b
    raise KeyError(f"모르는 관리 구역: {key!r} (아는 것: {', '.join(b.key for b in MD_BLOCKS)})")


def _dedup(names) -> tuple:
    seen, out = set(), []
    for n in names:
        n = str(n).strip()
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return tuple(out)


def load_init(project: str = "", *, registry=None) -> ProjectInit:
    """프로젝트 이름 → `ProjectInit`. 트윈이나 `config.yaml` 이 없으면 기본값.

    [주의] 여기서 예외를 삼키는 범위는 **부재**뿐이다. `init:` 이 깨졌으면 시끄럽게 실패한다 —
    조용히 기본값으로 접히면 「선언했는데 안 먹는」 상태가 되고, 그건 사양이 없는 것보다 나쁘다.

    [중요] **환경 오류와 부재를 가른다.** 처음엔 `resolve()` 의 `ConfigError` 를 통째로 접었는데,
    실측(2026-08-22 라이브 `plan`)에서 `AX_PROJECTS_ROOT` 미설정이 *"도메인: (선언 없음)"* 으로
    번역됐다 — **환경이 깨진 것을 「선언 안 함」으로 보고**한 것이다. `projects_root()` 를 먼저
    부르는 이유가 그것이고, 그 예외는 접지 않는다.
    """
    from ..context_search.paths import resolve
    from ..projects.config import ConfigError, ProjectConfig, projects_root
    projects_root()                     # 환경 오류는 여기서 터진다 (fail-closed)
    try:
        paths = resolve(project, registry=registry)
    except ConfigError:
        return EMPTY_INIT               # 미등록·미마운트 = 부재. 사양을 안 쓴 것과 같다
    base = (ProjectInit.from_config(ProjectConfig.load(paths.config))
            if paths.config.is_file() else EMPTY_INIT)
    from ..projects import profile as _pf
    # [주의] 플래그 이름은 `#693` 그대로다 — 뜻은 「UE 가 아닌 배달」(`#695`: `code` 도 같은 배달)
    if not _pf.is_non_unreal(paths.name):
        return base
    code = _pf.kind_of(paths.name) == "code"
    return replace(base, index_only=True, code=code,
                   committed_docs=committed_entry_docs(paths.repo) if code else ())
