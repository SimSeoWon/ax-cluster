"""신규 프로젝트 온보딩 — **등록 한 번으로 서버·클라 전부** (`#259`, §12.5-d).

## 왜 이 파일이 있나

사용자 2026-08-22: *"마스터에 레포 등록해서 신규 프로젝트 설정하면 서버는 등록된 워커와 작업 PC에
알아서 설정해야지"* · *"신규 프로젝트 등록해서 인프라 서버에서 먼저 레포를 받고, 각 워커들 설정
하는 부분에 이 기능이 있냐고"*.

실측 2026-08-22 — **등록 하나만 있고 그 뒤가 전부 비어 있었다**:

    [완료] register_project        트윈 디렉토리 · config.yaml · gitignore · git 잠금
    [실패] Gitea bare 만들기        `init --bare`·Gitea API 호출 **0건**
    [실패] 소스 클론               클론 코드 **0건** (`spec.py` 의 단계 *문자열*이 유일한 히트였다)
    [실패] 그래프·합성·색인         부품은 다 있는데 **이어 주는 것이 없다**
    [실패] 워커에 레포 놓기         `probe` 는 `checkout_ok` 를 **재기만** 한다
    [완료] 배달(deliver)           종전엔 등록이 부르지 않았다 → 이제 전체 `onboard --confirm`이 잇는다
    [실패] claimer 상주 등록        `schtasks`/`crontab` 을 **실행하는** 코드 0건 (주석만 있었다)

ModularStage 가 도는 이유는 일회성 경로였다 — `#227` 본문: *"`cp -a` + `infra_state_20260808.zip`
이관이라는 **일회성 경로**로 채웠다"*. 두 번째 프로젝트에 재현할 절차가 없었다.

## 모양 — `finalize_work` 선례

[중요] **기본은 계획만 내고 멈춘다** (`confirm=False`). `confirm=True` 가 이어서 한다.
승인이 곧 트리거이므로 코드의 기본값은 **안 하는 쪽**이어야 한다.

[중요] **단계 선언은 `client/spec.py` 의 `SERVER_STEPS` 다.** 여기는 그 선언의 **판정기와
실행기**다 — 단계 목록을 여기 다시 적으면 두 벌이 되고 다음에 갈린다(`#266` 의 요점).

## [주의] 이 파일이 하지 않는 것

    마운트 전환      §12.5-b 의 되묻기 계약을 타야 한다 — 초기화가 조용히 바꾸지 않는다
    claimer 상주     [중요] 코드는 `#255` 다. **켤 수 있는지의 판정은 여기 적지 않는다** —
                     정본은 `client/init/residency.blocked_reason()` 이다 (`#311`).
                     [주의] 종전 이 자리엔 *"claim 에 프로젝트 축이 없다(`ClaimReq` 에 필드
                     없음 · `claimer.py:93` 이 읽고도 안 보낸다)"* 가 적혀 있었다 — **셋 다
                     지금은 거짓이다**: `#248` 은 닫혔고 `ClaimReq.project` 가 있고
                     `claimer` 가 `#258` 로 태그를 붙인다. 실제 제약은 **마운트 단일성**이다
                     (사용자 결정 ⓐ 2026-08-25 — 상주는 마운트를 따른다)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..client import spec
from ..context_search.paths import SOURCE_SUBDIR
from .config import ConfigError, Registry


@dataclass
class StepState:
    """단계 하나의 현재 상태. `done` 은 **실측**이고 `detail` 은 그 근거다."""

    key: str
    what: str
    done: bool
    detail: str = ""
    blocked: str = ""          # 비어 있지 않으면 이 단계를 지금 할 수 없다 (선결 미충족)
    # 🔴 **해당 없음** (`#693`) — 이 프로젝트 타입에는 그 단계가 없다. `done=True` 로 두되
    #    「했다」와 섞지 않도록 사유를 따로 싣는다(`[완료]` 가 아니라 `[해당 없음]` 으로 찍힌다).
    not_applicable: str = ""

    def to_dict(self) -> dict:
        out = {"step": self.key, "what": self.what, "done": self.done}
        if self.detail:
            out["detail"] = self.detail
        if self.blocked:
            out["blocked"] = self.blocked
        if self.not_applicable:
            out["not_applicable"] = self.not_applicable
        return out


# 색인 전용 프로젝트(`#693`)에 **없는** 서버 단계 — 선언은 여기 하나다. `kind: code` 는 해당하지 않는다(`#1535`).
#    conventions: 워커 매니페스트의 규약 원천이다. 파견이 없으니 읽을 워커가 없다.
INDEX_ONLY_NA = {"conventions": "색인 전용 — 워커 매니페스트가 없어 규약 원천이 필요 없다"}


@dataclass
class OnboardingPlan:
    """온보딩 계획. [중요] **무엇이 남았는지를 이름으로** 답한다 (§12.6)."""

    project: str
    steps: list = field(default_factory=list)
    hosts: list = field(default_factory=list)
    error: str = ""

    @property
    def remaining(self) -> list:
        return [s.key for s in self.steps if not s.done]

    def to_dict(self) -> dict:
        return {
            "project": self.project,
            "ok": not self.error,
            "error": self.error,
            "steps": [s.to_dict() for s in self.steps],
            "remaining": self.remaining,
            "hosts": self.hosts,
            "note": ("전부 초기화됐다" if not self.remaining and not self.error
                     else f"남은 단계: {', '.join(self.remaining)}" if self.remaining
                     else self.error),
        }


# ── 단계별 판정 ─────────────────────────────────────────────────────
#
# [중요] 각 함수는 **읽기 전용**이고 `(done, detail)` 을 돌려준다. 판정이 실행과 같은 함수에
# 있으면 `confirm=False` 가 의미를 잃는다 — 계획을 내려면 판정만 돌아야 한다.


def _probe_bare(reg: Registry, name: str) -> tuple:
    from .logic import resolve_bare_path
    try:
        cfg = reg.config_of(name)
    except Exception:                                        # noqa: BLE001
        return False, "프로젝트가 등록되지 않았다 — bare 를 확인할 대상이 없다"
    try:
        p = resolve_bare_path(cfg.project_id, cfg.bare_path)
        return True, p
    except ConfigError as e:
        return False, str(e).splitlines()[0]


def _probe_register(reg: Registry, name: str) -> tuple:
    if name not in reg.names:
        return False, "레지스트리에 없다"
    d = reg.dir_of(name)
    cfg = d / "config.yaml"
    if not cfg.is_file():
        return False, f"config.yaml 이 없다: {cfg}"
    return True, str(cfg)


def _probe_hook(reg: Registry, name: str) -> tuple:
    """저장소에 우리 훅이 붙어 있는가. [주의] `sim` 은 `gitea` 그룹이라 **읽기는 된다** —
    설치만 root 가 필요하다."""
    from .logic import resolve_bare_path
    try:
        cfg = reg.config_of(name)
        bare = Path(resolve_bare_path(cfg.project_id, cfg.bare_path))
    except Exception as e:                                   # noqa: BLE001
        return False, f"bare 를 풀지 못했다: {e}"
    # [주의] **둘 다 `post-receive.d/` 안**에 있다 — `install_hook.py:82` 가 `hook_dir` 기준으로
    #    쓴다(*"훅 옆에 둔다"*). 처음에 `hooks/ax-project-id` 로 짚어 판정이 늘 [남음] 이었다.
    hook_dir = bare / "hooks" / "post-receive.d"
    hook = hook_dir / "ax-index"
    pid = hook_dir / "ax-project-id"
    missing = [p.name for p in (hook, pid) if not p.is_file()]
    if missing:
        return False, f"없다: {', '.join(missing)} ({hook_dir})"
    return True, str(hook)


# 🔴 [중요] **LFS skip 은 config 로 남아야 한다** (`#376`, 실측 2026-09-06).
#    종전에는 클론 그 순간의 환경변수(`GIT_LFS_SKIP_SMUDGE=1`) 하나뿐이었다. 그것은 **그 명령에만
#    듣고 저장소 config 에 남지 않는다** — 그래서 이후 색인기가 도는 모든 `pull`/`checkout` 이
#    smudge 를 켠 채 돌았고, NS 가 `.uasset` 을 건드린 첫 커밋에서 색인이 멈췄다
#    (*"Error downloading object … Smudge error"*, 커서가 하루치 밀릴 뻔했다).
#    [주의] 미러는 **포인터만** 있으면 된다 — 트윈의 범위는 source-only 이고 `Content/**` 는
#    색인 제외다. 실물을 받으면 137MB+ 를 헛되이 내려받는다.
LFS_SKIP_CONFIG = (
    ("filter.lfs.smudge", "git-lfs smudge --skip -- %f"),
    ("filter.lfs.process", "git-lfs filter-process --skip"),
    ("filter.lfs.required", "false"),
)


def lfs_skip_missing(repo) -> tuple:
    """`LFS_SKIP_CONFIG` 중 **없거나 값이 다른** 키들. 빈 튜플이면 박혀 있다."""
    out = []
    for key, want in LFS_SKIP_CONFIG:
        rc, got = _git(repo, "config", "--local", "--get", key)
        if rc != 0 or got.strip() != want:
            out.append(key)
    return tuple(out)


def apply_lfs_skip(repo) -> None:
    """멱등 — 이미 박혀 있으면 같은 값을 다시 쓴다."""
    for key, want in LFS_SKIP_CONFIG:
        rc, out = _git(repo, "config", "--local", key, want)
        if rc != 0:
            raise ConfigError(f"LFS skip 설정 실패({key}): {out[:200]}")


def _probe_clone(paths) -> tuple:
    """[주의] 「디렉토리가 있다」로 판정하지 않는다 — 빈 디렉토리를 통과시킨다."""
    if not paths.repo.is_dir():
        return False, f"소스 클론이 없다: {paths.repo}"
    if not (paths.repo / ".git").exists():
        return False, f"git 저장소가 아니다: {paths.repo}"
    if not any(d.is_dir() for d in paths.source_dirs):
        return False, f"`{paths.scope.label()}` 가 없다: {paths.source} — 색인할 소스가 없다"
    # 🔴 선언된 서브모듈이 **받아졌는가** (`#693`) — 빈 디렉토리면 그 안은 「소스 없음」으로 접힌다
    empty = [sm for sm in paths.scope.submodules
             if not (paths.repo / sm).is_dir() or not any((paths.repo / sm).iterdir())]
    if empty:
        return False, (f"서브모듈이 비었다: {', '.join(empty)} — "
                       "`git submodule update --init -- <경로>` (clone 단계가 한다)")
    # [중요] **탐지가 아니라 선언 확인이다** (`#376` ⑵). 「LFS 를 받으려 했나」를 잡으면 이미
    #    늦다 — 워킹트리가 반쯤 적용된 뒤다. 있어야 할 config 가 있는지만 본다.
    miss = lfs_skip_missing(paths.repo)
    if miss:
        return False, (f"LFS skip 설정이 없다({', '.join(miss)}) — pull 이 smudge 로 죽는다 "
                       f"(`#376`). `--confirm` 이 보정한다(클론은 그대로 둔다)")
    return True, str(paths.repo)


def _probe_guard(paths) -> tuple:
    """마스터 클론의 pre-push 쓰기 가드 (`#330`).

    [중요] **판정을 두 벌로 만들지 않는다** — `#329` 가 만든 `attempt.hook_status` 를 그대로
    쓴다. 여기서 다시 판정하면 언젠가 한쪽만 고쳐진다(`#311` 이 값을 치른 부류).
    [주의] `stale`(우리 가드인데 원본과 다르다)도 **미완료로 본다** — 온보딩은 *"원본대로
    서 있나"* 를 재는 자리이고, 설치가 멱등이라 다시 깔면 그만이다.
    """
    from ..work.attempt import hook_status, STATE_OK
    st = hook_status(paths)
    if st.get("state") == STATE_OK:
        return True, str(paths.repo / ".git" / "hooks" / "pre-push")
    return False, st.get("reason", "확인 실패")


def _probe_graph(paths) -> tuple:
    from ..graph import db as gdb, dependency as dep
    c = gdb.counts(paths)
    d = dep.counts(paths)
    if not c.get("classes") and not d.get("files"):
        return False, "class_graph·dependency 둘 다 비었다"
    missing = [n for n, v in (("classes", c.get("classes")), ("files", d.get("files"))) if not v]
    if missing:
        return False, (f"한쪽이 비었다: {', '.join(missing)} "
                       f"(classes={c.get('classes')} files={d.get('files')})")
    return True, f"classes={c['classes']} methods={c['methods']} files={d['files']}"


def _probe_synth(paths) -> tuple:
    """[중요] **문서 없는 그룹 수로 판정한다** (`#274`). 「MD 가 있다」로 재면 **부분 완료가
    「완료」로 읽힌다** — 실측 2026-08-22: NS 가 42그룹 중 13건인 상태에서 `[완료]` 로 찍혔고,
    그 상태로 마운트하면 색인기가 워터마크를 찍어 온보딩이 *"전부 초기화됐다"* 고 거짓 보고했다.

    [주의] **개수 비교로는 안 된다** — ModularStage 는 문서 1,055 > 그룹 909 다(`_archive/`·
    `_domains/`·삭제된 파일의 문서가 쌓인다). 그래서 **그룹마다 문서가 있는지**를 센다.
    실측: ModularStage 0 · NS 42(전부 없음). 비용 6~64ms, LLM 0.

    [주의] 게이트가 거부한 그룹은 문서가 없는 것이 옳다 — 그러면 이 판정은 계속 `[남음]` 이다.
    그것이 정직하다: `skip_existing=True` 라 재실행이 그 그룹만 다시 시도하므로 **남음 = 재시도
    대상**이라는 말이 참이다. 「완료」로 접으면 다시 시도할 근거가 사라진다.
    """
    if not paths.context.is_dir():
        return False, f"context/ 가 없다: {paths.context}"
    from ..context_synth import synth
    from ..graph import class_graph as cg
    try:
        groups = synth.group(cg.list_source_files(paths))
    except Exception as e:                                   # noqa: BLE001
        return False, f"그룹을 세지 못했다: {type(e).__name__}: {e}"
    if not groups:
        return False, f"합성할 그룹이 없다 (`{paths.scope.label()}` 경계를 확인하라)"
    missing = [k for k in groups if not synth.doc_path(paths, k).is_file()]
    have = len(groups) - len(missing)
    unk = unstamped(paths)
    # [중요] **「모른다」를 세어서 말한다** (`#282`, 사용자 지시 2026-08-23). 스탬프 없는 문서는
    #    「최신」이 아니라 **미확인**이다 — 그 값이 최신화 판단의 한쪽이므로, 없으면 그 문서에
    #    대해서는 판단 자체가 불가능하다. [주의] 여기서 **채우지 않는다** — 추정 스탬프는
    #    그 문서를 영구히 「최신」으로 굳혀 재합성을 다시는 안 걸리게 만든다(`#275`).
    tail = f" · [주의] 스탬프 미확인 {unk[0]}/{unk[1]}" if unk[0] else ""
    if missing:
        return False, (f"{have}/{len(groups)} 그룹 — {len(missing)}개 미합성 "
                       f"(예: {', '.join(sorted(missing)[:2])}){tail}")
    return True, f"{have}/{len(groups)} 그룹 완료{tail}"


def unstamped(paths) -> tuple:
    """컨텍스트 MD 중 `source_commit` 이 **없는** 것 `(미확인, 전체)` (`#282`).

    [중요] 이 값이 0 이 아니면 그만큼은 **최신인지 알 수 없다.** `stale` 판정이 저장 스탬프와
    문서 스탬프를 비교하므로, 문서 쪽이 없으면 `-1 == -1` 로 조용히 통과한다(`#275` 가 도메인
    축에서 잰 그 구멍이 컨텍스트 축에도 있다 — 실측 2026-08-23 ModularStage 1,010/1,055).

    [주의] **채우는 함수가 아니다.** 세는 함수다.
    """
    from ..context_synth import md as md_mod

    ctx = paths.context
    if not ctx.is_dir():
        return 0, 0
    total = miss = 0
    for f in ctx.rglob("*.md"):
        total += 1
        try:
            if md_mod.read_source_commit(f.read_text(encoding="utf-8", errors="replace")) == "-1":
                miss += 1
        except OSError:
            miss += 1
    return miss, total


def _probe_index(paths) -> tuple:
    from .config import ProjectConfig
    try:
        cfg = ProjectConfig.load(paths.config)
    except ConfigError as e:
        return False, str(e)
    c = (cfg.last_indexed_commit or "").strip()
    if not c:
        return False, "last_indexed_commit 이 비어 있다 (register 의 `next` 가 가리키는 그 값)"
    return True, f"{c[:7]} @ {cfg.last_indexed_at or '?'}"


def _probe_profile(paths) -> tuple:
    """프로필이 **사람의 답으로** 다 찼는가 (`#650`).

    [중요] 이 판정은 파일 존재가 아니라 **칸이 찼는가**를 본다 — 빈 파일을 놓아 통과시키는
    길을 만들지 않는다. 그리고 `blockers` 가 아니라 `missing` 으로 판정한다:
    `engine_decided: false` 는 **정상적으로 기록된 답**이라 온보딩 단계로는 완료이고,
    분산 작업 등재를 막는 것은 별개의 자리(`blockers`)다.
    """
    from . import profile as PF

    miss = PF.missing(paths.name)
    if miss:
        return False, (f"프로필이 비었다 — 안 채워진 칸: {', '.join(miss)}. "
                       f"[중요] 이건 측정으로 못 채운다(사람만 아는 값이다). "
                       f"`set_project_profile` 로 답하면 채워진다: {PF.profile_path(paths.name)}")
    got = PF.load(paths.name)
    tail = " · [주의] 엔진 미확정으로 기록됨 — 등재는 막힌다" if got.get("engine_decided") is False else ""
    if got.get("kind") == "index_only":
        return True, (f"타입 index_only (분산 작업 없음) · 용도 {got.get('purpose')} · "
                      f"서술 {len(str(got.get('overview') or ''))}자")
    if got.get("kind") == "code":
        return True, (f"타입 code (분산 작업 {', '.join(PF.work_exts(paths.name)) or '확장자 미정'}) · "
                      f"용도 {got.get('purpose')} · 서술 {len(str(got.get('overview') or ''))}자")
    return True, (f"타입 {got.get('kind')} · 엔진 {got.get('engine')} {got.get('engine_version')} · "
                  f"용도 {got.get('purpose')} · 서술 {len(str(got.get('overview') or ''))}자{tail}")


def _committed_doc(paths) -> bool:
    """`kind: code` 저장소가 `CLAUDE.md` 를 커밋해 두었나 — 그러면 배달도 이 단계도 그 문서를 쓰지 않는다 (`#1535`)."""
    from . import profile as _pf
    return _pf.kind_of(paths.name) == "code" and "CLAUDE.md" in spec.committed_entry_docs(paths.repo)


def _probe_conventions(paths) -> tuple:
    """미러의 `CLAUDE.md` 에 컨벤션 절이 있는가 (`#294`).

    [중요] **파일 존재만으로는 부족하다** — 절 이름이 계약이므로(`WANTED_SECTIONS`) 절이
    없으면 매니페스트의 컨벤션이 빈다. 「있다」와 「읽힌다」는 다르다.
    """
    from ..work import conventions as C
    from ..client.spec import DEFAULT_CONVENTION_SECTIONS

    if _committed_doc(paths):
        return True, "저장소에 커밋된 CLAUDE.md 가 정본이다"
    doc = paths.repo / "CLAUDE.md"
    if not doc.is_file():
        from ..client.bundle import claude_md_source, CLAUDE_MD_GENERATED
        ask = (f" · 규약을 사용자와 정해 `master/client/payload/claude_md/{paths.name}.md` 의 `## {C.WANTED_SECTIONS[0]}` 에 적는다"
               if claude_md_source(paths.name)[0] == CLAUDE_MD_GENERATED else "")
        return False, f"미러에 CLAUDE.md 가 없다 — 워커 매니페스트의 컨벤션이 빈다: {doc}{ask}"
    text, note = C.project_doc(paths.repo)
    if note:
        return False, note
    want = DEFAULT_CONVENTION_SECTIONS[0]
    body = C.extract_section(text, want)
    if not body.strip():
        return False, f"파일은 있는데 `## {want}` 절이 비었다 — 절 이름이 계약이다"

    # [중요] **절이 있는 것으로는 부족하다 — 결정에서 와야 한다** (사용자 지시 2026-09-01).
    #    종전 기준은 「절이 비었나」뿐이었고, 골격+실측으로 생성된 절도 그 조건을 만족했다.
    #    그래서 NS 가 *"한글 주석 0개 → 주석은 영문이다"* 를 SSOT 로 들고 온보딩을 통과했고
    #    (실측 2026-09-01), 그 값이 워커 매니페스트로 가서 골조 계약(한국어 주석)과 정면으로
    #    충돌했다. **규약은 측정이 아니라 결정이다.**
    from ..client.bundle import claude_md_source, CLAUDE_MD_GENERATED
    kind, src = claude_md_source(paths.name)
    if kind == CLAUDE_MD_GENERATED:
        return False, (f"`## {want}` 절이 있지만 **정본이 없다** — 지금 것은 골격+실측이라 "
                       f"결정이 아니다. 규약을 사람이 정해 "
                       f"`master/client/payload/claude_md/{paths.name}.md` (git 관리) 또는 "
                       f"`<트윈>/claude_md.md` 에 쓴 뒤 다시 배달할 것. "
                       f"[주의] 측정값을 규약으로 두면 워커가 그것을 계약으로 받는다")
    # [중요] **정본이 있는 것으로도 부족하다 — 미러가 그것과 같아야 한다.** 정본을 고쳐도
    #    배달을 안 하면 워커는 옛 절을 읽는다(실측 2026-09-01: 정본 854자 vs 미러 422자 —
    #    미러에는 실측본이 그대로 있었고 판정기는 통과라고 했다).
    canon = C.extract_section(src.read_text(encoding="utf-8"), want)
    if canon.strip() != body.strip():
        return False, (f"미러의 `## {want}` 가 정본과 다르다 — 미러 {len(body)}자 vs "
                       f"정본 {len(canon)}자 ({kind}:{src.name}). 정본을 고쳤으면 "
                       f"`python -m master.projects.onboard {paths.name} --only conventions` "
                       f"로 미러를 갱신할 것 — [주의] `deliver` 는 각 기계의 **체크아웃**만 "
                       f"갱신하고 미러는 이 단계가 놓는다. 워커 매니페스트는 **미러**를 읽는다")
    return True, f"`## {want}` {len(body)}자 · 정본={kind}:{src.name} 과 일치"


PROBES = {
    "bare": _probe_bare,
    "register": _probe_register,
    "hook": _probe_hook,
    "clone": _probe_clone,
    "guard": _probe_guard,
    "profile": _probe_profile,
    "conventions": _probe_conventions,
    "graph": _probe_graph,
    "synth": _probe_synth,
    "index": _probe_index,
}


def probe_server(name: str, *, registry: Registry | None = None) -> list:
    """서버 절 각 단계의 현재 상태. **읽기 전용.** (단계 수는 `spec.SERVER_STEPS` 가 정본이다 —
    여기에 숫자를 적으면 단계가 늘 때 조용히 거짓말이 된다: 실제로 「여섯」이라 적혀 있었다.)

    [중요] 선결이 깨진 단계는 `blocked` 로 표시하고 **판정을 시도하지 않는다** — 클론이 없는데
    그래프를 재면 "비었다" 가 나오고, 그것은 *"안 만들었다"* 와 *"만들 수 없었다"* 를 섞는다.
    """
    reg = registry or Registry.load()
    out: list = []
    paths = None
    reg_ok = False
    for step in spec.SERVER_STEPS:
        fn = PROBES[step.key]
        if step.key in ("bare", "register", "hook"):
            done, detail = fn(reg, name)
            if step.key == "register":
                reg_ok = done
                if done:
                    from ..context_search.paths import resolve
                    try:
                        paths = resolve(name, registry=reg)
                    except ConfigError as e:
                        done, detail = False, f"경로를 풀 수 없다: {e}"
            out.append(StepState(step.key, step.what, done, detail))
            continue
        if not reg_ok or paths is None:
            out.append(StepState(step.key, step.what, False, "",
                                 blocked="register 가 아직이다 — 이 단계는 잴 수 없다"))
            continue
        # [주의] clone 의 인덱스가 밀렸다 — 이름으로 찾는다(위치로 세면 단계가 늘 때 조용히 깨진다)
        _clone_done = next((s.done for s in out if s.key == "clone"), False)
        # 🔴 `profile` 은 클론을 기다리지 않는다 (`#693` 에서 드러남) — 판정은 git 관리 파일
        #    (`payload/profile/<P>.yaml`)만 읽는다. 종전엔 새 프로젝트에서 이 단계가 「막힘」이
        #    됐고, 러너가 없는 단계라 `run` 이 **시작부터 거절**했다 → 클론 못 함 → 판정 못 함
        #    (교착). 이미 클론된 NS 에 `#650` 이 들어와서 아무도 못 봤다.
        if step.key not in ("clone", "profile") and not _clone_done:
            out.append(StepState(step.key, step.what, False, "",
                                 blocked="clone 이 아직이다 — 이 단계는 잴 수 없다"))
            continue
        from . import profile as _pf
        if step.key in INDEX_ONLY_NA and _pf.is_index_only(name):
            out.append(StepState(step.key, step.what, True, "",
                                 not_applicable=INDEX_ONLY_NA[step.key]))
            continue
        done, detail = fn(paths)
        out.append(StepState(step.key, step.what, done, detail))
    return out


def plan(name: str, *, registry: Registry | None = None, hosts: bool = True) -> OnboardingPlan:
    """온보딩 계획 — **아무것도 쓰지 않는다.**

    `hosts=False` 로 기계 조회를 끈다(SSH 를 타지 않는다 — 유닛·빠른 확인용).
    """
    p = OnboardingPlan(project=name)
    reg = registry or Registry.load()
    try:
        p.steps = probe_server(name, registry=reg)
    except Exception as e:                                   # noqa: BLE001
        p.error = f"서버 절 판정 실패: {type(e).__name__}: {e}"
        return p
    if hosts:
        try:
            from .logic import sync_check
            got = sync_check(name)
            p.hosts = got.get("hosts", []) if got.get("checked") else []
            if not got.get("checked"):
                p.error = got.get("reason", "기계 조회 실패")
        except Exception as e:                               # noqa: BLE001
            p.error = f"기계 조회 실패: {type(e).__name__}: {e}"
    return p


# ── 실행기 ─────────────────────────────────────────────────────────
#
# [중요] **`confirm=False` 가 기본이다.** 승인이 곧 트리거이므로 코드의 기본값은 안 하는 쪽이다
# (`finalize_work` 선례). 그리고 `only=` 로 단계를 끊을 수 있다 — `synth` 는 LLM 을 태우므로
# 돈과 시간이 들고, 저장소 관례가 *"단계마다 사람이 끊는다"* 다.

# [중요] 마스터는 소스 저장소에 push 하지 않는다(§2.1). URL 이 아닌 **센티넬**을 넣어 시도 자체가
#    시끄럽게 실패하게 한다 — 기존 `ModularStage/repo` 가 그렇게 되어 있고 그 관례를 복제한다.
PUSH_DISABLED = "DISABLED://마스터는-소스저장소에-push하지-않는다-PLAN.md-2.1"
WRITE_REMOTE = "gitea-write"


def _git(cwd, *args, timeout: int = 600, env_extra=None) -> tuple:
    import os as _os
    import subprocess
    env = None
    if env_extra:
        env = dict(_os.environ)
        env.update(env_extra)
    r = subprocess.run(["git", *(["-C", str(cwd)] if cwd else []), *args],
                       capture_output=True, text=True, timeout=timeout, check=False, env=env)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def _ensure_safe_directory(bare: str) -> str:
    """[중요] §5.5.3-a — bare 는 `gitea` 소유라 global config 의 `safe.directory` 가 **유일한
    방법**이다. `-c` 도 `GIT_CONFIG_*` 환경변수도 무시된다(git 2.34.1 실측)."""
    rc, out = _git(None, "config", "--global", "--get-all", "safe.directory")
    if bare in (out or "").splitlines():
        return "이미 등록됨"
    rc, out = _git(None, "config", "--global", "--add", "safe.directory", bare)
    if rc != 0:
        raise ConfigError(f"safe.directory 등록 실패: {out[:200]}")
    return "등록함"


HOOK_WRAPPER = "/usr/local/bin/ax-install-hook"


def do_hook(paths) -> str:
    """훅 설치 — **무인으로 돈다** (sudoers NOPASSWD, 사용자 결정 2026-08-22).

    [중요] root 가 필요한 단계인데 `pkexec` 로 두면 **사람이 인증창을 눌러야** 하고 그것은
    자동이 아니다. 이 프로젝트는 자동화를 전제로 구성된다 — 그래서 래퍼 한 경로만 허용하는
    sudoers 규칙을 등록했다(`/etc/sudoers.d/ax-install-hook`).

    [주의] 실패를 삼키지 않는다 — 규칙이 없거나 지워지면 `sudo -n` 이 즉시 실패하고, 그
    사유를 그대로 낸다(조용히 건너뛰면 훅 없는 프로젝트가 「완료」로 보인다).
    """
    import subprocess
    if not Path(HOOK_WRAPPER).is_file():
        raise ConfigError(f"훅 설치 래퍼가 없다: {HOOK_WRAPPER} — sudoers 등록이 풀렸다")
    r = subprocess.run(["sudo", "-n", HOOK_WRAPPER, "--apply"],
                       capture_output=True, text=True, timeout=300, check=False)
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if r.returncode != 0:
        raise ConfigError(f"훅 설치 실패(rc={r.returncode}) — {out[:300]}")
    done = [l.strip() for l in out.splitlines() if "[완료]" in l]
    return f"{len(done)}개 설치/확인" + (f" · {done[-1][:80]}" if done else "")


def do_clone(paths, cfg) -> str:
    """소스 클론 — 기존 `ModularStage/repo` 의 리모트 구성을 **복제한다**.

    [주의] 클론 자체보다 **리모트 구성이 계약이다**: `origin` 은 로컬 bare 에서 fetch 하고
    push 는 센티넬로 막히며, attempt push 는 `gitea-write` 로만 나간다.
    """
    notes = [f"safe.directory {_ensure_safe_directory(cfg.bare_path)}"]
    if paths.repo.exists() and any(paths.repo.iterdir()):
        # [중요] **이미 클론된 트윈은 보정만 한다** (`#376` ⑵). 다시 클론하지 않는다 —
        #    빠진 것이 설정 하나뿐인데 137MB 를 다시 받을 이유가 없고, 덮는 것은 위험하다.
        fixed = []
        if (paths.repo / ".git").exists() and lfs_skip_missing(paths.repo):
            apply_lfs_skip(paths.repo)
            fixed.append("LFS skip 설정 보정(멱등)")
        if (paths.repo / ".git").exists() and paths.scope.submodules:
            fixed.append(_init_submodules(paths))
        if fixed:
            return " · ".join(fixed) + f" — 클론은 그대로 둔다: {paths.repo}"
        raise ConfigError(f"이미 무언가 있다: {paths.repo} — 덮지 않는다")
    # [중요] **LFS smudge 를 끈다** (실측 2026-08-22, NS 라이브 런에서 잡혔다).
    #    NS 의 `.gitattributes` 가 `*.uasset filter=lfs` 라, 로컬 bare 경로에서 클론하면 LFS
    #    엔드포인트가 없어 *"Smudge error: Error downloading …"* 로 클론이 실패한다.
    #    [중요] 그런데 **마스터는 그 바이트가 필요 없다** — `Content/**` 는 색인 제외이고 트윈의
    #    범위는 source-only 다. 포인터만 받으면 되고, 그 편이 137MB+ 를 안 내려받아 더 낫다.
    #    [주의] ModularStage 는 LFS 를 쓰지 않아(매칭 0건) 이 함정이 지금까지 안 드러났다 —
    #    그 클론은 `cp -a` 로 만들어졌다(§5.5.3-a).
    rc, out = _git(None, "clone", "--branch", cfg.branch or "main",
                   cfg.bare_path, str(paths.repo), timeout=1800,
                   env_extra={"GIT_LFS_SKIP_SMUDGE": "1"})
    if rc != 0:
        raise ConfigError(f"클론 실패: {out[:300]}")
    # [중요] 환경변수는 **이 클론 한 번**에만 듣는다 — 이후 pull 까지 살리려면 config 다 (`#376`)
    apply_lfs_skip(paths.repo)
    notes.append("LFS smudge 생략(포인터만 — Content/ 는 색인 제외) · config 로 지속")
    rc, out = _git(paths.repo, "remote", "set-url", "--push", "origin", PUSH_DISABLED)
    if rc != 0:
        raise ConfigError(f"origin push 차단 실패: {out[:200]}")
    notes.append("origin push 차단(센티넬)")
    if cfg.clone_url:
        rc, out = _git(paths.repo, "remote", "add", WRITE_REMOTE, cfg.clone_url)
        notes.append(f"{WRITE_REMOTE} 추가" if rc == 0 else f"{WRITE_REMOTE} 실패: {out[:80]}")
    else:
        notes.append(f"[주의] clone_url 이 비어 {WRITE_REMOTE} 를 못 만들었다 — attempt push 불가")
    if paths.scope.submodules:
        notes.append(_init_submodules(paths))
    rc, head = _git(paths.repo, "rev-parse", "--short", "HEAD")
    return f"{head} · " + " · ".join(notes)


def _init_submodules(paths) -> str:
    """선언된 서브모듈을 **한 단계만** 받는다 (`#693`) — 서브모듈 안의 서브모듈(`ggml`)은 경계 밖.

    [중요] 실패는 예외다 — 서브모듈 없이 다음 단계로 가면 그래프·합성이 그 안을 「소스 없음」으로
    접고, 그 사유가 이 실패를 가린다.
    """
    subs = list(paths.scope.submodules)
    rc, out = _git(paths.repo, "submodule", "update", "--init", "--", *subs, timeout=1800)
    if rc != 0:
        raise ConfigError(f"서브모듈 받기 실패 ({', '.join(subs)}): {out[:300]}")
    return f"서브모듈 {', '.join(subs)} 받음(한 단계 — 안쪽 서브모듈은 받지 않는다)"


def do_guard(paths) -> str:
    """pre-push 쓰기 가드를 마스터 클론에 설치한다 (`#330`).

    [중요] **설치기도 하나만 둔다** — `attempt.install_hook` 이 원본(SSOT)을 복사하고 설치 뒤
    스스로 재검증한다. 여기서 복사를 다시 쓰면 두 벌이 된다.
    [주의] **멱등이다** — 이미 온보딩된 프로젝트에 다시 돌려도 안전하고, 그것이 NS 처럼
    가드 없이 시작한 프로젝트를 낫게 하는 경로다.
    """
    from ..work.attempt import install_hook
    st = install_hook(paths)
    return f"pre-push 가드 설치 — {st['reason']} ({paths.repo / '.git' / 'hooks' / 'pre-push'})"


def do_conventions(paths, *, project: str = "") -> str:
    """미러에 `CLAUDE.md` 를 놓는다 — **컨벤션의 원천** (`#294`).

    [중요] 본문은 `bundle.claude_md_body` 가 만든다 — 배달물과 **같은 생성기**를 쓴다. 여기서
    따로 만들면 미러와 체크아웃이 다른 컨벤션을 갖게 되고, 그 둘은 언젠가 갈린다.
    [주의] **이미 있으면 덮지 않는다.** 사람이 확정한 관례가 들어 있을 수 있고(MS 가 그렇다),
    이 단계의 목적은 *비어 있는 것을 채우는 것*이다. 갱신은 배달의 관리 블록 축이 한다.
    """
    from ..client.bundle import claude_md_body

    if _committed_doc(paths):
        return "저장소에 커밋된 CLAUDE.md 가 정본이다 — 건드리지 않는다"
    name = project or paths.name
    doc = paths.repo / "CLAUDE.md"
    if doc.is_file():
        # [중요] **정본이 있으면 규약 절은 정본에서 갱신한다** (사용자 지시 2026-09-01).
        #    종전에는 무조건 *"이미 있다 — 덮지 않는다"* 로 끝냈다. 그 보호는 *사람이 미러에
        #    직접 적은 관례*를 지키려는 것이었는데, 실제로는 **골격+실측으로 생성된 절이
        #    영구히 굳는** 결과를 냈다(NS: 2026-08-24 생성 → 2026-09-01 까지 *"주석은
        #    영문이다"* 가 SSOT). 정본(`payload/claude_md/<P>.md` 또는 `<트윈>/claude_md.md`)
        #    은 **사람의 결정**이므로 그것이 미러를 이긴다.
        # [주의] 정본이 없으면 종전대로 **손대지 않는다** — 미러의 내용이 사람이 적은 것일 수
        #    있고, 그것을 실측본으로 덮는 것이 바로 이 버그였다.
        from ..client.bundle import claude_md_source, CLAUDE_MD_GENERATED
        from ..client.spec import DEFAULT_CONVENTION_SECTIONS
        from ..work import conventions as C

        kind, src = claude_md_source(name)
        if kind == CLAUDE_MD_GENERATED:
            return f"이미 있다 · 정본 없음 — 덮지 않는다 ({doc})"
        want = DEFAULT_CONVENTION_SECTIONS[0]
        cur = doc.read_text(encoding="utf-8")
        canon = C.extract_section(src.read_text(encoding="utf-8"), want)
        if not canon.strip():
            return f"이미 있다 · 정본에 `## {want}` 절이 없다 — 덮지 않는다 ({src})"
        if C.extract_section(cur, want).strip() == canon.strip():
            return f"이미 있다 · `## {want}` 가 정본과 같다 ({kind}:{src.name})"
        new_text = C.replace_section(cur, want, canon)
        if new_text == cur:
            return (f"[주의] 미러에 `## {want}` 절이 없어 갈아 끼울 자리가 없다 — "
                    f"절 이름이 계약이다 (`#294`): {doc}")
        tmp = doc.with_suffix(".tmp")
        tmp.write_text(new_text, encoding="utf-8")
        tmp.replace(doc)
        return (f"`## {want}` 를 정본에서 갱신했다 ({kind}:{src.name} · {len(canon)}자) — "
                f"나머지 절과 AX 관리 블록은 보존")
    if not paths.repo.is_dir():
        raise ConfigError(f"소스 클론이 없다 — 먼저 clone 단계를 돌린다: {paths.repo}")
    body = claude_md_body(name)
    tmp = doc.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(doc)
    # [중요] **미러를 더럽히지 않는다.** 프로젝트의 `.gitignore` 에 `/CLAUDE.md` 가 있을 것이라
    #    기대할 수 없다 — MS 는 사람이 넣어 뒀지만 NS(UE 템플릿)에는 없어서 파일을 놓자마자
    #    `?? CLAUDE.md` 로 dirty 가 됐다(실측 2026-08-24). 소스의 `.gitignore` 를 고치는 것은
    #    **게임 소스를 건드리는 것**이므로, 배달이 쓰는 것과 같은 관례로 `.git/info/exclude`
    #    (커밋되지 않는 로컬 목록)에 넣는다. 선언은 `spec.GIT_EXCLUDES` 가 정본이다.
    ign = _exclude_in_mirror(paths)
    return f"{doc} · {len(body.splitlines())}줄 · {ign}"


def _exclude_in_mirror(paths) -> str:
    """미러의 `.git/info/exclude` 에 `/CLAUDE.md` 를 넣는다 (없으면). 사람이 읽을 결과 문자열."""
    from ..client.spec import GIT_EXCLUDES

    want = [line for line, _roles in GIT_EXCLUDES if line == "/CLAUDE.md"]
    info = paths.repo / ".git" / "info"
    if not info.is_dir():
        return "[주의] `.git/info` 가 없다 — 무시 목록을 넣지 못했다"
    f = info / "exclude"
    have = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
    add = [w for w in want if w not in have.splitlines()]
    if not add:
        return "무시 목록 이미 있음"
    text = (have.rstrip("\n") + "\n" if have.strip() else "") + "\n".join(add) + "\n"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(f)
    return f"무시 목록 추가 {', '.join(add)}"


def do_graph(paths) -> str:
    """그래프 전체 구축 — LLM 0. 결정적이라 싸다."""
    from ..graph import class_graph as cg, dependency as dep
    a = cg.build_full(paths)
    b = dep.build_full(paths)
    return f"class_graph {getattr(a, 'classes', '?')} · dependency {getattr(b, 'files', '?')}"


def do_synth(paths, *, limit: int = 0) -> str:
    """컨텍스트 MD 최초 합성 — [중요] **LLM 을 태운다.** 원전 `initial_context_build` 대응.

    `skip_existing=True` 라 중단 후 재실행이 누락분만 채운다(원전과 같은 계약).

    [중요] **`commit` 을 반드시 넘긴다** (사용자 지적 2026-08-22: *"컨텍스트 문서 작성할 때
    해시값 처리 안한 것도 문제"*). 처음엔 안 넘겨서 **최초 합성 문서 전부가 `source_commit`
    없이** 만들어졌다 — `md.py:153` 이 *"`commit` 이 비면 그 줄이 안 붙는다"* 고 적어 뒀고,
    `md.py:19` 는 그 값이 **중 1.3 stale 판정의 한쪽**이라고 못박았다. 즉 신규 프로젝트가
    처음부터 「어느 커밋 기준인지 모르는 문서」로 시작하게 되는 것이었다
    (`#275` 가 ModularStage 이관물에서 지적한 그 상태를 새 프로젝트에 재생산하는 코드였다).
    [주의] 훅 경로(`consumer._synthesize`)는 `commit=r.to_commit` 을 넘긴다 — 두 경로가
    달랐다. **같은 계약이어야 한다.**
    """
    from ..context_synth import synth
    rc, head = _git(paths.repo, "rev-parse", "HEAD")
    if rc != 0 or not (head or "").strip():
        raise ConfigError("HEAD 를 읽지 못해 합성하지 않는다 — source_commit 없는 문서를 "
                          "만들면 stale 판정이 그 문서에 영원히 안 먹는다")
    s = synth.run(paths, changed=None, skip_existing=True, limit=limit,
                  commit=head.strip())
    return (f"{head.strip()[:7]} · 그룹 {s.groups} · 작성 {s.written} · 건너뜀 {s.skipped} "
            f"· 거부 {s.refused} · 사실게이트 {s.unfactual} · 실패 {s.failed}"
            f" · 토큰 입력 {s.tokens_in} · 출력 {s.tokens_out}"           # `#713`
            + (f" · 요약본 {s.digested}" if s.digested else "")         # `#711`
            + (f" · [중요] {s.aborted}" if s.aborted else ""))


def do_index(paths, *, rebuild=None, complete=None) -> str:
    """색인 전체 구축 + 워터마크 기입. [중요] 워터마크가 이 흐름의 완료 지표다.

    🔴 [중요] **워터마크는 합성이 끝났을 때만 찍는다 — 푸시 경로와 같은 판정이다** (`#274` ④,
    `#693` 에서 드러남). `#274` 는 `consumer` 에만 `synth_complete()` 를 걸었고 이 단계는 확인 없이
    HEAD 를 찍었다. 실측 2026-09-29 Kimodo: 합성이 86/89 에서 포기로 끝난 2분 뒤(00:23→00:25)
    워터마크가 찍혀 **부분 완료가 「완료」로 보고됐다** — `#274` 가 닫은 바로 그 거짓 보고다.
    [주의] 색인은 그대로 만든다 — 부분 색인도 검색에는 쓸모가 있다. 막는 것은 「완료」 주장뿐이다.
    `rebuild`·`complete` 는 회귀 검사용 주입 자리다.
    """
    from ..events.consumer import _update_watermark, synth_complete
    if rebuild is None:
        from ..context_search.rebuild import rebuild_all as rebuild
    st = rebuild(paths)
    vec = f"vector {getattr(st, 'vector_docs', '?')}"
    ok, why = (complete or synth_complete)(paths)
    if not ok:
        return (f"{vec} · [중요] 워터마크 미기입 — 합성이 안 끝났다({why}). "
                f"기준을 전진시키면 남은 그룹이 「완료」로 보고된다")
    rc, head = _git(paths.repo, "rev-parse", "HEAD")
    if rc != 0 or not head:
        raise ConfigError("HEAD 를 읽지 못해 워터마크를 찍지 않는다 — 색인만 됐다")
    _update_watermark(paths, head.strip())
    return f"{vec} · 워터마크 {head.strip()[:7]} ({why})"


RUNNERS = {"hook": do_hook, "clone": do_clone, "guard": do_guard,
           "conventions": do_conventions,
           "graph": do_graph, "synth": do_synth, "index": do_index}


def run(name: str, *, confirm: bool = False, only=None, registry: Registry | None = None,
        limit: int = 0, client_deliverer=None, client_checker=None) -> dict:
    """승인 실행은 색인 소비자의 기존 flock 안에서 판정·실행·재측정한다.

    스풀 잠금은 전역이므로 온보딩 동안 다른 프로젝트의 소비도 기다린다.
    계획은 Spool을 만들지 않는다(생성자도 디렉토리를 쓰기 때문이다).
    """
    kwargs = dict(confirm=confirm, only=only, registry=registry, limit=limit,
                  client_deliverer=client_deliverer, client_checker=client_checker)
    if not confirm:
        return _run(name, **kwargs)
    from ..events.spool import Spool
    sp = Spool()
    if not sp.acquire():
        return {"project": name, "confirm": True, "remaining": [], "todo": [],
                "done": [], "results": {}, "client": {"ran": False},
                "error": "색인기 또는 온보딩이 실행 중이다 — consumer.lock 획득 실패; 실행하지 않았다"}
    try:
        return _run(name, **kwargs)
    finally:
        sp.release()


def _run(name: str, *, confirm: bool = False, only=None, registry: Registry | None = None,
         limit: int = 0, client_deliverer=None, client_checker=None) -> dict:
    """서버 절 뒤 **클라이언트 배달·대조까지** 이어서 실행한다 (`#259`).

    `only` — 실행할 단계 이름들. 없으면 남은 것 전부. `synth` 는 LLM 을 태우므로 끊을 수 있게 뒀다.

    [중요] 클라이언트 절은 **전체 온보딩**(`only is None`)에서만 돈다. `--only hook` 같은
    서버 복구가 사람의 작업장까지 다시 쓰면 `only`의 경계가 거짓이 된다.
    `client_deliverer`/`client_checker`는 SSH 없는 회귀 검사용 주입 자리다.
    """
    reg = registry or Registry.load()
    from ..context_search.paths import resolve
    from .config import ProjectConfig

    steps = probe_server(name, registry=reg)
    remaining = [s.key for s in steps if not s.done and s.key in RUNNERS]
    selected = set(only) if only is not None else None
    todo = [k for k in remaining if selected is None or k in selected]
    out = {"project": name, "confirm": confirm, "remaining": remaining, "todo": todo,
           "initial_remaining": remaining[:], "done": [], "results": {}, "error": "",
           "client": {"ran": False}}
    blockers = [s.key for s in steps if not s.done and s.key not in RUNNERS]
    if blockers:
        out["error"] = (f"이 흐름이 만들 수 없는 단계가 남았다: {', '.join(blockers)} "
                        f"— `bare` 는 Gitea 에, `register` 는 register_project 가 만든다")
        return out
    if not confirm:
        out["commands"] = [f"python -m master.projects.onboard {name} --confirm"
                           + (f" --only {','.join(todo)}" if only else "")]
        out["note"] = ("할 것이 없다" if not todo
                       else f"실행할 단계: {', '.join(todo)} — confirm=True 가 이어서 한다")
        return out

    paths = resolve(name, registry=reg) if todo else None
    cfg = ProjectConfig.load(paths.config) if paths is not None else None
    for key in todo:
        fn = RUNNERS[key]
        try:
            if key == "clone":
                detail = fn(paths, cfg)
            elif key == "hook":
                detail = fn(paths)
            elif key == "synth":
                detail = fn(paths, limit=limit)
            elif key == "conventions":
                detail = fn(paths, project=name)
            else:
                detail = fn(paths)
        except Exception as e:                               # noqa: BLE001
            # [중요] 뒤 단계를 태우지 않는다 — 클론이 없는데 그래프를 돌리면 0건으로 덮는다.
            out["error"] = f"{key} 실패: {type(e).__name__}: {e}"
            out["results"][key] = f"실패: {e}"
            return out
        out["done"].append(key)
        out["results"][key] = detail
        if key == "clone":
            paths = resolve(name, registry=Registry.load())   # local_clone 재해석
    # 🔴 등록 한 번으로 끝나야 한다 — 종전에는 여기서 서버 절만 끝내고 사람이 별도로
    # `master.client deliver|check`를 쳤다. 그 결과 #402의 `.33` AGENTS.md 누락처럼
    # 버전 스탬프는 같지만 배달물 하나가 없는 상태도 온보딩 완료처럼 보였다.
    if only is None:
        if client_deliverer is None or client_checker is None:
            from ..client.__main__ import cmd_check, cmd_deliver
            client_deliverer = client_deliverer or cmd_deliver
            client_checker = client_checker or cmd_check
        try:
            delivered_rc = int(client_deliverer(name))
            checked_rc = int(client_checker(name))
        except Exception as e:                               # noqa: BLE001
            out["client"] = {"ran": True, "error": f"{type(e).__name__}: {e}"}
            out["error"] = f"클라이언트 초기화 실패: {type(e).__name__}: {e}"
            return out
        out["client"] = {"ran": True, "deliver_rc": delivered_rc, "check_rc": checked_rc}
        out["results"]["client"] = (f"deliver rc={delivered_rc} · check rc={checked_rc}")
        if delivered_rc or checked_rc:
            out["error"] = ("클라이언트 초기화 실패: "
                            f"deliver rc={delivered_rc}, check rc={checked_rc}")
            return out
        out["done"].append("client")
    # 러너 반환은 실행의 증거일 뿐 완료 판정이 아니다. 같은 잠금 안에서 다시 잰다.
    try:
        final = probe_server(name, registry=reg)
    except Exception as e:                                   # noqa: BLE001
        out["error"] = f"최종 서버 절 판정 실패: {type(e).__name__}: {e}"
        return out
    out["steps"] = [s.to_dict() for s in final]
    out["remaining"] = [s.key for s in final if not s.done]
    incomplete = [s for s in final if not s.done
                  and (selected is None or s.key in selected)]
    completed = {s.key for s in final if s.done}
    out["done"] = [k for k in out["done"] if k == "client" or k in completed]
    out["partial"] = bool(out["remaining"])
    if incomplete:
        reasons = "; ".join(f"{s.key}: {s.detail or s.blocked}" for s in incomplete)
        out["error"] = f"온보딩 미완료 — {reasons}"
        out["note"] = (f"부분 처리 (--limit {limit})" if limit else "미완료")
    elif out["remaining"]:
        out["note"] = (f"선택 단계 완료: {', '.join(sorted(selected))}; "
                       f"전체 남은 단계: {', '.join(out['remaining'])}")
    else:
        out["note"] = f"완료: {', '.join(out['done']) or '(없음)'}"
    return out


# ── CLI (`#256`) ──────────────────────────────────────────────────────────────
#
# [중요] **이 진입점이 없었다.** 실측 2026-08-23: `run` 이 안내 문구로
# *"python -m master.projects.onboard <name> --confirm"* 을 돌려주는데 **그 명령이 존재하지
# 않았다** — `plan`·`run` 은 라이브러리뿐이라 파이썬 세션에서만 부를 수 있었다. 그래서 절차가
# 문서가 아니라 **사람(또는 세션)의 기억**에 살았고, 그것이 `#256` 이 말한 병이다.
# [주의] 관례를 따른다 — `plan` 이 기본, `--confirm` 이 트리거(`finalize_work`·`cleanup`·
# `handover` 와 같은 모양).

def render(plan_or_run) -> str:
    """사람이 읽을 보고. [중요] **남은 것을 이름으로** 낸다 — 셈만 주면 판단할 수 없다."""
    d = plan_or_run.to_dict() if hasattr(plan_or_run, "to_dict") else plan_or_run
    lines = [f"온보딩 — {d.get('project')}"]
    for s in d.get("steps", []):
        mark = ("[해당 없음]" if s.get("not_applicable") else "[완료]" if s.get("done")
                else ("[막힘]" if s.get("blocked") else "[남음]"))
        why = s.get("detail") or s.get("blocked") or s.get("not_applicable") or ""
        # [주의] 실물 키는 `step` 이다 — `key` 로 추측했다가 `None` 서식 오류가 났다.
        #    `to_dict` 를 확인해서 쓴다(이번 세션 세 번째 「추측한 이름」이다).
        lines.append(f"  {mark} {s.get('step', '?'):9} {s.get('what', '')}"
                     + (f" — {why}" if why else ""))
    for h in d.get("hosts", []):
        if isinstance(h, str):
            lines.append(f"  · {h}")
            continue
        # [주의] raw dict 를 그대로 찍으면 사람이 못 읽는다 — 무엇이 안 됐는지가 가려진다
        mark = "[완료]" if h.get("ok") else "[남음]"
        lines.append(f"  {mark} {str(h.get('host', '?')):16} {h.get('role', ''):9}"
                     f" {h.get('reason', '')[:70]}")
    if d.get("error"):
        lines.append(f"  [주의] {d['error']}")
    if d.get("note"):
        lines.append(f"  → {d['note']}")
    for c in d.get("commands", []) or []:
        lines.append(f"  실행: {c}")
    return "\n".join(lines)


def main(argv) -> int:
    """`python -m master.projects.onboard <프로젝트> [--confirm] [--only a,b] [--limit N]`

    인자 없이 부르면 사용법. [중요] **`--confirm` 없이는 아무것도 쓰지 않는다.**
    """
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(main.__doc__)
        print("\n  단계:", ", ".join(s.key for s in spec.SERVER_STEPS))
        return 2
    name = args[0]
    confirm = "--confirm" in argv
    only = None
    limit = 0
    for a in argv:
        if a.startswith("--only"):
            v = a.split("=", 1)[1] if "=" in a else ""
            if not v:                       # `--only a,b` 형태
                i = list(argv).index(a)
                v = argv[i + 1] if i + 1 < len(argv) else ""
            only = [x.strip() for x in v.split(",") if x.strip()]
        elif a.startswith("--limit"):
            v = a.split("=", 1)[1] if "=" in a else ""
            if not v:
                i = list(argv).index(a)
                v = argv[i + 1] if i + 1 < len(argv) else "0"
            limit = int(v or 0)
    if not confirm:
        # [중요] 계획은 **호스트까지** 본다 — 서버 절만 보고 「됐다」 하면 클라가 빠진다
        print(render(plan(name)))
        return 0
    out = run(name, confirm=True, only=only, limit=limit)
    print(f"온보딩 실행 — {out['project']} · 남은 단계 {out['remaining']} · 이번 실행 {out['todo']}")
    for k, v in (out.get("results") or {}).items():
        print(f"  [{k}] {str(v)[:160]}")
    if out.get("error"):
        print(f"  [주의] {out['error']}")
        print(render(out))
        return 1
    # run이 잠금 안에서 얻은 최종 판정을 표시한다. 여기서 락 밖 재측정하지 않는다.
    print(render(out))
    return 0


if __name__ == "__main__":
    import sys as _s
    _s.exit(main(_s.argv[1:]))
