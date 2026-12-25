"""프로젝트·작업장 등록과 분산 작업 등재 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json
from pathlib import Path

from ...context_search.paths import resolve
# [DOC] #734: `get_code` 도구와 `generate.dispatch` import 는 요청자가 골조에서 걷었다(사용자 결정 2026-10-05 ①).
from ...work.register import RegisterError, TaskSpec, answered, improve_work, register_work
from ..config import ConfigError, Registry, projects_root
from ..logic import list_projects, list_workshops, register_project, remove_workshop, set_active, set_workshop
from ..workshop_check import check_project_workshops
from .app import _fail, mcp


@mcp.tool()
def register_project_tool(
    name: str,
    project_id: str,
    bare_path: str = "",
    clone_url: str = "",
    branch: str = "main",
    engine: str = "",
) -> str:
    """디지털 트윈을 생성할 프로젝트를 등록한다.

    설정 파일(config.yaml) 생성부터 시작해 디렉토리·루트 목록·gitignore·원본 잠금까지
    한 번에 처리한다. 소스 클론과 최초 색인은 포함하지 않는다.

    name: 디렉토리명이 된다(예: ModularStage).
    project_id: Gitea 저장소 식별자 '<owner>/<repo>'. 별칭을 지어내지 말 것 —
                훅 이벤트가 이 값으로 온다.
    """
    try:
        return json.dumps(
            register_project(
                name, project_id, bare_path=bare_path, clone_url=clone_url,
                branch=branch, engine=engine,
            ),
            ensure_ascii=False,
        )
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def set_active_tool(name: str, force: bool = False, align: bool = True) -> str:
    """가리키는 프로젝트를 바꾼다. 디렉토리는 전부 남고 마운트 대상만 바뀐다.

    [중요] 큐에 미종결 work 가 있으면 거부한다 (#210) — 그 work 의 기록·신호가 다른
    프로젝트 트윈에 착지하는 것을 막는 가드다. force=True 는 사람이 감수한다는 뜻.

    [중요] **전환이 동기화 지점이다** (`#266`, 사용자 2026-08-22: *"마운트 대상을 바꿀때 체크
    한번 해서 맞추면 되는거잖아"*). 마운트가 실제로 바뀌면 그 프로젝트의 등재된 기계들이
    마스터와 같은 버전인지 보고 결과를 `sync` 로 낸다 — 미마운트 프로젝트는 순회하지 않는다.
    기본(`align=True`)은 뒤처진 기계에 **재배달까지** 하고 같은 버전은 건너뛴다 (`#655`,
    사용자 2026-10-06 — `master.client update` 가 마운트만 돌기 때문). 보고만 받으려면 align=False.

    응답에 `client_tag` 가 있으면(`#1494`) 마스터 로컬 ax-client 설정이 새 마운트와 다르다 — `mount`·`local` 을
    보이고, 사용자 승인 뒤 `fix` 명령으로 맞춘다. `error` 면 확인하지 못한 것이다.
    """
    try:
        return json.dumps(set_active(name, force=force, align=align), ensure_ascii=False)
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def list_projects_tool() -> str:
    """등록된 프로젝트와 각각의 갱신 워터마크, 지금 가리키는 것을 돌려준다."""
    try:
        return json.dumps(list_projects(), ensure_ascii=False)
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def set_workshop_tool(
    name: str,
    host: str,
    driven: str = "interactive",
    path: str = "",
    user: str = "",
    role: str = "worker",
    note: str = "",
    dispatch: str = "",
) -> str:
    """작업장 한 대의 UE5 체크아웃 위치를 등록·갱신한다 (PLAN §5.5.4).

    마스터는 이 경로를 **읽지도 쓰지도 않는다** — 어디로 작업을 보낼지 정하는
    라우팅 정보다.

    host:   작업장 IP 또는 호스트명 (예: 192.168.0.2).
    driven: 'ssh' = 마스터가 밀어넣을 수 있다 / 'interactive' = 사람이 앉아서 한다.
            'ssh' 를 고르면 path 와 user 가 반드시 있어야 한다.
    path:   그 머신의 프로젝트 경로. 윈도우는 역슬래시 그대로 (예: E:\\trunk\\ModularStage).
    role:   'worker' = 큐에서 태스크를 집는다 / 'requester' = 등재·검증만 하고 **파견되지
            않는다**(`.33` 이 그렇다). [중요] 이 인자가 **없어서** 요청자를 이 표면으로는
            등재할 수 없었다(실측 2026-08-23: `logic.set_workshop` 엔 있는데 도구가 안 열어
            뒀다). 역할을 못 정하면 사람의 기계에 작업이 파견된다 — 기본값에 기대면 안 된다.
    dispatch: 지금 파견해도 되나 — `''`(미지정, **role 에서 유도**) / `'always'` / `'never'`.
            [중요] **좁히기 전용**이다 (`#321`): 워커를 점검·자원 부족으로 **잠시 뺄** 때 쓰고,
            요청자를 켜는 데는 쓸 수 없다(`role != worker` 에 `always` 를 적으면 거부된다).
            `role` 은 **자격**, `dispatch` 는 **가용성**이다.
            [주의] 손으로 YAML 을 고치지 말 것 — 이 도구가 유일한 쓰기 표면이다.
    """
    try:
        return json.dumps(
            set_workshop(name, host, driven=driven, path=path, user=user,
                         role=role, note=note, dispatch=dispatch),
            ensure_ascii=False,
        )
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def remove_workshop_tool(name: str, host: str) -> str:
    """워크숍 등록을 해제한다. 원격 디렉토리는 건드리지 않는다."""
    try:
        return json.dumps(remove_workshop(name, host), ensure_ascii=False)
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def list_workshops_tool(name: str = "") -> str:
    """이 프로젝트를 체크아웃해 둔 작업장들을 돌려준다.

    name 을 비우면 지금 가리키는 프로젝트를 본다. `drivable_hosts` 는 마스터가
    SSH 로 작업을 밀어넣을 수 있는 머신 목록이다.
    """
    try:
        return json.dumps(list_workshops(name), ensure_ascii=False)
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def project_profile_tool(name: str = "") -> str:
    """이 프로젝트의 **프로필**과 아직 안 채워진 칸, 그리고 **사람에게 물을 문장**을 돌려준다.

    🔴 [중요] **여기 나오는 질문은 사람에게 그대로 묻는다.** 모델이 소스를 보고 추론해 답을
    만들어 적립하지 않는다 — 골조 `questions` 와 같은 규약이다(*"모델의 제안을 답으로
    적립하지 않는다"*). 초안을 **보여 주는 것**은 되지만, 저장되는 문장은 사람이 확정한 것이다.

    [중요] 응답의 `measured` 는 **소스 트리 실측**이다(EngineAssociation · 모듈 · 확장자 분포).
    질문할 때 근거로 보여 주라고 싣는 것이고 **저장되지 않는다** — 측정을 결정 자리에 적립하면
    `#294` 가 치른 값을 다시 치른다(*"규약은 결정이지 측정이 아니다"*).

    `blockers` 가 비어 있지 않으면 그 프로젝트는 **분산 작업 등재가 거절된다**.
    """
    from .. import profile as PF

    try:
        n = (name or "").strip() or Registry.load().active
        return json.dumps({"project": n, "profile": PF.load(n),
                           "missing": PF.missing(n), "blockers": PF.blockers(n),
                           "measured": PF.measure(n), "questions": PF.questions(n),
                           "path": str(PF.profile_path(n))}, ensure_ascii=False)
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def set_project_profile_tool(name: str = "", kind: str = "", engine_decided: bool | None = None,
                             engine: str = "", engine_version: str = "",
                             language: str = "", purpose: str = "",
                             genre: str = "", overview: str = "",
                             notes: str = "", work_exts: list[str] | None = None,
                             test_start_dir: str = "", test_pattern: str = "") -> str:
    """사람이 답한 프로필을 적립한다. **부분 저장을 허용**하고, 미완은 미완이라고 계속 말한다.

    🔴 [중요] **사람이 말한 문장만 싣는다.** 이 도구를 모델의 추론으로 채우면 이 단계가
    존재하는 이유가 사라진다 — 2026-09-20 에 지휘자가 남의 프로젝트 설명을 NS 의 사실로
    읽은 것이 그 값이다(`#649`).

    `kind` 는 unreal / index_only / code 중 하나다(`#693`·`#695`) — index_only 는 색인·검색까지만
    받고 분산 작업은 거절된다. code 는 UE 가 아닌 소스에 분산 작업을 받고, 받는 확장자를
    `work_exts` 로 적는다(지금은 `.py` 만). 엔진 세 칸은 unreal 일 때만 필수다.
    `purpose` 는 game / tool / rnd / demo 중 하나이고, `game` 이면 `genre` 도 필수다.
    `overview` 는 **왜 존재하는가**를 한 문단으로 적는다 (핵심 시스템·설계 의도).
    """
    from .. import profile as PF

    try:
        n = (name or "").strip() or Registry.load().active
        fields = {k: v for k, v in (
            ("kind", kind), ("engine_decided", engine_decided), ("engine", engine),
            ("engine_version", engine_version), ("language", language),
            ("purpose", purpose), ("genre", genre), ("overview", overview),
            ("notes", notes), ("work_exts", work_exts),
            ("test_start_dir", test_start_dir), ("test_pattern", test_pattern)) if v not in ("", None)}
        if not fields:
            return json.dumps({"ok": False, "error": "적립할 값이 없다 — 사람의 답을 실어라",
                               "questions": PF.questions(n)}, ensure_ascii=False)
        return json.dumps(PF.save(n, **fields), ensure_ascii=False)
    except (ValueError, ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def check_workshops_clean_tool(name: str = "") -> str:
    """작업을 보내기 전에 워크숍 체크아웃이 안전한지 확인한다 (PLAN §5.5.4-⑥-1).

    자동화는 브랜치를 바꾸고 리셋한다 — 사람이 커밋하지 않은 작업이 있으면 날아간다.
    **추적 파일에 변경이 있으면 차단**하고, **미추적(`??`)은 통과**시킨다
    (checkout/reset 이 지우지 않기 때문).

    [중요] 검사하지 못하면(SSH 실패·타임아웃·저장소 아님) **통과가 아니라 차단**이다.
    [중요] 이 도구는 판정만 한다. 정리하지 않으며, `git clean` 은 절대 부르면 안 된다.

    `dispatchable` 이 지금 작업을 보내도 되는 호스트 목록이다.
    name 을 비우면 지금 가리키는 프로젝트를 본다.
    """
    try:
        return json.dumps(check_project_workshops(name), ensure_ascii=False)
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def check_registry_tool() -> str:
    """3자 일치 검사 — 루트 목록 ↔ 디렉토리 ↔ 각 config.yaml 의 name."""
    try:
        reg = Registry.load()
        problems = reg.check()
        return json.dumps(
            {"ok": not problems, "active": reg.active, "problems": problems},
            ensure_ascii=False,
        )
    except (ConfigError, OSError) as e:
        return _fail(e)


@mcp.tool()
def register_work_tool(
    title: str,
    target_repo: str,
    specs_json: str,
    original_request: str = "",
    target_branch: str = "",
    project: str = "",
    prefill: bool | None = None,
    parent_issue: int = 0,
    draft: str = "",
    prompt_id: str = "",
) -> str:
    """일감을 큐에 등록하고 태스크마다 컨텍스트 매니페스트를 1회 수집한다.

    [중요] **저장소를 만지지 않는다.** 브랜치 생성·골조 커밋은 작업장(파일 소유자) 몫이다.
    골조는 텍스트로 실려 가고, 작업장이 그것을 파일로 쓴다 (§4.7).

    Args:
        title: 일감 제목
        target_repo: 대상 저장소 (작업장이 체크아웃해 쓸 것)
        specs_json: 태스크 명세 JSON 배열. **이미 클래스 단위로 쪼개진 것**을 넣는다(§4.5).
            각 항목: `{"stem": 필수, "classes": [...], "contracts": "동결 인터페이스",
            "skeleton": "골조 텍스트", "target_file": "", "header_file": "",
            "depends_on": [], "requires": ["ue5"], "priority": 0}`
            `"items"` 를 모든 조각에 주면 Redmine 티켓으로 나간다(`#1381`. 요청자가 정해진 프로젝트만):
            부모 일감과 분산작업 브랜치는 `draft` 로 확정할 때, 태스크마다 하위 티켓은 파견 직전에 생긴다. 골조는 올리지 않는다.
            `depends_on`(먼저 끝낼 조각의 stem)으로 이어졌거나 같은 파일을 맡은 조각은 한 태스크로 묶이고 그 순서로
            처리한다(`#1387`) — 새로 만들 클래스의 관계는 코드가 찾지 못하니 반드시 적는다. 기존 파일이 이어져 있는데
            관계가 없으면 등록을 멈춘다. 따로 해도 되면 `"separate": ["상대 stem"]` 을 적는다. 묶을 때 항목 번호를
            다시 매길 수 있으니 글에서 다른 항목을 번호로 가리키지 않는다. 항목은 `{"id": "A1",
            "type": "신규|수정|제거", "kind": "함수|클래스|구간", "files": [조각의 파일], "target": "이름이나 선언",
            "todo": "할 일", "code": "선언과 최소 본문(선택)"}`. **할 일에는 만족해야 할 결과와 다른 조각과 맞출
            약속을 적고, 푸는 방법은 워커에 맡긴다.** 티켓의 지킬 것은 `contracts`, 배경은 `instruction` 이다.
        original_request: 사용자 원문 (비우면 title)
        target_branch: 통합 대상 브랜치
        project: 비우면 지금 마운트된 프로젝트
        prefill: 0단계를 쓸지(`#1396`). 0단계는 클래스와 서로 부르는 함수의 선언만 만들고 안쪽은 비운다. 작업할 클래스가
            둘 이상이면 사용자에게 물어 true 나 false 를 적는다. 비우면 등록을 멈춘다. 만들거나 고치는 클래스는
            조각의 `classes` 에 모두 적는다.
        parent_issue: 부모로 쓸 일감 번호. 인터뷰한 Root 일감을 적는다. 0단계에는 꼭 필요하고, 비우면 부모를 새로 만든다.
        draft: 사용자가 확정한 초안의 값. `items` 가 있는 등록은 이 칸 없이 먼저 불러 초안(`tickets`)을 받고, 사용자가
            확정하면 같은 내용에 이 값을 더해 다시 부른다(`#1443`). 내용이 달라졌으면 거절한다.
        prompt_id: 지금 턴의 입력 번호. `items` 가 있으면 두 번 다 적는다(`#1479`). 확정은 초안을 보인 뒤 같은 창에서
            받은 말로만 되고, 그 원문을 입력 기록에서 읽어 Root 티켓에 남긴다.
    """
    try:
        raw = json.loads(specs_json)
        if not isinstance(raw, list):
            raise RegisterError("specs_json 은 배열이어야 한다")
        specs = [TaskSpec(**s) for s in raw]
        paths = resolve(project)
        got = answered(getattr(paths, "name", ""), draft, prompt_id, lambda: register_work(
            title, specs, paths=paths, target_repo=target_repo, original_request=original_request,
            target_branch=target_branch, prefill=prefill, parent_issue=parent_issue, draft=draft))
    except (RegisterError, ConfigError, ValueError, TypeError) as e:
        return _fail(e)
    if any(s.items for s in specs) and got.draft:
        return json.dumps(got.draft_reply(), ensure_ascii=False)
    out = {
        "ok": got.ok,
        "work_id": got.work_id,
        "summary": got.summary(),
        "tasks": [
            {"stem": t.stem, "task_id": t.task_id, "error": t.error}
            for t in got.tasks
        ],
    }
    if got.ok and got.work_id:
        # `#798` ① — 등재와 대기를 한 입구로. 준비는 `ax-followup.timer` 가 하고, 이 명령은
        # 그 결과를 읽기만 하다 끝난다. 🔴 사실만 싣는다(명령형 없음) — 무엇을 하나는 스킬 몫이다.
        out["wait"] = _wait_command(got.work_id)
        out["wait_note"] = WAIT_NOTE
    return json.dumps(out, ensure_ascii=False)


@mcp.tool()
def improve_work_tool(
    work_id: str,
    round: int,  # noqa: A002 — 큐·요청자 도구와 같은 이름이다
    specs_json: str,
    project: str = "",
    target_branch: str = "",
    worker_mode: str = "",
    draft: str = "",
    prompt_id: str = "",
) -> str:
    """이미 있는 분산 작업의 다음 사이클(라운드)을 연다. 새 작업은 register_work_tool 이다.

    티켓 작업(#1405)은 두 번 부른다. draft 를 비우면 아무것도 쓰지 않고 초안을 돌려준다 — tickets 는 티켓 본문,
    not_assigned 는 비어 있는데 어느 티켓에도 없는 함수다. 사용자가 확정하면 같은 내용에 그 draft 값을 더해 다시 부른다.
    앞 사이클이 「완료」·「취소」·「되돌림」이고 분산작업 브랜치가 그대로일 때만 열린다. 도중에 끊기면 같은 요청을 다시 부른다.

    Args:
        work_id: 이어 갈 분산 작업
        round: 여는 사이클 번호. 지금 번호 + 1 이고, 다르면 거절한다.
        specs_json: 태스크 명세 JSON 배열. 형식은 register_work_tool 과 같다. 티켓 작업은 모든 조각에 items 를 적고,
            이어져 있지만 따로 채울 클래스는 separate 에 상대의 stem 을 적는다. 티켓 없는 작업에는 items 를 적지 않는다.
            사용자가 결과를 보고 한 말 때문에 하는 조각이면 그 말을 `opinion` 에 적는다. 티켓의 배경 맨 앞에 실린다.
        project: 비우면 지금 마운트된 프로젝트
        target_branch: 티켓 작업이면 비운다
        worker_mode: 비우면 작업에 저장된 값을 그대로 쓴다
        draft: 사용자가 확정한 초안의 값. 내용이 달라졌으면 거절한다.
        prompt_id: 지금 턴의 입력 번호. 티켓 작업이면 두 번 다 적는다. 쓰임은 register_work_tool 과 같다.
    """
    try:
        raw = json.loads(specs_json)
        if not isinstance(raw, list):
            raise RegisterError("specs_json 은 배열이어야 한다")
        specs, paths = [TaskSpec(**s) for s in raw], resolve(project)
        got = answered(getattr(paths, "name", ""), draft, prompt_id, lambda: improve_work(
            work_id, specs, round=round, paths=paths, target_branch=target_branch, worker_mode=worker_mode, draft=draft))
    except (RegisterError, ConfigError, ValueError, TypeError) as e:
        return _fail(e)
    if got.draft:
        return json.dumps(got.draft_reply(), ensure_ascii=False)
    out = {"ok": got.ok, "work_id": got.work_id, "round": got.round, "summary": got.summary(),
           "tasks": [{"stem": t.stem, "task_id": t.task_id, "error": t.error} for t in got.tasks]}
    if got.ok:
        out.update(wait=_wait_command(got.work_id), wait_note=WAIT_NOTE)
    return json.dumps(out, ensure_ascii=False)


# 대기 명령의 자리 — 이 서버가 도는 체크아웃(`master/projects/mcp_tools/` 의 세 단계 위)과 그 venv.
# `AX_PROJECTS_ROOT` 는 서버가 받은 값을 그대로 싣는다(없으면 체크아웃). 마스터에서는 셋 다
# `/home/sim/ax-cluster` 다 — `ax-followup.service` 의 `--repo` 와 같아야 준비 기록 키가 맞는다.
_CODE_ROOT = Path(__file__).resolve().parents[3]
WAIT_NOTE = ("wait 는 이 work 의 지금 라운드 ⑦ 준비 결과(at_gate·stopped·error)나 work 종결"
             "(rejected·cancelled·merged)·타임아웃까지 큐와 준비 기록을 읽기만 하는 명령이다. "
             "준비는 ax-followup.timer 가 한다. 조회마다 stderr 에 한 줄, 끝나면 stdout 에 결과 "
             "블록을 남기고 종료한다 (종료 코드 0 at_gate · 3 멈춤·실패·종결 · 4 타임아웃).")


def _wait_command(work_id: str) -> str:
    import shlex
    try:
        root = str(projects_root())
    except ConfigError:
        root = str(_CODE_ROOT)
    repo = str(_CODE_ROOT)
    py = str(_CODE_ROOT / ".venv" / "bin" / "python")
    return (f"AX_PROJECTS_ROOT={shlex.quote(root)} {shlex.quote(py)} -m master.work.followup "
            f"{shlex.quote(work_id)} --wait --repo {shlex.quote(repo)}")
