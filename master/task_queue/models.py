from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr


class NodeTicketNoteReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: StrictStr = Field(min_length=1)


class NodeTicketStartReq(BaseModel):
    """`#1050` T2 — 착수는 입력이 없다. 기준 리비전·브랜치·작성 계열은 서버가 정한다."""
    model_config = ConfigDict(extra="forbid")


class NodeTicketSubmitReq(BaseModel):
    """`#1050` T2 — 워커는 검증 요약만 보낸다. 범위(해시)는 서버가 Gitea 에서 구한다."""
    model_config = ConfigDict(extra="forbid")
    summary: StrictStr = Field(min_length=1)


class WorkTicketStartReq(BaseModel):
    """`#1386` — 착수는 입력이 없다. 누가 어느 태스크를 맡았는지는 권한과 큐가 안다."""
    model_config = ConfigDict(extra="forbid")


class WorkTicketBlockedReq(BaseModel):
    """`#1386` — 「이 티켓대로는 할 수 없다」. 항목 번호와 맞지 않는 점을 적는다."""
    model_config = ConfigDict(extra="forbid")
    reason: StrictStr = Field(min_length=1, max_length=8000)


class TaskTicketReq(BaseModel):
    """`#1386` — 마스터가 태스크에 하위 티켓을 잇거나, 레인의 착수를 적거나, 티켓 상태를 맞춘다."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    ticket_id: Optional[int] = Field(default=None, gt=0)
    started: bool = False


class WorkTicketSyncReq(BaseModel):
    """`#1386` — 못 쓴 티켓 상태를 모두 다시 맞춘다."""
    model_config = ConfigDict(extra="forbid")
    project: str = ""

# ─────────────────────────────────────────
# 상수
# ─────────────────────────────────────────

# verify backpressure 임계 — submitted 후 verified 까지 이 시간 내 못 가면 verify 정체로 판정.
# verify-loop 가 30s 주기라 6회 시도분. UE5 컴파일 같은 무거운 verify 가 들어가면 늘려야 함.
_VERIFY_BACKPRESSURE_SEC = 180

# 허용되는 directive (관리자가 push 가능한 명령어 화이트리스트)
# 🔴 `#344` — **따르는 코드가 있는 것만** 둔다. `pause`·`resume`·`drain` 은 원전 상주 데몬이
#    따르던 지시인데 상주가 없어진 뒤(`#860`) 읽는 주체가 없었다 — 받아 놓고 버리면 보낸 사람이
#    「먹혔다」고 믿는다. 다시 넣으려면 파견 루프(`work/runner.follow_directives`)에 먼저 배선한다.
_VALID_DIRECTIVES = ("abort",)
_RETIRED_DIRECTIVES = ("pause", "resume", "drain")

# PLAN §5.2-C — 능력 기반 라우팅. task 의 `requires` 와 워커가 claim 시 신고하는
# `capabilities` 를 **부분집합 매칭**한다 (requires ⊆ capabilities 여야 claim 가능).
#
# [중요] 화이트리스트인 이유: `requires` 는 등록 시점에 검증하지 않으면 오타 하나로
# **아무 워커도 만족시킬 수 없는 task** 가 되어 영구 pending 으로 굶는다. 조용한 기아보다
# 등록 실패가 낫다. 새 능력이 필요하면 여기 한 줄 추가하는 것이 정상 경로다.
_KNOWN_CAPABILITIES = (
    "ue5",       # UE5 에디터 + 빌드 툴체인 보유 (윈도우 작업장 2대). 층3 빌드 게이트·커맨드릿
    "windows",   # 윈도우 전용 실행물(.bat/.ps1 등)이 필요한 잡
)


def normalize_capabilities(values) -> list[str]:
    """능력 태그 정규화 — 소문자·공백제거·빈값제거·중복제거(정렬)."""
    if not values:
        return []
    out = {str(v).strip().lower() for v in values}
    return sorted(v for v in out if v)

_VERIFY_RESULT_TO_STATUS = {
    "pass": "verified",
    "revise": "needs_revision",
    "reject": "failed",
    "superseded": "cancelled",
}


class WorkRegisterReq(BaseModel):
    title: str
    target_repo: str
    # [중요] 프로젝트 귀속 스탬프 (#210) — 원전 데몬은 프로젝트 안에 살아 귀속이 물리적이었다.
    #    중앙 큐에서는 이 스탬프가 그 자리다: 종결 기록·신호가 활성이 아니라 **이 값**으로
    #    트윈을 푼다. 빈 값 = 옛 등록 호환 (활성으로 해석).
    project: str = ""
    reference_repo: str = ""
    target_branch: str = ""
    branch_isolation: bool = True
    created_branch_at: str = ""
    original_request: str = ""
    decomposition: str = ""
    max_extensions_per_work: int = 5
    slug: str = ""
    review_scheduled: str = ""
    distribution_mode: str = "pull"   # Plan v5 C.6 — pull(기본)/push. 마스터가 config 따라 설정. (전환기 플래그)
    # 🔴 **지휘자 모드를 work 에 박는다** (`#389`) — `lane`/`claude`/`codex`.
    #    [중요] `distribution_mode` 와 **같은 결**이다: per-work 스탬프이고, 전역 스위치를
    #    바꿔도 **도는 work 은 시작 모드로 완주**한다. 비면 등재 쪽이 그때의 전역값을 스탬프한다.
    worker_mode: str = ""
    # 🔴 **마일스톤 스탬프** (`#652`) — 등재 때 만드는 `[분산 작업]` 이슈가 이 값으로 버전에
    #    들어간다. 빈 값이면 종전과 같이 무버전이다(하위호환).
    #    [중요] `worker_mode` 와 같은 **per-work 스탬프**다: 라운드가 올라가도 이슈는 하나이고,
    #    그 이슈의 마일스톤은 등재 시점에 정해진다.
    fixed_version: str = ""
    # `#1381` 작업 항목이 있는 등록 — 부모 일감을 등록 쪽이 만들므로 큐는 자기 일감을 만들지 않는다.
    tickets: bool = False
    # 동일 slug + target_repo 의 active work (merge 안 된 상태) 가 있으면
    # 기본은 거절하고 duplicates 정보 반환. 사용자가 confirm 후 True 로 재호출.
    force_duplicate: bool = False


class TaskRegisterReq(BaseModel):
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    work_id: str
    type: str
    task_data: dict
    base_commit: str = ""
    target_file: str = ""
    header_file: str = ""
    # [DOC] `#719` — 조각이 맡는 파일 **전부**. `target_file`·`header_file` 은 UE 짝(.h/.cpp) 전제의
    #    단수 필드라 `kind: code` 다중 파일 조각을 못 싣는다. 비면 종전 두 필드로 해석한다(하위 호환).
    target_files: list = []
    depends_on: list = []
    hierarchy_level: int = 0
    priority: int = 0
    stem: str = ""
    origin: str = "master"
    parent_attempt: Optional[str] = None
    # PLAN §5.2-C — 이 task 를 실행하려면 워커가 갖춰야 하는 능력. 빈 리스트 = 아무나.
    # `_KNOWN_CAPABILITIES` 밖의 값은 등록 자체를 거부한다(오타 → 영구 기아 방지).
    requires: list = []


class ClaimReq(BaseModel):
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    # A push dispatch must not claim another work from the same project.
    # Empty retains the legacy project-wide pull contract.
    work_id: str = ""
    worker_id: str
    # Plan v5 C.3 — 워커가 상용 모델 검증 자격(verifier_model 설정됨)을 신고. True 면 claim 이
    # verify job(submitted && author≠me && push)도 후보에 넣음. 빈값 워커는 write 전용.
    verify_capable: bool = False
    # PLAN §5.2-C — 워커가 신고하는 보유 능력. **미신고(기본 빈값) = 능력 없음**이므로
    # `requires` 가 붙은 task 는 집지 못한다. 구 워커는 지금과 똑같이 동작한다(하위호환).
    capabilities: list = []
    # [중요] #204 — 유형 필터. requires 는 "이 태스크에 필요한 능력"이지 "이 워커가 다룰 줄
    #    아는 유형"이 아니다: ue5 능력을 신고한 빌드 claimer 가 requires 빈 infer 태스크를
    #    집어가면 Flow Y 파이프라인의 일감을 훔친다. None = 전 유형(하위호환, 기존 호출자).
    types: Optional[list] = None


class HeartbeatReq(BaseModel):
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    worker_id: str
    # 워커의 「지금 하는 일」 한 줄 (#220 ③) — /cluster 실시간 층이 보여 준다.
    # 로그 파일이 아니라 상태 표시다: 마지막 줄만 남고, 길이는 서버가 자른다.
    note: str = ""


class SubmitReq(BaseModel):
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    branch: str
    head_commit: str
    self_check: dict
    escalation_questions: list = []
    metrics: dict = {}
    epoch: Optional[int] = None   # Plan v5 C.2 — fencing: 배정 시 받은 epoch. stale 면 거부. (구 워커는 None)
    # [중요] `#318` — **고지자 신원.** 태스크의 `worker_id` 와 대조한다. 없으면 거부(미확인은
    #    통과가 아니다). 큐를 두드리는 주체가 전부 마스터 코드라 하위호환 예외를 안 둔다.
    worker_id: str = ""


class SubmitFailReq(BaseModel):
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    reason: str
    detail: str = ""
    # [중요] `#318` — 실패 경로에도 **같은 두 게이트**를 건다. 종전에는 epoch 조차 없어서
    #    회수당한 zombie 가 **살아 있는 작업을 죽일 수 있었다.**
    epoch: Optional[int] = None
    worker_id: str = ""
    # 🔴 **상한 있는 재시도** (`#388`) — 층1 이 막았지만 **고칠 수 있는** 실패다.
    #    `result="revise"` 면 terminal `failed` 대신 `needs_revision` 으로 보낸다.
    #    [중요] 판정은 호출자가 한다 (`work/revise.classify` — 원전 `_classify_verify_issues`).
    #    큐는 **분류하지 않고 받은 값을 집행**한다 — 원전 verify 경로와 같은 역할 분담이다.
    result: str = ""
    # 피드백 주석이 박힌 새 커밋 — 재시도는 여기서 출발한다 (원전 `new_base_commit` 과 같다).
    new_base_commit: str = ""
    # 🔴 `#821` (사용자 결정 2026-10-13) — **마스터 검증 인프라가 판정을 못 낸** 조각이다
    #    (층2 `layer2_failure` · `workmodel.VERIFICATION`). 상태는 `failed` 그대로 두고 표지만
    #    단다: 즉시 통보(`#780`)를 내지 않고, 라운드를 `rejected` 로 만들지 않으며, 라운드
    #    공지가 자기 절에 따로 적는다. 옛 호출자는 안 보내므로 False 다.
    infra_undecided: bool = False


class VerifyReq(BaseModel):
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    passed: bool = True   # 하위 호환 (result 우선)
    feedback: str = ""
    result: str = ""       # "pass" | "revise" | "reject" | "superseded"
    new_base_commit: str = ""  # revise: worker 브랜치에 feedback 박은 새 HEAD
    # Plan v5 C.3 — 검증 워커가 verdict 제출 시 자기 verify lease epoch 동봉. 재배정으로
    # epoch 가 올라간 뒤 들어온 zombie 검증자의 verdict 거부(notify 게이트 fencing). 구 경로(서버
    # verify-loop)는 None — fencing skip(하위호환).
    verify_epoch: Optional[int] = None


class CancelReq(BaseModel):
    """태스크 종결 — **취소**와 **할 일 없음**을 가른다 (`#332` · 사용자 결정 2026-09-04).

    [중요] `no_work=True` 는 *"골조에 `[PSEUDO]` 가 0개다 = 이미 완성된 파일이라 채울 본문이
    없다"* 는 뜻이고 **실패도 취소도 아니다.** 둘을 `cancelled` 하나로 뭉뚱그리면 공지에서
    실패로 읽힌다 — 어제 사용자가 「눈속임」이라 부른 것이 공지 본문이 사실과 다른 말을 한
    경우였다. 분모(`total`)에는 **그대로 남는다**: 요청자가 「4조각 중 2는 골조가 이미
    완성본이었다」를 봐야 다음 라운드 골조가 달라진다.

    [중요] `requester_handoff=True` 는 *"요청자(`.33`)가 ⑦ 통합에서 이 조각을 손으로 맡는다"*
    (`#757` · 사용자 결정 2026-10-09 ①). 실패도 `no_work` 도 아니다 — 채울 본문은 **남아 있고**
    사람이 채운다. 그래서 라운드를 `cancelled` 로 만들지 않고(전진·다음 라운드가 막힌다),
    공지는 「일부 미완성」으로 남는다. 분모(`total`)는 그대로다. `no_work` 와 동시에 켜면 거절한다.
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — cancel 은 `STAMP` 라
    #    큐가 등재 때 찍은 값으로 풀고 태그는 대조만 한다.
    project: str = ""
    reason: str = ""
    no_work: bool = False
    requester_handoff: bool = False


class AdminResetReq(BaseModel):
    purge: bool = False
    cleanup_branches: bool = False


class WorkerPollReq(BaseModel):
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    worker_id: str


class DirectiveReq(BaseModel):
    directive: str


class RedmineNoteReq(BaseModel):
    """[중요] **마스터 경유 Redmine 갱신** (중 2.1 `#135`, 사용자 결정 2026-08-16).

    요청자 `.33` 의 `/review-work` 는 코멘트 **본문만** 만든다 — 우리 Redmine API 키는
    저장소에도 `~/.config` 에도 없고 마스터의 컨테이너 DB 에만 있기 때문이다(§10.1).
    [주의] 키를 `.33` 에 복사하는 대신 이 자리를 뒀다. 이 엔드포인트는 다른 것들과 같이
    **bearer 토큰이 필수**다(fail-closed).
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    issue_id: int
    notes: str = ""
    status_name: str = ""      # 빈 문자열이면 상태를 안 바꾼다 (반려의 기본값)
    done_ratio: Optional[int] = None
    work_id: str = ""          # 감사 로그용 (선택)
    # [중요] 사후 스탬프 (`#303`) — 이미 만들어진 일감에 마일스톤·부모를 붙인다.
    #    [주의] 버전은 프로젝트에 속하므로 위 `project` 태그가 그 조회 대상을 정한다.
    fixed_version: str = ""
    parent_issue_id: Optional[int] = None
    # 기존 일감의 우선순위·제목·본문 (`#752`). 비우면 안 바꾼다 — 기존 호출자는 그대로다.
    #    [주의] `description` 은 본문 **전체 교체**다. `notes` 가 비어도 이것들만으로 갱신된다.
    priority_name: str = ""
    subject: str = ""
    description: str = ""
    # 부모 해제 (`#754`). `parent_issue_id` 의 None·0 은 「안 줌」이라 해제를 겸하지 않는다.
    clear_parent: bool = False


class RedmineIssueReq(BaseModel):
    """이슈 생성 대행 (#226 — 원전 `redmine_tracker.create_issue`·`create_review_issue`).

    [중요] **레드마인 프로젝트를 직접 받지 않는다** — 아래 `project` **태그**(`#257`)가 정하고,
    그 태그 → 레드마인 식별자 변환은 `<트윈>/config.yaml` 의 `redmine.project` 가 한다(`#293`).
    [주의] 종전 서술은 *"`ModularStage` 하나이고 새 프로젝트를 만들지 않는 것이 규칙"* 이었다.
    사용자가 정한 것은 「**AX 인프라 이슈**를 게임 프로젝트와 분리하지 않는다」(2026-08-09)이고
    「레드마인 프로젝트는 하나다」가 아니었다 — 게임 프로젝트가 늘면 그 일감의 자리도 늘어난다.
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    subject: str
    description: str = ""
    tracker_name: str = ""     # 비우면 Redmine 기본 트래커
    priority_name: str = ""
    # [중요] 등재를 완결시키는 둘 (`#303`). 안 주면 무버전·부모 없음으로 떨어진다 —
    #    그 상태가 실제로 13건 쌓였다. 이름 해석 실패는 응답의 `skipped` 에 사유가 온다.
    fixed_version: str = ""            # 마일스톤 이름. 부분 일치 허용 (`마일스톤 6`)
    parent_issue_id: Optional[int] = None


class RedmineWikiReq(BaseModel):
    project: StrictStr = ""
    title: StrictStr
    text: StrictStr
    mode: StrictStr = "append"
    version: Optional[StrictInt] = None
    comments: StrictStr = ""


class RedmineVersionReq(BaseModel):
    """마일스톤(버전) 생성 대행 (`#652`).

    🔴 [중요] **`.33` 에 이 경로가 없어서 마일스톤 관리가 통째로 멈춰 있었다** (사용자 지적
    2026-09-20). 요청자는 이슈를 만들고 마일스톤을 **붙일** 수는 있었는데(`fixed_version`,
    `#303`) **만들** 수가 없었다 — 레드마인 키는 마스터에만 있으니 웹 UI 를 사람이 여는 것이
    유일한 길이었고, 그래서 `ns` 는 이슈 24건 전부가 무버전이었다(실측).

    [중요] **레드마인 프로젝트를 직접 받지 않는다** — 아래 `project` **태그**(`#257`)가 정하고,
    변환은 `<트윈>/config.yaml` 의 `redmine.project` 가 한다(`#293`). 이슈 생성과 같은 규칙이다:
    폴백하면 **남의 프로젝트에 마일스톤을 만든다.**
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    name: str
    due_date: str = ""         # `YYYY-MM-DD` 또는 빈 값. 형식 오류는 서버가 먼저 말한다
    description: str = ""
    # [주의] 기본은 `open` 이다 — 만들자마자 잠그는 일은 없다. 우리 규약에서 마일스톤을
    #    닫는 것은 사람의 결정이고, 그 자리는 웹 UI 다(생성만 여는 이유: `#652`).
    status: str = "open"


class RedmineVersionPatchReq(BaseModel):
    """마일스톤(버전) **수정** 대행 (`#652` 후속, 사용자 요청 2026-09-20).

    [중요] **대상은 `name` 으로 고르고 정확 일치다** — id 를 쓰지 않는 이유는 요청자가
    보는 것이 `redmine_meta` 의 **이름 목록**이기 때문이고, 부분 일치를 안 쓰는 이유는
    이름을 바꾸는 자리라서다(「마일스톤 1」을 고치려다 「마일스톤 10」을 고친다).

    [주의] `description`·`due_date` 는 **`None` 이면 안 바꾸고 `""` 이면 비운다.** 그래서
    `Optional[str]` 이고 기본이 `None` 이다 — 빈 문자열을 「안 바꿈」으로 접으면 지울
    방법이 없어진다.
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    name: str                          # 지금 이름 (정확 일치)
    new_name: str = ""                 # 빈 값이면 이름은 안 바꾼다
    description: Optional[str] = None
    due_date: Optional[str] = None
    # [주의] 기본은 안 바꿈이다 — 잠그기·닫기는 사람의 결정이라 명시해야만 움직인다
    status: str = ""


class RedmineVersionDeleteReq(BaseModel):
    """마일스톤(버전) **삭제** 대행 (`#652` 후속, 사용자 요청 2026-09-20).

    🔴 [중요] **`confirm` 기본은 False 다** — 안 주면 무엇이 지워질지만 돌려준다.
    `finalize_work`·`advance_work` 와 같은 관례다: 승인 발화가 곧 트리거이고, 버전에는
    변경 이력이 없어 지우고 나면 무엇이었는지 남는 곳이 로그뿐이다.
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    name: str                          # 지울 마일스톤 이름 (정확 일치)
    confirm: bool = False


class RedmineLinkCommitReq(BaseModel):
    """커밋 해시 연결 (#226 — 원전과 같은 노트 문구 형식을 서버가 만든다)."""
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    issue_id: int
    commit_hash: str
    message: str = ""


class WriterSignalReq(BaseModel):
    """code-writer 신호 (#206) — 원전 `log_writer_signal` 인자 그대로.

    신호 파일(`recipes/_signals.jsonl`)은 마스터의 트윈 디렉토리에 있으므로 요청자(`.33`)는
    본문만 만들고 이 자리를 부른다 — `redmine/note` 와 같은 마스터 대행 구조다.
    [중요] 저장하는 것은 코드가 아니라 **작업 과정**이다 (intent·검색·읽은/고친 파일·피드백·
    거절·에러 복구). 서술 속 코드 식별자는 [대괄호]로 감싼다 (원전 규약).
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    intent: str
    queries: list = []
    files_read: list = []
    files_modified: list = []          # [{"path": ..., "summary": ...}]
    iterations: int = 1
    feedback_notes: str = ""
    rejected_approaches: list = []     # [{"approach": ..., "reason": ...}]
    error_recoveries: list = []        # [{"error": 증상, "fix": 해결}]
    session_id: str = ""
    work_id: str = ""


class HistoryReq(BaseModel):
    """작업 기록 (#207) — 원전 α′ frontmatter 규약의 요청자 자리.

    비자명한 의사결정·아키텍처 변경 직후 요청자(`.33`) 세션이 부른다 (trivial 은 안 쓴다 —
    원전 규약 그대로). history 파일은 마스터의 트윈 디렉토리에 있으므로 마스터가 대행한다.
    파이프라인 종결 기록은 큐가 자동으로 남기므로 이 자리를 지나지 않는다.
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    title: str
    decision_type: str = "feature"     # 원전 enum + feature (history_gen.DECISION_TYPES)
    body: str = ""                     # 본문 구조는 자유 — frontmatter 만 의무 (원전 규약)
    work_id: str = ""
    session_id: str = ""
    affected_classes: list = []        # CamelCase 식별자만
    affected_domains: list = []
    supersedes: str = ""               # 이전 결정을 뒤집을 때만 (drift 추적용)
    alternatives_considered: list = [] # 검토했으나 채택 안 한 옵션 (negative knowledge)
    tags: list = []
    user_quote: str = ""               # 사용자 직접 발화 1~3줄 — WHY 신호, 본문보다 강함
    # 🔴 `#979` — 어느 일감을 진행하며 남긴 결정인가. 0 이면 그 프로젝트의 진행 중 일감 잠금에서 관측한다
    #    (원문 숫자로 추정하지 않는다). 연결되면 그 시점 제목·작업중 태스크·「문제·맥락」을 함께 남긴다.
    issue_id: int = 0


class UsageTokens(BaseModel):
    """`UsageReq.usage` — `usage.normalize` 가 읽는 안쪽 키 그대로 (`meta_from_usage` 의 모양).

    [주의] 모르는 값은 **보내지 않는다**(None) — 0 으로 접으면 「안 썼다」가 된다(`usage.py` 규약).
    """
    model_config = ConfigDict(extra="forbid")
    input_tokens: Optional[int] = Field(None, ge=0, strict=True)
    output_tokens: Optional[int] = Field(None, ge=0, strict=True)
    cache_read_input_tokens: Optional[int] = Field(None, ge=0, strict=True)
    cache_creation_input_tokens: Optional[int] = Field(None, ge=0, strict=True)
    reasoning_output_tokens: Optional[int] = Field(None, ge=0, strict=True)
    total_tokens: Optional[int] = Field(None, ge=0, strict=True)


class UsageReq(BaseModel):
    """사용량 한 줄 대행 (`#763`) — 요청자(`.33`) 의 `ax-gemini` 실행이 마스터 트윈 `usage_log.jsonl` 에 남긴다.

    `usage_log` 는 마스터의 트윈 디렉토리에 있으므로 마스터가 대행한다(`history`·`signals` 와 같은 구조).
    서버는 이 값을 `usage.record` 에 그대로 넘긴다 — 레코드 모양은 마스터 로컬 기록과 같다.
    [중요] **모르는 키는 거절한다**(`extra="forbid"`) — 자유 dict 를 받으면 기록 모양이 발신자마다 갈린다.
    [주의] `source` 는 비울 수 없다 — 대시보드가 이 값으로 출처를 가른다. 값 목록은 두지 않는다
    (지금 발신자는 `ax-gemini` 하나뿐이고, 모양 검사로 충분하다).
    """
    model_config = ConfigDict(extra="forbid")
    project: str = ""                  # 태그 (#257) — work_id 가 없으면 마운트와 대조한다
    source: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    lane: str = Field("", max_length=32)
    worker: str = Field("", max_length=128)   # 실행한 기계 — `.ax/config.json` this_host.host
    work_id: str = Field("", max_length=128)
    task_id: str = Field("", max_length=128)
    mode: str = Field("", max_length=32)
    rc: int = Field(0, strict=True)
    seconds: float = Field(0.0, ge=0, le=7 * 86400)
    model: str = Field("", max_length=128)
    note: str = Field("", max_length=2000)
    session_id: str = Field("", max_length=128)
    usage: Optional[UsageTokens] = None
    total_cost_usd: Optional[float] = Field(None, ge=0)   # 없으면 비용 미상(cost_known=False)


class AliasReq(BaseModel):
    """[중요] **별칭 등록 대행** (2026-08-20) — 원전 `add_object_alias` 의 자리.

    별칭은 온톨로지 yaml(없는 클래스는 폴백 저장소)에 쓰이고 그 파일은 **마스터에만** 있다.
    [중요] 범용어 가드(#213: 4자 미만 · 정확 구 DF 2.5% 초과 거부)는 `thesaurus.register`
    **안**에 있어서 이 경로도 그것을 탄다 — 가드를 우회하는 두 번째 입구를 만들지 않는 것이
    이 자리를 8103 이 아니라 여기(토큰 잠김 큐)에 둔 이유다. 8103 의 `/api/v1/*` 는
    **무인증 공개**다(실측 2026-08-20: 토큰 없이 200) — 쓰기가 갈 자리가 아니다.
    """
    class_name: str
    term: str
    project: str = ""          # 비면 활성. 요청자 config 는 project 를 알므로 보통 채워 보낸다


class NotAClassReq(BaseModel):
    """`그건 클래스가 아니다` 를 기억한다 — 원전 `mark_not_a_class` 의 자리.

    [중요] 별칭 등록과 **같은 대화의 반쪽**이다. 기록하지 않으면 `[완료]` 같은 상태어를
    매번 다시 묻게 되고, 그러면 사람이 이 기능을 꺼 버린다(원전이 그렇게 기록해 뒀다).
    """
    term: str
    project: str = ""


class HealthReviewPayload(BaseModel):
    """H 번호의 코드 검토 결과와 검토에 사용한 리비전."""

    revision: str
    verdict: str
    severity: str | None = None
    impact: str
    side_effects: str
    evidence: list[str]


class FixStatusReq(BaseModel):
    """R·P·H 번호에 사람의 결정 또는 H 번호 검토 결과를 기록한다."""
    project: str = ""
    state: str                 # open · accepted · dismissed · stale · applied · failed
    note: str = ""
    by: str = ""
    branch: str = ""           # 적용했으면 `fix/R12`
    commit: str = ""
    note_issue: StrictInt | None = None   # `#1269` 원 일감이 없는 리뷰 항목을 닫을 때 코멘트 받을 일감
    review: HealthReviewPayload | None = None


class FixStructureReq(BaseModel):
    """`#1259` — push 되지 않은 수정 본문의 구조 증감(LLM 0). 읽기 계산이며 트윈에 쓰지 않는다.

    `files` 는 저장소 상대 경로 → 새 본문, 지운 파일은 `null` 이다. `base` 는 갈래점 커밋이다.
    """
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    base: str
    files: dict[str, str | None]


class FixCandidatesDismissReq(BaseModel):
    """기각 후보 일괄 기각 (`#967`) — 사람이 표에서 고른 번호만 온다.

    [중요] 서버가 항목마다 **지금** 후보 목록과 대조한다 — open 인 `candidate` 이고 stale 이 아닌 것만
    기각하고, 사유는 후보 수집의 판정 사유를 그대로 쓴다. 요청은 사유를 싣지 않는다.
    """
    project: str = ""
    items: list[str]
    by: str = ""


class FixReviewTicketsReq(BaseModel):
    """고른 R 항목 → 리뷰 문서당 Redmine 일감 하나 (`#1177`). 기본은 미리보기다.

    [중요] `confirm` 은 형 변환 없이 받는다 — JSON 불리언 `true` 만 쓰기이고 `"true"`·`1` 은
    미리보기다(코어 `create_review_tickets` 가 `is True` 로 판정한다). 모르는 키는 422 다.
    `#1183` — `milestone` 은 생성 때 필수다(코어가 열린 버전인지 대조해 아니면 쓰기 0 거절).
    """
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    items: list[str]
    confirm: object = False
    by: str = ""
    milestone: str = ""
    subject: str = ""      # #1268 — 여러 리뷰 문서를 이 제목의 일감 하나로 묶는다
    issue: int = 0         # #1268 — 새 일감 없이 이 일감에 연결만 한다


class AntiPatternNotifyReq(BaseModel):
    """리더가 머지한 새 안티패턴 엔트리 알림.

    finalize_work_impl 가 머지 commit 의 .claude/recipes/_distribute_failures.md 변경을 감지하면
    호출. 서버는 audit log 에 한 줄 기록 — 이후 audit 추적 용도.
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    work_id: str
    repo: str = ""
    commit_sha: str = ""
    titles: list = []     # 새로 추가된 엔트리 헤더 목록 (## 제목)
    summary: str = ""     # 한 줄 요약 (선택)


class WorkPatchReq(BaseModel):
    """work 메타 부분 갱신. Phase 2 — finalize_work / auto_cleanup 가 사용.

    - merge_status: 워커 완료 후 ready_for_review (auto_cleanup), 리더 머지 후 merged (finalize_work)
    - redmine_issue_id: ready_for_review 시 자동 생성된 Redmine 이슈 번호
    - review_decision: 리더 결정 메타 (decided_at/decided_by/result/notes)
    필드는 모두 Optional — 명시된 키만 patch.
    """
    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다 — 정책은
    #    `tagging.POLICY` 가 라우트별로 선언한다(MOUNT 는 거부, STAMP 는 대조).
    project: str = ""
    merge_status: Optional[str] = None
    redmine_issue_id: Optional[int] = None
    # [중요] `#319` — 작업 브랜치 `task/<work_id>/base`. work_id 발급 뒤에만 만들 수 있어
    #    생성 POST 가 아니라 이 patch 로 들어온다.
    target_branch: Optional[str] = None
    review_decision: Optional[dict] = None
    # [DOC] #392 ②: 진행 중 work 의 지휘자 스탬프 변경 (lane · claude · codex). None 이면 안 바꾼다.
    #       검증·거절은 `logic_persist.update_work_meta` 가 한다 — 여기서는 받기만 한다.
    worker_mode: Optional[str] = None
    dispatch_note: Optional[str] = None      # 파견 사유. 지금은 티켓 작업(`#1381`)만 저장한다


class HistorySearchReq(BaseModel):
    """작업 기록 검색 (`#306`). [중요] **질의를 본문으로 받는다** — `recipes/search` 와 같은
    이유다(URL 에 한글을 넣으면 저널이 못 읽는 문자열이 되고 손 curl 이 깨진다).

    [주의] 필터는 **AND** 다. 빈 축은 조건이 아니다.
    """

    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다.
    project: str = ""
    query: str = ""                    # 자유 질의 — 제목·요지·태그·클래스를 훑는다
    decision_type: str = ""            # architecture | policy | … (8종)
    classes: list = []                 # prefix 관용 매칭 (UManager_X ↔ Manager_X)
    tags: list = []
    supersedes_only: bool = False      # 뒤집힌 결정만 — drift 를 쫓는 축
    issue_id: int = 0                  # `#979` — 그 일감을 진행하며 남긴 기록만 (0 = 조건 아님)
    limit: int = 10
    excerpt_chars: int = 500


class RecipeSearchReq(BaseModel):
    """레시피 검색 (`#267`). [중요] **질의를 본문으로 받는다 — URL 에 한글을 넣지 않는다**
    (사용자 지적 2026-08-23). 이 저장소 관례가 이미 본문이다(`search/combined`)."""

    # [중요] 어느 프로젝트의 요청인가 (#257). 비면 마운트로 해석한다.
    project: str = ""
    query: str
    n: int = 3
